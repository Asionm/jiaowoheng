package store

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"

	"jiawoheng/desktop-bridge/internal/protocol"
)

// Outbox 是上行帧的持久队列。
//
// 只有被服务端判定过的帧才会离开队列，判定包含"这帧重复了"和"这个迁移不合法"——
// 两者都已无重试意义，留在队头会永久堵住后面的事件。网络失败不判定，帧留在队列里等重连。
type Outbox struct {
	path  string
	state *State
	mu    sync.Mutex
	// observe 是本地界面复用的上行扇出口。队列本身就是这台机器"发生了什么"的权威记录，
	// 再造一套事件只会出现界面和云端各说一套。
	observe func(*protocol.Frame)
}

// OpenOutbox 建目录并绑定队列文件。
func OpenOutbox(path string, state *State) (*Outbox, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return nil, err
	}
	if _, err := os.Stat(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	return &Outbox{path: path, state: state}, nil
}

// Path 给日志与 doctor 用。
func (o *Outbox) Path() string { return o.path }

// Observe 注册帧观察者，传 nil 取消。
//
// 回调在写盘路径上、持有队列锁时执行，必须自己做到不阻塞：界面慢就只能丢推送，
// 不能把信风的执行流程一起拖住。
func (o *Outbox) Observe(hook func(*protocol.Frame)) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.observe = hook
}

// Append 入队一帧任务上行帧，序号由本地按任务单调分配并立即落盘。
func (o *Outbox) Append(frameType, taskID string, payload map[string]any) (*protocol.Frame, error) {
	if taskID == "" {
		return nil, errors.New("任务上行帧缺少 task_id")
	}
	o.mu.Lock()
	frame := protocol.Upframe(frameType, protocol.NewID(), taskID, o.state.NextSeq(taskID), payload)
	err := o.appendLine(frame)
	hook := o.observe
	o.mu.Unlock()
	if err != nil {
		return nil, err
	}
	// 观察者拿到的是已经落盘的帧：队列写失败的事不该被界面说成已经发生。
	if hook != nil {
		hook(frame)
	}
	return frame, nil
}

// AppendFrame 入队一个已经带好序号的帧，供测试与特殊路径使用。
func (o *Outbox) AppendFrame(frame *protocol.Frame) error {
	o.mu.Lock()
	err := o.appendLine(frame)
	hook := o.observe
	o.mu.Unlock()
	if err != nil {
		return err
	}
	if hook != nil {
		hook(frame)
	}
	return nil
}

func (o *Outbox) appendLine(frame *protocol.Frame) error {
	data := frame.Bytes()
	if len(data) > protocol.MaxFrameBytes {
		return fmt.Errorf("帧体积 %d 超过上限 %d", len(data), protocol.MaxFrameBytes)
	}
	file, err := os.OpenFile(o.path, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o600)
	if err != nil {
		return err
	}
	defer file.Close()
	if _, err := file.Write(append(data, '\n')); err != nil {
		return err
	}
	return file.Sync()
}

// Pending 返回队头至多 limit 帧。坏行直接跳过并计数，因为重发它永远不会成功。
func (o *Outbox) Pending(limit int) ([]*protocol.Frame, int) {
	if limit <= 0 {
		return nil, 0
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	frames, corrupt := o.readLocked(limit)
	return frames, corrupt
}

func (o *Outbox) readLocked(limit int) ([]*protocol.Frame, int) {
	file, err := os.Open(o.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, 0
	}
	if err != nil {
		return nil, 0
	}
	defer file.Close()
	var (
		frames  []*protocol.Frame
		corrupt int
	)
	scanner := bufio.NewScanner(file)
	scanner.Buffer(make([]byte, protocol.MaxFrameBytes), protocol.MaxFrameBytes*2)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var frame protocol.Frame
		if err := json.Unmarshal([]byte(line), &frame); err != nil || frame.Type == "" {
			corrupt++
			continue
		}
		if len(frames) < limit {
			// 序号在写盘之前由 state 分配，读回来时同步游标，避免重启后重复用旧序号。
			if frame.Seq != nil {
				o.state.MarkSeq(frame.TaskID, *frame.Seq)
			}
			value := frame
			frames = append(frames, &value)
		}
	}
	return frames, corrupt
}

// Len 返回队列长度，给 status 与背压判断用。坏行永不发送，不计入。
func (o *Outbox) Len() int {
	o.mu.Lock()
	defer o.mu.Unlock()
	frames, _ := o.readLockedAll()
	return len(frames)
}

// Truncate 按服务端水位丢弃已判定帧：seq 不超过该任务水位的整条删掉。
// 水位是服务端权威序号，同时用来抬高本地游标，防止旧序号被当成重复静默丢掉。
func (o *Outbox) Truncate(watermark map[string]int64) (int, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	for taskID, seq := range watermark {
		o.state.MarkSeq(taskID, seq)
	}
	if len(watermark) == 0 {
		return 0, nil
	}
	kept, dropped, err := o.rewriteLocked(func(frame *protocol.Frame) bool {
		if frame.Seq == nil {
			return true
		}
		limit, ok := watermark[frame.TaskID]
		return !ok || *frame.Seq > limit
	})
	if err != nil {
		return 0, err
	}
	if dropped > 0 {
		if err := o.writeLocked(kept); err != nil {
			return 0, err
		}
	}
	return dropped, nil
}

// DropHead 丢弃队头一帧，只在队列被服务端整批拒绝且反复不动时使用。
// 被丢的帧返回给调用方记日志：本地日志是它唯一的痕迹，不能静默扔掉用户的执行记录。
func (o *Outbox) DropHead() (*protocol.Frame, int, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	frames, _ := o.readLockedAll()
	if len(frames) == 0 {
		return nil, 0, nil
	}
	lines := make([]string, 0, len(frames)-1)
	for _, frame := range frames[1:] {
		lines = append(lines, string(frame.Bytes()))
	}
	if err := o.writeLocked(lines); err != nil {
		return nil, 0, err
	}
	return frames[0], len(lines), nil
}

// Clear 清空队列：设备被吊销后本地不再留待上报数据，重配对也不该把旧任务事件倒进新会话。
func (o *Outbox) Clear() error {
	o.mu.Lock()
	defer o.mu.Unlock()
	return os.WriteFile(o.path, nil, 0o600)
}

func (o *Outbox) rewriteLocked(keep func(*protocol.Frame) bool) (lines []string, dropped int, err error) {
	frames, _ := o.readLockedAll()
	for _, frame := range frames {
		if keep(frame) {
			lines = append(lines, string(frame.Bytes()))
		} else {
			dropped++
		}
	}
	return lines, dropped, nil
}

func (o *Outbox) readLockedAll() ([]*protocol.Frame, int) {
	return o.readLocked(1 << 20)
}

func (o *Outbox) writeLocked(lines []string) error {
	temp := o.path + ".tmp"
	file, err := os.OpenFile(temp, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o600)
	if err != nil {
		return err
	}
	writer := bufio.NewWriter(file)
	for _, line := range lines {
		if _, err := writer.WriteString(line); err != nil {
			file.Close()
			return err
		}
		if err := writer.WriteByte('\n'); err != nil {
			file.Close()
			return err
		}
	}
	if err := writer.Flush(); err != nil {
		file.Close()
		return err
	}
	if err := file.Sync(); err != nil {
		file.Close()
		return err
	}
	if err := file.Close(); err != nil {
		return err
	}
	return os.Rename(temp, o.path)
}
