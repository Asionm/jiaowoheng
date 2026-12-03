// 托盘是信风唯一的图形入口：它只读 Snapshot、只调 Runner 已有的动作。
//
// 闸门（能不能跑、跑在哪、要不要确认）永远在 connector 里，界面上不存在绕过它的按钮；
// 手机上派的活和这里点出来的按钮走的是同一段代码，不另开一条通道。
package main

import (
	"context"
	_ "embed"
	"errors"
	"fmt"
	"log/slog"
	"os/exec"
	"path/filepath"
	"runtime"
	"sync"
	"time"

	"fyne.io/systray"

	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/trayui"
)

// 图标打进二进制：这台机器没有安装目录，图标不能依赖外部路径。
//
//go:embed assets/tray.ico
var trayIcon []byte

//go:embed assets/tray_waiting.ico
var trayWaitingIcon []byte

// refreshEvery 是菜单重画间隔：任务行里的"执行中 N 秒"靠它走字。
const refreshEvery = time.Second

func cmdTray(ctx context.Context, args []string) error {
	fs := newFlagSet("tray")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return fmt.Errorf("tray 不接受位置参数")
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

	// 先建信风再起界面：没配对时 New 直接报"先 bridge pair --code"，
	// 用户看到的是这句话，而不是一个点开全是空项的托盘。
	instance, err := connector.New(ctx, paths, connector.Options{Logger: logger})
	if err != nil {
		return err
	}
	runCtx, cancelRun := context.WithCancel(ctx)
	defer cancelRun()

	ui := newTray(instance, paths, logger, runCtx, cancelRun)
	go func() {
		ui.setRunError(instance.Run(runCtx))
		systray.Quit()
	}()
	systray.Run(ui.onReady, ui.onExit)

	err = ui.takeRunError()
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

// taskGroup 是一个任务在菜单里的那一小组项：一行说明，加若干动作。
// stop 关掉时，这一组的监听协程一起收摊，任务跑完就不会攒出僵尸 goroutine。
type taskGroup struct {
	phase    string
	line     *systray.MenuItem
	lineText string
	stop     chan struct{}
	items    []*systray.MenuItem
}

type tray struct {
	instance *connector.Connector
	paths    config.Paths
	log      *slog.Logger
	ctx      context.Context
	quit     func()

	// mu 只护 runErr：它由信风协程写、主线程读。
	mu     sync.Mutex
	runErr error

	// uiMu 护住整块菜单状态。刷新循环和"重新探测"点下去的那次刷新来自不同协程，
	// 不锁住就会同时改同一批菜单项。
	uiMu          sync.Mutex
	header        *systray.MenuItem
	headerText    string
	lines         []*systray.MenuItem
	lineText      []string
	taskRoot      *systray.MenuItem
	taskRootTitle string
	groups        map[string]*taskGroup
	iconState     string
}

func newTray(instance *connector.Connector, paths config.Paths, logger *slog.Logger,
	ctx context.Context, quit func()) *tray {
	return &tray{
		instance: instance,
		paths:    paths,
		log:      logger,
		ctx:      ctx,
		quit:     quit,
		groups:   map[string]*taskGroup{},
	}
}

func (t *tray) setRunError(err error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if err != nil && !errors.Is(err, context.Canceled) {
		t.runErr = err
	}
}

func (t *tray) takeRunError() error {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.runErr
}

// onReady 建出菜单骨架。这里只建不变的部分（状态栏、动作栏），
// 任务栏留给刷新循环填——启动时通常是空的。
func (t *tray) onReady() {
	t.uiMu.Lock()
	defer t.uiMu.Unlock()

	t.setIcon(false)
	t.header = systray.AddMenuItem("交我衡 · 信风", "正在读取本机状态…")
	t.header.Disable()
	systray.AddSeparator()

	snapshot := t.instance.Snapshot()
	for _, label := range trayui.StatusLines(snapshot) {
		t.appendStatusLine(label)
	}
	systray.AddSeparator()

	t.taskRoot = systray.AddMenuItem(trayui.TaskHeader(snapshot), "本机正在执行与排队的任务")
	t.taskRootTitle = trayui.TaskHeader(snapshot)
	systray.AddSeparator()
	t.addAction("打开日志目录", filepath.Dir(t.paths.Logs()), func() { t.open(filepath.Dir(t.paths.Logs())) })
	t.addAction("打开配置文件", t.paths.Config(), func() { t.open(t.paths.Config()) })
	t.addAction("打开执行记录目录", t.paths.Runs(), func() { t.open(t.paths.Runs()) })
	t.addAction("重新探测 Agent", "刚装好的 CLI 不用重启信风", t.redetect)
	systray.AddSeparator()
	t.addAction("退出信风", "停止接单并退出，正在跑的任务会被取消", systray.Quit)

	t.refreshLocked()
	go t.loop()
}

// onExit 跑在托盘自己的事件循环里，这里只做一件事：让主循环收尾。
func (t *tray) onExit() { t.quit() }

func (t *tray) loop() {
	ticker := time.NewTicker(refreshEvery)
	defer ticker.Stop()
	for {
		select {
		case <-t.ctx.Done():
			return
		case <-ticker.C:
			t.refresh()
		}
	}
}

func (t *tray) refresh() {
	t.uiMu.Lock()
	defer t.uiMu.Unlock()
	if t.header == nil {
		return
	}
	t.refreshLocked()
}

// refreshLocked 画一屏事实。调用方必须持有 uiMu。
func (t *tray) refreshLocked() {
	snapshot := t.instance.Snapshot()
	if header := trayui.Header(snapshot); header != t.headerText {
		t.headerText = header
		t.header.SetTitle(header)
		systray.SetTooltip(trayui.Tooltip(snapshot))
	}
	lines := trayui.StatusLines(snapshot)
	for i, line := range lines {
		if i < len(t.lines) {
			if t.lineText[i] != line {
				t.lineText[i] = line
				t.lines[i].SetTitle(line)
			}
			continue
		}
		// 状态行数变多时补一行，而不是把多出来的那句话丢掉。
		t.appendStatusLine(line)
	}
	t.setIcon(len(trayui.Phased(snapshot, connector.PhaseAwaitingApproval)) > 0)
	t.refreshTasks(snapshot)
}

func (t *tray) appendStatusLine(label string) {
	item := systray.AddMenuItem(label, label)
	item.Disable()
	t.lines = append(t.lines, item)
	t.lineText = append(t.lineText, label)
}

// refreshTasks 只重画变了的部分：阶段没换的任务留着原来的项，只改写时长那一行。
func (t *tray) refreshTasks(snapshot connector.Snapshot) {
	if title := trayui.TaskHeader(snapshot); title != t.taskRootTitle {
		t.taskRootTitle = title
		t.taskRoot.SetTitle(title)
	}
	live := make(map[string]connector.LocalTask, len(snapshot.Tasks))
	for _, task := range snapshot.Tasks {
		live[task.ID] = task
	}
	for id, group := range t.groups {
		if task, ok := live[id]; !ok || task.Phase != group.phase {
			t.dropGroup(id)
		}
	}
	for _, task := range snapshot.Tasks {
		group, ok := t.groups[task.ID]
		if !ok {
			group = t.addGroup(task)
		}
		if line := trayui.TaskLine(task); line != group.lineText {
			group.lineText = line
			group.line.SetTitle(line)
		}
	}
}

// addGroup 给一个任务建出菜单项；动作按阶段给，等审批的才有批准/拒绝。
func (t *tray) addGroup(task connector.LocalTask) *taskGroup {
	group := &taskGroup{
		phase:    task.Phase,
		line:     t.taskRoot.AddSubMenuItem(trayui.TaskLine(task), "任务 "+task.ID),
		stop:     make(chan struct{}),
		lineText: trayui.TaskLine(task),
	}
	group.line.Disable()
	if task.Phase == connector.PhaseAwaitingApproval {
		t.addActionTo(group, "✔ 批准（只这一次）", task.ID, func(id string) { t.decide(id, true) })
		t.addActionTo(group, "✘ 拒绝", task.ID, func(id string) { t.decide(id, false) })
	}
	t.addActionTo(group, "✖ 取消这个任务", task.ID, func(id string) {
		t.instance.Runner().Cancel(id, "在桌面托盘里取消的")
	})
	t.groups[task.ID] = group
	return group
}

func (t *tray) dropGroup(id string) {
	group, ok := t.groups[id]
	if !ok {
		return
	}
	close(group.stop)
	group.line.Remove()
	for _, item := range group.items {
		item.Remove()
	}
	delete(t.groups, id)
}

// watch 每个动作项一个监听协程，stop 一关就退。
func (t *tray) watch(item *systray.MenuItem, stop <-chan struct{}, action func()) {
	go func() {
		for {
			select {
			case <-item.ClickedCh:
				action()
			case <-stop:
				return
			}
		}
	}()
}

func (t *tray) addAction(title, tooltip string, action func()) {
	item := systray.AddMenuItem(title, tooltip)
	t.watch(item, t.ctx.Done(), action)
}

func (t *tray) addActionTo(group *taskGroup, title, taskID string, action func(string)) {
	item := t.taskRoot.AddSubMenuItem(title, "任务 "+short(taskID))
	group.items = append(group.items, item)
	t.watch(item, group.stop, func() { action(taskID) })
}

func (t *tray) decide(taskID string, approved bool) {
	reason := "桌面托盘确认"
	if !approved {
		reason = "在桌面托盘里拒绝的"
	}
	if err := t.instance.Runner().Approve(taskID, approved, reason); err != nil {
		t.log.Error("托盘里的确认没写进去", "task_id", taskID, "error", err)
		return
	}
	t.log.Info("托盘已确认", "task_id", taskID, "approved", approved)
}

func (t *tray) redetect() {
	manifests := t.instance.Redetect()
	available := 0
	for _, manifest := range manifests {
		if manifest.Available {
			available++
		}
	}
	t.log.Info("托盘触发重新探测", "agents", len(manifests), "available", available)
	t.refresh()
}

func (t *tray) setIcon(waiting bool) {
	state := "idle"
	if waiting {
		state = "waiting"
	}
	if state == t.iconState {
		return
	}
	t.iconState = state
	if runtime.GOOS != "windows" {
		// 打进来的是 .ico，Linux/macOS 要 PNG/ICNS：这里不拿猜出来的渲染效果赌界面，
		// 状态改由菜单首行与「本机任务」标题说出。
		return
	}
	if waiting {
		systray.SetIcon(trayWaitingIcon)
		return
	}
	systray.SetIcon(trayIcon)
}

// open 用系统默认方式打开一个本机路径：不走 shell，路径整体当一个参数，带空格也不会被拆开。
func (t *tray) open(target string) {
	var cmd *exec.Cmd
	switch runtime.GOOS {
	case "windows":
		cmd = exec.Command("rundll32", "url.dll,FileProtocolHandler", target)
	case "darwin":
		cmd = exec.Command("open", target)
	default:
		cmd = exec.Command("xdg-open", target)
	}
	if err := cmd.Start(); err != nil {
		t.log.Error("打开失败", "path", target, "error", err)
	}
}
