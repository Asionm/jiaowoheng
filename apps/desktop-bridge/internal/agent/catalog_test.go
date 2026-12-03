package agent

import (
	"testing"
)

// TestCatalogIntegrity 锁死插件库的登记质量：
// id 唯一、能接单的条目必须登记已知解析格式、能自动安装的必须登记 npm 包，
// 登录指引不许空着——界面靠它告诉用户"装好之后你自己要做的那一步"。
func TestCatalogIntegrity(t *testing.T) {
	seen := map[string]bool{}
	for _, entry := range Catalog() {
		if entry.ID == "" || entry.Label == "" || entry.Binary == "" {
			t.Fatalf("条目缺基础字段: %+v", entry)
		}
		if seen[entry.ID] {
			t.Fatalf("插件库 id 重复: %s", entry.ID)
		}
		seen[entry.ID] = true

		if entry.Dispatchable() && entry.Format != FormatClaude && entry.Format != FormatCodex {
			t.Fatalf("%s 登记了未知解析格式 %q", entry.ID, entry.Format)
		}
		if entry.AutoInstallable() && entry.InstallCommand() == "" {
			t.Fatalf("%s 标记可自动安装却没有安装命令", entry.ID)
		}
		if entry.Dispatchable() && entry.AuthHint == "" {
			t.Fatalf("%s 能接单但没有登录指引", entry.ID)
		}
	}

	// 产品默认 CLI 必须在且可自动安装：全新机器的第一体验靠它。
	entry, ok := CatalogEntryByID(CodeBuddyID)
	if !ok || !entry.AutoInstallable() {
		t.Fatalf("codebuddy 必须登记且可自动安装: %+v ok=%v", entry, ok)
	}
	if !AutoInstallableID(CodeBuddyID) || AutoInstallableID("gemini") || AutoInstallableID("notepad") {
		t.Fatal("AutoInstallableID 只认登记了 npm 来源且能接单的条目")
	}
}

// TestCatalogCoversDispatchableFormats 探测表与解析器要对得上：
// claude/codex 两个方言各至少有一个插件库条目，否则探测出来的能力没人会解析。
func TestCatalogCoversDispatchableFormats(t *testing.T) {
	formats := map[string]bool{}
	for _, entry := range Catalog() {
		if entry.Dispatchable() {
			formats[entry.Format] = true
		}
	}
	if !formats[FormatClaude] || !formats[FormatCodex] {
		t.Fatalf("插件库要覆盖两个已实现的解析格式: %v", formats)
	}
}
