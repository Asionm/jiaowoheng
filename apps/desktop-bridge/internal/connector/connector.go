package connector

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"path/filepath"
	"runtime"
	"strings"
	"sync/atomic"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/api"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
	"jiawoheng/desktop-bridge/internal/store"
)

// Version 是信风版本，上报进 devices.connector_version（云端上限 40 字符）。
const Version = "0.1.2"

// ErrRebindNeeded 表示设备令牌已失效，重连没有意义，必须重新配对。
var ErrRebindNeeded = errors.New("设备令牌无效或已被吊销，请重新配对")

// Connector 是常驻主循环：连云端、分发下行帧、排空上行队列。
type Connector struct {
	cfg        config.Config
	paths      config.Paths
	device     config.Device
	state      *store.State
	outbox     *store.Outbox
	discovery  *agent.Discovery
	registry   *agent.Registry
	policy     *Policy
	runner     *Runner
	client     *api.Client
	log        *slog.Logger
	base       context.Context
	discoverFn func(ctx context.Context, cfg config.Config, paths config.Paths) *agent.Discovery
	installFn  func(ctx context.Context, id string) (string, error)
	// online 只在 hello_ok 之后为真，会话结束就落下：托盘显示的是这条连接的事实，不是云端的状态。
	online atomic.Bool

	heartbeat time.Duration
	wsWait    time.Duration
	pollWait  time.Duration
}

// Options 传给 New。
type Options struct {
	Logger    *slog.Logger
	Discovery *agent.Discovery
	// DiscoverFunc 是「重新探测」用的发现函数：注入后 redetect 也走它，
	// 测试才能在不依赖本机真实 CLI 的前提下验证 resync/重探测语义。
	DiscoverFunc func(ctx context.Context, cfg config.Config, paths config.Paths) *agent.Discovery
	// InstallFunc 是「自动安装 CLI」用的安装函数：注入后测试不必真跑 npm。
	InstallFunc func(ctx context.Context, id string) (string, error)
}

// New 读出本地配置与凭据，探测 Agent，并把上行队列与游标接起来。
func New(ctx context.Context, paths config.Paths, opts Options) (*Connector, error) {
	logger := opts.Logger
	if logger == nil {
		logger = slog.Default()
	}
	cfg, err := paths.Load()
	if err != nil {
		return nil, err
	}
	device, err := paths.LoadDevice()
	if err != nil {
		return nil, fmt.Errorf("%w（先运行 bridge pair --code 配对）", err)
	}
	state, err := store.LoadState(paths.State())
	if err != nil {
		return nil, err
	}
	outbox, err := store.OpenOutbox(paths.Outbox(), state)
	if err != nil {
		return nil, err
	}
	discoverFn := opts.DiscoverFunc
	if discoverFn == nil {
		discoverFn = agent.Discover
	}
	installFn := opts.InstallFunc
	if installFn == nil {
		installFn = agent.InstallCLI
	}
	discovery := opts.Discovery
	if discovery == nil {
		discovery = discoverFn(ctx, cfg, paths)
	}
	policy := NewPolicy(cfg, paths)
	registry := discovery.Registry()
	runner := NewRunner(ctx, policy, registry, outbox, state, logger)
	client := api.New(mustBase(cfg), device.Token)
	// 图片产物单独直传：一帧 32 KB 装不下截图，这类字节本来也不属于帧协议。
	runner.uploadImage = client.UploadArtifact
	return &Connector{
		cfg:        cfg,
		paths:      paths,
		device:     device,
		state:      state,
		outbox:     outbox,
		discovery:  discovery,
		registry:   registry,
		policy:     policy,
		runner:     runner,
		client:     client,
		log:        logger,
		base:       ctx,
		discoverFn: discoverFn,
		installFn:  installFn,
		heartbeat:  30 * time.Second,
		wsWait:     protocol.SessionPollSeconds * time.Second,
		pollWait:   25 * time.Second,
	}, nil
}

func mustBase(cfg config.Config) string {
	base, err := cfg.APIBase()
	if err != nil {
		// New() 里 Load 已经校验过，这里只兜住直接构造 Config 的调用方。
		return strings.TrimRight(cfg.ServerURL, "/")
	}
	return base
}

// Agents 暴露探测结果给 CLI（status/agents）。
func (c *Connector) Agents() []agent.Manifest { return c.registry.Manifests() }

// Candidates 把探测候选全量报出来，含没探测到的内置 CLI——界面要据此决定
// 哪些 Agent 兜底表单默认展开，只看 registry 会漏掉"装都没装"的那些。
func (c *Connector) Candidates() []agent.Manifest {
	manifests := make([]agent.Manifest, 0, len(c.discovery.Candidates))
	for _, candidate := range c.discovery.Candidates {
		manifest := candidate.Manifest
		manifest.ID = candidate.ID
		manifest.Label = candidate.Label
		manifests = append(manifests, manifest)
	}
	return manifests
}

// Report 是给 CLI 看的能力清单说明，含不可用原因。
func (c *Connector) Report() []string { return c.discovery.Report() }

// CandidateReasons 报出每个候选的不可用原因（可用者为空）：界面据此解释
// "为什么这台机器还接不了单"，以及要不要摆「自动安装」按钮。
func (c *Connector) CandidateReasons() map[string]string {
	out := make(map[string]string, len(c.discovery.Candidates))
	for _, candidate := range c.discovery.Candidates {
		if candidate.Reason != "" {
			out[candidate.ID] = candidate.Reason
		}
	}
	return out
}

// redetect 重新探测一遍本机 Agent：装好 Codex 不必重启信风。
//
// 只换适配器表，不动正在跑的任务——老任务继续用启动时拿到的适配器。
func (c *Connector) redetect() {
	discovery := c.discoverFn(c.base, c.cfg, c.paths)
	c.discovery = discovery
	c.registry = discovery.Registry()
	if c.runner != nil {
		c.runner.SetRegistry(c.registry)
	}
	c.log.Info("能力已重新探测", "agents", strings.Join(agentIDs(c.registry), ","))
}

// Runner 暴露执行器给 CLI（approve/deny、状态查询）。
func (c *Connector) Runner() *Runner { return c.runner }

// ObserveUplink 把落盘后的上行帧扇出给本机界面。
//
// 界面看的是同一条事件流，不是第二套"大概是这么多"的计数；回调必须非阻塞，
// 传 nil 取消订阅。
func (c *Connector) ObserveUplink(hook func(*protocol.Frame)) { c.outbox.Observe(hook) }

// Config 给本机界面读生效配置（只读，改配置走 config.toml）。
func (c *Connector) Config() config.Config { return c.cfg }

// helloPayload 是握手内容：能力清单 + 本机策略快照 + 活跃任务。
//
// 活跃任务带上让云端续租，这样重连过程中在跑的任务不会被误判过期。
func (c *Connector) helloPayload() map[string]any {
	return map[string]any{
		"device_name":       c.cfg.DeviceName,
		"platform":          platformName(),
		"connector_version": Version,
		"agents":            c.apiAgents(),
		"policy":            c.localPolicy(),
		"active_tasks":      c.activeTasks(),
	}
}

// activeTasks 是"本机还认"的任务集合：正在跑的、本地排队的、以及上次退出时没跑完的。
// 云端据此续租，重连时不会把还在执行的任务判成过期。
func (c *Connector) activeTasks() []string {
	tasks := append([]string{}, c.runnerRunning()...)
	tasks = append(tasks, c.state.Active()...)
	if c.runner != nil {
		tasks = append(tasks, c.runner.QueuedIDs()...)
	}
	return dedupe(tasks)
}

func (c *Connector) runnerRunning() []string {
	if c.runner == nil {
		return nil
	}
	return c.runner.Running()
}

// localPolicy 是本机策略快照，上行只用于展示。
func (c *Connector) localPolicy() map[string]any { return LocalPolicy(c.cfg) }

// LocalPolicy 上报的是本机策略的只读快照，云端据此展示与预检，不代表授权；
// 真正生效的判定在 Policy.Check，云端改不动这里的任何一项。
func LocalPolicy(cfg config.Config) map[string]any {
	workspaces := make([]map[string]any, 0, len(cfg.Workspaces))
	for _, workspace := range cfg.Workspaces {
		workspaces = append(workspaces, map[string]any{
			"path": ReportDir(workspace.Path), "label": workspace.Label, "writable": workspace.Writable,
		})
	}
	return map[string]any{
		"max_parallel":     cfg.MaxParallel,
		"timeout_minutes":  cfg.TimeoutMinutes,
		"require_approval": cfg.RequireApproval,
		"transport":        cfg.Transport,
		"workspaces":       workspaces,
	}
}

// ReportDir 把本机目录转成手机端与桌面界面能原样回填的形状。
//
// 白名单目录是用户主动开放给远程指派的，路径本身要能用在 task.new 的 workdir 上；
// 打成 ~ 会让云端预检永远判越界，仓库正文与环境变量仍然留在这台机器上。
func ReportDir(value string) string {
	if value == "" {
		return ""
	}
	return filepath.ToSlash(value)
}

func platformName() string {
	return fmt.Sprintf("%s/%s", runtime.GOOS, runtime.GOARCH)
}

// Run 是常驻循环：断线指数退避重连，直到上下文取消或令牌失效。
func (c *Connector) Run(ctx context.Context) error {
	c.base = ctx
	// 打的是真正要连的地址：device.json 里那份是配对当时记的，换过云端后它会和实际不一致。
	c.log.Info("信风启动",
		"server", mustBase(c.cfg), "device", c.cfg.DeviceName,
		"transport", c.cfg.Transport, "agents", strings.Join(agentIDs(c.registry), ","))
	backoff := time.Second
	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		started := time.Now()
		err := c.serve(ctx)
		// 会话一结束就不再是在线状态；托盘不能拿"上次连过"糊弄成"还连着"。
		c.online.Store(false)
		switch {
		case errors.Is(err, ErrRebindNeeded):
			return err
		case errors.Is(err, context.Canceled):
			c.runner.Stop()
			return nil
		case err != nil:
			c.log.Warn("会话结束，准备重连", "error", err, "backoff", backoff.String())
		default:
			c.log.Info("会话正常结束")
		}
		if time.Since(started) > time.Minute {
			backoff = time.Second
		}
		sleep := jitter(backoff)
		select {
		case <-ctx.Done():
			c.runner.Stop()
			return ctx.Err()
		case <-time.After(sleep):
		}
		backoff = minDuration(backoff*2, 60*time.Second)
	}
}

func agentIDs(registry *agent.Registry) []string {
	out := make([]string, 0, len(registry.Manifests()))
	for _, manifest := range registry.Manifests() {
		out = append(out, manifest.ID)
	}
	return out
}

// serve 建立一次会话。WebSocket 失败时按配置降级到 HTTP 绑定，弱网也能把事件送完。
func (c *Connector) serve(ctx context.Context) error {
	if c.cfg.Transport == config.TransportHTTP {
		return c.serveHTTP(ctx)
	}
	err := c.serveWS(ctx)
	if err == nil || errors.Is(err, context.Canceled) || errors.Is(err, ErrRebindNeeded) {
		return err
	}
	c.log.Warn("WebSocket 不可用，改用 HTTP 长轮询", "error", err)
	httpErr := c.serveHTTP(ctx)
	if httpErr != nil {
		return fmt.Errorf("%w（HTTP 回退也失败: %v）", err, httpErr)
	}
	return nil
}

// serveWS 建一条 WebSocket 会话，收发与心跳各跑一条路径。
func (c *Connector) serveWS(ctx context.Context) error {
	connection, err := api.DialWS(ctx, mustBase(c.cfg), c.device.Token)
	if err != nil {
		return err
	}
	defer connection.Close()

	sessionCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	send := make(chan *protocol.Frame, 64)
	go func() {
		hello := protocol.Control(protocol.TypeHello, "hello:"+protocol.NewID(), c.helloPayload())
		if err := connection.Send(hello); err != nil {
			c.log.Warn("发送 hello 失败", "error", err)
			cancel()
		}
	}()
	go c.keepUp(sessionCtx, connection, send)

	// 握手必须等 hello.ok：没拿到确认就接单，等于在云端还没认这条连接时就开始执行。
	if err := waitHelloOk(connection, sessionCtx, c, cancel); err != nil {
		return err
	}
	for {
		frames, err := connection.Receive(sessionCtx)
		if err != nil {
			if sessionCtx.Err() != nil {
				return sessionCtx.Err()
			}
			return err
		}
		for _, frame := range frames {
			if err := c.handleFrame(frame, func(reply *protocol.Frame) error {
				select {
				case send <- reply:
					return nil
				case <-sessionCtx.Done():
					return sessionCtx.Err()
				}
			}); err != nil {
				return err
			}
		}
	}
}

func waitHelloOk(connection *api.WS, ctx context.Context, c *Connector, cancel context.CancelFunc) error {
	deadline := time.NewTimer(15 * time.Second)
	defer deadline.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline.C:
			// 没握手就不要开始收发：立刻撤掉会话上下文，让写循环与读协程一起退出。
			cancel()
			return errors.New("握手超时：未收到 hello.ok")
		default:
		}
		frames, err := connection.Receive(ctx)
		if err != nil {
			return err
		}
		for _, frame := range frames {
			if frame.Type == protocol.TypeHelloOK {
				c.observeHelloOK(frame)
				go c.drainLoop(ctx, func(batch []*protocol.Frame) error {
					return connection.SendBatch(batch)
				})
				return nil
			}
			// 服务端可能把补发帧排在 hello.ok 之后立即下发，这里照常处理，不丢。
			if err := c.handleFrame(frame, func(reply *protocol.Frame) error {
				return connection.Send(reply)
			}); err != nil {
				return err
			}
		}
	}
}

// keepUp 周期性 ping，让服务端与中间代理都知道这条连接还活着。
func (c *Connector) keepUp(ctx context.Context, connection *api.WS, send <-chan *protocol.Frame) {
	ticker := time.NewTicker(c.heartbeat)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case frame := <-send:
			if err := connection.Send(frame); err != nil {
				c.log.Warn("下行应答发送失败", "error", err)
				return
			}
		case <-ticker.C:
			ping := protocol.Control(protocol.TypePing, "ping:"+protocol.NewID(), nil)
			if err := connection.Send(ping); err != nil {
				c.log.Warn("心跳发送失败，交给重连处理", "error", err)
				return
			}
		}
	}
}

// drainLoop 把本地队列里的帧成批发出去。
//
// 服务端按 (task_id, seq) 幂等，重发只会被判 duplicate，所以这里不需要下行游标。
func (c *Connector) drainLoop(ctx context.Context, push func([]*protocol.Frame) error) {
	stuck := 0
	for {
		pending, _ := c.outbox.Pending(protocol.MaxFramesPerBatch)
		if len(pending) > 0 {
			if err := push(pending); err != nil {
				if ctx.Err() != nil {
					return
				}
				c.log.Warn("上行失败，事件留在本地队列", "error", err, "pending", len(pending))
			}
		}
		interval := c.wsWait
		if len(pending) == 0 {
			interval = 2 * time.Second
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(interval):
		}
		if len(pending) > 0 && c.outboxLen() >= len(pending) {
			stuck++
		} else {
			stuck = 0
		}
		if stuck >= 30 {
			// 连续 60 秒队列不动：要么服务端整批拒绝，要么这台设备已不被认。
			// 丢掉队头一帧并记日志，比让一个坏帧永久堵住后面的事件强。
			dropped, kept, err := c.outbox.DropHead()
			if err != nil {
				c.log.Error("丢弃卡住的队头帧失败", "error", err)
			} else if dropped != nil {
				c.log.Error("上行队列卡住，丢弃队头帧以免继续堵塞",
					"type", dropped.Type, "task_id", dropped.TaskID, "kept", kept)
			}
			stuck = 0
		}
	}
}

func (c *Connector) outboxLen() int { return c.outbox.Len() }

// serveHTTP 是弱网/受限网络下的回退绑定：同一套帧，用长轮询与批量 POST 承载。
func (c *Connector) serveHTTP(ctx context.Context) error {
	result, err := c.client.Hello(ctx, c.helloRequest())
	if err != nil {
		if unauthorized(err) {
			return ErrRebindNeeded
		}
		return err
	}
	c.state.TouchConnected(result.ServerTime)
	c.applyPolicy(result.Policy)
	if err := c.handleFrames(result.Frames, func(reply *protocol.Frame) error {
		// HTTP 绑定没有单帧应答通道：ping 由本地忽略，控制帧在下一次 push 时顺带带走。
		if reply.Type == protocol.TypeAgentsSync {
			return c.client.SyncAgents(ctx, c.apiAgents(), c.localPolicy())
		}
		return nil
	}); err != nil {
		return err
	}
	lastBeat := time.Now()
	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if err := c.pushOnce(ctx); err != nil {
			if unauthorized(err) {
				return ErrRebindNeeded
			}
			c.log.Warn("上行失败", "error", err)
		}
		wait := c.pollWait
		if time.Since(lastBeat) >= c.heartbeat {
			beat, err := c.client.Heartbeat(ctx, c.helloRequest().ActiveTasks)
			if err != nil {
				if unauthorized(err) {
					return ErrRebindNeeded
				}
				return err
			}
			lastBeat = time.Now()
			c.applyPolicy(beat.Policy)
			if err := c.handleFrames(beat.Frames, c.httpReplier(ctx)); err != nil {
				if fatal(err) {
					return err
				}
			}
			continue
		}
		polled, err := c.client.Poll(ctx, wait)
		if err != nil {
			if unauthorized(err) {
				return ErrRebindNeeded
			}
			return err
		}
		if err := c.handleFrames(polled.Frames, c.httpReplier(ctx)); err != nil {
			if fatal(err) {
				return err
			}
		}
	}
}

func (c *Connector) httpReplier(ctx context.Context) func(*protocol.Frame) error {
	return func(reply *protocol.Frame) error {
		switch reply.Type {
		case protocol.TypeAgentsSync:
			return c.client.SyncAgents(ctx, c.apiAgents(), c.localPolicy())
		default:
			// pong 在 HTTP 绑定下由 heartbeat 隐含表达，租约已经续了，不额外造请求。
			return nil
		}
	}
}

// pushOnce 排空本地队列；服务端水位决定哪些帧可以删。
func (c *Connector) pushOnce(ctx context.Context) error {
	batch, _ := c.outbox.Pending(protocol.MaxFramesPerBatch)
	if len(batch) == 0 {
		return nil
	}
	result, err := c.client.Push(ctx, batch)
	if err != nil {
		var apiErr *api.Error
		if errors.As(err, &apiErr) && apiErr.Status >= 400 && apiErr.Status < 500 && apiErr.Status != 408 && apiErr.Status != 429 {
			// 4xx 说明这批帧服务端不会收，重试只会一直堵队头。
			dropped, _, dropErr := c.outbox.DropHead()
			if dropErr != nil {
				c.log.Error("丢弃被拒绝的队头帧失败", "error", dropErr)
			} else if dropped != nil {
				c.log.Error("服务端拒绝这批上行帧，已丢弃队头", "code", apiErr.Code,
					"type", dropped.Type, "task_id", dropped.TaskID)
			}
			return err
		}
		return err
	}
	watermark := result.SeqWatermark()
	dropped, err := c.outbox.Truncate(watermark)
	if err != nil {
		return err
	}
	for _, frameResult := range result.Results {
		if !frameResult.OK && frameResult.Error != "" {
			c.log.Warn("服务端未接受该帧", "type", frameResult.Type, "error", frameResult.Error,
				"task_id", frameResult.TaskID, "seq", frameResult.Seq)
		}
	}
	c.log.Debug("上行批次完成", "accepted", result.Accepted, "duplicates", result.Duplicates, "dropped", dropped)
	return nil
}

func (c *Connector) helloRequest() api.Hello {
	return api.Hello{
		DeviceName:       c.cfg.DeviceName,
		Platform:         platformName(),
		ConnectorVersion: Version,
		Agents:           c.apiAgents(),
		Policy:           c.localPolicy(),
		ActiveTasks:      c.activeTasks(),
	}
}

func (c *Connector) apiAgents() []api.Agent { return AgentPayload(c.registry) }

// AgentPayload 把探测结果转成上行能力清单；默认目录给的是手机能直接回填的真实路径。
func AgentPayload(registry *agent.Registry) []api.Agent {
	manifests := registry.Manifests()
	agents := make([]api.Agent, 0, len(manifests))
	for _, manifest := range manifests {
		agents = append(agents, api.Agent{
			ID: manifest.ID, Label: manifest.Label, Available: manifest.Available,
			Version: manifest.Version, Capabilities: manifest.Capabilities,
			Models: manifest.Models, DefaultDir: ReportDir(manifest.DefaultWorkdir),
		})
	}
	return agents
}

// observeHelloOK 记下服务端策略：心跳与租约以云端为准，本地配置只能更严不能更松。
func (c *Connector) observeHelloOK(frame *protocol.Frame) {
	c.online.Store(true)
	c.state.TouchConnected(textOf(frame.Payload["server_time"]))
	c.applyPolicy(asMap(frame.Payload["policy"]))
	c.log.Info("握手完成",
		"device_id", textOf(frame.Payload["device_id"]),
		"protocol", textOf(frame.Payload["protocol_version"]),
		"heartbeat", c.heartbeat.String())
}

func (c *Connector) applyPolicy(policy map[string]any) {
	if value, ok := policy["heartbeat_seconds"]; ok {
		if seconds := int64Of(value); seconds > 0 {
			c.heartbeat = clampDuration(time.Duration(seconds) * time.Second)
		}
	}
}

func clampDuration(value time.Duration) time.Duration {
	if value < 5*time.Second {
		return 5 * time.Second
	}
	if value > 5*time.Minute {
		return 5 * time.Minute
	}
	return value
}
