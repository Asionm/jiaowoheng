package agent

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/config"
)

// Candidate 是一次探测结果，包含不可用的条目——诊断页要能解释"为什么选不了 Codex"。
type Candidate struct {
	ID       string
	Label    string
	Manifest Manifest
	Reason   string
	Adapter  Adapter
}

// Available 表示这个 Agent 真能跑。
func (c Candidate) Available() bool { return c.Reason == "" && c.Adapter != nil }

// Discovery 汇总本机探测到的 Agent。
type Discovery struct {
	Candidates []Candidate
}

// Registry 只收录可用适配器，云端按同一份清单决定能下发什么任务。
func (d *Discovery) Registry() *Registry {
	available := make([]Adapter, 0, len(d.Candidates))
	for _, candidate := range d.Candidates {
		if candidate.Available() {
			available = append(available, candidate.Adapter)
		}
	}
	return NewRegistry(available...)
}

// Report 给 CLI 打印，每行一个 Agent 与它的状态。
func (d *Discovery) Report() []string {
	out := make([]string, 0, len(d.Candidates))
	for _, candidate := range d.Candidates {
		if candidate.Available() {
			out = append(out, fmt.Sprintf("%-10s 可用   %-18s %s",
				candidate.ID, firstNonEmpty(candidate.Manifest.Version, "-"),
				strings.Join(candidate.Manifest.Capabilities, ",")))
			continue
		}
		out = append(out, fmt.Sprintf("%-10s 不可用 %s", candidate.ID, candidate.Reason))
	}
	return out
}

// versionSuffix 给"检测到 X"类的文案拼版本号；没读到就留空。
func versionSuffix(version string) string {
	if version == "" {
		return ""
	}
	return " " + version
}

// Discover 探测本机 Agent。只跑 --version，不产生任何副作用，也不读取凭据文件。
//
// 探测表来自插件库（catalog.go）：能解析的格式探测通过即可接单；还没有解析器的
// 条目也会被检测出来并给出安装/登录指引，但如实标注暂不能接单。
// 具体 args 交给 config.toml 覆盖；解析不出来的输出会降级成 log 事件而不是假装成功。
func Discover(ctx context.Context, cfg config.Config, paths config.Paths) *Discovery {
	discovery := &Discovery{}
	// 上报给手机端的"默认目录"是默认工作区，不是 runs：手机端把它当作
	// 「Agent 默认目录」选项展示，而任务真正的落点是根下的 tasks/<task_id>/work。
	defaultDir := firstNonEmpty(cfg.WorkspaceRoot, paths.Runs())

	for _, entry := range Catalog() {
		if !enabled(cfg.Agents[entry.ID]) {
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: entry.ID, Label: entry.Label, Reason: "config.toml 里已禁用",
			})
			continue
		}
		conf := cfg.Agents[entry.ID]
		requested := firstNonEmpty(conf.Binary, entry.Binary)
		res := resolveBinary(ctx, requested, cfg.AgentPaths, conf)
		if res.path == "" {
			reason := res.reason
			if !entry.Dispatchable() && entry.InstallCommand() != "" {
				reason += fmt.Sprintf("。可手动安装：%s（装好后 bridge 会识别，但还没有它的输出解析器，暂不能接单）",
					entry.InstallCommand())
			}
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: entry.ID, Label: entry.Label, Reason: reason,
			})
			continue
		}
		if !entry.Dispatchable() {
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: entry.ID, Label: entry.Label,
				Reason: fmt.Sprintf("检测到 %s%s，但 bridge 还没有这种输出格式的解析器，暂不能接单",
					entry.Label, versionSuffix(res.version)),
			})
			continue
		}
		// 兼容回退：默认 node 太旧但机器上有更高版本时，res 已经换成
		// 「node.exe + CLI 入口」的启动形态；不改 PATH，其他项目不受影响。
		agentConf := conf
		if res.fallbackEntry != "" {
			agentConf.Binary = res.path
			agentConf.PrefixArgs = []string{res.fallbackEntry}
		}
		adapter := NewStream(entry.ID, entry.Format, entry.Label, agentConf, res.path,
			res.version, firstNonEmpty(conf.DefaultWorkdir, defaultDir))
		discovery.Candidates = append(discovery.Candidates, Candidate{
			ID: entry.ID, Label: entry.Label, Manifest: adapter.Manifest(), Adapter: adapter,
		})
	}

	if shellConf, ok := cfg.Agents["shell"]; ok {
		shell := NewShell(shellConf, defaultDir)
		manifest := shell.Manifest()
		switch {
		case !shell.enabled():
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: "shell", Label: manifest.Label, Reason: "config.toml 里已禁用",
			})
		case shellConf.Binary == "":
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: "shell", Label: manifest.Label, Reason: "未配置 agents.shell.binary",
			})
		case !manifest.Available:
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: "shell", Label: manifest.Label,
				Reason: "找不到 agents.shell.binary 指定的命令：" + shellConf.Binary,
			})
		default:
			discovery.Candidates = append(discovery.Candidates, Candidate{
				ID: "shell", Label: manifest.Label, Manifest: manifest, Adapter: shell,
			})
		}
	} else {
		discovery.Candidates = append(discovery.Candidates, Candidate{
			ID: "shell", Label: "自定义命令", Reason: "未配置 [[agents]] shell 段",
		})
	}
	return discovery
}

func enabled(conf config.Agent) bool {
	return conf.Enabled == nil || *conf.Enabled
}

// resolved 是一次二进制探测的结果。
type resolved struct {
	// path 是探测到的可执行文件；空表示没找到。
	path string
	// version 是 CLI 自己报的版本号（配置了 prefix_args 或回退成功时）。
	version string
	// reason 是 path 为空或探测失败时给人看的原因。
	reason string
	// fallbackEntry 非空表示默认 Node 太旧、已找到可用的新版 node.exe
	// （此时 path 就是那个 node.exe），CLI 要以「node.exe + 入口」启动。
	fallbackEntry string
}

// resolveBinary 先在 PATH 里找，再翻常见安装目录与配置里的额外目录。
// 找到之后跑一次版本探测：能报版本才算真能用，装了但跑不起来（例如 Node 版本不够）
// 要说明原因；命中"运行时版本不够"签名时还会尝试本机更高版本的 node 做兼容回退。
func resolveBinary(ctx context.Context, name string, extraDirs []string, conf config.Agent) resolved {
	if strings.ContainsAny(name, `/\`) {
		absolute, err := filepath.Abs(name)
		if err == nil {
			if _, statErr := os.Stat(absolute); statErr == nil {
				return finishResolve(ctx, absolute, conf)
			}
		}
		return resolved{reason: "配置的路径不存在：" + name}
	}
	if path, err := exec.LookPath(name); err == nil {
		return finishResolve(ctx, path, conf)
	}
	for _, directory := range searchDirs(extraDirs) {
		for _, candidate := range candidatesIn(directory, name) {
			if info, err := os.Stat(candidate); err == nil && !info.IsDir() {
				return finishResolve(ctx, candidate, conf)
			}
		}
	}
	return resolved{reason: fmt.Sprintf("%s %s（可在 config.toml 的 agents.%s.binary 指定绝对路径）",
		NotInstalledReason, name, name)}
}

// versionProbeTimeout 是单次 --version 探测的上限。
// 卡在登录或交互式终端里的 CLI 不该把整个信风拖住。
const versionProbeTimeout = 5 * time.Second

// versionProbeArgSets 是版本探测参数的候选顺序：
// 1. binary + prefix_args + --version —— binary 是 node.exe、prefix_args 是 CLI 入口时，
//    报出的是 CLI 自己的版本号（node --version 只会说 node 的版本）；
// 2. binary + --version —— 兜底。
func versionProbeArgSets(conf config.Agent) [][]string {
	sets := [][]string{}
	if len(conf.PrefixArgs) > 0 {
		sets = append(sets, append(slices.Clone(conf.PrefixArgs), "--version"))
	}
	return append(sets, []string{"--version"})
}

func describeVersion(ctx context.Context, path string, conf config.Agent) (string, string, string) {
	lastStderr := ""
	for _, args := range versionProbeArgSets(conf) {
		probeCtx, cancel := context.WithTimeout(ctx, versionProbeTimeout)
		output, stderr, ok := runCommand(probeCtx, path, args...)
		cancel()
		if ok {
			return trimRunes(firstOutputLine(output), 40), "", stderr
		}
		if strings.TrimSpace(stderr) != "" {
			lastStderr = stderr
		}
	}
	// 装了但跑不起来是最常见的假可用：Node 版本不够、缺运行时、需要先登录。
	// 精确原因交给 finishResolve 从 stderr 里识别；这里先给兜底措辞。
	return "", fmt.Sprintf("%s 无法执行 --version，可能是运行时版本不够或未登录", filepath.Base(path)), lastStderr
}

// finishResolve 在探测失败时做兼容回退：CLI 报"Node 版本不够"且机器上有
// 更高版本的 node.exe（nvm 装的）时，改用「node.exe + CLI 入口」启动。
// 探测本身不产生任何副作用，也不改 PATH。
func finishResolve(ctx context.Context, path string, conf config.Agent) resolved {
	version, reason, stderr := describeVersion(ctx, path, conf)
	if reason == "" {
		return resolved{path: path, version: version}
	}
	req, isRuntime := parseNodeRequirement(stderr)
	if !isRuntime {
		return resolved{path: path, reason: reason}
	}
	// 原因从"可能是运行时版本不够"升级成确定的版本号，用户知道该干什么。
	summary := fmt.Sprintf("本机默认 Node.js 太旧：CLI 需要 ≥ v%s", versionString(req.min))
	if req.currentKnown {
		summary += fmt.Sprintf("（当前 v%s）", versionString(req.current))
	}
	entry, hasEntry := shimEntry(path)
	if hasEntry {
		floor := req.min
		if req.currentKnown && olderThan(req.current, floor) {
			floor = req.current // 比当前还旧的候选没有意义
		}
		for _, candidate := range runtimeCandidates() {
			if olderThan(candidate.version, floor) || candidate.version == floor {
				continue
			}
			probeCtx, cancel := context.WithTimeout(ctx, versionProbeTimeout)
			probeVersion, ok := probeRuntimeFn(probeCtx, candidate.path, entry)
			cancel()
			if ok {
				return resolved{path: candidate.path, version: trimRunes(probeVersion, 40), fallbackEntry: entry}
			}
		}
	}
	return resolved{path: path, reason: summary +
		"；本机没有可直接使用的更高版本 node.exe，请升级 Node.js 或用 nvm 安装新版后重新探测" +
		"（也可在 config.toml 里为该 agent 配置 binary=<新版 node.exe> 与 prefix_args=<CLI 入口>）"}
}

// searchDirs 是 PATH 之外的常见安装目录。宁可少猜，也不要跑到不该读的路径上：
// 这里只做 os.Stat 与 --version，不打开任何配置文件或凭据。
func searchDirs(extra []string) []string {
	home, _ := os.UserHomeDir()
	candidates := append([]string{}, extra...)
	candidates = append(candidates,
		filepath.Join(os.Getenv("APPDATA"), "npm"),
		filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs"),
		filepath.Join(home, ".codex", "bin"),
		filepath.Join(home, ".local", "bin"),
	)
	out := make([]string, 0, len(candidates))
	seen := map[string]bool{}
	for _, candidate := range candidates {
		candidate = strings.TrimSpace(candidate)
		if candidate == "" || seen[candidate] {
			continue
		}
		seen[candidate] = true
		out = append(out, candidate)
	}
	return out
}

func candidatesIn(directory, name string) []string {
	if directory == "" {
		return nil
	}
	suffixes := []string{"", ".cmd", ".exe", ".bat", ".ps1"}
	out := make([]string, 0, len(suffixes))
	for _, suffix := range suffixes {
		out = append(out, filepath.Join(directory, name+suffix))
	}
	return out
}

// probeVersion 给 shell 适配器的 Manifest 用：拿不到版本就留空，不编。
func probeVersion(binary string) string {
	if binary == "" {
		return ""
	}
	ctx, cancel := context.WithTimeout(context.Background(), versionProbeTimeout)
	defer cancel()
	version, _, ok := runCommand(ctx, binary, "--version")
	if !ok {
		return ""
	}
	// 云端 DeviceAgent.version 上限 40 字符。
	return trimRunes(firstOutputLine(version), 40)
}

func binaryAvailable(name string) bool {
	if name == "" {
		return false
	}
	if strings.ContainsAny(name, `/\`) {
		info, err := os.Stat(name)
		return err == nil && !info.IsDir()
	}
	_, err := exec.LookPath(name)
	return err == nil
}

func runCommand(ctx context.Context, binary string, args ...string) (string, string, bool) {
	path := binary
	if !strings.ContainsAny(binary, `/\`) {
		resolved, err := exec.LookPath(binary)
		if err != nil {
			return "", "", false
		}
		path = resolved
	}
	if _, err := os.Stat(path); err != nil {
		return "", "", false
	}
	cmd := exec.CommandContext(ctx, path, args...)
	// 不让子进程继承交互式终端，探测不该弹任何窗口也不该等输入。
	cmd.Stdin = nil
	var stdout, stderr strings.Builder
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	if err != nil {
		// 有些 CLI 把"运行时版本不够"写到 stderr 并非零退出（本机 CodeBuddy 就是这样），
		// 非零即不可用，不把这种输出当成版本号；stderr 交回给调用方做精确诊断。
		return stdout.String(), stderr.String(), false
	}
	return stdout.String(), stderr.String(), true
}

func firstOutputLine(value string) string {
	trimmed := strings.TrimSpace(value)
	if index := strings.IndexByte(trimmed, '\n'); index >= 0 {
		return strings.TrimSpace(trimmed[:index])
	}
	return trimmed
}

func trimRunes(value string, limit int) string {
	runes := []rune(value)
	if len(runes) <= limit {
		return value
	}
	return string(runes[:limit])
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if strings.TrimSpace(value) != "" {
			return value
		}
	}
	return ""
}

func label(preferred, fallback string) string {
	return firstNonEmpty(preferred, fallback)
}
