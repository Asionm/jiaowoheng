package uiserver

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"jiawoheng/desktop-bridge/internal/agent"
	"jiawoheng/desktop-bridge/internal/api"
	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/connector"
	"jiawoheng/desktop-bridge/internal/store"
)

// pairBody 是"傻瓜式配对"的全部输入：账号密码二选一配对码，外加可选的云端地址。
// 主路径是账号密码——界面填交我衡账号点一下就行；配对码留给手机端发起的场景。
type pairBody struct {
	Code      string `json:"code"`
	Username  string `json:"username"`
	Password  string `json:"password"`
	ServerURL string `json:"server_url"`
	Workspace string `json:"workspace"`
}

type pairView struct {
	OK         bool   `json:"ok"`
	DeviceID   string `json:"device_id"`
	ServerURL  string `json:"server_url"`
	DeviceName string `json:"device_name"`
	Note       string `json:"note"`
}

// handlePair 在界面上完成绑定：账号密码（主路径）或配对码，设备令牌落 device.json。
//
// 绑定不改引擎的运行状态——没绑定时引擎根本没起来，绑定成功后由桌面壳重启引擎，
// 新进程读到 device.json 才会真正连上云端。两条路径与命令行 bridge pair 走的是
// 同一套云端落盘逻辑（会话直建设备与配对码兑换殊途同归），不会出现第二套语义。
func (s *Server) handlePair(w http.ResponseWriter, r *http.Request) {
	var body pairBody
	if err := decodeBody(r, &body); err != nil {
		s.writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	code := normalizeCode(body.Code)
	username := strings.TrimSpace(body.Username)
	password := body.Password
	if code == "" && (username == "" || password == "") {
		s.writeError(w, http.StatusBadRequest,
			"账号密码是空的：填交我衡账号（手机 App 用的那个）就能接上")
		return
	}

	cfg, err := s.paths.Load()
	if err != nil {
		// 还没写过 config.toml 的全新机器：从默认值开始，配对成功后把生效值写回去。
		cfg = config.Default()
	}
	if strings.TrimSpace(body.ServerURL) != "" {
		cfg.ServerURL = strings.TrimSpace(body.ServerURL)
	}
	if strings.TrimSpace(body.Workspace) != "" {
		abs, err := filepath.Abs(strings.TrimSpace(body.Workspace))
		if err != nil {
			s.writeError(w, http.StatusBadRequest, fmt.Sprintf("目录 %q 解析不了: %v", body.Workspace, err))
			return
		}
		if info, statErr := os.Stat(abs); statErr != nil || !info.IsDir() {
			s.writeError(w, http.StatusBadRequest, "要加进白名单的目录不存在或不是目录："+abs)
			return
		}
		if !hasWorkspaceDir(cfg.Workspaces, abs) {
			cfg.Workspaces = append(cfg.Workspaces, config.Workspace{
				Path: abs, Label: filepath.Base(abs), Writable: true,
			})
		}
	}
	if err := cfg.Validate(); err != nil {
		s.writeError(w, http.StatusBadRequest, "配置不合法："+err.Error())
		return
	}
	base, err := cfg.APIBase()
	if err != nil {
		s.writeError(w, http.StatusBadRequest, "云端地址不合法："+err.Error())
		return
	}

	// 探测与配对共用一个超时上下文：没必要也不允许挂在没网的请求上不动。
	// 探测是尽力而为，失败只影响上报的能力清单，不挡绑定。
	ctx, cancel := context.WithTimeout(r.Context(), 60*time.Second)
	defer cancel()
	discovery := agent.Discover(ctx, cfg, s.paths)
	profile := api.PairRequest{
		DeviceName:       cfg.DeviceName,
		Platform:         platformName(),
		ConnectorVersion: connector.Version,
		Agents:           connector.AgentPayload(discovery.Registry()),
		Policy:           connector.LocalPolicy(cfg),
	}

	var response *api.PairResponse
	if code != "" {
		client := api.New(base, "")
		profile.Code = code
		response, err = client.Pair(ctx, profile)
	} else {
		// 主路径：账号密码。密码只出现在登录请求体里，绝不落盘、不进日志。
		response, err = api.BindWithPassword(ctx, base, username, password, profile)
	}
	if err != nil {
		if errors.Is(err, context.Canceled) {
			return
		}
		var apiErr *api.Error
		if errors.As(err, &apiErr) && apiErr.Status == http.StatusUnauthorized {
			s.writeError(w, http.StatusUnauthorized, "账号或密码不对：填手机 App 登录用的那个账号")
			return
		}
		if code != "" {
			// 配对码路径：过期/错了要讲清楚下一步（重新生成），不是笼统的"连接失败"。
			s.writeError(w, http.StatusBadGateway,
				fmt.Sprintf("配对失败：%v（配对码 10 分钟有效、连错 5 次作废；过期请在手机重新生成一个）", err))
			return
		}
		s.writeError(w, http.StatusBadGateway, fmt.Sprintf("连接失败：%v（检查网络后重试）", err))
		return
	}
	if err := config.SaveDevice(s.paths, config.Device{
		DeviceID:  response.DeviceID,
		Token:     response.Token,
		ServerURL: base,
		PairedAt:  time.Now().UTC().Format(time.RFC3339),
	}); err != nil {
		s.writeError(w, http.StatusInternalServerError, "配对成功但令牌落盘失败："+err.Error())
		return
	}
	if err := cfg.Save(s.paths); err != nil {
		s.writeError(w, http.StatusInternalServerError, "配对成功但配置落盘失败："+err.Error())
		return
	}
	s.log.Info("本机界面完成配对", "device_id", response.DeviceID, "server", base)
	s.publishSnapshot()
	s.writeJSON(w, http.StatusOK, pairView{
		OK: true, DeviceID: response.DeviceID, ServerURL: base, DeviceName: cfg.DeviceName,
		Note: "配对成功。连通引擎要带着新令牌重连，界面会自动重启引擎。",
	})
}

// handleUnpair 是界面上的「退出登录」，与命令行 bridge unpair 同一套落盘语义：
// 删 device.json、清掉本机待上行队列。引擎随后由桌面壳重启——新进程读不到
// 设备凭据就是未配对，界面回到登录页。注意这只影响本机绑定：云端那台设备
// 记录仍要靠用户在手机「我的 → 桌面」里吊销（或下次登录覆盖）。
func (s *Server) handleUnpair(w http.ResponseWriter, r *http.Request) {
	if err := s.paths.RemoveDevice(); err != nil {
		s.writeError(w, http.StatusInternalServerError, "删除设备凭据失败："+err.Error())
		return
	}
	// 队列里是已解绑设备的遗物，清不掉只记日志不拦退出：令牌已删，事件也送不上去了。
	if state, err := store.LoadState(s.paths.State()); err == nil {
		if outbox, oerr := store.OpenOutbox(s.paths.Outbox(), state); oerr == nil {
			if cerr := outbox.Clear(); cerr != nil {
				s.log.Warn("清空上行队列失败（不影响退出）", "err", cerr.Error())
			}
		}
	}
	s.log.Info("已在本机界面退出登录")
	s.publishSnapshot()
	s.writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

// normalizeCode 收下手机上显示的 XXXX-XXXX 或裸 8 位码：去掉空格与连字符，
// 统一成云端记录的那份裸码。大小写交给云端比对，本地不猜字母表。
func normalizeCode(raw string) string {
	code := strings.ToUpper(strings.TrimSpace(raw))
	code = strings.ReplaceAll(code, " ", "")
	return strings.ReplaceAll(code, "-", "")
}

func platformName() string { return runtime.GOOS + "/" + runtime.GOARCH }

// hasWorkspaceDir 判断目录是否已在白名单里：重复配对不把同一目录写两遍，
// 那会让手机端看到两条一样的可选目录。Windows 路径大小写不敏感。
func hasWorkspaceDir(existing []config.Workspace, dir string) bool {
	want := filepath.Clean(dir)
	for _, workspace := range existing {
		if strings.EqualFold(filepath.Clean(workspace.Path), want) {
			return true
		}
	}
	return false
}
