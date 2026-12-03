package connector

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/agent/mockagent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// newTestConnector 造一台已配对的桌面：设备凭据是假的，但这些路径都不出网。
func newTestConnector(t *testing.T, mutate func(*config.Config)) *Connector {
	t.Helper()
	paths := testPaths(t)
	cfg := config.Default()
	cfg.TimeoutMinutes = 1
	if mutate != nil {
		mutate(&cfg)
	}
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	if err := config.SaveDevice(paths, config.Device{
		DeviceID:  "3f6b5f2f-0d0d-4b1a-9c1a-1f2e3d4c5b6a",
		Token:     "bt-faketoken-for-tests-only",
		ServerURL: "http://127.0.0.1:1/api/v1",
		PairedAt:  protocol.Stamp(),
	}); err != nil {
		t.Fatal(err)
	}

	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(func() {
		cancel()
		time.Sleep(20 * time.Millisecond)
	})
	// 探测表已不再内置 mock：测试用假适配器替身，不依赖本机装没装真实 CLI。
	// DiscoverFunc 一并注入——resync/重探测（handleAgentsResync → redetect）也走同一份。
	fake := mockagent.New(paths.Runs())
	fake.StepDelay = 5 * time.Millisecond
	fakeDiscovery := func(context.Context, config.Config, config.Paths) *agent.Discovery {
		return &agent.Discovery{Candidates: []agent.Candidate{{
			ID: "mock", Label: fake.Manifest().Label, Manifest: fake.Manifest(), Adapter: fake,
		}}}
	}
	instance, err := New(ctx, paths, Options{Logger: discardLogger(), DiscoverFunc: fakeDiscovery})
	if err != nil {
		t.Fatal(err)
	}
	return instance
}

// replyBox 收下信风要求立刻回给云端的帧。
type replyBox struct{ frames []*protocol.Frame }

func (b *replyBox) respond(frame *protocol.Frame) error {
	b.frames = append(b.frames, frame)
	return nil
}

func taskNewFrame(taskID string) *protocol.Frame {
	return protocol.NewFrame(protocol.TypeTaskNew, taskID+":new:1", taskID, nil, map[string]any{
		"task_id": taskID, "title": "整理周报", "prompt": "把待办拆成三步",
		"agent": "mock", "permission_mode": "auto", "origin": "manual",
		"lease_seconds": 120, "attempt": 1, "brand_new_field": map[string]any{"x": 1},
	})
}

func TestDownlinkTaskNewRunsOnceDespiteRedelivery(t *testing.T) {
	c := newTestConnector(t, nil)
	var box replyBox

	frame := taskNewFrame("task-redeliver")
	if err := c.handleFrame(frame, box.respond); err != nil {
		t.Fatal(err)
	}
	// 云端每 3 秒重新推导待下发帧，重连也会补发：同一帧 ID 只能执行一次。
	if err := c.handleFrame(frame, box.respond); err != nil {
		t.Fatal(err)
	}

	done := waitForFrame(t, c, protocol.TypeTaskDone, 8*time.Second)
	var accepted int
	for _, item := range done {
		if item.Type == protocol.TypeTaskAccepted {
			accepted++
		}
	}
	if accepted != 1 {
		t.Fatalf("补发的同一帧被执行了 %d 次", accepted)
	}
}

func TestResultFrameTruncatesOutbox(t *testing.T) {
	c := newTestConnector(t, nil)
	for i := 0; i < 3; i++ {
		if _, err := c.outbox.Append(protocol.TypeTaskProgress, "task-water", map[string]any{"i": i}); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := c.outbox.Append(protocol.TypeTaskProgress, "task-other", map[string]any{}); err != nil {
		t.Fatal(err)
	}

	result := protocol.Control(protocol.TypeResult, "result:3:0", map[string]any{
		"accepted":   3,
		"duplicates": 0,
		"watermark":  map[string]any{"task-water": float64(2)},
	})
	if err := c.handleFrame(result, nil); err != nil {
		t.Fatal(err)
	}
	frames, _ := c.outbox.Pending(50)
	if len(frames) != 2 {
		t.Fatalf("水位 2 之后的帧才该留下，实际 %v", typesOf(frames))
	}
	for _, frame := range frames {
		if frame.TaskID == "task-water" && *frame.Seq <= 2 {
			t.Fatalf("已被服务端判过的帧没清掉: %v", *frame.Seq)
		}
	}
}

func TestResultFrameLogsRejectedFrame(t *testing.T) {
	c := newTestConnector(t, nil)
	// 非法迁移只记日志：重试没有意义，云端水位已经把本地序号推过去了。
	result := protocol.Control(protocol.TypeResult, "result:0:1", map[string]any{
		"accepted": 0, "duplicates": 1,
		"results": []any{map[string]any{
			"type": "task.state", "task_id": "task-1", "ok": false,
			"error": "invalid_transition", "seq": float64(7),
		}},
	})
	if err := c.handleFrame(result, nil); err != nil {
		t.Fatalf("应答帧不该让会话中断: %v", err)
	}
}

func TestUnknownFrameIsIgnoredWithoutBreakingSession(t *testing.T) {
	c := newTestConnector(t, nil)
	unknown := protocol.Control("task.future_feature", "future:1", map[string]any{"a": 1})
	if err := c.handleFrame(unknown, nil); err != nil {
		t.Fatalf("旧版桌面必须能带着未知帧继续跑: %v", err)
	}
	if got := c.outbox.Len(); got != 0 {
		t.Fatalf("未知帧不该产生上行事件，实际 %d", got)
	}
}

func TestPingIsAnsweredWithPong(t *testing.T) {
	c := newTestConnector(t, nil)
	var box replyBox
	if err := c.handleFrame(protocol.Control(protocol.TypePing, "ping:123", nil), box.respond); err != nil {
		t.Fatal(err)
	}
	if len(box.frames) != 1 || box.frames[0].Type != protocol.TypePong {
		t.Fatalf("ping 应回一个 pong，实际 %v", typesOf(box.frames))
	}
}

func TestAgentsResyncRepliesWithSync(t *testing.T) {
	c := newTestConnector(t, nil)
	var box replyBox
	frame := protocol.Control(protocol.TypeAgentsResync, "resync:1", nil)
	if err := c.handleFrame(frame, box.respond); err != nil {
		t.Fatal(err)
	}
	if len(box.frames) != 1 || box.frames[0].Type != protocol.TypeAgentsSync {
		t.Fatalf("应回一帧 agents.sync，实际 %v", typesOf(box.frames))
	}
	agents, err := json.Marshal(box.frames[0].Payload["agents"])
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(agents), `"id":"mock"`) {
		t.Fatalf("agents.sync 要带能力清单，实际 %s", agents)
	}
	if _, ok := box.frames[0].Payload["policy"]; !ok {
		t.Fatal("agents.sync 应顺带上报本机策略快照")
	}
}

func TestTaskInputForUnknownTaskStillReachesPhone(t *testing.T) {
	c := newTestConnector(t, nil)
	frame := protocol.NewFrame(protocol.TypeTaskInput, "task-dead:input:9", "task-dead", nil,
		map[string]any{"text": "再补一句"})
	if err := c.handleFrame(frame, nil); err != nil {
		t.Fatal(err)
	}
	// 送达失败必须留一条可见的记录，否则手机上只会看到追加指令没有任何反应。
	frames, _ := c.outbox.Pending(10)
	if len(frames) != 1 {
		t.Fatalf("应写出一条说明事件，实际 %v", typesOf(frames))
	}
	event := eventOf(frames[0])
	if event.Kind != protocol.KindLog {
		t.Fatalf("说明事件应降级为 log，实际 %q", event.Kind)
	}
	if !strings.Contains(event.Text, "桌面未能接收追加指令") {
		t.Fatalf("要说清楚为什么没送达，实际 %q", event.Text)
	}
}

func TestTaskCancelForUnknownTaskIsHarmless(t *testing.T) {
	c := newTestConnector(t, nil)
	frame := protocol.NewFrame(protocol.TypeTaskCancel, "task-gone:cancel", "task-gone", nil, nil)
	if err := c.handleFrame(frame, nil); err != nil {
		t.Fatalf("取消一个本机没有的任务不该报错: %v", err)
	}
	if got := c.outbox.Len(); got != 0 {
		t.Fatalf("本机没跑的任务不该由桌面写终态，实际 %d 帧", got)
	}
}

func TestRemoteApprovalWritesSentinel(t *testing.T) {
	c := newTestConnector(t, nil)
	approve := protocol.NewFrame(protocol.TypeTaskApprove, "task-ap:approve", "task-ap", nil,
		map[string]any{"reason": "手机上点了确认"})
	if err := c.handleFrame(approve, nil); err != nil {
		t.Fatal(err)
	}
	approved, decided := c.policy.ReadSentinel("task-ap")
	if !approved || !decided {
		t.Fatalf("远端确认没落到哨兵文件: approved=%v decided=%v", approved, decided)
	}

	deny := protocol.NewFrame(protocol.TypeTaskDeny, "task-dn:deny", "task-dn", nil, nil)
	if err := c.handleFrame(deny, nil); err != nil {
		t.Fatal(err)
	}
	if approved, _ := c.policy.ReadSentinel("task-dn"); approved {
		t.Fatal("远端拒绝应写成 DENIED")
	}
}

func TestDeviceRevokedUnbinds(t *testing.T) {
	c := newTestConnector(t, nil)
	if _, err := c.outbox.Append(protocol.TypeTaskProgress, "task-leak", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	if c.outbox.Len() == 0 {
		t.Fatal("测试前置条件：队列里要有待发帧")
	}

	frame := protocol.Control(protocol.TypeDeviceRevoked, "device:revoked",
		map[string]any{"reason": "用户已吊销该设备，需要重新配对"})
	err := c.handleFrame(frame, nil)
	if !errors.Is(err, ErrRebindNeeded) {
		t.Fatalf("吊销必须让主循环停止重连，实际 %v", err)
	}
	if _, err := os.Stat(c.paths.Device()); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("设备凭据必须立刻删掉，否则重启会拿废令牌一直重连")
	}
	if got := c.outbox.Len(); got != 0 {
		t.Fatalf("旧设备的待发事件不该再送上去，实际 %d", got)
	}
}

func TestHandleFramesKeepsGoingAfterOneFailure(t *testing.T) {
	c := newTestConnector(t, nil)
	// 一个不合契约的 task.new 不能挡住后面真正的任务。
	bad := protocol.NewFrame(protocol.TypeTaskNew, "bad:new:1", "", nil, map[string]any{"agent": "mock"})
	good := taskNewFrame("task-after-bad")
	if err := c.handleFrames([]*protocol.Frame{bad, good}, nil); err != nil {
		t.Fatal(err)
	}
	waitForFrame(t, c, protocol.TypeTaskAccepted, 5*time.Second)
}

func TestHelloPayloadCarriesCapabilitiesAndPolicy(t *testing.T) {
	c := newTestConnector(t, func(cfg *config.Config) {
		cfg.Workspaces = []config.Workspace{{Path: t.TempDir(), Label: "仓库", Writable: true}}
		cfg.RequireApproval = true
	})
	payload := c.helloPayload()
	if payload["connector_version"] != Version {
		t.Fatalf("要上报信风版本，实际 %v", payload["connector_version"])
	}
	if _, ok := payload["active_tasks"].([]string); !ok {
		t.Fatalf("active_tasks 必须是字符串数组: %+v", payload["active_tasks"])
	}
	policy, ok := payload["policy"].(map[string]any)
	if !ok {
		t.Fatal("policy 缺失")
	}
	if policy["require_approval"] != true {
		t.Fatalf("策略快照要如实上报审批开关: %+v", policy)
	}
	// 令牌绝不能出现在 hello 里。
	data, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(data), "bt-faketoken") {
		t.Fatal("hello 泄漏了设备令牌")
	}
	for _, key := range []string{"env", "token", "auth"} {
		if _, ok := payload[key]; ok {
			t.Fatalf("hello 不该带 %q 字段", key)
		}
	}
}

// TestLocalPolicyReportsUsableWorkspacePaths 是端到端联调抓出来的：路径打成 ~ 之后，
// 云端拿手机回填的 workdir 永远匹配不上白名单，正经指派会被 422 拒掉。
func TestLocalPolicyReportsUsableWorkspacePaths(t *testing.T) {
	cfg := config.Default()
	cfg.Workspaces = []config.Workspace{{Path: `C:\Users\me\code\repo`, Writable: true}}
	policy := LocalPolicy(cfg)
	workspaces, ok := policy["workspaces"].([]map[string]any)
	if !ok || len(workspaces) != 1 {
		t.Fatalf("workspaces 应有一项，实际 %v", policy["workspaces"])
	}
	path, _ := workspaces[0]["path"].(string)
	if path != "C:/Users/me/code/repo" {
		t.Fatalf("上报的目录要能原样回填成 workdir，实际 %q", path)
	}
	if strings.HasPrefix(path, "~") {
		t.Fatalf("不能再打成形参：云端与手机端都要能对上这个路径")
	}
}

// waitForFrame 直接翻本地队列，返回当时的全部帧。
func waitForFrame(t *testing.T, c *Connector, frameType string, timeout time.Duration) []*protocol.Frame {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		frames, _ := c.outbox.Pending(protocol.MaxFramesPerBatch)
		for _, frame := range frames {
			if frame.Type == frameType {
				return frames
			}
		}
		if time.Now().After(deadline) {
			t.Fatalf("%s 内没等到 %s 帧，队列 %v", timeout, frameType, typesOf(frames))
		}
		time.Sleep(10 * time.Millisecond)
	}
}
