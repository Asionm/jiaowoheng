package connector

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/api"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// tinyPNG 只要能让扫描认成图片即可：这一层不解码，云端也不。
var tinyPNG = []byte{
	0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
}

func writeImage(t *testing.T, path string, size int) string {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if size <= 0 {
		size = len(tinyPNG)
	}
	if err := os.WriteFile(path, make([]byte, size), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func touch(t *testing.T, path string, modified time.Time) string {
	t.Helper()
	if err := os.Chtimes(path, modified, modified); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestScanImagesKeepsOnlyNewImages(t *testing.T) {
	root := t.TempDir()
	started := time.Now().Add(-time.Minute)
	newPng := writeImage(t, filepath.Join(root, "shot.png"), 0)
	newJpg := writeImage(t, filepath.Join(root, "photo.JPG"), 0)
	deep := writeImage(t, filepath.Join(root, "out", "frame.webp"), 0)
	writeImage(t, filepath.Join(root, "notes.txt"), 0)
	writeImage(t, filepath.Join(root, "clip.gif"), 0)
	writeImage(t, filepath.Join(root, "node_modules", "dep.png"), 0)
	writeImage(t, filepath.Join(root, ".git", "blob.png"), 0)
	touch(t, writeImage(t, filepath.Join(root, "old.png"), 0), time.Now().Add(-time.Hour))

	got := scanImages(root, started)
	// 时间戳相同的文件之间不保证顺序，按集合比较。
	names := map[string]bool{}
	for _, item := range got {
		rel, err := filepath.Rel(root, item.path)
		if err != nil {
			t.Fatal(err)
		}
		names[filepath.ToSlash(rel)] = true
	}
	if len(got) != 3 {
		t.Fatalf("只该认出 3 张新图片，实得 %d: %v", len(got), names)
	}
	for _, path := range []string{newPng, newJpg, deep} {
		rel, _ := filepath.Rel(root, path)
		if !names[filepath.ToSlash(rel)] {
			t.Errorf("漏掉了 %v", rel)
		}
	}
}

func TestScanImagesCapsToNewest(t *testing.T) {
	root := t.TempDir()
	base := time.Now().Add(-time.Hour)
	for i := range maxArtifactImages + 2 {
		path := writeImage(t, filepath.Join(root, "shot"+string(rune('a'+i))+".png"), 0)
		touch(t, path, base.Add(time.Duration(i)*time.Minute))
	}
	got := scanImages(root, base.Add(-time.Hour))
	if len(got) != maxArtifactImages {
		t.Fatalf("回显上限 %d，实得 %d", maxArtifactImages, len(got))
	}
	// 排序从新到旧：留下的是最新的 6 张（c..h），最旧的 a、b 被挤掉。
	if last := filepath.Base(got[len(got)-1].path); last != "shotc.png" {
		t.Errorf("该留最新的几张，最后一个是 %s", last)
	}
	if first := filepath.Base(got[0].path); first != "shoth.png" {
		t.Errorf("第一个该是最新的图，实得 %s", first)
	}
}

func TestPublishImagesUploadsAndNotesOversize(t *testing.T) {
	h := newHarness(t, nil)
	root := t.TempDir()
	writeImage(t, filepath.Join(root, "shot.png"), 0)
	writeImage(t, filepath.Join(root, "huge.png"), maxArtifactImageBytes+1)

	var uploads []api.ArtifactUpload
	h.runner.uploadImage = func(_ context.Context, _ string, upload api.ArtifactUpload) error {
		uploads = append(uploads, upload)
		return nil
	}
	h.runner.publishImages(context.Background(), "task-1", root, time.Now().Add(-time.Minute))

	if len(uploads) != 1 || uploads[0].Name != "shot.png" {
		t.Fatalf("只该直传一张能存下的图: %+v", uploads)
	}
	if uploads[0].MIME != "image/png" || uploads[0].DataBase64 == "" {
		t.Errorf("上传内容不合契约: mime=%q bytes=%d", uploads[0].MIME, len(uploads[0].DataBase64))
	}
	note := h.find(t, protocol.TypeTaskArtifact)
	text, _ := note.Payload["text"].(string)
	if !strings.Contains(text, "huge.png") || !strings.Contains(text, "回显上限") {
		t.Errorf("过大的图要留下一句说明，实得 %q", text)
	}
	if got := note.Payload["kind"]; got != "file" {
		t.Errorf("说明按文本产物上报，实得 %v", got)
	}
}

func TestPublishImagesWithoutUploader(t *testing.T) {
	h := newHarness(t, nil)
	root := t.TempDir()
	writeImage(t, filepath.Join(root, "shot.png"), 0)
	// 没接上云端客户端（单测、离线跑批）时不该 panic，也不该留下半条产物。
	h.runner.uploadImage = nil
	h.runner.publishImages(context.Background(), "task-1", root, time.Now().Add(-time.Minute))
	if count := countOf(h.frames(t), protocol.TypeTaskArtifact); count != 0 {
		t.Fatalf("没有上传通道时不该产生产物帧，实得 %d", count)
	}
}

// TestRunnerUploadsImageBeforeDone 盯的是顺序：手机端看到「执行结束」时，
// 产物列表里必须已经有这张图，否则用户会以为截图没生成。
func TestRunnerUploadsImageBeforeDone(t *testing.T) {
	h := newHarness(t, nil)
	var mu sync.Mutex
	var names []string
	h.runner.uploadImage = func(_ context.Context, taskID string, upload api.ArtifactUpload) error {
		mu.Lock()
		defer mu.Unlock()
		// 这里跑在执行器协程上：只计数，不调用会 t.Fatalf 的辅助函数。
		pending, _ := h.outbox.Pending(protocol.MaxFramesPerBatch)
		if countOf(pending, protocol.TypeTaskDone) > 0 {
			t.Error("图片在终态帧之后才上传，手机端会先看到结束再看到图")
		}
		if taskID != "task-img" {
			t.Errorf("上传没绑到任务上: %s", taskID)
		}
		names = append(names, upload.Name)
		return nil
	}
	h.runner.Submit(taskSpec("task-img", "[mock:image] 截一张图给我看"))
	h.waitFor(t, protocol.TypeTaskDone, 5*time.Second)

	mu.Lock()
	defer mu.Unlock()
	if len(names) != 1 || names[0] != "shot.png" {
		t.Fatalf("任务目录里的截图该被回显，实得 %v", names)
	}
}

func TestRunnerWithoutUploaderStillFinishes(t *testing.T) {
	h := newHarness(t, nil)
	h.runner.uploadImage = nil
	h.runner.Submit(taskSpec("task-noop", "[mock:image] 截一张图给我看"))
	h.waitFor(t, protocol.TypeTaskDone, 5*time.Second)
}
