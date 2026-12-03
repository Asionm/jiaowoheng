package connector

import "jiawoheng/desktop-bridge/internal/agent"

// Snapshot 是界面用的一屏事实，全部来自本机：连接状态取自这条会话本身，
// 云端说自己在线不算。
type Snapshot struct {
	Version         string
	DeviceName      string
	ServerURL       string
	Transport       string
	Online          bool
	LastConnected   string
	Tasks           []LocalTask
	Outbox          int
	AvailableAgents []string
	AgentReport     []string
	MaxParallel     int
	TimeoutMinutes  int
	RequireApproval bool
	WorkspaceRoot   string
	Workspaces      []string
}

// Snapshot 汇总当前连接、本机任务、上行队列与 Agent 探测结果。
func (c *Connector) Snapshot() Snapshot {
	manifests := c.registry.Manifests()
	available := make([]string, 0, len(manifests))
	for _, manifest := range manifests {
		if manifest.Available {
			available = append(available, manifest.ID)
		}
	}
	workspaces := make([]string, 0, len(c.cfg.Workspaces))
	for _, workspace := range c.cfg.Workspaces {
		label := workspace.Label
		if label == "" {
			label = workspace.Path
		}
		workspaces = append(workspaces, label)
	}
	return Snapshot{
		Version:         Version,
		DeviceName:      c.cfg.DeviceName,
		ServerURL:       mustBase(c.cfg),
		Transport:       c.cfg.Transport,
		Online:          c.online.Load(),
		LastConnected:   c.state.LastSeen(),
		Tasks:           c.runner.Tasks(),
		Outbox:          c.outboxLen(),
		AvailableAgents: available,
		AgentReport:     c.discovery.Report(),
		MaxParallel:     c.cfg.MaxParallel,
		TimeoutMinutes:  c.cfg.TimeoutMinutes,
		RequireApproval: c.cfg.RequireApproval,
		WorkspaceRoot:   c.cfg.WorkspaceRoot,
		Workspaces:      workspaces,
	}
}

// Redetect 让界面能触发一次重新探测：装好 CLI 不必重启信风。
func (c *Connector) Redetect() []agent.Manifest {
	c.redetect()
	return c.registry.Manifests()
}
