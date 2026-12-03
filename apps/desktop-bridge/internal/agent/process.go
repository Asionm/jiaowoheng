package agent

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// DefaultOutputCap 是单次执行读取的上限字节数：跑飞的命令不该把内存吃穿。
const DefaultOutputCap = 8 << 20

// Line 是子进程输出的一行，Err 表示来自 stderr。
type Line struct {
	Text string
	Err  bool
}

// ProcessConf 描述怎么起一个进程。参数一律数组传递，不拼 shell 字符串；
// 提示词走 stdin 或独立参数，避免把用户文本当命令解释。
type ProcessConf struct {
	Dir      string
	Binary   string
	Args     []string
	Env      []string
	Stdin    string
	RawLog   string
	MaxBytes int64
}

// Process 是一个已启动的子进程及其输出管道。
type Process struct {
	Lines chan Line

	cmd     *exec.Cmd
	done    chan struct{}
	raw     *os.File
	rawMu   sync.Mutex
	inMu    sync.Mutex
	stdin   io.WriteCloser
	stdout  io.ReadCloser
	stderr  io.ReadCloser
	cleanup bool

	mu       sync.Mutex
	exitCode int
	waitErr  error
	written  int64
	capped   bool
	killed   bool
}

// StartProcess 起进程并开始读输出。ctx 取消即杀整棵进程树。
func StartProcess(ctx context.Context, conf ProcessConf) (*Process, error) {
	if conf.Binary == "" {
		return nil, errors.New("适配器未提供可执行文件")
	}
	if conf.Dir != "" {
		info, err := os.Stat(conf.Dir)
		if err != nil {
			return nil, fmt.Errorf("工作目录不可用: %w", err)
		}
		if !info.IsDir() {
			return nil, fmt.Errorf("工作目录不是目录: %s", conf.Dir)
		}
	}
	binary, err := exec.LookPath(conf.Binary)
	if err != nil {
		return nil, fmt.Errorf("找不到可执行文件 %s: %w", conf.Binary, err)
	}
	maxBytes := conf.MaxBytes
	if maxBytes <= 0 {
		maxBytes = DefaultOutputCap
	}
	cmd := exec.CommandContext(ctx, binary, conf.Args...)
	cmd.Dir = conf.Dir
	cmd.WaitDelay = 5 * time.Second
	if len(conf.Env) > 0 {
		// 只追加本机配置的变量；这份环境永远不会被上报。
		cmd.Env = append(os.Environ(), conf.Env...)
	}
	process := &Process{
		cmd:     cmd,
		Lines:   make(chan Line, 64),
		done:    make(chan struct{}),
		cleanup: true,
	}
	cmd.SysProcAttr = sysProcAttr()
	// 覆盖默认取消：只杀直接子进程会留下继续写输出的孙子进程。
	cmd.Cancel = func() error {
		killTree(cmd)
		return nil
	}
	if conf.RawLog != "" {
		if err := os.MkdirAll(filepath.Dir(conf.RawLog), 0o700); err != nil {
			return nil, err
		}
		file, err := os.OpenFile(conf.RawLog, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o600)
		if err != nil {
			return nil, err
		}
		process.raw = file
	}
	stdin, err := cmd.StdinPipe()
	if err != nil {
		process.closeRaw()
		return nil, err
	}
	process.stdin = stdin
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		process.closeAll()
		return nil, err
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		process.closeAll()
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		process.closeAll()
		return nil, err
	}
	process.stdout, process.stderr = stdout, stderr
	go process.pump(stdout, false, maxBytes)
	go process.pump(stderr, true, maxBytes)
	go process.reap()
	if conf.Stdin != "" {
		go func() {
			// 写完即关 stdin：多数 Agent CLI 在等 EOF 才开始处理整段提示词。
			_ = process.WriteInput(conf.Stdin, true)
		}()
	}
	return process, nil
}

func (p *Process) closeRaw() {
	p.rawMu.Lock()
	defer p.rawMu.Unlock()
	if p.raw != nil {
		_ = p.raw.Close()
		p.raw = nil
	}
}

func (p *Process) closeAll() {
	p.closeRaw()
	p.inMu.Lock()
	if p.stdin != nil {
		_ = p.stdin.Close()
		p.stdin = nil
	}
	p.inMu.Unlock()
}

func (p *Process) pump(reader io.Reader, isErr bool, limit int64) {
	scanner := bufio.NewScanner(reader)
	scanner.Buffer(make([]byte, 64*1024), 1<<20)
	for scanner.Scan() {
		text := scanner.Text()
		p.mu.Lock()
		p.written += int64(len(text) + 1)
		if p.written > limit && !p.capped {
			p.capped = true
		}
		capped := p.capped
		p.mu.Unlock()
		p.writeRaw(text)
		if capped {
			continue // 继续排空管道以免子进程写阻塞，但不再交给适配器
		}
		p.Lines <- Line{Text: text, Err: isErr}
	}
	if err := scanner.Err(); err != nil && !errors.Is(err, os.ErrClosed) {
		p.emitDropped("读取输出失败: " + err.Error())
	}
}

func (p *Process) writeRaw(text string) {
	p.rawMu.Lock()
	defer p.rawMu.Unlock()
	if p.raw == nil {
		return
	}
	_, _ = p.raw.WriteString(time.Now().UTC().Format(time.RFC3339Nano) + " " + text + "\n")
}

func (p *Process) emitDropped(text string) {
	select {
	case p.Lines <- Line{Text: text, Err: true}:
	default:
	}
}

func (p *Process) reap() {
	err := p.cmd.Wait()
	p.closeAll()
	code := 0
	switch {
	case err == nil:
	case errors.Is(err, context.Canceled), errors.Is(err, context.DeadlineExceeded):
		code = -1
	default:
		var exit *exec.ExitError
		if errors.As(err, &exit) {
			code = exit.ExitCode()
		} else {
			code = -1
		}
	}
	p.mu.Lock()
	p.exitCode = code
	p.waitErr = err
	p.mu.Unlock()
	close(p.Lines)
	close(p.done)
}

// Done 在进程退出并读完输出后关闭。
func (p *Process) Done() <-chan struct{} { return p.done }

// WriteInput 往 stdin 写一段文本；close 为 true 时写完关闭管道。
func (p *Process) WriteInput(text string, closePipe bool) error {
	p.inMu.Lock()
	defer p.inMu.Unlock()
	select {
	case <-p.done:
		return errors.New("进程已结束，无法写入输入")
	default:
	}
	if p.stdin == nil {
		return errors.New("输入管道已关闭")
	}
	payload := strings.TrimRight(text, "\n")
	if !closePipe {
		payload += "\n"
	}
	if _, err := io.WriteString(p.stdin, payload); err != nil {
		return err
	}
	if closePipe {
		_ = p.stdin.Close()
		p.stdin = nil
	}
	return nil
}

// SendInput 在运行中追加一行指令，供 task.input 使用。
func (p *Process) SendInput(text string) error { return p.WriteInput(text, false) }

// Cancel 杀掉进程树。Windows 上 Agent 还会派生孙进程，必须整棵树处理。
func (p *Process) Cancel() {
	p.mu.Lock()
	if p.killed || p.cmd == nil || p.cmd.Process == nil {
		p.mu.Unlock()
		return
	}
	p.killed = true
	p.mu.Unlock()
	killTree(p.cmd)
}

// Killed 报告是否已主动终止。
func (p *Process) Killed() bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.killed
}

// ExitCode 只有在 Done 关闭后才有意义。
func (p *Process) ExitCode() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.exitCode
}

// WaitErr 返回 cmd.Wait 的原始错误，用于区分"退出码非零"与"没跑起来"。
func (p *Process) WaitErr() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.waitErr
}

// Capped 报告输出是否触达字节上限。
func (p *Process) Capped() bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.capped
}

// PID 给诊断与审批留档用。
func (p *Process) PID() int {
	if p.cmd == nil || p.cmd.Process == nil {
		return 0
	}
	return p.cmd.Process.Pid
}
