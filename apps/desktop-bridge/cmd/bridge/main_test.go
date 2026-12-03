package main

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"jiawoheng/desktop-bridge/internal/config"
)

// TestSubcommandFlagsParseBeforeUse 守住一次真实事故：公共 flag 先 Parse、
// 子命令自己的 flag 后注册，结果 bridge pair --code 直接报"flag provided but not defined"。
// 判据不联网也不碰磁盘：给出「自己的 flag + 一个不存在的 flag」，
// 解析顺序错了就会先骂自己的 flag，而不是最后那个。
func TestSubcommandFlagsParseBeforeUse(t *testing.T) {
	t.Setenv(config.EnvHome, t.TempDir())
	cases := []struct {
		name string
		run  func([]string) error
		own  []string
		// first 是自己的第一个 flag；顺序错了它就先被报成未定义。
		first string
	}{
		{name: "pair", run: func(a []string) error { return cmdPair(context.Background(), a) },
			own: []string{"--code=ABC", "--server=http://127.0.0.1:1", "--name=n", "--transport=http",
				"--workspace=.", "--write-config=false"}, first: "code"},
		{name: "config", run: cmdConfig, own: []string{"--write", "--force"}, first: "write"},
		{name: "approve", run: func(a []string) error { return cmdDecide(a, true) },
			own: []string{"--reason=可以"}, first: "reason"},
		{name: "deny", run: func(a []string) error { return cmdDecide(a, false) },
			own: []string{"--reason=不行"}, first: "reason"},
		{name: "unpair", run: cmdUnpair, own: []string{"--clear-outbox=false"}, first: "clear-outbox"},
	}
	for _, item := range cases {
		args := append(append([]string{}, item.own...), "--definitely-not-a-flag")
		err := item.run(args)
		if err == nil {
			t.Fatalf("%s 该拒绝未知 flag", item.name)
		}
		if strings.Contains(err.Error(), "flag provided but not defined: -"+item.first) {
			t.Fatalf("%s 自己的 flag 没注册就解析了: %v", item.name, err)
		}
		if !strings.Contains(err.Error(), "definitely-not-a-flag") {
			t.Fatalf("%s 该报未知 flag 而不是别的: %v", item.name, err)
		}
		if !strings.Contains(err.Error(), item.name) {
			t.Fatalf("%s 的报错要带上命令名: %v", item.name, err)
		}
	}
}

// TestMissingCodeFailsBeforeAnyIO 是配对最常见的手误：没给 --code 要当场说清，
// 不能先去建目录、探测 Agent、再连云端。
func TestMissingCodeFailsBeforeAnyIO(t *testing.T) {
	t.Setenv(config.EnvHome, t.TempDir())
	err := cmdPair(context.Background(), nil)
	if err == nil || !strings.Contains(err.Error(), "--code") {
		t.Fatalf("缺 --code 要立刻报错: %v", err)
	}
	if errors.Is(err, errUsage) {
		t.Fatal("缺参数不是看帮助")
	}
}

// TestOrderFlagsKeepsValuesWithTheirOptions 守的是 "--reason 文本" 这种空格写法：
// 值必须跟着自己的选项，位置参数不能被当成某个布尔开关的值吃掉。
func TestOrderFlagsKeepsValuesWithTheirOptions(t *testing.T) {
	fs := newFlagSet("pair")
	var workspaces stringList
	fs.Var(&workspaces, "workspace", "允许 Agent 读写的目录，可重复给")

	args := []string{"some-task", "--workspace", `D:\code\a`, "--workspace=E:/code/b", "--verbose"}
	if err := fs.Parse(orderFlags(fs, args)); err != nil {
		t.Fatalf("重排后仍解析失败: %v", err)
	}
	if fs.NArg() != 1 || fs.Arg(0) != "some-task" {
		t.Fatalf("位置参数只剩任务号，实际 %v", fs.Args())
	}
	if len(workspaces) != 2 || workspaces[0] != `D:\code\a` || workspaces[1] != `E:/code/b` {
		t.Fatalf("重复的 --workspace 要跟对值，实际 %v", workspaces)
	}
	if !flagVerbose(fs) {
		t.Fatal("布尔开关不该吞掉后面的位置参数")
	}
	if flagHome(fs) != "" {
		t.Fatal("没给的 home 保持为空")
	}

	unknown := newFlagSet("deny")
	err := unknown.Parse(orderFlags(unknown, []string{"some-task", "--definitely-not-a-flag"}))
	if err == nil || !strings.Contains(err.Error(), "definitely-not-a-flag") {
		t.Fatalf("未知选项要按名字报错，实际 %v", err)
	}
}

// TestOptionsAfterTaskID 是真机联调踩到的手势：先写任务号、再写 --reason。
// flag 包在位置参数之后就停止解析，早前只会甩出用法，用户看不出自己错在哪。
func TestOptionsAfterTaskID(t *testing.T) {
	home := t.TempDir()
	t.Setenv(config.EnvHome, home)
	taskID := "11111111-1111-4111-8111-111111111111"

	if err := cmdDecide([]string{taskID, "--reason", "先不动这个仓库"}, false); err != nil {
		t.Fatalf("写在任务号后面的 --reason 也要生效: %v", err)
	}
	sentinel := filepath.Join(home, "runs", taskID, "DENIED")
	data, err := os.ReadFile(sentinel)
	if err != nil {
		t.Fatalf("拒绝没有落到 %s: %v", sentinel, err)
	}
	if !strings.Contains(string(data), "先不动这个仓库") {
		t.Fatalf("理由要写进信号文件，实际 %q", string(data))
	}
	if err := cmdDecide([]string{"--reason", "改主意了", taskID}, true); err != nil {
		t.Fatalf("选项夹在中间同样要能解析: %v", err)
	}
	if _, err := os.Stat(filepath.Join(home, "runs", taskID, "APPROVED")); err == nil {
		t.Fatal("已经表过态的任务不该被第二次点击改写")
	}
}

// TestWorkspaceWhitelistStopsRepeatingItself 是第二次 pair 的真实手感：
// 同一个目录写两遍，手机端就会出现两条一模一样的可选目录。
func TestWorkspaceWhitelistStopsRepeatingItself(t *testing.T) {
	existing := []config.Workspace{{Path: `C:\Users\me\code\repo`}}
	if !hasWorkspace(existing, `C:/Users/me/code/repo\\`) {
		t.Fatal("分隔符与尾部斜杠不该让同一个目录被当成新目录")
	}
	if hasWorkspace(existing, `C:\Users\me\code\repo-other`) {
		t.Fatal("同名前缀的兄弟目录是另一个目录")
	}
	if hasWorkspace(nil, `C:\Users\me\code\repo`) {
		t.Fatal("空白名单里什么都没有")
	}
}

func TestCommonFlagsStayOnEveryCommand(t *testing.T) {
	for _, name := range []string{"status", "config", "doctor", "agents", "run", "pair", "approve", "deny", "unpair"} {
		fs := newFlagSet(name)
		if err := parseFlags(fs, []string{"--home", "x", "--verbose"}); err != nil {
			t.Fatalf("%s 的公共参数不生效: %v", name, err)
		}
		if flagHome(fs) != "x" || !flagVerbose(fs) {
			t.Fatalf("%s 读不回公共参数: %q %v", name, flagHome(fs), flagVerbose(fs))
		}
	}
}

// TestUnknownCommandSuggestsHelp 保证打错命令时给的是可执行的下一步，不是一个用法列表也算失败。
func TestUnknownCommandSuggestsHelp(t *testing.T) {
	err := dispatch(context.Background(), []string{"depar"})
	if err == nil || !strings.Contains(err.Error(), "bridge help") {
		t.Fatalf("未知命令要指路: %v", err)
	}
}
