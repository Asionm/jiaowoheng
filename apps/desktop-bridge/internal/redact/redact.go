// Package redact 在文本离开本机之前收敛一次。
//
// 上行的只有摘要：设备令牌、别处的令牌写法、家目录绝对路径都不该出现在云端事件里。
// 这里做的是兜底，真正的边界是"适配器自己决定上报什么"。
package redact

import (
	"os"
	"path/filepath"
	"regexp"
)

var (
	// 信风自己的设备令牌形状。
	reDeviceToken = regexp.MustCompile(`bt-[A-Za-z0-9_\-\.]{8,}`)
	// 常见厂商密钥前缀。
	reVendorKey = regexp.MustCompile(`sk-[A-Za-z0-9_\-\.]{10,}`)
	reAPIsKey   = regexp.MustCompile(`(?i)x-apis-[A-Za-z0-9]{6,}`)
	// Authorization: Bearer <token> 这类头里的凭据段。
	reScheme = regexp.MustCompile(`(?i)\b(bearer|basic|token)[ \t]+[^\s"',;]{6,}`)
	// key = value 形式的凭据：保留键名（和 scheme），只掩掉值。
	reKeyValue = regexp.MustCompile(`(?i)(api[_-]?key|auth[_-]?token|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|authorization)["']?(\s*[:=]\s*)(bearer|basic)?[ \t]*["']?[^\s"']{6,}`)
)

var homePrefix = func() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return ""
	}
	return filepath.Clean(home)
}()

// homeLiteral 匹配句中出现的家目录，不只是整串就是个路径的情况。
var homeLiteral = func() *regexp.Regexp {
	if homePrefix == "" {
		return nil
	}
	return regexp.MustCompile(regexp.QuoteMeta(homePrefix))
}()

// Text 掩掉凭据，不改正文结构。
// key=value 要排在 scheme 之前：让它把 "Bearer <token>" 整段一次掩掉，
// 否则两条规则各掩一半，日志里会留下 "Bearer *** ***" 这种看不懂的东西。
func Text(value string) string {
	if value == "" {
		return value
	}
	out := reDeviceToken.ReplaceAllString(value, "bt-***")
	out = reVendorKey.ReplaceAllString(out, "sk-***")
	out = reAPIsKey.ReplaceAllString(out, "x-apis-***")
	out = reKeyValue.ReplaceAllStringFunc(out, func(match string) string {
		groups := reKeyValue.FindStringSubmatch(match)
		if len(groups) < 3 {
			return "***"
		}
		if groups[3] != "" {
			return groups[1] + groups[2] + groups[3] + " ***"
		}
		return groups[1] + groups[2] + "***"
	})
	return reScheme.ReplaceAllStringFunc(out, func(match string) string {
		groups := reScheme.FindStringSubmatch(match)
		if len(groups) < 2 {
			return "***"
		}
		return groups[1] + " ***"
	})
}

// Path 把家目录换成 ~，其余分隔符按本机原样，方便手机端阅读又不暴露用户名。
func Path(value string) string {
	if value == "" || homeLiteral == nil {
		return value
	}
	if filepath.Clean(value) == homePrefix {
		return "~"
	}
	return homeLiteral.ReplaceAllString(value, "~")
}

// Line 同时做凭据掩码与路径脱敏，给事件正文用。
func Line(value string) string {
	return Text(Path(value))
}
