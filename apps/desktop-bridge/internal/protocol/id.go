package protocol

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"time"
)

// NewID 生成上行帧 ID。云端按 (task_id, seq) 幂等，帧 ID 只用于排障与日志关联，
// 但保持全局唯一能让"同一帧被两台设备重放"这类问题一眼看出来。
func NewID() string {
	buffer := make([]byte, 8)
	if _, err := rand.Read(buffer); err != nil {
		// crypto/rand 在本机只可能是熵源不可用；退到时间戳也比不发送强。
		return fmt.Sprintf("t%d", time.Now().UnixNano())
	}
	return hex.EncodeToString(buffer)
}

// Stamp 给本地留档用的 UTC 时间串。
func Stamp() string {
	return time.Now().UTC().Format(time.RFC3339Nano)
}
