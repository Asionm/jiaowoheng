package uiserver

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"jiawoheng/desktop-bridge/internal/config"
)

// 傻瓜式配对的回归：界面粘一个配对码点一下，device.json 要真的落盘，
// 云端收到的码要去掉手机显示用的连字符，快照要变成已配对。
func TestPairFromLocalAPIStoresTheDevice(t *testing.T) {
	var gotCode string
	cloud := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/bridge/desktop/pair" {
			http.NotFound(w, r)
			return
		}
		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("配对请求体不是 JSON: %v", err)
		}
		gotCode, _ = body["code"].(string)
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"device_id": "dev-ui-pair", "token": "bt-fresh-token", "policy": map[string]any{},
		})
	}))
	defer cloud.Close()

	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.ServerURL = cloud.URL + "/api/v1"
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	workspace := filepath.Join(paths.Home, "repos")
	if err := os.MkdirAll(workspace, 0o755); err != nil {
		t.Fatal(err)
	}

	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: Static{}, Refresh: 40 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	apiServer := httptest.NewServer(server.Handler())
	defer apiServer.Close()

	// 手机上显示的是 7F3K-9QZP；粘进来带连字符也要能配上。
	response := requestJSON(t, http.MethodPost, apiServer.URL+"/api/pair", server.Token(),
		map[string]any{"code": "7f3k-9qzp", "workspace": workspace})
	if response.code != http.StatusOK {
		t.Fatalf("配对失败 %d: %s", response.code, response.body)
	}
	if gotCode != "7F3K9QZP" {
		t.Fatalf("云端收到的配对码要去掉显示用的连字符: %q", gotCode)
	}

	device, err := paths.LoadDevice()
	if err != nil {
		t.Fatalf("device.json 没落盘: %v", err)
	}
	if device.DeviceID != "dev-ui-pair" || device.Token != "bt-fresh-token" {
		t.Fatalf("落盘的凭据不完整: %+v", device)
	}
	saved, err := paths.Load()
	if err != nil {
		t.Fatal(err)
	}
	if len(saved.Workspaces) != 1 || !saved.Workspaces[0].Writable {
		t.Fatalf("白名单目录没随配对写进配置: %+v", saved.Workspaces)
	}

	// 配对后的快照要变成已配对，界面才不会再把引导卡摆出来。
	var snap snapshotView
	getJSON(t, apiServer.URL+"/api/snapshot", server.Token(), &snap)
	if !snap.Paired {
		t.Fatal("配对后快照仍是未配对")
	}
}

// 主路径的回归：界面填账号密码点一下，本地要先登录拿会话 Cookie，
// 再带着 CSRF 头以会话身份建设备；device.json 落盘、快照变已配对。
// 顺手锁死两件事：CSRF 头没带不行；密码只出现在登录请求体里。
func TestPairFromLocalAPIBindsWithAccountAndPassword(t *testing.T) {
	var gotLoginUser, gotLoginPass, gotDeviceUser, gotCSRFHeader, gotSessionCookie string
	cloud := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch r.URL.Path {
		case "/api/v1/session":
			var body map[string]string
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
				t.Errorf("登录请求体不是 JSON: %v", err)
			}
			gotLoginUser, gotLoginPass = body["username"], body["password"]
			if body["password"] != "right-pass" {
				w.WriteHeader(http.StatusUnauthorized)
				_, _ = w.Write([]byte(`{"error":{"code":"INVALID_CREDENTIALS","message":"账号或密码错误"}}`))
				return
			}
			// 与真实登录端点同构：会话 Cookie（httponly）+ csrf Cookie（非 httponly）。
			http.SetCookie(w, &http.Cookie{Name: "jwh_session", Value: "sess-1", Path: "/"})
			http.SetCookie(w, &http.Cookie{Name: "jwh_csrf", Value: "csrf-1", Path: "/"})
			_, _ = w.Write([]byte(`{"user":"user-1"}`))
		case "/api/v1/bridge/devices":
			gotCSRFHeader = r.Header.Get("X-CSRF-Token")
			for _, cookie := range r.Cookies() {
				if cookie.Name == "jwh_session" {
					gotSessionCookie = cookie.Value
				}
			}
			if gotSessionCookie != "sess-1" || gotCSRFHeader != "csrf-1" {
				w.WriteHeader(http.StatusForbidden)
				return
			}
			var body map[string]any
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
				t.Errorf("建设备请求体不是 JSON: %v", err)
			}
			gotDeviceUser, _ = body["device_name"].(string)
			_ = json.NewEncoder(w).Encode(map[string]any{
				"device_id": "dev-login-1", "token": "bt-login-token", "policy": map[string]any{},
			})
		default:
			http.NotFound(w, r)
		}
	}))
	defer cloud.Close()

	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.ServerURL = cloud.URL + "/api/v1"
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: Static{}, Refresh: 40 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	apiServer := httptest.NewServer(server.Handler())
	defer apiServer.Close()

	response := requestJSON(t, http.MethodPost, apiServer.URL+"/api/pair", server.Token(),
		map[string]any{"username": "me@example.com", "password": "right-pass"})
	if response.code != http.StatusOK {
		t.Fatalf("账号密码绑定失败 %d: %s", response.code, response.body)
	}
	if gotLoginUser != "me@example.com" || gotLoginPass != "right-pass" {
		t.Fatalf("登录请求没把账号密码带到云端: %q / %q", gotLoginUser, gotLoginPass)
	}
	if gotSessionCookie != "sess-1" || gotCSRFHeader != "csrf-1" {
		t.Fatalf("建设备请求必须带会话 Cookie 与 CSRF 头: %q / %q", gotSessionCookie, gotCSRFHeader)
	}
	if gotDeviceUser == "" {
		t.Fatal("建设备请求体缺 device_name")
	}

	device, err := paths.LoadDevice()
	if err != nil {
		t.Fatalf("device.json 没落盘: %v", err)
	}
	if device.DeviceID != "dev-login-1" || device.Token != "bt-login-token" {
		t.Fatalf("落盘的凭据不完整: %+v", device)
	}
	var snap snapshotView
	getJSON(t, apiServer.URL+"/api/snapshot", server.Token(), &snap)
	if !snap.Paired {
		t.Fatal("绑定后快照仍是未配对")
	}
}

// 密码错了要把人话说清楚，不能把裸 401 糊到界面上。
func TestPairFromLocalAPIExplainsWrongPassword(t *testing.T) {
	cloud := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/session" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusUnauthorized)
		_, _ = w.Write([]byte(`{"error":{"code":"INVALID_CREDENTIALS","message":"账号或密码错误，连续失败后请稍后再试"}}`))
	}))
	defer cloud.Close()

	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.ServerURL = cloud.URL + "/api/v1"
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: Static{}, Refresh: 40 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	apiServer := httptest.NewServer(server.Handler())
	defer apiServer.Close()

	response := requestJSON(t, http.MethodPost, apiServer.URL+"/api/pair", server.Token(),
		map[string]any{"username": "me@example.com", "password": "wrong"})
	if response.code != http.StatusUnauthorized {
		t.Fatalf("密码错误应回 401，实际 %d: %s", response.code, response.body)
	}
	if !strings.Contains(response.body, "账号或密码不对") {
		t.Fatalf("要给人话，不是裸错误: %s", response.body)
	}
	if _, deviceErr := paths.LoadDevice(); !os.IsNotExist(deviceErr) {
		t.Fatalf("登录失败时不能写 device.json: %v", deviceErr)
	}
}

// 空码直接拒绝，不烧云端的"连错 5 次作废"额度。
func TestPairFromLocalAPIRejectsAnEmptyCode(t *testing.T) {
	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: Static{}, Refresh: 40 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	apiServer := httptest.NewServer(server.Handler())
	defer apiServer.Close()

	response := requestJSON(t, http.MethodPost, apiServer.URL+"/api/pair", server.Token(),
		map[string]any{"code": "   "})
	if response.code != http.StatusBadRequest {
		t.Fatalf("空码应该 400，实际 %d: %s", response.code, response.body)
	}
	if _, deviceErr := paths.LoadDevice(); !os.IsNotExist(deviceErr) {
		t.Fatalf("拒绝配对时不能写 device.json: %v", deviceErr)
	}
}

// 云端拒绝（码过期/错了）要给人话，不能把裸 HTTP 错误糊到界面上。
func TestPairFromLocalAPIExplainsARejection(t *testing.T) {
	cloud := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte(`{"error":{"code":"pair_code_invalid","message":"配对码错误或已过期"}}`))
	}))
	defer cloud.Close()

	t.Setenv(config.EnvHome, filepath.Join(t.TempDir(), "bridge-home"))
	paths, err := config.Home()
	if err != nil {
		t.Fatal(err)
	}
	if err := paths.Ensure(); err != nil {
		t.Fatal(err)
	}
	cfg := config.Default()
	cfg.ServerURL = cloud.URL + "/api/v1"
	if err := cfg.Save(paths); err != nil {
		t.Fatal(err)
	}
	server, err := New(Options{Paths: paths, Logger: testLogger(), Engine: Static{}, Refresh: 40 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	apiServer := httptest.NewServer(server.Handler())
	defer apiServer.Close()

	response := requestJSON(t, http.MethodPost, apiServer.URL+"/api/pair", server.Token(),
		map[string]any{"code": "AAAAAAAA"})
	if response.code != http.StatusBadGateway {
		t.Fatalf("云端拒绝应转成 502，实际 %d: %s", response.code, response.body)
	}
	if !strings.Contains(response.body, "配对码 10 分钟有效") {
		t.Fatalf("拒绝说明要讲清楚下一步怎么办: %s", response.body)
	}
}

// requestJSON 发一个带本机令牌的 JSON 请求，返回状态码与原始体。
func requestJSON(t *testing.T, method, url, token string, body any) struct {
	code int
	body string
} {
	t.Helper()
	payload := []byte("null")
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		payload = data
	}
	request, err := http.NewRequest(method, url, strings.NewReader(string(payload)))
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer "+token)
	request.Header.Set("Content-Type", "application/json")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatalf("%s %s 请求失败: %v", method, url, err)
	}
	defer response.Body.Close()
	raw := make([]byte, 0, 512)
	buffer := make([]byte, 1024)
	for {
		n, readErr := response.Body.Read(buffer)
		raw = append(raw, buffer[:n]...)
		if readErr != nil {
			break
		}
	}
	return struct {
		code int
		body string
	}{response.StatusCode, string(raw)}
}

// getJSON 解码一个 GET 响应；状态码不对就把原文带出来，别让断言去猜空结构。
func getJSON(t *testing.T, url, token string, target any) {
	t.Helper()
	request, err := http.NewRequest(http.MethodGet, url, nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer "+token)
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	data := make([]byte, 0, 1024)
	buffer := make([]byte, 1024)
	for {
		n, readErr := response.Body.Read(buffer)
		data = append(data, buffer[:n]...)
		if readErr != nil {
			break
		}
	}
	if response.StatusCode != http.StatusOK {
		t.Fatalf("GET %s 返回 %d: %s", url, response.StatusCode, string(data))
	}
	if err := json.Unmarshal(data, target); err != nil {
		t.Fatalf("GET %s 解码失败: %v", url, err)
	}
}
