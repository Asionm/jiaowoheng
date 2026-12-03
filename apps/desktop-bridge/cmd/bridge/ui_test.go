package main

import (
	"context"
	"io"
	"log/slog"
	"path/filepath"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/agent/mockagent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
)

// 启动绝不装包的胶水测试：这台电脑没装 codebuddy 时，启动流程一个 npm 命令
// 都不该跑——没装就是没装，装不装由用户在状态页点「安装」按钮自己决定。
// PendingInstalls 只负责把"有哪些可以装"报给界面，安装永远等用户的动作。
func TestStartupNeverInstallsWithoutUserAction(t *testing.T) {
	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	if err := config.SaveDevice(paths, config.Device{
		DeviceID: "device-test", Token: "token-test", ServerURL: cfg.ServerURL,
	}); err != nil {
		t.Fatal(err)
	}

	fake := mockagent.New(paths.Runs())
	installed := false
	installCalls := 0
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	instance, err := connector.New(ctx, paths, connector.Options{
		Logger: slog.New(slog.NewTextHandler(io.Discard, nil)),
		DiscoverFunc: func(context.Context, config.Config, config.Paths) *agent.Discovery {
			if installed {
				return &agent.Discovery{Candidates: []agent.Candidate{{
					ID: "codebuddy", Label: "CodeBuddy Code",
					Manifest: agent.Manifest{ID: "codebuddy", Label: "CodeBuddy Code", Available: true, Version: "2.178.1"},
					Adapter:  fake,
				}}}
			}
			return &agent.Discovery{Candidates: []agent.Candidate{{
				ID: "codebuddy", Label: "CodeBuddy Code",
				Reason: "PATH 与常见安装目录里没找到 codebuddy（可在 config.toml 的 agents.codebuddy.binary 指定绝对路径）",
			}}}
		},
		InstallFunc: func(_ context.Context, _ string) (string, error) {
			installCalls++
			installed = true
			return "已通过 npm 安装 @tencent-ai/codebuddy-code", nil
		},
	})
	if err != nil {
		t.Fatal(err)
	}

	// 启动即定调：候选清单里有待装的 CLI，但没有任何安装发生。
	if jobs := instance.PendingInstalls(); len(jobs) == 0 {
		t.Fatal("没装的 CLI 要进 PendingInstalls，状态页才有安装入口")
	}
	if installCalls != 0 {
		t.Fatalf("启动流程不应自动安装，实际调用 %d 次", installCalls)
	}
	if agents := instance.Agents(); len(agents) != 0 && agents[0].Available {
		t.Fatalf("没装的 CLI 不该被探测成可用: %+v", agents)
	}

	// 用户点「安装」按钮才装：装完自动重新探测出可用的 codebuddy。
	if _, err := instance.InstallAgent(ctx, "codebuddy"); err != nil {
		t.Fatalf("用户主动安装应成功: %v", err)
	}
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if agents := instance.Agents(); len(agents) == 1 && agents[0].Available {
			if installCalls != 1 {
				t.Fatalf("安装应只跑一次，实际 %d 次", installCalls)
			}
			return
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatalf("装完应重新探测出可用的 codebuddy，实际：%+v（安装调用 %d 次）", instance.Agents(), installCalls)
}
