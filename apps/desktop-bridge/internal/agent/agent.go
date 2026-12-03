// Package agent 把本机装着的编码 Agent 抽象成"探测 + 起进程 + 归一化事件"。
//
// 适配器只决定两件事：怎么起进程、怎么把它的输出翻译成词表事件。上报什么由信风决定，
// 原始 stdout/stderr 只进本地 runs/<task_id>/raw.log，绝不上云。
package agent

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"jiawoheng/desktop-bridge/internal/protocol"
)

// Task 是本地执行所需的最小任务描述，来自下行 task.new。
type Task struct {
	ID             string
	Title          string
	Prompt         string
	Agent          string
	Workdir        string
	PermissionMode string
	ModelRole      string
	Origin         string
	Attempt        int
	// RunDir 是本机 runs/<task_id> 目录，原始日志与 worktree 放这里，不上云。
	RunDir string
}

// Manifest 是自报能力，形状对齐云端 DeviceAgent。
type Manifest struct {
	ID             string
	Label          string
	Available      bool
	Version        string
	Capabilities   []string
	Models         []string
	DefaultWorkdir string
	// RequireApproval 是适配器自己的默认闸门：shell 会跑任意命令，默认必须审批。
	RequireApproval bool
}

// Capability 常量：手机端据此决定能选什么，不猜。
const (
	CapStream      = "stream"
	CapResume      = "resume"
	CapAppendInput = "append_input"
	CapArtifacts   = "artifacts"
	CapCancel      = "cancel"
)

// Result 是一次执行的终态。
type Result struct {
	Summary      string
	ExitCode     int
	ChangedFiles []string
	SessionRef   string
	ErrCode      string
	ErrMessage   string
	Retryable    bool
	// State 非空时覆盖默认终态判定，测试假适配器用它直接给出 succeeded/failed。
	State string
}

// Failed 判断结果是否算失败终态。
func (r Result) Failed() bool {
	return r.ErrCode != "" || r.State == "failed" || (r.State == "" && r.ExitCode != 0)
}

// Session 是一个正在跑的执行：事件流、追加输入、取消、等终态。
type Session interface {
	Events() <-chan protocol.Event
	SendInput(text string) error
	Done() <-chan struct{}
	Result() Result
	Cancel()
}

// Adapter 是一类 Agent 的探测与执行入口。
type Adapter interface {
	Manifest() Manifest
	Start(ctx context.Context, task Task) (Session, error)
}

// Registry 按 agent id 查找适配器。
type Registry struct {
	adapters map[string]Adapter
}

// NewRegistry 构造注册表，键取适配器自身的 id。
func NewRegistry(adapters ...Adapter) *Registry {
	registry := &Registry{adapters: map[string]Adapter{}}
	for _, adapter := range adapters {
		manifest := adapter.Manifest()
		key := strings.ToLower(strings.TrimSpace(manifest.ID))
		if key == "" || !manifest.Available {
			continue
		}
		registry.adapters[key] = adapter
	}
	return registry
}

// Get 按 id 找适配器。
func (r *Registry) Get(id string) (Adapter, bool) {
	adapter, ok := r.adapters[strings.ToLower(strings.TrimSpace(id))]
	return adapter, ok
}

// Manifests 返回按 id 排序的能力清单，供 hello 与 agents.sync 上报。
func (r *Registry) Manifests() []Manifest {
	ids := make([]string, 0, len(r.adapters))
	for id := range r.adapters {
		ids = append(ids, id)
	}
	slices.Sort(ids)
	out := make([]Manifest, 0, len(ids))
	for _, id := range ids {
		out = append(out, r.adapters[id].Manifest())
	}
	return out
}

// Descriptions 给 CLI 打印用，顺带说明为什么某个 Agent 不可用。
func (r *Registry) Descriptions() []string {
	out := make([]string, 0, len(r.adapters))
	for _, manifest := range r.Manifests() {
		out = append(out, fmt.Sprintf("%-10s %s %s", manifest.ID, manifest.Version, strings.Join(manifest.Capabilities, ",")))
	}
	return out
}

// Message 是最常用的一类事件。
func Message(text string) protocol.Event {
	return protocol.Event{Kind: protocol.KindMessage, Text: text}
}

// Log 是降级后的兜底事件。
func Log(text string) protocol.Event {
	return protocol.Event{Kind: protocol.KindLog, Text: text}
}

// State 表示一个阶段变化，例如"已启动会话""正在跑测试"。
func State(text, detail string) protocol.Event {
	return protocol.Event{Kind: protocol.KindState, Text: text, Meta: map[string]any{"detail": detail}}
}

// ToolCall 是工具/命令调用。
func ToolCall(name, text string) protocol.Event {
	return protocol.Event{Kind: protocol.KindToolCall, Name: name, Text: text}
}

// ToolOutput 是工具输出摘要。
func ToolOutput(name, text string) protocol.Event {
	return protocol.Event{Kind: protocol.KindToolOutput, Name: name, Text: text}
}

// FileChange 表示某个路径被改动。
func FileChange(path, action string) protocol.Event {
	return protocol.Event{Kind: protocol.KindFileChange, Path: path, Text: action, Meta: map[string]any{"action": action}}
}

// Question 是 Agent 反问，手机端据此展示待回答内容。
func Question(text string) protocol.Event {
	return protocol.Event{Kind: protocol.KindQuestion, Text: text}
}

// Failure 是失败细节事件，终态本身由 task.error 表达。
func Failure(text string) protocol.Event {
	return protocol.Event{Kind: protocol.KindError, Text: text}
}

// UsageEvent 是用量，信风会翻成 task.usage 帧。
func UsageEvent(model string, inputTokens, outputTokens int, cost float64) protocol.Event {
	return protocol.Event{
		Kind: protocol.KindUsage,
		Text: fmt.Sprintf("%s in=%d out=%d", strings.TrimSpace(model), inputTokens, outputTokens),
		Meta: map[string]any{
			"model":         model,
			"input_tokens":  inputTokens,
			"output_tokens": outputTokens,
			"cost_usd":      cost,
		},
	}
}

// ArtifactEvent 是产物，信风会翻成 task.artifact 帧。
func ArtifactEvent(kind, name, path, mime, text string) protocol.Event {
	return protocol.Event{
		Kind: protocol.KindArtifact,
		Name: name,
		Path: path,
		Text: firstLine(text, name),
		Meta: map[string]any{
			"artifact_kind": kind,
			"mime":          mime,
			"text":          text,
		},
	}
}

func firstLine(text, fallback string) string {
	trimmed := strings.TrimSpace(text)
	if trimmed == "" {
		return fallback
	}
	if index := strings.IndexByte(trimmed, '\n'); index > 0 {
		return trimmed[:index]
	}
	return trimmed
}
