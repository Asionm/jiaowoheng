package trayui_test

import (
	"regexp"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/trayui"
)

func snapshot(online bool, tasks ...connector.LocalTask) connector.Snapshot {
	return connector.Snapshot{
		DeviceName:      "asionm-work",
		ServerURL:       "http://127.0.0.1:8000/api/v1",
		Transport:       "websocket",
		Online:          online,
		LastConnected:   "2026-11-18T01:04:15.771915Z",
		Tasks:           tasks,
		MaxParallel:     2,
		TimeoutMinutes:  30,
		AvailableAgents: []string{"mock", "codebuddy"},
	}
}

func TestHeaderOnlyReportsWhatThisMachineKnows(t *testing.T) {
	idle := trayui.Header(snapshot(true))
	if idle != "交我衡 · 信风 · 在线" {
		t.Fatalf("空闲时不该带计数，实得 %q", idle)
	}
	busy := trayui.Header(snapshot(true,
		connector.LocalTask{Phase: connector.PhaseAwaitingApproval},
		connector.LocalTask{Phase: connector.PhaseAwaitingApproval},
		connector.LocalTask{Phase: connector.PhaseRunning},
	))
	for _, want := range []string{"等你确认 2", "执行中 1"} {
		if !strings.Contains(busy, want) {
			t.Errorf("提示里少了 %q：%q", want, busy)
		}
	}
	if strings.Contains(busy, "待上行") {
		t.Errorf("队列为空时不该出现待上行：%q", busy)
	}
	withOutbox := trayui.Header(connector.Snapshot{Online: true, Outbox: 7})
	if !strings.Contains(withOutbox, "待上行 7") {
		t.Errorf("积压要显示出来：%q", withOutbox)
	}
}

func TestConnectionNeverClaimsAPastLinkAsOnline(t *testing.T) {
	cases := []struct {
		snapshot connector.Snapshot
		want     string
	}{
		{connector.Snapshot{Online: true}, "在线"},
		{connector.Snapshot{}, "未连上"},
		{connector.Snapshot{LastConnected: "2026-11-18T01:04:15Z"}, "掉线重连中"},
	}
	for _, item := range cases {
		if got := trayui.Connection(item.snapshot); got != item.want {
			t.Errorf("Connection(%+v) = %q，想要 %q", item.snapshot, got, item.want)
		}
	}
}

func TestStatusLinesCarryServerAndLocalGates(t *testing.T) {
	lines := strings.Join(trayui.StatusLines(snapshot(true)), "\n")
	for _, want := range []string{
		"在线 · 最近握手",
		"http://127.0.0.1:8000/api/v1（websocket）",
		"上行队列 0 条",
		"可用 Agent mock、codebuddy",
		"并发 2 · 超时 30 分钟 · 要我确认 否 · 白名单 0 个目录",
	} {
		if !strings.Contains(lines, want) {
			t.Errorf("状态里少了 %q：\n%s", want, lines)
		}
	}
	empty := strings.Join(trayui.StatusLines(connector.Snapshot{}), "\n")
	if !strings.Contains(empty, "可用 Agent （没有）") {
		t.Errorf("一个 Agent 都没探测到时要说死：\n%s", empty)
	}
	if !strings.Contains(lines, "asionm-work · 信风 v") {
		t.Errorf("状态里要能说清是哪台机器、哪个版本：\n%s", lines)
	}
}

func TestTooltipStaysInsideTheWindowsBuffer(t *testing.T) {
	short := trayui.Tooltip(snapshot(true))
	if !strings.HasPrefix(short, "交我衡 · 信风 · 在线") {
		t.Errorf("提示开头就该说清是谁：%q", short)
	}
	// 目录名和 Agent 名都可能很长，拼出来的摘要必须落在 128 个 UTF-16 单元以内。
	long := snapshot(true, makeTasks(40)...)
	long.DeviceName = strings.Repeat("办", 60)
	long.AvailableAgents = []string{strings.Repeat("办", 80)}
	if got := []rune(trayui.Tooltip(long)); len(got) > 100 {
		t.Errorf("提示被截短到 %d，超过 100 就顶掉结束符", len(got))
	}
}

func TestTaskHeaderShowsWhatNeedsAttention(t *testing.T) {
	idle := trayui.TaskHeader(snapshot(true))
	if idle != "本机任务 · 空闲" {
		t.Errorf("空闲时不该吓人：%q", idle)
	}
	awaiting := trayui.TaskHeader(snapshot(true,
		connector.LocalTask{Phase: connector.PhaseAwaitingApproval},
		connector.LocalTask{Phase: connector.PhaseRunning},
	))
	if awaiting != "本机任务 · 2 个（等你确认 1）" {
		t.Errorf("计数不对：%q", awaiting)
	}
}

func makeTasks(n int) []connector.LocalTask {
	out := make([]connector.LocalTask, 0, n)
	for i := 0; i < n; i++ {
		out = append(out, connector.LocalTask{ID: "t", Phase: connector.PhaseRunning})
	}
	return out
}

func TestTaskLineTruncatesLongAndMarksEmptyTitles(t *testing.T) {
	long := trayui.TaskLine(connector.LocalTask{
		Title: strings.Repeat("整", 30), Agent: "codebuddy", Phase: connector.PhaseRunning,
		Elapsed: 65 * time.Second,
	})
	if !strings.HasPrefix(long, strings.Repeat("整", 24)+"…") {
		t.Errorf("标题没截断：%q", long)
	}
	if !strings.Contains(long, "执行中 1 分 5 秒") {
		t.Errorf("时长写法不对：%q", long)
	}
	blank := trayui.TaskLine(connector.LocalTask{Title: "   ", Phase: connector.PhaseQueued})
	if !strings.HasPrefix(blank, "（无标题）") {
		t.Errorf("空标题要有占位：%q", blank)
	}
	awaiting := trayui.TaskLine(connector.LocalTask{
		Title: "整理周报", Agent: "mock", Phase: connector.PhaseAwaitingApproval,
	})
	if awaiting != "整理周报 · mock · 等你确认" {
		t.Errorf("等审批的行不对：%q", awaiting)
	}
}

func TestElapsedStaysInChineseUnits(t *testing.T) {
	cases := []struct {
		value time.Duration
		want  string
	}{
		{-3 * time.Second, "0 秒"},
		{59 * time.Second, "59 秒"},
		{time.Hour + 5*time.Minute + 9*time.Second, "1 小时 5 分"},
	}
	for _, item := range cases {
		if got := trayui.Elapsed(item.value); got != item.want {
			t.Errorf("Elapsed(%v) = %q，想要 %q", item.value, got, item.want)
		}
	}
}

func TestClockTimeFormatsLocalAndPassesThroughGarbage(t *testing.T) {
	if got := trayui.ClockTime("不是时间"); got != "不是时间" {
		t.Errorf("解析不动时应原样显示，实得 %q", got)
	}
	if !regexp.MustCompile(`^\d{2}:\d{2}:\d{2}$`).MatchString(trayui.ClockTime("2026-11-18T01:04:15.771915Z")) {
		t.Errorf("UTC 时间要落成本地钟点：%q", trayui.ClockTime("2026-11-18T01:04:15.771915Z"))
	}
}
