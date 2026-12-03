package agent

import (
	"context"
	"errors"
	"fmt"
	"os/exec"
	"strconv"
	"strings"
	"time"
)

// 插件库 CLI 的"按需无感安装"。
//
// 安装来源固定为 npm 全局包（见 catalog.go 的登记）；自动安装只处理"压根没装"的
// 情况：装了但跑不起来（Node 太旧、没登录）不是装包能解决的，那种情况要把原因
// 说清楚，而不是偷偷重装一遍制造更迷惑的状态。登录永远由用户自己做。

const (
	// CodeBuddyID 是产品默认 CLI 的 id，与 catalog.go 保持一致。
	CodeBuddyID = "codebuddy"
	// installTimeout 给 npm 留出慢网络下的下载时间；超时就失败并给出手动命令。
	installTimeout = 15 * time.Minute
)

// NotInstalledReason 是 resolveBinary 对"PATH 与常见目录里都没有"的措辞前缀。
// 自动安装只认这个前缀：路径填错、Node 太旧、没登录都不该触发 npm install。
const NotInstalledReason = "PATH 与常见安装目录里没找到"

// IsMissingInstall 判断一条不可用原因是不是"压根没装"。
func IsMissingInstall(reason string) bool {
	return strings.HasPrefix(reason, NotInstalledReason)
}

// InstallCLI 用 npm 全局安装插件库登记的 CLI，返回给界面看的安装说明。
//
// 只做安装不做登录：登录需要用户自己的账号，界面会给出打开登录终端的入口
// （各 CLI 的登录方式登记在 AuthHint 里），这一步永远是用户自己的。
func InstallCLI(ctx context.Context, id string) (string, error) {
	entry, ok := CatalogEntryByID(id)
	if !ok {
		return "", fmt.Errorf("插件库里没有 %s：自定义 CLI 用 config.toml 的 [[agents]] 段接入", id)
	}
	if !entry.AutoInstallable() {
		if entry.Package != "" {
			return "", fmt.Errorf("不支持自动安装 %s：bridge 还没有它的输出解析器，装了也接不了单；要装可手动执行 %s",
				id, entry.InstallCommand())
		}
		return "", fmt.Errorf("不支持自动安装 %s：插件库没有登记它的安装来源，请手动安装后重新探测", id)
	}
	if err := checkNodeRuntime(ctx, entry); err != nil {
		return "", err
	}
	npm, err := findNPM()
	if err != nil {
		return "", err
	}
	installCtx, cancel := context.WithTimeout(ctx, installTimeout)
	defer cancel()
	cmd := exec.CommandContext(installCtx, npm, "install", "-g", entry.Package, "--no-fund", "--no-audit")
	// 安装不该读任何输入，也不该继承交互式终端弹窗。
	cmd.Stdin = nil
	output, err := cmd.CombinedOutput()
	if installCtx.Err() == context.DeadlineExceeded {
		return "", fmt.Errorf("npm 安装超时（网络太慢或被墙）：可以手动执行 %s", entry.InstallCommand())
	}
	if err != nil {
		return "", fmt.Errorf("npm install -g %s 失败：%v：%s", entry.Package, err, outputTail(string(output), 400))
	}
	return fmt.Sprintf("已通过 npm 安装 %s，正在重新探测；装好后需要登录：%s", entry.Package, entry.AuthHint), nil
}

// findNPM 找 npm：npm 随 Node 一起装，找不到通常意味着这台机器没有 Node.js。
func findNPM() (string, error) {
	for _, name := range []string{"npm", "npm.cmd"} {
		if path, err := exec.LookPath(name); err == nil {
			return path, nil
		}
	}
	return "", errors.New("没找到 npm：插件库里的 CLI 走 npm 安装，请先安装 Node.js（自带 npm）再重试")
}

// checkNodeRuntime 先确认 Node 版本够不够：CLI 装上了也跑不起来，不如一开始就说明白。
// 没登记 MinNode 的条目不设闸——装完由探测的运行时回退与终态诊断把关。
func checkNodeRuntime(ctx context.Context, entry CatalogEntry) error {
	node, err := exec.LookPath("node")
	if err != nil {
		return fmt.Errorf("没找到 node：%s 的 npm 安装需要 Node.js，请先安装 Node.js", entry.Label)
	}
	probeCtx, cancel := context.WithTimeout(ctx, versionProbeTimeout)
	defer cancel()
	output, _, ok := runCommand(probeCtx, node, "--version")
	if !ok {
		return errors.New("node --version 跑不起来：Node.js 安装可能不完整，请修复后再试")
	}
	version, err := parseNodeVersion(firstOutputLine(output))
	if err != nil {
		return fmt.Errorf("读不出 Node.js 版本（%s）：请确认 Node.js 安装完整", strings.TrimSpace(output))
	}
	if entry.MinNode == ([3]int{}) {
		return nil
	}
	if olderThan(version, entry.MinNode) {
		// 默认 node 太旧但机器上有更高版本（nvm 装的）时不拦：装完后探测会自动
		// 用「新版 node.exe + CLI 入口」启动 CLI，npm 本身用旧 node 跑没有问题。
		if _, has := newerRuntime(version); has {
			return nil
		}
		return fmt.Errorf("本机 Node.js v%s 太旧：%s 需要 ≥ v%d.%d.%d，请升级 Node.js（或用 nvm 安装新版）后重试",
			versionString(version), entry.Label, entry.MinNode[0], entry.MinNode[1], entry.MinNode[2])
	}
	return nil
}

// parseNodeVersion 解析 "v18.20.8" 这类版本号；格式怪癖的输出直接报错，不猜。
func parseNodeVersion(text string) ([3]int, error) {
	var out [3]int
	text = strings.TrimSpace(text)
	text = strings.TrimPrefix(strings.TrimPrefix(text, "v"), "V")
	for i, part := range strings.SplitN(text, ".", 3) {
		if i > 2 {
			break
		}
		number, err := strconv.Atoi(strings.TrimSpace(part))
		if err != nil {
			return out, fmt.Errorf("版本号 %q 不是数字", part)
		}
		out[i] = number
	}
	return out, nil
}

func olderThan(got, want [3]int) bool {
	for i := 0; i < 3; i++ {
		if got[i] != want[i] {
			return got[i] < want[i]
		}
	}
	return false
}

func versionString(v [3]int) string {
	return strconv.Itoa(v[0]) + "." + strconv.Itoa(v[1]) + "." + strconv.Itoa(v[2])
}

func outputTail(text string, limit int) string {
	text = strings.TrimSpace(text)
	if len(text) <= limit {
		return text
	}
	return "…" + text[len(text)-limit:]
}
