package connector

import (
	"context"
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/agent/mockagent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
	"jiawoheng/desktop-bridge/internal/store"
)

type harness struct {
	runner *Runner
	outbox *store.Outbox
	state  *store.State
	paths  config.Paths
	cfg    config.Config
}

// newHarness 起一台只装假 Agent 的桌面：不碰网络、不起进程，事件全落临时目录。
func newHarness(t *testing.T, mutate func(*config.Config)) *harness {
	t.Helper()
	paths := testPaths(t)
	cfg := config.Default()
	cfg.TimeoutMinutes = 1
	cfg.Workspaces = []config.Workspace{{Path: filepath.Join(paths.Home, "repos"), Writable: true}}
	if mutate != nil {
		mutate(&cfg)
	}

	state, err := store.LoadState(paths.State())
	if err != nil {
		t.Fatal(err)
	}
	outbox, err := store.OpenOutbox(paths.Outbox(), state)
	if err != nil {
		t.Fatal(err)
	}
	fake := mockagent.New(paths.Runs())
	fake.StepDelay = 5 * time.Millisecond
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(func() {
		cancel()
		time.Sleep(20 * time.Millisecond)
	})
	runner := NewRunner(ctx, NewPolicy(cfg, paths), agent.NewRegistry(fake), outbox, state, discardLogger())
	return &harness{runner: runner, outbox: outbox, state: state, paths: paths, cfg: cfg}
}

func taskSpec(taskID, prompt string) protocol.TaskSpec {
	return protocol.TaskSpec{
		TaskID: taskID, Title: "整理周报", Prompt: prompt, Agent: "mock",
		PermissionMode: "auto", Attempt: 1,
	}
}

// frames 读整个本地队列：上行还没发生，队列就是这一轮执行的全部证据。
func (h *harness) frames(t *testing.T) []*protocol.Frame {
	t.Helper()
	pending, corrupt := h.outbox.Pending(protocol.MaxFramesPerBatch)
	if corrupt > 0 {
		t.Fatalf("队列里出现了坏行: %d", corrupt)
	}
	return pending
}

// waitFor 轮询到某类帧出现为止。上行与执行都是异步的，测试不能靠 sleep 猜时间。
func (h *harness) waitFor(t *testing.T, frameType string, timeout time.Duration) []*protocol.Frame {
	t.Helper()
	return h.waitCount(t, frameType, 1, timeout)
}

func (h *harness) waitCount(t *testing.T, frameType string, want int, timeout time.Duration) []*protocol.Frame {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		frames := h.frames(t)
		if countOf(frames, frameType) >= want {
			return frames
		}
		if time.Now().After(deadline) {
			t.Fatalf("%s 内只等到 %d/%d 个 %s 帧，队列 %v",
				timeout, countOf(frames, frameType), want, frameType, typesOf(frames))
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// awaitTerminal 等到任务写回成功/失败/取消三者之一。
func (h *harness) awaitTerminal(t *testing.T, timeout time.Duration) []*protocol.Frame {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		frames := h.frames(t)
		for _, frame := range frames {
			switch frame.Type {
			case protocol.TypeTaskDone, protocol.TypeTaskError, protocol.TypeTaskRejected:
				return frames
			case protocol.TypeTaskState:
				if payloadString(frame, "state") == "cancelled" {
					return frames
				}
			}
		}
		if time.Now().After(deadline) {
			t.Fatalf("%s 内没等到终态帧，队列 %v", timeout, typesOf(frames))
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// waitIdle 确认执行器把并发额度、本地队列与活跃任务表都放回去了。
func (h *harness) waitIdle(t *testing.T) {
	t.Helper()
	deadline := time.Now().Add(3 * time.Second)
	for {
		if len(h.runner.Running()) == 0 && h.runner.Queued() == 0 && len(h.state.Active()) == 0 {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("额度没释放: running=%v queued=%d active=%v",
				h.runner.Running(), h.runner.Queued(), h.state.Active())
		}
		time.Sleep(10 * time.Millisecond)
	}
}

func (h *harness) find(t *testing.T, frameType string) *protocol.Frame {
	t.Helper()
	frames := h.waitFor(t, frameType, 5*time.Second)
	var last *protocol.Frame
	for _, frame := range frames {
		if frame.Type == frameType {
			last = frame
		}
	}
	if last == nil {
		t.Fatalf("没找到 %s 帧", frameType)
	}
	return last
}

func payloadString(frame *protocol.Frame, key string) string {
	value, _ := frame.Payload[key].(string)
	return value
}

// payloadNumber：从盘上读回来的帧，数字一律是 float64。
func payloadNumber(frame *protocol.Frame, key string) float64 {
	switch value := frame.Payload[key].(type) {
	case float64:
		return value
	case int64:
		return float64(value)
	case int:
		return float64(value)
	case json.Number:
		number, _ := value.Float64()
		return number
	default:
		return 0
	}
}

func countOf(frames []*protocol.Frame, frameType string) int {
	total := 0
	for _, frame := range frames {
		if frame.Type == frameType {
			total++
		}
	}
	return total
}

func typesOf(frames []*protocol.Frame) []string {
	out := make([]string, 0, len(frames))
	for _, frame := range frames {
		out = append(out, frame.Type)
	}
	return out
}

func eventOf(frame *protocol.Frame) protocol.Event {
	data, err := json.Marshal(frame.Payload["event"])
	if err != nil {
		return protocol.Event{}
	}
	var event protocol.Event
	_ = json.Unmarshal(data, &event)
	return event
}

func TestMockTaskWritesOrderedFrames(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.Submit(taskSpec("task-1", "把待办拆成三步"))

	frames := h.waitFor(t, protocol.TypeTaskDone, 5*time.Second)
	var previous int64
	for _, frame := range frames {
		if frame.Seq == nil {
			t.Fatalf("任务帧必须带序号: %s", frame.Type)
		}
		if *frame.Seq != previous+1 {
			t.Fatalf("序号要连续，%d 之后是 %d（%s）", previous, *frame.Seq, frame.Type)
		}
		previous = *frame.Seq
		if frame.TaskID != "task-1" {
			t.Fatalf("帧没绑到任务上: %+v", frame)
		}
	}
	if frames[0].Type != protocol.TypeTaskAccepted {
		t.Fatalf("第一帧应是 task.accepted，实际 %s", frames[0].Type)
	}
	if got := payloadString(frames[0], "reason"); !strings.Contains(got, "attempt=1") {
		t.Fatalf("接单帧应带 attempt，实际 %q", got)
	}

	states := map[string]bool{}
	progress := 0
	for _, frame := range frames {
		switch frame.Type {
		case protocol.TypeTaskState:
			states[payloadString(frame, "state")] = true
		case protocol.TypeTaskProgress:
			progress++
		}
	}
	if !states["running"] {
		t.Fatalf("缺少 running 状态，实际 %v", states)
	}
	if states["awaiting_approval"] {
		t.Fatal("未开审批开关时不该有待审批状态")
	}
	if progress < 4 {
		t.Fatalf("进度事件太少: %d", progress)
	}

	usage := h.find(t, protocol.TypeTaskUsage)
	if got := payloadNumber(usage, "input_tokens"); got != 1200 {
		t.Fatalf("用量没带上 input_tokens: %+v", usage.Payload)
	}

	artifact := h.find(t, protocol.TypeTaskArtifact)
	if got := payloadString(artifact, "kind"); got != "diff" {
		t.Fatalf("产物类型应为 diff，实际 %q", got)
	}
	if len(payloadString(artifact, "sha256")) != 64 {
		t.Fatalf("产物要带摘要，实际 %q", artifact.Payload["sha256"])
	}
	if !strings.Contains(payloadString(artifact, "text"), "@@") {
		t.Fatalf("diff 正文应是 unified diff，实际 %q", artifact.Payload["text"])
	}
	// 家目录只留在本机，上行的路径要经过脱敏。
	if strings.Contains(payloadString(artifact, "path"), h.paths.Home) {
		t.Fatalf("产物路径未脱敏: %v", artifact.Payload["path"])
	}

	done := h.find(t, protocol.TypeTaskDone)
	if !strings.Contains(payloadString(done, "summary"), "完成：整理周报") {
		t.Fatalf("终态摘要不对: %v", done.Payload)
	}
	if got := payloadNumber(done, "exit_code"); got != 0 {
		t.Fatalf("成功任务退出码应为 0，实际 %v", done.Payload["exit_code"])
	}
	if files, ok := done.Payload["changed_files"].([]any); !ok || len(files) == 0 {
		t.Fatalf("终态应带上改了哪些文件: %v", done.Payload["changed_files"])
	}
	h.waitIdle(t)
}

func TestMockFailureWritesErrorFrame(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.Submit(taskSpec("task-fail", "先做个会失败的活 [mock:fail]"))

	errFrame := h.find(t, protocol.TypeTaskError)
	if got := payloadString(errFrame, "code"); got != "mock_failure" {
		t.Fatalf("失败码应透传 mock_failure，实际 %q", got)
	}
	if retryable, _ := errFrame.Payload["retryable"].(bool); !retryable {
		t.Fatal("mock 失败分支应标成可重试，供手机端重新指派")
	}
	if countOf(h.frames(t), protocol.TypeTaskDone) != 0 {
		t.Fatal("失败任务不能同时写出成功终态")
	}
	h.waitIdle(t)
}

func TestApprovalGateWaitsForDesktop(t *testing.T) {
	h := newHarness(t, func(cfg *config.Config) { cfg.RequireApproval = true })
	h.runner.Submit(taskSpec("task-ask", "需要确认的活"))

	frames := h.waitFor(t, protocol.TypeTaskState, 2*time.Second)
	if countOfState(frames, "awaiting_approval") == 0 {
		t.Fatalf("开启审批后应先停在 awaiting_approval，实际 %v", typesOf(frames))
	}
	for _, frame := range frames {
		if frame.Type == protocol.TypeTaskState && payloadString(frame, "state") == "running" {
			t.Fatal("未经确认不得开始执行")
		}
	}

	if err := h.runner.Approve("task-ask", false, "这个目录先别动"); err != nil {
		t.Fatal(err)
	}
	frames = h.awaitTerminal(t, 5*time.Second)
	var denied *protocol.Frame
	for _, frame := range frames {
		if frame.Type == protocol.TypeTaskState && payloadString(frame, "state") == "cancelled" {
			denied = frame
		}
	}
	if denied == nil {
		t.Fatal("桌面拒绝后没有写出 cancelled 终态")
	}
	if got := payloadString(denied, "error_code"); got != ReasonDeniedOnDesktop {
		t.Fatalf("拒绝原因码不对，实际 %q", got)
	}
	if got := payloadString(denied, "detail"); !strings.Contains(got, "这个目录先别动") {
		t.Fatalf("拒绝理由要带给手机端，实际 %q", got)
	}
	// 拒绝掉的任务绝不能已经跑起来。
	if countOf(h.frames(t), protocol.TypeTaskProgress) != 0 {
		t.Fatal("任务被拒绝后不应有进度事件")
	}
	h.waitIdle(t)
}

func TestApproveLetsTaskProceed(t *testing.T) {
	h := newHarness(t, func(cfg *config.Config) { cfg.RequireApproval = true })
	h.runner.Submit(taskSpec("task-ok", "确认后要真跑的活"))
	h.waitFor(t, protocol.TypeTaskState, 2*time.Second)

	if err := h.runner.Approve("task-ok", true, "我看过了"); err != nil {
		t.Fatal(err)
	}
	frames := h.waitFor(t, protocol.TypeTaskDone, 8*time.Second)
	var running *protocol.Frame
	for _, frame := range frames {
		if frame.Type == protocol.TypeTaskState && payloadString(frame, "state") == "running" {
			running = frame
		}
	}
	if running == nil {
		t.Fatal("确认后应进入 running")
	}
	if got := payloadString(running, "detail"); !strings.Contains(got, "桌面已确认") {
		t.Fatalf("确认信息要写进状态详情，实际 %q", got)
	}
	// 待审批与执行只各迁移一次，手机端的时间线不该出现重复状态。
	if got := countOfState(h.frames(t), "running"); got != 1 {
		t.Fatalf("running 状态帧应只有 1 条，实际 %d", got)
	}
	h.waitIdle(t)
}

// TestTasksSnapshotTracksLocalPhases 盯的是界面唯一的真相来源：托盘只能靠 Tasks()
// 说出"等你确认""排队中"，所以这几个阶段必须跟着真实迁移走，不能拿云端的状态凑。
func TestTasksSnapshotTracksLocalPhases(t *testing.T) {
	h := newHarness(t, func(cfg *config.Config) {
		cfg.RequireApproval = true
		cfg.MaxParallel = 1
	})
	wantPhase := func(taskID, phase string, timeout time.Duration) LocalTask {
		t.Helper()
		deadline := time.Now().Add(timeout)
		for {
			for _, task := range h.runner.Tasks() {
				if task.ID == taskID && task.Phase == phase {
					return task
				}
			}
			if time.Now().After(deadline) {
				t.Fatalf("%s 内 %s 没进入 %s，实际 %+v", timeout, taskID, phase, h.runner.Tasks())
			}
			time.Sleep(10 * time.Millisecond)
		}
	}

	h.runner.Submit(taskSpec("task-view", "要确认也要干活"))
	h.runner.Submit(taskSpec("task-queue", "排在后面的活"))

	awaiting := wantPhase("task-view", PhaseAwaitingApproval, 2*time.Second)
	if awaiting.Title != "整理周报" || awaiting.Agent != "mock" {
		t.Fatalf("菜单那一行要能报出标题和 Agent，实际 %+v", awaiting)
	}
	// 并发额度只有一个：第二个任务必须显示成本地排队，而不是"云端派下去了就算在跑"。
	wantPhase("task-queue", PhaseQueued, 2*time.Second)

	if err := h.runner.Approve("task-view", true, "我看过了"); err != nil {
		t.Fatal(err)
	}
	wantPhase("task-view", PhaseRunning, 5*time.Second)

	// 前一个跑完释放额度，排队的那个补上来，同样先停在等确认。
	wantPhase("task-queue", PhaseAwaitingApproval, 10*time.Second)
	if err := h.runner.Approve("task-queue", true, "我看过了"); err != nil {
		t.Fatal(err)
	}
	h.awaitTerminal(t, 10*time.Second)
	h.waitIdle(t)
	if got := h.runner.Tasks(); len(got) != 0 {
		t.Fatalf("任务结束后界面不该还留着它：%+v", got)
	}
}

func TestCancelStopsMockAndWritesCancelled(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.Submit(taskSpec("task-slow", "慢活 [mock:slow]"))
	h.waitFor(t, protocol.TypeTaskState, 2*time.Second)

	h.runner.Cancel("task-slow", "手机端点了取消")
	frames := h.awaitTerminal(t, 12*time.Second)
	var cancelled *protocol.Frame
	for _, frame := range frames {
		if frame.Type == protocol.TypeTaskState && payloadString(frame, "state") == "cancelled" {
			cancelled = frame
		}
	}
	if cancelled == nil {
		t.Fatal("取消后没有写出 cancelled 终态")
	}
	if payloadString(cancelled, "detail") == "" {
		t.Fatal("取消要带上原因")
	}
	if countOf(h.frames(t), protocol.TypeTaskDone) != 0 {
		t.Fatal("取消的任务不能同时报成功")
	}
	h.waitIdle(t)
}

// TestLocalTimeoutIsNotReportedAsCancel 本地时限到点杀掉进程时，适配器只会说"被取消"，
// 手机端必须收到 timeout；报成用户取消会把桌面兜底伪装成用户意愿。
func TestLocalTimeoutIsNotReportedAsCancel(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.registry = agent.NewRegistry(hangingAdapter{})
	h.runner.timeout = 40 * time.Millisecond
	spec := taskSpec("task-timeout", "永远跑不完")
	spec.Agent = "hang"
	h.runner.Submit(spec)

	frames := h.awaitTerminal(t, 5*time.Second)
	var errored *protocol.Frame
	for _, frame := range frames {
		if frame.Type == protocol.TypeTaskError {
			errored = frame
		}
		if frame.Type == protocol.TypeTaskState && payloadString(frame, "state") == "cancelled" {
			t.Fatalf("超时被报成了用户取消: %v", typesOf(frames))
		}
	}
	if errored == nil {
		t.Fatalf("超时没有写出失败终态: %v", typesOf(frames))
	}
	if got := payloadString(errored, "code"); got != "timeout" {
		t.Fatalf("超时错误码应为 timeout，实际 %q", got)
	}
	if !strings.Contains(payloadString(errored, "message"), "进程树") {
		t.Fatalf("超时信息要说明进程树已终止，实际 %q", payloadString(errored, "message"))
	}
	h.waitIdle(t)
}

// hangingAdapter 只会等到上下文结束，用来模拟被 killTree 杀掉的长命令。
type hangingAdapter struct{}

func (hangingAdapter) Manifest() agent.Manifest {
	return agent.Manifest{ID: "hang", Label: "卡住的命令", Available: true}
}

func (hangingAdapter) Start(ctx context.Context, _ agent.Task) (agent.Session, error) {
	session := &hangingSession{events: make(chan protocol.Event), done: make(chan struct{})}
	go func() {
		<-ctx.Done()
		close(session.events)
		close(session.done)
	}()
	return session, nil
}

type hangingSession struct {
	events chan protocol.Event
	done   chan struct{}
}

func (s *hangingSession) Events() <-chan protocol.Event { return s.events }
func (s *hangingSession) SendInput(string) error        { return nil }
func (s *hangingSession) Done() <-chan struct{}         { return s.done }
func (s *hangingSession) Cancel()                       {}

func (s *hangingSession) Result() agent.Result {
	// 与 shell 适配器一致：进程树终止后只能报"被取消"，看不出是谁按下的。
	return agent.Result{State: "cancelled", ExitCode: -1, Summary: "任务在桌面被取消，进程树已终止"}
}

func TestQueuedTaskStartsWhenSlotFrees(t *testing.T) {
	h := newHarness(t, func(cfg *config.Config) { cfg.MaxParallel = 1 })
	h.runner.Submit(taskSpec("task-a", "先跑的慢活 [mock:slow]"))
	h.waitFor(t, protocol.TypeTaskState, 2*time.Second)

	h.runner.Submit(taskSpec("task-b", "排在后面的活"))
	if h.runner.Queued() != 1 {
		t.Fatalf("并发已满时第二个任务应本地排队，实际排队 %d", h.runner.Queued())
	}
	// 排队不等于拒绝：不发 task.rejected 让云端改派，也不提前发接单帧。
	frames := h.frames(t)
	if countOf(frames, protocol.TypeTaskRejected) != 0 {
		t.Fatal("并发满了是本机节奏问题，不该被报成拒绝")
	}
	if got := countOf(frames, protocol.TypeTaskAccepted); got != 1 {
		t.Fatalf("排队中的任务不该提前接单，实际 %d 条接单帧", got)
	}

	// 取消释放额度后，队首要自己跑起来，不需要云端再下发一次。
	h.runner.Cancel("task-a", "释放额度")
	h.awaitTerminal(t, 12*time.Second)
	frames = h.waitFor(t, protocol.TypeTaskDone, 20*time.Second)
	if got := countOf(frames, protocol.TypeTaskAccepted); got != 2 {
		t.Fatalf("两个任务都应接单，实际 %d", got)
	}
	if got := countOfState(frames, "running"); got != 2 {
		t.Fatalf("两个任务都应进入 running，实际 %d", got)
	}
	h.waitIdle(t)
}

func TestDuplicateTaskNewIsIgnored(t *testing.T) {
	h := newHarness(t, func(cfg *config.Config) { cfg.MaxParallel = 1 })
	spec := taskSpec("task-dup", "普通活")
	h.runner.Submit(spec)
	h.runner.Submit(spec) // 补发的同一任务：不该起第二份执行
	if got := len(h.runner.Running()) + h.runner.Queued(); got != 1 {
		t.Fatalf("同一任务被登记了 %d 次", got)
	}
	h.waitFor(t, protocol.TypeTaskDone, 5*time.Second)
	if got := countOf(h.frames(t), protocol.TypeTaskAccepted); got != 1 {
		t.Fatalf("重复下发不该多写接单帧，实际 %d", got)
	}
}

func TestRejectUnknownAgent(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.Submit(protocol.TaskSpec{TaskID: "task-x", Agent: "codex", Prompt: "本机没有装"})

	rejected := h.find(t, protocol.TypeTaskRejected)
	if got := payloadString(rejected, "reason_code"); got != ReasonAgentUnavailable {
		t.Fatalf("未知 Agent 应回 agent_unavailable，实际 %q", got)
	}
	if len(h.runner.Running()) != 0 {
		t.Fatal("被拒的任务不该占并发额度")
	}
}

func TestSendInputReachesRunningSession(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.Submit(taskSpec("task-input", "慢活 [mock:slow]"))
	h.waitFor(t, protocol.TypeTaskState, 2*time.Second)

	if err := h.runner.SendInput("task-missing", "不存在"); err == nil {
		t.Fatal("发给不存在任务的追加指令要报错")
	}
	deadline := time.Now().Add(3 * time.Second)
	for {
		err := h.runner.SendInput("task-input", "把结论写短一点")
		if err == nil {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("追加指令一直送不进去: %v", err)
		}
		// 适配器还没起进程时会报错，等它接上。
		time.Sleep(20 * time.Millisecond)
	}

	frames := h.waitForAnswer(t, "把结论写短一点", 10*time.Second)
	var answered bool
	for _, frame := range frames {
		if frame.Type != protocol.TypeTaskProgress {
			continue
		}
		event := eventOf(frame)
		if event.Kind == protocol.KindAnswer && strings.Contains(event.Text, "写短一点") {
			answered = true
		}
	}
	if !answered {
		t.Fatal("追加指令没有被回显成 answer 事件")
	}

	h.runner.Cancel("task-input", "测完了")
	h.awaitTerminal(t, 12*time.Second)
	h.waitIdle(t)
}

// waitForAnswer 等到某条正文出现在队列里，用来验证"送进去了"而不只是"没报错"。
func (h *harness) waitForAnswer(t *testing.T, text string, timeout time.Duration) []*protocol.Frame {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		frames := h.frames(t)
		for _, frame := range frames {
			if strings.Contains(strings.Join(eventTexts(frame), " "), text) {
				return frames
			}
		}
		if time.Now().After(deadline) {
			t.Fatalf("%s 内没等到含 %q 的事件", timeout, text)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

func eventTexts(frame *protocol.Frame) []string {
	out := []string{payloadString(frame, "summary"), payloadString(frame, "detail")}
	if event := eventOf(frame); event.Text != "" {
		out = append(out, event.Kind, event.Text)
	}
	return out
}

func countOfState(frames []*protocol.Frame, state string) int {
	total := 0
	for _, frame := range frames {
		if frame.Type == protocol.TypeTaskState && payloadString(frame, "state") == state {
			total++
		}
	}
	return total
}
