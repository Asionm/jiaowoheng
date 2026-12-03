package agent

import (
	"context"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"

	"jiawoheng/desktop-bridge/internal/config"
)

func TestVersionProbeArgSetsTryLauncherFirst(t *testing.T) {
	sets := versionProbeArgSets(config.Agent{PrefixArgs: []string{"node.exe", "cli.js"}})
	want := [][]string{{"node.exe", "cli.js", "--version"}, {"--version"}}
	if !reflect.DeepEqual(sets, want) {
		t.Fatalf("探测顺序要先试启动器入口再兜底:\n got %v\nwant %v", sets, want)
	}
	sets = versionProbeArgSets(config.Agent{})
	if !reflect.DeepEqual(sets, [][]string{{"--version"}}) {
		t.Fatalf("未配置 prefix_args 时保持原有探测: %v", sets)
	}
}

// TestDescribeVersionReportsLauncherTargetVersion 复刻真实部署：
// binary 是一个"启动器"（这里用 .cmd 冒充 node.exe），prefix_args 指到 CLI 入口。
// 版本探测走「启动器 + 入口 + --version」时，报出来的版本必须描述 CLI 而不是启动器本身。
func TestDescribeVersionReportsLauncherTargetVersion(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("用 .cmd 冒充启动器，只在 Windows 上跑")
	}
	dir := t.TempDir()
	launcher := filepath.Join(dir, "fake-node.cmd")
	script := "@echo off\r\necho %*\r\n"
	if err := os.WriteFile(launcher, []byte(script), 0o600); err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()

	version, reason, _ := describeVersion(ctx, launcher, config.Agent{PrefixArgs: []string{"D:/tools/cli.js"}})
	if reason != "" {
		t.Fatalf("启动器链路探测不该失败: %s", reason)
	}
	if version != "D:/tools/cli.js --version" {
		t.Fatalf("版本要来自「入口 + --version」的输出: %q", version)
	}

	version, reason, _ = describeVersion(ctx, launcher, config.Agent{})
	if reason != "" || version != "--version" {
		t.Fatalf("不带 prefix_args 时退回启动器自身探测: %q / %q", version, reason)
	}
}

func TestDescribeVersionExplainsBrokenRuntime(t *testing.T) {
	dir := t.TempDir()
	launcher := filepath.Join(dir, "broken.cmd")
	script := "@echo off\r\nexit /b 1\r\n"
	if err := os.WriteFile(launcher, []byte(script), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, reason, _ := describeVersion(context.Background(), launcher, config.Agent{}); reason == "" {
		t.Fatal("跑不起来要给出原因，不能静默当作可用")
	}
}

func TestParseNodeRequirement(t *testing.T) {
	req, ok := parseNodeRequirement("CodeBuddy Code requires Node.js v18.20.8 or newer.\n" +
		"You are running Node.js v16.20.2.\nPlease upgrade Node.js: https://nodejs.org/en/download/")
	if !ok || req.min != [3]int{18, 20, 8} || req.current != [3]int{16, 20, 2} || !req.currentKnown {
		t.Fatalf("要认出真实 CLI 的版本签名: %+v ok=%v", req, ok)
	}
	req, ok = parseNodeRequirement("Engine check failed: requires Node.js v20.0.0 or newer.")
	if !ok || req.min != [3]int{20, 0, 0} || req.currentKnown {
		t.Fatalf("只有要求没有当前版本也要命中: %+v ok=%v", req, ok)
	}
	if _, ok := parseNodeRequirement("需要先登录 CodeBuddy 账号"); ok {
		t.Fatal("登录提示不该被当成版本问题")
	}
}

func TestRuntimeCandidatesOrderNewestFirst(t *testing.T) {
	root := t.TempDir()
	for _, name := range []string{"v16.20.2", "v22.12.0", "v18.20.8", "cache", "v99"} {
		if err := os.MkdirAll(filepath.Join(root, name), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	// node.exe 缺失的目录（cache、v99）与不可解析的名字都不能出现在候选里。
	for _, name := range []string{"v16.20.2", "v22.12.0", "v18.20.8"} {
		if err := os.WriteFile(filepath.Join(root, name, "node.exe"), []byte("stub"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	original := runtimeRootsFn
	runtimeRootsFn = func() []string { return []string{root} }
	t.Cleanup(func() { runtimeRootsFn = original })

	got := runtimeCandidates()
	want := []string{"v22.12.0", "v18.20.8", "v16.20.2"}
	if len(got) != len(want) {
		t.Fatalf("候选数量不对: %v", got)
	}
	for i, candidate := range got {
		if filepath.Base(filepath.Dir(candidate.path)) != want[i] {
			t.Fatalf("候选要新版本在前:\n got %v\nwant %v", got, want)
		}
	}
	if newest, ok := newerRuntime([3]int{18, 20, 8}); !ok || newest.version != [3]int{22, 12, 0} {
		t.Fatalf("newerRuntime 要返回比 18.20.8 高的最高版本，得到 %+v ok=%v", newest, ok)
	}
	if _, ok := newerRuntime([3]int{22, 12, 0}); ok {
		t.Fatal("没有比 22.12.0 更高的版本时不要硬给")
	}
}

// TestResolveFallsBackToNewerNodeRuntime 复刻 2026-11-19 的真实故障：
// 默认 node 是 v16.20.2，codebuddy.cmd 启动即报版本不够退出 1；
// 机器上有 nvm 装的 v22.12.0。探测必须自动改用「v22 node + CLI 入口」，
// 而不是把 CLI 标成不可用，更不是装作能跑。
func TestResolveFallsBackToNewerNodeRuntime(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("复刻 Windows 上的 npm shim + nvm 形态")
	}
	dir := t.TempDir()
	shim := filepath.Join(dir, "codebuddy.cmd")
	// 真实形态：npm shim 带着入口路径，CLI 启动检查写 stderr 并非零退出。
	// 探测走 shim 自身，入口解析走 shim 文本里的 node_modules 路径。
	if err := os.WriteFile(shim, []byte(
		"@echo off\r\n"+
			"REM \"%dp0%\\node_modules\\@tencent-ai\\codebuddy-code\\bin\\codebuddy\" %*\r\n"+
			"echo CodeBuddy Code requires Node.js v18.20.8 or newer. 1>&2\r\n"+
			"echo You are running Node.js v16.20.2. 1>&2\r\n"+
			"exit /b 1\r\n",
	), 0o600); err != nil {
		t.Fatal(err)
	}
	entry := filepath.Join(dir, "node_modules", "@tencent-ai", "codebuddy-code", "bin", "codebuddy")
	if err := os.MkdirAll(filepath.Dir(entry), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(entry, []byte("#!/usr/bin/env node\nconsole.log('cli')\n"), 0o600); err != nil {
		t.Fatal(err)
	}

	newNode := filepath.Join(dir, "nvm", "v22.12.0", "node.exe")
	if err := os.MkdirAll(filepath.Dir(newNode), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(newNode, []byte("stub"), 0o600); err != nil {
		t.Fatal(err)
	}
	// v16 也在 nvm 里：比当前版本还旧的候选必须被跳过，不能白白探测一遍再失败。
	oldNode := filepath.Join(dir, "nvm", "v16.20.2", "node.exe")
	if err := os.MkdirAll(filepath.Dir(oldNode), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(oldNode, []byte("stub"), 0o600); err != nil {
		t.Fatal(err)
	}

	originalRoots, originalProbe := runtimeRootsFn, probeRuntimeFn
	runtimeRootsFn = func() []string { return []string{filepath.Dir(filepath.Dir(newNode))} }
	probed := ""
	probeRuntimeFn = func(ctx context.Context, node, entryPath string) (string, bool) {
		probed = node + "|" + entryPath
		if node == newNode && entryPath == entry {
			return "2.178.1", true
		}
		return "", false
	}
	t.Cleanup(func() { runtimeRootsFn, probeRuntimeFn = originalRoots, originalProbe })

	res := finishResolve(context.Background(), shim, config.Agent{})
	if res.fallbackEntry == "" {
		t.Fatalf("默认 node 太旧且机器上有更高版本，必须回退: %+v", res)
	}
	if res.path != newNode || res.version != "2.178.1" || res.fallbackEntry != entry {
		t.Fatalf("回退形态不对: %+v", res)
	}
	if probed != newNode+"|"+entry {
		t.Fatalf("要探测「新 node + CLI 入口」组合: %q", probed)
	}

	// 没有更高版本时：给出带版本号的确定原因，而不是含糊的"可能"。
	runtimeRootsFn = func() []string { return nil }
	res = finishResolve(context.Background(), shim, config.Agent{})
	if res.fallbackEntry != "" || res.path == "" || res.reason == "" {
		t.Fatalf("无法回退时要把 CLI 标成不可用并说明原因: %+v", res)
	}
	if !strings.Contains(res.reason, "v18.20.8") || !strings.Contains(res.reason, "v16.20.2") {
		t.Fatalf("原因要带 CLI 要求与本机版本两个数字: %s", res.reason)
	}
}

// TestDiscoverCoversCatalogAndGuidesInstall 复刻"新机器第一次开 bridge"：
// PATH 里放能报版本的假 claude 与假 gemini，探测要分别给出
// 「可用、能接单」与「检测到但暂不能接单」两种结论；没装的条目要带
// 手动安装命令，让用户知道下一步能做什么。
func TestDiscoverCoversCatalogAndGuidesInstall(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("用 .cmd 冒充 CLI，只在 Windows 上跑")
	}
	dir := t.TempDir()
	write := func(name, body string) {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write("claude.cmd", "@echo off\r\necho 1.0.30\r\n")
	write("gemini.cmd", "@echo off\r\necho 0.8.1\r\n")
	t.Setenv("PATH", dir)

	discovery := Discover(context.Background(), config.Default(), config.Paths{})
	byID := map[string]Candidate{}
	for _, candidate := range discovery.Candidates {
		byID[candidate.ID] = candidate
	}

	claude, ok := byID["claude"]
	if !ok || !claude.Available() {
		t.Fatalf("装好的 claude 要探测成可用: %+v ok=%v", claude, ok)
	}
	if claude.Manifest.Version != "1.0.30" {
		t.Fatalf("claude 版本要来自 CLI 自己的输出: %+v", claude.Manifest)
	}
	if _, ok := discovery.Registry().Get("claude"); !ok {
		t.Fatal("可用的 claude 要进注册表，云端才能派活")
	}

	gemini, ok := byID["gemini"]
	if !ok || gemini.Available() {
		t.Fatalf("还没有解析器的 gemini 不能装作可用: %+v", gemini)
	}
	if !strings.Contains(gemini.Reason, "0.8.1") || !strings.Contains(gemini.Reason, "暂不能接单") {
		t.Fatalf("gemini 原因要带检测到的版本并如实说明不能接单: %s", gemini.Reason)
	}

	qwen, ok := byID["qwen"]
	if !ok || qwen.Available() {
		t.Fatalf("没装的 qwen 也要出现在候选里: %+v", qwen)
	}
	if !strings.Contains(qwen.Reason, "npm install -g @qwen-code/qwen-code") {
		t.Fatalf("没装的条目要给出手动安装命令: %s", qwen.Reason)
	}
}

func TestShimEntryParsesNpmShim(t *testing.T) {
	dir := t.TempDir()
	entry := filepath.Join(dir, "node_modules", "@tencent-ai", "codebuddy-code", "bin", "codebuddy")
	if err := os.MkdirAll(filepath.Dir(entry), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(entry, []byte("cli"), 0o600); err != nil {
		t.Fatal(err)
	}
	shim := filepath.Join(dir, "codebuddy.cmd")
	cmdShim := "@ECHO off\r\nGOTO start\r\n:start\r\nendLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & " +
		"\"%_prog%\"  \"%dp0%\\node_modules\\@tencent-ai\\codebuddy-code\\bin\\codebuddy\" %*\r\n"
	if err := os.WriteFile(shim, []byte(cmdShim), 0o600); err != nil {
		t.Fatal(err)
	}
	got, ok := shimEntry(shim)
	if !ok || got != entry {
		t.Fatalf("cmd shim 要解析出真实入口:\n got %q\nwant %q (ok=%v)", got, entry, ok)
	}

	bashShim := filepath.Join(dir, "codebuddy")
	if err := os.WriteFile(bashShim, []byte(
		"#!/bin/sh\nbasedir=$(dirname \"$0\")\nexec node  \"$basedir/node_modules/@tencent-ai/codebuddy-code/bin/codebuddy\" \"$@\"\n",
	), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, ok := shimEntry(bashShim); !ok || got != entry {
		t.Fatalf("bash shim 也要能解析: %q ok=%v", got, ok)
	}

	// 入口不存在时不能给假路径。
	if err := os.Remove(entry); err != nil {
		t.Fatal(err)
	}
	if _, ok := shimEntry(shim); ok {
		t.Fatal("入口文件不存在时要报失败，不能返回假路径")
	}
}
