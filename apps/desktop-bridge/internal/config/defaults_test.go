package config

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestDefaultWorkspaceRootAvoidsSystemDriveOnWindows(t *testing.T) {
	root := DefaultWorkspaceRoot()
	if root == "" {
		t.Fatal("默认工作区根不能为空")
	}
	if runtime.GOOS == "windows" {
		volume := filepath.VolumeName(root)
		if strings.EqualFold(volume, "C:") {
			// 只有一块 C 盘的机器允许退回用户目录；多盘机器必须挑别的盘。
			if _, err := os.Stat(`D:\`); err == nil {
				t.Fatalf("有 D 盘却默认落在 %s", root)
			}
		}
	}
	if !filepath.IsAbs(root) {
		t.Fatalf("默认工作区根应为绝对路径: %q", root)
	}
}

func TestNormalizeFillsWorkspaceRoot(t *testing.T) {
	cfg := Default()
	cfg.WorkspaceRoot = "  "
	cfg.normalize()
	if cfg.WorkspaceRoot == "" {
		t.Fatal("空 workspace_root 应自动补默认值")
	}
	if cfg.WorkspaceRoot != strings.TrimSpace(cfg.WorkspaceRoot) {
		t.Fatal("workspace_root 应去空白")
	}
}

func TestMergeAgentOverridesTouchOnlyFormFields(t *testing.T) {
	cfg := Default()
	cfg.Agents["codebuddy"] = Agent{
		Args:       []string{"--keep"},
		PromptMode: "stdin",
	}
	merged := cfg.Merge(Panel{
		ServerURL:      cfg.ServerURL,
		Transport:      cfg.Transport,
		DeviceName:     cfg.DeviceName,
		MaxParallel:    cfg.MaxParallel,
		TimeoutMinutes: cfg.TimeoutMinutes,
		AgentOverrides: []AgentOverride{
			{
				ID: "codebuddy", Binary: `D:\tools\codebuddy.cmd`, Env: []string{"JWH_API_KEY=sk-test", "bad line", ""},
				Model: "glm-5.3", PermissionMode: "bypassPermissions",
			},
			// 内置清单外的 id 不被表单写入：表单只管 BuiltinAgentIDs。
			{ID: "codex", Binary: `D:\tools\codex.cmd`},
		},
	})
	codebuddy := merged.Agents["codebuddy"]
	if codebuddy.Binary != `D:\tools\codebuddy.cmd` {
		t.Fatalf("binary 没写进去: %q", codebuddy.Binary)
	}
	if len(codebuddy.Env) != 1 || codebuddy.Env[0] != "JWH_API_KEY=sk-test" {
		t.Fatalf("env 应只收 KEY=VALUE 行: %v", codebuddy.Env)
	}
	if codebuddy.Model != "glm-5.3" || codebuddy.PermissionMode != "bypassPermissions" {
		t.Fatalf("模型与工具授权没写进去: %+v", codebuddy)
	}
	if len(codebuddy.Args) != 1 || codebuddy.Args[0] != "--keep" || codebuddy.PromptMode != "stdin" {
		t.Fatalf("高级字段不能被界面保存抹掉: %+v", codebuddy)
	}
	if _, ok := merged.Agents["codex"]; ok {
		t.Fatalf("清单外的兜底不该被表单创建: %+v", merged.Agents)
	}
	// 表单回读要带上新字段，否则用户存好的模型/授权在界面上是空的，下一次保存就被清空。
	shown := merged.Panel().AgentOverrides
	if len(shown) != 1 || shown[0].Model != "glm-5.3" || shown[0].PermissionMode != "bypassPermissions" {
		t.Fatalf("Panel 回读缺字段: %+v", shown)
	}
}

func TestMergeAgentOverridesClearsBareEntry(t *testing.T) {
	cfg := Default()
	cfg.Agents["codebuddy"] = Agent{Binary: "codebuddy-old"}
	merged := cfg.Merge(Panel{
		ServerURL:      cfg.ServerURL,
		Transport:      cfg.Transport,
		DeviceName:     cfg.DeviceName,
		MaxParallel:    cfg.MaxParallel,
		TimeoutMinutes: cfg.TimeoutMinutes,
		AgentOverrides: []AgentOverride{{ID: "codebuddy", Binary: "", Env: nil}},
	})
	if _, ok := merged.Agents["codebuddy"]; ok {
		t.Fatal("清空兜底后只剩默认值的条目应删除")
	}
	yes := true
	cfg.Agents["codebuddy"] = Agent{Binary: "codebuddy-old", Enabled: &yes}
	merged = cfg.Merge(Panel{
		ServerURL:      cfg.ServerURL,
		Transport:      cfg.Transport,
		DeviceName:     cfg.DeviceName,
		MaxParallel:    cfg.MaxParallel,
		TimeoutMinutes: cfg.TimeoutMinutes,
		AgentOverrides: []AgentOverride{{ID: "codebuddy"}},
	})
	conf, ok := merged.Agents["codebuddy"]
	if !ok || conf.Binary != "" || conf.Enabled != &yes {
		t.Fatalf("带高级配置的条目只清 binary/env，不删条目: %+v", conf)
	}
}

func TestInWorkspaceRoot(t *testing.T) {
	cfg := Default()
	cfg.WorkspaceRoot = `D:\ws`
	if !cfg.InWorkspaceRoot(`D:\ws\tasks\a\work`) {
		t.Fatal("根内目录应放行")
	}
	if !cfg.InWorkspaceRoot(`D:\WS\other`) {
		t.Fatal("大小写不敏感")
	}
	if cfg.InWorkspaceRoot(`D:\ws-other\x`) {
		t.Fatal("前缀相近但不是根内")
	}
	if cfg.InWorkspaceRoot(`E:\elsewhere`) {
		t.Fatal("根外目录不放行")
	}
}
