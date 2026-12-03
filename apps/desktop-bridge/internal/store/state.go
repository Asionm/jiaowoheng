// Package store 放桌面侧的两份持久化：上行队列 outbox 与本地游标 state。
//
// 原则是"先落盘再发送"：断网、进程被杀、重启都不该丢掉已经产生的事件。
// 云端是唯一事实源，本地只保证不丢不重，不自己判定任务状态。
package store

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"sync"
	"time"
)

// dedupWindow 与协议约定一致：下行帧 ID 在 24 小时内不再重复执行。
const dedupWindow = 24 * time.Hour

// seenFrameCap 限制去重表体积，超限时按时间戳淘汰最早的条目。
const seenFrameCap = 4096

// State 是 state.json 的内容：任务序号游标、已见过的下行帧、本机活跃任务。
type State struct {
	TaskSeq       map[string]int64 `json:"task_seq"`
	SeenFrames    map[string]int64 `json:"seen_frames"`
	ActiveTasks   []string         `json:"active_tasks"`
	LastConnected string           `json:"last_connected,omitempty"`
	ServerTime    string           `json:"server_time,omitempty"`

	path   string
	mu     sync.Mutex
	loaded bool
}

// LoadState 读游标；文件缺失或损坏时从空状态开始，但损坏会返回错误让 doctor 能报出来。
func LoadState(path string) (*State, error) {
	state := &State{
		TaskSeq:    map[string]int64{},
		SeenFrames: map[string]int64{},
		path:       path,
		loaded:     true,
	}
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return state, nil
	}
	if err != nil {
		return nil, err
	}
	if err := json.Unmarshal(data, state); err != nil {
		return nil, fmt.Errorf("解析 %s: %w", path, err)
	}
	if state.TaskSeq == nil {
		state.TaskSeq = map[string]int64{}
	}
	if state.SeenFrames == nil {
		state.SeenFrames = map[string]int64{}
	}
	return state, nil
}

// Save 原子写：临时文件 + rename，避免断电留下半截 JSON。
func (s *State) Save() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.saveLocked()
}

func (s *State) saveLocked() error {
	if s.path == "" {
		return errors.New("state 未绑定文件路径")
	}
	if err := os.MkdirAll(filepath.Dir(s.path), 0o700); err != nil {
		return err
	}
	data, err := json.MarshalIndent(s, "", "  ")
	if err != nil {
		return err
	}
	temp := s.path + ".tmp"
	if err := os.WriteFile(temp, append(data, '\n'), 0o600); err != nil {
		return err
	}
	return os.Rename(temp, s.path)
}

// NextSeq 分配任务内单调序号。序号只在本地任务里连续，跨任务不需要可比。
func (s *State) NextSeq(taskID string) int64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.TaskSeq[taskID]++
	_ = s.saveLocked()
	return s.TaskSeq[taskID]
}

// MarkSeq 把游标推到至少 seq：服务端水位比本地高时（本地文件被清过）必须跟上，
// 否则重发的旧序号会被判成 duplicate 而静默丢弃。
func (s *State) MarkSeq(taskID string, seq int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if seq <= s.TaskSeq[taskID] {
		return
	}
	s.TaskSeq[taskID] = seq
	_ = s.saveLocked()
}

// Seq 返回当前已分配到的序号，只给 status/测试用。
func (s *State) Seq(taskID string) int64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.TaskSeq[taskID]
}

// Seen 判断下行帧是否已经处理过。云端下行帧 ID 由库内状态派生，
// 所以重连补发的是同一个 ID，本地去重就够，不需要服务端游标表。
func (s *State) Seen(frameID string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	_, ok := s.SeenFrames[frameID]
	return ok
}

// Remember 登记下行帧 ID 并顺带清理过期条目。
func (s *State) Remember(frameID string) {
	if frameID == "" {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	now := time.Now()
	s.SeenFrames[frameID] = now.Unix()
	s.pruneLocked(now)
	_ = s.saveLocked()
}

func (s *State) pruneLocked(now time.Time) {
	cutoff := now.Add(-dedupWindow).Unix()
	for id, seen := range s.SeenFrames {
		if seen < cutoff {
			delete(s.SeenFrames, id)
		}
	}
	if len(s.SeenFrames) <= seenFrameCap {
		return
	}
	type entry struct {
		id string
		ts int64
	}
	entries := make([]entry, 0, len(s.SeenFrames))
	for id, ts := range s.SeenFrames {
		entries = append(entries, entry{id: id, ts: ts})
	}
	sort.Slice(entries, func(i, j int) bool { return entries[i].ts < entries[j].ts })
	for _, item := range entries[:len(entries)-seenFrameCap] {
		delete(s.SeenFrames, item.id)
	}
}

// AddActive 记录本机正在执行的任务 ID；重复添加返回 false。
func (s *State) AddActive(taskID string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, id := range s.ActiveTasks {
		if id == taskID {
			return false
		}
	}
	s.ActiveTasks = append(s.ActiveTasks, taskID)
	_ = s.saveLocked()
	return true
}

// RemoveActive 在执行结束后清理活跃任务。
func (s *State) RemoveActive(taskID string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	kept := s.ActiveTasks[:0]
	for _, id := range s.ActiveTasks {
		if id != taskID {
			kept = append(kept, id)
		}
	}
	s.ActiveTasks = kept
	_ = s.saveLocked()
}

// Active 返回活跃任务快照，供 hello 与心跳上报。
func (s *State) Active() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]string, len(s.ActiveTasks))
	copy(out, s.ActiveTasks)
	return out
}

// TouchConnected 记下最近一次成功握手时间，status 与 doctor 用它判断是否真在跑。
func (s *State) TouchConnected(serverTime string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.LastConnected = time.Now().UTC().Format(time.RFC3339Nano)
	if serverTime != "" {
		s.ServerTime = serverTime
	}
	_ = s.saveLocked()
}

// LastSeen 读最近一次握手时间；字段本身受 mu 保护，界面不能直接拿。
func (s *State) LastSeen() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.LastConnected
}
