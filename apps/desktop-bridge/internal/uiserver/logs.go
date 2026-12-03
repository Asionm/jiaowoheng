package uiserver

import (
	"bufio"
	"errors"
	"io"
	"os"
	"strconv"
	"strings"

	"jiawoheng/desktop-bridge/internal/redact"
)

// tailWindow 是读日志时只看的尾部字节数：日志会长到几百 MB，界面要的是最后几百行，
// 不是把整个文件读进内存再切。
const tailWindow = 512 << 10

// defaultLogLines 与 maxLogLines 是给界面的上下限。
const (
	defaultLogLines = 200
	maxLogLines     = 2000
)

// tailLines 返回日志尾部至多 limit 行，以及"是否被窗口截断过"。
//
// 落盘时已经过一遍 redact，这里再走一次：界面拿到的是文件的原始读取路径，
// 万一有人手工往里粘过带令牌的一行，不该顺着本机端口再显示一遍。
func tailLines(path string, limit int) (lines []string, truncated bool, err error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, false, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, false, err
	}
	offset := int64(0)
	if info.Size() > tailWindow {
		offset = info.Size() - tailWindow
		if _, err := file.Seek(offset, io.SeekStart); err != nil {
			return nil, false, err
		}
		truncated = true
	} else {
		truncated = false
	}
	scanner := bufio.NewScanner(file)
	scanner.Buffer(make([]byte, 0, 64<<10), 1<<20)
	all := make([]string, 0, limit+16)
	first := true
	for scanner.Scan() {
		line := scanner.Text()
		// 窗口起点大概率落在某一行中间，丢掉这一截，别把半句话显示成一条怪记录。
		if truncated && first {
			first = false
			continue
		}
		first = false
		if strings.TrimSpace(line) == "" {
			continue
		}
		all = append(all, redact.Line(line))
	}
	if err := scanner.Err(); err != nil && !errors.Is(err, io.EOF) {
		return nil, truncated, err
	}
	if len(all) > limit {
		all = all[len(all)-limit:]
	}
	return all, truncated, nil
}

// logLimit 解析界面上的 ?tail=N，越界就收敛，不给它读整个文件的口子。
func logLimit(query string) int {
	if strings.TrimSpace(query) == "" {
		return defaultLogLines
	}
	value, err := strconv.Atoi(strings.TrimSpace(query))
	if err != nil || value <= 0 {
		return defaultLogLines
	}
	if value > maxLogLines {
		return maxLogLines
	}
	return value
}
