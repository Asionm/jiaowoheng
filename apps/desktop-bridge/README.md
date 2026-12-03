# 交我衡 · 信风（apps/desktop-bridge）

把这台电脑变成手机上「交我衡」能使的一台设备：手机派活，本机接单，跑本机的编码 Agent
（内置 CodeBuddy，其它 CLI 走 `shell` 适配器），进度逐条写回云端。

一个 Go 二进制。图形界面在同级目录 [apps/desktop-ui](../desktop-ui)（Electron 只负责开窗与页面，
状态、闸门、配置写回、日志读取一律由这个二进制判定），本仓库里不含任何业务前端。
云端只做中继与状态存储，**能不能跑、跑在哪个目录、要不要先确认，
全部由本机的 `config.toml` 和这个命令行（或它给出的界面）决定，云端改不动**。

设计与协议细节见 [docs/12-desktop-bridge.md](../../docs/12-desktop-bridge.md)。

## 构建

```bash
cd apps/desktop-bridge
go build -o bin/bridge ./cmd/bridge        # Windows 下产物是 bin/bridge.exe
go test ./...
```

Go 1.23+，依赖只有 `gorilla/websocket` 与 `BurntSushi/toml`。

## 快速开始

最省事的路子是不碰命令行：装好后打开桌面界面（`npm start` 或安装包），
在引导卡里填**交我衡账号密码**点「连接」就完事——界面走 `POST /api/pair`，信风先用这对凭据
`POST /session` 登录，再以会话身份 `POST /bridge/devices` 拿设备令牌（与 `bridge pair` 同一套落盘），
成功后自己重启引擎。没有配对码要抄。

要用命令行或脚本时（配对码是 CLI/脚本的旁路，手机端界面已不再生成）：

```bash
# 1. 配对码只给脚本用：用已登录的会话调 POST /bridge/pair-codes 生成（8 位，显示成 XXXX-XXXX；
#    10 分钟有效、兑换一次即失效）。桌面界面不需要它——直接填账号密码就行。
bridge pair --code 7F3K-9QZP \
  --server http://127.0.0.1:8000/api/v1 \
  --workspace D:/project/my-repo

# 2. 自检：目录、白名单、云端可达、凭据、待发行列、Agent 探测
bridge doctor

# 3. 常驻接单
bridge run
```

`pair` 成功后设备令牌只打印一次，之后只从 `device.json` 读取，不进日志、不上行。

## 登录之后什么都不用配

登录那一刻的默认值就是「能直接干活」的状态：

| 默认 | 行为 |
| --- | --- |
| 自动批准 | `require_approval = false`：手机指派的任务直接开跑，不停下等你点确认（手机端单次要求确认除外） |
| 默认工作区 | 自动挑一块**非系统盘**（Windows 从 D 盘往后找第一块），落在 `<盘>:\交我衡工作区`，可在界面改 |
| 一个任务一个文件夹 | 任务没带项目目录、或本机没认出时，在默认工作区下建 `tasks/<task_id>/work/` 再开跑，不占 C 盘 |
| 云端地址 | 已内置，用户不接触；只有自建服务器才需要改 |
| Agent | 装好并在 PATH 就能用；**没装时绝不自动装**——bridge 不替用户做安装决定，状态页给「安装」按钮，点不点由用户定（见下） |
| CLI 手动安装 | 状态页对插件库里登记了 npm 来源且能接单的 CLI 提供「安装」按钮（走 `npm install -g <包名>`），只在用户点击后执行；本机 Node.js 低于条目要求时明说版本不够（装了也跑不起来），不会静默失败 |
| 登录 | 安装不代劳登录：状态页给「打开 <CLI> 登录」按钮开一个终端，用户在里面登录一次即可 |

`[[workspaces]]` 白名单只在"想固定在某个真实仓库里跑"时才需要加：手机端明确选中某个已授权目录，任务才直接在那个目录里执行。
手机端的「Agent 默认目录」选项现在**不传 workdir**（空值），落点完全由桌面决定——早先它会把桌面的
`runs` 目录当 workdir 发下来，被白名单直接拒单。桌面收到的 workdir 若恰好等于工作区根本身，
也按"没指定"处理，任务照样进 `tasks/<task_id>/work/`。

界面侧栏底部有**退出登录**（点两次确认）：删 `device.json`、清本机上行队列、重启引擎回到登录页。
云端那台设备记录仍然存在，需要在手机「我的 → 桌面」里吊销，或下次登录覆盖绑定。

任务被本机拒绝（目录没授权、Agent 不可用）时，若账号下没有别的在线设备可改派，
云端会立刻把它落成 `failed` 并带回原因，不会永远停在"排队中"。

## 命令

| 命令 | 作用 |
| --- | --- |
| `pair` | 用配对码绑定这台机器；`--code --server --name --transport --workspace --write-config` |
| `run` | 常驻运行：接单、跑 Agent、把进度写回云端；Ctrl-C 会杀掉正在跑的任务树 |
| `tray` | 常驻运行 + Windows 系统托盘：在线状态、等确认的任务、取消、日志入口在菜单里 |
| `ui` | 常驻运行 + 只监听 `127.0.0.1` 的本机控制口，给桌面界面用；**stdout 首行**是 `{port,token,home,pid}` 握手 JSON，日志走 stderr |
| `status` | 本机配对、生效配置、活跃任务、待发行列长度、Agent 清单 |
| `agents` | 只打印探测结果，包含「为什么选不了 Codex」的原因 |
| `doctor` | 分级自检：`×` 现在必然跑不起来，`!` 能跑但大概率不是你要的 |
| `approve` / `deny` | 桌面确认或拒绝一个等待审批的任务：`bridge approve <task_id> --reason 文本` |
| `unpair` | 删除本机凭据，默认同时清空还没送上去的事件 |
| `config` | 打印生效配置；`--write [--force]` 写出一份可编辑的 `config.toml` |

公共参数：`--home` 数据目录、`--verbose` debug 日志。

## 数据目录

默认 Windows `%APPDATA%\jiawoheng-bridge`，其余系统 `$XDG_CONFIG_HOME` 或 `~/.config` 下同名目录；
`--home` 或环境变量 `JIAWOHENG_BRIDGE_HOME` 可覆盖（测试与多实例靠它隔离）。

```
config.toml            本机配置（不含任何凭据）
device.json            设备令牌，0600
state.json             每个任务的 seq 游标 + 本机活跃任务
outbox/events.jsonl    待上行帧，云端确认后按水位截断
logs/bridge.log        落盘前已过一遍脱敏
runs/<task_id>/        raw.log（子进程原始输出）、APPROVED|DENIED 哨兵、兜底 work/
```

`runs/` 与 `logs/` 都是本机排障用的缓冲，**不上云**；云端要的是事件摘要。
任务默认执行目录不再放在这里：默认工作区（`workspace_root`，默认非系统盘）下的
`tasks/<task_id>/work/` 才是落点，`runs/<id>/work/` 只在工作区根不可用时兜底。

## 配置

`bridge config --write` 给出的起点即全部可配项：

```toml
server_url       = "http://127.0.0.1:8000/api/v1"   # 也支持只写主机名，自动补 /api/v1
transport        = "websocket"                        # 受限网络退成 "http"（长轮询）
device_name      = "office-pc"
max_parallel     = 2                                  # 超过就本地排队，上限 64 条
timeout_minutes  = 30
require_approval = false                              # 默认关：手机指派即执行；shell 适配器自带默认 true
workspace_root   = "D:/交我衡工作区"                  # 无目录任务的落点：tasks/<task_id>/work/；默认挑非系统盘
agent_paths      = ["D:/tools/bin"]                  # PATH 之外的探测目录，只 Stat 不读内容

[[workspaces]]
  path = "D:/project/my-repo"
  label = "主仓库"
  writable = true

[agents.codex]
  binary = "codex"          # 绝对路径也行
  args   = ["exec", "--json"]          # 一旦配置就完全替代方言默认参数
  env    = ["CODEX_HOME=D:/codex"]
  prompt_mode = "stdin"     # stdin / arg / template
  file_pattern = '^(M|A|D)\s+(.+)$'   # shell 适配器用它把输出行翻成 file_change
  default_workdir = "D:/project/my-repo"
  enabled = true
  require_approval = true
```

`[agents.claude|codex|codebuddy|qoder]` 覆盖内置适配器，`[agents.shell]` 才是自定义命令入口
（不配这段就没有 shell）。`env` 只追加到子进程环境，这份环境永不上报。

**Agent 插件库（catalog.go）**：探测、安装与登录指引都登记在一张表里。当前条目：
`codebuddy`（claude 方言，可自动安装）、`claude`（claude 方言，可自动安装）、`codex`
（codex 方言，可自动安装）、`gemini`/`qwen`（还没有输出解析器——能自动检测出来并给
安装/登录指引，但如实标注「暂不能接单」）。新增一类 Agent = 表里加一条 + 有解析器就登记
`Format`。登录永远由用户自己做：各条目的 `AuthHint` 会随快照给到界面，登录按钮按 CLI
名开独立终端（主进程有白名单）。

**安装的边界（2026-11-19 起全部手动）**：启动流程绝不装包——机器上没有的 CLI 就让
它缺席，装不装、装哪个由用户在「状态」页点「安装」按钮决定。按钮只在"PATH 与常见
安装目录里都找不到"、插件库登记了 npm 来源且能接单、`[agents.<id>]` 没写 `binary`、
没被 `enabled = false` 关掉时出现。用户填了自己的路径还找不到，那是路径写错，不是没装
——引擎不会偷偷装一份来掩盖问题。安装走 `npm install -g <登记的包名>`；默认 Node.js
低于 CLI 要求但机器上有更高版本（nvm 装的）时不拦——装完探测会自动用新版 node 启动
CLI，npm 本身用旧 node 跑没有问题。装完自动重新探测，登录仍由用户在「状态」页的
入口里完成。

**Node 运行时兼容回退**（2026-11-19 真机故障驱动）：npm shim 写死同目录的 `node.exe`，默认
Node 太旧时 CLI 启动即退出并在 stderr 报 `CodeBuddy Code requires Node.js v18.20.8 or newer`。
探测识别这个签名后自动做三件事：从 shim 文本解析 CLI 入口 → 扫描 nvm 版本目录
（`NVM_HOME` 与 `%APPDATA%\nvm`，只 Stat 不读内容）找更高版本的 `node.exe` → 用
「新版 node + 入口 + `--version`」探测，能过就以该形态启动 CLI。不改 PATH、不写任何全局
状态，其他依赖旧 node 的项目不受影响；本机没有更高版本时如实拒绝并给出带版本号的原因
（`本机默认 Node.js 太旧：CLI 需要 ≥ v18.20.8（当前 v16.20.2）…`）。CLI 若在运行期才报
版本不够（探测漏网），终态也会是 `runtime_too_old` + 可执行的修法，不再是
「没解析到结构化输出，可能是 CLI 参数形态变了」。

**启动器参数 `prefix_args`**（手动兜底）：npm 装的 CLI 其 `.cmd` shim 写死同目录的 `node.exe`，
那台 Node 版本不够时 `bridge agents` 会如实报「无法执行 --version」。这时把 `binary` 指到够新的
`node.exe`、`prefix_args` 指到包里的 JS 入口即可——方言默认参数（`-p --output-format stream-json --verbose`）
仍由适配器给出，版本探测也会用「启动器 + 入口 + `--version`」报出 CLI 自己的版本号：

```toml
[agents.codebuddy]
  binary = "C:/Users/you/AppData/Roaming/nvm/v22.12.0/node.exe"
  prefix_args = ["C:/Program Files/nodejs/node_modules/@tencent-ai/codebuddy-code/bin/codebuddy"]
  enabled = true
```

`args` 保持原语义：一旦写上就**完全替代**方言默认参数（`prefix_args` 照样拼在最前）。

## 本地闸门

任务进入执行前要全部通过，任一不过就在本机拒绝或排队：

1. **Agent 可用**：`bridge agents` 里可用才接单，不可用回 `task.rejected(agent_unavailable)`。
2. **目录白名单**：先解析符号链接再比前缀，不在 `[[workspaces]]` 内回 `workdir_not_allowed`；
   白名单为空时任务只能落在 `runs/<task_id>/work`。
3. **审批**：`require_approval`（全局开关、手机指派时选了「执行前要我批准」、或 shell 适配器自身默认）任一为真就先停在 `awaiting_approval`。
   桌面 `bridge approve/deny <task_id> --reason 文本` 与手机端审批按钮写的是同一个哨兵文件，谁在 500ms 轮询读到之前落到盘上算谁；
   读到之前反悔会覆盖（写完新的删掉对面的），读到之后任务已经起跑，再表态无效。
   等审批也吃 `timeout_minutes`：到点没表态就按 `cancelled` + `error_code=approval_timeout` 收尾，不会永远挂着。
4. **并发**：`max_parallel` 满了只在本机 FIFO 排队，队列满 64 条才回 `local_queue_full`。
5. **超时**：`timeout_minutes` 到点杀整棵进程树（Windows 用任务集，POSIX 用进程组），报 `failed` + `error_code=timeout`，
   与用户主动取消的 `cancelled` 分开，手机上不会混成一句话。

## 通信与可靠性

- 帧信封 `{v,type,id,ts,task_id,seq,payload}`，`type` 与云端 `bridge/domain/protocol.py` 一一对应；
  未知 `type` 被丢弃或回 `unknown_type`，旧信风连着新云端不会崩。
- WebSocket 主绑定：子协议 `bridge-v1`，令牌放在 `Sec-WebSocket-Protocol` 的 `bearer.<token>`，
  不进 URL；HTTP 长轮询回退用 `Authorization: Bearer`。
- 上行帧先落 `outbox/events.jsonl` 再发送，云端 `result` 帧回水位后截断已确认部分——
  断线重连不重复也不丢。队头持续失败时丢弃该帧并本机记日志，不让一帧把整条队列堵死。
- 下行帧按 `id` 去重 24 小时，云端每次会话轮询重新推导同样的帧，重复下发是安全的。
- 设备被吊销 → 删除本地凭据并退出，提示重新配对。

## 隐私边界

只有摘要级事件上行：`message / reasoning_summary / tool_call / tool_output / file_change /
usage / artifact / error / log`。环境变量、CLI 登录态、仓库正文、`raw.log` 都不出这台机器。
日志与事件正文写盘或发送前过 `internal/redact`：设备令牌、`sk-` 之类厂商密钥、
`api_key=`/`Bearer xxx` 形式的凭据、本机家目录路径一律掩掉。
单条事件正文 4000 字符截断，单帧 32KB，单批 200 帧，单任务超过 5000 条事件后改发聚合。

## 测试

```bash
go test ./...
```

`internal/agent` 用「测试二进制自己冒充外部 CLI」（`TestHelperProcess` + `HELPER_ROLE`）
覆盖起进程、逐行读输出、字节上限、取消、环境追加与两种 JSON 方言，
不依赖任何真实 Agent，也不消耗任何配额。

## 尚未做到（别当成已交付）

- **真实 CLI 只冒烟了 CodeBuddy**：2026-11-18 用 CodeBuddy Code 2.178.1（claude 方言）跑通全链路——
  云端指派 → 本机执行 → `reasoning_summary/message/usage` 事件回流 → `succeeded` + `claude://<session_id>`。
  `claude`/`codex` 的参数形态按公开文档实现，解析不出的输出降级成 `log` 并如实报 `stream_unparsed`，
  不会假装成功。首次接其它 CLI 请先跑一个明确的小任务并盯 `raw.log`。
- **内置 Agent 只有 CodeBuddy**（2026-11-19 起探测表只留 `codebuddy`，`mock` 已从产品里移除，
  链路验收改用测试专用的假适配器 `internal/agent/mockagent`）。`claude`/`codex`/`qoder` 的探测项
  一并撤掉：要接其它 CLI，当前只有 `shell` 适配器（config.toml 里配 `[agents.shell]` 的命令与
  `prompt_mode`），或改 `internal/agent/detect.go` 的探测表。
- **续会话未实现**：能力清单只报 `stream` 与 `cancel`；`resume`、运行中 `append_input`
  要等各 CLI 参数对通过再打开。
- 真实 Agent 的 diff 产物依赖其自身输出。
- 桌面界面（`apps/desktop-ui`）已提供带统一品牌图标的单 EXE，开机自启尚未实现；关掉窗口不等于退出引擎，
  要停引擎得用界面里的「重启连通引擎」或直接结束进程。

## Windows 下载发行包

网页下载改为单个 `jiawoheng-bridge-windows.exe`，包含 Electron 图形界面与本 Go 引擎。根脚本 package_bridge.py 每次构建时从 PUBLIC_ORIGIN（环境变量或根 .env）/ --server-url 写入 config.DefaultServerURL，不再把开发用 127.0.0.1:8000 作为发行默认。地址规范化为部署 Web 来源的 /api/v1。用户无需填写服务器；已有本机配置与绑定仍优先，不因更新包静默换服。图标由 scripts/make_brand_assets.py 与 Android/Web 共用品牌几何。
