package uiserver

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/protocol"
	"jiawoheng/desktop-bridge/internal/trayui"
)

// snapshotView 是状态页与任务页共用的一屏事实。
//
// Connection、PhaseText、Elapsed 都取自托盘那一份措辞：两个界面各写一套话，
// 迟早会出现"托盘说在线、窗口说掉线"。
type snapshotView struct {
	Version         string      `json:"version"`
	DeviceName      string      `json:"device_name"`
	DeviceID        string      `json:"device_id,omitempty"`
	Paired          bool        `json:"paired"`
	ServerURL       string      `json:"server_url"`
	Transport       string      `json:"transport"`
	Online          bool        `json:"online"`
	Connection      string      `json:"connection"`
	LastConnected   string      `json:"last_connected,omitempty"`
	Outbox          int         `json:"outbox"`
	MaxParallel     int         `json:"max_parallel"`
	TimeoutMinutes  int         `json:"timeout_minutes"`
	RequireApproval bool        `json:"require_approval"`
	WorkspaceRoot   string      `json:"workspace_root"`
	Workspaces      []string    `json:"workspaces"`
	Agents          []agentView `json:"agents"`
	AgentReport     []string    `json:"agent_report"`
	Tasks           []taskView  `json:"tasks"`
	Waiting         int         `json:"waiting_approval"`
	Running         int         `json:"running"`
	Queued          int         `json:"queued"`
	Notice          string      `json:"notice,omitempty"`
	InstallNote     string      `json:"install_note,omitempty"`
	InstallRunning  bool        `json:"install_running,omitempty"`
	Paths           pathsView   `json:"paths"`
	GeneratedAt     string      `json:"generated_at"`
}

type agentView struct {
	ID             string   `json:"id"`
	Label          string   `json:"label"`
	Available      bool     `json:"available"`
	Version        string   `json:"version,omitempty"`
	Capabilities   []string `json:"capabilities,omitempty"`
	DefaultDir     string   `json:"default_workdir,omitempty"`
	Reason         string   `json:"reason,omitempty"`
	// Supported 表示 bridge 认识这类 CLI 的输出、能接单。false 的条目只做探测与指引。
	Supported bool `json:"supported"`
	// MissingInstall 表示不可用的原因是"压根没装"：界面给安装入口而不是排障文字。
	MissingInstall bool `json:"missing_install,omitempty"`
	// AuthHint 是插件库登记的登录指引：装好 CLI 之后用户自己要做的那一步。
	AuthHint string `json:"auth_hint,omitempty"`
	// InstallCommand 是手动安装命令（没有自动安装方式时界面才用得上）。
	InstallCommand string `json:"install_command,omitempty"`
	CanAutoInstall bool   `json:"can_auto_install,omitempty"`
}

// taskView 里的 Actions 就是"界面上能摆哪些按钮"：规则留在 Go，
// JS 只管按名字画按钮，不能自己推断"看着像能取消"。
type taskView struct {
	ID        string   `json:"id"`
	Title     string   `json:"title"`
	Agent     string   `json:"agent"`
	Phase     string   `json:"phase"`
	PhaseText string   `json:"phase_text"`
	Elapsed   string   `json:"elapsed"`
	ElapsedMS int64    `json:"elapsed_ms"`
	Actions   []string `json:"actions"`
}

type pathsView struct {
	Home   string `json:"home"`
	Config string `json:"config"`
	Logs   string `json:"logs"`
	Outbox string `json:"outbox"`
	Runs   string `json:"runs"`
}

type configView struct {
	OK          bool         `json:"ok"`
	Path        string       `json:"path"`
	BackupPath  string       `json:"backup_path"`
	Exists      bool         `json:"exists"`
	Panel       config.Panel `json:"panel"`
	ExtraAgents []string     `json:"configured_agents"`
	ExtraPaths  []string     `json:"agent_paths"`
	Raw         string       `json:"raw,omitempty"`
	Note        string       `json:"note"`
}

type configSaveView struct {
	OK            bool         `json:"ok"`
	Panel         config.Panel `json:"panel"`
	Path          string       `json:"path"`
	BackupPath    string       `json:"backup_path"`
	RestartNeeded bool         `json:"restart_required"`
	Note          string       `json:"note"`
}

type activityView struct {
	TS     string `json:"ts"`
	Type   string `json:"type"`
	TaskID string `json:"task_id"`
	Text   string `json:"text"`
	Seq    int64  `json:"seq"`
}

type logsView struct {
	OK        bool     `json:"ok"`
	Path      string   `json:"path"`
	Exists    bool     `json:"exists"`
	Lines     []string `json:"lines"`
	Truncated bool     `json:"truncated"`
	Warn      string   `json:"warning,omitempty"`
}

const configNote = "保存会重写 config.toml：表单没覆盖的段落（agents、agent_paths）原样保留，" +
	"但行内注释不会保留，改前的文件已备份为 config.toml.bak。"

func (s *Server) handleSnapshot(w http.ResponseWriter, r *http.Request) {
	s.writeJSON(w, http.StatusOK, s.view())
}

func (s *Server) handlePaths(w http.ResponseWriter, r *http.Request) {
	s.writeJSON(w, http.StatusOK, s.pathsView())
}

func (s *Server) view() snapshotView {
	snap := s.engine.Snapshot()
	note := noteOf(s.paths)
	view := snapshotView{
		Version:         snap.Version,
		DeviceName:      snap.DeviceName,
		DeviceID:        note.deviceID,
		Paired:          note.paired,
		ServerURL:       snap.ServerURL,
		Transport:       snap.Transport,
		Online:          snap.Online,
		Connection:      trayui.Connection(snap),
		LastConnected:   snap.LastConnected,
		Outbox:          snap.Outbox,
		MaxParallel:     snap.MaxParallel,
		TimeoutMinutes:  snap.TimeoutMinutes,
		RequireApproval: snap.RequireApproval,
		WorkspaceRoot:   snap.WorkspaceRoot,
		Workspaces:      snap.Workspaces,
		AgentReport:     snap.AgentReport,
		Tasks:           tasksOf(snap.Tasks),
		Notice:          s.Notice(),
		Paths:           s.pathsView(),
		GeneratedAt:     protocol.Stamp(),
	}
	if view.Workspaces == nil {
		view.Workspaces = []string{}
	}
	if view.AgentReport == nil {
		view.AgentReport = []string{}
	}
	if view.Tasks == nil {
		view.Tasks = []taskView{}
	}
	// 全量候选：没探测到的也列出来，界面才有"为什么选不了 Codex"的事实。
	reasons := s.engine.CandidateReasons()
	for _, manifest := range s.engine.Candidates() {
		reason := reasons[manifest.ID]
		entry, known := agent.CatalogEntryByID(manifest.ID)
		view.Agents = append(view.Agents, agentView{
			ID: manifest.ID, Label: manifest.Label, Available: manifest.Available,
			Version: manifest.Version, Capabilities: manifest.Capabilities,
			DefaultDir: connector.ReportDir(manifest.DefaultWorkdir),
			Reason:     reason,
			// shell 这类不进插件库的适配器只要探测到就算能用；插件库条目看解析器。
			Supported:      manifest.Available || (known && entry.Dispatchable()),
			MissingInstall: agent.IsMissingInstall(reason),
			AuthHint:       entry.AuthHint,
			InstallCommand: entry.InstallCommand(),
			// "压根没装"才给自动安装按钮；装了跑不起来要另说原因，不装包。
			CanAutoInstall: !manifest.Available && agent.AutoInstallableID(manifest.ID) && agent.IsMissingInstall(reason),
		})
	}
	if view.Agents == nil {
		view.Agents = []agentView{}
	}
	view.Waiting = len(trayui.Phased(snap, connector.PhaseAwaitingApproval))
	view.Running = len(trayui.Phased(snap, connector.PhaseRunning))
	view.Queued = len(trayui.Phased(snap, connector.PhaseQueued))
	view.InstallNote, view.InstallRunning = s.installState()
	return view
}

func tasksOf(tasks []connector.LocalTask) []taskView {
	out := make([]taskView, 0, len(tasks))
	for _, task := range tasks {
		out = append(out, taskView{
			ID: task.ID, Title: task.Title, Agent: task.Agent,
			Phase: task.Phase, PhaseText: trayui.PhaseText(task.Phase),
			Elapsed: trayui.Elapsed(task.Elapsed), ElapsedMS: task.Elapsed.Milliseconds(),
			Actions: actionsFor(task.Phase),
		})
	}
	return out
}

func actionsFor(phase string) []string {
	switch phase {
	case connector.PhaseAwaitingApproval:
		return []string{"approve", "deny", "cancel"}
	case connector.PhaseQueued:
		return []string{"cancel"}
	default:
		return []string{"cancel", "input"}
	}
}

func (s *Server) pathsView() pathsView {
	return pathsView{
		Home:   s.paths.Home,
		Config: s.paths.Config(),
		Logs:   s.paths.Logs(),
		Outbox: s.paths.Outbox(),
		Runs:   s.paths.Runs(),
	}
}

type localNote struct {
	paired   bool
	deviceID string
}

// noteOf 只取配对状态的可见部分：device.json 里的令牌不进任何响应，也不该进。
// 读不出来与没配对在界面上是同一件事——都显示"未配对"，原因由 Notice 说。
func noteOf(paths config.Paths) localNote {
	device, err := paths.LoadDevice()
	if err != nil {
		return localNote{}
	}
	return localNote{paired: true, deviceID: device.DeviceID}
}

func (s *Server) handleGetConfig(w http.ResponseWriter, r *http.Request) {
	cfg, err := s.paths.Load()
	if err != nil {
		s.writeError(w, http.StatusBadRequest, "读取 config.toml 失败："+err.Error())
		return
	}
	panel := cfg.Panel()
	ids := make([]string, 0, len(cfg.Agents))
	for id := range cfg.Agents {
		ids = append(ids, id)
	}
	raw, truncated := readCapped(s.paths.Config(), MaxBodyBytes)
	s.writeJSON(w, http.StatusOK, configView{
		OK: true, Path: s.paths.Config(), BackupPath: s.paths.ConfigBackup(),
		Exists: raw != "", Panel: panel,
		ExtraAgents: ids, ExtraPaths: orEmpty(cfg.AgentPaths),
		Raw: raw, Note: configNote + truncatedMark(truncated),
	})
}

func (s *Server) handlePutConfig(w http.ResponseWriter, r *http.Request) {
	var panel config.Panel
	if err := decodeBody(r, &panel); err != nil {
		s.writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	current, err := s.paths.Load()
	if err != nil {
		// 文件已经读不出来时先让人修，别在坏配置上继续盖一层。
		s.writeError(w, http.StatusBadRequest, "现有配置读不出来，请先修好再保存："+err.Error())
		return
	}
	merged := current.Merge(panel)
	if err := merged.Validate(); err != nil {
		s.writeError(w, http.StatusBadRequest, "配置不合法："+err.Error())
		return
	}
	if err := merged.Save(s.paths); err != nil {
		s.writeError(w, http.StatusInternalServerError, "写入 config.toml 失败："+err.Error())
		return
	}
	s.log.Info("配置已由本机界面写回", "path", s.paths.Config(), "backup", s.paths.ConfigBackup())
	note := configNote
	if changed := restartSensitive(current, merged); changed != "" {
		note += "改动 " + changed + " 需要重启连通引擎才生效。"
	}
	s.writeJSON(w, http.StatusOK, configSaveView{
		OK: true, Panel: merged.Panel(), Path: s.paths.Config(),
		BackupPath: s.paths.ConfigBackup(), RestartNeeded: true, Note: note,
	})
}

// restartSensitive 说出到底哪一项要重启：并发与审批开关都在启动时读进执行器，
// 界面不能假装保存完就立刻生效。
func restartSensitive(before, after config.Config) string {
	changed := make([]string, 0, 5)
	if before.ServerURL != after.ServerURL {
		changed = append(changed, "server_url")
	}
	if before.Transport != after.Transport {
		changed = append(changed, "transport")
	}
	if before.DeviceName != after.DeviceName {
		changed = append(changed, "device_name")
	}
	if before.MaxParallel != after.MaxParallel {
		changed = append(changed, "max_parallel")
	}
	if before.TimeoutMinutes != after.TimeoutMinutes {
		changed = append(changed, "timeout_minutes")
	}
	if before.RequireApproval != after.RequireApproval {
		changed = append(changed, "require_approval")
	}
	if filepath.Clean(before.WorkspaceRoot) != filepath.Clean(after.WorkspaceRoot) {
		changed = append(changed, "workspace_root")
	}
	return strings.Join(changed, "、")
}

func (s *Server) handleRedetect(w http.ResponseWriter, r *http.Request) {
	if s.Notice() != "" {
		s.writeError(w, http.StatusServiceUnavailable, s.Notice())
		return
	}
	manifests := s.engine.Redetect()
	s.log.Info("本机界面触发重新探测", "agents", len(manifests))
	s.publishSnapshot()
	s.writeJSON(w, http.StatusOK, s.view())
}

// handleInstallAgent 异步启动一次 CLI 自动安装：npm 全局装包可能要几分钟，
// 不能占着 HTTP 请求等，界面靠快照里的 install_note / install_running 看进度。
func (s *Server) handleInstallAgent(w http.ResponseWriter, r *http.Request) {
	if s.Notice() != "" {
		s.writeError(w, http.StatusServiceUnavailable, s.Notice())
		return
	}
	var body struct {
		ID string `json:"id"`
	}
	if err := decodeBody(r, &body); err != nil {
		s.writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	id := strings.TrimSpace(body.ID)
	if id == "" {
		s.writeError(w, http.StatusBadRequest, "body 里要带要安装的 CLI id，如 {\"id\":\"codebuddy\"}")
		return
	}
	pending := false
	for _, job := range s.engine.PendingInstalls() {
		if job.ID == id {
			pending = true
			break
		}
	}
	if !pending {
		s.writeError(w, http.StatusConflict, "这个 CLI 现在不需要自动安装（可能已装好、被禁用或已配置自定义路径）")
		return
	}
	s.mu.Lock()
	if s.installBusy {
		s.mu.Unlock()
		s.writeError(w, http.StatusConflict, "已经有一个安装在进行中")
		return
	}
	s.installBusy = true
	s.installNote = fmt.Sprintf("正在通过 npm 安装 %s CLI……（下载可能要几分钟，装完会自动重新探测）", strings.ToUpper(id[:1])+id[1:])
	s.mu.Unlock()
	s.publishSnapshot()

	// 安装在后台跑：请求立即返回，进度走快照。ctx 用 Background——
	// 请求返回后 r.Context() 会被取消，安装不能跟着陪葬。
	go func() {
		_, err := s.engine.InstallAgent(context.Background(), id)
		if err != nil {
			s.log.Warn("CLI 自动安装失败", "id", id, "error", err)
			s.SetInstallNote("自动安装没成功："+err.Error(), false)
			return
		}
		s.log.Info("CLI 自动安装完成", "id", id)
		s.SetInstallNote(strings.ToUpper(id[:1])+id[1:]+" CLI 已自动装好；按提示完成登录后，手机就能给这台电脑派活。", false)
		// 成功提示半分钟后自己收掉；失败原因保留，等人处理。
		time.AfterFunc(30*time.Second, func() { s.SetInstallNote("", false) })
	}()
	s.writeJSON(w, http.StatusAccepted, map[string]any{"ok": true, "started": id})
}

type decisionBody struct {
	Reason string `json:"reason"`
	Text   string `json:"text"`
}

func (s *Server) handleTaskAction(w http.ResponseWriter, r *http.Request) {
	taskID := strings.TrimSpace(r.PathValue("id"))
	action := strings.TrimSpace(r.PathValue("action"))
	if taskID == "" {
		s.writeError(w, http.StatusBadRequest, "缺少任务 ID")
		return
	}
	runner := s.engine.Runner()
	if runner == nil {
		notice := s.Notice()
		if notice == "" {
			notice = "连通引擎没在运行，本机无法确认或取消任务"
		}
		s.writeError(w, http.StatusServiceUnavailable, notice)
		return
	}
	var body decisionBody
	if err := decodeBody(r, &body); err != nil {
		s.writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	phase, found := phaseOf(runner.Tasks(), taskID)
	if !found {
		s.writeError(w, http.StatusConflict, "本机没有任务 "+clip(taskID)+" 的执行记录，可能已经结束或没下发到这台机器")
		return
	}
	if err := checkAction(action, phase); err != nil {
		s.writeError(w, http.StatusConflict, err.Error())
		return
	}
	reason := strings.TrimSpace(body.Reason)
	switch action {
	case "approve":
		if reason == "" {
			reason = "在桌面界面确认的"
		}
		if err := runner.Approve(taskID, true, reason); err != nil {
			s.writeError(w, http.StatusInternalServerError, "写入确认哨兵失败："+err.Error())
			return
		}
		s.log.Info("界面已确认任务", "task_id", taskID)
	case "deny":
		if reason == "" {
			reason = "在桌面界面拒绝的"
		}
		if err := runner.Approve(taskID, false, reason); err != nil {
			s.writeError(w, http.StatusInternalServerError, "写入拒绝哨兵失败："+err.Error())
			return
		}
		s.log.Info("界面已拒绝任务", "task_id", taskID)
	case "cancel":
		if reason == "" {
			reason = "在桌面界面取消的"
		}
		runner.Cancel(taskID, reason)
		s.log.Info("界面已请求取消", "task_id", taskID)
	case "input":
		text := strings.TrimSpace(body.Text)
		if text == "" {
			s.writeError(w, http.StatusBadRequest, "追加指令是空的")
			return
		}
		if err := runner.SendInput(taskID, text); err != nil {
			s.writeError(w, http.StatusConflict, err.Error())
			return
		}
		s.log.Info("界面已追加指令", "task_id", taskID)
	default:
		s.writeError(w, http.StatusBadRequest, "未知动作 "+action)
		return
	}
	// 立刻补一帧快照：动作后果（阶段变化）不该等下一个 tick 才显示。
	s.publishSnapshot()
	s.writeJSON(w, http.StatusOK, s.view())
}

// checkAction 把"这个按钮此刻能不能点"钉在阶段上：等待确认的任务才有批准/拒绝，
// 已经跑起来的任务才谈得上追加指令。界面拿到的 actions 也来自同一份判断。
func checkAction(action, phase string) error {
	allowed := actionsFor(phase)
	for _, name := range allowed {
		if name == action {
			return nil
		}
	}
	if action == "input" && phase != connector.PhaseRunning {
		return errors.New("任务还没开始执行，暂时收不了追加指令")
	}
	return fmt.Errorf("任务当前是「%s」，不能执行 %s", trayui.PhaseText(phase), action)
}

func phaseOf(tasks []connector.LocalTask, taskID string) (string, bool) {
	for _, task := range tasks {
		if task.ID == taskID {
			return task.Phase, true
		}
	}
	return "", false
}

func (s *Server) handleLogs(w http.ResponseWriter, r *http.Request) {
	limit := logLimit(r.URL.Query().Get("tail"))
	lines, truncated, err := tailLines(s.paths.Logs(), limit)
	if errors.Is(err, os.ErrNotExist) {
		s.writeJSON(w, http.StatusOK, logsView{OK: true, Path: s.paths.Logs(), Lines: []string{}})
		return
	}
	if err != nil {
		s.writeJSON(w, http.StatusOK, logsView{
			OK: false, Path: s.paths.Logs(), Lines: []string{},
			Warn: "读日志失败：" + err.Error(),
		})
		return
	}
	s.writeJSON(w, http.StatusOK, logsView{
		OK: true, Path: s.paths.Logs(), Exists: true,
		Lines: lines, Truncated: truncated,
	})
}

// handleHistory 给任务页的历史卡片：runs/ 落盘的终态事实，重启也不丢。
func (s *Server) handleHistory(w http.ResponseWriter, r *http.Request) {
	tasks := historyTasks(s.paths.Runs())
	if tasks == nil {
		tasks = []historyTaskView{}
	}
	s.writeJSON(w, http.StatusOK, struct {
		OK    bool               `json:"ok"`
		Tasks []historyTaskView  `json:"tasks"`
	}{OK: true, Tasks: tasks})
}

// handleHistoryLog 取一个历史任务的 raw.log 尾部：历史不只是"跑过没有"，
// 出了错要能就地看到 Agent 到底输出了什么。
func (s *Server) handleHistoryLog(w http.ResponseWriter, r *http.Request) {
	id := strings.TrimSpace(r.PathValue("id"))
	if !validRunID(id) {
		s.writeError(w, http.StatusBadRequest, "任务 ID 不合法")
		return
	}
	logPath := filepath.Join(s.paths.Runs(), id, "raw.log")
	limit := logLimit(r.URL.Query().Get("tail"))
	lines, truncated, err := tailLines(logPath, limit)
	if errors.Is(err, os.ErrNotExist) {
		s.writeJSON(w, http.StatusOK, logsView{OK: true, Path: logPath, Lines: []string{}})
		return
	}
	if err != nil {
		s.writeJSON(w, http.StatusOK, logsView{
			OK: false, Path: logPath, Lines: []string{},
			Warn: "读任务日志失败：" + err.Error(),
		})
		return
	}
	s.writeJSON(w, http.StatusOK, logsView{
		OK: true, Path: logPath, Exists: true,
		Lines: lines, Truncated: truncated,
	})
}

// handleShutdown 让界面（关窗口、点"退出"、重启引擎）请求一次干净退出：
// 先应答，再在后台取消主循环，执行器才会去杀进程树并把取消写上云。
func (s *Server) handleShutdown(w http.ResponseWriter, r *http.Request) {
	if s.onShutdown == nil {
		s.writeError(w, http.StatusNotImplemented, "这个信风没有接受退出请求")
		return
	}
	s.log.Info("界面请求退出连通引擎")
	s.writeJSON(w, http.StatusOK, struct {
		OK bool `json:"ok"`
	}{OK: true})
	onShutdown := s.onShutdown
	go func() {
		// 给响应一点时间真的发出去，不然界面会看到一个连接被重置。
		time.Sleep(150 * time.Millisecond)
		onShutdown()
	}()
}

func (s *Server) handleEvents(w http.ResponseWriter, r *http.Request) {
	flusher, ok := w.(http.Flusher)
	if !ok {
		s.writeError(w, http.StatusInternalServerError, "当前服务不支持事件流")
		return
	}
	messages, err := s.subscribe()
	if err != nil {
		s.writeError(w, http.StatusTooManyRequests, err.Error())
		return
	}
	defer s.unsubscribe(messages)

	header := w.Header()
	header.Set("Content-Type", "text/event-stream; charset=utf-8")
	header.Set("Cache-Control", "no-cache")
	header.Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)

	// 先推一帧快照再挂流：界面打开就有内容，不用等下一个 tick。
	first, err := encodeEvent(EventSnapshot, s.view())
	if err != nil {
		s.log.Warn("首帧快照编码失败", "error", err)
		return
	}
	_, _ = io.WriteString(w, first)
	flusher.Flush()

	keepalive := time.NewTicker(keepaliveEvery)
	defer keepalive.Stop()
	for {
		select {
		case <-r.Context().Done():
			return
		case message := <-messages:
			if _, err := io.WriteString(w, message); err != nil {
				return
			}
			flusher.Flush()
		case <-keepalive.C:
			if _, err := io.WriteString(w, ": keepalive\n\n"); err != nil {
				return
			}
			flusher.Flush()
		}
	}
}

func decodeBody(r *http.Request, target any) error {
	if r.ContentLength > MaxBodyBytes {
		return fmt.Errorf("请求体超过 %d 字节上限", MaxBodyBytes)
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, MaxBodyBytes+1))
	if err != nil {
		return fmt.Errorf("读取请求体失败: %w", err)
	}
	if len(body) > MaxBodyBytes {
		return fmt.Errorf("请求体超过 %d 字节上限", MaxBodyBytes)
	}
	if len(strings.TrimSpace(string(body))) == 0 {
		return nil // 允许不带体：界面上"取消"就是没有理由的。
	}
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return fmt.Errorf("请求体不是合法 JSON: %w", err)
	}
	return nil
}

func readCapped(path string, limit int) (string, bool) {
	data, err := os.ReadFile(path)
	if err != nil {
		return "", false
	}
	if len(data) > limit {
		return string(data[:limit]), true
	}
	return string(data), false
}

func truncatedMark(truncated bool) string {
	if truncated {
		return "（原文过长，只给了开头）"
	}
	return ""
}

func clip(id string) string {
	if len(id) <= 8 {
		return id
	}
	return id[:8]
}

// orEmpty 保证 JSON 里是 [] 而不是 null：界面拿 null 去 .map 就白屏，
// 而"没有配任何目录"本来是个正常状态，不该变成异常。
func orEmpty(values []string) []string {
	if values == nil {
		return []string{}
	}
	return values
}
