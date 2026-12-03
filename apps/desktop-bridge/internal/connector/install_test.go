package connector

import (
	"context"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// missingDiscovery 造一个"codebuddy 压根没装"的本机：原因用真实探测表的前缀，
// 自动安装的门控就是认这个前缀。
func missingDiscovery() *agent.Discovery {
	return &agent.Discovery{Candidates: []agent.Candidate{
		{ID: "codebuddy", Label: "CodeBuddy Code",
			Reason: "PATH 与常见安装目录里没找到 codebuddy（可在 config.toml 的 agents.codebuddy.binary 指定绝对路径）"},
		{ID: "shell", Label: "自定义命令", Reason: "未配置 [[agents]] shell 段"},
	}}
}

// newInstallConnector 与 newTestConnector 同一套路径/设备凭据，但探测与安装都可注入。
func newInstallConnector(t *testing.T, mutate func(*config.Config), discover func() *agent.Discovery, install func() (string, error)) *Connector {
	t.Helper()
	paths := testPaths(t)
	cfg := config.Default()
	if mutate != nil {
		mutate(&cfg)
	}
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	if err := config.SaveDevice(paths, config.Device{
		DeviceID:  "3f6b5f2f-0d0d-4b1a-9c1a-1f2e3d4c5b6a",
		Token:     "bt-faketoken-for-tests-only",
		ServerURL: "http://127.0.0.1:1/api/v1",
		PairedAt:  protocol.Stamp(),
	}); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(func() { cancel(); time.Sleep(20 * time.Millisecond) })
	instance, err := New(ctx, paths, Options{
		Logger: discardLogger(),
		DiscoverFunc: func(context.Context, config.Config, config.Paths) *agent.Discovery {
			return discover()
		},
		InstallFunc: func(_ context.Context, _ string) (string, error) {
			return install()
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	return instance
}

func TestPendingInstallsReportsMissingBuiltinOnly(t *testing.T) {
	instance := newInstallConnector(t, nil, missingDiscovery, func() (string, error) {
		return "", nil
	})
	jobs := instance.PendingInstalls()
	if len(jobs) != 1 || jobs[0].ID != "codebuddy" {
		t.Fatalf("只有没装的 codebuddy 该出现在待安装清单，得到：%v", jobs)
	}
	if !agent.IsMissingInstall(jobs[0].Reason) {
		t.Fatalf("待安装任务的原因应是「没找到」，得到：%q", jobs[0].Reason)
	}
}

func TestPendingInstallsSkipsCustomBinaryAndDisabled(t *testing.T) {
	instance := newInstallConnector(t, func(cfg *config.Config) {
		conf := cfg.Agents["codebuddy"]
		conf.Binary = "D:/tools/codebuddy.cmd"
		cfg.Agents["codebuddy"] = conf
	}, missingDiscovery, func() (string, error) { return "", nil })
	if jobs := instance.PendingInstalls(); len(jobs) != 0 {
		t.Fatalf("用户已指定自定义 binary 时不应自动安装，得到：%v", jobs)
	}

	disabled := false
	instance2 := newInstallConnector(t, func(cfg *config.Config) {
		conf := cfg.Agents["codebuddy"]
		conf.Enabled = &disabled
		cfg.Agents["codebuddy"] = conf
	}, missingDiscovery, func() (string, error) { return "", nil })
	if jobs := instance2.PendingInstalls(); len(jobs) != 0 {
		t.Fatalf("已禁用的 CLI 不应自动安装，得到：%v", jobs)
	}
}

func TestInstallAgentInstallsThenRedetects(t *testing.T) {
	installed := false
	discover := func() *agent.Discovery {
		if installed {
			return &agent.Discovery{Candidates: []agent.Candidate{{
				ID: "codebuddy", Label: "CodeBuddy Code",
				Manifest: agent.Manifest{ID: "codebuddy", Label: "CodeBuddy Code", Available: true, Version: "2.178.1"},
				Adapter:  available("codebuddy"),
			}}}
		}
		return missingDiscovery()
	}
	instance := newInstallConnector(t, nil, discover, func() (string, error) {
		installed = true
		return "已通过 npm 安装 @tencent-ai/codebuddy-code", nil
	})

	note, err := instance.InstallAgent(context.Background(), "codebuddy")
	if err != nil {
		t.Fatalf("InstallAgent: %v", err)
	}
	if note == "" {
		t.Fatal("安装说明不该是空的")
	}
	agents := instance.Agents()
	if len(agents) != 1 || !agents[0].Available {
		t.Fatalf("装完应重新探测出可用的 codebuddy，得到：%v", agents)
	}
}

func TestInstallAgentRefusesUnknownIDAndCustomBinary(t *testing.T) {
	instance := newInstallConnector(t, nil, missingDiscovery, func() (string, error) { return "", nil })
	if _, err := instance.InstallAgent(context.Background(), "notepad"); err == nil {
		t.Fatal("插件库里没有的 id 应拒绝")
	}
	// gemini 登记了 npm 包但还没有解析器：装了也接不了单，不给自动装。
	if _, err := instance.InstallAgent(context.Background(), "gemini"); err == nil {
		t.Fatal("还没有解析器的条目应拒绝自动安装")
	}
	// codex 是完整登记的条目：允许走自动安装（这里不真装，只验不拒绝）。
	if _, err := instance.InstallAgent(context.Background(), "codex"); err != nil {
		t.Fatalf("插件库完整登记的 codex 应允许安装请求: %v", err)
	}

	custom := newInstallConnector(t, func(cfg *config.Config) {
		conf := cfg.Agents["codebuddy"]
		conf.Binary = "D:/tools/codebuddy.cmd"
		cfg.Agents["codebuddy"] = conf
	}, missingDiscovery, func() (string, error) { return "", nil })
	if _, err := custom.InstallAgent(context.Background(), "codebuddy"); err == nil {
		t.Fatal("已配置自定义 binary 时应拒绝安装")
	}
}
