// 图片产物回显：任务跑完后把新产生的截图/图片直传云端，手机端才能看见结果本身，
// 而不是一句"我已经截好了"。
//
// 只认任务工作目录里这次新出现（或新改动）的图片，且限定在云端 media.assets 收得下的
// 类型与大小；超出的如实留一条说明，不假装传上去了。
package connector

import (
	"context"
	"encoding/base64"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/api"
	"jiawoheng/desktop-bridge/internal/protocol"
	"jiawoheng/desktop-bridge/internal/redact"
)

const (
	// maxArtifactImageBytes 对齐云端 media.MAX_IMAGE_BYTES，超了服务端一定退 422。
	maxArtifactImageBytes = 4 * 1024 * 1024
	// maxArtifactImages 是一个任务的回显上限：截图多了挑最近的，不做相册。
	maxArtifactImages = 6
	// imageWalkBudget 限制遍历条目数：工作目录可能是整个仓库，扫盘不该拖住终态上报。
	imageWalkBudget = 20000
	// imageUploadTimeout 覆盖一次截图的直传；网络断了就快速失败，任务已经跑完了。
	imageUploadTimeout = 60 * time.Second
)

// imageMIMEByExt 只列云端认得的类型，gif/bmp 传上去也存不进 assets。
var imageMIMEByExt = map[string]string{
	".png":  "image/png",
	".jpg":  "image/jpeg",
	".jpeg": "image/jpeg",
	".webp": "image/webp",
}

// imageUploader 由连接器注入云端客户端；单测里换成记账的假实现。
type imageUploader func(ctx context.Context, taskID string, upload api.ArtifactUpload) error

type imageCandidate struct {
	path     string
	size     int64
	modified time.Time
}

// publishImages 上传本次任务新产生的图片。
//
// 失败只记日志：图还在桌面本地，一次上传不通不该把已经跑完的任务判成失败。
func (r *Runner) publishImages(ctx context.Context, taskID, workdir string, since time.Time) {
	if r.uploadImage == nil || strings.TrimSpace(workdir) == "" {
		return
	}
	candidates := scanImages(workdir, since)
	if len(candidates) == 0 {
		return
	}
	uploadCtx, cancel := context.WithTimeout(ctx, imageUploadTimeout)
	defer cancel()
	for _, item := range candidates {
		if item.size > maxArtifactImageBytes {
			r.noteUnsentImage(taskID, item)
			continue
		}
		if err := r.uploadImageFile(uploadCtx, taskID, item); err != nil {
			r.log.Warn("图片产物未回显，文件仍在桌面本地", "task_id", taskID,
				"path", redact.Path(item.path), "error", err)
			continue
		}
		r.log.Info("图片产物已回显", "task_id", taskID, "path", redact.Path(item.path),
			"size", item.size)
	}
}

func (r *Runner) uploadImageFile(ctx context.Context, taskID string, item imageCandidate) error {
	data, err := os.ReadFile(item.path)
	if err != nil {
		return err
	}
	return r.uploadImage(ctx, taskID, api.ArtifactUpload{
		Name:       filepath.Base(item.path),
		Path:       redact.Path(item.path),
		MIME:       imageMIMEByExt[strings.ToLower(filepath.Ext(item.path))],
		DataBase64: base64.StdEncoding.EncodeToString(data),
	})
}

// noteUnsentImage 把"生成了但没回显"写成一条文本产物，免得手机端只看到沉默。
func (r *Runner) noteUnsentImage(taskID string, item imageCandidate) {
	note := fmt.Sprintf("桌面生成了 %s（%d MB），超过 %d MB 回显上限，只在桌面本地保留",
		filepath.Base(item.path), (item.size+1023*1023)/(1024*1024),
		maxArtifactImageBytes/(1024*1024))
	_, err := r.outbox.Append(protocol.TypeTaskArtifact, taskID, artifactPayload(protocol.Event{
		Kind: protocol.KindArtifact,
		Name: filepath.Base(item.path),
		Path: item.path,
		Meta: map[string]any{
			"artifact_kind": "file",
			"mime":          imageMIMEByExt[strings.ToLower(filepath.Ext(item.path))],
			"text":          note,
		},
	}))
	if err != nil {
		r.log.Warn("写入图片说明失败", "task_id", taskID, "error", err)
		return
	}
	r.log.Info("图片过大未回显，已留说明", "task_id", taskID, "path", redact.Path(item.path))
}

// scanImages 找出工作目录里的图片，按时间从新到旧，最多 maxArtifactImages 张。
// since == zero time 时不过滤（任务专属工作目录里全是本次产物）。
func scanImages(root string, since time.Time) []imageCandidate {
	var (
		hits  []imageCandidate
		visit int
	)
	err := filepath.WalkDir(root, func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return nil // 单个条目读不到（权限、被删）不影响其余目录。
		}
		if entry.IsDir() {
			if path != root && skipImageDir(entry.Name()) {
				return fs.SkipDir
			}
			return nil
		}
		visit++
		if visit > imageWalkBudget {
			return fs.SkipAll
		}
		if imageMIMEByExt[strings.ToLower(filepath.Ext(entry.Name()))] == "" {
			return nil
		}
		info, statErr := entry.Info()
		if statErr != nil || info.Size() <= 0 {
			return nil
		}
		// since == zero time 时不检查时间戳（任务专属目录无需过滤）
		if !since.IsZero() && !info.ModTime().After(since) {
			return nil
		}
		hits = append(hits, imageCandidate{path: path, size: info.Size(), modified: info.ModTime()})
		return nil
	})
	if err != nil {
		return nil
	}
	sort.SliceStable(hits, func(i, j int) bool { return hits[i].modified.After(hits[j].modified) })
	if len(hits) > maxArtifactImages {
		hits = hits[:maxArtifactImages]
	}
	return hits
}

// skipImageDir 跳过依赖目录与隐藏目录：它们几乎不会是任务要给人看的产物。
func skipImageDir(name string) bool {
	return name == "node_modules" || name == "__pycache__" || strings.HasPrefix(name, ".")
}
