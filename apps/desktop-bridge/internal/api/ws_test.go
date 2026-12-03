package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"jiawoheng/desktop-bridge/internal/protocol"
)

func TestWSEndpointSwapsSchemeAndKeepsPath(t *testing.T) {
	cases := map[string]string{
		"http://127.0.0.1:8000/api/v1":  "ws://127.0.0.1:8000/api/v1/bridge/desktop/ws",
		"https://bridge.example/api/v1": "wss://bridge.example/api/v1/bridge/desktop/ws",
		"http://127.0.0.1:8000/api/v1/": "ws://127.0.0.1:8000/api/v1/bridge/desktop/ws",
	}
	for base, want := range cases {
		got, err := wsEndpoint(base)
		if err != nil {
			t.Fatalf("%s: %v", base, err)
		}
		if got != want {
			t.Fatalf("%s -> %s，期望 %s", base, got, want)
		}
	}
	if _, err := wsEndpoint("ftp://127.0.0.1/api/v1"); err == nil {
		t.Fatal("非 http/https 要报错")
	}
}

func TestParseMessageAcceptsEveryServerShape(t *testing.T) {
	frames, err := parseMessage([]byte(`{"v":1,"type":"hello.ok","id":"h","payload":{"device_id":"dev"}}`))
	if err != nil || len(frames) != 1 || frames[0].Type != protocol.TypeHelloOK {
		t.Fatalf("单帧: %+v %v", frames, err)
	}
	frames, err = parseMessage([]byte(`{"frames":[{"v":1,"type":"ping","id":"p1"},{"v":1,"type":"pong","id":"p2"}]}`))
	if err != nil || len(frames) != 2 || frames[1].Type != protocol.TypePong {
		t.Fatalf("对象包裹的批量: %+v %v", frames, err)
	}
	frames, err = parseMessage([]byte(`[{"v":1,"type":"task.cancel","id":"c","task_id":"t"}]`))
	if err != nil || len(frames) != 1 || frames[0].TaskID != "t" {
		t.Fatalf("数组批量: %+v %v", frames, err)
	}
	for _, junk := range []string{`{}`, `[]`, `not json`, `{"type":""}`} {
		if _, err := parseMessage([]byte(junk)); err == nil {
			t.Fatalf("%s 该报错并留下原文给日志", junk)
		}
	}
}

func TestTruncateKeepsLogReadable(t *testing.T) {
	got := truncate(strings.Repeat("长", 500), 10)
	if !strings.HasSuffix(got, "…") || len([]rune(got)) > 20 {
		t.Fatalf("超长正文要截断: %q", got)
	}
	if truncate("短", 200) != "短" {
		t.Fatal("短文本原样返回")
	}
}

// wsTestServer 演一遍云端在 WS 上的节奏：先等 hello，再回 hello.ok 与两帧下行，
// 之后每批带序号的上行回一个 result。纯控制帧不占上行配额，也不回判定。
func wsTestServer(t *testing.T, wantToken string) (string, chan map[string]any) {
	t.Helper()
	fed := make(chan map[string]any, 16)
	upgrader := websocket.Upgrader{
		Subprotocols: []string{protocol.Subprotocol},
		CheckOrigin:  func(*http.Request) bool { return true },
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/bridge/desktop/ws" {
			t.Errorf("WS 路径不对: %s", r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
			return
		}
		var bearer string
		for _, item := range strings.Split(r.Header.Get("Sec-WebSocket-Protocol"), ",") {
			item = strings.TrimSpace(item)
			if strings.HasPrefix(item, "bearer.") {
				bearer = strings.TrimPrefix(item, "bearer.")
			}
		}
		if bearer != wantToken {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			t.Errorf("升级失败: %v", err)
			return
		}
		defer conn.Close()
		if got := conn.Subprotocol(); got != protocol.Subprotocol {
			t.Errorf("必须回选 bridge-v1，实际 %q", got)
		}

		var hello protocol.Frame
		if err := conn.ReadJSON(&hello); err != nil {
			return
		}
		if hello.Type != protocol.TypeHello {
			t.Errorf("握手首帧应是 hello，实际 %s", hello.Type)
			return
		}
		fed <- hello.Payload
		_ = conn.WriteJSON(protocol.Control(protocol.TypeHelloOK, "hello:ok",
			map[string]any{"device_id": "dev-1", "policy": map[string]any{"max_parallel": 2}}))
		_ = conn.WriteJSON([]any{
			protocol.Control(protocol.TypePing, "ping:1", nil),
			protocol.NewFrame(protocol.TypeTaskNew, "t:new:1", "t", nil,
				map[string]any{"agent": "mock", "prompt": "跑一下"}),
		})

		for {
			_, data, err := conn.ReadMessage()
			if err != nil {
				return
			}
			var batch []*protocol.Frame
			if err := json.Unmarshal(data, &batch); err != nil {
				var one protocol.Frame
				if err := json.Unmarshal(data, &one); err != nil {
					t.Errorf("上行既不是单帧也不是帧数组: %s", data)
					return
				}
				batch = []*protocol.Frame{&one}
			}
			watermark := map[string]int64{}
			accepted := 0
			for _, frame := range batch {
				if frame.Type == "" {
					t.Errorf("收到了没有 type 的帧: %+v", frame)
					return
				}
				accepted++
				if frame.Seq != nil {
					watermark[frame.TaskID] = *frame.Seq
				}
			}
			if len(watermark) == 0 {
				continue
			}
			_ = conn.WriteJSON(protocol.Control(protocol.TypeResult, "result:1", map[string]any{
				"accepted": accepted, "duplicates": 0, "watermark": watermark,
			}))
		}
	}))
	t.Cleanup(server.Close)
	return server.URL + "/api/v1", fed
}

func TestDialWSSendsTokenInSubprotocolNotQuery(t *testing.T) {
	base, fed := wsTestServer(t, "bt-secret-token")
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	ws, err := DialWS(ctx, base, "bt-secret-token")
	if err != nil {
		t.Fatal(err)
	}
	defer ws.Close()
	if strings.Contains(base, "bt-secret-token") {
		t.Fatal("令牌不该出现在 URL 里")
	}
	if err := ws.Send(protocol.Control(protocol.TypeHello, "hello:1",
		map[string]any{"device_name": "studio", "platform": "windows"})); err != nil {
		t.Fatal(err)
	}
	payload := <-fed
	if payload["device_name"] != "studio" {
		t.Fatalf("握手首帧要把设备名带给云端: %+v", payload)
	}
	// 身份只由握手里的令牌反查，hello 里出现任何凭据字段都是多余的。
	for _, key := range []string{"token", "authorization", "env", "home"} {
		if _, ok := payload[key]; ok {
			t.Fatalf("hello 里不该出现 %s: %+v", key, payload)
		}
	}
}

func TestWSHandshakeFramesAndConcurrentWrites(t *testing.T) {
	base, _ := wsTestServer(t, "bt-token")
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	ws, err := DialWS(ctx, base, "bt-token")
	if err != nil {
		t.Fatal(err)
	}
	defer ws.Close()

	if err := ws.Send(protocol.Control(protocol.TypeHello, "hello:1", map[string]any{"device_name": "studio"})); err != nil {
		t.Fatal(err)
	}
	seen := []string{}
	for len(seen) < 3 {
		frames, err := ws.Receive(ctx)
		if err != nil {
			t.Fatal(err)
		}
		for _, frame := range frames {
			seen = append(seen, frame.Type)
		}
	}
	if seen[0] != protocol.TypeHelloOK || !containsType(seen, protocol.TypePing) || !containsType(seen, protocol.TypeTaskNew) {
		t.Fatalf("握手回来的帧不对: %v", seen)
	}

	// 心跳与 outbox 排空在不同协程里写同一条连接；gorilla 对并发写直接 panic。
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			if err := ws.Send(protocol.Control(protocol.TypePong, "pong:1", nil)); err != nil {
				t.Errorf("并发写失败: %v", err)
			}
		}(i)
	}
	wg.Wait()

	if err := ws.SendBatch(nil); err != nil {
		t.Fatalf("空批不该发请求也不报错: %v", err)
	}
	if err := ws.SendBatch([]*protocol.Frame{
		protocol.Upframe(protocol.TypeTaskState, "u1", "t", 1, map[string]any{"state": "running"}),
		protocol.Upframe(protocol.TypeTaskDone, "u2", "t", 2, map[string]any{"summary": "完成"}),
	}); err != nil {
		t.Fatal(err)
	}
	frames, err := ws.Receive(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if len(frames) != 1 || frames[0].Type != protocol.TypeResult {
		t.Fatalf("批量上行要拿回 result，实际 %+v", frames)
	}
	data, err := json.Marshal(frames[0].Payload["watermark"])
	if err != nil {
		t.Fatal(err)
	}
	var watermark map[string]int64
	if err := json.Unmarshal(data, &watermark); err != nil {
		t.Fatal(err)
	}
	if watermark["t"] != 2 {
		t.Fatalf("水位要跟到批量里最大的 seq，实际 %v", watermark)
	}
}

func containsType(types []string, want string) bool {
	for _, value := range types {
		if value == want {
			return true
		}
	}
	return false
}

func TestReceiveGivesUpWhenContextEnds(t *testing.T) {
	upgrader := websocket.Upgrader{Subprotocols: []string{protocol.Subprotocol},
		CheckOrigin: func(*http.Request) bool { return true }}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		conn, err := upgrader.Upgrade(w, r, nil)
		if err == nil {
			defer conn.Close()
			// 一声不吭：读侧必须靠 ctx 收尾，不能等一个永远不来的帧。
			time.Sleep(2 * time.Second)
		}
	}))
	t.Cleanup(server.Close)

	ws, err := DialWS(context.Background(), server.URL+"/api/v1", "bt-token")
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	start := time.Now()
	if _, err := ws.Receive(ctx); err == nil {
		t.Fatal("ctx 结束后 Receive 必须返回错误")
	}
	if time.Since(start) > time.Second {
		t.Fatalf("Receive 没随 ctx 放手，停机时会卡死: %v", time.Since(start))
	}
	_ = ws.Close()
}

func TestDialWSFailsClosedOnBadToken(t *testing.T) {
	base, _ := wsTestServer(t, "bt-expected")
	if _, err := DialWS(context.Background(), base, "bt-wrong"); err == nil {
		t.Fatal("令牌不对时握手必须失败，调用方据此停止重连")
	}
}

func TestDialWSRejectsUnreachableServer(t *testing.T) {
	if _, err := DialWS(context.Background(), "http://127.0.0.1:1/api/v1", "bt-x"); err == nil {
		t.Fatal("连不上要报错，交给上层退避重连")
	}
}
