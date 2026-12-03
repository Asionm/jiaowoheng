package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/api"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/store"
)

// 自检是分级的：fail 说明现在必然跑不起来，warn 说明能跑但大概率不是用户想要的。
const (
	okState   = "ok"
	warnState = "warn"
	failState = "fail"
)

type check struct {
	Name   string
	Status string
	Detail string
}

func (c check) String() string {
	mark := map[string]string{okState: "✓", warnState: "!", failState: "×"}[c.Status]
	return fmt.Sprintf("%s %-14s %s", mark, c.Name, c.Detail)
}

func cmdDoctor(ctx context.Context, args []string) error {
	fs := newFlagSet("doctor")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	paths, err := pathsFrom(flagHome(fs))
	if err != nil {
		return err
	}
	cfg, cfgErr := paths.Load()

	checks := []check{
		checkHome(paths),
		checkConfig(paths, cfg, cfgErr),
		checkServer(ctx, cfg),
		checkDevice(paths, cfg),
		checkWorkspaces(cfg),
		checkAgents(ctx, cfg, paths),
		checkQueue(paths),
		checkLimits(cfg),
	}
	if flagVerbose(fs) {
		checks = append(checks, checkLog(paths))
	}

	var failures int
	for _, item := range checks {
		fmt.Println(item)
		if item.Status == failState {
			failures++
		}
	}
	if failures > 0 {
		return fmt.Errorf("%d 项自检未通过", failures)
	}
	fmt.Println("自检通过。运行 bridge run 开始接单。")
	return nil
}

func checkHome(paths config.Paths) check {
	if err := paths.Ensure(); err != nil {
		return check{Name: "数据目录", Status: failState,
			Detail: fmt.Sprintf("%s 建不出来: %v", paths.Home, err)}
	}
	if err := writeTest(filepath.Join(paths.Home, ".jwh-doctor.tmp")); err != nil {
		return check{Name: "数据目录", Status: failState,
			Detail: fmt.Sprintf("%s 不可写: %v（令牌与事件都要落这里）", paths.Home, err)}
	}
	return check{Name: "数据目录", Status: okState, Detail: paths.Home}
}

func checkConfig(paths config.Paths, cfg config.Config, err error) check {
	_, statErr := os.Stat(paths.Config())
	if errors.Is(statErr, os.ErrNotExist) {
		return check{Name: "配置文件", Status: warnState,
			Detail: "尚未写出，正在用默认值（只连本机、白名单为空）；bridge config --write 生成"}
	}
	if err != nil {
		return check{Name: "配置文件", Status: failState, Detail: err.Error()}
	}
	return check{Name: "配置文件", Status: okState, Detail: paths.Config()}
}

func checkServer(ctx context.Context, cfg config.Config) check {
	base, err := cfg.APIBase()
	if err != nil {
		return check{Name: "云端地址", Status: failState, Detail: err.Error()}
	}
	probeCtx, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	if err := api.New(base, "").Liveness(probeCtx); err != nil {
		return check{Name: "云端地址", Status: failState,
			Detail: fmt.Sprintf("%s 探不到：%v（云端起了吗？端口对吗？）", base, err)}
	}
	transport := cfg.Transport
	if transport != config.TransportWebsocket && transport != config.TransportHTTP {
		return check{Name: "云端地址", Status: failState, Detail: fmt.Sprintf("transport %q 不合法", transport)}
	}
	return check{Name: "云端地址", Status: okState, Detail: fmt.Sprintf("%s 可达，绑定 %s", base, transport)}
}

func checkDevice(paths config.Paths, cfg config.Config) check {
	device, err := paths.LoadDevice()
	if errors.Is(err, os.ErrNotExist) {
		return check{Name: "配对状态", Status: failState,
			Detail: "未配对：先在手机「我的 → 桌面」生成配对码，再 bridge pair --code …"}
	}
	if err != nil {
		return check{Name: "配对状态", Status: failState, Detail: err.Error()}
	}
	if base, err := cfg.APIBase(); err == nil && device.ServerURL != "" && device.ServerURL != base {
		return check{Name: "配对状态", Status: warnState,
			Detail: fmt.Sprintf("配对时用的是 %s，现在配置指向 %s；换云端要重新配对", device.ServerURL, base)}
	}
	return check{Name: "配对状态", Status: okState,
		Detail: "设备 " + connector.ShortID(device.DeviceID) + "，令牌保存在 device.json"}
}

func checkWorkspaces(cfg config.Config) check {
	if len(cfg.Workspaces) == 0 {
		return check{Name: "目录白名单", Status: warnState,
			Detail: "为空：任务只能落在 <home>/runs/<task_id>/work，指定仓库目录会被拒"}
	}
	var missing, unwritable []string
	for _, workspace := range cfg.Workspaces {
		info, err := os.Stat(workspace.Path)
		if err != nil || !info.IsDir() {
			missing = append(missing, workspace.Path)
			continue
		}
		if workspace.Writable {
			if err := writeTest(filepath.Join(workspace.Path, ".jwh-doctor.tmp")); err != nil {
				unwritable = append(unwritable, workspace.Path)
			}
		}
	}
	switch {
	case len(missing) > 0:
		return check{Name: "目录白名单", Status: failState,
			Detail: "这些目录不存在或不是目录：" + strings.Join(missing, "、")}
	case len(unwritable) > 0:
		return check{Name: "目录白名单", Status: warnState,
			Detail: "标了可写但写不进去：" + strings.Join(unwritable, "、")}
	default:
		return check{Name: "目录白名单", Status: okState, Detail: fmt.Sprintf("%d 个目录可用", len(cfg.Workspaces))}
	}
}

func checkAgents(ctx context.Context, cfg config.Config, paths config.Paths) check {
	discovery := agent.Discover(ctx, cfg, paths)
	var available, unavailable []string
	for _, candidate := range discovery.Candidates {
		if candidate.Available() {
			available = append(available, candidate.ID)
			continue
		}
		unavailable = append(unavailable, fmt.Sprintf("%s(%s)", candidate.ID, candidate.Reason))
	}
	if len(available) == 0 {
		return check{Name: "Agent", Status: failState, Detail: "一个都不可用：" + strings.Join(unavailable, "、")}
	}
	if len(unavailable) > 0 {
		return check{Name: "Agent", Status: warnState,
			Detail: "可用 " + strings.Join(available, "、") + "；不可用 " + strings.Join(unavailable, "、")}
	}
	return check{Name: "Agent", Status: okState, Detail: "可用 " + strings.Join(available, "、")}
}

func checkQueue(paths config.Paths) check {
	state, err := store.LoadState(paths.State())
	if err != nil {
		return check{Name: "上行队列", Status: failState, Detail: err.Error()}
	}
	outbox, err := store.OpenOutbox(paths.Outbox(), state)
	if err != nil {
		return check{Name: "上行队列", Status: failState, Detail: err.Error()}
	}
	length := outbox.Len()
	switch {
	case length == 0:
		return check{Name: "上行队列", Status: okState, Detail: "空"}
	case length < 500:
		return check{Name: "上行队列", Status: okState,
			Detail: fmt.Sprintf("%d 帧待发（%s）", length, outbox.Path())}
	default:
		return check{Name: "上行队列", Status: warnState,
			Detail: fmt.Sprintf("%d 帧待发，连接可能一直不成功；先跑一次 bridge run 看日志", length)}
	}
}

func checkLimits(cfg config.Config) check {
	problems := []string{}
	if cfg.MaxParallel > 8 {
		problems = append(problems, fmt.Sprintf("max_parallel=%d 偏大，本机容易卡死", cfg.MaxParallel))
	}
	if cfg.TimeoutMinutes < 1 {
		problems = append(problems, "timeout_minutes 至少 1")
	}
	if cfg.TimeoutMinutes > 240 {
		problems = append(problems, fmt.Sprintf("timeout_minutes=%d 超过 4 小时，云端租约早已过期", cfg.TimeoutMinutes))
	}
	if len(problems) > 0 {
		return check{Name: "并发与超时", Status: warnState, Detail: strings.Join(problems, "；")}
	}
	return check{Name: "并发与超时", Status: okState,
		Detail: fmt.Sprintf("并发 %d，单任务 %d 分钟", cfg.MaxParallel, cfg.TimeoutMinutes)}
}

func checkLog(paths config.Paths) check {
	if err := writeTest(filepath.Join(filepath.Dir(paths.Logs()), ".jwh-doctor.tmp")); err != nil {
		return check{Name: "日志", Status: warnState,
			Detail: fmt.Sprintf("%s 写不进去: %v（只输出到控制台）", filepath.Dir(paths.Logs()), err)}
	}
	return check{Name: "日志", Status: okState, Detail: paths.Logs()}
}

// writeTest 建一个临时文件再删掉，用来判断目录真的可写。
func writeTest(path string) error {
	data := []byte("交我衡 · 信风自检\n")
	if err := os.WriteFile(path, data, 0o600); err != nil {
		return err
	}
	return os.Remove(path)
}
