package uiserver

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// historyLimit 是一次给界面的历史条数：任务页要的是"最近干了什么"，不是全量台账。
const historyLimit = 50

// historyMeta 对应 runs/<task_id>/meta.json：每个任务结束都会落一份终态事实，
// 它就是历史记录的唯一事实源——不新加持久化，重启与重装都不丢。
type historyMeta struct {
	Title     string `json:"title"`
	Agent     string `json:"agent"`
	Workdir   string `json:"workdir"`
	State     string `json:"state"`
	ExitCode  int    `json:"exit_code"`
	Summary   string `json:"summary"`
	ErrorCode string `json:"error_code"`
	WrittenAt string `json:"written_at"`
}

type historyTaskView struct {
	ID        string `json:"id"`
	Title     string `json:"title"`
	Agent     string `json:"agent"`
	State     string `json:"state"`
	StateText string `json:"state_text"`
	Summary   string `json:"summary,omitempty"`
	ErrorCode string `json:"error_code,omitempty"`
	WrittenAt string `json:"written_at"`
	HasLog    bool   `json:"has_log"`
}

// historyTasks 扫 runs/ 目录取最近的任务终态。目录缺、meta 缺、解析失败
// 都只是"这一条拿不出来"，不拦其余历史；排序按写入时间倒序。
func historyTasks(runsDir string) []historyTaskView {
	entries, err := os.ReadDir(runsDir)
	if err != nil {
		return nil
	}
	out := make([]historyTaskView, 0, len(entries))
	for _, entry := range entries {
		if !entry.IsDir() || strings.HasPrefix(entry.Name(), ".") {
			continue
		}
		dir := filepath.Join(runsDir, entry.Name())
		view, ok := historyOf(filepath.Join(dir, "meta.json"), filepath.Join(dir, "raw.log"), entry.Name())
		if ok {
			out = append(out, view)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].WrittenAt > out[j].WrittenAt })
	if len(out) > historyLimit {
		out = out[:historyLimit]
	}
	return out
}

func historyOf(metaPath, logPath, id string) (historyTaskView, bool) {
	data, err := os.ReadFile(metaPath)
	if err != nil {
		return historyTaskView{}, false
	}
	var meta historyMeta
	if err := json.Unmarshal(data, &meta); err != nil {
		return historyTaskView{}, false
	}
	_, logErr := os.Stat(logPath)
	return historyTaskView{
		ID:        id,
		Title:     meta.Title,
		Agent:     meta.Agent,
		State:     meta.State,
		StateText: historyStateText(meta.State),
		Summary:   meta.Summary,
		ErrorCode: meta.ErrorCode,
		WrittenAt: meta.WrittenAt,
		HasLog:    logErr == nil,
	}, true
}

// historyStateText 把落盘状态翻成界面措辞；未知状态如实说"已结束"，不编造。
func historyStateText(state string) string {
	switch state {
	case "succeeded":
		return "已完成"
	case "failed":
		return "失败"
	case "cancelled":
		return "已取消"
	default:
		return "已结束"
	}
}

// validRunID 只放行安全的目录名：日志端点按 ID 拼路径，穿越与分隔符在这层挡死。
func validRunID(id string) bool {
	if id == "" || len(id) > 128 || id != filepath.Base(id) {
		return false
	}
	for _, ch := range id {
		switch {
		case ch >= '0' && ch <= '9', ch >= 'a' && ch <= 'z', ch >= 'A' && ch <= 'Z',
			ch == '-', ch == '_':
		default:
			return false
		}
	}
	return true
}
