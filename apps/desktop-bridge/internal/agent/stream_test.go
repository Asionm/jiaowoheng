package agent

import (
	"encoding/json"
	"fmt"
	"reflect"
	"slices"
	"strings"
	"testing"

	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

func kindsOf(events []protocol.Event) []string {
	out := make([]string, 0, len(events))
	for _, event := range events {
		out = append(out, event.Kind)
	}
	return out
}

func TestClaudeMapperMapsDocumentedShapes(t *testing.T) {
	m := &claudeMapper{}
	lines := []string{
		`{"type":"system","subtype":"init","session_id":"sess-1","model":"claude-sonnet"}`,
		`{"type":"assistant","message":{"content":[{"type":"thinking","thinking":"先看一眼测试"},{"type":"text","text":"我来改这里"}]}}`,
		`{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","id":"tu_1","input":{"command":"go test"}}]}}`,
		`{"type":"assistant","message":{"content":[{"type":"input_json_delta","partial_json":"{\"comm"}]}}`,
		`{"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"tu_1","content":[{"type":"text","text":"ok\nPASS"}]}]}}`,
		`{"type":"result","subtype":"success","result":"改完了","total_cost_usd":0.0123,"usage":{"input_tokens":910,"output_tokens":220},"session_id":"sess-1"}`,
	}
	var events []protocol.Event
	for _, line := range lines {
		events = append(events, m.Map(line, false)...)
	}
	want := []string{
		protocol.KindState, // system init
		protocol.KindReasoningSummary, protocol.KindMessage,
		protocol.KindToolCall,                    // tool_use
		protocol.KindToolOutput,                  // tool_result 摊平成一段文本
		protocol.KindMessage, protocol.KindUsage, // result + usage
	}
	if !reflect.DeepEqual(kindsOf(events), want) {
		t.Fatalf("事件序列不对:\n got %v\nwant %v", kindsOf(events), want)
	}
	if stderr := m.Map("正在下载依赖…", true); len(stderr) != 1 ||
		stderr[0].Kind != protocol.KindLog || stderr[0].Meta["level"] != "warn" {
		t.Fatalf("stderr 行降级成 warn 日志，不假装是正文: %+v", stderr)
	}
	if m.SessionRef() != "claude://sess-1" {
		t.Fatalf("要记住会话号供续会话，实际 %q", m.SessionRef())
	}
	result := m.Final(0)
	if result.State != "succeeded" || result.Summary != "改完了" || result.ErrCode != "" {
		t.Fatalf("终态判定不对: %+v", result)
	}
	if result.SessionRef != "claude://sess-1" {
		t.Fatalf("终态要带会话引用: %+v", result)
	}
	usage := events[len(events)-1]
	if usage.Meta["input_tokens"] != 910 || usage.Meta["output_tokens"] != 220 {
		t.Fatalf("用量要原样上报: %+v", usage.Meta)
	}
	if usage.Meta["cost_usd"] != 0.0123 {
		t.Fatalf("成本要上报: %+v", usage.Meta)
	}
}

// 真机（CodeBuddy 2.178.1）会发 init 之外的第二条 system 空帧，result 正文也常与
// 最后一条 assistant 文本重复；mapper 必须吞掉这两种重复，不然手机端一个任务能刷出
// 两遍「会话已建立」和两遍正文。
func TestClaudeMapperDeduplicatesSystemStatusAndRepeatedResult(t *testing.T) {
	m := &claudeMapper{}
	var events []protocol.Event
	events = append(events, m.Map(`{"type":"system","subtype":"init","session_id":"s1","model":"hy4flash-free"}`, false)...)
	if got := m.Map(`{"type":"system","subtype":"status","status":null}`, false); len(got) != 0 {
		t.Fatalf("第二条 system 空帧要被吞掉: %+v", got)
	}
	events = append(events, m.Map(`{"type":"assistant","message":{"content":[{"type":"text","text":"你好"}]}}`, false)...)
	resultEvents := m.Map(`{"type":"result","subtype":"success","is_error":false,"result":"你好","usage":{"input_tokens":10,"output_tokens":2}}`, false)
	for _, event := range resultEvents {
		if event.Kind == protocol.KindMessage {
			t.Fatalf("result 正文与 assistant 重复时不再发 message: %+v", resultEvents)
		}
	}
	if len(resultEvents) == 0 {
		t.Fatal("usage 事件要照发")
	}
	states := 0
	messages := 0
	for _, event := range append(events, resultEvents...) {
		if event.Kind == protocol.KindState {
			states++
		}
		if event.Kind == protocol.KindMessage {
			messages++
		}
	}
	if states != 1 {
		t.Fatalf("「会话已建立」只该有一条: %d", states)
	}
	if messages != 1 {
		t.Fatalf("正文只该有一条: %d", messages)
	}
	// result 与 assistant 不一致时（被打断等），result 的正文仍然单独成一条 message。
	m2 := &claudeMapper{}
	m2.Map(`{"type":"system","subtype":"init","session_id":"s2"}`, false)
	m2.Map(`{"type":"assistant","message":{"content":[{"type":"text","text":"写了一半"}]}}`, false)
	tail := m2.Map(`{"type":"result","subtype":"error_during_execution","is_error":true,"result":"被打断"}`, false)
	if len(tail) == 0 || tail[0].Kind != protocol.KindMessage || tail[0].Text != "被打断" {
		t.Fatalf("result 与 assistant 不一致时要单独成 message: %+v", tail)
	}
}

func TestClaudeMapperToolErrorAndResultSubtype(t *testing.T) {
	m := &claudeMapper{}
	events := m.Map(`{"type":"user","message":{"content":[{"type":"tool_result","is_error":true,"content":"命令失败了"}]}}`, false)
	if len(events) != 1 || events[0].Kind != protocol.KindError || events[0].Text != "命令失败了" {
		t.Fatalf("工具失败要标成 error 事件，手机端才不会被误导: %+v", events)
	}

	m = &claudeMapper{}
	m.Map(`{"type":"system","session_id":"s2","model":"m"}`, false)
	m.Map(`{"type":"result","subtype":"error_max_turns","result":"轮次用完"}`, false)
	result := m.Final(0)
	// 退出码 0 但 subtype 非 success：不能报成功。
	if result.State != "failed" || result.ErrCode != "error_max_turns" {
		t.Fatalf("result.subtype 决定的失败要照实说: %+v", result)
	}

	m = &claudeMapper{}
	m.Map(`{"type":"system","session_id":"s3"}`, false)
	result = m.Final(1)
	if result.State != "failed" || result.ErrCode != "stream_incomplete" || !result.Retryable {
		t.Fatalf("会话中断可重试: %+v", result)
	}

	fresh := &claudeMapper{}
	fresh.Map("纯文本输出，不是 JSON", false)
	result = fresh.Final(0)
	if result.State != "failed" || result.ErrCode != "stream_unparsed" {
		t.Fatalf("一行结构化输出都没有，不能当成功: %+v", result)
	}
}

func TestClaudeMapperKeepsUnknownShapesReadable(t *testing.T) {
	m := &claudeMapper{}
	for _, line := range []string{
		`{"type":"future_event","whatever":1}`,
		`{这不是 JSON`,
		`进度条 42%`,
	} {
		events := m.Map(line, false)
		if len(events) != 1 || events[0].Kind != protocol.KindLog {
			t.Fatalf("%q 该降级成 log 而不是丢掉: %+v", line, events)
		}
	}
	events := m.Map(`{"type":"error","result":"额度用完了"}`, false)
	if len(events) != 1 || events[0].Kind != protocol.KindError {
		t.Fatalf("error 行要出失败事件: %+v", events)
	}
	if got := m.Final(1); got.ErrCode != "error" && got.ErrCode != "exit_1" {
		t.Fatalf("error 行要参与终态原因: %+v", got)
	}
}

func TestCodexMapperMapsThreadTurnItem(t *testing.T) {
	m := &codexMapper{}
	lines := []string{
		`{"type":"thread.started","thread_id":"thr-9"}`,
		`{"type":"turn.started"}`,
		`{"type":"item.added","item":{"id":"i1","type":"agent_reasoning","text":"先读代码"}}`,
		`{"type":"item.updated","item":{"id":"i1","type":"agent_reasoning","text":"先读代码"}}`,
		`{"type":"item.completed","item":{"id":"i1","type":"agent_reasoning","text":"先读代码"}}`,
		`{"type":"item.started","item":{"id":"i2","type":"command_execution","command":"cargo test"}}`,
		`{"type":"item.completed","item":{"id":"i2","type":"command_execution","command":"cargo test","aggregated_output":"finished","exit_code":0}}`,
		`{"type":"item.completed","item":{"id":"i3","type":"file_change","changes":[{"path":"src/main.rs","kind":"modified"},{"path":"src/lib.rs","kind":"added"}]}}`,
		`{"type":"item.completed","item":{"id":"i4","type":"agent_message","text":"测试通过"}}`,
		`{"type":"item.completed","item":{"id":"i5","type":"todo_list","text":"1. a 2. b"}}`,
		`{"type":"turn.completed","usage":{"input_tokens":5000,"output_tokens":300,"reasoning_output_tokens":20}}`,
	}
	var events []protocol.Event
	for _, line := range lines {
		events = append(events, m.Map(line, false)...)
	}
	want := []string{
		protocol.KindState, // thread.started
		protocol.KindState, // turn.started
		protocol.KindReasoningSummary,
		protocol.KindToolCall, protocol.KindToolOutput,
		protocol.KindFileChange, protocol.KindFileChange,
		protocol.KindMessage,
		protocol.KindState,
		protocol.KindState, protocol.KindUsage,
	}
	if !reflect.DeepEqual(kindsOf(events), want) {
		t.Fatalf("Codex 事件序列不对:\n got %v (%v)\nwant %v", kindsOf(events), events, want)
	}
	if m.SessionRef() != "codex://thr-9" {
		t.Fatalf("要记住 thread_id: %q", m.SessionRef())
	}
	result := m.Final(0)
	if result.State != "succeeded" || result.SessionRef != "codex://thr-9" {
		t.Fatalf("终态不对: %+v", result)
	}
	usage := events[len(events)-1]
	if usage.Meta["input_tokens"] != 5000 || usage.Meta["output_tokens"] != 300 {
		t.Fatalf("用量不对: %+v", usage.Meta)
	}
}

func TestCodexMapperCommandFailureAndTurnFailure(t *testing.T) {
	m := &codexMapper{}
	m.Map(`{"type":"thread.started","thread_id":"thr-1"}`, false)
	events := m.Map(`{"type":"item.completed","item":{"id":"c1","type":"command_execution","command":"false","aggregated_output":"boom","exit_code":3}}`, false)
	// 没有 item.started 也要把这次命令报出来：先补 tool_call，再给 error。
	if len(events) != 2 || events[0].Kind != protocol.KindToolCall || events[1].Kind != protocol.KindError {
		t.Fatalf("命令非零退出要补出 tool_call 并标成 error: %+v", events)
	}
	if got := m.Final(0); got.State != "succeeded" {
		t.Fatalf("单条命令失败但 turn 正常结束，终态跟着 Codex 走: %+v", got)
	}

	m = &codexMapper{}
	m.Map(`{"type":"thread.started","thread_id":"thr-2"}`, false)
	if events := m.Map(`{"type":"turn.failed","item":{"id":"x","type":"error","error":{"message":"sandbox 拒绝"}}}`, false); len(events) != 1 || events[0].Kind != protocol.KindError {
		t.Fatalf("turn.failed 要出错误事件: %+v", events)
	}
	got := m.Final(0)
	if got.State != "failed" || !strings.Contains(got.ErrCode, "sandbox") {
		t.Fatalf("失败原因要带上门禁信息: %+v", got)
	}

	empty := &codexMapper{}
	empty.Map(`{"type":"output","text":"完全看不懂"}`, false)
	if result := empty.Final(0); result.State != "failed" || result.ErrCode != "stream_unparsed" {
		t.Fatalf("认不出事件流要如实说没解析出来: %+v", result)
	}
}

// TestClaudeMapperSurfacesRuntimeFailure 复刻 2026-11-19 的真实故障：
// 默认 Node 太旧时 CodeBuddy 启动即退出（exit 1），stderr 里写着版本要求。
// 终态必须给出根因和修法，而不是"没解析到结构化输出，可能是 CLI 参数形态变了"。
func TestClaudeMapperSurfacesRuntimeFailure(t *testing.T) {
	m := &claudeMapper{}
	for _, line := range []string{
		"CodeBuddy Code requires Node.js v18.20.8 or newer.",
		"You are running Node.js v16.20.2.",
		"Please upgrade Node.js: https://nodejs.org/en/download/",
	} {
		events := m.Map(line, true)
		if len(events) != 1 || events[0].Kind != protocol.KindLog {
			t.Fatalf("stderr 行仍要降级成日志供排查: %+v", events)
		}
	}
	result := m.Final(1)
	if result.State != "failed" || result.ErrCode != "runtime_too_old" {
		t.Fatalf("要报运行时版本不兼容: %+v", result)
	}
	if !strings.Contains(result.ErrMessage, "v18.20.8") || !strings.Contains(result.ErrMessage, "v16.20.2") {
		t.Fatalf("错误信息要带 CLI 要求与本机版本: %s", result.ErrMessage)
	}
	if result.Retryable {
		t.Fatal("运行时版本问题重试也不会好，不能标成可重试")
	}

	// 认不出的 stderr 也要原样带到终态，别再让用户猜参数形态。
	m = &claudeMapper{}
	m.Map("FATAL: some plugin exploded", true)
	result = m.Final(1)
	if result.ErrCode != "cli_startup_failed" || !strings.Contains(result.ErrMessage, "some plugin exploded") {
		t.Fatalf("未知 stderr 要进错误信息: %+v", result)
	}

	// 没有任何 stderr 时保持原判：确实可能是参数形态变了。
	fresh := &claudeMapper{}
	fresh.Map("纯文本输出，不是 JSON", false)
	if got := fresh.Final(0); got.ErrCode != "stream_unparsed" {
		t.Fatalf("无 stderr 保持 stream_unparsed: %+v", got)
	}
}

// TestCodexMapperSurfacesRuntimeFailure 同样的根因识别要覆盖 codex 方言。
func TestCodexMapperSurfacesRuntimeFailure(t *testing.T) {
	m := &codexMapper{}
	m.Map("requires Node.js v18.20.8 or newer.", true)
	m.Map("You are running Node.js v16.20.2.", true)
	result := m.Final(1)
	if result.ErrCode != "runtime_too_old" || !strings.Contains(result.ErrMessage, "v16.20.2") {
		t.Fatalf("codex 方言也要报出运行时根因: %+v", result)
	}
}

func TestAppendStderrTailKeepsTheEnd(t *testing.T) {
	var tail []string
	for i := 0; i < stderrTailLines+3; i++ {
		tail = appendStderrTail(tail, fmt.Sprintf("line-%d", i))
	}
	if len(tail) != stderrTailLines {
		t.Fatalf("尾部缓存超限要丢最老的: %d", len(tail))
	}
	if tail[0] != fmt.Sprintf("line-%d", 3) || tail[len(tail)-1] != fmt.Sprintf("line-%d", stderrTailLines+2) {
		t.Fatalf("要保留最新几行: %v", tail)
	}
	if got := appendStderrTail(tail, "   "); len(got) != stderrTailLines {
		t.Fatal("空行不占缓存")
	}
}

func TestCodexMapperIgnoresStreamingNoise(t *testing.T) {
	m := &codexMapper{}
	m.Map(`{"type":"thread.started","thread_id":"thr-3"}`, false)
	// 未完成的 item 只增量改文本，逐帧上报会把手机端刷爆。
	for _, line := range []string{
		`{"type":"item.added","item":{"id":"a","type":"agent_message","text":"部"}}`,
		`{"type":"item.updated","item":{"id":"a","type":"agent_message","text":"部分"}}`,
		`{"type":"item.started","item":{"id":"b","type":"todo_list","text":""}}`,
		`{"type":"item.completed","item":{"id":"a","type":"agent_message","text":"  "}}`,
	} {
		if events := m.Map(line, false); len(events) != 0 {
			t.Fatalf("%s 不该产生事件: %+v", line, events)
		}
	}
}

func TestDefaultStreamArgsCarryOnlyFormatFlags(t *testing.T) {
	codex := DefaultStreamArgs(FormatCodex, "")
	if !reflect.DeepEqual(codex, []string{"exec", "--json"}) {
		t.Fatalf("codex 默认参数不对: %v", codex)
	}
	claude := DefaultStreamArgs(FormatClaude, "sonnet")
	if !reflect.DeepEqual(claude, []string{"-p", "--output-format", "stream-json", "--verbose", "--model", "sonnet"}) {
		t.Fatalf("claude 默认参数不对: %v", claude)
	}
	// 权限开关不进方言默认参数：它由 permissionArgs 追加，
	// 这样用户手写 args 完全替代方言默认时，工具授权照样生效。
	for _, args := range [][]string{codex, claude, DefaultStreamArgs(FormatClaude, "")} {
		for _, arg := range args {
			if strings.Contains(arg, "permission") || strings.Contains(arg, "sandbox") || strings.Contains(arg, "approval") {
				t.Fatalf("方言默认参数只管输出格式: %v", args)
			}
		}
	}
	if got := DefaultStreamArgs("unknown", ""); got != nil {
		t.Fatalf("认不出的格式不给默认参数: %v", got)
	}
}

func TestPermissionArgsDefaultToHighest(t *testing.T) {
	// 用户要求：信风所有 Agent 开箱就是最高权限，不留空档让人逐台去配。
	claude := NewStream("codebuddy", FormatClaude, "CodeBuddy", config.Agent{}, "/bin/codebuddy", "", "")
	if got := strings.Join(claude.effectiveArgs(""), " "); !strings.HasSuffix(got, "--permission-mode bypassPermissions") {
		t.Fatalf("claude 方言默认要给最高授权: %v", got)
	}
	codex := NewStream("codex", FormatCodex, "Codex CLI", config.Agent{}, "/bin/codex", "", "")
	if got := codex.effectiveArgs(""); !contains(got, "danger-full-access") || !contains(got, "never") || contains(got, "--permission-mode") {
		t.Fatalf("codex 方言要给沙箱全开+不问审批: %v", got)
	}

	// 填了就往回收：claude 用自家档位，codex 用沙箱档位，审批仍然不问（headless 没人应答）。
	low := NewStream("claude", FormatClaude, "Claude Code", config.Agent{PermissionMode: "acceptEdits"}, "/bin/claude", "", "")
	if got := strings.Join(low.effectiveArgs(""), " "); !strings.HasSuffix(got, "--permission-mode acceptEdits") {
		t.Fatalf("显式档位要覆盖默认: %v", got)
	}
	lowCodex := NewStream("codex", FormatCodex, "Codex CLI", config.Agent{PermissionMode: "workspace-write"}, "/bin/codex", "", "")
	if got := lowCodex.effectiveArgs(""); !contains(got, "workspace-write") || contains(got, "danger-full-access") {
		t.Fatalf("codex 的沙箱档位要跟着配置走: %v", got)
	}

	// none 是唯一的彻底关闭：一个权限开关都不传，回到 CLI 自己的边界。
	off := NewStream("codebuddy", FormatClaude, "CodeBuddy", config.Agent{PermissionMode: "none"}, "/bin/codebuddy", "", "")
	if got := strings.Join(off.effectiveArgs(""), " "); strings.Contains(got, "permission") {
		t.Fatalf("none 不该传权限开关: %v", got)
	}
	offCodex := NewStream("codex", FormatCodex, "Codex CLI", config.Agent{PermissionMode: "none"}, "/bin/codex", "", "")
	if got := strings.Join(offCodex.effectiveArgs(""), " "); strings.Contains(got, "sandbox") || strings.Contains(got, "approval") {
		t.Fatalf("none 不该传沙箱与审批开关: %v", got)
	}

	// 认不出的格式不猜参数。
	unknown := NewStream("other", "other", "Other", config.Agent{}, "/bin/other", "", "")
	if got := unknown.effectiveArgs(""); len(got) != 0 {
		t.Fatalf("认不出的格式不拼参数: %v", got)
	}
}

func TestEffectiveArgsPutLauncherBeforeDialectDefaults(t *testing.T) {
	// 真实部署形态：binary 是够新的 node.exe，prefix_args 指到 npm 包里的 CLI 入口，
	// 方言默认参数（-p --output-format stream-json…）仍由适配器给出，不必手抄。
	stream := NewStream("codebuddy", FormatClaude, "CodeBuddy", config.Agent{
		PrefixArgs: []string{"node.exe", "cli.js"},
	}, "/bin/node", "", "")
	got := stream.effectiveArgs("")
	want := []string{"node.exe", "cli.js", "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("prefix_args 要拼在方言默认参数之前:\n got %v\nwant %v", got, want)
	}
	// args 一旦配置仍然完全替代方言默认，但工具授权照样追加，prefix_args 仍在最前。
	stream = NewStream("codebuddy", FormatClaude, "CodeBuddy", config.Agent{
		Args:       []string{"-p"},
		PrefixArgs: []string{"node.exe", "cli.js"},
	}, "/bin/node", "", "")
	if got := stream.effectiveArgs(""); !reflect.DeepEqual(got, []string{"node.exe", "cli.js", "-p", "--permission-mode", "bypassPermissions"}) {
		t.Fatalf("args 覆盖语义不能变: %v", got)
	}
	if got := NewStream("claude", FormatClaude, "Claude", config.Agent{}, "/bin/claude", "", "").effectiveArgs(""); len(got) == 0 {
		t.Fatal("不配置 prefix_args 时保持方言默认参数")
	}
}

func TestStreamModelComesFromLocalConfig(t *testing.T) {
	// 手机传来的 strong 是服务端分层名，CLI 认不出：没配 model 就干脆不传 --model，
	// 否则 CodeBuddy 会静默落回默认模型（实测 hy4flash-free），用户以为在用付费模型。
	bare := NewStream("codebuddy", FormatClaude, "CodeBuddy", config.Agent{}, "/bin/codebuddy", "", "")
	if got := bare.effectiveArgs("strong"); strings.Contains(strings.Join(got, " "), "--model") {
		t.Fatalf("未配置 model 时不能把分层名当模型传: %v", got)
	}

	// 本机 model 说了算；model_roles 只覆盖命中的那一层。
	stream := NewStream("codebuddy", FormatClaude, "CodeBuddy", config.Agent{
		Model:      "glm-5.3",
		ModelRoles: map[string]string{"strong": "deepseek-v4-pro"},
	}, "/bin/codebuddy", "", "")
	if got := stream.effectiveArgs("strong"); !slices.Contains(got, "deepseek-v4-pro") {
		t.Fatalf("strong 层要用 model_roles 里的模型: %v", got)
	}
	if got := stream.effectiveArgs("standard"); !slices.Contains(got, "glm-5.3") {
		t.Fatalf("没配到的层要回落到 model: %v", got)
	}
}

func TestStreamManifestReportsFormatCapabilities(t *testing.T) {
	approval := true
	codex := NewStream("codex", FormatCodex, "Codex CLI", config.Agent{RequireApproval: &approval}, "/bin/codex", "0.1.0", "/tmp/runs").Manifest()
	// 能力清单只说做得到的：resume 与运行中追加输入还没对过真实 CLI，虚报会让手机端点了没反应。
	if !codex.Available || strings.Join(codex.Capabilities, ",") != CapStream+","+CapCancel {
		t.Fatalf("codex 能力清单不对: %+v", codex)
	}
	if !codex.RequireApproval {
		t.Fatal("config.toml 里的 require_approval 要生效")
	}
	if codex.DefaultWorkdir != "/tmp/runs" {
		t.Fatalf("默认目录要报给手机端预选: %+v", codex)
	}
	claude := NewStream("claude", FormatClaude, "Claude Code", config.Agent{DefaultWorkdir: `D:\repo`}, "/bin/claude", "", "").Manifest()
	if claude.DefaultWorkdir != `D:\repo` || claude.RequireApproval {
		t.Fatalf("未配置时不该默认审批（Stream 只跑编码 Agent）: %+v", claude)
	}
	shell := NewShell(config.Agent{Binary: "some-cli"}, "/tmp/runs").Manifest()
	if strings.Join(shell.Capabilities, ",") != CapStream+","+CapCancel {
		t.Fatalf("shell 也不能虚报 append_input: %+v", shell)
	}
}

func TestExpandArgsOnlySubstitutesWholePlaceholders(t *testing.T) {
	task := Task{ID: "task-1", Prompt: "跑一下; rm -rf /", Attempt: 0, RunDir: "/tmp/runs/task-1"}
	got := expandArgs([]string{"--json", "--id", "{{task_id}}", "--cwd", "{{workdir}}", "--run", "{{run_dir}}", "--n", "{{attempt}}", "{{prompt}}"}, task, "/tmp/work")
	if got[len(got)-1] != task.Prompt {
		t.Fatalf("{{prompt}} 要整段变成一个参数: %q", got[len(got)-1])
	}
	if !contains(got, "task-1") || !contains(got, "/tmp/work") || !contains(got, "/tmp/runs/task-1") || !contains(got, "1") {
		t.Fatalf("占位符没被全部替换: %v", got)
	}
	for _, arg := range got {
		if strings.Contains(arg, "{{") {
			t.Fatalf("还有没替换干净的占位符: %v", got)
		}
	}
	// 未提供的 attempt 归一成 1，任务首次执行也是"第 1 次"。
	if !contains(got, "1") {
		t.Fatalf("attempt=0 要写成 1: %v", got)
	}
	if len(expandArgs(nil, task, "/tmp/work")) != 0 {
		t.Fatal("空参数保持空")
	}
}

func contains(values []string, want string) bool {
	for _, value := range values {
		if value == want {
			return true
		}
	}
	return false
}

func TestPromptModeFallsBackToStdin(t *testing.T) {
	for value, want := range map[string]string{
		"":           promptModeStdin,
		"ARG":        promptModeArg,
		" template ": promptModeTemplate,
		"nonsense":   promptModeStdin,
		"stdin":      promptModeStdin,
	} {
		if got := promptMode(value); got != want {
			t.Fatalf("prompt_mode=%q 解析成 %q，期望 %q", value, got, want)
		}
	}
}

func TestCompactJSONAndFlattenContent(t *testing.T) {
	if compactJSON(nil) != "" {
		t.Fatal("空入参不占事件正文")
	}
	encoded := compactJSON(map[string]any{"b": 2, "a": "1"})
	var back map[string]any
	if err := json.Unmarshal([]byte(encoded), &back); err != nil || back["a"] != "1" {
		t.Fatalf("入参要压成一行合法 JSON: %q", encoded)
	}
	if flattenContent("直接一段文本") != "直接一段文本" {
		t.Fatal("字符串形状的 tool_result 原样用")
	}
	mixed := flattenContent([]any{
		map[string]any{"type": "text", "text": "第一行"},
		"第二行",
		map[string]any{"type": "image"},
	})
	if mixed != "第一行\n第二行" {
		t.Fatalf("块数组要按顺序拼文本: %q", mixed)
	}
	if flattenContent(nil) != "" {
		t.Fatal("nil 内容给空串，不打印 <nil>")
	}
	if got := flattenContent(map[string]any{"k": "v"}); got != `{"k":"v"}` {
		t.Fatalf("认不出的形状降级成 JSON 文本: %q", got)
	}
}

func TestUsageEventShapeForPhone(t *testing.T) {
	event := UsageEvent("mock-model", 1200, 480, 0)
	if event.Meta["model"] != "mock-model" || event.Meta["input_tokens"] != 1200 {
		t.Fatalf("用量事件的字段名要跟云端约定一致: %+v", event)
	}
	if !strings.Contains(event.Text, "in=1200") {
		t.Fatalf("正文要给人一眼看懂: %q", event.Text)
	}
	pointer := usageEventPointer("", json.Number("7"), json.Number("not-a-number"), nil)
	if pointer.Meta["model"] != "unknown" || pointer.Meta["input_tokens"] != 7 || pointer.Meta["output_tokens"] != 0 {
		t.Fatalf("坏数字降级成 0，模型名缺省 unknown: %+v", pointer)
	}
}
