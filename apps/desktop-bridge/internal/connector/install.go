package connector

import (
	"context"
	"fmt"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/config"
)

// InstallJob 描述一个"没装但可以自动装"的插件库 CLI。
type InstallJob struct {
	ID     string `json:"id"`
	Reason string `json:"reason"`
}

// PendingInstalls 扫一遍探测候选，报出可以走 npm 自动安装的插件库 CLI。
//
// 三个闸门保证"无感"不越界：
//  1. 用户已经在 config.toml 里写了自定义 binary —— 那是路径问题，不是没装，不代劳；
//  2. 探测原因必须是"压根没找到"，装了跑不起来（Node 太旧、没登录）不归安装管；
//  3. 条目必须在插件库登记了 npm 来源且能接单——还没有解析器的（Gemini 等）
//     装了也接不了单，只给手动安装指引。
func (c *Connector) PendingInstalls() []InstallJob {
	jobs := []InstallJob{}
	for _, candidate := range c.discovery.Candidates {
		if candidate.Available() {
			continue
		}
		if !installableConfig(c.cfg, candidate.ID) {
			continue
		}
		if !agent.AutoInstallableID(candidate.ID) {
			continue
		}
		if agent.IsMissingInstall(candidate.Reason) {
			jobs = append(jobs, InstallJob{ID: candidate.ID, Reason: candidate.Reason})
		}
	}
	return jobs
}

// installableConfig 只在用户没给自定义 binary、也没禁用时才允许自动安装。
func installableConfig(cfg config.Config, id string) bool {
	conf := cfg.Agents[id]
	if conf.Binary != "" {
		return false
	}
	return conf.Enabled == nil || *conf.Enabled
}

// InstallAgent 安装一个插件库 CLI 并立刻重新探测，返回给界面看的安装说明。
//
// 安装函数可注入：测试不真跑 npm。装完的重新探测只换适配器表，
// 不动正在跑的任务——与界面上的「重新探测」走同一条路。
func (c *Connector) InstallAgent(ctx context.Context, id string) (string, error) {
	if !agent.AutoInstallableID(id) {
		return "", fmt.Errorf("不支持自动安装 %s：插件库里没有它的 npm 安装方式（或还没有解析器），自定义 CLI 用 config.toml 的 [[agents]] 段接入", id)
	}
	if !installableConfig(c.cfg, id) {
		return "", fmt.Errorf("agents.%s.binary 已配置自定义路径，不会自动安装；请确认那个路径本身", id)
	}
	install := c.installFn
	if install == nil {
		install = agent.InstallCLI
	}
	note, err := install(ctx, id)
	if err != nil {
		return "", err
	}
	c.redetect()
	return note, nil
}
