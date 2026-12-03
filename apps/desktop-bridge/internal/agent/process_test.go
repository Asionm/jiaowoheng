package agent

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// TestHelperProcess 不是测试，是给同包其它测试当"假 CLI"的子进程入口。
// 用测试二进制自己冒充外部程序，才能在不依赖任何真实 Agent 的前提下
// 覆盖起进程、逐行读输出、字节上限、取消与写 stdin 这些路径。
func TestHelperProcess(t *testing.T) {
	role := os.Getenv("HELPER_ROLE")
	if role == "" {
		return
	}
	emit := func(format string, args ...any) { fmt.Fprintf(os.Stdout, format+"\n", args...) }
	switch role {
	case "plain":
		emit("第一行输出")
		emit("第二行输出")
		fmt.Fprintln(os.Stderr, "警告：stderr 也进事件流")
	case "claude":
		emit(`{"type":"system","subtype":"init","session_id":"sess-live","model":"claude-test"}`)
		emit(`{"type":"assistant","message":{"content":[{"type":"text","text":"我来跑一下测试"}]}}`)
		emit(`{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","id":"t1","input":{"command":"go test"}}]}}`)
		emit(`{"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"t1","content":"PASS"}]}}`)
		emit(`{"type":"result","subtype":"success","result":"全部通过","usage":{"input_tokens":11,"output_tokens":7}}`)
	case "codex":
		emit(`{"type":"thread.started","thread_id":"thr-live"}`)
		emit(`{"type":"item.completed","item":{"id":"m1","type":"agent_message","text":"改好了"}}`)
		emit(`{"type":"turn.completed","usage":{"input_tokens":3,"output_tokens":4}}`)
	case "flood":
		for i := 0; i < 2000; i++ {
			emit("%s", strings.Repeat("x", 200))
		}
	case "slow":
		emit("已经开始跑了")
		time.Sleep(30 * time.Second)
		emit("这行永远读不到")
	case "stdin":
		// 等 EOF 再逐行回显：提示词与追加指令走的就是这条管道。
		reader := bufio.NewScanner(os.Stdin)
		for reader.Scan() {
			emit("收到：%s", reader.Text())
			if reader.Text() == "结束" {
				os.Exit(exitCode())
			}
		}
	case "echoargs":
		emit("参数：%s", strings.Join(os.Args[1:], "|"))
	case "gitstatus":
		emit("M src/main.go")
		emit("普通一行说明")
	case "env":
		emit("PATH 字节数：%d", len(os.Getenv("PATH")))
		emit("角色：%s", os.Getenv("HELPER_ROLE"))
	default:
		emit("未知角色 %s", role)
	}
	os.Exit(exitCode())
}

func exitCode() int {
	value, err := strconv.Atoi(os.Getenv("HELPER_EXIT"))
	if err != nil {
		return 0
	}
	return value
}

// helperConf 把测试二进制伪装成一个外部 CLI：提示词怎么注入由 role 决定。
func helperConf(t *testing.T, role string, extra ...string) config.Agent {
	t.Helper()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	env := append([]string{"HELPER_ROLE=" + role}, extra...)
	// permission_mode=none：假 CLI 只认 Go 测试参数，扛不住真实权限开关。
	// 默认放宽到最高权限本身由 TestPermissionArgsDefaultToHighest 把关。
	return config.Agent{
		Binary: self, Args: []string{"-test.run=^TestHelperProcess$"}, Env: env, PermissionMode: "none",
	}
}

func drainEvents(session Session, limit time.Duration) []protocol.Event {
	var events []protocol.Event
	timeout := time.After(limit)
	for {
		select {
		case event, ok := <-session.Events():
			if !ok {
				return events
			}
			events = append(events, event)
		case <-timeout:
			return events
		}
	}
}

func waitDone(t *testing.T, session Session, limit time.Duration) {
	t.Helper()
	select {
	case <-session.Done():
	case <-time.After(limit):
		t.Fatal("子进程没有在时限内结束")
	}
}

func joinedText(events []protocol.Event) string {
	parts := make([]string, 0, len(events))
	for _, event := range events {
		parts = append(parts, event.Kind+"|"+event.Text)
	}
	return strings.Join(parts, "\n")
}

func kinds(events []protocol.Event) []string {
	out := make([]string, 0, len(events))
	for _, event := range events {
		out = append(out, event.Kind)
	}
	return out
}

func startShell(t *testing.T, conf config.Agent, task Task) Session {
	t.Helper()
	session, err := NewShell(conf, task.Workdir).Start(context.Background(), task)
	if err != nil {
		t.Fatalf("启动假 CLI 失败: %v", err)
	}
	return session
}

func TestShellRunsCapturesOutputAndRawLog(t *testing.T) {
	task := taskIn(t)
	session := startShell(t, helperConf(t, "plain"), task)
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)

	if result := session.Result(); result.State != "succeeded" || result.ExitCode != 0 {
		t.Fatalf("退出码 0 要判成成功: %+v", result)
	}
	joined := joinedText(events)
	if !strings.Contains(joined, protocol.KindMessage+"|第一行输出") || !strings.Contains(joined, "第二行输出") {
		t.Fatalf("stdout 要逐行成为 message 事件: %s", joined)
	}
	// stderr 保留但标成 warn：手机端能看见 CLI 自己的抱怨，又不会误当成回复。
	if !strings.Contains(joined, protocol.KindLog+"|警告") {
		t.Fatalf("stderr 行没进事件流: %s", joined)
	}
	if strings.Contains(joined, `"type"`) {
		t.Fatalf("shell 适配器不该猜 JSON: %s", joined)
	}
}

func taskIn(t *testing.T) Task {
	t.Helper()
	dir := t.TempDir()
	return Task{ID: "task-1", Title: "跑测试", Prompt: "把失败用例修好", Workdir: dir, RunDir: dir}
}

func TestRawLogStaysLocalWithTimestamps(t *testing.T) {
	task := taskIn(t)
	conf := helperConf(t, "plain")
	conf.FilePattern = ""
	session := startShell(t, conf, task)
	drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)

	raw, err := os.ReadFile(filepath.Join(task.RunDir, "raw.log"))
	if err != nil {
		t.Fatalf("原始输出要留在 runs/<task_id>/raw.log 供排障: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	if len(lines) < 2 {
		t.Fatalf("raw.log 行数不够: %q", raw)
	}
	stamp := strings.Fields(lines[0])[0]
	if _, err := time.Parse(time.RFC3339Nano, stamp); err != nil {
		t.Fatalf("每行要带 UTC 时间戳，否则对不上事件流时刻: %q", lines[0])
	}
	if !strings.Contains(string(raw), "第一行输出") || !strings.Contains(string(raw), "警告") {
		t.Fatalf("raw.log 要同时留住 stdout 与 stderr: %q", raw)
	}
}

func TestOutputCapStopsFeedingTheAdapter(t *testing.T) {
	task := taskIn(t)
	shell := NewShell(helperConf(t, "flood"), task.Workdir)
	shell.MaxBytes = 4096
	session, err := shell.Start(context.Background(), task)
	if err != nil {
		t.Fatal(err)
	}
	events := drainEvents(session, 60*time.Second)
	waitDone(t, session, 60*time.Second)

	if len(events) >= 2000 {
		t.Fatalf("触达上限后不能再逐条上报，实际 %d 条", len(events))
	}
	if result := session.Result(); result.State != "failed" || result.ErrCode != "output_capped" {
		t.Fatalf("输出超限要说清原因而不是当成成功: %+v", result)
	}
}

func TestShellFilePatternBecomesFileChange(t *testing.T) {
	task := taskIn(t)
	conf := helperConf(t, "gitstatus")
	conf.FilePattern = `^\s*([MADR]+)\s+(.+)$`
	session := startShell(t, conf, task)
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)

	var found []protocol.Event
	for _, event := range events {
		if event.Kind == protocol.KindFileChange {
			found = append(found, event)
		}
	}
	if len(found) != 1 || found[0].Path != "src/main.go" || found[0].Meta["action"] != "M" {
		t.Fatalf("配置的行模式要翻成 file_change 事件: %+v", events)
	}
	if !strings.Contains(joinedText(events), protocol.KindMessage+"|普通一行说明") {
		t.Fatalf("没匹配上的行仍然是消息: %s", joinedText(events))
	}
}

func TestShellPromptGoesToStdinByDefault(t *testing.T) {
	task := taskIn(t)
	for _, mode := range []string{"", "stdin", "看不懂的模式"} {
		conf := helperConf(t, "stdin")
		conf.PromptMode = mode
		session := startShell(t, conf, Task{ID: task.ID, Prompt: "走 stdin 的提示词", Workdir: task.Workdir})
		events := drainEvents(session, 30*time.Second)
		waitDone(t, session, 30*time.Second)
		if !strings.Contains(joinedText(events), "收到：走 stdin 的提示词") {
			t.Fatalf("prompt_mode=%q 时提示词没进 stdin: %s", mode, joinedText(events))
		}
		if got := session.Result(); got.State != "succeeded" {
			t.Fatalf("%q 模式终态不对: %+v", mode, got)
		}
	}
}

func TestShellArgAndTemplatePromptModes(t *testing.T) {
	task := taskIn(t)
	argConf := helperConf(t, "echoargs")
	argConf.PromptMode = "arg"
	session := startShell(t, argConf, Task{ID: task.ID, Prompt: "带管道 | 和引号的提示词", Workdir: task.Workdir})
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)
	echo := joinedText(events)
	if !strings.Contains(echo, "参数：-test.run=^TestHelperProcess$|带管道 | 和引号的提示词") {
		t.Fatalf("arg 模式要把提示词作为最后一个独立参数: %q", echo)
	}

	templateConf := helperConf(t, "echoargs")
	templateConf.PromptMode = "template"
	// 位置参数而不是自定义 flag：测试二进制不认识 --instruction 这类开关，
	// 未定义的 flag 会让进程直接起不来，替换结果就什么都测不到了。
	templateConf.Args = append(templateConf.Args,
		"prompt={{prompt}}", "task={{task_id}}", "第{{attempt}}次", "dir={{workdir}}", "run={{run_dir}}")
	session = startShell(t, templateConf, Task{ID: "task-7", Prompt: "模板注入", Workdir: task.Workdir, RunDir: task.RunDir})
	events = drainEvents(session, 30*time.Second)
	echo = joinedText(events)
	if !strings.Contains(echo, "prompt=模板注入") || !strings.Contains(echo, "task=task-7") ||
		!strings.Contains(echo, "第1次") {
		t.Fatalf("template 模式的占位符没替换: %q", echo)
	}
	if strings.Contains(echo, "{{") {
		t.Fatalf("留了没替换的占位符: %q", echo)
	}
	waitDone(t, session, 30*time.Second)
}

func TestShellNonZeroExitReportsFailure(t *testing.T) {
	task := taskIn(t)
	session := startShell(t, helperConf(t, "plain", "HELPER_EXIT=3"), task)
	drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)
	result := session.Result()
	if result.State != "failed" || result.ExitCode != 3 || result.ErrCode != "exit_3" {
		t.Fatalf("非零退出码要照实上报: %+v", result)
	}
	if !strings.Contains(result.Summary, "退出码 3") {
		t.Fatalf("终态说明要给人看懂: %q", result.Summary)
	}
}

func TestProcessCancelKillsAndReportsCancelled(t *testing.T) {
	task := taskIn(t)
	session := startShell(t, helperConf(t, "slow"), task)
	// 等它先吐一行，证明真的跑起来了再取消。
	select {
	case event := <-session.Events():
		if !strings.Contains(event.Text, "已经开始跑了") {
			t.Fatalf("先收到的是别的事件: %+v", event)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("假 CLI 没有输出")
	}
	started := time.Now()
	session.Cancel()
	waitDone(t, session, 30*time.Second)
	if elapsed := time.Since(started); elapsed > 10*time.Second {
		t.Fatalf("取消后进程树要立刻收尾，实际 %v", elapsed)
	}
	result := session.Result()
	if result.State != "cancelled" || result.ErrCode != "cancelled" {
		t.Fatalf("取消要判成 cancelled: %+v", result)
	}
	if result.ExitCode == 0 {
		t.Fatal("被杀掉的进程不该报退出码 0")
	}
	// 已经结束的会话不能再写输入，否则手机端以为指令收到了。
	if err := session.SendInput("迟到的指令"); err == nil {
		t.Fatal("进程结束后写 stdin 必须报错")
	}
}

func TestSendInputReachesRunningProcess(t *testing.T) {
	task := taskIn(t)
	// 提示词走 stdin 时写完即关管道（多数 CLI 要等 EOF 才开工），追加指令就没地方写了；
	// 这里用参数注入，把 stdin 留给运行中追加的指令。真实 CLI 因此不声明 append_input。
	conf := helperConf(t, "stdin")
	conf.PromptMode = "arg"
	session := startShell(t, conf, Task{ID: task.ID, Prompt: "先做这一步", Workdir: task.Workdir})
	seen := make(chan string, 16)
	go func() {
		for event := range session.Events() {
			seen <- event.Text
		}
	}()
	if err := session.SendInput("再加一句"); err != nil {
		t.Fatalf("运行中追加指令失败: %v", err)
	}
	expectText(t, seen, "收到：再加一句")
	if err := session.SendInput("结束"); err != nil {
		t.Fatal(err)
	}
	waitDone(t, session, 30*time.Second)
	if err := session.SendInput("结束后再写"); err == nil {
		t.Fatal("进程结束后追加指令要报错")
	}
}

func expectText(t *testing.T, from <-chan string, want string) {
	t.Helper()
	deadline := time.After(30 * time.Second)
	for {
		select {
		case text, ok := <-from:
			if !ok {
				t.Fatalf("事件流已关闭且没等到 %q", want)
			}
			if strings.Contains(text, want) {
				return
			}
		case <-deadline:
			t.Fatalf("没有等到 %q", want)
		}
	}
}

func TestStreamWithClaudeFormatEndToEnd(t *testing.T) {
	task := taskIn(t)
	stream := NewStream("claude", FormatClaude, "Claude Code", helperConf(t, "claude"), "", "", task.Workdir)
	manifest := stream.Manifest()
	if !manifest.Available || manifest.ID != "claude" {
		t.Fatalf("清单不对: %+v", manifest)
	}
	session, err := stream.Start(context.Background(), task)
	if err != nil {
		t.Fatal(err)
	}
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)

	want := []string{protocol.KindState, protocol.KindMessage, protocol.KindToolCall,
		protocol.KindToolOutput, protocol.KindMessage, protocol.KindUsage}
	got := kinds(events)
	if fmt.Sprint(got) != fmt.Sprint(want) {
		t.Fatalf("事件序列不对:\n got %v\nwant %v", got, want)
	}
	if events[0].Meta["detail"] != "model=claude-test" {
		t.Fatalf("会话建立要带上模型: %+v", events[0])
	}
	result := session.Result()
	if result.State != "succeeded" || result.SessionRef != "claude://sess-live" {
		t.Fatalf("续会话引用要留在终态里: %+v", result)
	}
	if result.Summary != "全部通过" {
		t.Fatalf("摘要取 CLI 的 result 正文: %q", result.Summary)
	}
}

func TestStreamWithCodexFormatAndFailure(t *testing.T) {
	task := taskIn(t)
	session, err := NewStream("codex", FormatCodex, "Codex CLI", helperConf(t, "codex"), "", "", task.Workdir).
		Start(context.Background(), task)
	if err != nil {
		t.Fatal(err)
	}
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)
	want := []string{protocol.KindState, protocol.KindMessage, protocol.KindState, protocol.KindUsage}
	got := kinds(events)
	if fmt.Sprint(got) != fmt.Sprint(want) {
		t.Fatalf("codex 事件序列不对: %v %+v", got, events)
	}
	if events[3].Meta["input_tokens"] != 3 {
		t.Fatalf("用量没解出来: %+v", events[3])
	}
	if result := session.Result(); result.State != "succeeded" || result.SessionRef != "codex://thr-live" {
		t.Fatalf("终态不对: %+v", result)
	}

	// 退出码非零但输出解析正常：失败原因用退出码，不编造。
	failing, err := NewStream("codex", FormatCodex, "Codex CLI", helperConf(t, "codex", "HELPER_EXIT=2"), "", "", task.Workdir).
		Start(context.Background(), task)
	if err != nil {
		t.Fatal(err)
	}
	drainEvents(failing, 30*time.Second)
	waitDone(t, failing, 30*time.Second)
	if got := failing.Result(); got.State != "failed" || got.ErrCode != "exit_2" {
		t.Fatalf("非零退出要失败终态: %+v", got)
	}
}

func TestStreamUnparsableOutputFails(t *testing.T) {
	task := taskIn(t)
	// 用只吐普通文本的假 CLI 冒充 claude 格式：一行 JSON 都没有。
	session, err := NewStream("claude", FormatClaude, "Claude Code", helperConf(t, "plain"), "", "", task.Workdir).
		Start(context.Background(), task)
	if err != nil {
		t.Fatal(err)
	}
	drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)
	if result := session.Result(); result.State != "failed" || result.ErrCode != "stream_unparsed" {
		t.Fatalf("解析不出来要如实说，不能当成空成功: %+v", result)
	}
}

func TestStreamStartFailsWithoutBinary(t *testing.T) {
	task := taskIn(t)
	stream := NewStream("claude", FormatClaude, "Claude Code", config.Agent{}, "", "", task.Workdir)
	if _, err := stream.Start(context.Background(), task); err == nil {
		t.Fatal("没配 binary 也没探测到 CLI 时必须报错")
	}
}

func TestProcessAppendsEnvInsteadOfReplacingIt(t *testing.T) {
	task := taskIn(t)
	session := startShell(t, helperConf(t, "env"), task)
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)
	joined := joinedText(events)
	want := fmt.Sprintf("PATH 字节数：%d", len(os.Getenv("PATH")))
	if !strings.Contains(joined, want) {
		t.Fatalf("子进程要继承本机环境（只追加配置里的变量），实际 %q", joined)
	}
	if !strings.Contains(joined, "角色：env") {
		t.Fatalf("配置里追加的变量没生效: %q", joined)
	}
}

func TestStartProcessRejectsUnusableLaunch(t *testing.T) {
	if _, err := StartProcess(context.Background(), ProcessConf{Binary: ""}); err == nil {
		t.Fatal("没有可执行文件要立刻报错")
	}
	if _, err := StartProcess(context.Background(), ProcessConf{Binary: "definitely-not-a-real-binary-xyzzy"}); err == nil {
		t.Fatal("PATH 里找不到要报错，交给上层报 agent_unavailable")
	}
	dir := t.TempDir()
	if _, err := StartProcess(context.Background(), ProcessConf{
		Binary: os.Args[0], Dir: filepath.Join(dir, "不存在的目录"),
	}); err == nil {
		t.Fatal("工作目录不可用要报错，不能悄悄换到别处执行")
	}
	fileAsDir := filepath.Join(dir, "a-file")
	if err := os.WriteFile(fileAsDir, []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := StartProcess(context.Background(), ProcessConf{Binary: os.Args[0], Dir: fileAsDir}); err == nil {
		t.Fatal("工作目录是个文件时要报错")
	}
}

func TestRegistryLookupAndManifestOrder(t *testing.T) {
	stub := stubAdapter{id: "stub"}
	shell := NewShell(config.Agent{Binary: "definitely-not-a-real-binary-xyzzy"}, t.TempDir())
	registry := NewRegistry(stub, shell, stub)
	if got, ok := registry.Get(" Stub "); !ok || got != stub {
		t.Fatalf("查找要忽略大小写与空格: %v %v", got, ok)
	}
	if _, ok := registry.Get("codex"); ok {
		t.Fatal("没注册的 Agent 不该被查出来")
	}
	if _, ok := registry.Get(""); ok {
		t.Fatal("空 id 不该命中")
	}
	// 不可用适配器不进注册表：云端按同一份清单决定能下发什么。
	manifests := registry.Manifests()
	if len(manifests) != 1 || manifests[0].ID != "stub" {
		t.Fatalf("清单只该有 stub: %+v", manifests)
	}
	if got := registry.Descriptions(); len(got) != 1 || !strings.Contains(got[0], "stub") {
		t.Fatalf("打印给 CLI 的清单不对: %v", got)
	}
}

// stubAdapter 是注册表测试的最小假适配器，替代已移出产品包的 mock。
type stubAdapter struct{ id string }

func (s stubAdapter) Manifest() Manifest {
	return Manifest{ID: s.id, Label: s.id, Available: true, Capabilities: []string{CapStream}}
}

func (s stubAdapter) Start(context.Context, Task) (Session, error) { return nil, nil }

func TestUnifiedDiffTrimsCommonLines(t *testing.T) {
	diff := unifiedDiff("a.txt", "keep\nold\nkeep-tail\n", "keep\nnew-1\nnew-2\nkeep-tail\n")
	lines := strings.Split(diff, "\n")
	if lines[0] != "--- a/a.txt" || lines[1] != "+++ b/a.txt" {
		t.Fatalf("diff 头不对: %q", diff)
	}
	if !strings.HasPrefix(lines[2], "@@ -2,1 +2,2 @@") {
		t.Fatalf("hunk 范围不对: %q", lines[2])
	}
	if !strings.Contains(diff, "-old\n") || !strings.Contains(diff, "+new-1\n") || !strings.Contains(diff, "+new-2\n") {
		t.Fatalf("改动内容不全: %q", diff)
	}
	if strings.Contains(diff, "-keep\n") || strings.Contains(diff, "+keep\n") || strings.Contains(diff, "keep-tail") {
		t.Fatalf("首尾相同部分该被裁掉: %q", diff)
	}

	created := unifiedDiff("new.txt", "", "第一行\r\n第二行\r\n")
	if !strings.Contains(created, "+第一行\n") || strings.Contains(created, "\r") {
		t.Fatalf("新建文件的 diff 要处理 CRLF: %q", created)
	}
	// 首尾全部相同 ⇒ hunk 落在文件末尾且两侧都是 0 行。
	if got := unifiedDiff("same.txt", "a\n", "a\n"); !strings.Contains(got, "@@ -2,0 +2,0 @@") {
		t.Fatalf("无改动也要给出合法空 hunk: %q", got)
	}
}

func TestDiscoverExplainsMissingAndDisabled(t *testing.T) {
	paths := config.Paths{Home: t.TempDir()}
	discovery := Discover(context.Background(), config.Default(), paths)
	registry := discovery.Registry()
	// mock 已经移出产品探测表：任何环境下注册表都不该再有它。
	if _, ok := registry.Get("mock"); ok {
		t.Fatal("mock 不该再出现在产品注册表里")
	}
	report := strings.Join(discovery.Report(), "\n")
	if !strings.Contains(report, "shell") || !strings.Contains(report, "未配置") {
		t.Fatalf("没配 shell 时诊断页要说明原因: %s", report)
	}
	if strings.Contains(report, `"token"`) || strings.Contains(report, "bt-") {
		t.Fatalf("诊断输出里不该出现凭据: %s", report)
	}

	off := false
	disabled := config.Default()
	disabled.Agents = map[string]config.Agent{"codebuddy": {Enabled: &off}, "shell": {Enabled: &off}}
	candidates := Discover(context.Background(), disabled, paths).Candidates
	for _, candidate := range candidates {
		if candidate.ID != "codebuddy" && candidate.ID != "shell" {
			continue
		}
		if candidate.Available() || !strings.Contains(candidate.Reason, "已禁用") {
			t.Fatalf("显式禁用要写在诊断报告里，且不能去探测: %+v", candidate)
		}
	}
}

func TestArtifactEventKeepsTextForPhone(t *testing.T) {
	event := ArtifactEvent("diff", "a.txt", "/tmp/a.txt", "text/x-diff", "--- a/a.txt\n+++ b/a.txt\n")
	if event.Meta["artifact_kind"] != "diff" || event.Meta["mime"] != "text/x-diff" {
		t.Fatalf("产物字段不对: %+v", event)
	}
	if event.Text != "--- a/a.txt" {
		t.Fatalf("正文取首行做摘要: %q", event.Text)
	}
	if event.Meta["text"] != "--- a/a.txt\n+++ b/a.txt\n" {
		t.Fatalf("全文要留在 meta 里: %+v", event.Meta)
	}
	if got := ArtifactEvent("diff", "a.txt", "", "text/x-diff", ""); got.Text != "a.txt" {
		t.Fatalf("空正文要有兜底标题: %q", got.Text)
	}
}

func TestResultFailedRule(t *testing.T) {
	cases := []struct {
		name   string
		result Result
		want   bool
	}{
		{"显式失败", Result{State: "failed"}, true},
		{"带错误码", Result{State: "succeeded", ErrCode: "x"}, true},
		{"无状态非零退出", Result{ExitCode: 2}, true},
		{"成功", Result{State: "succeeded", ExitCode: 0}, false},
		{"取消但没错误码", Result{State: "cancelled"}, false},
		{"空结果", Result{}, false},
	}
	for _, item := range cases {
		if got := item.result.Failed(); got != item.want {
			t.Errorf("%s: Failed()=%v 期望 %v", item.name, got, item.want)
		}
	}
}
