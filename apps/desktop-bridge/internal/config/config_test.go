package config

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDefaultUsesDeploymentServer(t *testing.T) {
	previous := DefaultServerURL
	defer func() { DefaultServerURL = previous }()
	DefaultServerURL = "https://deployment.example/api/v1"
	if got := Default().ServerURL; got != DefaultServerURL {
		t.Fatalf("default server = %q, want deployed origin", got)
	}
}

func testHome(t *testing.T) Paths {
	t.Helper()
	t.Setenv(EnvHome, filepath.Join(t.TempDir(), "bridge"))
	paths, err := Home()
	if err != nil {
		t.Fatal(err)
	}
	return paths
}

func TestHomeUsesEnvOverride(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "custom")
	t.Setenv(EnvHome, dir)
	paths, err := Home()
	if err != nil {
		t.Fatal(err)
	}
	want, err := filepath.Abs(dir)
	if err != nil {
		t.Fatal(err)
	}
	if paths.Home != want {
		t.Fatalf("JIAWOHENG_BRIDGE_HOME 要能整体换目录，实际 %s", paths.Home)
	}
	if filepath.Dir(paths.Outbox()) != filepath.Join(want, "outbox") {
		t.Fatalf("待发队列固定在数据目录下： %s", paths.Outbox())
	}
}

func TestPathsRunSanitizesTaskID(t *testing.T) {
	paths := testHome(t)
	// 任务 ID 来自云端，直接拼进路径就是目录穿越。
	run := paths.Run(`../../evil`)
	rel, err := filepath.Rel(paths.Runs(), run)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		t.Fatalf("任务目录必须留在 runs 里，实际 %s", run)
	}
	if paths.Run("") != filepath.Join(paths.Runs(), "task") {
		t.Fatalf("空 ID 要有兜底名，实际 %s", paths.Run(""))
	}
	if len(filepath.Base(paths.Run(strings.Repeat("x", 200)))) > 64 {
		t.Fatal("超长 ID 要截断，否则目录名超过文件系统上限")
	}
}

func TestEnsureCreatesPrivateDirs(t *testing.T) {
	paths := testHome(t)
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	for _, dir := range []string{paths.Home, filepath.Dir(paths.Outbox()), paths.Runs()} {
		info, err := os.Stat(dir)
		if err != nil {
			t.Fatalf("%s 没建出来: %v", dir, err)
		}
		if !info.IsDir() {
			t.Fatalf("%s 不是目录", dir)
		}
	}
}

func TestAPIBaseNormalizesEveryForm(t *testing.T) {
	cases := map[string]string{
		"http://127.0.0.1:8000":              "http://127.0.0.1:8000/api/v1",
		"http://127.0.0.1:8000/":             "http://127.0.0.1:8000/api/v1",
		"http://127.0.0.1:8000/api":          "http://127.0.0.1:8000/api/v1",
		"http://127.0.0.1:8000/api/v1":       "http://127.0.0.1:8000/api/v1",
		"https://bridge.example.com/api/v1/": "https://bridge.example.com/api/v1",
		"http://127.0.0.1:8000/api/v1?x=1":   "http://127.0.0.1:8000/api/v1",
	}
	for raw, want := range cases {
		cfg := Config{ServerURL: raw}
		got, err := cfg.APIBase()
		if err != nil {
			t.Fatalf("%q: %v", raw, err)
		}
		if got != want {
			t.Fatalf("%q -> %q，期望 %q", raw, got, want)
		}
	}
}

func TestAPIBaseRejectsUnusableURL(t *testing.T) {
	for _, raw := range []string{"", "   ", "127.0.0.1:8000", "ftp://127.0.0.1", "http://"} {
		cfg := Config{ServerURL: raw}
		if _, err := cfg.APIBase(); err == nil {
			t.Fatalf("%q 必须报错，否则首次运行会对着一个拼不出来的地址重试", raw)
		}
	}
}

func TestValidateCatchesBadTransportAndWorkspace(t *testing.T) {
	cfg := Default()
	if err := cfg.Validate(); err != nil {
		t.Fatalf("默认配置必须可用: %v", err)
	}
	cfg.Transport = "grpc"
	if err := cfg.Validate(); err == nil {
		t.Fatal("未知 transport 要尽早拒绝")
	}
	cfg = Default()
	cfg.Workspaces = []Workspace{{Path: "   "}}
	if err := cfg.Validate(); err == nil {
		t.Fatal("空白名单条目会让所有任务落进信风目录，用户以为配好了")
	}
}

func TestLoadMissingFileGivesDefaults(t *testing.T) {
	paths := testHome(t)
	cfg, err := paths.Load()
	if err != nil {
		t.Fatal(err)
	}
	def := Default()
	if cfg.ServerURL != def.ServerURL || cfg.Transport != def.Transport || cfg.MaxParallel != def.MaxParallel {
		t.Fatalf("首次运行不该被配置卡住: %+v", cfg)
	}
	if cfg.Agents == nil {
		t.Fatal("默认值要给出可用的 agents 表")
	}
}

func TestSaveLoadRoundTripKeepsTunableFields(t *testing.T) {
	paths := testHome(t)
	cfg := Default()
	cfg.ServerURL = "https://bridge.example.com/api/v1"
	cfg.Transport = TransportHTTP
	cfg.DeviceName = "studio-pc"
	cfg.MaxParallel = 5
	cfg.TimeoutMinutes = 12
	cfg.RequireApproval = true
	cfg.AgentPaths = []string{`D:\tools\bin`}
	enabled := true
	cfg.Agents = map[string]Agent{"codex": {Binary: "codex", Args: []string{"exec"}, PromptMode: "stdin", RequireApproval: &enabled}}
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}

	loaded, err := paths.Load()
	if err != nil {
		t.Fatal(err)
	}
	if loaded.ServerURL != cfg.ServerURL || loaded.Transport != cfg.Transport || loaded.DeviceName != cfg.DeviceName {
		t.Fatalf("连接参数丢了: %+v", loaded)
	}
	if loaded.MaxParallel != 5 || loaded.TimeoutMinutes != 12 || !loaded.RequireApproval {
		t.Fatalf("闸门参数丢了: %+v", loaded)
	}
	if len(loaded.AgentPaths) != 1 || loaded.AgentPaths[0] != `D:\tools\bin` {
		t.Fatalf("额外探测目录丢了: %+v", loaded.AgentPaths)
	}
	agent, ok := loaded.Agents["codex"]
	if !ok || agent.Binary != "codex" || len(agent.Args) != 1 || agent.Args[0] != "exec" ||
		agent.PromptMode != "stdin" || agent.RequireApproval == nil || !*agent.RequireApproval {
		t.Fatalf("自定义 Agent 定义丢了: %+v", loaded.Agents)
	}
	if _, err := os.Stat(paths.Config()); err != nil {
		t.Fatalf("配置文件权限靠 0600 建出来: %v", err)
	}
}

func TestWriteTOMLOutputsNormalized(t *testing.T) {
	var buf bytes.Buffer
	cfg := Default()
	cfg.Transport = ""
	cfg.MaxParallel = 0
	if err := cfg.WriteTOML(&buf); err != nil {
		t.Fatal(err)
	}
	out := buf.String()
	if !strings.Contains(out, "transport = \"websocket\"") {
		t.Fatalf("留空的 transport 要按默认值写出，否则用户看不出实际生效的是哪个: %s", out)
	}
	if !strings.Contains(out, "max_parallel = 2") {
		t.Fatalf("0 并发要归一化成默认值: %s", out)
	}
	if strings.Contains(out, "token") {
		t.Fatal("配置里不该出现任何凭据字段")
	}
}

func TestLoadRejectsBrokenTOML(t *testing.T) {
	paths := testHome(t)
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(paths.Config(), []byte("server_url = \n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := paths.Load(); err == nil {
		t.Fatal("语法错配置文件必须报错，不能静默用默认值连到本机")
	}
}

func TestDeviceRoundTripAndRemove(t *testing.T) {
	paths := testHome(t)
	if _, err := paths.LoadDevice(); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("未配对时要报 ErrNotExist，让 CLI 提示先 pair，实际 %v", err)
	}
	device := Device{DeviceID: "dev-1", Token: "jwd_live_secret", ServerURL: "http://127.0.0.1:8000/api/v1", PairedAt: "2026-11-17T00:00:00Z"}
	if err := SaveDevice(paths, device); err != nil {
		t.Fatal(err)
	}
	loaded, err := paths.LoadDevice()
	if err != nil {
		t.Fatal(err)
	}
	if loaded.DeviceID != device.DeviceID || loaded.Token != device.Token || loaded.StoredPath != paths.Device() {
		t.Fatalf("凭据读回来不一致: %+v", loaded)
	}
	if err := paths.RemoveDevice(); err != nil {
		t.Fatal(err)
	}
	if err := paths.RemoveDevice(); err != nil {
		t.Fatalf("重复删除不该报错: %v", err)
	}
}

func TestLoadDeviceRejectsHalfWrittenCredentials(t *testing.T) {
	paths := testHome(t)
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(paths.Device(), []byte(`{"device_id":"dev-1"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := paths.LoadDevice(); err == nil {
		t.Fatal("缺令牌的文件必须报错，否则会拿空 Bearer 无限重连")
	}
}

func TestWorkspaceForWhitelist(t *testing.T) {
	base := t.TempDir()
	outside := t.TempDir()
	cfg := Default()
	cfg.Workspaces = []Workspace{{Path: base, Label: "仓库", Writable: true}}

	inside, ok := cfg.WorkspaceFor(filepath.Join(base, "sub", "dir"))
	if !ok {
		t.Fatal("白名单内的子目录应命中")
	}
	if inside.Label != "仓库" || !inside.Writable {
		t.Fatalf("命中的条目要带上 writable 供上层判定: %+v", inside)
	}
	if _, ok := cfg.WorkspaceFor(base); !ok {
		t.Fatal("白名单目录本身也算命中")
	}
	if _, ok := cfg.WorkspaceFor(filepath.Join(outside, "x")); ok {
		t.Fatal("白名单外必须拒绝")
	}
	// 名字前缀相同的兄弟目录不是子目录，靠字符串前比会放行。
	sibling := base + "-other"
	if err := os.MkdirAll(sibling, 0o700); err != nil {
		t.Fatal(err)
	}
	if _, ok := cfg.WorkspaceFor(sibling); ok {
		t.Fatal("同名前缀的兄弟目录不该被当成白名单内")
	}
	if _, ok := cfg.WorkspaceFor(filepath.Join(base, "..", "..")); ok {
		t.Fatal(".. 逃逸必须被拦住")
	}
}

func TestWorkspaceForEmptyWhitelist(t *testing.T) {
	cfg := Default()
	if _, ok := cfg.WorkspaceFor(t.TempDir()); ok {
		t.Fatal("没配白名单时任何目录都不放行，任务只能落在 runs 里")
	}
}
