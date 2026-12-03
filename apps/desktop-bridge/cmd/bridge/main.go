// Command bridge 是信风的命令行入口。
//
// 设计取舍：一个二进制、界面只有系统托盘、凭据只落本机。手机上能做的只有"派活"和"看进度"，
// 能不能跑、跑在哪、要不要确认，全部由这台机器的 config.toml 和它自己的闸门决定。
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/api"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/redact"
	"jiawoheng/desktop-bridge/internal/store"
)

const usageText = `交我衡 · 信风 ` + connector.Version + `

用法：bridge <命令> [参数]

  pair      用配对码把这台机器绑到手机上的交我衡（界面登录是主路径，pair 给脚本用）
  run       常驻运行：接单、跑 Agent、把进度写回云端
  tray      常驻运行 + 系统托盘：在线状态、等确认的任务、取消、日志入口都在菜单里
  ui        常驻运行 + 本机控制口：给桌面界面提供状态、审批、配置与日志（stdout 首行是握手 JSON）
  status    看本机配对、配置、待发行列与最近一次连接
  agents    看本机探测到的 Agent 能力清单
  doctor    自检：目录、白名单、云端可达、凭据、待发行列
  approve   桌面确认一个等待审批的任务
  deny      桌面拒绝一个等待审批的任务
  unpair    解除本机配对（清掉设备令牌）
  config    打印生效配置；--write 写出一份可编辑的起点

公共参数：--home 数据目录、--verbose 详细日志。
配置文件是 <home>/config.toml，设备令牌是 <home>/device.json（0600，不进日志）。`

type stringList []string

func (s *stringList) String() string { return strings.Join(*s, ",") }
func (s *stringList) Set(value string) error {
	*s = append(*s, value)
	return nil
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := dispatch(ctx, os.Args[1:]); err != nil && !errors.Is(err, errUsage) {
		fmt.Fprintln(os.Stderr, "错误:", err)
		os.Exit(1)
	}
}

func dispatch(ctx context.Context, args []string) error {
	if len(args) == 0 {
		fmt.Println(usageText)
		return nil
	}
	command, rest := args[0], args[1:]
	switch command {
	case "pair":
		return cmdPair(ctx, rest)
	case "run":
		return cmdRun(ctx, rest)
	case "tray":
		return cmdTray(ctx, rest)
	case "ui":
		return cmdUI(ctx, rest)
	case "status":
		return cmdStatus(rest)
	case "agents":
		return cmdAgents(ctx, rest)
	case "doctor":
		return cmdDoctor(ctx, rest)
	case "approve":
		return cmdDecide(rest, true)
	case "deny":
		return cmdDecide(rest, false)
	case "unpair":
		return cmdUnpair(rest)
	case "config":
		return cmdConfig(rest)
	case "version":
		fmt.Println(connector.Version)
		return nil
	case "help", "-h", "--help":
		fmt.Println(usageText)
		return nil
	default:
		return fmt.Errorf("未知命令 %q（bridge help 看用法）", command)
	}
}

// newFlagSet 给每个子命令挂上公共参数，但先不解析：
// 各命令自己的 flag 必须注册完再 Parse，否则 bridge pair --code 会被当成未定义参数直接退出。
// errUsage 表示用户只是看了某个子命令的帮助，不该按失败退出。
var errUsage = errors.New("已输出用法")

func newFlagSet(name string) *flag.FlagSet {
	fs := flag.NewFlagSet(name, flag.ContinueOnError)
	fs.SetOutput(os.Stderr)
	fs.String("home", "", "数据目录，默认 "+defaultHomeHint())
	fs.Bool("verbose", false, "输出 debug 级日志")
	return fs
}

func parseFlags(fs *flag.FlagSet, args []string) error {
	if err := fs.Parse(orderFlags(fs, args)); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return errUsage
		}
		return fmt.Errorf("%s：%v（bridge help 看用法）", fs.Name(), err)
	}
	return nil
}

// orderFlags 把选项挪到位置参数之前：Go 的 flag 一碰到位置参数就停止解析，
// 而"bridge deny <任务号> --reason 文本"才是桌面上顺手的手势。
func orderFlags(fs *flag.FlagSet, args []string) []string {
	options := make([]string, 0, len(args))
	operands := make([]string, 0, len(args))
	for i := 0; i < len(args); i++ {
		arg := args[i]
		if !isOption(arg) {
			operands = append(operands, arg)
			continue
		}
		options = append(options, arg)
		if takesValue(fs, arg) && i+1 < len(args) {
			i++
			options = append(options, args[i])
		}
	}
	return append(options, operands...)
}

func isOption(arg string) bool {
	return len(arg) > 1 && strings.HasPrefix(arg, "-") && arg != "--"
}

// takesValue 只对已注册的布尔开关免掉下一个参数；没注册的按带值处理，
// 让 fs.Parse 自己报"flag provided but not defined"，不在这儿猜。
func takesValue(fs *flag.FlagSet, arg string) bool {
	if strings.Contains(arg, "=") {
		return false
	}
	registered := fs.Lookup(strings.TrimLeft(arg, "-"))
	if registered == nil {
		return true
	}
	boolean, ok := registered.Value.(interface{ IsBoolFlag() bool })
	return !ok || !boolean.IsBoolFlag()
}

func flagHome(fs *flag.FlagSet) string { return fs.Lookup("home").Value.String() }

func flagVerbose(fs *flag.FlagSet) bool {
	verbose, _ := strconv.ParseBool(fs.Lookup("verbose").Value.String())
	return verbose
}

func defaultHomeHint() string {
	paths, err := config.Home()
	if err != nil {
		return "$APPDATA/" + config.AppName
	}
	return paths.Home
}

func pathsFrom(home string) (config.Paths, error) {
	if strings.TrimSpace(home) != "" {
		abs, err := filepath.Abs(strings.TrimSpace(home))
		if err != nil {
			return config.Paths{}, err
		}
		if err := os.Setenv(config.EnvHome, abs); err != nil {
			return config.Paths{}, err
		}
	}
	paths, err := config.Home()
	if err != nil {
		return config.Paths{}, err
	}
	return paths, paths.Ensure()
}

// newLogger 同时写控制台与 <home>/logs/bridge.log。
//
// 落盘前先过一遍 redact：Agent 打印的一句"我的 token 是 …"不该在日志文件里留原样。
func newLogger(paths config.Paths, verbose bool) (*slog.Logger, io.Closer, error) {
	level := slog.LevelInfo
	if verbose {
		level = slog.LevelDebug
	}
	options := &slog.HandlerOptions{Level: level}
	console := slog.NewTextHandler(os.Stderr, options)
	file, err := os.OpenFile(paths.Logs(), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		// 日志文件写不了不该让信风起不来，退化成只打控制台。
		return slog.New(console), noopCloser{}, nil
	}
	return slog.New(slog.NewTextHandler(redactWriter{io.MultiWriter(os.Stderr, file)}, options)), file, nil
}

type redactWriter struct{ w io.Writer }

// Write 掩码后的字节数可能少于 len(p)，这里仍返回 len(p)：
// slog 只看错误、不依赖返回值对齐，而日志绝不能因写失败把主流程带崩。
func (r redactWriter) Write(p []byte) (int, error) {
	_, err := r.w.Write([]byte(redact.Text(string(p))))
	return len(p), err
}

type noopCloser struct{}

func (noopCloser) Close() error { return nil }

func cmdPair(ctx context.Context, args []string) error {
	fs := newFlagSet("pair")
	code := fs.String("code", "", "一次性配对码（必填；用已登录会话调 POST /bridge/pair-codes 生成）")
	server := fs.String("server", "", "云端地址，例如 http://127.0.0.1:8000/api/v1")
	name := fs.String("name", "", "设备名，默认用主机名")
	transport := fs.String("transport", "", "websocket 或 http，默认 websocket")
	var workspaces stringList
	fs.Var(&workspaces, "workspace", "允许 Agent 读写的目录，可重复给")
	writeConfig := fs.Bool("write-config", true, "把本次参数写进 config.toml")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	verbose := flagVerbose(fs)
	if fs.NArg() > 0 {
		return fmt.Errorf("pair 不接受位置参数，配对码请用 --code")
	}
	if strings.TrimSpace(*code) == "" {
		return errors.New("缺少 --code：桌面界面的账号密码登录不需要它；脚本要用配对码，先用已登录会话 POST /bridge/pair-codes 生成")
	}

	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	cfg, err := paths.Load()
	if err != nil {
		return err
	}
	if strings.TrimSpace(*server) != "" {
		cfg.ServerURL = strings.TrimSpace(*server)
	}
	if strings.TrimSpace(*name) != "" {
		cfg.DeviceName = strings.TrimSpace(*name)
	}
	if strings.TrimSpace(*transport) != "" {
		cfg.Transport = strings.TrimSpace(*transport)
	}
	for _, workspace := range workspaces {
		abs, err := filepath.Abs(strings.TrimSpace(workspace))
		if err != nil {
			return fmt.Errorf("工作目录 %q 无法解析: %w", workspace, err)
		}
		if hasWorkspace(cfg.Workspaces, abs) {
			continue
		}
		cfg.Workspaces = append(cfg.Workspaces, config.Workspace{
			Path: abs, Label: filepath.Base(abs), Writable: true,
		})
	}
	if err := cfg.Validate(); err != nil {
		return err
	}

	logger, closer, err := newLogger(paths, verbose)
	if err != nil {
		return err
	}
	defer closer.Close()

	base, err := cfg.APIBase()
	if err != nil {
		return err
	}
	discovery := agent.Discover(ctx, cfg, paths)
	client := api.New(base, "")
	response, err := client.Pair(ctx, api.PairRequest{
		Code:             strings.TrimSpace(*code),
		DeviceName:       cfg.DeviceName,
		Platform:         platform(),
		ConnectorVersion: connector.Version,
		Agents:           connector.AgentPayload(discovery.Registry()),
		Policy:           connector.LocalPolicy(cfg),
	})
	if err != nil {
		if errors.Is(err, context.Canceled) {
			return err
		}
		return fmt.Errorf("配对失败：%w（配对码 10 分钟有效、只能用 5 次，过期请重新生成）", err)
	}
	if err := config.SaveDevice(paths, config.Device{
		DeviceID:  response.DeviceID,
		Token:     response.Token,
		ServerURL: base,
		PairedAt:  time.Now().UTC().Format(time.RFC3339),
	}); err != nil {
		return fmt.Errorf("配对成功但令牌落盘失败: %w", err)
	}
	if *writeConfig {
		if err := cfg.Save(paths); err != nil {
			return fmt.Errorf("配对成功但配置落盘失败: %w", err)
		}
	}

	fmt.Println("配对成功")
	logger.Info("配对成功", "device_id", response.DeviceID, "server", base,
		"agents", len(connector.AgentPayload(discovery.Registry())))
	fmt.Println("  设备 ID :", response.DeviceID)
	fmt.Println("  云端    :", base)
	fmt.Println("  设备名  :", cfg.DeviceName)
	fmt.Println("  数据目录:", paths.Home)
	fmt.Println("  令牌    : 已写入 device.json，不再回显")
	if report := discovery.Report(); len(report) > 0 {
		fmt.Println("本机 Agent：")
		for _, line := range report {
			fmt.Println("  -", line)
		}
	}
	fmt.Println("下一步：bridge run（前台运行）；建议先 bridge doctor")
	return nil
}

func cmdRun(ctx context.Context, args []string) error {
	fs := newFlagSet("run")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return fmt.Errorf("run 不接受位置参数")
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	logger, closer, err := newLogger(paths, flagVerbose(fs))
	if err != nil {
		return err
	}
	defer closer.Close()

	instance, err := connector.New(ctx, paths, connector.Options{Logger: logger})
	if err != nil {
		return err
	}
	err = instance.Run(ctx)
	switch {
	case errors.Is(err, connector.ErrRebindNeeded):
		logger.Error("本机已不再被云端信任，需要重新配对")
		return err
	case errors.Is(err, context.Canceled):
		logger.Info("已按要求退出")
		return nil
	case err != nil:
		return err
	}
	return nil
}

func cmdStatus(args []string) error {
	fs := newFlagSet("status")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	cfg, err := paths.Load()
	if err != nil {
		return err
	}
	fmt.Println("数据目录 :", paths.Home)
	fmt.Println("配置文件 :", paths.Config())
	if _, err := os.Stat(paths.Config()); errors.Is(err, os.ErrNotExist) {
		fmt.Println("           （尚未写出，正在用默认值；bridge config --write 可生成）")
	}
	fmt.Println("云端地址 :", cfg.ServerURL)
	fmt.Println("绑定方式 :", cfg.Transport)
	fmt.Println("设备名   :", cfg.DeviceName)
	fmt.Println("并发上限 :", cfg.MaxParallel)
	fmt.Println("单任务超时:", cfg.TimeoutMinutes, "分钟")
	fmt.Println("需要桌面确认:", boolText(cfg.RequireApproval))
	if len(cfg.Workspaces) == 0 {
		fmt.Println("目录白名单: （空）任务只能落在 <home>/runs/<task_id>/work")
	} else {
		fmt.Println("目录白名单:")
		for _, workspace := range cfg.Workspaces {
			fmt.Printf("  - %s [%s]\n", workspace.Path, modeText(workspace.Writable))
		}
	}

	device, err := paths.LoadDevice()
	if errors.Is(err, os.ErrNotExist) {
		fmt.Println("配对状态 : 未配对（bridge pair --code …）")
		return nil
	}
	if err != nil {
		return err
	}
	fmt.Println("配对状态 : 已配对")
	fmt.Println("设备 ID  :", device.DeviceID)
	fmt.Println("配对时间 :", device.PairedAt)

	state, err := store.LoadState(paths.State())
	if err != nil {
		fmt.Println("游标文件 : 读取失败，待发行列这一项看不成:", err)
		return nil
	}
	fmt.Println("最近连接:", fallback(state.LastConnected, "（还没连上过）"))
	fmt.Println("本机活跃任务:", len(state.Active()))
	outbox, err := store.OpenOutbox(paths.Outbox(), state)
	if err != nil {
		return err
	}
	fmt.Println("待上行事件:", outbox.Len())

	fmt.Println("本机 Agent:")
	for _, line := range agent.Discover(context.Background(), cfg, paths).Report() {
		fmt.Println("  -", line)
	}
	return nil
}

func cmdAgents(ctx context.Context, args []string) error {
	fs := newFlagSet("agents")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	cfg, err := paths.Load()
	if err != nil {
		return err
	}
	for _, line := range agent.Discover(ctx, cfg, paths).Report() {
		fmt.Println("-", line)
	}
	return nil
}

func cmdConfig(args []string) error {
	fs := newFlagSet("config")
	write := fs.Bool("write", false, "写出/覆盖 config.toml")
	force := fs.Bool("force", false, "配合 --write：覆盖已有文件")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return fmt.Errorf("config 不接受位置参数")
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	cfg, err := paths.Load()
	if err != nil {
		return err
	}
	if !*write {
		fmt.Println("生效配置（文件缺失时即默认值），路径：", paths.Config())
		return printConfig(cfg)
	}
	if _, err := os.Stat(paths.Config()); err == nil && !*force {
		return errors.New("config.toml 已存在；确认要覆盖请加 --force")
	}
	if err := cfg.Save(paths); err != nil {
		return err
	}
	fmt.Println("已写出", paths.Config())
	return nil
}

func printConfig(cfg config.Config) error {
	return cfg.WriteTOML(os.Stdout)
}

func cmdDecide(args []string, approved bool) error {
	fs := newFlagSet(decideName(approved))
	reason := fs.String("reason", "", "给手机端看的一句话理由")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() != 1 {
		return errors.New("用法：bridge " + decideName(approved) + " <task_id> [--reason 文本]")
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	cfg, err := paths.Load()
	if err != nil {
		return err
	}
	taskID := strings.TrimSpace(fs.Arg(0))
	policy := connector.NewPolicy(cfg, paths)
	if decided, ok := policy.ReadSentinel(taskID); ok {
		fmt.Printf("任务 %s 桌面已%s，无需重复操作\n", short(taskID), decideText(decided))
		return nil
	}
	if err := policy.WriteSentinel(taskID, approved, *reason); err != nil {
		return err
	}
	fmt.Printf("已在桌面%s任务 %s\n", decideText(approved), short(taskID))
	fmt.Println("写入：", policy.Sentinel(taskID, approved))
	if !approved {
		fmt.Println("任务会以「桌面已拒绝」结束；不改配置的话，下一次指派同一目录仍会再问一次。")
	}
	return nil
}

func cmdUnpair(args []string) error {
	fs := newFlagSet("unpair")
	clearQueue := fs.Bool("clear-outbox", true, "同时丢掉本机还没送上去的事件")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return fmt.Errorf("unpair 不接受位置参数")
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	if err := paths.RemoveDevice(); err != nil {
		return err
	}
	fmt.Println("已删除设备凭据：", paths.Device())
	if *clearQueue {
		state, err := store.LoadState(paths.State())
		if err != nil {
			return err
		}
		outbox, err := store.OpenOutbox(paths.Outbox(), state)
		if err != nil {
			return err
		}
		if err := outbox.Clear(); err != nil {
			return err
		}
		fmt.Println("已清空上行队列：", paths.Outbox())
	}
	fmt.Println("手机上删除这台设备后，重新用 bridge pair --code 配对即可。")
	return nil
}

func decideName(approved bool) string {
	if approved {
		return "approve"
	}
	return "deny"
}

func decideText(approved bool) string {
	if approved {
		return "批准"
	}
	return "拒绝"
}

func platform() string { return fmt.Sprintf("%s/%s", runtime.GOOS, runtime.GOARCH) }

// hasWorkspace 判断目录是否已在白名单里：重复 pair 不该把同一个目录写两遍，
// 那会让手机端看到两条一样的可选目录。
func hasWorkspace(existing []config.Workspace, dir string) bool {
	want := filepath.Clean(dir)
	for _, workspace := range existing {
		if strings.EqualFold(filepath.Clean(workspace.Path), want) {
			return true
		}
	}
	return false
}

func boolText(value bool) string {
	if value {
		return "是"
	}
	return "否"
}

func modeText(writable bool) string {
	if writable {
		return "可写"
	}
	return "只读"
}

func fallback(value, empty string) string {
	if strings.TrimSpace(value) == "" {
		return empty
	}
	return value
}

func short(id string) string {
	if len(id) <= 8 {
		return id
	}
	return id[:8]
}
