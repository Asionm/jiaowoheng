// Package api 是桌面侧的云端客户端：HTTP 回退绑定与 WebSocket 主绑定共用同一套帧。
//
// 设备令牌只进 Authorization 头与 WS 子协议，绝不进查询串——反代访问日志会记下整条 URL。
package api

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/protocol"
)

// Agent 与云端 DeviceAgent 同构。
type Agent struct {
	ID           string   `json:"id"`
	Label        string   `json:"label,omitempty"`
	Available    bool     `json:"available"`
	Version      string   `json:"version,omitempty"`
	Capabilities []string `json:"capabilities,omitempty"`
	Models       []string `json:"models,omitempty"`
	DefaultDir   string   `json:"default_workdir,omitempty"`
}

// PairRequest 是一次性配对码换令牌。
type PairRequest struct {
	Code             string         `json:"code"`
	DeviceName       string         `json:"device_name"`
	Platform         string         `json:"platform,omitempty"`
	ConnectorVersion string         `json:"connector_version,omitempty"`
	Agents           []Agent        `json:"agents,omitempty"`
	Policy           map[string]any `json:"policy,omitempty"`
}

// PairResponse 里的令牌只在这一刻出现一次。
type PairResponse struct {
	DeviceID   string         `json:"device_id"`
	Token      string         `json:"token"`
	Policy     map[string]any `json:"policy"`
	ServerTime string         `json:"server_time"`
}

// Hello 上报本机能力与策略快照；active_tasks 用来让云端续租。
type Hello struct {
	DeviceName       string         `json:"device_name,omitempty"`
	Platform         string         `json:"platform,omitempty"`
	ConnectorVersion string         `json:"connector_version,omitempty"`
	Agents           []Agent        `json:"agents,omitempty"`
	Policy           map[string]any `json:"policy,omitempty"`
	ActiveTasks      []string       `json:"active_tasks,omitempty"`
}

// HelloResult 是握手回执：策略 + 待补发帧。
type HelloResult struct {
	DeviceID   string            `json:"device_id"`
	Policy     map[string]any    `json:"policy"`
	ServerTime string            `json:"server_time"`
	Frames     []*protocol.Frame `json:"-"`
}

// PollResult 是长轮询/心跳返回的下行帧。
type PollResult struct {
	Frames     []*protocol.Frame `json:"-"`
	ServerTime string            `json:"server_time"`
	Policy     map[string]any    `json:"policy,omitempty"`
}

// FrameResult 是服务端对单帧的判定。
type FrameResult struct {
	Type   string `json:"type"`
	TaskID string `json:"task_id"`
	OK     bool   `json:"ok"`
	State  string `json:"state"`
	Error  string `json:"error"`
	Seq    *int64 `json:"seq"`
}

// PushResult 是一批上行帧的汇总判定，watermark 用来截断 outbox。
type PushResult struct {
	Results    []FrameResult          `json:"results"`
	Accepted   int                    `json:"accepted"`
	Duplicates int                    `json:"duplicates"`
	Watermark  map[string]json.Number `json:"watermark"`
}

// SeqWatermark 把 watermark 转成 int64，避免 JSON 数字被解成 float 掉精度。
func (p *PushResult) SeqWatermark() map[string]int64 {
	out := make(map[string]int64, len(p.Watermark))
	for taskID, value := range p.Watermark {
		seq, err := value.Int64()
		if err == nil {
			out[taskID] = seq
		}
	}
	return out
}

// Error 是统一错误信封 {"error":{"code","message"}}。
type Error struct {
	Status  int
	Code    string
	Message string
}

func (e *Error) Error() string {
	return fmt.Sprintf("http %d %s: %s", e.Status, e.Code, e.Message)
}

// Unauthorized 表示令牌已失效或被吊销，调用方据此停止重连并提示重新配对。
func (e *Error) Unauthorized() bool { return e.Status == http.StatusUnauthorized }

// Client 是一个设备令牌绑定的 REST 客户端。
type Client struct {
	Base  string
	Token string
	HTTP  *http.Client
}

// New 构造客户端；base 已经过 config.APIBase 规整，形如 https://host/api/v1。
func New(base, token string) *Client {
	return &Client{
		Base:  strings.TrimRight(base, "/"),
		Token: token,
		HTTP:  &http.Client{Timeout: 90 * time.Second},
	}
}

// Pair 用配对码换设备令牌，不需要已有令牌。
func (c *Client) Pair(ctx context.Context, req PairRequest) (*PairResponse, error) {
	var out PairResponse
	if err := c.post(ctx, "/bridge/desktop/pair", req, &out); err != nil {
		return nil, err
	}
	return &out, nil
}

// Hello 建立 HTTP 绑定会话并拿回待补发帧。
func (c *Client) Hello(ctx context.Context, hello Hello) (*HelloResult, error) {
	var raw struct {
		DeviceID   string            `json:"device_id"`
		Policy     map[string]any    `json:"policy"`
		ServerTime string            `json:"server_time"`
		Frames     []json.RawMessage `json:"frames"`
	}
	if err := c.post(ctx, "/bridge/desktop/hello", hello, &raw); err != nil {
		return nil, err
	}
	frames, err := decodeFrames(raw.Frames)
	if err != nil {
		return nil, err
	}
	return &HelloResult{DeviceID: raw.DeviceID, Policy: raw.Policy, ServerTime: raw.ServerTime, Frames: frames}, nil
}

// SyncAgents 上报能力清单变化。
func (c *Client) SyncAgents(ctx context.Context, agents []Agent, policy map[string]any) error {
	var out struct {
		OK     bool           `json:"ok"`
		Policy map[string]any `json:"policy"`
	}
	body := map[string]any{"agents": agents}
	if len(policy) > 0 {
		body["policy"] = policy
	}
	return c.post(ctx, "/bridge/desktop/agents", body, &out)
}

// Poll 长轮询下行帧；wait 为 0 表示立即返回。
func (c *Client) Poll(ctx context.Context, wait time.Duration) (*PollResult, error) {
	var raw struct {
		Frames     []json.RawMessage `json:"frames"`
		ServerTime string            `json:"server_time"`
	}
	query := url.Values{"wait": []string{strconv.FormatFloat(wait.Seconds(), 'f', -1, 64)}}
	if err := c.get(ctx, "/bridge/desktop/poll", query, &raw); err != nil {
		return nil, err
	}
	frames, err := decodeFrames(raw.Frames)
	if err != nil {
		return nil, err
	}
	return &PollResult{Frames: frames, ServerTime: raw.ServerTime}, nil
}

// Heartbeat 续租并顺带取回下行帧。
func (c *Client) Heartbeat(ctx context.Context, activeTasks []string) (*PollResult, error) {
	var raw struct {
		ServerTime string            `json:"server_time"`
		Policy     map[string]any    `json:"policy"`
		Frames     []json.RawMessage `json:"frames"`
	}
	body := map[string]any{"active_tasks": activeTasks}
	if err := c.post(ctx, "/bridge/desktop/heartbeat", body, &raw); err != nil {
		return nil, err
	}
	frames, err := decodeFrames(raw.Frames)
	if err != nil {
		return nil, err
	}
	return &PollResult{Frames: frames, ServerTime: raw.ServerTime, Policy: raw.Policy}, nil
}

// Push 批量上行，返回逐帧判定与水位。
func (c *Client) Push(ctx context.Context, frames []*protocol.Frame) (*PushResult, error) {
	if len(frames) == 0 {
		return &PushResult{}, nil
	}
	if len(frames) > protocol.MaxFramesPerBatch {
		return nil, fmt.Errorf("单批 %d 帧超过上限 %d", len(frames), protocol.MaxFramesPerBatch)
	}
	var out PushResult
	if err := c.post(ctx, "/bridge/desktop/events", map[string]any{"frames": frames}, &out); err != nil {
		return nil, err
	}
	return &out, nil
}

// ArtifactUpload 是一张要回显给手机端的图片：字节走 base64，与云端图片上传同一套传输约定。
type ArtifactUpload struct {
	Name       string `json:"name"`
	Path       string `json:"path,omitempty"`
	MIME       string `json:"mime"`
	DataBase64 string `json:"data_base64"`
}

// UploadArtifact 把任务生成的图片直传到云端，让它能在手机端内联显示。
//
// 它刻意不走 Push/outbox：截图远超单帧上限，拆成多片只会让两端各背一层重组逻辑。
// 代价是这一步不补发——传失败的图留在桌面本地，日志里有记录。
func (c *Client) UploadArtifact(ctx context.Context, taskID string, upload ArtifactUpload) error {
	return c.post(ctx, "/bridge/desktop/tasks/"+taskID+"/artifacts", upload, nil)
}

// Liveness 探一次云端进程是否可达，doctor 用。
//
// 走根路径的 /health/live 而不是 /bridge/status：后者要手机端会话凭据，设备令牌去看不到它。
func (c *Client) Liveness(ctx context.Context) error {
	origin, err := originOf(c.Base)
	if err != nil {
		return err
	}
	return c.do(ctx, http.MethodGet, origin+"/health/live", nil, nil)
}

func originOf(base string) (string, error) {
	parsed, err := url.Parse(base)
	if err != nil {
		return "", err
	}
	if parsed.Scheme == "" || parsed.Host == "" {
		return "", fmt.Errorf("server_url %q 缺少 scheme 或主机名", base)
	}
	return parsed.Scheme + "://" + parsed.Host, nil
}

func (c *Client) get(ctx context.Context, path string, query url.Values, out any) error {
	if len(query) > 0 {
		path += "?" + query.Encode()
	}
	return c.do(ctx, http.MethodGet, path, nil, out)
}

// absoluteOf 让探活这类不在 API 前缀下的端点共用同一套请求与错误处理。
func (c *Client) absoluteOf(path string) string {
	if strings.HasPrefix(path, "http://") || strings.HasPrefix(path, "https://") {
		return path
	}
	return c.Base + path
}

func (c *Client) post(ctx context.Context, path string, body, out any) error {
	return c.do(ctx, http.MethodPost, path, body, out)
}

func (c *Client) do(ctx context.Context, method, path string, body, out any) error {
	var reader io.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return err
		}
		reader = bytes.NewReader(data)
	}
	request, err := http.NewRequestWithContext(ctx, method, c.absoluteOf(path), reader)
	if err != nil {
		return err
	}
	if body != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	if c.Token != "" {
		request.Header.Set("Authorization", "Bearer "+c.Token)
	}
	response, err := c.HTTP.Do(request)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, 4<<20))
	if err != nil {
		return err
	}
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return decodeError(response.StatusCode, data)
	}
	if out == nil || len(data) == 0 {
		return nil
	}
	if err := json.Unmarshal(data, out); err != nil {
		return fmt.Errorf("解析 %s 响应: %w", path, err)
	}
	return nil
}

func decodeError(status int, data []byte) error {
	out := &Error{Status: status, Code: "unknown", Message: strings.TrimSpace(string(data))}
	var envelope struct {
		Error struct {
			Code    string `json:"code"`
			Message string `json:"message"`
		} `json:"error"`
		Detail string `json:"detail"`
	}
	if json.Unmarshal(data, &envelope) == nil {
		if envelope.Error.Code != "" {
			out.Code = envelope.Error.Code
		}
		if envelope.Error.Message != "" {
			out.Message = envelope.Error.Message
		} else if envelope.Detail != "" {
			out.Message = envelope.Detail
		}
	}
	if out.Message == "" {
		out.Message = http.StatusText(status)
	}
	return out
}

func decodeFrames(raw []json.RawMessage) ([]*protocol.Frame, error) {
	frames := make([]*protocol.Frame, 0, len(raw))
	for _, item := range raw {
		frame, err := protocol.Decode(item)
		if err != nil {
			return nil, err
		}
		frames = append(frames, frame)
	}
	return frames, nil
}
