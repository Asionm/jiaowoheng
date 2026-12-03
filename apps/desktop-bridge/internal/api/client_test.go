package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/protocol"
)

type captured struct {
	method string
	path   string
	query  string
	auth   string
	body   map[string]any
}

// stubServer 记下每个请求，再按 handler 给的 JSON 回应。
func stubServer(t *testing.T, respond func(w http.ResponseWriter, r *http.Request)) (*Client, *[]captured) {
	t.Helper()
	var got []captured
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		item := captured{method: r.Method, path: r.URL.Path, query: r.URL.RawQuery, auth: r.Header.Get("Authorization")}
		data, _ := io.ReadAll(r.Body)
		if len(data) > 0 {
			_ = json.Unmarshal(data, &item.body)
		}
		got = append(got, item)
		w.Header().Set("Content-Type", "application/json")
		respond(w, r)
	}))
	t.Cleanup(server.Close)
	return New(server.URL+"/api/v1", "bt-device-token"), &got
}

func writeJSON(t *testing.T, w http.ResponseWriter, payload any) {
	t.Helper()
	if err := json.NewEncoder(w).Encode(payload); err != nil {
		t.Error(err)
	}
}

func TestPairSendsCodeAndStoresToken(t *testing.T) {
	client, got := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		writeJSON(t, w, map[string]any{
			"device_id":   "dev-1",
			"token":       "bt-new-token",
			"policy":      map[string]any{"max_parallel": 3},
			"server_time": "2026-11-17T00:00:00Z",
		})
	})
	result, err := client.Pair(context.Background(), PairRequest{
		Code: "AB12CD34", DeviceName: "studio", Platform: "windows",
		Agents: []Agent{{ID: "mock", Available: true}},
	})
	if err != nil {
		t.Fatal(err)
	}
	if result.DeviceID != "dev-1" || result.Token != "bt-new-token" {
		t.Fatalf("配对结果不完整: %+v", result)
	}
	item := (*got)[0]
	if item.path != "/api/v1/bridge/desktop/pair" || item.method != http.MethodPost {
		t.Fatalf("配对路径不对: %s %s", item.method, item.path)
	}
	// 配对码只在这一次上行，之后本地不留副本。
	if item.body["code"] != "AB12CD34" || item.body["device_name"] != "studio" {
		t.Fatalf("配对请求体不对: %+v", item.body)
	}
	if _, ok := item.body["token"]; ok {
		t.Fatal("配对请求不该带任何令牌字段")
	}
}

func TestBearerHeaderAndNoTokenInQuery(t *testing.T) {
	client, got := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		writeJSON(t, w, map[string]any{"frames": []any{}, "server_time": "2026-11-17T00:00:00Z"})
	})
	if _, err := client.Poll(context.Background(), 45*time.Second); err != nil {
		t.Fatal(err)
	}
	item := (*got)[0]
	if item.auth != "Bearer bt-device-token" {
		t.Fatalf("设备令牌只走 Authorization 头，实际 %q", item.auth)
	}
	if strings.Contains(item.query, "bt-device-token") || strings.Contains(item.path, "bt-device-token") {
		t.Fatal("令牌进了 URL，反代访问日志会原样记下")
	}
	if item.query != "wait=45" {
		t.Fatalf("长轮询要带上等待秒数，实际 %q", item.query)
	}
	if item.method != http.MethodGet {
		t.Fatalf("poll 是 GET，实际 %s", item.method)
	}
}

func TestHelloDecodesDownlinkFrames(t *testing.T) {
	frame := protocol.NewFrame(protocol.TypeTaskNew, "task-9:new:1", "task-9", nil,
		map[string]any{"agent": "mock", "prompt": "跑一下", "unknown_future_field": 1})
	data, err := json.Marshal(frame)
	if err != nil {
		t.Fatal(err)
	}
	client, got := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		writeJSON(t, w, map[string]any{
			"device_id":   "dev-1",
			"policy":      map[string]any{"max_parallel": 2, "require_approval": true},
			"server_time": "2026-11-17T00:00:00Z",
			"frames":      []json.RawMessage{data},
		})
	})
	result, err := client.Hello(context.Background(), Hello{
		DeviceName: "studio", Agents: []Agent{{ID: "mock", Available: true}}, ActiveTasks: []string{"task-1"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Frames) != 1 || result.Frames[0].Type != protocol.TypeTaskNew {
		t.Fatalf("握手要带回待补发帧: %+v", result.Frames)
	}
	spec, err := result.Frames[0].Spec()
	if err != nil {
		t.Fatal(err)
	}
	if spec.TaskID != "task-9" || spec.Agent != "mock" {
		t.Fatalf("帧内容解不出来: %+v", spec)
	}
	if result.Policy["require_approval"] != true {
		t.Fatalf("策略快照没读回来: %+v", result.Policy)
	}
	body := (*got)[0].body
	if body["device_name"] != "studio" {
		t.Fatalf("hello 要上报设备名: %+v", body)
	}
	tasks, ok := body["active_tasks"].([]any)
	if !ok || len(tasks) != 1 || tasks[0] != "task-1" {
		t.Fatalf("hello 要带活跃任务供云端续租: %+v", body["active_tasks"])
	}
}

func TestHelloRejectsMalformedFrame(t *testing.T) {
	client, _ := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"device_id":"dev-1","frames":[{"v":1,"payload":{}}]}`))
	})
	if _, err := client.Hello(context.Background(), Hello{}); err == nil {
		t.Fatal("无 type 的帧必须报错：静默忽略会让云端下发永远收不到确认")
	}
}

func TestPushWatermarkKeepsExactInt64(t *testing.T) {
	client, got := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"accepted":2,"duplicates":1,"watermark":{"task-a":9007199254740993,"task-b":7},"results":[{"type":"task.done","task_id":"task-a","ok":true,"state":"succeeded"}]}`))
	})
	seq := int64(3)
	result, err := client.Push(context.Background(), []*protocol.Frame{
		protocol.Upframe(protocol.TypeTaskState, "f1", "task-a", seq, map[string]any{"state": "running"}),
		protocol.Upframe(protocol.TypeTaskDone, "f2", "task-a", seq+1, map[string]any{}),
	})
	if err != nil {
		t.Fatal(err)
	}
	watermark := result.SeqWatermark()
	// float64 装不下这个数，用 float 截断会错删未确认帧。
	if watermark["task-a"] != 9007199254740993 {
		t.Fatalf("水位精度丢了: %v", watermark)
	}
	if watermark["task-b"] != 7 {
		t.Fatalf("水位漏了任务: %v", watermark)
	}
	if result.Accepted != 2 || result.Duplicates != 1 || !result.Results[0].OK {
		t.Fatalf("判定汇总不对: %+v", result)
	}
	frames, ok := (*got)[0].body["frames"].([]any)
	if !ok || len(frames) != 2 {
		t.Fatalf("上行要带整批帧: %+v", (*got)[0].body)
	}
}

func TestPushGuardsBatchSize(t *testing.T) {
	client, _ := stubServer(t, func(w http.ResponseWriter, r *http.Request) { writeJSON(t, w, map[string]any{}) })
	if result, err := client.Push(context.Background(), nil); err != nil || result.Accepted != 0 {
		t.Fatalf("空批直接返回，不该发请求: %+v %v", result, err)
	}
	var tooMany []*protocol.Frame
	for i := 0; i < protocol.MaxFramesPerBatch+1; i++ {
		tooMany = append(tooMany, protocol.Control(protocol.TypeTaskState, "x", nil))
	}
	if _, err := client.Push(context.Background(), tooMany); err == nil {
		t.Fatal("超过单批上限要在本地拦住，否则云端直接断连")
	}
}

func TestHeartbeatAndSyncAgents(t *testing.T) {
	client, got := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/agents") {
			writeJSON(t, w, map[string]any{"ok": true})
			return
		}
		writeJSON(t, w, map[string]any{"server_time": "2026-11-17T00:00:00Z", "policy": map[string]any{"lease_seconds": 120}, "frames": []any{}})
	})
	beat, err := client.Heartbeat(context.Background(), []string{"task-1"})
	if err != nil {
		t.Fatal(err)
	}
	if beat.Policy["lease_seconds"] != float64(120) {
		t.Fatalf("心跳要带回策略: %+v", beat)
	}
	if tasks := (*got)[0].body["active_tasks"].([]any); len(tasks) != 1 {
		t.Fatal("心跳要带活跃任务")
	}
	if err := client.SyncAgents(context.Background(), []Agent{{ID: "codex", Available: false}}, nil); err != nil {
		t.Fatal(err)
	}
	last := (*got)[1]
	if last.path != "/api/v1/bridge/desktop/agents" {
		t.Fatalf("能力清单路径不对: %s", last.path)
	}
	if _, ok := last.body["policy"]; ok {
		t.Fatal("没有策略快照时不该带空 policy 覆盖云端")
	}
}

func TestErrorEnvelopeShapes(t *testing.T) {
	cases := []struct {
		name     string
		status   int
		body     string
		wantCode string
		wantMsg  string
		unauth   bool
	}{
		{"unauthorized", http.StatusUnauthorized, `{"error":{"code":"device_revoked","message":"设备已吊销"}}`, "device_revoked", "设备已吊销", true},
		{"fastapi_detail", http.StatusNotFound, `{"detail":"task not found"}`, "unknown", "task not found", false},
		{"plain_text", http.StatusBadGateway, `upstream exploded`, "unknown", "upstream exploded", false},
		{"empty_500", http.StatusInternalServerError, ``, "unknown", http.StatusText(http.StatusInternalServerError), false},
	}
	for _, item := range cases {
		t.Run(item.name, func(t *testing.T) {
			client, _ := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(item.status)
				_, _ = w.Write([]byte(item.body))
			})
			_, err := client.Hello(context.Background(), Hello{})
			var apiErr *Error
			if !asError(err, &apiErr) {
				t.Fatalf("必须解成 *Error 供调用方判 401，实际 %T: %v", err, err)
			}
			if apiErr.Status != item.status || apiErr.Code != item.wantCode || apiErr.Message != item.wantMsg {
				t.Fatalf("错误信封不对: %+v", apiErr)
			}
			if apiErr.Unauthorized() != item.unauth {
				t.Fatalf("Unauthorized() 判定不对: %+v", apiErr)
			}
			if !strings.Contains(apiErr.Error(), item.wantCode) {
				t.Fatalf("错误文本要能直接给人看: %s", apiErr.Error())
			}
		})
	}
}

func asError(err error, target **Error) bool {
	apiErr, ok := err.(*Error)
	if ok {
		*target = apiErr
	}
	return ok
}

func TestLivenessProbesRootHealth(t *testing.T) {
	client, got := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		writeJSON(t, w, map[string]any{"status": "ok"})
	})
	if err := client.Liveness(context.Background()); err != nil {
		t.Fatal(err)
	}
	// /bridge/status 要手机端会话凭据，设备令牌去看只会拿到 403。
	if (*got)[0].path != "/health/live" {
		t.Fatalf("探活必须走根路径，实际 %s", (*got)[0].path)
	}
	if (*got)[0].method != http.MethodGet {
		t.Fatalf("探活不该产生副作用，实际 %s", (*got)[0].method)
	}
}

func TestLivenessRejectsURLWithoutScheme(t *testing.T) {
	client := New("127.0.0.1:8000/api/v1", "bt-x")
	if err := client.Liveness(context.Background()); err == nil {
		t.Fatal("缺少 scheme 的地址要立刻报错，而不是等 HTTP 客户端报奇怪的空洞错误")
	}
}

func TestRequestsHonourContextCancellation(t *testing.T) {
	client, _ := stubServer(t, func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(200 * time.Millisecond)
		writeJSON(t, w, map[string]any{"frames": []any{}})
	})
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Millisecond)
	defer cancel()
	if _, err := client.Poll(ctx, 0); err == nil {
		t.Fatal("取消必须传到底层请求，否则停机时连接循环关不掉")
	}
}
