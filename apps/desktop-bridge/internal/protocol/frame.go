// Package protocol 定义桌面与云端之间的帧信封，字段语义与
// apps/api/app/modules/bridge/domain/protocol.py 一一对应。
//
// 信封是版本化的：未知 type 只会被丢弃或回 unknown_type，不会让连接崩掉，
// 这样旧版桌面可以连着新版云端继续工作。
package protocol

import (
	"encoding/json"
	"fmt"
	"time"
)

const (
	// Version 是当前唯一支持的协议版本。
	Version = 1
	// Subprotocol 是 WebSocket 握手用的子协议名。
	Subprotocol = "bridge-v1"
	// MaxEventText 与云端一致：单条事件正文超过 4000 字符即截断。
	MaxEventText = 4000
	// MaxFrameBytes 是单帧序列化上限，超出后云端会断开连接。
	MaxFrameBytes = 32768
	// MaxFramesPerBatch 是一次上行批量帧上限。
	MaxFramesPerBatch = 200
	// MaxEventsPerTask 之后不再逐条上云，改为聚合统计事件。
	MaxEventsPerTask = 5000
	// SessionPollSeconds 与云端 protocol.SESSION_POLL_SECONDS 同值：下行帧按库推导的节奏。
	SessionPollSeconds = 3
)

// 下行帧类型。
const (
	TypeHelloOK       = "hello.ok"
	TypeResult        = "result"
	TypeTaskNew       = "task.new"
	TypeTaskInput     = "task.input"
	TypeTaskCancel    = "task.cancel"
	TypeTaskApprove   = "task.approve"
	TypeTaskDeny      = "task.deny"
	TypeAgentsResync  = "agents.resync"
	TypeDeviceRevoked = "device.revoked"
	TypePing          = "ping"
	TypePong          = "pong"
)

// 上行帧类型。
const (
	TypeHello      = "hello"
	TypeAgentsSync = "agents.sync"
	TypeAck        = "ack"

	TypeTaskAccepted = "task.accepted"
	TypeTaskRejected = "task.rejected"
	TypeTaskState    = "task.state"
	TypeTaskProgress = "task.progress"
	TypeTaskUsage    = "task.usage"
	TypeTaskArtifact = "task.artifact"
	TypeTaskDone     = "task.done"
	TypeTaskError    = "task.error"
)

// 归一化事件词表；未知 kind 由云端降级成 log。
const (
	KindState            = "state"
	KindMessage          = "message"
	KindReasoningSummary = "reasoning_summary"
	KindToolCall         = "tool_call"
	KindToolOutput       = "tool_output"
	KindFileChange       = "file_change"
	KindUsage            = "usage"
	KindArtifact         = "artifact"
	KindQuestion         = "question"
	KindAnswer           = "answer"
	KindError            = "error"
	KindLog              = "log"
)

// Frame 是一帧信封。ID 由发送方生成并在 24 小时内去重，因此重传是安全的。
type Frame struct {
	V       int            `json:"v"`
	Type    string         `json:"type"`
	ID      string         `json:"id"`
	TS      string         `json:"ts,omitempty"`
	TaskID  string         `json:"task_id,omitempty"`
	Seq     *int64         `json:"seq"`
	Payload map[string]any `json:"payload,omitempty"`
}

// Event 是 task.progress 里的一条归一化进度事件。
type Event struct {
	Kind  string         `json:"kind"`
	Text  string         `json:"text,omitempty"`
	Agent string         `json:"agent,omitempty"`
	Name  string         `json:"name,omitempty"`
	Path  string         `json:"path,omitempty"`
	Delta bool           `json:"delta,omitempty"`
	Meta  map[string]any `json:"meta,omitempty"`
}

// TaskSpec 是 task.new 的下发内容。
type TaskSpec struct {
	TaskID         string `json:"task_id"`
	Title          string `json:"title"`
	Prompt         string `json:"prompt"`
	Agent          string `json:"agent"`
	Workdir        string `json:"workdir"`
	PermissionMode string `json:"permission_mode"`
	ModelRole      string `json:"model_role,omitempty"`
	Origin         string `json:"origin"`
	LeaseSeconds   int    `json:"lease_seconds"`
	Attempt        int    `json:"attempt"`
}

// Capability 是设备自报的一个 Agent 能力。
type Capability struct {
	ID           string   `json:"id"`
	Label        string   `json:"label"`
	Available    bool     `json:"available"`
	Version      string   `json:"version,omitempty"`
	Capabilities []string `json:"capabilities,omitempty"`
	Models       []string `json:"models,omitempty"`
	DefaultDir   string   `json:"default_workdir,omitempty"`
}

var knownKinds = map[string]bool{
	KindState: true, KindMessage: true, KindReasoningSummary: true, KindToolCall: true,
	KindToolOutput: true, KindFileChange: true, KindUsage: true, KindArtifact: true,
	KindQuestion: true, KindAnswer: true, KindError: true, KindLog: true,
}

// NewFrame 生成一帧；seq 为 nil 时序列化成 null，让云端区分"无序号"与"序号 0"。
func NewFrame(frameType, id, taskID string, seq *int64, payload map[string]any) *Frame {
	if payload == nil {
		payload = map[string]any{}
	}
	return &Frame{
		V:       Version,
		Type:    frameType,
		ID:      id,
		TS:      time.Now().UTC().Format(time.RFC3339Nano),
		TaskID:  taskID,
		Seq:     seq,
		Payload: payload,
	}
}

// Upframe 构造带序号的上行帧，seq 由 outbox 按任务单调分配。
func Upframe(frameType, id, taskID string, seq int64, payload map[string]any) *Frame {
	value := seq
	return NewFrame(frameType, id, taskID, &value, payload)
}

// Control 构造设备级控制帧（无 task_id、无 seq）。
func Control(frameType, id string, payload map[string]any) *Frame {
	return NewFrame(frameType, id, "", nil, payload)
}

// Progress 构造一条进度事件帧。
func Progress(id, taskID string, seq int64, event Event) *Frame {
	return Upframe(TypeTaskProgress, id, taskID, seq, map[string]any{"event": event})
}

// StateChange 构造状态迁移帧；状态词必须落在云端状态机里。
func StateChange(id, taskID string, seq int64, state, detail string) *Frame {
	return Upframe(TypeTaskState, id, taskID, seq, map[string]any{"state": state, "detail": detail})
}

// Bytes 返回帧的紧凑 JSON，用于发送与体积检查。
func (f *Frame) Bytes() []byte {
	data, err := json.Marshal(f)
	if err != nil {
		// 只可能是 payload 里放了不可序列化类型；降级成错误帧而不是 panic。
		fallback, _ := json.Marshal(map[string]any{
			"v": Version, "type": TypeTaskError, "id": f.ID, "task_id": f.TaskID,
			"seq": f.Seq, "payload": map[string]any{"code": "local_encode_error", "message": err.Error()},
		})
		return fallback
	}
	return data
}

// Clamp 把事件正文截断到协议上限，并保证 kind 落在词表内。
func Clamp(event Event) Event {
	if !knownKinds[event.Kind] {
		event.Kind = KindLog
	}
	runes := []rune(event.Text)
	if len(runes) > MaxEventText {
		event.Text = string(runes[:MaxEventText])
	}
	return event
}

// Decode 解析一帧；未知字段被忽略，因此新增字段不会打断旧桌面。
func Decode(data []byte) (*Frame, error) {
	var frame Frame
	if err := json.Unmarshal(data, &frame); err != nil {
		return nil, fmt.Errorf("decode frame: %w", err)
	}
	if frame.Type == "" {
		return nil, fmt.Errorf("frame without type")
	}
	return &frame, nil
}

// Spec 把 task.new 的 payload 还原成任务描述。
func (f *Frame) Spec() (TaskSpec, error) {
	var spec TaskSpec
	// 用指针包一层再解一次：未知字段就此忽略，payload 里多个新键不会让旧版桌面报错。
	data, err := json.Marshal(map[string]any{
		"task_id":         firstString(f.Payload["task_id"], f.TaskID),
		"title":           f.Payload["title"],
		"prompt":          f.Payload["prompt"],
		"agent":           f.Payload["agent"],
		"workdir":         f.Payload["workdir"],
		"permission_mode": f.Payload["permission_mode"],
		"model_role":      f.Payload["model_role"],
		"origin":          f.Payload["origin"],
		"lease_seconds":   f.Payload["lease_seconds"],
		"attempt":         f.Payload["attempt"],
	})
	if err != nil {
		return spec, err
	}
	if err := json.Unmarshal(data, &spec); err != nil {
		return spec, err
	}
	if spec.TaskID == "" {
		return spec, fmt.Errorf("task.new without task_id")
	}
	return spec, nil
}

func firstString(values ...any) string {
	for _, value := range values {
		if text, ok := value.(string); ok && text != "" {
			return text
		}
	}
	return ""
}
