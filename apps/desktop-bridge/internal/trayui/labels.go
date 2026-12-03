// Package trayui 只负责把本机事实翻译成人话，不碰任何界面库：
// 托盘能显示的字符有限，措辞要能单测，不能靠肉眼看菜单。
package trayui

import (
	"fmt"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/connector"
)

// Header 是托盘提示与菜单首行共用的状态摘要。
func Header(s connector.Snapshot) string {
	parts := []string{"交我衡 · 信风", Connection(s)}
	if awaiting := len(Phased(s, connector.PhaseAwaitingApproval)); awaiting > 0 {
		parts = append(parts, fmt.Sprintf("等你确认 %d", awaiting))
	}
	if running := len(Phased(s, connector.PhaseRunning)); running > 0 {
		parts = append(parts, fmt.Sprintf("执行中 %d", running))
	}
	if queued := len(Phased(s, connector.PhaseQueued)); queued > 0 {
		parts = append(parts, fmt.Sprintf("排队 %d", queued))
	}
	if s.Outbox > 0 {
		parts = append(parts, fmt.Sprintf("待上行 %d", s.Outbox))
	}
	return strings.Join(parts, " · ")
}

// Connection 说的是这条连接本身：连上就叫在线，云端那边怎么记的与这里无关。
func Connection(s connector.Snapshot) string {
	if s.Online {
		return "在线"
	}
	if s.LastConnected == "" {
		return "未连上"
	}
	return "掉线重连中"
}

// StatusLines 是菜单顶部的只读信息，一行一条。
func StatusLines(s connector.Snapshot) []string {
	line := Connection(s)
	if s.LastConnected != "" {
		line += " · 最近握手 " + ClockTime(s.LastConnected)
	}
	out := []string{
		line,
		fmt.Sprintf("云端 %s（%s）", s.ServerURL, s.Transport),
		fmt.Sprintf("上行队列 %d 条", s.Outbox),
		"可用 Agent " + OrNone(s.AvailableAgents),
		fmt.Sprintf("闸门 并发 %d · 超时 %d 分钟 · 要我确认 %s · 白名单 %s",
			s.MaxParallel, s.TimeoutMinutes, yesNo(s.RequireApproval), WorkdirCount(s)),
		fmt.Sprintf("本机 %s · 信风 v%s", s.DeviceName, s.Version),
	}
	return out
}

// Tooltip 是鼠标悬停在托盘图标上看到的一句话。
// Windows 的提示缓冲是 128 个 UTF-16 单元，写满会连结束符一起顶掉，所以这里留足余量。
func Tooltip(s connector.Snapshot) string {
	return clamp(Header(s), 100)
}

// TaskHeader 是「本机任务」那一栏的标题：收起子菜单也能看出有没有事要办。
func TaskHeader(s connector.Snapshot) string {
	total := len(s.Tasks)
	if total == 0 {
		return "本机任务 · 空闲"
	}
	out := fmt.Sprintf("本机任务 · %d 个", total)
	if awaiting := len(Phased(s, connector.PhaseAwaitingApproval)); awaiting > 0 {
		out += fmt.Sprintf("（等你确认 %d）", awaiting)
	}
	return out
}

// clamp 把提示压进托盘能装下的长度：宁可少说后半句，也不要顶掉结束符。
func clamp(value string, limit int) string {
	runes := []rune(value)
	if len(runes) <= limit {
		return value
	}
	return string(runes[:limit])
}

// TaskLine 把一个本机任务写成一行菜单项。
func TaskLine(task connector.LocalTask) string {
	title := strings.TrimSpace(task.Title)
	if title == "" {
		title = "（无标题）"
	}
	if runes := []rune(title); len(runes) > 24 {
		title = string(runes[:24]) + "…"
	}
	if task.Phase == connector.PhaseRunning {
		return fmt.Sprintf("%s · %s · %s %s", title, task.Agent, PhaseText(task.Phase), Elapsed(task.Elapsed))
	}
	return fmt.Sprintf("%s · %s · %s", title, task.Agent, PhaseText(task.Phase))
}

// PhaseText 是本机阶段的人话，托盘与桌面界面共用同一份措辞，
// 免得两个界面把同一个阶段说成两种话。
func PhaseText(phase string) string {
	switch phase {
	case connector.PhaseQueued:
		return "本地排队"
	case connector.PhaseAwaitingApproval:
		return "等你确认"
	default:
		return "执行中"
	}
}

// Phased 按本机阶段挑任务。
func Phased(s connector.Snapshot, phase string) []connector.LocalTask {
	out := make([]connector.LocalTask, 0, len(s.Tasks))
	for _, task := range s.Tasks {
		if task.Phase == phase {
			out = append(out, task)
		}
	}
	return out
}

// Elapsed 把运行时长写成中文，秒级够用即可，托盘不是秒表。
func Elapsed(d time.Duration) string {
	if d < 0 {
		d = 0
	}
	switch {
	case d < time.Minute:
		return fmt.Sprintf("%d 秒", int(d.Seconds()))
	case d < time.Hour:
		return fmt.Sprintf("%d 分 %d 秒", int(d.Minutes()), int(d.Seconds())%60)
	default:
		return fmt.Sprintf("%d 小时 %d 分", int(d.Hours()), int(d.Minutes())%60)
	}
}

// ClockTime 把 state.json 里的 UTC 时间写成机器本地时分的时分秒；解析不动就原样给回。
func ClockTime(stamp string) string {
	parsed, err := time.Parse(time.RFC3339Nano, stamp)
	if err != nil {
		return stamp
	}
	return parsed.Local().Format("15:04:05")
}

func WorkdirCount(s connector.Snapshot) string {
	if len(s.Workspaces) == 0 {
		return "0 个目录"
	}
	return fmt.Sprintf("%d 个目录", len(s.Workspaces))
}

func OrNone(values []string) string {
	if len(values) == 0 {
		return "（没有）"
	}
	return strings.Join(values, "、")
}

func yesNo(value bool) string {
	if value {
		return "是"
	}
	return "否"
}
