package mockagent

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// 从原 agent 包搬过来的行为锁：假适配器要覆盖完整的事件词表、
// 失败/取消/追加输入分支，产物要真的落盘。信风与 UI 测试都骑在它上面。

func drainEvents(session agent.Session, limit time.Duration) []protocol.Event {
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

func waitDone(t *testing.T, session agent.Session, limit time.Duration) {
	t.Helper()
	select {
	case <-session.Done():
	case <-time.After(limit):
		t.Fatal("会话没有在时限内结束")
	}
}

func kinds(events []protocol.Event) []string {
	out := make([]string, 0, len(events))
	for _, event := range events {
		out = append(out, event.Kind)
	}
	return out
}

func TestFakeRunsEveryBranch(t *testing.T) {
	dir := t.TempDir()
	fake := New(dir)
	manifest := fake.Manifest()
	if !manifest.Available {
		t.Fatal("测试假适配器必须永远可用，链路验收不依赖外部 CLI")
	}
	if !strings.Contains(strings.Join(manifest.Capabilities, ","), agent.CapStream) {
		t.Fatalf("要声明流式能力供手机端选: %+v", manifest)
	}

	cases := []struct {
		title   string
		state   string
		errCode string
	}{
		{"成功分支", "succeeded", ""},
		{"失败分支 [mock:fail]", "failed", "mock_failure"},
	}
	for _, item := range cases {
		task := agent.Task{ID: "task-" + item.state, Title: item.title, Prompt: item.title, Agent: "mock", Workdir: dir, RunDir: dir}
		session, err := fake.Start(context.Background(), task)
		if err != nil {
			t.Fatal(err)
		}
		events := drainEvents(session, 30*time.Second)
		waitDone(t, session, 30*time.Second)
		result := session.Result()
		if result.State != item.state || result.ErrCode != item.errCode {
			t.Fatalf("%s 终态不对: %+v", item.title, result)
		}
		if result.Retryable != (item.state == "failed") {
			t.Fatalf("失败分支才可重试: %+v", result)
		}
		joined := strings.Join(kinds(events), ",")
		for _, want := range []string{protocol.KindMessage, protocol.KindToolCall, protocol.KindFileChange,
			protocol.KindReasoningSummary, protocol.KindUsage, protocol.KindArtifact} {
			if !strings.Contains(joined, want) {
				t.Fatalf("%s 缺 %s 事件: %s", item.title, want, joined)
			}
		}
		if item.state == "succeeded" && len(result.ChangedFiles) != 1 {
			t.Fatalf("成功分支要报出改动文件: %+v", result)
		}
		if item.state == "succeeded" && !strings.HasPrefix(result.SessionRef, "mock://") {
			t.Fatalf("要给会话引用: %+v", result)
		}
	}
}

func TestFakeCancelAndAppendInput(t *testing.T) {
	dir := t.TempDir()
	fake := New(dir)
	fake.StepDelay = 300 * time.Millisecond
	session, err := fake.Start(context.Background(), agent.Task{ID: "slow-1", Title: "慢任务", Prompt: "慢一点", Agent: "mock", Workdir: dir, RunDir: dir})
	if err != nil {
		t.Fatal(err)
	}
	<-session.Events()
	if err := session.SendInput("补充一句"); err != nil {
		t.Fatal(err)
	}
	answered := false
	for event := range session.Events() {
		if event.Kind == protocol.KindAnswer && strings.Contains(event.Text, "补充一句") {
			answered = true
			session.Cancel()
			break
		}
	}
	if !answered {
		t.Fatal("追加指令要回显成 answer 事件")
	}
	waitDone(t, session, 30*time.Second)
	if got := session.Result(); got.State != "cancelled" {
		t.Fatalf("取消后是 cancelled: %+v", got)
	}
	if err := session.SendInput("已经结束了"); err == nil {
		t.Fatal("会话结束后写输入要报错")
	}
}

func TestFakeWritesRealFileForArtifact(t *testing.T) {
	dir := t.TempDir()
	fake := New(dir)
	task := agent.Task{ID: "file-1", Title: "写个文件", Prompt: "写个文件", Agent: "mock", Workdir: dir, RunDir: dir}
	session, err := fake.Start(context.Background(), task)
	if err != nil {
		t.Fatal(err)
	}
	events := drainEvents(session, 30*time.Second)
	waitDone(t, session, 30*time.Second)

	var artifact *protocol.Event
	for i, event := range events {
		if event.Kind == protocol.KindArtifact {
			artifact = &events[i]
		}
	}
	if artifact == nil {
		t.Fatal("要产出 diff 产物")
	}
	got := session.Result()
	if len(got.ChangedFiles) != 1 {
		t.Fatalf("终态要报出改动文件: %+v", got)
	}
	data, err := os.ReadFile(filepath.Join(dir, got.ChangedFiles[0]))
	if err != nil {
		t.Fatalf("产物对应的文件要真的落盘: %v", err)
	}
	if !strings.Contains(string(data), "写个文件") {
		t.Fatalf("落盘内容要带任务指令: %q", data)
	}
	text, _ := artifact.Meta["text"].(string)
	if !strings.Contains(text, "+# 交我衡桌面任务") || !strings.Contains(text, "@@") {
		t.Fatalf("diff 要看得出新增内容与 hunk 头: %q", text)
	}
	if artifact.Path == "" || !strings.HasPrefix(artifact.Path, dir) {
		t.Fatalf("产物路径要指向本机文件: %q", artifact.Path)
	}
}
