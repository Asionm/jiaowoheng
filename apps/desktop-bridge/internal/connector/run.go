package connector

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/protocol"
	"jiawoheng/desktop-bridge/internal/redact"
	"jiawoheng/desktop-bridge/internal/store"
)

// inlineArtifactLimit 是产物内联正文的上限：单帧 32 KB，扣掉信封与转义留出余量。
// 更大的产物只在本地留全文，上云的是摘要与 sha256（走 media 是 P3）。
const inlineArtifactLimit = 16 * 1024

// Runner 负责接单、排队、审批、执行与上报。
type Runner struct {
	policy   *Policy
	registry *agent.Registry
	outbox   *store.Outbox
	state    *store.State
	log      *slog.Logger
	// uploadImage 由连接器接上云端客户端；没接上就不回显图片，其余流程不受影响。
	uploadImage imageUploader

	base    context.Context
	mu      sync.Mutex
	running map[string]*activeRun
	queue   []queuedTask
	// timeout 覆盖配置里的分钟级上限：超时与取消要分开上报，测试得有一块等得起的表。
	timeout time.Duration
}

type queuedTask struct {
	spec     protocol.TaskSpec
	decision Decision
}

type activeRun struct {
	spec     protocol.TaskSpec
	decision Decision
	// cancel 在登记时创建、之后不再改写，取消路径可以安全读取。
	cancel context.CancelFunc

	mu sync.Mutex
	// session 与 awaiting 都受 activeRun 自己的锁保护；取这两个字段时不要反过来去拿 Runner.mu，
	// 否则 Tasks() 持着 Runner.mu 读 awaiting 就会和取消路径互相等。
	session   agent.Session
	awaiting  bool
	startedAt time.Time
}

func (r *activeRun) setSession(session agent.Session) {
	r.mu.Lock()
	r.session = session
	r.mu.Unlock()
}

func (r *activeRun) currentSession() agent.Session {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.session
}

func (r *activeRun) setAwaiting(value bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.awaiting = value
}

func (r *activeRun) snapshot() (awaiting bool, elapsed time.Duration) {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.awaiting, time.Since(r.startedAt)
}

// NewRunner 构造执行器。
func NewRunner(ctx context.Context, policy *Policy, registry *agent.Registry,
	outbox *store.Outbox, state *store.State, logger *slog.Logger) *Runner {
	return &Runner{
		policy:   policy,
		registry: registry,
		outbox:   outbox,
		state:    state,
		log:      logger,
		base:     ctx,
		running:  map[string]*activeRun{},
	}
}

// Running 返回本机正在执行的任务 ID，供 hello 与心跳续租。
func (r *Runner) Running() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([]string, 0, len(r.running))
	for id := range r.running {
		out = append(out, id)
	}
	return out
}

// Queued 返回本地排队数量。
func (r *Runner) Queued() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return len(r.queue)
}

// QueuedIDs 返回本地排队的任务 ID，与 Running 一起用于 hello 续租。
func (r *Runner) QueuedIDs() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([]string, 0, len(r.queue))
	for _, item := range r.queue {
		out = append(out, item.spec.TaskID)
	}
	return out
}

// SetRegistry 在重新探测能力后换掉适配器表。
//
// 已经在跑的任务仍持有自己启动时拿到的 session，不受影响；这里只影响接下来的接单。
func (r *Runner) SetRegistry(registry *agent.Registry) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.registry = registry
}

// Submit 接收一个下行 task.new：先过本地闸门，再看并发额度。
//
// 判定为拒绝的任务不会占用额度——它回到云端队列，可以改派给别的设备。
func (r *Runner) Submit(spec protocol.TaskSpec) {
	adapter, ok := r.registry.Get(spec.Agent)
	if !ok {
		r.reject(spec, ReasonAgentUnavailable, "本机未探测到 "+spec.Agent)
		return
	}
	r.mu.Lock()
	_, alreadyRunning := r.running[spec.TaskID]
	alreadyQueued := false
	for _, item := range r.queue {
		if item.spec.TaskID == spec.TaskID {
			alreadyQueued = true
		}
	}
	r.mu.Unlock()
	if alreadyRunning || alreadyQueued {
		// 补发的同一任务：帧 ID 去重通常已经在更外层挡住了，这里只兜住重连并发的窗口。
		r.log.Info("任务已在本机登记，跳过重复下发", "task_id", spec.TaskID)
		return
	}
	decision, err := r.policy.Check(spec, adapter, r.Queued())
	if err != nil {
		r.log.Error("接单判定失败", "task_id", spec.TaskID, "error", err)
		r.reject(spec, ReasonWorkdirMissing, err.Error())
		return
	}
	if decision.Reject {
		r.reject(spec, decision.ReasonCode, decision.Reason)
		return
	}
	r.mu.Lock()
	maxParallel := r.policy.Config.MaxParallel
	if maxParallel < 1 {
		maxParallel = 1
	}
	if len(r.running) >= maxParallel {
		r.queue = append(r.queue, queuedTask{spec: spec, decision: decision})
		r.mu.Unlock()
		r.log.Info("并发已满，任务在本地排队", "task_id", spec.TaskID, "queue", len(r.queue))
		return
	}
	r.startLocked(spec, decision)
	r.mu.Unlock()
}

// startLocked 登记并启动任务；调用方必须持有 r.mu。
// ctx 在这里创建而不是在 run() 里，取消路径才能无锁竞争地读到 cancel。
func (r *Runner) startLocked(spec protocol.TaskSpec, decision Decision) {
	ctx, cancel := context.WithCancel(r.base)
	active := &activeRun{spec: spec, decision: decision, cancel: cancel, startedAt: time.Now()}
	r.running[spec.TaskID] = active
	go r.run(ctx, active)
}

// LocalTask 是托盘与状态查询要的本机视图：任务在桌面走到哪一步了。
// Phase 只用本机事实，云端状态可能落后一拍，这里不假装同步。
type LocalTask struct {
	ID      string
	Title   string
	Agent   string
	Phase   string
	Elapsed time.Duration
}

// 本机阶段，与 task_runs 的状态机同名但不等价：queued 只在这台机器上排着。
const (
	PhaseAwaitingApproval = "awaiting_approval"
	PhaseRunning          = "running"
	PhaseQueued           = "queued"
)

// Tasks 返回正在等审批、正在跑与本地排队的任务，按 ID 排序保证菜单不会每次刷新都换顺序。
func (r *Runner) Tasks() []LocalTask {
	r.mu.Lock()
	defer r.mu.Unlock()
	ids := make([]string, 0, len(r.running))
	for id := range r.running {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	out := make([]LocalTask, 0, len(ids)+len(r.queue))
	for _, id := range ids {
		active := r.running[id]
		awaiting, spent := active.snapshot()
		phase := PhaseRunning
		if awaiting {
			phase = PhaseAwaitingApproval
		}
		out = append(out, LocalTask{
			ID: id, Title: active.spec.Title, Agent: active.spec.Agent,
			Phase: phase, Elapsed: spent,
		})
	}
	for _, item := range r.queue {
		out = append(out, LocalTask{
			ID: item.spec.TaskID, Title: item.spec.Title, Agent: item.spec.Agent, Phase: PhaseQueued,
		})
	}
	return out
}

func (r *Runner) reject(spec protocol.TaskSpec, code, reason string) {
	r.log.Warn("本机拒绝任务", "task_id", spec.TaskID, "reason", code, "detail", reason)
	if _, err := r.outbox.Append(protocol.TypeTaskRejected, spec.TaskID, map[string]any{
		"reason_code": code,
		"reason":      redact.Line(reason),
	}); err != nil {
		r.log.Error("写入拒绝帧失败", "error", err)
	}
}

// localTimeout 取本机执行上限；配置只按分钟给，测试用 timeout 换成秒级时钟。
func (r *Runner) localTimeout() time.Duration {
	if r.timeout > 0 {
		return r.timeout
	}
	minutes := time.Duration(r.policy.Config.TimeoutMinutes) * time.Minute
	if minutes <= 0 {
		return 30 * time.Minute
	}
	return minutes
}

// run 是单个任务的完整生命周期。
func (r *Runner) run(ctx context.Context, active *activeRun) {
	spec := active.spec
	decision := active.decision
	timeout := r.localTimeout()
	defer r.finish(spec.TaskID)
	// 释放派生上下文；取消本身已经通过 active.cancel 走同一条路径。
	defer active.cancel()

	if err := os.MkdirAll(decision.Workdir, 0o700); err != nil {
		r.fail(spec, "workdir_unavailable", "无法创建任务目录："+err.Error(), false)
		return
	}
	if _, err := r.outbox.Append(protocol.TypeTaskAccepted, spec.TaskID, map[string]any{
		"reason": fmt.Sprintf("attempt=%d", atLeastOne(spec.Attempt)),
	}); err != nil {
		r.log.Error("写入接单帧失败", "error", err)
		return
	}
	r.state.AddActive(spec.TaskID)
	defer r.state.RemoveActive(spec.TaskID)

	approvalNote := ""
	if decision.Approval {
		if err := r.appendState(spec.TaskID, "awaiting_approval",
			"任务在桌面等待确认：运行 bridge approve "+shortID(spec.TaskID)); err != nil {
			r.log.Error("写入待审批状态失败", "error", err)
			return
		}
		// 托盘靠这个标志把任务摆到「等你确认」那一栏，离开等待就清掉。
		active.setAwaiting(true)
		verdict := waitForApproval(ctx, r.policy, spec.TaskID, timeout)
		active.setAwaiting(false)
		if verdict.Cancelled {
			r.cancelled(spec, "等待桌面确认期间任务被取消")
			return
		}
		if !verdict.Approved {
			r.deny(spec, verdict.Reason, verdict.TimedOut)
			return
		}
		approvalNote = "桌面已确认，"
	}

	adapter, ok := r.registry.Get(spec.Agent)
	if !ok {
		r.fail(spec, ReasonAgentUnavailable, "适配器在排队期间不可用了", true)
		return
	}
	task := agent.Task{
		ID: spec.TaskID, Title: spec.Title, Prompt: spec.Prompt, Agent: spec.Agent,
		Workdir: decision.Workdir, PermissionMode: spec.PermissionMode, ModelRole: spec.ModelRole,
		Origin: spec.Origin, Attempt: spec.Attempt, RunDir: r.policy.RunDir(spec.TaskID),
	}
	if err := r.appendState(spec.TaskID, "running", approvalNote+"已启动 "+spec.Agent); err != nil {
		return
	}
	runCtx, cancelTimeout := context.WithTimeout(ctx, timeout)
	defer cancelTimeout()
	session, err := adapter.Start(runCtx, task)
	if err != nil {
		r.fail(spec, "start_failed", err.Error(), true)
		return
	}
	active.setSession(session)

	usage := &usageSummary{}
	count := r.pumpEvents(runCtx, spec.TaskID, session, usage)
	<-session.Done()
	result := session.Result()
	// 图先传，终态后落：手机端看到「执行结束」时，产物列表里就该已经有这张图。
	// 工作目录是任务专属的新目录，里面的所有图片都是本次任务的产物，无需时间过滤。
	if !errors.Is(ctx.Err(), context.Canceled) {
		r.publishImages(ctx, spec.TaskID, decision.Workdir, time.Time{}) // zero time = no filter
	}
	// 进程被本地时限杀掉时，适配器只会说"被取消"：超时不是用户取消，必须先分开判。
	timedOut := errors.Is(runCtx.Err(), context.DeadlineExceeded)
	switch {
	case timedOut:
		r.fail(spec, "timeout",
			fmt.Sprintf("超过本机超时上限 %s，已终止进程树", timeout), result.Retryable)
	case errors.Is(ctx.Err(), context.Canceled) || result.State == "cancelled":
		r.cancelled(spec, firstNonEmpty(result.Summary, "任务在桌面被取消"))
	case result.Failed():
		code := firstNonEmpty(result.ErrCode, fmt.Sprintf("exit_%d", result.ExitCode))
		message := firstNonEmpty(result.ErrMessage, result.Summary, "Agent 未正常结束")
		r.fail(spec, code, message, result.Retryable)
	default:
		payload := map[string]any{
			"summary":       redact.Line(firstNonEmpty(result.Summary, "执行结束")),
			"exit_code":     result.ExitCode,
			"changed_files": redactPaths(result.ChangedFiles),
			"session_ref":   result.SessionRef,
		}
		if _, err := r.outbox.Append(protocol.TypeTaskDone, spec.TaskID, payload); err != nil {
			r.log.Error("写入终态帧失败", "error", err)
		}
	}
	r.writeMeta(spec, task, result, usage, count)
}

// pumpEvents 把适配器事件写进上行队列，返回实际上报条数。
//
// 超过云端上限的事件不再逐条上送，只在本地 raw.log 保留全文——手机端要的是可读进度，
// 不是几万行噪声。
func (r *Runner) pumpEvents(ctx context.Context, taskID string, session agent.Session,
	usage *usageSummary) int {
	sent := 0
	dropped := 0
	for {
		select {
		case <-ctx.Done():
			session.Cancel()
			// 继续排空事件通道，否则适配器 goroutine 会卡在写满的 channel 上。
			for range session.Events() {
				dropped++
			}
			r.noteDropped(taskID, dropped)
			return sent
		case event, ok := <-session.Events():
			if !ok {
				r.noteDropped(taskID, dropped)
				return sent
			}
			event = SanitizeEvent(event)
			if sent >= protocol.MaxEventsPerTask {
				dropped++
				continue
			}
			if err := r.emitEvent(taskID, event); err != nil {
				r.log.Error("写入进度帧失败", "error", err)
				continue
			}
			usage.observe(event)
			sent++
		}
	}
}

func (r *Runner) noteDropped(taskID string, dropped int) {
	if dropped <= 0 {
		return
	}
	text := fmt.Sprintf("本任务另有 %d 条事件超过上报上限，只在桌面本地留档", dropped)
	if _, err := r.outbox.Append(protocol.TypeTaskProgress, taskID, map[string]any{
		"event": protocol.Event{Kind: protocol.KindLog, Text: text, Meta: map[string]any{"dropped": dropped}},
	}); err != nil {
		r.log.Error("写入聚合事件失败", "error", err)
	}
}

// emitEvent 把一条归一化事件翻成对应帧：用量与产物走专用帧，其余走 progress。
func (r *Runner) emitEvent(taskID string, event protocol.Event) error {
	switch event.Kind {
	case protocol.KindUsage:
		_, err := r.outbox.Append(protocol.TypeTaskUsage, taskID, usagePayload(event))
		return err
	case protocol.KindArtifact:
		_, err := r.outbox.Append(protocol.TypeTaskArtifact, taskID, artifactPayload(event))
		return err
	default:
		_, err := r.outbox.Append(protocol.TypeTaskProgress, taskID, map[string]any{"event": event})
		return err
	}
}

func usagePayload(event protocol.Event) map[string]any {
	meta := event.Meta
	return map[string]any{
		"input_tokens":  metaInt(meta, "input_tokens"),
		"output_tokens": metaInt(meta, "output_tokens"),
		"model":         metaString(meta, "model"),
		"cost_usd":      metaFloat(meta, "cost_usd"),
	}
}

func artifactPayload(event protocol.Event) map[string]any {
	meta := event.Meta
	text := metaString(meta, "text")
	kind := metaString(meta, "artifact_kind")
	if kind == "" {
		kind = "file"
	}
	mime := metaString(meta, "mime")
	if mime == "" {
		mime = "text/plain"
	}
	inline := text
	truncated := false
	if len(inline) > inlineArtifactLimit {
		inline = inline[:inlineArtifactLimit]
		truncated = true
	}
	sum := sha256.Sum256([]byte(text))
	return map[string]any{
		"kind":      kind,
		"name":      redact.Path(event.Name),
		"path":      redact.Path(event.Path),
		"mime":      mime,
		"size":      len(text),
		"sha256":    hex.EncodeToString(sum[:]),
		"text":      redact.Text(inline),
		"truncated": truncated,
	}
}

// SanitizeEvent 在上行之前收敛文本：先脱敏再截断，顺序反了会把半个令牌留在外面。
func SanitizeEvent(event protocol.Event) protocol.Event {
	event.Text = redact.Line(event.Text)
	event.Name = redact.Path(event.Name)
	event.Path = redact.Path(event.Path)
	event.Delta = event.Delta && event.Kind == protocol.KindMessage
	event.Meta = sanitizeMeta(event.Meta)
	return protocol.Clamp(event)
}

func sanitizeMeta(meta map[string]any) map[string]any {
	if len(meta) == 0 {
		return meta
	}
	out := make(map[string]any, len(meta))
	for key, value := range meta {
		switch typed := value.(type) {
		case string:
			out[key] = redact.Line(typed)
		default:
			out[key] = value
		}
	}
	return out
}

func (r *Runner) appendState(taskID, state, detail string) error {
	_, err := r.outbox.Append(protocol.TypeTaskState, taskID, map[string]any{
		"state":  state,
		"detail": redact.Line(detail),
	})
	return err
}

func (r *Runner) cancelled(spec protocol.TaskSpec, summary string) {
	_, err := r.outbox.Append(protocol.TypeTaskState, spec.TaskID, map[string]any{
		"state":     "cancelled",
		"detail":    redact.Line(summary),
		"summary":   redact.Line(summary),
		"exit_code": -1,
	})
	if err != nil {
		r.log.Error("写入取消终态失败", "error", err)
	}
}

func (r *Runner) deny(spec protocol.TaskSpec, reason string, timedOut bool) {
	code := ReasonDeniedOnDesktop
	summary := "桌面拒绝执行"
	if timedOut {
		code = "approval_timeout"
		summary = "桌面未在时限内确认，任务未执行"
	}
	_, err := r.outbox.Append(protocol.TypeTaskState, spec.TaskID, map[string]any{
		"state":      "cancelled",
		"detail":     redact.Line(firstNonEmpty(reason, summary)),
		"summary":    summary,
		"error_code": code,
		"exit_code":  -1,
	})
	if err != nil {
		r.log.Error("写入拒绝终态失败", "error", err)
	}
}

func (r *Runner) fail(spec protocol.TaskSpec, code, message string, retryable bool) {
	r.log.Warn("任务失败", "task_id", spec.TaskID, "code", code, "message", message)
	if _, err := r.outbox.Append(protocol.TypeTaskError, spec.TaskID, map[string]any{
		"code":      code,
		"message":   redact.Line(message),
		"retryable": retryable,
	}); err != nil {
		r.log.Error("写入失败终态", "error", err)
	}
}

// finish 释放额度并拉起队首任务。
func (r *Runner) finish(taskID string) {
	r.mu.Lock()
	delete(r.running, taskID)
	var next *queuedTask
	if len(r.queue) > 0 {
		head := r.queue[0]
		r.queue = r.queue[1:]
		next = &head
	}
	if next != nil {
		r.log.Info("队列放行下一个任务", "task_id", next.spec.TaskID)
		r.startLocked(next.spec, next.decision)
	}
	r.mu.Unlock()
}

// Cancel 处理下行 task.cancel：在跑就杀进程树，在排队就直接终态。
func (r *Runner) Cancel(taskID, reason string) {
	r.mu.Lock()
	active, running := r.running[taskID]
	filtered := r.queue[:0]
	found := false
	for _, item := range r.queue {
		if item.spec.TaskID == taskID {
			found = true
			continue
		}
		filtered = append(filtered, item)
	}
	r.queue = filtered
	r.mu.Unlock()
	if running {
		active.cancel()
		if session := active.currentSession(); session != nil {
			session.Cancel()
		}
		r.log.Info("已按要求取消任务", "task_id", taskID, "reason", reason)
		return
	}
	if found {
		r.cancelled(protocol.TaskSpec{TaskID: taskID}, firstNonEmpty(reason, "任务在排队时被取消"))
		return
	}
	// 本机没有这个任务的执行痕迹：要么已经结束，要么从没下发成功，终态由云端自己收敛。
	r.log.Info("收到取消，但本机没有该任务的执行会话", "task_id", taskID, "reason", reason)
}

// SendInput 把追加指令写进正在运行的进程 stdin。
func (r *Runner) SendInput(taskID, text string) error {
	r.mu.Lock()
	active, running := r.running[taskID]
	r.mu.Unlock()
	if !running {
		return fmt.Errorf("本机没有任务 %s 的执行会话", shortID(taskID))
	}
	session := active.currentSession()
	if session == nil {
		return fmt.Errorf("任务 %s 还在等待桌面确认，暂不能接收追加指令", shortID(taskID))
	}
	return session.SendInput(text)
}

// Approve 由下行帧或本地 CLI 触发，落一个哨兵文件供执行侧轮询。
func (r *Runner) Approve(taskID string, approved bool, reason string) error {
	return r.policy.WriteSentinel(taskID, approved, reason)
}

// Stop 取消全部执行与本地排队，用于信风退出。
func (r *Runner) Stop() {
	r.mu.Lock()
	acts := make([]*activeRun, 0, len(r.running))
	for _, active := range r.running {
		acts = append(acts, active)
	}
	r.queue = nil
	r.mu.Unlock()
	for _, active := range acts {
		active.cancel()
		if session := active.currentSession(); session != nil {
			session.Cancel()
		}
	}
}

func (r *Runner) writeMeta(spec protocol.TaskSpec, task agent.Task, result agent.Result,
	usage *usageSummary, events int) {
	meta := map[string]any{
		"task_id":       spec.TaskID,
		"title":         spec.Title,
		"summary":       redact.Line(result.Summary),
		"agent":         spec.Agent,
		"workdir":       redact.Path(task.Workdir),
		"state":         firstNonEmpty(result.State, stateFromResult(result)),
		"exit_code":     result.ExitCode,
		"session_ref":   result.SessionRef,
		"changed_files": redactPaths(result.ChangedFiles),
		"error_code":    result.ErrCode,
		"events":        events,
		"input_tokens":  usage.input,
		"output_tokens": usage.output,
		"model":         usage.model,
		"written_at":    protocol.Stamp(),
	}
	data, err := json.MarshalIndent(meta, "", "  ")
	if err != nil {
		return
	}
	dir := r.policy.RunDir(spec.TaskID)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return
	}
	_ = os.WriteFile(filepath.Join(dir, "meta.json"), append(data, '\n'), 0o600)
}

func stateFromResult(result agent.Result) string {
	if result.Failed() {
		return "failed"
	}
	return "succeeded"
}

func redactPaths(values []string) []string {
	out := make([]string, 0, len(values))
	for _, value := range values {
		out = append(out, redact.Path(value))
	}
	return out
}

// usageSummary 只为 meta.json 服务，不参与协议。
type usageSummary struct {
	input  int
	output int
	model  string
}

func (u *usageSummary) observe(event protocol.Event) {
	if event.Kind != protocol.KindUsage {
		return
	}
	u.input += metaInt(event.Meta, "input_tokens")
	u.output += metaInt(event.Meta, "output_tokens")
	if model := metaString(event.Meta, "model"); model != "" {
		u.model = model
	}
}

// Verdict 是一次桌面审批结果。
type Verdict struct {
	Approved  bool
	Reason    string
	TimedOut  bool
	Cancelled bool
}

// waitForApproval 轮询哨兵文件而不是等 channel：重启前点过的确认已经落在磁盘上，
// 不该因为进程换了就丢失。
func waitForApproval(ctx context.Context, policy *Policy, taskID string, timeout time.Duration) Verdict {
	deadline := time.NewTimer(timeout)
	defer deadline.Stop()
	ticker := time.NewTicker(500 * time.Millisecond)
	defer ticker.Stop()
	for {
		if approved, decided := policy.ReadSentinel(taskID); decided {
			note := readSentinelNote(policy.Sentinel(taskID, approved))
			return Verdict{Approved: approved, Reason: note}
		}
		select {
		case <-ctx.Done():
			return Verdict{Cancelled: true}
		case <-deadline.C:
			return Verdict{
				Reason:   fmt.Sprintf("等待桌面确认超过 %s，未执行", timeout),
				TimedOut: true,
			}
		case <-ticker.C:
		}
	}
}

func readSentinelNote(path string) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(data))
}

func shortID(id string) string {
	if len(id) <= 8 {
		return id
	}
	return id[:8]
}

func firstNonEmpty(values ...string) string {
	for _, value := range values {
		if strings.TrimSpace(value) != "" {
			return value
		}
	}
	return ""
}

func atLeastOne(value int) int {
	if value < 1 {
		return 1
	}
	return value
}

func metaInt(meta map[string]any, key string) int {
	switch value := meta[key].(type) {
	case int:
		return value
	case int64:
		return int(value)
	case float64:
		return int(value)
	case json.Number:
		out, err := value.Int64()
		if err != nil {
			return 0
		}
		return int(out)
	default:
		return 0
	}
}

func metaFloat(meta map[string]any, key string) float64 {
	switch value := meta[key].(type) {
	case float64:
		return value
	case int:
		return float64(value)
	case json.Number:
		out, err := value.Float64()
		if err != nil {
			return 0
		}
		return out
	default:
		return 0
	}
}

func metaString(meta map[string]any, key string) string {
	value, _ := meta[key].(string)
	return value
}
