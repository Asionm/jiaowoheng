package agent

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Node 运行时兼容：CLI 装好了但默认 node 太旧，是"装了跑不起来"里最常见的一种。
// 这里的策略是只读探测、不碰任何全局状态：
//  1. 从 CLI 自己的报错里解析出「需要 ≥ vX.Y.Z / 当前 vA.B.C」；
//  2. 扫描 nvm 的版本目录找更高版本的 node.exe；
//  3. 从 npm 的启动 shim 里解析出 CLI 入口，用新 node 探测，能过就以
//     「binary=node.exe + prefix_args=入口」启动 CLI——不动用户的 PATH，
//     其他依赖旧 node 的项目不受影响。

// nodeRequirement 是从 CLI 报错里解析出的版本要求。
type nodeRequirement struct {
	min     [3]int
	current [3]int
	// currentKnown 为 false 表示报错里没写当前版本。
	currentKnown bool
}

// parseNodeRequirement 认 CodeBuddy 这类 CLI 的启动检查输出：
//
//	CodeBuddy Code requires Node.js v18.20.8 or newer.
//	You are running Node.js v16.20.2.
//
// 只要能读出"需要 ≥"就算命中；当前版本缺省不碍事。
func parseNodeRequirement(text string) (nodeRequirement, bool) {
	var req nodeRequirement
	min, ok := extractNodeVersion(text, "requires Node.js v")
	if !ok {
		return req, false
	}
	req.min = min
	if current, ok := extractNodeVersion(text, "running Node.js v"); ok {
		req.current = current
		req.currentKnown = true
	}
	return req, true
}

func extractNodeVersion(text, marker string) ([3]int, bool) {
	index := strings.Index(text, marker)
	if index < 0 {
		return [3]int{}, false
	}
	rest := text[index+len(marker):]
	end := 0
	for end < len(rest) && (rest[end] == '.' || rest[end] >= '0' && rest[end] <= '9') {
		end++
	}
	version, err := parseNodeVersion(strings.TrimRight(rest[:end], "."))
	if err != nil {
		return [3]int{}, false
	}
	return version, true
}

// runtimeFailureNote 把 CLI 启动即退出的 stderr 翻译成根因：
// 命中 Node 版本签名时给出可执行的建议，认不出就如实带 stderr 尾部。
// 退出码为 0 时不判定失败：stderr 里可能只是普通进度信息。
func runtimeFailureNote(exitCode int, stderrLines []string) (string, string, bool) {
	if len(stderrLines) == 0 || exitCode == 0 {
		return "", "", false
	}
	text := strings.Join(stderrLines, "\n")
	if req, ok := parseNodeRequirement(text); ok {
		message := fmt.Sprintf("Agent CLI 的 Node.js 运行时太旧：需要 ≥ v%s", versionString(req.min))
		if req.currentKnown {
			message += fmt.Sprintf("，当前 v%s", versionString(req.current))
		}
		message += "。请升级 Node.js 或用 nvm 切到新版本后重试"
		return "runtime_too_old", message, true
	}
	tail := trimRunes(strings.Join(stderrLines, " / "), 600)
	message := fmt.Sprintf("CLI 以退出码 %d 结束且没有输出任何结构化事件，不是参数形态问题。stderr 尾部：%s", exitCode, tail)
	return "cli_startup_failed", message, true
}

// shimEntry 从 npm 的启动 shim（.cmd/.bat 或 bash 脚本）里解析 CLI 入口。
// npm shim 的关键行形如 "%dp0%\node_modules\<pkg>\bin\<cli>" 或 "$basedir/node_modules/..."，
// 入口与 shim 同目录树，%dp0%/$basedir 都指 shim 所在目录。
func shimEntry(shimPath string) (string, bool) {
	data, err := os.ReadFile(shimPath)
	if err != nil {
		return "", false
	}
	text := string(data)
	index := strings.Index(text, "node_modules")
	if index < 0 {
		return "", false
	}
	end := index + len("node_modules")
	for end < len(text) {
		c := text[end]
		if c == '"' || c == '\'' || c == ' ' || c == '\t' || c == '\r' || c == '\n' {
			break
		}
		end++
	}
	entry := filepath.Join(filepath.Dir(shimPath), filepath.FromSlash(text[index:end]))
	if info, err := os.Stat(entry); err != nil || info.IsDir() {
		return "", false
	}
	return entry, true
}

// nodeRuntime 是一台机器上可用的 node.exe 及其版本。
type nodeRuntime struct {
	path    string
	version [3]int
}

// runtimeRootsFn 可注入：测试不能依赖宿主机真的装了 nvm。
var runtimeRootsFn = defaultRuntimeRoots

// defaultRuntimeRoots 是 nvm-windows 的常见安装位置；只 Stat 不读内容。
func defaultRuntimeRoots() []string {
	var roots []string
	if home := strings.TrimSpace(os.Getenv("NVM_HOME")); home != "" {
		roots = append(roots, home)
	}
	if appdata := os.Getenv("APPDATA"); appdata != "" {
		roots = append(roots, filepath.Join(appdata, "nvm"))
	}
	return roots
}

// runtimeCandidates 收集所有 nvm 版本目录里的 node.exe，新版本在前。
func runtimeCandidates() []nodeRuntime {
	var out []nodeRuntime
	for _, root := range runtimeRootsFn() {
		entries, err := os.ReadDir(root)
		if err != nil {
			continue
		}
		for _, entry := range entries {
			if !entry.IsDir() {
				continue
			}
			version, err := parseNodeVersion(entry.Name())
			if err != nil {
				continue // 只认 vX.Y.Z 目录名，别的（tmp、缓存）不碰
			}
			path := filepath.Join(root, entry.Name(), "node.exe")
			if _, err := os.Stat(path); err != nil {
				continue
			}
			out = append(out, nodeRuntime{path: path, version: version})
		}
	}
	sort.Slice(out, func(i, j int) bool {
		return olderThan(out[j].version, out[i].version)
	})
	return out
}

// probeRuntimeFn 可注入：探测用假 node 代替真 node.exe，Windows 测试造不出可执行文件。
var probeRuntimeFn = probeRuntime

// probeRuntime 用指定 node 探测 CLI 入口：能报出版本才算这个运行时真的能用。
func probeRuntime(ctx context.Context, node, entry string) (string, bool) {
	output, _, ok := runCommand(ctx, node, entry, "--version")
	if !ok {
		return "", false
	}
	return firstOutputLine(output), true
}

// newerRuntime 返回比 floor 更高的可用 node.exe；没有就 ok=false。
func newerRuntime(floor [3]int) (nodeRuntime, bool) {
	for _, candidate := range runtimeCandidates() {
		if olderThan(candidate.version, floor) || candidate.version == floor {
			continue
		}
		return candidate, true
	}
	return nodeRuntime{}, false
}
