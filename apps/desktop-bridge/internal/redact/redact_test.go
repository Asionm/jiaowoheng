package redact

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestTextMasksDeviceTokenShape(t *testing.T) {
	// 设备令牌就是 "bt-" + urlsafe 随机串，配对输出、日志、Agent 回显都可能带上。
	value := "pairing failed with bt-" + strings.Repeat("aB3-_", 8)
	got := Text(value)
	if strings.Contains(got, "bt-aaaaaa") || strings.Contains(got, "aB3-_aB3-_") {
		t.Fatalf("设备令牌没被掩掉: %s", got)
	}
	if !strings.Contains(got, "bt-***") {
		t.Fatalf("要留下形状提示方便排查: %s", got)
	}
}

func TestTextMasksVendorKeys(t *testing.T) {
	for _, in := range []string{
		"sk-ant-1234567890abcdef",
		"X-API-KEY: 0123456789abcdef",
		"api_key = \"supersecretvalue\"",
		"Authorization: Bearer sometokenhere",
		"password: 'p@ssw0rd1234'",
	} {
		got := Text(in)
		if strings.Contains(got, "1234567890abcdef") || strings.Contains(got, "supersecretvalue") ||
			strings.Contains(got, "sometokenhere") || strings.Contains(got, "p@ssw0rd1234") {
			t.Fatalf("凭据原值漏出: %q -> %q", in, got)
		}
		if !strings.Contains(got, "***") {
			t.Fatalf("要留下掩码: %q -> %q", in, got)
		}
	}
}

func TestTextKeepsKeyNameAndPlainProse(t *testing.T) {
	got := Text("api_key: 0123456789abcd")
	if !strings.HasPrefix(got, "api_key") {
		t.Fatalf("保留键名才看得出是哪条凭据漏了: %q", got)
	}
	// 只掩到 scheme 就停等于没掩：令牌在 scheme 后面那一段。
	header := Text("curl -H 'Authorization: Bearer eyJhbGciOiJIUzI1Ni1c2Fsd'")
	if strings.Contains(header, "eyJhbGci") {
		t.Fatalf("Bearer 后面的令牌必须被掩掉: %q", header)
	}
	if !strings.Contains(header, "Bearer") {
		t.Fatalf("scheme 留着方便对照请求头: %q", header)
	}
	plain := "已在 src/main.py 里补上超时重试，共改动 3 个文件。"
	if Text(plain) != plain {
		t.Fatalf("正常中文正文不该被改写: %q", Text(plain))
	}
	if Text("") != "" {
		t.Fatal("空串要原样返回")
	}
}

func TestPathHidesHomeDirectory(t *testing.T) {
	home, err := os.UserHomeDir()
	if err != nil {
		t.Skip("拿不到家目录，跳过路径脱敏")
	}
	home = filepath.Clean(home)
	if got := Path(home); got != "~" {
		t.Fatalf("家目录本身要收敛成 ~，实际 %q", got)
	}
	nested := filepath.Join(home, "project", "secret-repo")
	got := Path(nested)
	if strings.Contains(got, home) {
		t.Fatalf("家目录名（含用户名）不该上行: %q", got)
	}
	if !strings.HasPrefix(got, "~") || !strings.HasSuffix(got, filepath.Join("project", "secret-repo")) {
		t.Fatalf("相对部分要保留可读性，实际 %q", got)
	}
	elsewhere := filepath.Join(string(filepath.Separator), "opt", "app")
	if got := Path(elsewhere); got != elsewhere {
		t.Fatalf("家目录外的绝对路径不该被改写，实际 %q", got)
	}
	if Path("") != "" {
		t.Fatal("空路径要原样返回")
	}
	// Agent 的报错通常把路径写在句子中间，只处理"整串是路径"会整段漏出去。
	embedded := "读取 " + filepath.Join(home, ".claude", "settings.json") + " 失败"
	if got := Path(embedded); strings.Contains(got, home) {
		t.Fatalf("句中出现的家目录也要收敛: %q", got)
	}
}

func TestLineCoversBothPathsAndSecrets(t *testing.T) {
	home, err := os.UserHomeDir()
	if err != nil {
		t.Skip("拿不到家目录")
	}
	got := Line("在 " + filepath.Join(home, ".codex", "auth.json") + " 里的 api_key=0123456789abcd")
	if strings.Contains(got, filepath.Clean(home)) {
		t.Fatalf("正文里的家目录没被收敛: %q", got)
	}
	if strings.Contains(got, "0123456789abcd") {
		t.Fatalf("正文里的凭据没被掩掉: %q", got)
	}
	if !strings.Contains(got, "~") || !strings.Contains(got, "***") {
		t.Fatalf("要留下可读的替代: %q", got)
	}
}
