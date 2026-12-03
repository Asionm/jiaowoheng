package agent

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestParseNodeVersion(t *testing.T) {
	cases := []struct {
		text string
		want [3]int
		bad  bool
	}{
		{text: "v18.20.8", want: [3]int{18, 20, 8}},
		{text: "V22.12.0\n", want: [3]int{22, 12, 0}},
		{text: "22.12.0", want: [3]int{22, 12, 0}},
		{text: "not-a-version", bad: true},
		{text: "v16.20.2", want: [3]int{16, 20, 2}},
	}
	for _, tc := range cases {
		got, err := parseNodeVersion(tc.text)
		if tc.bad {
			if err == nil {
				t.Fatalf("parseNodeVersion(%q) 应报错，却得到 %v", tc.text, got)
			}
			continue
		}
		if err != nil {
			t.Fatalf("parseNodeVersion(%q): %v", tc.text, err)
		}
		if got != tc.want {
			t.Fatalf("parseNodeVersion(%q) = %v，要 %v", tc.text, got, tc.want)
		}
	}
}

func TestOlderThanCoversPatchLevel(t *testing.T) {
	codebuddy := [3]int{18, 20, 8}
	if !olderThan([3]int{18, 20, 7}, codebuddy) {
		t.Fatal("18.20.7 应算太旧")
	}
	if olderThan([3]int{18, 20, 8}, codebuddy) {
		t.Fatal("18.20.8 恰好达标，不算太旧")
	}
	if olderThan([3]int{22, 1, 0}, codebuddy) {
		t.Fatal("22.x 应算达标")
	}
}

func TestIsMissingInstallOnlyMatchesNotFoundReasons(t *testing.T) {
	if !IsMissingInstall("PATH 与常见安装目录里没找到 codebuddy（可在 config.toml 的 agents.codebuddy.binary 指定绝对路径）") {
		t.Fatal("没装的候选应能触发自动安装")
	}
	for _, reason := range []string{
		"codebuddy 无法执行 --version，可能是运行时版本不够或未登录",
		"config.toml 里已禁用",
		"配置的路径不存在：D:/tools/codebuddy.cmd",
		"",
	} {
		if IsMissingInstall(reason) {
			t.Fatalf("原因 %q 不该触发自动安装", reason)
		}
	}
}

// fakeCLIPath 放两个假 CLI 进 PATH：node 报指定版本，npm 假装装包成功。
// 自动安装的判定与命令拼装因此可以全链路测，不必真的动用户的 npm。
func fakeCLIPath(t *testing.T, nodeVersion string) string {
	t.Helper()
	dir := t.TempDir()
	write := func(name, body string) {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	write("node.bat", "@echo "+nodeVersion+"\r\n")
	write("npm.bat", "@echo added 1 package in 1s\r\n")
	t.Setenv("PATH", dir)
	return dir
}

func TestInstallCodeBuddySucceedsWithFakeToolchain(t *testing.T) {
	fakeCLIPath(t, "v22.12.0")
	note, err := InstallCLI(context.Background(), CodeBuddyID)
	if err != nil {
		t.Fatalf("InstallCLI: %v", err)
	}
	if !strings.Contains(note, "@tencent-ai/codebuddy-code") {
		t.Fatalf("安装说明要带包名 @tencent-ai/codebuddy-code，得到：%s", note)
	}
}

func TestInstallCodeBuddyRefusesOldNode(t *testing.T) {
	fakeCLIPath(t, "v16.20.2")
	stubRuntimeRoots(t, nil)
	_, err := InstallCLI(context.Background(), CodeBuddyID)
	if err == nil {
		t.Fatal("Node 太旧且没有更高版本时应拒绝安装")
	}
	if !strings.Contains(err.Error(), "太旧") {
		t.Fatalf("失败原因要点明 Node 版本，得到：%v", err)
	}
}

// TestInstallCodeBuddyAllowsInstallWhenNewerRuntimeExists 复刻 nvm 机器：
// 默认 node 是 v16，但 nvm 里有 v22——装完 CLI 后探测会自动用新版 node 启动，
// npm 安装本身用旧 node 跑没有问题，不该被拦。
func TestInstallCodeBuddyAllowsInstallWhenNewerRuntimeExists(t *testing.T) {
	fakeCLIPath(t, "v16.20.2")
	nvmRoot := t.TempDir()
	newNode := filepath.Join(nvmRoot, "v22.12.0", "node.exe")
	if err := os.MkdirAll(filepath.Dir(newNode), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(newNode, []byte("stub"), 0o600); err != nil {
		t.Fatal(err)
	}
	stubRuntimeRoots(t, []string{nvmRoot})
	note, err := InstallCLI(context.Background(), CodeBuddyID)
	if err != nil {
		t.Fatalf("存在更高版本 node 时不应拦安装: %v", err)
	}
	if !strings.Contains(note, "@tencent-ai/codebuddy-code") {
		t.Fatalf("安装说明要带包名 @tencent-ai/codebuddy-code，得到：%s", note)
	}
}

// TestInstallCLIBoundaries 锁死插件库的安装边界：
// 没登记的 id 不装；登记了包名但还没有解析器的不装（装了也接不了单）；
// claude 这类完整登记的条目与 codebuddy 走同一条 npm 链路。
func TestInstallCLIBoundaries(t *testing.T) {
	if _, err := InstallCLI(context.Background(), "notepad"); err == nil {
		t.Fatal("插件库里没有的 id 应拒绝")
	}
	if _, err := InstallCLI(context.Background(), "gemini"); err == nil {
		t.Fatal("还没有解析器的条目不应自动安装")
	} else if !strings.Contains(err.Error(), "npm install -g @google/gemini-cli") {
		t.Fatalf("拒绝原因要给出手动安装命令，得到：%v", err)
	}

	fakeCLIPath(t, "v22.12.0")
	note, err := InstallCLI(context.Background(), "claude")
	if err != nil {
		t.Fatalf("claude 应走同一条 npm 安装链路: %v", err)
	}
	if !strings.Contains(note, "@anthropic-ai/claude-code") || !strings.Contains(note, "登录") {
		t.Fatalf("安装说明要带包名与登录指引，得到：%s", note)
	}
}

// stubRuntimeRoots 把 nvm 扫描指到给定目录（或空），避免测试读到宿主机真实的 nvm。
func stubRuntimeRoots(t *testing.T, roots []string) {
	t.Helper()
	original := runtimeRootsFn
	runtimeRootsFn = func() []string { return roots }
	t.Cleanup(func() { runtimeRootsFn = original })
}
