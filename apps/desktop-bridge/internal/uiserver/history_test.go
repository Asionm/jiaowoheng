package uiserver

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestHistoryTasksReadsRunMetaInReverseChronology(t *testing.T) {
	runs := t.TempDir()
	write := func(id, state, writtenAt string, withLog bool) {
		dir := filepath.Join(runs, id)
		if err := os.MkdirAll(dir, 0o700); err != nil {
			t.Fatal(err)
		}
		meta := historyMeta{Title: "任务 " + id, Agent: "codebuddy", State: state,
			Summary: "跑完了", ErrorCode: "", WrittenAt: writtenAt}
		data, err := json.Marshal(meta)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(dir, "meta.json"), data, 0o600); err != nil {
			t.Fatal(err)
		}
		if withLog {
			if err := os.WriteFile(filepath.Join(dir, "raw.log"), []byte("log"), 0o600); err != nil {
				t.Fatal(err)
			}
		}
	}
	write("task-aaa", "succeeded", "2026-11-19T09:00:00Z", true)
	write("task-bbb", "failed", "2026-11-19T10:00:00Z", false)
	write("task-ccc", "cancelled", "2026-11-19T08:00:00Z", true)
	// 没有 meta 的目录（比如正在跑的任务）不能让历史整体失败。
	if err := os.MkdirAll(filepath.Join(runs, "task-running"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(runs, "loose.txt"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}

	tasks := historyTasks(runs)
	if len(tasks) != 3 {
		t.Fatalf("应读出 3 条历史，实际 %+v", tasks)
	}
	if tasks[0].ID != "task-bbb" {
		t.Fatalf("按写入时间倒序，最新在前: %+v", tasks)
	}
	if tasks[0].StateText != "失败" || tasks[1].StateText != "已完成" || tasks[2].StateText != "已取消" {
		t.Fatalf("状态措辞不对: %+v", tasks)
	}
	if tasks[0].HasLog {
		t.Fatalf("没有 raw.log 的条目不能标记 has_log: %+v", tasks[0])
	}
	if !tasks[1].HasLog {
		t.Fatalf("有 raw.log 的条目要标记 has_log: %+v", tasks[1])
	}
}

func TestHistoryStateTextAndRunIDValidation(t *testing.T) {
	if historyStateText("succeeded") != "已完成" || historyStateText("weird") != "已结束" {
		t.Fatal("状态措辞映射不对")
	}
	if !validRunID("task-abc_123") {
		t.Fatal("正常任务 ID 应放行")
	}
	for _, bad := range []string{"", "..", "a/b", "a\\b", "a:b", "a.b", "含中文", "x?y"} {
		if validRunID(bad) {
			t.Fatalf("不安全的任务 ID 必须拒绝: %q", bad)
		}
	}
}
