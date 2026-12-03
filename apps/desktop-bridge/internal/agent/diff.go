package agent

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// unifiedDiff 给出足够人读的最小 diff：去掉公共首尾，中间整段替换。
//
// 真实 diff 由各家 Agent 自己产出；这里用于把本地前后内容拼成手机端可读的产物。
func unifiedDiff(name, before, after string) string {
	oldLines := splitLines(before)
	newLines := splitLines(after)
	head := 0
	for head < len(oldLines) && head < len(newLines) && oldLines[head] == newLines[head] {
		head++
	}
	tail := 0
	for tail < len(oldLines)-head && tail < len(newLines)-head &&
		oldLines[len(oldLines)-1-tail] == newLines[len(newLines)-1-tail] {
		tail++
	}
	var builder strings.Builder
	builder.WriteString("--- a/" + name + "\n")
	builder.WriteString("+++ b/" + name + "\n")
	builder.WriteString("@@ -" + strconv.Itoa(head+1) + "," + strconv.Itoa(len(oldLines)-head-tail) +
		" +" + strconv.Itoa(head+1) + "," + strconv.Itoa(len(newLines)-head-tail) + " @@\n")
	for _, line := range oldLines[head : len(oldLines)-tail] {
		builder.WriteString("-" + line + "\n")
	}
	for _, line := range newLines[head : len(newLines)-tail] {
		builder.WriteString("+" + line + "\n")
	}
	return builder.String()
}

func splitLines(value string) []string {
	if value == "" {
		return nil
	}
	lines := strings.Split(strings.ReplaceAll(value, "\r\n", "\n"), "\n")
	if len(lines) > 0 && lines[len(lines)-1] == "" {
		lines = lines[:len(lines)-1]
	}
	return lines
}

func readFileOrEmpty(path string) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return string(data)
}

func writeFileIfDir(dir, path, body string) error {
	if dir == "" {
		return nil
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	return os.WriteFile(filepath.Clean(path), []byte(body), 0o600)
}
