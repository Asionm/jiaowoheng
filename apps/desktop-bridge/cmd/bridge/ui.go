package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"path/filepath"

	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/uiserver"
)

// cmdUI 起连通引擎，并在 127.0.0.1 上开一个本机控制口，把 {端口, 令牌} 用 stdout 的
// 一行 JSON 交给拉起它的那个桌面壳。
//
// 界面不直连云端、也不自己判断任何事：窗口里每一个动作都落回这个进程的闸门，
// 所以关掉界面不影响接单与执行，反过来界面也不可能绕过 require_approval。
func cmdUI(ctx context.Context, args []string) error {
	fs := newFlagSet("ui")
	if err := parseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return fmt.Errorf("ui 不接受位置参数")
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

	// runCtx 是"界面关掉了窗口"与"进程该收尾"之间唯一的通道：
	// 直接 kill 会让正在跑的 Agent 没有终态，云端只能等租约过期。
	runCtx, cancelRun := context.WithCancel(ctx)
	defer cancelRun()

	var engine uiserver.Engine
	notice := ""
	instance, err := connector.New(runCtx, paths, connector.Options{Logger: logger})
	if err != nil {
		// 引擎起不来也要把界面开起来：没配对时用户需要看到的是"下一步做什么"，
		// 不是一个已经退出的子进程。
		notice = uiStartNotice(err)
		engine = uiserver.Static{Snap: uiFallbackSnapshot(paths, logger)}
	} else {
		engine = instance
	}

	server, err := uiserver.New(uiserver.Options{
		Paths: paths, Logger: logger, Engine: engine, Notice: notice, OnShutdown: cancelRun,
	})
	if err != nil {
		return err
	}
	port, err := server.Start(runCtx)
	if err != nil {
		return err
	}
	handshake, err := json.Marshal(uiHandshake{
		Bridge:  "jiawoheng-bridge-ui",
		Version: connector.Version,
		Port:    port,
		Token:   server.Token(),
		Home:    paths.Home,
		PID:     os.Getpid(),
	})
	if err != nil {
		return err
	}
	// stdout 只有这一行：日志一律走 stderr，桌面壳才能按行读出握手而不必猜。
	fmt.Fprintln(os.Stdout, string(handshake))

	if instance != nil {
		go func() {
			err := instance.Run(runCtx)
			switch {
			case err == nil, errors.Is(err, context.Canceled):
				return
			default:
				logger.Error("连通引擎退出，界面继续提供只读状态", "error", err)
				server.SetNotice("连通引擎已退出：" + err.Error())
			}
		}()
	}
	<-runCtx.Done()
	logger.Info("已按要求退出界面模式")
	return nil
}

// uiHandshake 是桌面壳与信风之间唯一的启动约定；字段变了就同时改 apps/desktop-ui。
type uiHandshake struct {
	Bridge  string `json:"bridge"`
	Version string `json:"version"`
	Port    int    `json:"port"`
	Token   string `json:"token"`
	Home    string `json:"home"`
	PID     int    `json:"pid"`
}

func uiStartNotice(err error) string {
	if errors.Is(err, os.ErrNotExist) {
		return "这台机器还没配对：在手机「我的 → 桌面」生成配对码，粘到状态页的连接框里点一下就行。"
	}
	return "连通引擎没能启动：" + err.Error()
}

// uiFallbackSnapshot 给引擎没起来时的界面兜底：显示的还是本机配置里的事实，不是空表。
func uiFallbackSnapshot(paths config.Paths, logger *slog.Logger) connector.Snapshot {
	cfg, err := paths.Load()
	if err != nil {
		logger.Warn("界面兜底时读不出配置，改用默认值", "error", err)
		cfg = config.Default()
	}
	base, err := cfg.APIBase()
	if err != nil {
		base = cfg.ServerURL
	}
	labels := make([]string, 0, len(cfg.Workspaces))
	for _, workspace := range cfg.Workspaces {
		label := workspace.Label
		if label == "" {
			label = filepath.Base(workspace.Path)
		}
		labels = append(labels, label)
	}
	return connector.Snapshot{
		Version:         connector.Version,
		DeviceName:      cfg.DeviceName,
		ServerURL:       base,
		Transport:       cfg.Transport,
		MaxParallel:     cfg.MaxParallel,
		TimeoutMinutes:  cfg.TimeoutMinutes,
		RequireApproval: cfg.RequireApproval,
		Workspaces:      labels,
	}
}
