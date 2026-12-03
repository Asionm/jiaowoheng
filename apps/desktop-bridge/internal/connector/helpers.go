package connector

import (
	"context"
	"errors"
	"math/rand"
	"time"

	"jiawoheng/desktop-bridge/internal/api"
)

// unauthorized 判定设备令牌是否已失效或被吊销。401 之后重连没有意义，只能重新配对。
func unauthorized(err error) bool {
	var apiErr *api.Error
	return errors.As(err, &apiErr) && apiErr.Unauthorized()
}

// fatal 表示这条会话不必再试：要么令牌失效，要么进程正在退出。
func fatal(err error) bool {
	return errors.Is(err, ErrRebindNeeded) || errors.Is(err, context.Canceled)
}

// ShortID 给 CLI 与日志用：整串 UUID 刷屏，前 8 位足够对上号。
func ShortID(id string) string { return shortID(id) }

func dedupe(values []string) []string {
	seen := make(map[string]bool, len(values))
	out := make([]string, 0, len(values))
	for _, value := range values {
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		out = append(out, value)
	}
	return out
}

func asMap(value any) map[string]any {
	if typed, ok := value.(map[string]any); ok {
		return typed
	}
	return nil
}

// jitter 给退避加 ±25% 抖动：多台桌面同时断线时不要同步重连打同一个接口。
func jitter(value time.Duration) time.Duration {
	if value <= 0 {
		return 0
	}
	delta := int64(value) / 4
	if delta == 0 {
		return value
	}
	return value - time.Duration(rand.Int63n(2*delta)) + time.Duration(delta/2)
}

func minDuration(a, b time.Duration) time.Duration {
	if a < b {
		return a
	}
	return b
}
