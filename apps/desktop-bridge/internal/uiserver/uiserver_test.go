package uiserver

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/agent/mockagent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// testTimeout 是"等本机闸门动起来"的上限：哨兵靠 500 毫秒一轮轮询，测试不能靠 sleep 猜。
const testTimeout = 8 * time.Second

// fixture 用真件搭一台不连云端的桌面：连接器、执行器、闸门、上行队列都是生产的，
// 只是没有网络会话——界面点的按钮必须真的落到本机哨兵文件上，测试才算数。
type fixture struct {
	paths  config.Paths
	cfg    config.Config
	engine *connector.Connector
	server *Server
	base   string
	token  string
	client *http.Client
}

func newFixture(t *testing.T, mutate func(*config.Config)) *fixture {
	t.Helper()
	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.ServerURL = "http://127.0.0.1:8000/api/v1"
	cfg.TimeoutMinutes = 1
	cfg.RequireApproval = true
	cfg.Workspaces = []config.Workspace{{
		Path: filepath.Join(paths.Home, "repos"), Label: "repos", Writable: true,
	}}
	if mutate != nil {
		mutate(&cfg)
	}
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	if err := config.SaveDevice(paths, config.Device{
		DeviceID: "device-test", Token: "令牌不进任何响应", ServerURL: cfg.ServerURL,
	}); err != nil {
		t.Fatal(err)
	}

	fake := mockagent.New(paths.Runs())
	fake.StepDelay = 5 * time.Millisecond
	discovery := &agent.Discovery{Candidates: []agent.Candidate{{
		ID: "mock", Label: fake.Manifest().Label, Manifest: fake.Manifest(), Adapter: fake,
	}}}
	ctx, cancel := context.WithCancel(context.Background())
	engine, err := connector.New(ctx, paths, connector.Options{Logger: testLogger(), Discovery: discovery})
	if err != nil {
		cancel()
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: engine, Refresh: 40 * time.Millisecond})
	if err != nil {
		cancel()
		t.Fatal(err)
	}
	port, err := server.Start(ctx)
	if err != nil {
		cancel()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cancel()
		time.Sleep(30 * time.Millisecond)
	})
	return &fixture{
		paths: paths, cfg: cfg, engine: engine, server: server,
		base:   fmt.Sprintf("http://127.0.0.1:%d", port),
		token:  server.Token(),
		client: &http.Client{Transport: &http.Transport{}},
	}
}

func testLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, &slog.HandlerOptions{Level: slog.LevelError + 1}))
}

// submit 走执行器真正的入口（等价于收到下行 task.new），不从界面伪造状态。
func (f *fixture) submit(taskID string) {
	f.engine.Runner().Submit(protocol.TaskSpec{
		TaskID: taskID, Title: "整理周报", Prompt: "把本周改动汇总成周报", Agent: "mock",
		PermissionMode: "auto", Origin: "manual", Attempt: 1,
	})
}

func (f *fixture) request(t *testing.T, method, path string, body any, token string) *http.Response {
	t.Helper()
	var reader io.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		reader = bytes.NewReader(data)
	}
	req, err := http.NewRequestWithContext(context.Background(), method, f.base+path, reader)
	if err != nil {
		t.Fatal(err)
	}
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	response, err := f.client.Do(req)
	if err != nil {
		t.Fatalf("%s %s 请求失败: %v", method, path, err)
	}
	return response
}

// get 解码一个成功响应；状态码不对就把响应体原样打出来，别让下一个断言去猜空结构。
func (f *fixture) get(t *testing.T, path string, target any) {
	t.Helper()
	response := f.request(t, http.MethodGet, path, nil, f.token)
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("GET %s 返回 %d: %s", path, response.StatusCode, readAll(t, response.Body))
	}
	if err := json.NewDecoder(response.Body).Decode(target); err != nil {
		t.Fatalf("GET %s 解码失败: %v", path, err)
	}
}

func (f *fixture) post(t *testing.T, path string, body any) (int, map[string]any) {
	t.Helper()
	response := f.request(t, http.MethodPost, path, body, f.token)
	defer response.Body.Close()
	data, err := io.ReadAll(response.Body)
	if err != nil {
		t.Fatal(err)
	}
	payload := map[string]any{}
	if len(bytes.TrimSpace(data)) > 0 {
		if err := json.Unmarshal(data, &payload); err != nil {
			t.Fatalf("POST %s 返回的不是 JSON: %s", path, string(data))
		}
	}
	return response.StatusCode, payload
}

func readAll(t *testing.T, reader io.Reader) string {
	t.Helper()
	data, err := io.ReadAll(reader)
	if err != nil {
		return err.Error()
	}
	return string(data)
}

// waitPhase 轮询界面真正看到的快照；phase 为空表示等这个任务从本机消失。
func (f *fixture) waitPhase(t *testing.T, taskID, phase string) snapshotView {
	t.Helper()
	deadline := time.Now().Add(testTimeout)
	var last snapshotView
	for time.Now().Before(deadline) {
		f.get(t, "/api/snapshot", &last)
		found := false
		for _, task := range last.Tasks {
			if task.ID == taskID {
				found = true
				if phase != "" && task.Phase == phase {
					return last
				}
			}
		}
		if phase == "" && !found {
			return last
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("等不到任务 %s 的阶段 %q，当前 %+v", taskID, phase, last.Tasks)
	return last
}

// frames 直接读队列文件：再开一个 store.Outbox 会拿第二份游标去写 state.json，
// 那等于让测试和真引擎抢同一份序号。
func (f *fixture) frames(t *testing.T) []*protocol.Frame {
	t.Helper()
	file, err := os.Open(f.paths.Outbox())
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		t.Fatal(err)
	}
	defer file.Close()
	var out []*protocol.Frame
	scanner := bufio.NewScanner(file)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var frame protocol.Frame
		if err := json.Unmarshal([]byte(line), &frame); err != nil {
			t.Fatalf("队列里出现了坏行: %v / %s", err, line)
		}
		out = append(out, &frame)
	}
	if err := scanner.Err(); err != nil {
		t.Fatal(err)
	}
	return out
}

func (f *fixture) waitForFrame(t *testing.T, frameType string) *protocol.Frame {
	t.Helper()
	deadline := time.Now().Add(testTimeout)
	for time.Now().Before(deadline) {
		for _, frame := range f.frames(t) {
			if frame.Type == frameType {
				return frame
			}
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("队列里等不到 %s 帧", frameType)
	return nil
}

func (f *fixture) lastFrameOfType(t *testing.T, frameType string) *protocol.Frame {
	t.Helper()
	var found *protocol.Frame
	for _, frame := range f.frames(t) {
		if frame.Type == frameType {
			found = frame
		}
	}
	if found == nil {
		t.Fatalf("队列里没有 %s 帧", frameType)
	}
	return found
}

func (f *fixture) readSentinel(t *testing.T, taskID string, approved bool) string {
	t.Helper()
	path := f.policy().Sentinel(taskID, approved)
	deadline := time.Now().Add(testTimeout)
	var err error
	var data []byte
	for time.Now().Before(deadline) {
		data, err = os.ReadFile(path)
		if err == nil {
			return string(data)
		}
		if !errors.Is(err, os.ErrNotExist) {
			t.Fatalf("读哨兵失败: %v", err)
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("等不到哨兵文件 %s: %v", path, err)
	return ""
}

func (f *fixture) policy() *connector.Policy {
	return connector.NewPolicy(f.cfg, f.paths)
}

func TestLocalAPILocksTheDoor(t *testing.T) {
	fixture := newFixture(t, nil)
	response := fixture.request(t, http.MethodGet, "/api/snapshot", nil, "")
	response.Body.Close()
	if response.StatusCode != http.StatusUnauthorized {
		t.Fatalf("没带令牌应该 401，实际 %d", response.StatusCode)
	}
	response = fixture.request(t, http.MethodGet, "/api/snapshot", nil, strings.Repeat("0", 64))
	response.Body.Close()
	if response.StatusCode != http.StatusUnauthorized {
		t.Fatalf("错令牌应该 401，实际 %d", response.StatusCode)
	}

	// DNS rebinding：网页把域名指到 127.0.0.1 也进不来，Host 必须是本机地址。
	req, err := http.NewRequest(http.MethodGet, fixture.base+"/api/snapshot", nil)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Authorization", "Bearer "+fixture.token)
	req.Host = "evil.example"
	response, err = fixture.client.Do(req)
	if err != nil {
		t.Fatalf("伪 Host 请求本就该在本机地址上成功送达：网络层不该是它被挡住的原因: %v", err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusForbidden {
		t.Fatalf("外来 Host 应该 403，实际 %d", response.StatusCode)
	}
}

func TestSnapshotSaysWhatNeedsAttention(t *testing.T) {
	fixture := newFixture(t, nil)
	fixture.submit("task-buttons")

	view := fixture.waitPhase(t, "task-buttons", connector.PhaseAwaitingApproval)
	if view.DeviceName == "" || view.Version == "" {
		t.Fatalf("快照少了本机身份: %+v", view)
	}
	if !view.Paired || view.DeviceID != "device-test" {
		t.Fatalf("配对状态不对: paired=%v device=%q", view.Paired, view.DeviceID)
	}
	if view.Waiting != 1 || !view.RequireApproval {
		t.Fatalf("闸门没体现在快照里: waiting=%d require=%v", view.Waiting, view.RequireApproval)
	}
	task := view.Tasks[0]
	if task.PhaseText != "等你确认" {
		t.Fatalf("阶段文案应与托盘同一份措辞，实际 %q", task.PhaseText)
	}
	if strings.Join(task.Actions, ",") != "approve,deny,cancel" {
		t.Fatalf("等确认的任务能摆的按钮不对: %+v", task.Actions)
	}
	if task.Agent != "mock" || task.Title != "整理周报" {
		t.Fatalf("任务基本字段不对: %+v", task)
	}
	if view.Paths.Logs != fixture.paths.Logs() || view.Paths.Runs != fixture.paths.Runs() {
		t.Fatalf("路径没带全: %+v", view.Paths)
	}
	if len(view.Agents) != 1 || !view.Agents[0].Available {
		t.Fatalf("能力清单不对: %+v", view.Agents)
	}
	if view.Connection != "未连上" {
		t.Fatalf("没跑过会话就该说未连上，不能拿配置假装在线: %q", view.Connection)
	}
}

func TestApproveFromLocalAPIRunsTheTask(t *testing.T) {
	fixture := newFixture(t, nil)
	fixture.submit("task-approve")
	fixture.waitPhase(t, "task-approve", connector.PhaseAwaitingApproval)

	status, payload := fixture.post(t, "/api/tasks/task-approve/approve", map[string]any{"reason": "界面点的批准"})
	if status != http.StatusOK {
		t.Fatalf("批准失败 %d: %+v", status, payload)
	}
	if note := fixture.readSentinel(t, "task-approve", true); !strings.Contains(note, "界面点的批准") {
		t.Fatalf("哨兵没记下界面上填的理由: %q", note)
	}
	fixture.waitPhase(t, "task-approve", "")
	done := fixture.waitForFrame(t, protocol.TypeTaskDone)
	if text := frameText(done); !strings.Contains(text, "执行结束") {
		t.Fatalf("活动文案不对: %q", text)
	}
}

func TestDenyFromLocalAPIEndsTheTask(t *testing.T) {
	fixture := newFixture(t, nil)
	fixture.submit("task-deny")
	fixture.waitPhase(t, "task-deny", connector.PhaseAwaitingApproval)

	status, payload := fixture.post(t, "/api/tasks/task-deny/deny", map[string]any{"reason": "这个目录我不想跑"})
	if status != http.StatusOK {
		t.Fatalf("拒绝失败 %d: %+v", status, payload)
	}
	if note := fixture.readSentinel(t, "task-deny", false); note == "" {
		t.Fatal("没写拒绝哨兵")
	}
	fixture.waitPhase(t, "task-deny", "")
	cancelled := fixture.lastFrameOfType(t, protocol.TypeTaskState)
	if cancelled.Payload["state"] != "cancelled" {
		t.Fatalf("拒绝后没写取消终态: %+v", cancelled.Payload)
	}
	if cancelled.Payload["error_code"] != connector.ReasonDeniedOnDesktop {
		t.Fatalf("拒绝原因码不对: %+v", cancelled.Payload)
	}
	if cancelled.Payload["detail"] != "这个目录我不想跑" {
		t.Fatalf("界面上填的理由要跟着上行: %+v", cancelled.Payload)
	}
}

func TestLocalAPIRefusesActionsThePhaseDoesNotAllow(t *testing.T) {
	fixture := newFixture(t, nil)
	fixture.submit("task-known")
	fixture.waitPhase(t, "task-known", connector.PhaseAwaitingApproval)

	// 本机没这个任务：不能凭空落一个哨兵，那会让界面以为已经确认过。
	status, payload := fixture.post(t, "/api/tasks/task-never-sent/approve", nil)
	if status != http.StatusConflict {
		t.Fatalf("未知任务应该 409，实际 %d %+v", status, payload)
	}
	// 还在等确认，追加指令收不了。
	status, payload = fixture.post(t, "/api/tasks/task-known/input", map[string]any{"text": "再加一节"})
	if status != http.StatusConflict {
		t.Fatalf("等待确认时收指令应该 409，实际 %d %+v", status, payload)
	}
	if status, _ := fixture.post(t, "/api/tasks/task-known/cancel", nil); status != http.StatusOK {
		t.Fatalf("取消失败: %d", status)
	}
	fixture.waitPhase(t, "task-known", "")
	if status, _ := fixture.post(t, "/api/tasks/task-known/approve", nil); status != http.StatusConflict {
		t.Fatalf("已消失的任务再批准应该 409，实际 %d", status)
	}
}

func TestConfigPageWritesBackWithoutEatingAdvancedSections(t *testing.T) {
	const original = `server_url = "http://127.0.0.1:8000/api/v1"
transport = "websocket"
device_name = "asionm-work"
max_parallel = 2
timeout_minutes = 30
require_approval = true

# 这段是手写的调用形态，界面不能把它清掉
[[workspaces]]
  path = "D:/project/demo"
  label = "demo"
  writable = true

[agents.codebuddy]
  binary = "codebuddy"
  args = ["--print"]
`
	fixture := newFixture(t, nil)
	if err := os.WriteFile(fixture.paths.Config(), []byte(original), 0o600); err != nil {
		t.Fatal(err)
	}

	var loaded configView
	fixture.get(t, "/api/config", &loaded)
	if loaded.Panel.DeviceName != "asionm-work" || !loaded.Panel.RequireApproval {
		t.Fatalf("读出来的配置不对: %+v", loaded.Panel)
	}
	if len(loaded.ExtraAgents) != 1 || loaded.ExtraAgents[0] != "codebuddy" {
		t.Fatalf("没把 agents 段落露出来: %+v", loaded.ExtraAgents)
	}

	panel := loaded.Panel
	panel.MaxParallel = 5
	panel.RequireApproval = false
	panel.Workspaces = append(panel.Workspaces, config.Workspace{
		Path: filepath.Join(fixture.paths.Home, "repos"), Writable: true,
	})
	response := fixture.request(t, http.MethodPut, "/api/config", panel, fixture.token)
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("保存失败 %d: %s", response.StatusCode, readAll(t, response.Body))
	}
	var saved configSaveView
	if err := json.NewDecoder(response.Body).Decode(&saved); err != nil {
		t.Fatal(err)
	}
	if !saved.RestartNeeded {
		t.Fatal("改了并发必须说明要重启才生效")
	}
	current := readConfigFile(t, fixture.paths.Config())
	if !strings.Contains(current, "max_parallel = 5") {
		t.Fatalf("新值没落盘: %s", current)
	}
	if !strings.Contains(current, "[agents.codebuddy]") || !strings.Contains(current, `"--print"`) {
		t.Fatalf("界面把 agents 段落弄丢了: %s", current)
	}
	if strings.Contains(current, "# 这段是手写的调用形态") {
		t.Fatalf("编码器本来就不保留注释，别对界面撒谎: %s", current)
	}
	backup := readConfigFile(t, fixture.paths.ConfigBackup())
	if !strings.Contains(backup, "# 这段是手写的调用形态") {
		t.Fatalf("原文该完整留在备份里: %s", backup)
	}
	reloaded, err := fixture.paths.Load()
	if err != nil {
		t.Fatalf("写回的配置读不回来了: %v", err)
	}
	if len(reloaded.Workspaces) != 2 || reloaded.Workspaces[1].Label == "" {
		t.Fatalf("工作目录没被规整: %+v", reloaded.Workspaces)
	}
	if reloaded.Agents["codebuddy"].Binary != "codebuddy" {
		t.Fatalf("agents 段落丢了调用形态: %+v", reloaded.Agents)
	}
}

func TestConfigPageRejectsBrokenValues(t *testing.T) {
	fixture := newFixture(t, nil)
	before := readConfigFile(t, fixture.paths.Config())

	var loaded configView
	fixture.get(t, "/api/config", &loaded)
	panel := loaded.Panel
	panel.ServerURL = "not-a-url"
	response := fixture.request(t, http.MethodPut, "/api/config", panel, fixture.token)
	defer response.Body.Close()
	if response.StatusCode != http.StatusBadRequest {
		t.Fatalf("非法 server_url 应该 400，实际 %d", response.StatusCode)
	}
	if after := readConfigFile(t, fixture.paths.Config()); after != before {
		t.Fatal("校验没过却把配置改了")
	}

	panel = loaded.Panel
	panel.Transport = "信鸽"
	response = fixture.request(t, http.MethodPut, "/api/config", panel, fixture.token)
	defer response.Body.Close()
	if response.StatusCode != http.StatusBadRequest {
		t.Fatalf("非法 transport 应该 400，实际 %d", response.StatusCode)
	}
	if after := readConfigFile(t, fixture.paths.Config()); after != before {
		t.Fatal("校验没过却把配置改了")
	}
}

func TestBlankWorkspaceRowsAreDropped(t *testing.T) {
	fixture := newFixture(t, nil)
	var loaded configView
	fixture.get(t, "/api/config", &loaded)

	panel := loaded.Panel
	kept := filepath.Join(fixture.paths.Home, "repos")
	panel.Workspaces = []config.Workspace{
		{Path: kept, Writable: true},
		{Path: "   ", Label: "还没填"}, // 界面上"添加目录"点了没写完的那一行
		{Path: kept, Label: "重复的"},
	}
	response := fixture.request(t, http.MethodPut, "/api/config", panel, fixture.token)
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("保存失败 %d: %s", response.StatusCode, readAll(t, response.Body))
	}
	reloaded, err := fixture.paths.Load()
	if err != nil {
		t.Fatalf("写回的配置读不回来了: %v", err)
	}
	// 空行是用户还没填完，不是有效条目：写进去会让每一次指派都被白名单判死。
	if len(reloaded.Workspaces) != 1 || reloaded.Workspaces[0].Path != filepath.Clean(kept) {
		t.Fatalf("空行或重复项没被收掉: %+v", reloaded.Workspaces)
	}
	if reloaded.Workspaces[0].Label != "repos" {
		t.Fatalf("没给标签时该用目录名: %+v", reloaded.Workspaces[0])
	}
}

func TestLogsEndpointTailsAndMasks(t *testing.T) {
	fixture := newFixture(t, nil)
	lines := "time=2026-11-18T10:00:00Z level=INFO msg=信风启动\n" +
		"time=2026-11-18T10:00:01Z level=INFO msg=握手完成 token=sk-ant-abcdefghijklmnopqrstuvwxyz1234\n" +
		"time=2026-11-18T10:00:02Z level=INFO msg=界面已确认任务 task_id=task-logs\n"
	if err := os.WriteFile(fixture.paths.Logs(), []byte(lines), 0o600); err != nil {
		t.Fatal(err)
	}
	var view logsView
	fixture.get(t, "/api/logs?tail=2", &view)
	if !view.OK || len(view.Lines) != 2 {
		t.Fatalf("只该给最后两行: %+v", view)
	}
	if strings.Contains(strings.Join(view.Lines, "\n"), "sk-ant-abcdefghijklmnopqrstuvwxyz1234") {
		t.Fatalf("日志尾部把厂商密钥原样给了界面: %+v", view.Lines)
	}
	if !strings.Contains(view.Lines[1], "界面已确认任务") {
		t.Fatalf("最后一行不对: %+v", view.Lines)
	}

	var fallback logsView
	fixture.get(t, "/api/logs?tail=0", &fallback)
	if !fallback.OK || len(fallback.Lines) != 3 {
		t.Fatalf("tail=0 该回到默认条数而不是读空: %+v", fallback)
	}
}

func TestEventStreamCarriesFrames(t *testing.T) {
	fixture := newFixture(t, nil)
	response := fixture.request(t, http.MethodGet, "/api/events", nil, fixture.token)
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("事件流没起来: %d", response.StatusCode)
	}
	if got := response.Header.Get("Content-Type"); !strings.HasPrefix(got, "text/event-stream") {
		t.Fatalf("事件流内容类型不对: %q", got)
	}
	stream := newEventStream(response.Body)

	// 首帧必须是快照：界面打开就要有内容，不能让它自己猜。
	var first snapshotView
	decode(t, stream.next(t, EventSnapshot), &first)
	if first.Version == "" {
		t.Fatalf("首帧快照是空的: %+v", first)
	}

	fixture.submit("task-stream")
	var activity activityView
	decode(t, stream.next(t, EventActivity), &activity)
	if activity.TaskID != "task-stream" {
		t.Fatalf("活动事件没带上任务: %+v", activity)
	}
	if activity.Text == "" {
		t.Fatalf("活动事件没有可读文案: %+v", activity)
	}
}

func TestEngineFailureStillOpensTheWindow(t *testing.T) {
	paths := config.Paths{Home: filepath.Join(t.TempDir(), "empty-home")}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Notice: "这台机器还没配对"})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	port, err := server.Start(ctx)
	if err != nil {
		t.Fatal(err)
	}
	client := &http.Client{Transport: &http.Transport{}}
	snapshot := fetch(t, client, port, server.Token(), http.MethodGet, "/api/snapshot", nil)
	defer snapshot.Body.Close()
	var view snapshotView
	if err := json.NewDecoder(snapshot.Body).Decode(&view); err != nil {
		t.Fatal(err)
	}
	if view.Notice != "这台机器还没配对" || view.Paired {
		t.Fatalf("引擎没起来时界面要如实说: %+v", view)
	}
	// 没有执行器就不能确认任务，但也不能让界面以为点成功了。
	decision := fetch(t, client, port, server.Token(), http.MethodPost, "/api/tasks/x/approve", nil)
	defer decision.Body.Close()
	if decision.StatusCode != http.StatusServiceUnavailable {
		t.Fatalf("引擎没在跑时确认任务该 503，实际 %d", decision.StatusCode)
	}
}

// 关窗口必须是"请求退出"而不是杀进程：正在跑的 Agent 要有终态可上报，
// 云端才能立刻收敛，而不是等租约过期。
func TestShutdownRequestAsksTheEngineToLeave(t *testing.T) {
	paths := config.Paths{Home: filepath.Join(t.TempDir(), "shutdown-home")}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	called := make(chan struct{}, 1)
	server, err := New(Options{
		Paths: paths, Logger: testLogger(),
		OnShutdown: func() { called <- struct{}{} },
	})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	port, err := server.Start(ctx)
	if err != nil {
		t.Fatal(err)
	}
	client := &http.Client{Transport: &http.Transport{}}
	response := fetch(t, client, port, server.Token(), http.MethodPost, "/api/shutdown", nil)
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("退出请求该先应答，实际 %d", response.StatusCode)
	}
	select {
	case <-called:
	case <-time.After(3 * time.Second):
		t.Fatal("应答之后没把退出请求交给命令层")
	}

	// 没有接退出请求的实现（比如没传回调）要老实说不支持，不能假装已经退出。
	bare, err := New(Options{Paths: paths, Logger: testLogger()})
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodPost, "/api/shutdown", nil)
	req.Header.Set("Authorization", "Bearer "+bare.Token())
	// httptest 造的请求默认 Host 是 example.com，本机的 Host 闸门会先把它挡掉，
	// 这里要的是"过了门禁之后如实说 501"。
	req.Host = "127.0.0.1:54321"
	recorder := httptest.NewRecorder()
	bare.Handler().ServeHTTP(recorder, req)
	if recorder.Code != http.StatusNotImplemented {
		t.Fatalf("没回调时该 501，实际 %d: %s", recorder.Code, recorder.Body.String())
	}
}

func TestRedetectRefreshesTheCapabilityList(t *testing.T) {
	fixture := newFixture(t, nil)
	status, payload := fixture.post(t, "/api/agents/redetect", nil)
	if status != http.StatusOK {
		t.Fatalf("重新探测失败 %d: %+v", status, payload)
	}
	agents, ok := payload["agents"].([]any)
	if !ok || len(agents) == 0 {
		t.Fatalf("响应里没带能力清单: %+v", payload)
	}
}

// newInstallFixture 与 newFixture 同一套底座，但本机是"codebuddy 没装"的状态，
// 且安装函数可注入——npm install 不在测试里真跑。
func newInstallFixture(t *testing.T, mutate func(*config.Config)) *fixture {
	t.Helper()
	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.ServerURL = "http://127.0.0.1:8000/api/v1"
	if mutate != nil {
		mutate(&cfg)
	}
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	if err := config.SaveDevice(paths, config.Device{
		DeviceID: "device-test", Token: "令牌不进任何响应", ServerURL: cfg.ServerURL,
	}); err != nil {
		t.Fatal(err)
	}

	fake := mockagent.New(paths.Runs())
	installed := false
	discovery := func() *agent.Discovery {
		if installed {
			return &agent.Discovery{Candidates: []agent.Candidate{{
				ID: "codebuddy", Label: "CodeBuddy Code",
				Manifest: agent.Manifest{ID: "codebuddy", Label: "CodeBuddy Code", Available: true, Version: "2.178.1"},
				Adapter:  fake,
			}}}
		}
		return &agent.Discovery{Candidates: []agent.Candidate{
			{ID: "codebuddy", Label: "CodeBuddy Code",
				Reason: "PATH 与常见安装目录里没找到 codebuddy（可在 config.toml 的 agents.codebuddy.binary 指定绝对路径）"},
			{ID: "shell", Label: "自定义命令", Reason: "未配置 [[agents]] shell 段"},
		}}
	}
	ctx, cancel := context.WithCancel(context.Background())
	engine, err := connector.New(ctx, paths, connector.Options{
		Logger: testLogger(),
		DiscoverFunc: func(context.Context, config.Config, config.Paths) *agent.Discovery {
			return discovery()
		},
		InstallFunc: func(_ context.Context, _ string) (string, error) {
			installed = true
			return "已通过 npm 安装 @tencent-ai/codebuddy-code", nil
		},
	})
	if err != nil {
		cancel()
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: engine, Refresh: 40 * time.Millisecond})
	if err != nil {
		cancel()
		t.Fatal(err)
	}
	port, err := server.Start(ctx)
	if err != nil {
		cancel()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cancel()
		time.Sleep(30 * time.Millisecond)
	})
	return &fixture{
		paths: paths, cfg: cfg, engine: engine, server: server,
		base:   fmt.Sprintf("http://127.0.0.1:%d", port),
		token:  server.Token(),
		client: &http.Client{Transport: &http.Transport{}},
	}
}

func TestInstallEndpointReportsMissingAgentWithReason(t *testing.T) {
	fixture := newInstallFixture(t, nil)
	var snap snapshotView
	fixture.get(t, "/api/snapshot", &snap)
	var codebuddy *agentView
	for index := range snap.Agents {
		if snap.Agents[index].ID == "codebuddy" {
			codebuddy = &snap.Agents[index]
		}
	}
	if codebuddy == nil || codebuddy.Available {
		t.Fatalf("快照里要有未安装的 codebuddy 候选: %+v", snap.Agents)
	}
	if !codebuddy.CanAutoInstall {
		t.Fatalf("没装且没自定义路径时应标记可自动安装: %+v", codebuddy)
	}
	if codebuddy.Reason == "" {
		t.Fatal("候选要带不可用原因，界面才能解释为什么接不了单")
	}
	// 界面靠结构化字段决定"给不给安装按钮、要不要显示排障文字"，
	// 不解析中文原因串——文案一改界面就错。
	if !codebuddy.MissingInstall || !codebuddy.Supported {
		t.Fatalf("没装的插件库条目要标成 missing_install 且 supported: %+v", codebuddy)
	}
	if codebuddy.InstallCommand == "" || codebuddy.AuthHint == "" {
		t.Fatalf("插件库条目要带安装命令与登录指引: %+v", codebuddy)
	}
}

func TestInstallEndpointInstallsAndRedetects(t *testing.T) {
	fixture := newInstallFixture(t, nil)
	status, payload := fixture.post(t, "/api/agents/install", map[string]string{"id": "codebuddy"})
	if status != http.StatusAccepted {
		t.Fatalf("安装应 202 立即返回，实际 %d: %+v", status, payload)
	}

	deadline := time.Now().Add(testTimeout)
	var last snapshotView
	for time.Now().Before(deadline) {
		fixture.get(t, "/api/snapshot", &last)
		ready := false
		for _, item := range last.Agents {
			if item.ID == "codebuddy" && item.Available {
				ready = true
			}
		}
		if ready && !last.InstallRunning {
			return
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("装完应自动重新探测并清掉安装标记: %+v", last)
}

func TestInstallEndpointRejectsUnneededInstall(t *testing.T) {
	fixture := newInstallFixture(t, nil)
	status, payload := fixture.post(t, "/api/agents/install", map[string]string{"id": "codex"})
	if status != http.StatusConflict {
		t.Fatalf("不需要安装的 id 应 409，实际 %d: %+v", status, payload)
	}

	// 已配置自定义 binary 时同样拒绝：那是路径问题，不是没装。
	fixture2 := newInstallFixture(t, func(cfg *config.Config) {
		conf := cfg.Agents["codebuddy"]
		conf.Binary = "D:/tools/codebuddy.cmd"
		cfg.Agents["codebuddy"] = conf
	})
	status, payload = fixture2.post(t, "/api/agents/install", map[string]string{"id": "codebuddy"})
	if status != http.StatusConflict {
		t.Fatalf("自定义 binary 时应 409，实际 %d: %+v", status, payload)
	}
}

func fetch(t *testing.T, client *http.Client, port int, token, method, path string, body io.Reader) *http.Response {
	t.Helper()
	req, err := http.NewRequest(method, fmt.Sprintf("http://127.0.0.1:%d%s", port, path), body)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Authorization", "Bearer "+token)
	response, err := client.Do(req)
	if err != nil {
		t.Fatalf("%s %s 失败: %v", method, path, err)
	}
	return response
}

func readConfigFile(t *testing.T, path string) string {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("读 %s 失败: %v", path, err)
	}
	return string(data)
}

func decode(t *testing.T, payload string, target any) {
	t.Helper()
	if err := json.Unmarshal([]byte(payload), target); err != nil {
		t.Fatalf("事件数据解不开: %v / %s", err, payload)
	}
}

// eventStream 按 SSE 规矩把 event/data 行拼回一条事件；界面用的就是这个形状。
type eventStream struct {
	lines chan string
}

func newEventStream(reader io.Reader) *eventStream {
	scanner := bufio.NewScanner(reader)
	scanner.Buffer(make([]byte, 0, 64<<10), 1<<20)
	stream := &eventStream{lines: make(chan string, 64)}
	go func() {
		defer close(stream.lines)
		for scanner.Scan() {
			stream.lines <- scanner.Text()
		}
	}()
	return stream
}

func (s *eventStream) next(t *testing.T, want string) string {
	t.Helper()
	var name, data string
	timeout := time.After(testTimeout)
	for {
		select {
		case line, ok := <-s.lines:
			if !ok {
				t.Fatalf("事件流断在等 %q 的路上", want)
			}
			switch {
			case strings.HasPrefix(line, "event: "):
				name = strings.TrimSpace(strings.TrimPrefix(line, "event: "))
			case strings.HasPrefix(line, "data: "):
				data = strings.TrimPrefix(line, "data: ")
			case line == "":
				if name == want && data != "" {
					found := data
					name, data = "", ""
					return found
				}
				// 快照与活动交错来，不属于本次等待的那条丢掉继续等。
				name, data = "", ""
			}
		case <-timeout:
			t.Fatalf("等不到事件 %q", want)
		}
	}
}
