package store

import (
	"os"
	"path/filepath"
	"testing"

	"jiawoheng/desktop-bridge/internal/protocol"
)

func openTestOutbox(t *testing.T) (*Outbox, *State, string) {
	t.Helper()
	dir := t.TempDir()
	state, err := LoadState(filepath.Join(dir, "state.json"))
	if err != nil {
		t.Fatal(err)
	}
	outbox, err := OpenOutbox(filepath.Join(dir, "outbox", "events.jsonl"), state)
	if err != nil {
		t.Fatal(err)
	}
	return outbox, state, dir
}

func TestOutboxSeqIsMonotonicPerTask(t *testing.T) {
	outbox, _, _ := openTestOutbox(t)

	first, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{"k": 1})
	if err != nil {
		t.Fatal(err)
	}
	second, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{"k": 2})
	if err != nil {
		t.Fatal(err)
	}
	other, err := outbox.Append(protocol.TypeTaskState, "task-b", map[string]any{"state": "running"})
	if err != nil {
		t.Fatal(err)
	}
	if *first.Seq != 1 || *second.Seq != 2 {
		t.Fatalf("同一任务序号必须连续递增，实际 %v, %v", *first.Seq, *second.Seq)
	}
	if *other.Seq != 1 {
		t.Fatalf("另一个任务应从 1 开始，实际 %v", *other.Seq)
	}
	frames, corrupt := outbox.Pending(10)
	if corrupt != 0 {
		t.Fatalf("不该有坏行: %d", corrupt)
	}
	if len(frames) != 3 {
		t.Fatalf("队列应有 3 帧，实际 %d", len(frames))
	}
}

func TestOutboxSurvivesReopen(t *testing.T) {
	outbox, state, dir := openTestOutbox(t)
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{}); err != nil {
		t.Fatal(err)
	}

	reopened, err := LoadState(filepath.Join(dir, "state.json"))
	if err != nil {
		t.Fatal(err)
	}
	again, err := OpenOutbox(filepath.Join(dir, "outbox", "events.jsonl"), reopened)
	if err != nil {
		t.Fatal(err)
	}
	next, err := again.Append(protocol.TypeTaskProgress, "task-a", map[string]any{})
	if err != nil {
		t.Fatal(err)
	}
	// 重启后不能复用已经发过的序号，否则云端按 (task_id, seq) 幂等会把它当重复静默丢掉。
	if *next.Seq != 2 {
		t.Fatalf("重开后序号应接着走，实际 %v（旧 state=%v）", *next.Seq, state.Seq("task-a"))
	}
}

func TestTruncateDropsOnlyAckedFramesAndRaisesLocalCursor(t *testing.T) {
	outbox, state, _ := openTestOutbox(t)
	for i := 0; i < 4; i++ {
		if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{"i": i}); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-b", map[string]any{}); err != nil {
		t.Fatal(err)
	}

	dropped, err := outbox.Truncate(map[string]int64{"task-a": 2})
	if err != nil {
		t.Fatal(err)
	}
	if dropped != 2 {
		t.Fatalf("应丢掉 seq<=2 的两帧，实际 %d", dropped)
	}
	frames, _ := outbox.Pending(10)
	if len(frames) != 3 {
		t.Fatalf("剩下 a 的 3、4 与 b 的 1，实际 %d", len(frames))
	}
	// 水位低于本地已分配值时不回头：本地游标必须保持已写过的最大值，旧序号不能重用。
	if state.Seq("task-a") != 4 {
		t.Fatalf("游标被水位带退了，实际 %d", state.Seq("task-a"))
	}

	next, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{})
	if err != nil {
		t.Fatal(err)
	}
	if *next.Seq != 5 {
		t.Fatalf("截断后新帧序号不能倒退，实际 %v", *next.Seq)
	}
}

func TestTruncateRaisesCursorWhenLocalFileWasCleared(t *testing.T) {
	outbox, state, _ := openTestOutbox(t)
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	if err := outbox.Clear(); err != nil {
		t.Fatal(err)
	}
	// 模拟"本地游标被回滚、云端已经见到更高水位"：水位必须把游标抬上去。
	state.MarkSeq("task-a", 7)
	next, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{})
	if err != nil {
		t.Fatal(err)
	}
	if *next.Seq != 8 {
		t.Fatalf("游标要跟上涨到 8，实际 %v", *next.Seq)
	}
}

func TestTruncateKeepsFramesOfUnknownTask(t *testing.T) {
	outbox, _, _ := openTestOutbox(t)
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-b", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	dropped, err := outbox.Truncate(map[string]int64{"task-a": 1})
	if err != nil {
		t.Fatal(err)
	}
	if dropped != 1 || outbox.Len() != 1 {
		t.Fatalf("只该清掉水位覆盖到的任务，dropped=%d len=%d", dropped, outbox.Len())
	}
}

func TestDropHeadRecoversStuckQueue(t *testing.T) {
	outbox, _, _ := openTestOutbox(t)
	for i := 0; i < 3; i++ {
		if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{"i": i}); err != nil {
			t.Fatal(err)
		}
	}
	dropped, remaining, err := outbox.DropHead()
	if err != nil {
		t.Fatal(err)
	}
	if remaining != 2 {
		t.Fatalf("应剩 2 帧，实际 %d", remaining)
	}
	if dropped == nil || *dropped.Seq != 1 {
		t.Fatalf("要交出被丢的队头帧供本地日志记录，实际 %+v", dropped)
	}
	frames, _ := outbox.Pending(10)
	if *frames[0].Seq != 2 {
		t.Fatalf("队头应前进到 seq=2，实际 %v", *frames[0].Seq)
	}
	for want := int64(2); want <= 3; want++ {
		last, remaining, err := outbox.DropHead()
		if err != nil {
			t.Fatal(err)
		}
		if last == nil || *last.Seq != want {
			t.Fatalf("每次只丢队头 %d，实际 %+v", want, last)
		}
		if want == 3 && remaining != 0 {
			t.Fatalf("最后一帧丢掉后队列应清空，remaining=%d", remaining)
		}
	}
	if got, _ := outbox.Pending(10); len(got) != 0 {
		t.Fatalf("队列没清干净，实际 %d", len(got))
	}
	if nothing, remaining, err := outbox.DropHead(); err != nil || nothing != nil || remaining != 0 {
		t.Fatalf("空队列丢队头该是空操作：%v %d %v", nothing, remaining, err)
	}
}

func TestPendingSkipsCorruptLines(t *testing.T) {
	outbox, _, dir := openTestOutbox(t)
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "outbox", "events.jsonl")
	broken, err := os.OpenFile(path, os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := broken.WriteString("{这一行不是 JSON\n"); err != nil {
		t.Fatal(err)
	}
	if err := broken.Close(); err != nil {
		t.Fatal(err)
	}
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{}); err != nil {
		t.Fatal(err)
	}

	frames, corrupt := outbox.Pending(10)
	if corrupt != 1 {
		t.Fatalf("坏行要计数上报，实际 %d", corrupt)
	}
	if len(frames) != 2 {
		t.Fatalf("坏行不该吞掉正常帧，实际 %d", len(frames))
	}
}

func TestClearEmptiesQueue(t *testing.T) {
	outbox, _, _ := openTestOutbox(t)
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{}); err != nil {
		t.Fatal(err)
	}
	if err := outbox.Clear(); err != nil {
		t.Fatal(err)
	}
	if outbox.Len() != 0 {
		t.Fatalf("清空后仍剩 %d 帧", outbox.Len())
	}
	// 清空只删待发帧，不能把游标退回 0。
	next, err := outbox.Append(protocol.TypeTaskProgress, "task-a", map[string]any{})
	if err != nil {
		t.Fatal(err)
	}
	if *next.Seq != 2 {
		t.Fatalf("清空后序号不能重用，实际 %v", *next.Seq)
	}
}

func TestAppendRefusesOversizedFrame(t *testing.T) {
	outbox, _, _ := openTestOutbox(t)
	// 单帧上限是硬约束：写进去就永远发不出去，还会让整批被拒。
	if _, err := outbox.Append(protocol.TypeTaskProgress, "task-a",
		map[string]any{"blob": string(make([]byte, protocol.MaxFrameBytes))}); err == nil {
		t.Fatal("超限帧必须拒绝入队")
	}
}
