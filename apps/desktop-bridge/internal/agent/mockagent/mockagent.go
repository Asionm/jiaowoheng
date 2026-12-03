// Package mockagent 是信风测试用的假 Agent 适配器：不依赖任何外部 CLI，
// 事件序列可控，支持取消、追加输入与失败分支。
//
// 它只应该被 _test.go 引用——产品探测表不再内置任何 mock，
// 真实任务只跑本机装好的 CLI（目前内置 codebuddy 一个）。
package mockagent

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// Fake 是链路验证用的事件回放适配器，实现 agent.Adapter。
type Fake struct {
	DefaultDir string
	StepDelay  time.Duration
}

// New 构造假适配器；defaultDir 为空时由信风传入本任务的工作目录。
func New(defaultDir string) *Fake {
	return &Fake{DefaultDir: defaultDir, StepDelay: 150 * time.Millisecond}
}

func (f *Fake) Manifest() agent.Manifest {
	return agent.Manifest{
		ID:             "mock",
		Label:          "测试假 Agent",
		Available:      true,
		Version:        "test-only",
		Capabilities:   []string{agent.CapStream, agent.CapCancel, agent.CapAppendInput, agent.CapArtifacts},
		DefaultWorkdir: f.DefaultDir,
	}
}

type fakeSession struct {
	events chan protocol.Event
	done   chan struct{}
	inputs chan string
	stop   context.CancelFunc

	// result 只由 play 写入，读取发生在 done 关闭之后。
	result agent.Result
}

func (f *Fake) Start(ctx context.Context, task agent.Task) (agent.Session, error) {
	runCtx, stop := context.WithCancel(ctx)
	workdir := task.Workdir
	if workdir == "" {
		workdir = f.DefaultDir
	}
	session := &fakeSession{
		events: make(chan protocol.Event, 32),
		done:   make(chan struct{}),
		inputs: make(chan string, 8),
		stop:   stop,
	}
	go f.play(runCtx, task, workdir, session)
	return session, nil
}

func (s *fakeSession) Events() <-chan protocol.Event { return s.events }
func (s *fakeSession) Done() <-chan struct{}         { return s.done }
func (s *fakeSession) Result() agent.Result          { return s.result }
func (s *fakeSession) Cancel()                       { s.stop() }

// SendInput 把追加指令回显成 answer 事件：测试由此验证下行通道是通的。
func (s *fakeSession) SendInput(text string) error {
	// 缓冲通道在 done 关闭后仍能写入，先单独判一次终态，别把话塞给已经不存在的播放协程。
	select {
	case <-s.done:
		return fmt.Errorf("会话已结束，无法追加指令")
	default:
	}
	select {
	case <-s.done:
		return fmt.Errorf("会话已结束，无法追加指令")
	case s.inputs <- text:
		return nil
	}
}

func (f *Fake) play(ctx context.Context, task agent.Task, workdir string, s *fakeSession) {
	defer close(s.events)
	defer close(s.done)

	lower := strings.ToLower(task.Prompt)
	failed := strings.Contains(lower, "[mock:fail]")
	slow := strings.Contains(lower, "[mock:slow]")
	diff := f.writeWorkFile(task, workdir)
	if strings.Contains(lower, "[mock:image]") {
		f.writeImageFile(workdir)
	}

	delay := f.StepDelay
	if delay <= 0 {
		delay = 10 * time.Millisecond
	}
	if slow {
		delay = 2 * time.Second
	}

	steps := []protocol.Event{
		agent.State("会话已建立", fmt.Sprintf("attempt=%d", atLeastOne(task.Attempt))),
		agent.Message("收到任务：" + firstLineOf(task.Title, 120)),
		agent.ToolCall("read_context", "读取工作目录内的上下文"),
		agent.ToolOutput("read_context", "已读取 1 个文件"),
		agent.FileChange(fakeFileName(task), "modified"),
		{Kind: protocol.KindReasoningSummary, Text: "先对齐目标，再给出可执行的下一步。"},
		agent.Message("处理中：把待办拆成三步。"),
		agent.UsageEvent("test-model", 1200, 480, 0),
		agent.ArtifactEvent("diff", fakeFileName(task), filepath.Join(workdir, fakeFileName(task)), "text/x-diff", diff),
	}
	if failed {
		steps = append(steps, agent.Failure("按 [mock:fail] 标记进入失败分支"))
	} else {
		steps = append(steps, agent.Message("结论：已在本地写出示例改动，等待手机端确认。"))
	}
	for _, event := range steps {
		if !f.step(ctx, s, event, delay) {
			s.result = agent.Result{State: "cancelled", ErrCode: "cancelled", Summary: "任务被取消", ExitCode: -1}
			return
		}
	}
	if failed {
		s.result = agent.Result{
			State:      "failed",
			ExitCode:   1,
			ErrCode:    "mock_failure",
			ErrMessage: "假适配器失败分支",
			Retryable:  true,
			Summary:    "假适配器失败分支",
		}
		return
	}
	s.result = agent.Result{
		State:        "succeeded",
		ExitCode:     0,
		Summary:      "完成：" + firstLineOf(task.Title, 100),
		ChangedFiles: []string{fakeFileName(task)},
		SessionRef:   "mock://" + task.ID,
	}
}

// step 下发一个事件并等待，期间消化追加指令；返回 false 表示已取消或超时。
func (f *Fake) step(ctx context.Context, s *fakeSession, event protocol.Event, delay time.Duration) bool {
	timer := time.NewTimer(delay)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return false
		case text := <-s.inputs:
			if !sendEvent(ctx, s, protocol.Event{Kind: protocol.KindAnswer, Text: text}) {
				return false
			}
			// 追加输入之后不再等满一个间隔，否则测试会以为指令没被处理。
			timer.Reset(minDuration(delay, 100*time.Millisecond))
		case <-timer.C:
			return sendEvent(ctx, s, event)
		}
	}
}

func sendEvent(ctx context.Context, s *fakeSession, event protocol.Event) bool {
	select {
	case <-ctx.Done():
		return false
	case s.events <- event:
		return true
	}
}

const filePrefix = "JIAWOHENG_MOCK_"

func fakeFileName(task agent.Task) string {
	sum := sha256.Sum256([]byte(task.ID))
	return filePrefix + hex.EncodeToString(sum[:4]) + ".md"
}

// writeWorkFile 在任务目录里真的落一个文件，产物 diff 才不是编出来的字符串。
func (f *Fake) writeWorkFile(task agent.Task, workdir string) string {
	name := fakeFileName(task)
	body := fmt.Sprintf("# 交我衡桌面任务\n\n编号：%s\n标题：%s\n指令：%s\n",
		task.ID, task.Title, firstLineOf(task.Prompt, 400))
	path := filepath.Join(workdir, name)
	before := readFileOrEmpty(path)
	_ = writeFileIfDir(workdir, path, body)
	return unifiedDiff(name, before, body)
}

// onePixelPNG 是一张合法的 1x1 PNG：图片回显的测试需要一个真能读出来的文件。
var onePixelPNG = []byte{
	0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
	0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1f, 0x15, 0xc4,
	0x89, 0x00, 0x00, 0x00, 0x0a, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0x00, 0x01, 0x00, 0x00,
	0x05, 0x00, 0x01, 0x0d, 0x0a, 0x2d, 0xb4, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae,
	0x42, 0x60, 0x82,
}

// writeImageFile 在工作目录留一张 PNG，模拟 Agent 真的截了图。
func (f *Fake) writeImageFile(workdir string) {
	if err := os.MkdirAll(workdir, 0o700); err != nil {
		return
	}
	_ = os.WriteFile(filepath.Join(workdir, "shot.png"), onePixelPNG, 0o600)
}

func unifiedDiff(name, before, after string) string {
	oldLines := splitLines(before)
	newLines := splitLines(after)
	head := 0
	for head < len(oldLines) && head < len(newLines) && oldLines[head] == newLines[head] {
		head++
	}
	tail := 0
	for tail < len(oldLines)-head && tail < len(newLines)-head &&
		oldLines[len(oldLines)-1-tail] == newLines[len(newLines)-1-tail] {
		tail++
	}
	var builder strings.Builder
	builder.WriteString("--- a/" + name + "\n")
	builder.WriteString("+++ b/" + name + "\n")
	builder.WriteString("@@ -" + strconv.Itoa(head+1) + "," + strconv.Itoa(len(oldLines)-head-tail) +
		" +" + strconv.Itoa(head+1) + "," + strconv.Itoa(len(newLines)-head-tail) + " @@\n")
	for _, line := range oldLines[head : len(oldLines)-tail] {
		builder.WriteString("-" + line + "\n")
	}
	for _, line := range newLines[head : len(newLines)-tail] {
		builder.WriteString("+" + line + "\n")
	}
	return builder.String()
}

func splitLines(value string) []string {
	if value == "" {
		return nil
	}
	lines := strings.Split(strings.ReplaceAll(value, "\r\n", "\n"), "\n")
	if len(lines) > 0 && lines[len(lines)-1] == "" {
		lines = lines[:len(lines)-1]
	}
	return lines
}

func readFileOrEmpty(path string) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return string(data)
}

func writeFileIfDir(dir, path, body string) error {
	if dir == "" {
		return nil
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	return os.WriteFile(filepath.Clean(path), []byte(body), 0o600)
}

func atLeastOne(value int) int {
	if value < 1 {
		return 1
	}
	return value
}

func minDuration(a, b time.Duration) time.Duration {
	if a < b {
		return a
	}
	return b
}

func firstLineOf(value string, limit int) string {
	trimmed := strings.TrimSpace(value)
	if index := strings.IndexByte(trimmed, '\n'); index >= 0 {
		trimmed = trimmed[:index]
	}
	runes := []rune(trimmed)
	if len(runes) > limit {
		return string(runes[:limit])
	}
	return trimmed
}
