// Package connector 是常驻循环：连云端、接单、跑 Agent、把事件写回上行队列。
//
// 边界很明确：云端决定"要不要跑"，桌面决定"能不能跑"。目录白名单、审批、并发与超时
// 都在这层生效，云端下发改不动它们。
package connector

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// 本地拒绝原因码：手机端直接读这些字符串，所以要稳定、可读。
const (
	ReasonAgentUnavailable = "agent_unavailable"
	ReasonWorkdirRejected  = "workdir_not_allowed"
	ReasonWorkdirMissing   = "workdir_unavailable"
	ReasonQueueFull        = "local_queue_full"
	ReasonDeniedOnDesktop  = "denied_on_desktop"
)

// Decision 是一次接单判定。
type Decision struct {
	Reject     bool
	ReasonCode string
	Reason     string
	Workdir    string
	Approval   bool
}

// Policy 只做本地闸门判定，不碰网络也不写库。
type Policy struct {
	Config config.Config
	Paths  config.Paths
	// MaxLocalQueue 是并发满了以后本地排队的上限。
	MaxLocalQueue int
}

// NewPolicy 构造闸门。
func NewPolicy(cfg config.Config, paths config.Paths) *Policy {
	return &Policy{Config: cfg, Paths: paths, MaxLocalQueue: 64}
}

// Check 判定任务能否在本机执行：Agent 是否可用、目录是否在白名单内、是否需要桌面审批。
func (p *Policy) Check(spec protocol.TaskSpec, adapter agent.Adapter, queued int) (Decision, error) {
	manifest := adapter.Manifest()
	if !manifest.Available {
		return Decision{Reject: true, ReasonCode: ReasonAgentUnavailable,
			Reason: "本机未探测到 " + spec.Agent}, nil
	}
	workdir, err := p.workdir(spec)
	if err != nil {
		return Decision{}, err
	}
	if strings.TrimSpace(spec.Workdir) != "" {
		workspace, ok := p.Config.WorkspaceFor(spec.Workdir)
		if !ok && !p.Config.InWorkspaceRoot(spec.Workdir) {
			return Decision{Reject: true, ReasonCode: ReasonWorkdirRejected,
				Reason: fmt.Sprintf("%s 没授权给这台电脑（到桌面「配置 → 高级设置 → 额外授权目录」里添加）", spec.Workdir)}, nil
		}
		if ok && workspace.Writable {
			if err := os.MkdirAll(workspace.Path, 0o700); err != nil {
				return Decision{Reject: true, ReasonCode: ReasonWorkdirMissing,
					Reason: "目标目录不可写：" + err.Error()}, nil
			}
		}
	}
	if err := os.MkdirAll(workdir, 0o700); err != nil {
		return Decision{Reject: true, ReasonCode: ReasonWorkdirMissing,
			Reason: "无法创建任务工作目录：" + err.Error()}, nil
	}
	if queued >= p.MaxLocalQueue {
		return Decision{Reject: true, ReasonCode: ReasonQueueFull,
			Reason: fmt.Sprintf("本机排队已满（%d），稍后重新指派", p.MaxLocalQueue)}, nil
	}
	return Decision{
		Workdir:  workdir,
		Approval: p.NeedsApproval(spec, manifest),
	}, nil
}

// workdir 解析实际执行目录：任务给了就用任务给的（已过白名单或在工作区根内）；
// 没给则落在默认工作区根的 tasks/<task_id>/work——一个任务一个子文件夹，
// 天然在受控范围内，也不占系统盘。工作区根没配好时退回 runs 目录兜底。
// 适配器自带的默认目录只用于上报给手机端预选，不参与这里的落盘决策，省掉一层配置歧义。
func (p *Policy) workdir(spec protocol.TaskSpec) (string, error) {
	taskDir := func(root string) string {
		return filepath.Join(root, "tasks", config.SanitizeName(spec.TaskID), "work")
	}
	root := strings.TrimSpace(p.Config.WorkspaceRoot)
	if strings.TrimSpace(spec.Workdir) != "" {
		dir, err := filepath.Abs(spec.Workdir)
		if err != nil {
			return "", err
		}
		// 手机端的「Agent 默认目录」就是把工作区根本身传下来，等价于没指定：
		// 任务一律进自己的子文件夹，谁都不在根里裸跑。
		if root != "" {
			if base, berr := filepath.Abs(root); berr == nil &&
				strings.EqualFold(filepath.Clean(base), filepath.Clean(dir)) {
				return taskDir(base), nil
			}
		}
		return dir, nil
	}
	if root != "" {
		return taskDir(root), nil
	}
	return filepath.Join(p.Paths.Run(spec.TaskID), "work"), nil
}

// NeedsApproval 决定是否停在 awaiting_approval 等桌面确认。
//
// 三个来源任一为真就要审：全局开关、手机端 permission_mode=ask、适配器自身默认（shell）。
func (p *Policy) NeedsApproval(spec protocol.TaskSpec, manifest agent.Manifest) bool {
	if p.Config.RequireApproval || manifest.RequireApproval {
		return true
	}
	return strings.EqualFold(strings.TrimSpace(spec.PermissionMode), "ask")
}

// RunDir 是任务的本机目录。
func (p *Policy) RunDir(taskID string) string { return p.Paths.Run(taskID) }

// Sentinel 是审批落点：桌面 CLI 或下行 task.approve/task.deny 都写这个文件，
// 执行侧只轮询文件是否存在，重启后已经点过的确认依然有效。
func (p *Policy) Sentinel(taskID string, approved bool) string {
	name := "DENIED"
	if approved {
		name = "APPROVED"
	}
	return filepath.Join(p.Paths.Run(taskID), name)
}

// ReadSentinel 返回已存在的审批决定。
func (p *Policy) ReadSentinel(taskID string) (approved bool, decided bool) {
	if fileExists(p.Sentinel(taskID, true)) {
		return true, true
	}
	if fileExists(p.Sentinel(taskID, false)) {
		return false, true
	}
	return false, false
}

// WriteSentinel 记录审批决定，附带一句给人看的原因。
// 反悔要能覆盖，所以写完新的就删掉对面那个，否则 ReadSentinel 会一直命中先写的那个。
func (p *Policy) WriteSentinel(taskID string, approved bool, reason string) error {
	path := p.Sentinel(taskID, approved)
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	if err := os.WriteFile(path, []byte(strings.TrimSpace(reason)+"\n"), 0o600); err != nil {
		return err
	}
	if err := os.Remove(p.Sentinel(taskID, !approved)); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	return nil
}

func fileExists(path string) bool {
	info, err := os.Stat(path)
	return err == nil && !info.IsDir()
}
