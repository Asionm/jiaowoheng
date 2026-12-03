package store

import (
	"os"
	"path/filepath"
	"strconv"
	"testing"
	"time"
)

func TestLoadStateFromMissingFileStartsEmpty(t *testing.T) {
	state, err := LoadState(filepath.Join(t.TempDir(), "state.json"))
	if err != nil {
		t.Fatal(err)
	}
	if state.Seq("task-a") != 0 {
		t.Fatal("新机器不该有游标")
	}
}

func TestLoadStateReportsCorruptFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	if err := os.WriteFile(path, []byte("{坏掉的 JSON"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := LoadState(path); err == nil {
		t.Fatal("游标文件损坏必须报出来，否则所有任务都会从 seq=1 重发被判重复")
	}
}

func TestSaveIsAtomicAndReadableAgain(t *testing.T) {
	path := filepath.Join(t.TempDir(), "nested", "state.json")
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	state, err := LoadState(path)
	if err != nil {
		t.Fatal(err)
	}
	state.TouchConnected("2026-11-17T10:00:00Z")
	state.AddActive("task-a")
	if got := state.NextSeq("task-a"); got != 1 {
		t.Fatalf("首个序号应为 1，实际 %d", got)
	}
	if err := state.Save(); err != nil {
		t.Fatal(err)
	}
	// 临时文件不能留在目录里。
	entries, err := os.ReadDir(filepath.Dir(path))
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 1 {
		t.Fatalf("应只剩 state.json，实际 %v", entries)
	}

	reopened, err := LoadState(path)
	if err != nil {
		t.Fatal(err)
	}
	if reopened.Seq("task-a") != 1 || reopened.LastConnected == "" {
		t.Fatalf("状态没有落盘: %+v", reopened)
	}
	if len(reopened.Active()) != 1 {
		t.Fatalf("活跃任务没落盘: %v", reopened.Active())
	}
}

func TestSeenWindowDropsFramesOlderThanADay(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	state, err := LoadState(path)
	if err != nil {
		t.Fatal(err)
	}
	state.Remember("frame:new")
	if !state.Seen("frame:new") {
		t.Fatal("刚登记的下行帧必须被认成已处理")
	}

	// 把时间戳拨到 25 小时前：下一次登记会顺带淘汰它，补发的同号帧才能重新执行。
	state.SeenFrames["frame:new"] = time.Now().Add(-25 * time.Hour).Unix()
	state.Remember("frame:other")
	if state.Seen("frame:new") {
		t.Fatal("超过 24 小时的去重记录应失效")
	}
}

func TestRememberCapsSeenFrames(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	state, err := LoadState(path)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < seenFrameCap+50; i++ {
		state.Remember("frame-" + strconv.Itoa(i))
	}
	if len(state.SeenFrames) > seenFrameCap {
		t.Fatalf("去重表要有上限，实际 %d", len(state.SeenFrames))
	}
}

func TestActiveTasksAreIdempotent(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	state, err := LoadState(path)
	if err != nil {
		t.Fatal(err)
	}
	if added := state.AddActive("task-a"); !added {
		t.Fatal("首次登记应返回新增")
	}
	if added := state.AddActive("task-a"); added {
		t.Fatal("重复登记不该算新增")
	}
	if len(state.Active()) != 1 {
		t.Fatalf("活跃任务重复计数: %v", state.Active())
	}
	state.RemoveActive("task-a")
	if len(state.Active()) != 0 {
		t.Fatalf("取消后仍留有活跃任务: %v", state.Active())
	}
	// 删掉不存在的不该影响别人。
	state.AddActive("task-b")
	state.RemoveActive("task-missing")
	if state.Active()[0] != "task-b" {
		t.Fatalf("误删其它任务: %v", state.Active())
	}
}
