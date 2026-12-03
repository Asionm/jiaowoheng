package api

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"

	"jiawoheng/desktop-bridge/internal/protocol"
)

// WS 是主绑定：一条连接同时收下行帧与回上行帧结果。
//
// gorilla 不允许并发写：心跳、应答与 outbox 排空各跑一条协程，所以写路径统一加锁。
type WS struct {
	conn    *websocket.Conn
	writeMu sync.Mutex
}

// WSDialer 把 HTTP(S) 地址换成 WS(S)，并把设备令牌放进子协议。
// 令牌放子协议而不是查询串：反代的访问日志会原样记下 URL。
func DialWS(ctx context.Context, base, token string) (*WS, error) {
	endpoint, err := wsEndpoint(base)
	if err != nil {
		return nil, err
	}
	dialer := &websocket.Dialer{
		Subprotocols:     []string{protocol.Subprotocol, "bearer." + token},
		HandshakeTimeout: 15 * time.Second,
		TLSClientConfig:  &tls.Config{MinVersion: tls.VersionTLS12},
	}
	header := http.Header{}
	header.Set("Authorization", "Bearer "+token)
	conn, response, err := dialer.DialContext(ctx, endpoint, header)
	if err != nil {
		if response != nil {
			return nil, fmt.Errorf("握手被拒绝 (http %d): %w", response.StatusCode, err)
		}
		return nil, err
	}
	// 服务端单帧上限 32 KB，留一倍余量；超限直接断连重连，不猜半截 JSON。
	conn.SetReadLimit(protocol.MaxFrameBytes * 2)
	return &WS{conn: conn}, nil
}

func wsEndpoint(base string) (string, error) {
	parsed, err := url.Parse(strings.TrimRight(base, "/"))
	if err != nil {
		return "", err
	}
	switch parsed.Scheme {
	case "http":
		parsed.Scheme = "ws"
	case "https":
		parsed.Scheme = "wss"
	default:
		return "", fmt.Errorf("不支持的 server_url scheme %q", parsed.Scheme)
	}
	parsed.Path = parsed.Path + "/bridge/desktop/ws"
	parsed.RawQuery = ""
	parsed.Fragment = ""
	return parsed.String(), nil
}

// Send 写一帧文本。写超时是硬要求：半开连接不能把发送循环永久挂住。
func (w *WS) Send(frame *protocol.Frame) error {
	return w.write(frame.Bytes(), 20*time.Second)
}

// SendBatch 把多帧组成一个 JSON 数组一次发出，省往返。
// 必须是数组而不是 {"frames": [...]}：服务端在 WS 上按"单帧或帧数组"解析，
// 包一层对象会被读成无 type 的帧并整批判 unknown_type。
func (w *WS) SendBatch(frames []*protocol.Frame) error {
	if len(frames) == 0 {
		return nil
	}
	data, err := json.Marshal(frames)
	if err != nil {
		return err
	}
	return w.write(data, 30*time.Second)
}

func (w *WS) write(data []byte, timeout time.Duration) error {
	w.writeMu.Lock()
	defer w.writeMu.Unlock()
	_ = w.conn.SetWriteDeadline(time.Now().Add(timeout))
	return w.conn.WriteMessage(websocket.TextMessage, data)
}

// Receive 读一条消息并解析成帧。一条消息可能是单帧、帧数组，或服务端发的 {"frames":[...]}。
func (w *WS) Receive(ctx context.Context) ([]*protocol.Frame, error) {
	read := make(chan readResult, 1)
	go func() {
		_, data, err := w.conn.ReadMessage()
		read <- readResult{data: data, err: err}
	}()
	select {
	case <-ctx.Done():
		// 放弃读协程：gorilla 不提供可取消的读，连接关闭后它会立即返回错误。
		_ = w.conn.Close()
		return nil, ctx.Err()
	case result := <-read:
		if result.err != nil {
			return nil, result.err
		}
		return parseMessage(result.data)
	}
}

type readResult struct {
	data []byte
	err  error
}

func parseMessage(data []byte) ([]*protocol.Frame, error) {
	var single protocol.Frame
	if err := json.Unmarshal(data, &single); err == nil && single.Type != "" {
		return []*protocol.Frame{&single}, nil
	}
	var batched struct {
		Frames []protocol.Frame `json:"frames"`
	}
	if err := json.Unmarshal(data, &batched); err == nil && len(batched.Frames) > 0 {
		out := make([]*protocol.Frame, 0, len(batched.Frames))
		for i := range batched.Frames {
			frame := batched.Frames[i]
			out = append(out, &frame)
		}
		return out, nil
	}
	var list []protocol.Frame
	if err := json.Unmarshal(data, &list); err == nil && len(list) > 0 {
		out := make([]*protocol.Frame, 0, len(list))
		for i := range list {
			frame := list[i]
			out = append(out, &frame)
		}
		return out, nil
	}
	return nil, fmt.Errorf("无法解析的下行消息: %s", truncate(string(data), 200))
}

func truncate(value string, size int) string {
	if len(value) <= size {
		return value
	}
	return value[:size] + "…"
}

// Close 关掉连接。
func (w *WS) Close() error {
	if w == nil || w.conn == nil {
		return nil
	}
	w.writeMu.Lock()
	_ = w.conn.SetWriteDeadline(time.Now().Add(3 * time.Second))
	_ = w.conn.WriteMessage(websocket.CloseMessage,
		websocket.FormatCloseMessage(websocket.CloseNormalClosure, "connector exiting"))
	w.writeMu.Unlock()
	return w.conn.Close()
}
