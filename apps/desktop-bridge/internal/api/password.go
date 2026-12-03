// 账号密码绑定：桌面界面里填一次交我衡账号密码，免配对码直接拿到设备令牌。
//
// 流程与手机登录一致：POST /session 换会话 Cookie（jwh_session + jwh_csrf），
// 再以会话身份调 POST /bridge/devices 创建设备。设备令牌只在最终响应里出现一次，
// 密码只出现在这两个请求体里，不落盘、不进日志。
package api

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/cookiejar"
	"net/url"
	"time"
)

// BindWithPassword 用账号密码建立设备与账号的关系。
// req 里的 Code 字段被忽略；device_name/platform/agents/policy 照常上报。
// 账号或密码错时返回 *Error{Status:401, Code:"INVALID_CREDENTIALS"}。
func BindWithPassword(ctx context.Context, base, username, password string, req PairRequest) (*PairResponse, error) {
	origin, err := originOf(base)
	if err != nil {
		return nil, err
	}
	jar, err := cookiejar.New(nil)
	if err != nil {
		return nil, err
	}
	client := &http.Client{Timeout: 90 * time.Second, Jar: jar}

	// 1. 登录：失败登录端点返回 401 + {"error":{code:"INVALID_CREDENTIALS",...}}。
	if err := postJSON(ctx, client, base+"/session",
		map[string]string{"username": username, "password": password}, nil); err != nil {
		return nil, err
	}

	// 2. 非 GET 请求要求 CSRF 头与 Cookie 对上；csrf Cookie 是非 httponly 的那枚。
	parsed, err := url.Parse(origin)
	if err != nil {
		return nil, err
	}
	csrf := ""
	for _, cookie := range jar.Cookies(parsed) {
		if cookie.Name == "jwh_csrf" {
			csrf = cookie.Value
			break
		}
	}

	// 3. 会话身份下创建设备：与配对码兑换同一套落盘，响应形状也相同。
	var out PairResponse
	if err := postJSONHeader(ctx, client, base+"/bridge/devices", req, &out,
		map[string]string{"X-CSRF-Token": csrf}); err != nil {
		return nil, err
	}
	return &out, nil
}

func postJSON(ctx context.Context, client *http.Client, target string, body, out any) error {
	return postJSONHeader(ctx, client, target, body, out, nil)
}

func postJSONHeader(ctx context.Context, client *http.Client, target string, body, out any, headers map[string]string) error {
	data, err := json.Marshal(body)
	if err != nil {
		return err
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, target, bytes.NewReader(data))
	if err != nil {
		return err
	}
	request.Header.Set("Content-Type", "application/json")
	for name, value := range headers {
		request.Header.Set(name, value)
	}
	response, err := client.Do(request)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(response.Body, 4<<20))
	if err != nil {
		return err
	}
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return decodeError(response.StatusCode, raw)
	}
	if out == nil || len(raw) == 0 {
		return nil
	}
	if err := json.Unmarshal(raw, out); err != nil {
		return fmt.Errorf("解析 %s 响应: %w", target, err)
	}
	return nil
}
