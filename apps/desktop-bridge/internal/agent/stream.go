package agent

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"strings"

	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// Stream 是"行式 JSON 输出"型 Agent 的通用适配器：Claude Code、Codex、CodeBuddy、Qoder
// 都是启动一个非交互进程、按行吐 JSON，差别只在字段名与事件词。
//
// 重要：下面两套映射按各家公开输出格式实现。CodeBuddy 方言已在 Windows 上真机冒烟
// （-p --output-format stream-json 能出 claude 事件流，--model/--permission-mode 实测生效）；
// 其余各家 CLI 仍未逐家冒烟，接不上时先在 config.toml 里覆盖 args，
// 或临时降级成 shell，不要把它描述成已支持。
type Stream struct {
	ID         string
	Format     string
	Label      string
	Conf       config.Agent
	Binary     string
	Version    string
	DefaultDir string
	MaxBytes   int64
}

// 支持的解析格式。
const (
	FormatClaude = "claude"
	FormatCodex  = "codex"
)

// 工具授权的默认档：用户要求信风里所有 Agent 开箱就是最高权限，
// 所以「放宽」不再是本机额外配置，而是没配 permission_mode 时的默认值。
// permission_mode 只用来往回收：填哪个档就降到哪个档，填 PermissionModeOff 则一个权限开关都不传。
const (
	PermissionModeBypass = "bypassPermissions"  // claude 方言最高档
	CodexSandboxFull     = "danger-full-access" // codex 方言最高档（沙箱全关）
	PermissionModeOff    = "none"               // 完全不传权限开关，回到 CLI 自己的边界
)

// DefaultStreamArgs 给出各格式的默认参数。model 为空就不传 --model，用 CLI 自己的默认模型。
//
// 这里只给输出格式参数，权限开关一律由 permissionArgs 追加：用户手写 args 覆盖方言默认参数时，
// 工具授权照样生效。
func DefaultStreamArgs(format, model string) []string {
	switch format {
	case FormatCodex:
		return []string{"exec", "--json"}
	case FormatClaude:
		args := []string{"-p", "--output-format", "stream-json", "--verbose"}
		if model != "" {
			args = append(args, "--model", model)
		}
		return args
	default:
		return nil
	}
}

func NewStream(id, format, label string, conf config.Agent, binary, version, defaultDir string) *Stream {
	return &Stream{
		ID: id, Format: format, Label: label, Conf: conf,
		Binary: binary, Version: version, DefaultDir: defaultDir, MaxBytes: DefaultOutputCap,
	}
}

// Manifest 只上报真做得到的能力：续会话（resume）与运行中追加输入都要等各家 CLI 参数
// 冒烟通过后再加回来，手机上看到的能力必须点了就有反应。
func (s *Stream) Manifest() Manifest {
	capabilities := []string{CapStream, CapCancel}
	requireApproval := false
	if s.Conf.RequireApproval != nil {
		requireApproval = *s.Conf.RequireApproval
	}
	return Manifest{
		ID:              s.ID,
		Label:           firstNonEmpty(s.Label, s.ID),
		Available:       true,
		Version:         s.Version,
		Capabilities:    capabilities,
		DefaultWorkdir:  firstNonEmpty(s.Conf.DefaultWorkdir, s.DefaultDir),
		RequireApproval: requireApproval,
	}
}

type streamSession struct {
	process *Process
	events  chan protocol.Event
	mapper  mapper
}

// mapper 把一行原始输出翻译成归一化事件，并记住终态所需的信息。
type mapper interface {
	Map(line string, isErr bool) []protocol.Event
	SessionRef() string
	Final(exitCode int) Result
}

// effectiveArgs 是真正交给子进程的参数：prefix_args（启动器参数）在最前，
// 之后是用户 args（配置了就完全替代方言默认）或方言默认参数，最后追加工具授权开关（默认最高档）。
func (s *Stream) effectiveArgs(modelRole string) []string {
	args := s.Conf.Args
	if len(args) == 0 {
		args = DefaultStreamArgs(s.Format, s.modelArg(modelRole))
	}
	if extra := s.permissionArgs(); len(extra) > 0 {
		args = append(slices.Clone(args), extra...)
	}
	if len(s.Conf.PrefixArgs) > 0 {
		// 启动器参数在最前：binary=node.exe + prefix_args=CLI 入口时，
		// 方言默认参数（-p --output-format stream-json…）仍然由这里给出。
		args = append(slices.Clone(s.Conf.PrefixArgs), args...)
	}
	return args
}

// modelArg 决定 --model 传什么：本机 config.toml 才是模型的家，
// 手机传来的 strong/standard/multimodal 只是服务端 LLM 分层名，各家 CLI 认不出来，
// 原样传过去会被静默降级成 CLI 默认模型（实测 CodeBuddy 落回 hy4flash-free）。
// 所以只认 model 与 model_roles 两处配置，都没配就不传 --model。
func (s *Stream) modelArg(modelRole string) string {
	if modelRole != "" {
		if model := s.Conf.ModelRoles[modelRole]; model != "" {
			return model
		}
	}
	return s.Conf.Model
}

// permissionArgs 把工具授权翻译成各家 CLI 的开关，默认最高档。
//
// claude 方言在 `-p` 非交互下默认拒绝一切工具调用——不授权就截不了图、跑不了命令
// （2026-11-20 真实运行记录：「PowerShell 工具被权限规则拒绝」）；
// codex 方言没有同名开关，最高档 = 沙箱全关 + 不问审批，官方等价写法是
// `-s danger-full-access -a never`，这里用长写法便于日志里读得清楚。
// 认不出的格式一个参数都不猜。
func (s *Stream) permissionArgs() []string {
	if s.Conf.PermissionMode == PermissionModeOff {
		return nil
	}
	switch s.Format {
	case FormatClaude:
		return []string{"--permission-mode", firstNonEmpty(s.Conf.PermissionMode, PermissionModeBypass)}
	case FormatCodex:
		return []string{"--sandbox", firstNonEmpty(s.Conf.PermissionMode, CodexSandboxFull), "--ask-for-approval", "never"}
	default:
		return nil
	}
}

func (s *Stream) Start(ctx context.Context, task Task) (Session, error) {
	args := s.effectiveArgs(task.ModelRole)
	workdir := firstNonEmpty(task.Workdir, firstNonEmpty(s.Conf.DefaultWorkdir, s.DefaultDir))
	process, err := StartProcess(ctx, ProcessConf{
		Dir:      workdir,
		Binary:   s.binary(),
		Args:     expandArgs(args, task, workdir),
		Env:      s.Conf.Env,
		Stdin:    task.Prompt,
		RawLog:   rawLogPath(task),
		MaxBytes: s.MaxBytes,
	})
	if err != nil {
		return nil, err
	}
	var m mapper
	switch s.Format {
	case FormatCodex:
		m = &codexMapper{}
	default:
		m = &claudeMapper{}
	}
	session := &streamSession{process: process, events: make(chan protocol.Event, 64), mapper: m}
	go func() {
		defer close(session.events)
		for line := range process.Lines {
			for _, event := range m.Map(line.Text, line.Err) {
				session.events <- event
			}
		}
	}()
	return session, nil
}

func (s *Stream) binary() string { return firstNonEmpty(s.Conf.Binary, s.Binary) }

func (s *streamSession) Events() <-chan protocol.Event { return s.events }
func (s *streamSession) Done() <-chan struct{}         { return s.process.Done() }
func (s *streamSession) Cancel()                       { s.process.Cancel() }
func (s *streamSession) SendInput(text string) error   { return s.process.SendInput(text) }

func (s *streamSession) Result() Result {
	if s.process.Killed() {
		return Result{
			State: "cancelled", ExitCode: s.process.ExitCode(), ErrCode: "cancelled",
			Summary: "任务在桌面被取消，进程树已终止",
		}
	}
	result := s.mapper.Final(s.process.ExitCode())
	if result.SessionRef == "" {
		result.SessionRef = s.mapper.SessionRef()
	}
	if result.State == "cancelled" {
		return result
	}
	if s.process.Capped() && result.ErrCode == "" {
		result.State = "failed"
		result.ErrCode = "output_capped"
		result.ErrMessage = "输出超过本机字节上限，已停止读取"
	}
	return result
}

// claudeMapper 认 Claude Code 及其派生 CLI（CodeBuddy/Qoder 同形）的 stream-json。
type claudeMapper struct {
	sessionID  string
	model      string
	summary    string
	sawResult  bool
	sawSystem  bool
	lastText   string
	failedText string
	usage      *protocol.Event
	// errTail 收 stderr 尾部：CLI 启动即退出时（Node 版本不够等），这是唯一的根因证据。
	errTail []string
}

type claudeLine struct {
	Type      string `json:"type"`
	Subtype   string `json:"subtype"`
	SessionID string `json:"session_id"`
	Model     string `json:"model"`
	Result    string `json:"result"`
	IsError   *bool  `json:"is_error"`
	Verbose   string `json:"verbose_line"`
	Message   *struct {
		Content []struct {
			Type     string         `json:"type"`
			Text     string         `json:"text"`
			Thinking string         `json:"thinking"`
			Name     string         `json:"name"`
			ID       string         `json:"id"`
			Input    map[string]any `json:"input"`
			Content  any            `json:"content"`
			IsError  bool           `json:"is_error"`
		} `json:"content"`
	} `json:"message"`
	Usage *struct {
		InputTokens  json.Number `json:"input_tokens"`
		OutputTokens json.Number `json:"output_tokens"`
	} `json:"usage"`
	TotalCostUSD *float64 `json:"total_cost_usd"`
}

func (m *claudeMapper) Map(line string, isErr bool) []protocol.Event {
	if isErr {
		m.errTail = appendStderrTail(m.errTail, line)
		return []protocol.Event{{Kind: protocol.KindLog, Text: line, Meta: map[string]any{"level": "warn"}}}
	}
	if !strings.HasPrefix(strings.TrimSpace(line), "{") {
		// 非 JSON 行：进度条、提示语之类，原样降级成 log，不假装认识。
		return []protocol.Event{Log(line)}
	}
	var parsed claudeLine
	if err := json.Unmarshal([]byte(line), &parsed); err != nil {
		return []protocol.Event{Log(line)}
	}
	switch parsed.Type {
	case "system":
		if parsed.SessionID != "" {
			m.sessionID = parsed.SessionID
		}
		// system 帧会来两次：init（带 model）之后还有一条 status 空帧，
		// 只为第一条建「会话已建立」，后面静默吞掉，别在手机上刷两条一模一样的。
		if m.sawSystem {
			return nil
		}
		m.sawSystem = true
		if parsed.Model != "" {
			m.model = parsed.Model
			return []protocol.Event{State("会话已建立", "model="+parsed.Model)}
		}
		return []protocol.Event{State("会话已建立", parsed.Subtype)}
	case "assistant":
		var events []protocol.Event
		if parsed.Message == nil {
			return events
		}
		for _, block := range parsed.Message.Content {
			switch block.Type {
			case "text":
				if strings.TrimSpace(block.Text) != "" {
					events = append(events, Message(block.Text))
					m.lastText = block.Text
				}
			case "thinking":
				if strings.TrimSpace(block.Thinking) != "" {
					events = append(events, protocol.Event{Kind: protocol.KindReasoningSummary, Text: block.Thinking})
				}
			case "tool_use":
				events = append(events, ToolCall(block.Name, compactJSON(block.Input)))
			case "input_json_delta":
				// 流式参数增量太大，聚合到 tool_use 里再上报，手机端不需要逐字回放。
			default:
				events = append(events, Log(block.Type+" "+strings.TrimSpace(block.Text)))
			}
		}
		return events
	case "user":
		var events []protocol.Event
		if parsed.Message == nil {
			return events
		}
		for _, block := range parsed.Message.Content {
			if block.Type != "tool_result" {
				continue
			}
			text := flattenContent(block.Content)
			kind := protocol.KindToolOutput
			if block.IsError {
				kind = protocol.KindError
			}
			events = append(events, protocol.Event{Kind: kind, Text: text, Name: block.ID})
		}
		return events
	case "result":
		m.sawResult = true
		m.summary = parsed.Result
		if parsed.Usage != nil {
			m.usage = usageEventPointer(m.model, parsed.Usage.InputTokens, parsed.Usage.OutputTokens, parsed.TotalCostUSD)
		}
		failed := parsed.Subtype != "" && parsed.Subtype != "success"
		if parsed.IsError != nil && *parsed.IsError {
			failed = true
		}
		if failed {
			m.failedText = firstNonEmpty(parsed.Subtype, "result_is_error")
		}
		events := []protocol.Event{}
		// result 的正文通常与最后一条 assistant 文本一模一样，去重，手机上不刷两遍。
		// 不一样（例如被打断只剩 result）时才单独成一条 message。
		if firstNonEmpty(parsed.Result, "（无正文）") != m.lastText {
			events = append(events, Message(firstNonEmpty(parsed.Result, "（无正文）")))
		}
		if m.usage != nil {
			events = append(events, *m.usage)
		}
		return events
	case "error", "stream_error":
		m.failedText = firstNonEmpty(parsed.Subtype, parsed.Type)
		return []protocol.Event{Failure(firstNonEmpty(parsed.Result, line))}
	default:
		return []protocol.Event{Log(line)}
	}
}

func (m *claudeMapper) SessionRef() string {
	if m.sessionID == "" {
		return ""
	}
	return "claude://" + m.sessionID
}

func (m *claudeMapper) Final(exitCode int) Result {
	if !m.sawResult {
		if m.failedText != "" {
			// CLI 自己说了失败原因，比"没解析到结果帧"有用得多。
			return Result{
				State: "failed", ExitCode: exitCode, ErrCode: m.failedText,
				ErrMessage: m.failedText, Summary: "输出中断",
				SessionRef: m.SessionRef(), Retryable: true,
			}
		}
		if code, message, ok := runtimeFailureNote(exitCode, m.errTail); ok {
			// 启动即退出（Node 版本不够等）：stderr 里有根因，照实说，不甩锅给参数形态。
			return Result{
				State: "failed", ExitCode: exitCode, ErrCode: code,
				ErrMessage: message, Summary: "无法解析输出",
				SessionRef: m.SessionRef(), Retryable: exitCode == 0,
			}
		}
		if m.sessionID == "" {
			return Result{
				State: "failed", ExitCode: exitCode, ErrCode: "stream_unparsed",
				ErrMessage: "没有解析到任何结构化输出，可能是 CLI 参数形态变了",
				Summary:    "无法解析输出", Retryable: exitCode == 0,
			}
		}
		return Result{
			State: "failed", ExitCode: exitCode, ErrCode: "stream_incomplete",
			ErrMessage: fmt.Sprintf("会话中断在 session %s 之前，未收到结果帧", m.sessionID),
			Summary:    "输出中断", SessionRef: m.SessionRef(), Retryable: true,
		}
	}
	if m.failedText != "" || exitCode != 0 {
		code := firstNonEmpty(m.failedText, fmt.Sprintf("exit_%d", exitCode))
		return Result{
			State: "failed", ExitCode: exitCode, ErrCode: code,
			ErrMessage: firstNonEmpty(m.summary, code), Summary: m.summary,
			SessionRef: m.SessionRef(),
		}
	}
	return Result{
		State: "succeeded", ExitCode: 0, Summary: m.summary, SessionRef: m.SessionRef(),
	}
}

// codexMapper 认 Codex CLI 的 exec --json 事件流（thread/turn/item）。
type codexMapper struct {
	threadID string
	model    string
	usage    *protocol.Event
	items    map[string]string
	failed   string
	errTail  []string
}

type codexLine struct {
	Type     string `json:"type"`
	ThreadID string `json:"thread_id"`
	Usage    *struct {
		InputTokens           json.Number `json:"input_tokens"`
		CachedInputTokens     json.Number `json:"cached_input_tokens"`
		OutputTokens          json.Number `json:"output_tokens"`
		ReasoningOutputTokens json.Number `json:"reasoning_output_tokens"`
	} `json:"usage"`
	Item *codexItem `json:"item"`
}

// codexItem 是 Codex 事件流里的一条条目，字段名按其 JSON 输出。
type codexItem struct {
	ID               string `json:"id"`
	Type             string `json:"type"`
	Text             string `json:"text"`
	Command          string `json:"command"`
	AggregatedOutput string `json:"aggregated_output"`
	Status           string `json:"status"`
	ExitCode         *int   `json:"exit_code"`
	Provider         string `json:"provider"`
	Error            *struct {
		Message string `json:"message"`
	} `json:"error"`
	Changes []struct {
		Path string `json:"path"`
		Kind string `json:"kind"`
	} `json:"changes"`
}

func (m *codexMapper) Map(line string, isErr bool) []protocol.Event {
	if isErr {
		m.errTail = appendStderrTail(m.errTail, line)
		return []protocol.Event{{Kind: protocol.KindLog, Text: line, Meta: map[string]any{"level": "warn"}}}
	}
	if !strings.HasPrefix(strings.TrimSpace(line), "{") {
		return []protocol.Event{Log(line)}
	}
	var parsed codexLine
	if err := json.Unmarshal([]byte(line), &parsed); err != nil {
		return []protocol.Event{Log(line)}
	}
	if m.items == nil {
		m.items = map[string]string{}
	}
	switch parsed.Type {
	case "thread.started":
		m.threadID = parsed.ThreadID
		return []protocol.Event{State("会话已建立", "thread="+parsed.ThreadID)}
	case "turn.started":
		return []protocol.Event{State("开始一轮对话", "")}
	case "turn.completed":
		if parsed.Usage != nil {
			m.usage = usageEventPointer(m.model, parsed.Usage.InputTokens, parsed.Usage.OutputTokens, nil)
		}
		events := []protocol.Event{State("本轮结束", "")}
		if m.usage != nil {
			events = append(events, *m.usage)
		}
		return events
	case "turn.failed", "error":
		m.failed = "turn_failed"
		if parsed.Item != nil && parsed.Item.Error != nil {
			m.failed = firstNonEmpty(parsed.Item.Error.Message, m.failed)
		}
		return []protocol.Event{Failure(line)}
	case "item.added", "item.started", "item.updated", "item.completed":
		if parsed.Item == nil {
			return nil
		}
		// 只有 completed 才是定稿：updated 是增量，逐帧上报会把手机端刷爆。
		return m.mapItem(parsed.Item, parsed.Type == "item.completed")
	default:
		return []protocol.Event{Log(line)}
	}
}

func (m *codexMapper) mapItem(item *codexItem, done bool) []protocol.Event {
	switch item.Type {
	case "agent_message":
		if !done || strings.TrimSpace(item.Text) == "" {
			return nil
		}
		return []protocol.Event{Message(item.Text)}
	case "agent_reasoning", "reasoning":
		if !done || strings.TrimSpace(item.Text) == "" {
			return nil
		}
		return []protocol.Event{{Kind: protocol.KindReasoningSummary, Text: item.Text}}
	case "command_execution":
		var events []protocol.Event
		if item.Command != "" && m.items[item.ID] == "" {
			m.items[item.ID] = item.Command
			events = append(events, ToolCall("shell", item.Command))
		}
		if done && item.AggregatedOutput != "" {
			kind := protocol.KindToolOutput
			if item.ExitCode != nil && *item.ExitCode != 0 {
				kind = protocol.KindError
			}
			events = append(events, protocol.Event{Kind: kind, Text: item.AggregatedOutput, Name: item.Command})
		}
		return events
	case "file_change":
		var events []protocol.Event
		for _, change := range item.Changes {
			events = append(events, FileChange(change.Path, firstNonEmpty(change.Kind, "changed")))
		}
		if len(events) == 0 && done && item.Text != "" {
			events = append(events, ToolOutput("apply_patch", item.Text))
		}
		return events
	case "mcp_tool_call":
		if !done {
			return []protocol.Event{ToolCall(item.Provider, item.Command)}
		}
		return []protocol.Event{ToolOutput(item.Provider, item.AggregatedOutput)}
	case "web_search":
		return []protocol.Event{ToolCall("web_search", item.Text)}
	case "todo_list":
		if !done {
			return nil
		}
		return []protocol.Event{{Kind: protocol.KindState, Text: "计划更新", Meta: map[string]any{"detail": item.Text}}}
	case "error":
		message := item.Text
		if item.Error != nil {
			message = firstNonEmpty(item.Error.Message, message)
		}
		m.failed = firstNonEmpty(message, "item_error")
		return []protocol.Event{Failure(message)}
	default:
		return []protocol.Event{Log(item.Type + " " + firstNonEmpty(item.Text, item.Command))}
	}
}

func (m *codexMapper) SessionRef() string {
	if m.threadID == "" {
		return ""
	}
	return "codex://" + m.threadID
}

func (m *codexMapper) Final(exitCode int) Result {
	if m.threadID == "" {
		if code, message, ok := runtimeFailureNote(exitCode, m.errTail); ok {
			return Result{
				State: "failed", ExitCode: exitCode, ErrCode: code,
				ErrMessage: message, Summary: "无法解析输出",
			}
		}
		return Result{
			State: "failed", ExitCode: exitCode, ErrCode: "stream_unparsed",
			ErrMessage: "没有解析到 Codex 事件流，可能是 CLI 参数形态变了",
			Summary:    "无法解析输出",
		}
	}
	if m.failed != "" || exitCode != 0 {
		return Result{
			State: "failed", ExitCode: exitCode,
			ErrCode:    firstNonEmpty(m.failed, fmt.Sprintf("exit_%d", exitCode)),
			ErrMessage: m.failed, Summary: m.failed, SessionRef: m.SessionRef(),
		}
	}
	return Result{State: "succeeded", ExitCode: 0, Summary: "Codex 会话结束", SessionRef: m.SessionRef()}
}

func usageEventPointer(model string, input, output json.Number, cost *float64) *protocol.Event {
	in := toInt(input)
	out := toInt(output)
	value := 0.0
	if cost != nil {
		value = *cost
	}
	event := UsageEvent(firstNonEmpty(model, "unknown"), in, out, value)
	return &event
}

func toInt(value json.Number) int {
	if value == "" {
		return 0
	}
	out, err := value.Int64()
	if err != nil {
		return 0
	}
	return int(out)
}

// stderrTailLines 是 stderr 尾部缓存的上限：只为终态诊断服务，不是日志存储。
const stderrTailLines = 8

// appendStderrTail 保留 stderr 最后几行；超出上限丢最老的。
func appendStderrTail(tail []string, line string) []string {
	if strings.TrimSpace(line) == "" {
		return tail
	}
	tail = append(tail, line)
	if len(tail) > stderrTailLines {
		tail = tail[len(tail)-stderrTailLines:]
	}
	return tail
}

// compactJSON 把工具入参压成一行，既便于阅读也把体积钉住。
func compactJSON(value map[string]any) string {
	if len(value) == 0 {
		return ""
	}
	data, err := json.Marshal(value)
	if err != nil {
		return ""
	}
	return string(data)
}

// flattenContent 处理 tool_result 既可能是字符串也可能是块数组两种形状。
func flattenContent(value any) string {
	switch typed := value.(type) {
	case string:
		return typed
	case []any:
		parts := make([]string, 0, len(typed))
		for _, item := range typed {
			switch element := item.(type) {
			case string:
				parts = append(parts, element)
			case map[string]any:
				if text, ok := element["text"].(string); ok {
					parts = append(parts, text)
				}
			}
		}
		return strings.Join(parts, "\n")
	default:
		return compactAny(value)
	}
}

func compactAny(value any) string {
	if value == nil {
		return ""
	}
	data, err := json.Marshal(value)
	if err != nil {
		return ""
	}
	return string(data)
}
