package connector

import (
	"context"
	"log/slog"
	"os"
	"path/filepath"
	"testing"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

func testPaths(t *testing.T) config.Paths {
	t.Helper()
	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	return paths
}

func discardLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: slog.LevelError + 1}))
}

// fakeAdapter 只报告自己可用不可用，判定路径不依赖真实进程。
type fakeAdapter struct {
	manifest agent.Manifest
}

func (f fakeAdapter) Manifest() agent.Manifest { return f.manifest }

func (f fakeAdapter) Start(_ context.Context, _ agent.Task) (agent.Session, error) {
	return nil, os.ErrInvalid
}

func available(id string) agent.Adapter {
	return fakeAdapter{manifest: agent.Manifest{ID: id, Label: id, Available: true}}
}

func notDetected(id string) agent.Adapter {
	return fakeAdapter{manifest: agent.Manifest{ID: id, Label: id, Available: false}}
}

func TestPolicyRejectsUnavailableAgent(t *testing.T) {
	paths := testPaths(t)
	policy := NewPolicy(config.Default(), paths)

	decision, err := policy.Check(protocol.TaskSpec{TaskID: "t", Agent: "mock"}, available("mock"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if decision.Reject {
		t.Fatalf("可用适配器不该被拒: %+v", decision)
	}

	decision, err = policy.Check(protocol.TaskSpec{TaskID: "t", Agent: "codex"}, notDetected("codex"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if !decision.Reject || decision.ReasonCode != ReasonAgentUnavailable {
		t.Fatalf("本机没探测到的 Agent 必须拒绝，实际 %+v", decision)
	}
}

func TestPolicyWorkdirWhitelist(t *testing.T) {
	paths := testPaths(t)
	allowed := filepath.Join(t.TempDir(), "repo")
	if err := os.MkdirAll(allowed, 0o700); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.Workspaces = []config.Workspace{{Path: allowed, Writable: true}}
	policy := NewPolicy(cfg, paths)

	inside := protocol.TaskSpec{TaskID: "t", Agent: "mock", Workdir: filepath.Join(allowed, "sub")}
	decision, err := policy.Check(inside, available("mock"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if decision.Reject {
		t.Fatalf("白名单内目录应放行: %+v", decision)
	}
	if info, err := os.Stat(allowed); err != nil || !info.IsDir() {
		t.Fatal("可写白名单目录应被创建出来")
	}

	outside := protocol.TaskSpec{TaskID: "t", Agent: "mock", Workdir: filepath.Join(t.TempDir(), "elsewhere")}
	decision, err = policy.Check(outside, available("mock"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if !decision.Reject || decision.ReasonCode != ReasonWorkdirRejected {
		t.Fatalf("白名单外必须拒绝，实际 %+v", decision)
	}
}

func TestPolicyWithoutWorkdirFallsIntoWorkspaceRoot(t *testing.T) {
	paths := testPaths(t)
	cfg := config.Default()
	// 工作区根指到测试临时盘，避免断言依赖真实机器有几块盘。
	cfg.WorkspaceRoot = filepath.Join(paths.Home, "workspace")
	policy := NewPolicy(cfg, paths)

	decision, err := policy.Check(protocol.TaskSpec{TaskID: "task-9", Agent: "mock"}, available("mock"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if decision.Reject {
		t.Fatalf("未给目录的任务应落在工作区根: %+v", decision)
	}
	// 一个任务一个子文件夹：tasks/<task_id>/work。
	if want := filepath.Join(cfg.WorkspaceRoot, "tasks", "task-9", "work"); decision.Workdir != want {
		t.Fatalf("工作目录应为 %s，实际 %s", want, decision.Workdir)
	}
	if _, err := os.Stat(decision.Workdir); err != nil {
		t.Fatalf("判定阶段就该把目录建好: %v", err)
	}

	// 工作区根内的显式目录天然放行，不需要进白名单。
	inside := protocol.TaskSpec{TaskID: "t2", Agent: "mock", Workdir: filepath.Join(cfg.WorkspaceRoot, "tasks", "t2", "other")}
	decision, err = policy.Check(inside, available("mock"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if decision.Reject {
		t.Fatalf("工作区根内的目录应放行: %+v", decision)
	}

	// 根没配好（被清空）时退回 runs 目录兜底，不拒单。
	cfgRootless := config.Default()
	cfgRootless.WorkspaceRoot = " "
	policyRootless := NewPolicy(cfgRootless, paths)
	decision, err = policyRootless.Check(protocol.TaskSpec{TaskID: "task-10", Agent: "mock"}, available("mock"), 0)
	if err != nil {
		t.Fatal(err)
	}
	if decision.Reject {
		t.Fatalf("根缺失时应退回 runs: %+v", decision)
	}
	if want := filepath.Join(paths.Run("task-10"), "work"); decision.Workdir != want {
		t.Fatalf("兜底工作目录应为 %s，实际 %s", want, decision.Workdir)
	}
}

func TestPolicyQueueCap(t *testing.T) {
	paths := testPaths(t)
	policy := NewPolicy(config.Default(), paths)
	policy.MaxLocalQueue = 2

	decision, err := policy.Check(protocol.TaskSpec{TaskID: "t", Agent: "mock"}, available("mock"), 2)
	if err != nil {
		t.Fatal(err)
	}
	if !decision.Reject || decision.ReasonCode != ReasonQueueFull {
		t.Fatalf("排队已满应拒绝并让云端改派，实际 %+v", decision)
	}
}

func TestNeedsApprovalSources(t *testing.T) {
	paths := testPaths(t)

	global := config.Default()
	global.RequireApproval = true
	policy := NewPolicy(global, paths)
	if !policy.NeedsApproval(protocol.TaskSpec{Agent: "mock"}, agent.Manifest{ID: "mock"}) {
		t.Fatal("全局开关要能强制审批")
	}

	perTask := config.Default()
	policy = NewPolicy(perTask, paths)
	spec := protocol.TaskSpec{Agent: "mock", PermissionMode: "ask"}
	if !policy.NeedsApproval(spec, agent.Manifest{ID: "mock"}) {
		t.Fatal("手机端 permission_mode=ask 要生效")
	}
	if policy.NeedsApproval(protocol.TaskSpec{Agent: "mock", PermissionMode: "auto"},
		agent.Manifest{ID: "mock"}) {
		t.Fatal("auto 且无全局开关时不该审批")
	}
	// shell 这类默认要审的适配器，云端说 auto 也没用。
	if !policy.NeedsApproval(protocol.TaskSpec{Agent: "shell", PermissionMode: "auto"},
		agent.Manifest{ID: "shell", RequireApproval: true}) {
		t.Fatal("适配器自带的默认审批不能被云端绕过")
	}
}

func TestSentinelRoundTrip(t *testing.T) {
	paths := testPaths(t)
	policy := NewPolicy(config.Default(), paths)

	if _, decided := policy.ReadSentinel("task-1"); decided {
		t.Fatal("新任务不该有审批结果")
	}
	if err := policy.WriteSentinel("task-1", true, "我看过了"); err != nil {
		t.Fatal(err)
	}
	approved, decided := policy.ReadSentinel("task-1")
	if !approved || !decided {
		t.Fatalf("审批结果没读回来: approved=%v decided=%v", approved, decided)
	}

	// 反悔要覆盖：哨兵文件按决定分两个名字，读的时候先命中哪个就是哪个。
	if err := policy.WriteSentinel("task-1", false, "还是别跑"); err != nil {
		t.Fatal(err)
	}
	if approved, _ := policy.ReadSentinel("task-1"); approved {
		t.Fatal("拒绝应覆盖先前的批准")
	}
	if data, err := os.ReadFile(policy.Sentinel("task-1", false)); err != nil {
		t.Fatal(err)
	} else if len(data) == 0 {
		t.Fatal("哨兵文件要带上人看的原因")
	}
}
