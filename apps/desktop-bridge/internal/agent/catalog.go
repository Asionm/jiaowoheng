package agent

// Agent 插件库：每类编码 Agent CLI 的探测、安装与登录指引都在这一张表里登记。
//
// 新增一类 Agent = 在 catalog 里加一条 + 有输出解析器就登记 Format：
//   - Dispatchable（Format 非空）的条目探测通过即可接单；
//   - 登记 npm 包名的条目可"无感自动安装"（限"压根没装"，且未配 binary、未禁用）；
//   - 还没有解析器的条目（如 Gemini/Qwen Code）也能被自动检测出来并给出
//     安装与登录指引，但如实标注"暂不能接单"，不假装可用。
//
// 安装永远只装 npm 来源、登录永远由用户自己做——这是插件库的边界。

// CatalogEntry 是插件库的一个条目。
type CatalogEntry struct {
	ID     string
	Label  string
	Binary string // 命令行名字，探测与「打开登录终端」都用它
	// Format 是输出解析器标识（FormatClaude/FormatCodex…）；
	// 空表示 bridge 还不会解析这类输出，只能探测与指引。
	Format string
	// Package 是 npm 全局包名；空表示没有登记自动安装方式。
	Package string
	// MinNode 是 CLI 自己声明的 Node 硬性要求；全零表示没有可靠依据，不设安装闸
	// （装完由探测的运行时回退与终态的 runtime_too_old 把关）。
	MinNode [3]int
	// AuthHint 是装好之后怎么登录的人话指引。
	AuthHint string
}

// Dispatchable 表示 bridge 能解析这类 CLI 的输出、探测通过即可接单。
func (e CatalogEntry) Dispatchable() bool { return e.Format != "" }

// AutoInstallable 表示登记了 npm 来源且能接单，允许"没装就自动装"。
func (e CatalogEntry) AutoInstallable() bool { return e.Dispatchable() && e.Package != "" }

// InstallCommand 是给人看的安装命令；空表示没有登记安装方式。
func (e CatalogEntry) InstallCommand() string {
	if e.Package == "" {
		return ""
	}
	return "npm install -g " + e.Package
}

// catalog 是插件库本体。顺序即探测与展示顺序：产品默认的 CodeBuddy 在最前。
var catalog = []CatalogEntry{
	{
		ID: CodeBuddyID, Label: "CodeBuddy Code", Binary: "codebuddy",
		Format: FormatClaude, Package: "@tencent-ai/codebuddy-code",
		MinNode:  [3]int{18, 20, 8},
		AuthHint: "在状态页点「打开 CodeBuddy 登录」，在弹出的终端里完成登录",
	},
	{
		ID: "claude", Label: "Claude Code", Binary: "claude",
		Format: FormatClaude, Package: "@anthropic-ai/claude-code",
		MinNode:  [3]int{18, 0, 0},
		AuthHint: "首次运行 claude 按引导用 Claude 账号登录；或在 config.toml 的 [agents.claude] env 里配 ANTHROPIC_API_KEY",
	},
	{
		ID: "codex", Label: "Codex CLI", Binary: "codex",
		Format: FormatCodex, Package: "@openai/codex",
		// npm 包自带各平台可执行文件，Node 只是启动器：不设硬性版本闸，
		// 装完由探测的运行时回退（找 nvm 里的新 node）与终态诊断把关。
		AuthHint: "在终端运行 codex login，用 ChatGPT 账号登录",
	},
	{
		ID: "gemini", Label: "Gemini CLI", Binary: "gemini",
		Format: "", Package: "@google/gemini-cli",
		AuthHint: "首次运行 gemini 走 Google 账号 OAuth；也可配 GEMINI_API_KEY",
	},
	{
		ID: "qwen", Label: "Qwen Code", Binary: "qwen",
		Format: "", Package: "@qwen-code/qwen-code",
		AuthHint: "配置 QWEN_API_KEY，或首次运行 qwen 走 OAuth",
	},
}

// Catalog 返回插件库的全部条目（拷贝，调用方改不动原表）。
func Catalog() []CatalogEntry {
	out := make([]CatalogEntry, len(catalog))
	copy(out, catalog)
	return out
}

// CatalogEntryByID 按 id 查插件库。
func CatalogEntryByID(id string) (CatalogEntry, bool) {
	for _, entry := range catalog {
		if entry.ID == id {
			return entry, true
		}
	}
	return CatalogEntry{}, false
}

// AutoInstallableID 报告这个 id 是否登记了可自动安装的来源。
func AutoInstallableID(id string) bool {
	entry, ok := CatalogEntryByID(id)
	return ok && entry.AutoInstallable()
}
