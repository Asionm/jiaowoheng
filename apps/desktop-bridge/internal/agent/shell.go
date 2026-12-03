package agent

import (
	"context"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"

	"jiawoheng/desktop-bridge/internal/config"
	"jiawoheng/desktop-bridge/internal/protocol"
)

// Shell 把"任何命令行工具"接成 Agent：用户配置二进制、参数与提示词注入方式。
//
// 它默认要求桌面审批——任意命令的破坏面比编码 Agent 更大，这道本地闸门不可被云端绕过。
type Shell struct {
	Conf       config.Agent
	DefaultDir string
	MaxBytes   int64
	fileMatch  *regexp.Regexp
}

// 提示词注入方式：参数/stdin/模板。未知值按 stdin，不猜。
const (
	promptModeStdin    = "stdin"
	promptModeArg      = "arg"
	promptModeTemplate = "template"
)

// NewShell 构造自定义命令适配器。
func NewShell(conf config.Agent, defaultDir string) *Shell {
	shell := &Shell{Conf: conf, DefaultDir: defaultDir, MaxBytes: DefaultOutputCap}
	if pattern := strings.TrimSpace(conf.FilePattern); pattern != "" {
		if compiled, err := regexp.Compile(pattern); err == nil {
			shell.fileMatch = compiled
		}
	}
	return shell
}

func (s *Shell) Manifest() Manifest {
	return Manifest{
		ID:              "shell",
		Label:           label(s.Conf.Binary, "自定义命令"),
		Available:       s.enabled() && s.Conf.Binary != "" && binaryAvailable(s.Conf.Binary),
		Version:         probeVersion(s.Conf.Binary),
		Capabilities:    []string{CapStream, CapCancel},
		DefaultWorkdir:  firstNonEmpty(s.Conf.DefaultWorkdir, s.DefaultDir),
		RequireApproval: s.requireApproval(),
	}
}

func (s *Shell) enabled() bool {
	return s.Conf.Enabled == nil || *s.Conf.Enabled
}

func (s *Shell) requireApproval() bool {
	if s.Conf.RequireApproval != nil {
		return *s.Conf.RequireApproval
	}
	// shell 是唯一能跑任意命令的适配器，默认必须先看一眼。
	return true
}

type shellSession struct {
	process *Process
	events  chan protocol.Event
}

func (s *Shell) Start(ctx context.Context, task Task) (Session, error) {
	workdir := firstNonEmpty(task.Workdir, firstNonEmpty(s.Conf.DefaultWorkdir, s.DefaultDir))
	conf := ProcessConf{
		Dir:      workdir,
		Binary:   s.Conf.Binary,
		Args:     expandArgs(s.Conf.Args, task, workdir),
		Env:      s.Conf.Env,
		RawLog:   rawLogPath(task),
		MaxBytes: s.MaxBytes,
	}
	switch promptMode(s.Conf.PromptMode) {
	case promptModeArg:
		conf.Args = append(conf.Args, task.Prompt)
	case promptModeTemplate:
		// 占位符已经在 expandArgs 里换掉，不再重复注入。
	default:
		conf.Stdin = task.Prompt
	}
	process, err := StartProcess(ctx, conf)
	if err != nil {
		return nil, err
	}
	session := &shellSession{process: process, events: make(chan protocol.Event, 64)}
	go s.translate(process, session.events)
	return session, nil
}

func (s *Shell) translate(process *Process, out chan<- protocol.Event) {
	defer close(out)
	for line := range process.Lines {
		if line.Err {
			out <- protocol.Event{Kind: protocol.KindLog, Text: line.Text, Meta: map[string]any{"level": "warn"}}
			continue
		}
		if s.fileMatch != nil {
			if match := s.fileMatch.FindStringSubmatch(line.Text); match != nil {
				path := match[len(match)-1]
				out <- FileChange(path, strings.TrimSpace(strings.Replace(line.Text, path, "", 1)))
				continue
			}
		}
		out <- Message(line.Text)
	}
}

func (s *shellSession) Events() <-chan protocol.Event { return s.events }
func (s *shellSession) Done() <-chan struct{}         { return s.process.Done() }
func (s *shellSession) Cancel()                       { s.process.Cancel() }
func (s *shellSession) SendInput(text string) error   { return s.process.SendInput(text) }

func (s *shellSession) Result() Result {
	code := s.process.ExitCode()
	if s.process.Killed() {
		return Result{
			State: "cancelled", ExitCode: code, ErrCode: "cancelled",
			Summary: "任务在桌面被取消，进程树已终止",
		}
	}
	if s.process.Capped() {
		return Result{
			State: "failed", ExitCode: code, ErrCode: "output_capped",
			ErrMessage: "输出超过本机字节上限，已停止读取",
			Summary:    "输出超过本机字节上限",
		}
	}
	if code != 0 {
		// Summary 给人看，ErrMessage 留进程级原始错误（signal、exit status）给诊断页。
		message := "命令退出码 " + strconv.Itoa(code)
		errMessage := message
		if err := s.process.WaitErr(); err != nil {
			errMessage = firstNonEmpty(err.Error(), message)
		}
		return Result{State: "failed", ExitCode: code, ErrCode: "exit_" + strconv.Itoa(code), ErrMessage: errMessage, Summary: message}
	}
	return Result{State: "succeeded", ExitCode: 0, Summary: "命令正常结束（退出码 0）"}
}

func promptMode(value string) string {
	switch strings.ToLower(strings.TrimSpace(value)) {
	case promptModeArg:
		return promptModeArg
	case promptModeTemplate:
		return promptModeTemplate
	default:
		return promptModeStdin
	}
}

// atLeastOne 是重试次数的兜底：云端的 attempt 从 1 起算，0/缺省都按首次执行处理。
func atLeastOne(value int) int {
	if value < 1 {
		return 1
	}
	return value
}

// expandArgs 只替换整段占位符，不做 shell 展开：{{prompt}} 变成一个参数，不会被再次解释。
func expandArgs(args []string, task Task, workdir string) []string {
	out := make([]string, 0, len(args))
	for _, arg := range args {
		arg = strings.ReplaceAll(arg, "{{task_id}}", task.ID)
		arg = strings.ReplaceAll(arg, "{{workdir}}", workdir)
		arg = strings.ReplaceAll(arg, "{{run_dir}}", task.RunDir)
		arg = strings.ReplaceAll(arg, "{{attempt}}", strconv.Itoa(atLeastOne(task.Attempt)))
		arg = strings.ReplaceAll(arg, "{{prompt}}", task.Prompt)
		out = append(out, arg)
	}
	return out
}

// rawLogPath 把子进程原始输出留在本地 runs/<task_id>/raw.log，只用于排障。
func rawLogPath(task Task) string {
	if task.RunDir == "" {
		return ""
	}
	return filepath.Join(task.RunDir, "raw.log")
}
