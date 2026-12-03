// Package config 管信风的本地配置与设备凭据。
//
// 配置在本地、凭据在本地：设备令牌只在配对成功那一次出现，之后只从 device.json 读取，
// 既不打进日志也不上行；工作目录白名单与审批开关也只在这里生效，云端改不动。
package config

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"github.com/BurntSushi/toml"
)

const (
	// AppName 决定本地目录名，改了会丢配对状态，所以固定。
	AppName = "jiawoheng-bridge"
	// EnvHome 让测试或多实例各用一份目录，不污染真实配置。
	EnvHome = "JIAWOHENG_BRIDGE_HOME"
)

// TransportWebsocket 是主绑定，TransportHTTP 是弱网/受限网络下的回退。
const (
	TransportWebsocket = "websocket"
	TransportHTTP      = "http"
)

// Workspace 是允许 Agent 动文件的一个目录。
type Workspace struct {
	Path     string `toml:"path" json:"path"`
	Label    string `toml:"label" json:"label"`
	Writable bool   `toml:"writable" json:"writable"`
}

// Agent 描述一个本地 Agent 的调用形态；未配置的内置适配器用代码里的默认值。
//
// PrefixArgs（prefix_args）解决一类真实部署：CLI 由 npm 装成 .cmd shim，shim 写死同目录的
// node.exe，而那台 node 版本不够。此时把 binary 指到够新的 node.exe、prefix_args 指到
// 包里的 JS 入口，方言默认参数（-p --output-format stream-json …）仍然由适配器给出，
// 不必手抄；版本探测也会用「启动器 + 入口 + --version」报出 CLI 自己的版本号。
// Args（args）保持原语义：一旦配置就完全替代方言默认参数。
type Agent struct {
	Binary     string   `toml:"binary"`
	Args       []string `toml:"args"`
	PrefixArgs []string `toml:"prefix_args"`
	Env        []string `toml:"env"`
	// Model 是这台机器上真正要跑的模型 ID（如 CodeBuddy 的 glm-5.3）。
	// 手机传来的只是 strong/standard/multimodal 分层名，各家 CLI 认不出，
	// 留空就完全不传 --model，用 CLI 自己的默认模型。
	Model string `toml:"model"`
	// PermissionMode 只用来往回收权限：信风默认给到最高档
	// （claude 方言 --permission-mode bypassPermissions，codex 方言 -s danger-full-access -a never），
	// 填档位就降到那一档（acceptEdits/auto/plan…，codex 填 read-only/workspace-write…），
	// 填 none 则一个权限开关都不传，回到 CLI 自己的边界。
	PermissionMode string `toml:"permission_mode"`
	// ModelRoles 按手机传来的分层名覆盖模型（strong/standard/multimodal → 各家 CLI 的模型 ID），
	// 没命中的层回落到上面的 model。
	ModelRoles      map[string]string `toml:"model_roles"`
	PromptMode      string            `toml:"prompt_mode"`
	PromptTemplate  string            `toml:"prompt_template"`
	FilePattern     string            `toml:"file_pattern"`
	DefaultWorkdir  string            `toml:"default_workdir"`
	Enabled         *bool             `toml:"enabled"`
	RequireApproval *bool             `toml:"require_approval"`
}

// Config 是 config.toml 的全部内容。
type Config struct {
	ServerURL       string `toml:"server_url"`
	Transport       string `toml:"transport"`
	DeviceName      string `toml:"device_name"`
	MaxParallel     int    `toml:"max_parallel"`
	TimeoutMinutes  int    `toml:"timeout_minutes"`
	RequireApproval bool   `toml:"require_approval"`
	// WorkspaceRoot 是默认工作区根：任务没有指明（或本机没认出）项目目录时，
	// 在这里按任务建一个子文件夹开跑。默认自动挑一块非系统盘，不占 C 盘。
	WorkspaceRoot string `toml:"workspace_root"`
	// AgentPaths 是 PATH 之外额外探测 CLI 的目录，只用来找二进制，不读其中内容。
	AgentPaths []string         `toml:"agent_paths"`
	Workspaces []Workspace      `toml:"workspaces"`
	Agents     map[string]Agent `toml:"agents"`
}

// Device 是配对结果。令牌字段不参与任何日志与上行。
type Device struct {
	DeviceID   string `json:"device_id"`
	Token      string `json:"token"`
	ServerURL  string `json:"server_url"`
	PairedAt   string `json:"paired_at"`
	StoredPath string `json:"-"`
}

// Paths 是本机数据目录，测试通过 EnvHome 指到临时目录。
type Paths struct {
	Home string
}

// Home 返回数据目录；Windows 用 %APPDATA%，其余用 XDG 或 ~/.config。
func Home() (Paths, error) {
	if override := os.Getenv(EnvHome); override != "" {
		abs, err := filepath.Abs(override)
		if err != nil {
			return Paths{}, err
		}
		return Paths{Home: abs}, nil
	}
	if runtime.GOOS == "windows" {
		base := os.Getenv("APPDATA")
		if base == "" {
			return Paths{}, errors.New("APPDATA 未设置，无法定位数据目录")
		}
		return Paths{Home: filepath.Join(base, AppName)}, nil
	}
	if base := os.Getenv("XDG_CONFIG_HOME"); base != "" {
		return Paths{Home: filepath.Join(base, AppName)}, nil
	}
	base, err := os.UserHomeDir()
	if err != nil {
		return Paths{}, err
	}
	return Paths{Home: filepath.Join(base, ".config", AppName)}, nil
}

func (p Paths) Config() string { return filepath.Join(p.Home, "config.toml") }

// ConfigBackup 是界面写回配置前的原始副本，用来解释"TOML 注释去哪了"。
func (p Paths) ConfigBackup() string { return p.Config() + ".bak" }
func (p Paths) Device() string       { return filepath.Join(p.Home, "device.json") }
func (p Paths) Outbox() string       { return filepath.Join(p.Home, "outbox", "events.jsonl") }
func (p Paths) State() string        { return filepath.Join(p.Home, "state.json") }
func (p Paths) Logs() string         { return filepath.Join(p.Home, "logs", "bridge.log") }
func (p Paths) Runs() string         { return filepath.Join(p.Home, "runs") }
func (p Paths) Run(id string) string {
	return filepath.Join(p.Runs(), sanitize(id))
}

// Ensure 建出目录树；run 目录按 0700，凭据文件按 0600。
func (p Paths) Ensure() error {
	for _, dir := range []string{p.Home, filepath.Dir(p.Outbox()), filepath.Dir(p.Logs()), p.Runs()} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return err
		}
	}
	return nil
}

func sanitize(id string) string {
	replaced := strings.Map(func(r rune) rune {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9', r == '-', r == '_':
			return r
		default:
			return '_'
		}
	}, id)
	if replaced == "" {
		return "task"
	}
	if len(replaced) > 64 {
		replaced = replaced[:64]
	}
	return replaced
}

// DefaultServerURL 在发行打包时通过 go build -ldflags -X 写入部署地址。
// 源码开发保留本机默认值；已保存的配置和设备绑定不受发行默认值影响。
var DefaultServerURL = "http://127.0.0.1:8000/api/v1"

// Default 给未写配置文件时的取值：发行默认云端、并发 2、单任务 30 分钟、自动批准、
// 目录白名单为空、工作区根自动挑一块非系统盘。
// 白名单为空意味着云端指定的仓库目录必须先配 workspaces；没指目录的任务一律
// 落进 WorkspaceRoot/tasks/<task_id>，不需要用户先做任何配置。
func Default() Config {
	name, err := os.Hostname()
	if err != nil || name == "" {
		name = "desktop"
	}
	return Config{
		ServerURL:      DefaultServerURL,
		Transport:      TransportWebsocket,
		DeviceName:     name,
		MaxParallel:    2,
		TimeoutMinutes: 30,
		WorkspaceRoot:  DefaultWorkspaceRoot(),
		Agents:         map[string]Agent{},
	}
}

// DefaultWorkspaceRoot 挑默认工作区根：Windows 上从 D 盘往后找第一块存在的盘
// （默认不用 C 盘，这是产品默认而不是硬限制），一块额外的盘都没有才退回用户目录。
func DefaultWorkspaceRoot() string {
	if runtime.GOOS == "windows" {
		for letter := 'D'; letter <= 'Z'; letter++ {
			root := string(letter) + `:\`
			if info, err := os.Stat(root); err == nil && info.IsDir() {
				return filepath.Join(root, "交我衡工作区")
			}
		}
		// 只有系统盘的机器：退回用户目录下，宁可占 C 也不能没有落点。
		home, err := os.UserHomeDir()
		if err != nil {
			return ""
		}
		return filepath.Join(home, "交我衡工作区")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return ""
	}
	return filepath.Join(home, "交我衡工作区")
}

// Load 读配置；文件不存在返回默认值而不是报错，首次运行不该被配置卡住。
func (p Paths) Load() (Config, error) {
	cfg := Default()
	data, err := os.ReadFile(p.Config())
	if errors.Is(err, os.ErrNotExist) {
		return cfg, nil
	}
	if err != nil {
		return cfg, err
	}
	if err := toml.Unmarshal(data, &cfg); err != nil {
		return cfg, fmt.Errorf("解析 %s: %w", p.Config(), err)
	}
	cfg.normalize()
	return cfg, cfg.Validate()
}

func (c *Config) normalize() {
	if c.Transport == "" {
		c.Transport = TransportWebsocket
	}
	c.Transport = strings.ToLower(strings.TrimSpace(c.Transport))
	if c.MaxParallel <= 0 {
		c.MaxParallel = Default().MaxParallel
	}
	if c.TimeoutMinutes <= 0 {
		c.TimeoutMinutes = Default().TimeoutMinutes
	}
	if c.DeviceName == "" {
		c.DeviceName = Default().DeviceName
	}
	c.WorkspaceRoot = strings.TrimSpace(c.WorkspaceRoot)
	if c.WorkspaceRoot == "" {
		c.WorkspaceRoot = DefaultWorkspaceRoot()
	}
	if c.Agents == nil {
		c.Agents = map[string]Agent{}
	}
}

// Validate 尽早暴露写错的 URL：连接失败时报 "unsupported URL scheme" 比猜半天有效。
func (c Config) Validate() error {
	switch c.Transport {
	case TransportWebsocket, TransportHTTP:
	default:
		return fmt.Errorf("transport 只能是 %s 或 %s，当前 %q", TransportWebsocket, TransportHTTP, c.Transport)
	}
	if _, err := c.APIBase(); err != nil {
		return err
	}
	for _, workspace := range c.Workspaces {
		if strings.TrimSpace(workspace.Path) == "" {
			return errors.New("workspaces 里有空 path")
		}
	}
	return nil
}

// APIBase 把用户写的地址规整成 REST 前缀：允许只写主机、带 /api 或缺 /api/v1。
func (c Config) APIBase() (string, error) {
	raw := strings.TrimSpace(c.ServerURL)
	if raw == "" {
		return "", errors.New("server_url 未配置")
	}
	parsed, err := url.Parse(raw)
	if err != nil {
		return "", fmt.Errorf("server_url 无法解析: %w", err)
	}
	if parsed.Scheme != "http" && parsed.Scheme != "https" {
		return "", fmt.Errorf("server_url 只支持 http/https，当前 %q", parsed.Scheme)
	}
	if parsed.Host == "" {
		return "", errors.New("server_url 缺少主机名")
	}
	path := strings.TrimRight(parsed.Path, "/")
	switch {
	case strings.HasSuffix(path, "/api/v1"):
	case strings.HasSuffix(path, "/api"):
		path += "/v1"
	case path == "":
		path = "/api/v1"
	default:
		path += "/api/v1"
	}
	parsed.Path = path
	parsed.RawPath = ""
	parsed.RawQuery = ""
	parsed.Fragment = ""
	return parsed.String(), nil
}

// Save 写出配置：先写临时文件再改名覆盖，旧内容留一份 config.toml.bak。
//
// 界面配置页也走这里，所以一次写盘写坏不能把用户手改过的白名单一起毁掉。
// 代价是 TOML 编码器不保留注释——备份那一份就是「我的注释去哪了」的唯一凭据，
// 界面必须把这条说清楚。
func (c Config) Save(p Paths) error {
	if err := p.Ensure(); err != nil {
		return err
	}
	var buffer bytes.Buffer
	if err := c.WriteTOML(&buffer); err != nil {
		return err
	}
	if err := p.backupConfig(); err != nil {
		return err
	}
	temp := p.Config() + ".tmp"
	if err := os.WriteFile(temp, buffer.Bytes(), 0o600); err != nil {
		return err
	}
	if err := os.Rename(temp, p.Config()); err != nil {
		_ = os.Remove(temp)
		return err
	}
	return nil
}

// backupConfig 把现存配置原样拷到 .bak；首次运行没有旧文件，不算失败。
func (p Paths) backupConfig() error {
	data, err := os.ReadFile(p.Config())
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	return os.WriteFile(p.ConfigBackup(), data, 0o600)
}

// AgentOverride 是界面能改的 Agent 兜底配置：自动探测不到 CLI 时用户手动指路，
// 给 CLI 注入登录凭据这类环境变量，以及这台机器实际要跑的模型与工具授权。
// 其余调用形态（args/prompt 等）仍归 config.toml。
type AgentOverride struct {
	ID             string   `json:"id"`
	Binary         string   `json:"binary"`
	Env            []string `json:"env"`
	Model          string   `json:"model"`
	PermissionMode string   `json:"permission_mode"`
}

// Panel 是界面能改的那部分配置。
//
// agent_paths 与 agents 里的高级字段（args、prompt_mode…）不在里面：
// 那是手写的调用形态，界面重新落盘时必须原样保留，不能因为表单里没这一栏就被清成空。
type Panel struct {
	ServerURL       string          `json:"server_url"`
	Transport       string          `json:"transport"`
	DeviceName      string          `json:"device_name"`
	MaxParallel     int             `json:"max_parallel"`
	TimeoutMinutes  int             `json:"timeout_minutes"`
	RequireApproval bool            `json:"require_approval"`
	WorkspaceRoot   string          `json:"workspace_root"`
	Workspaces      []Workspace     `json:"workspaces"`
	AgentOverrides  []AgentOverride `json:"agent_overrides"`
}

// BuiltinAgentIDs 是界面 Agent 兜底配置覆盖的内置 CLI；shell 是高级玩法，不进表单。
// 产品只内置 CodeBuddy，探测表（agent.builtins）与这份清单保持一致。
var BuiltinAgentIDs = []string{"codebuddy"}

// Panel 抽出界面能编辑的字段。
func (c Config) Panel() Panel {
	workspaces := make([]Workspace, 0, len(c.Workspaces))
	workspaces = append(workspaces, c.Workspaces...)
	overrides := make([]AgentOverride, 0, len(BuiltinAgentIDs))
	for _, id := range BuiltinAgentIDs {
		conf, ok := c.Agents[id]
		if !ok || (conf.Binary == "" && len(conf.Env) == 0 && conf.Model == "" && conf.PermissionMode == "") {
			continue
		}
		overrides = append(overrides, AgentOverride{
			ID: id, Binary: conf.Binary, Env: conf.Env,
			Model: conf.Model, PermissionMode: conf.PermissionMode,
		})
	}
	return Panel{
		ServerURL:       c.ServerURL,
		Transport:       c.Transport,
		DeviceName:      c.DeviceName,
		MaxParallel:     c.MaxParallel,
		TimeoutMinutes:  c.TimeoutMinutes,
		RequireApproval: c.RequireApproval,
		WorkspaceRoot:   c.WorkspaceRoot,
		Workspaces:      workspaces,
		AgentOverrides:  overrides,
	}
}

// Merge 把界面提交的表单并进当前配置：只有 Panel 覆盖得到的字段会变，
// 高级段落（agent_paths、agents 的调用形态字段）照原样带过去。
func (c Config) Merge(panel Panel) Config {
	merged := c
	merged.ServerURL = strings.TrimSpace(panel.ServerURL)
	merged.Transport = strings.TrimSpace(panel.Transport)
	merged.DeviceName = strings.TrimSpace(panel.DeviceName)
	merged.MaxParallel = panel.MaxParallel
	merged.TimeoutMinutes = panel.TimeoutMinutes
	merged.RequireApproval = panel.RequireApproval
	merged.WorkspaceRoot = strings.TrimSpace(panel.WorkspaceRoot)
	merged.Workspaces = normalizeWorkspaces(panel.Workspaces)
	merged.mergeAgentOverrides(panel.AgentOverrides)
	merged.normalize()
	return merged
}

// mergeAgentOverrides 只动 binary、env、model 与 permission_mode：没填的把这几项清掉
// （其余字段保留），整条都空且原本就没有高级配置的，把条目删干净。
func (c *Config) mergeAgentOverrides(overrides []AgentOverride) {
	byID := map[string]AgentOverride{}
	for _, override := range overrides {
		id := strings.TrimSpace(override.ID)
		if id != "" {
			byID[id] = override
		}
	}
	for _, id := range BuiltinAgentIDs {
		override, ok := byID[id]
		conf, existed := c.Agents[id]
		if !ok {
			continue
		}
		conf.Binary = strings.TrimSpace(override.Binary)
		conf.Env = normalizeEnv(override.Env)
		conf.Model = strings.TrimSpace(override.Model)
		conf.PermissionMode = strings.TrimSpace(override.PermissionMode)
		blank := conf.Binary == "" && len(conf.Env) == 0 && conf.Model == "" && conf.PermissionMode == ""
		if blank && !existed {
			continue
		}
		if blank && existed && isBareAgent(conf) {
			delete(c.Agents, id)
			continue
		}
		c.Agents[id] = conf
	}
}

// isBareAgent 判断条目除了 binary/env 之外还有没有用户手写的高级配置；
// 有就不能整条删，避免界面一次保存把 config.toml 里的手工调优抹掉。
func isBareAgent(conf Agent) bool {
	return len(conf.Args) == 0 && len(conf.PrefixArgs) == 0 &&
		conf.PromptMode == "" && conf.PromptTemplate == "" &&
		conf.FilePattern == "" && conf.DefaultWorkdir == "" &&
		conf.Enabled == nil && conf.RequireApproval == nil
}

// normalizeEnv 只收 KEY=VALUE 形式的行；写错的行静默丢弃而不是让整个保存失败。
func normalizeEnv(lines []string) []string {
	out := make([]string, 0, len(lines))
	for _, line := range lines {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") || !strings.Contains(line, "=") {
			continue
		}
		key := strings.TrimSpace(line[:strings.IndexByte(line, '=')])
		if key == "" {
			continue
		}
		out = append(out, line)
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

// normalizeWorkspaces 去掉空路径与重复目录：同一目录写两遍会让手机端出现两个一样的可选项。
func normalizeWorkspaces(items []Workspace) []Workspace {
	out := make([]Workspace, 0, len(items))
	for _, item := range items {
		path := strings.TrimSpace(item.Path)
		if path == "" {
			continue
		}
		if abs, err := filepath.Abs(path); err == nil {
			path = filepath.Clean(abs)
		}
		duplicate := false
		for _, existing := range out {
			if strings.EqualFold(filepath.Clean(existing.Path), path) {
				duplicate = true
				break
			}
		}
		if duplicate {
			continue
		}
		label := strings.TrimSpace(item.Label)
		if label == "" {
			label = filepath.Base(path)
		}
		out = append(out, Workspace{Path: path, Label: label, Writable: item.Writable})
	}
	return out
}

// WriteTOML 输出 TOML 文本；bridge config 用它打印生效配置，与落盘共用一份格式。
func (c Config) WriteTOML(w io.Writer) error {
	normalized := c
	normalized.normalize()
	return toml.NewEncoder(w).Encode(normalized)
}

// LoadDevice 读配对凭据；未配对返回 os.ErrNotExist 包装后的错误，调用方据此提示先 pair。
func (p Paths) LoadDevice() (Device, error) {
	data, err := os.ReadFile(p.Device())
	if err != nil {
		return Device{}, err
	}
	var device Device
	if err := json.Unmarshal(data, &device); err != nil {
		return Device{}, fmt.Errorf("解析 %s: %w", p.Device(), err)
	}
	if device.DeviceID == "" || device.Token == "" {
		return Device{}, fmt.Errorf("%s 缺少 device_id 或 token", p.Device())
	}
	device.StoredPath = p.Device()
	return device, nil
}

// SaveDevice 落盘令牌。0600 是硬要求：Windows 上 ACL 继承父目录，信风目录按 0700 建。
func SaveDevice(p Paths, device Device) error {
	if err := p.Ensure(); err != nil {
		return err
	}
	data, err := json.MarshalIndent(device, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(p.Device(), append(data, '\n'), 0o600)
}

// RemoveDevice 在收到吊销时清掉本地凭据，避免拿着失效令牌反复重连。
func (p Paths) RemoveDevice() error {
	err := os.Remove(p.Device())
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	return err
}

// WorkspaceFor 判断目标目录是否落在白名单里，返回命中的条目。
// 先解析符号链接再比前缀，否则软链接能把白名单绕过去。
func (c Config) WorkspaceFor(dir string) (Workspace, bool) {
	target, err := filepath.Abs(dir)
	if err != nil {
		return Workspace{}, false
	}
	if resolved, err := filepath.EvalSymlinks(target); err == nil {
		target = resolved
	}
	for _, workspace := range c.Workspaces {
		base, err := filepath.Abs(workspace.Path)
		if err != nil {
			continue
		}
		if resolved, err := filepath.EvalSymlinks(base); err == nil {
			base = resolved
		}
		if within(base, target) {
			found := workspace
			found.Path = base
			return found, true
		}
	}
	return Workspace{}, false
}

// InWorkspaceRoot 判断目录是否落在默认工作区根里。工作区根是信风自己的地盘，
// 里面的子目录天然放行——手机端没带目录的任务、以及用户在根里手动挑的目录都靠它。
func (c Config) InWorkspaceRoot(dir string) bool {
	root := strings.TrimSpace(c.WorkspaceRoot)
	if root == "" {
		return false
	}
	base, err := filepath.Abs(root)
	if err != nil {
		return false
	}
	target, err := filepath.Abs(dir)
	if err != nil {
		return false
	}
	return within(base, target)
}

// SanitizeName 把任务 ID 转成安全的目录名（导出给工作区子目录与 runs 共用）。
func SanitizeName(id string) string { return sanitize(id) }

func within(base, target string) bool {
	base = filepath.Clean(base)
	target = filepath.Clean(target)
	if base == target {
		return true
	}
	rel, err := filepath.Rel(base, target)
	if err != nil {
		return false
	}
	return rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator))
}
