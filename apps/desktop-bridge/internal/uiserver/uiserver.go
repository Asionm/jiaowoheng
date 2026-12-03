// Package uiserver 是桌面界面的本机控制口。
//
// 只监听 127.0.0.1、端口随机、每次启动换一个一次性令牌，令牌只通过 stdout 的那行握手
// 交给拉起它的桌面壳。界面因此不需要知道设备令牌、也不碰任何判定规则：
// 批准/拒绝/取消/改配置走的都是信风自己的闸门，绕不过 require_approval，也改不动目录白名单。
//
// 这里同时是"人话"的出口：页面上每一句状态、每一个能点的按钮都由 Go 决定，
// 托盘和界面才可能说同一套话，JS 里才不会长出第二套业务规则。
package uiserver

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// 界面一次只看一屏事实，事件流允许丢：宁可少推送，也不能让慢窗口拖住执行路径。
const (
	// MaxClients 限制同时挂 SSE 的窗口数，多余的连接直接拒，避免刷屏式轮询。
	MaxClients = 8
	// MaxBodyBytes 是界面提交体的上限：配置页写不出更大的合法 JSON。
	MaxBodyBytes = 64 << 10
	clientBuffer = 64
	// defaultRefresh 是快照重推间隔；界面打开后不需要自己轮状态。
	defaultRefresh = time.Second
	keepaliveEvery = 15 * time.Second
)

// SSE 事件名，界面按名字分派，不猜结构。
const (
	EventSnapshot = "snapshot"
	EventActivity = "activity"
)

// Engine 是界面对信风的全部依赖。
type Engine interface {
	Snapshot() connector.Snapshot
	Runner() *connector.Runner
	Agents() []agent.Manifest
	Candidates() []agent.Manifest
	// CandidateReasons 报出每个候选的不可用原因；界面据此解释"为什么接不了单"。
	CandidateReasons() map[string]string
	// PendingInstalls 报出"没装但可以 npm 自动安装"的内置 CLI。
	PendingInstalls() []connector.InstallJob
	// InstallAgent 装一个内置 CLI 并重新探测；产品路径走 npm 全局包。
	InstallAgent(ctx context.Context, id string) (string, error)
	Redetect() []agent.Manifest
	ObserveUplink(hook func(*protocol.Frame))
}

// Static 是引擎起不来时的占位：界面照样打开，把原因显示在状态页，
// 而不是让桌面壳只看到一个已经退出的子进程。
type Static struct{ Snap connector.Snapshot }

func (s Static) Snapshot() connector.Snapshot                  { return s.Snap }
func (s Static) Runner() *connector.Runner                     { return nil }
func (s Static) Agents() []agent.Manifest                      { return nil }
func (s Static) Candidates() []agent.Manifest                  { return nil }
func (s Static) CandidateReasons() map[string]string           { return nil }
func (s Static) PendingInstalls() []connector.InstallJob       { return nil }
func (s Static) InstallAgent(context.Context, string) (string, error) {
	return "", errors.New("连通引擎未运行，不能自动安装 CLI")
}
func (s Static) Redetect() []agent.Manifest          { return nil }
func (s Static) ObserveUplink(func(*protocol.Frame)) {}

// Options 传给 New。
type Options struct {
	Paths   config.Paths
	Logger  *slog.Logger
	Engine  Engine
	Notice  string
	Refresh time.Duration
	// OnShutdown 让界面请求"干净退出"：直接杀进程会让正在跑的 Agent 没有终态，
	// 云端只能等租约过期，而走这条路径执行器会取消任务并把取消写上去行。
	OnShutdown func()
}

// Server 是本机控制接口。
type Server struct {
	paths      config.Paths
	engine     Engine
	log        *slog.Logger
	refresh    time.Duration
	token      string
	onShutdown func()

	mu           sync.Mutex
	notice       string
	installNote  string
	installBusy  bool
	clients      map[chan string]struct{}
	dropped      int64

	poke     chan struct{}
	listener net.Listener
	http     *http.Server
}

// New 生成一次性令牌并接好引擎。
func New(opts Options) (*Server, error) {
	token, err := randomToken()
	if err != nil {
		return nil, err
	}
	engine := opts.Engine
	if engine == nil {
		engine = Static{}
	}
	logger := opts.Logger
	if logger == nil {
		logger = slog.Default()
	}
	refresh := opts.Refresh
	if refresh <= 0 {
		refresh = defaultRefresh
	}
	return &Server{
		paths:      opts.Paths,
		engine:     engine,
		log:        logger,
		refresh:    refresh,
		token:      token,
		notice:     strings.TrimSpace(opts.Notice),
		onShutdown: opts.OnShutdown,
		clients:    map[chan string]struct{}{},
		poke:       make(chan struct{}, 1),
	}, nil
}

// Token 只给拉起进程的桌面壳，不进界面、不进日志。
func (s *Server) Token() string { return s.token }

// Port 是实际监听端口，未 Start 时为 0。
func (s *Server) Port() int {
	if s.listener == nil {
		return 0
	}
	addr, ok := s.listener.Addr().(*net.TCPAddr)
	if !ok {
		return 0
	}
	return addr.Port
}

// Start 绑定 127.0.0.1 上的随机端口并服务到 ctx 结束，返回端口号。
func (s *Server) Start(ctx context.Context) (int, error) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return 0, err
	}
	return s.serve(ctx, listener)
}

func (s *Server) serve(ctx context.Context, listener net.Listener) (int, error) {
	s.listener = listener
	s.http = &http.Server{
		Handler:           s.Handler(),
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       2 * keepaliveEvery,
	}
	// 观察者接管上行帧流：界面的活动条和云端收到的事件是同一份，不是两套计数。
	s.engine.ObserveUplink(s.onFrame)
	go s.publish(ctx)
	go func() {
		<-ctx.Done()
		s.engine.ObserveUplink(nil)
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		_ = s.http.Shutdown(shutdownCtx)
	}()
	go func() {
		if err := s.http.Serve(listener); err != nil && !errors.Is(err, http.ErrServerClosed) {
			s.log.Warn("本机控制接口异常退出", "error", err)
		}
	}()
	port := s.Port()
	s.log.Info("本机控制接口已就绪", "addr", listener.Addr().String())
	return port, nil
}

// Handler 暴露路由给测试与复用真实监口的调用方。
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/snapshot", s.auth(s.handleSnapshot))
	mux.HandleFunc("GET /api/events", s.auth(s.handleEvents))
	mux.HandleFunc("GET /api/config", s.auth(s.handleGetConfig))
	mux.HandleFunc("PUT /api/config", s.auth(s.handlePutConfig))
	mux.HandleFunc("POST /api/tasks/{id}/{action}", s.auth(s.handleTaskAction))
	mux.HandleFunc("POST /api/agents/redetect", s.auth(s.handleRedetect))
	mux.HandleFunc("POST /api/agents/install", s.auth(s.handleInstallAgent))
	mux.HandleFunc("POST /api/pair", s.auth(s.handlePair))
	mux.HandleFunc("POST /api/unpair", s.auth(s.handleUnpair))
	mux.HandleFunc("POST /api/shutdown", s.auth(s.handleShutdown))
	mux.HandleFunc("GET /api/logs", s.auth(s.handleLogs))
	mux.HandleFunc("GET /api/history", s.auth(s.handleHistory))
	mux.HandleFunc("GET /api/history/{id}/log", s.auth(s.handleHistoryLog))
	mux.HandleFunc("GET /api/paths", s.auth(s.handlePaths))
	return mux
}

// SetNotice 换掉状态页顶部的引擎异常说明；连通引擎退出时由命令层调用。
func (s *Server) SetNotice(text string) {
	s.mu.Lock()
	s.notice = strings.TrimSpace(text)
	s.mu.Unlock()
	s.publishSnapshot()
}

func (s *Server) Notice() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.notice
}

// SetInstallNote 更新 CLI 自动安装的进度说明（running=false 且 note 为空即清掉）。
// 进度走快照里独立的字段，不占 notice：安装是日常动作，不该顶掉引擎异常的提示。
func (s *Server) SetInstallNote(note string, running bool) {
	s.mu.Lock()
	s.installNote = strings.TrimSpace(note)
	s.installBusy = running
	s.mu.Unlock()
	s.publishSnapshot()
}

func (s *Server) installState() (string, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.installNote, s.installBusy
}

// auth 挡两件事：不是本机地址的 Host（DNS rebinding 把域名指到 127.0.0.1），
// 以及没有一次性令牌的请求。令牌定长随机，比较用常数时间，别把长度漏出去。
func (s *Server) auth(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if !isLoopbackHost(r.Host) {
			s.writeError(w, http.StatusForbidden, "只接受指向本机地址的访问")
			return
		}
		provided := strings.TrimSpace(strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "))
		if subtle.ConstantTimeCompare([]byte(provided), []byte(s.token)) != 1 {
			s.writeError(w, http.StatusUnauthorized, "缺少或错误的本机令牌")
			return
		}
		next(w, r)
	}
}

func isLoopbackHost(host string) bool {
	name := host
	if parsed, _, err := net.SplitHostPort(host); err == nil {
		name = parsed
	}
	name = strings.Trim(name, "[]")
	if strings.EqualFold(name, "localhost") {
		return true
	}
	ip := net.ParseIP(name)
	return ip != nil && ip.IsLoopback()
}

func randomToken() (string, error) {
	raw := make([]byte, 32)
	if _, err := rand.Read(raw); err != nil {
		return "", fmt.Errorf("生成本机令牌: %w", err)
	}
	return hex.EncodeToString(raw), nil
}

// onFrame 由队列在写盘锁之外调用，所以这里只能做非阻塞投递。
func (s *Server) onFrame(frame *protocol.Frame) {
	s.broadcast(EventActivity, describeFrame(frame))
	select {
	case s.poke <- struct{}{}:
	default:
	}
}

func (s *Server) publish(ctx context.Context) {
	ticker := time.NewTicker(s.refresh)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			s.publishSnapshot()
		case <-s.poke:
			s.publishSnapshot()
		}
	}
}

func (s *Server) publishSnapshot() {
	s.broadcast(EventSnapshot, s.view())
}

func (s *Server) broadcast(event string, payload any) {
	message, err := encodeEvent(event, payload)
	if err != nil {
		s.log.Warn("界面事件编码失败", "event", event, "error", err)
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	for client := range s.clients {
		select {
		case client <- message:
		default:
			// 窗口不读流（最小化、卡住）就丢推送，让它自己重连补一帧快照。
			s.dropped++
		}
	}
}

func encodeEvent(event string, payload any) (string, error) {
	data, err := json.Marshal(payload)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("event: %s\ndata: %s\n\n", event, data), nil
}

func (s *Server) subscribe() (chan string, error) {
	messages := make(chan string, clientBuffer)
	s.mu.Lock()
	defer s.mu.Unlock()
	if len(s.clients) >= MaxClients {
		return nil, fmt.Errorf("本机界面连接数已达上限 %d", MaxClients)
	}
	s.clients[messages] = struct{}{}
	return messages, nil
}

func (s *Server) unsubscribe(messages chan string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.clients, messages)
}

// writeJSON 关掉 HTML 转义：路径与标题里的 & < > 被转成 \u0026 会让界面显示出一串看不懂的东西。
func (s *Server) writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	var buffer bytes.Buffer
	encoder := json.NewEncoder(&buffer)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(payload); err != nil {
		s.log.Warn("界面响应编码失败", "error", err)
		return
	}
	_, _ = io.WriteString(w, buffer.String())
}

func (s *Server) writeError(w http.ResponseWriter, status int, message string) {
	s.writeJSON(w, status, errorView{OK: false, Error: message})
}

type errorView struct {
	OK    bool   `json:"ok"`
	Error string `json:"error"`
}
