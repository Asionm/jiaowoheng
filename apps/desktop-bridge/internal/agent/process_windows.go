//go:build windows

package agent

import (
	"os/exec"
	"strconv"
	"syscall"
)

const (
	createNewProcessGroup = 0x00000200 // CREATE_NEW_PROCESS_GROUP
	createNoWindow        = 0x08000000 // CREATE_NO_WINDOW
)

func sysProcAttr() *syscall.SysProcAttr {
	// 新进程组：Ctrl+C 只影响信风自己，取消 Agent 统一走 killTree。
	return &syscall.SysProcAttr{CreationFlags: createNewProcessGroup}
}

// killTree 用 taskkill /T /F 覆盖整棵进程树。Go 的 Process.Kill 只杀直接子进程，
// 而 Agent CLI 通常派生 node/编译器/测试器等孙子进程，留下它们等于让任务继续改文件。
func killTree(cmd *exec.Cmd) {
	if cmd == nil || cmd.Process == nil {
		return
	}
	killer := exec.Command("taskkill", "/T", "/F", "/PID", strconv.Itoa(cmd.Process.Pid))
	killer.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindow}
	_ = killer.Run()
}
