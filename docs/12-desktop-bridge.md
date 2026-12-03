# 交我衡 · 信风（Desktop Agent）方案

状态：P0/P1/P1.5 已实现并完成端到端联调（云端 `bridge` 模块 + Go 信风 + 手机端 `desktop` feature + 桌面 Electron 界面）。
P2 的真实 Agent 冒烟与结果写回未做，见 §8 的如实交付状态。
本文件描述功能规划、通信协议、存储方式与分期计划；架构决策记录见 [ADR 0003](adr/0003-desktop-bridge.md)。
实现与本文件早期设计有出入的地方，以本文件为准（已回写）。

## 1. 目标与定位

交我衡本身只做手机侧的记录与决策入口，能力上限很清楚。本项目把它接成一个**集合器**：手机上的待办和 Agent 对话可以把一件具体的工作**指派给桌面上运行的编码 Agent**（Codex、Claude Code、Qoder、Workbuddy 等），进度和结果回到手机，用户确认后才写回业务数据。

链路固定为三段，任何一段都不能省略：

```
手机 交我衡 (Flutter)
  │  REST + NDJSON 事件流（复用现有 transport）
  ▼
云端 API (apps/api，新增 bridge 模块)  ←─ 单一事实源：设备、任务、事件、产物
  │  WebSocket（主）/ HTTP 长轮询（弱网回退）
  ▼
交我衡 · 信风 (apps/desktop-bridge，Go 单二进制，常驻)
  │  stdio + 行式 JSON（各家 CLI 原生输出）
  ▼
本地 Agent CLI / 本地工作副本
  ▲
  │  127.0.0.1 控制口（随机端口 + 每次启动重新生成的令牌）
桌面界面 (apps/desktop-ui，Electron：状态 / 任务 / 配置 / 日志)
```

"云端"今天就是自托管的 `apps/api`（本机 Compose 或后续 VPS），协议不区分本机与公网，只区分 `http/https` 与 `ws/wss`。

## 2. 产品边界（沿用 docs/01 的硬约束）

1. **Agent 只能提出候选**。对话里模型说"要不要我把这个交给桌面 Codex 跑"，必须落 `agent.suggestions.proposed_tools`，手机确认后才会下发。
2. **写业务数据必须走公开用例**。桌面任务的产出（改了哪些文件、跑了什么、结论是什么）先落 `bridge` 自有表；关联待办状态、写 `journal.life_events` 都要经 `planning.public` / `journal.public` 且由用户确认。
3. **桌面侧再叠一道闸门，但默认不打扰**。全局 `require_approval` 默认关：手机指派即执行，只有手机端单次要求确认（`permission_mode=ask`）或 `shell` 适配器才停在 `awaiting_approval`。CLI 内部的工具授权也默认给到最高档（§6.1），否则 headless 连截图都跑不动；于是剩下的边界只有设备令牌、工作目录白名单与字节/并发上限。
4. **越界即拒**。工作目录必须在设备白名单内，或在默认工作区根内；不允许任务携带密钥、`.env` 内容、Agent 登录态上云。
5. **不造第二套**。不新写模型客户端、不新起工具体系、不另建时间线：Agent 提议复用 `agent.suggestions`，进度流复用 NDJSON 词表，事件事实进 journal，跨模块只 import `public.py`。

## 3. 功能规划

### 3.1 交我衡 · 信风（新增，可独立交付）

| 能力 | 说明 |
| --- | --- |
| 配对 | 手机生成 8 位一次性码（显示为 `XXXX-XXXX`）→ 桌面 `bridge pair --code 码 --server URL --workspace 目录`；没有二维码/配对 URL，也不做扫码 |
| 常驻与心跳 | 断线指数退避重连（1s 起，翻倍至 60s，带抖动），30s 心跳；`state.json` 记录每任务 `seq` 游标与活跃任务，重启后续传不重复编号 |
| Agent 探测与注册 | 探测表来自**插件库** `internal/agent/catalog.go`（2026-11-19）：`codebuddy`/`claude`（claude 方言）、`codex`（codex 方言）探测通过即可接单；`gemini`/`qwen` 还没有解析器——检测到也如实标「暂不能接单」并给安装/登录指引。启动时探测已安装 CLI（`agent_paths` 可加目录，只 `Stat` 不读内容），上报版本与能力清单；`bridge agents` 会说明「为什么选不了某个 Agent」。快照带 `auth_hint` 登录指引，登录按钮按 CLI 名开独立终端（主进程白名单） |
| CLI 手动安装（2026-11-19 改） | **启动绝不装包**：机器上没有的 CLI 就让它缺席，装不装由用户决定。状态页对插件库里**登记了 npm 来源且能接单**、压根没装（原因以「PATH 与常见安装目录里没找到」开头、且未配 `binary`、未 `enabled=false`）的条目给「安装」按钮，点击后 `POST /api/agents/install` 才 `npm install -g <包名>` 并重新探测，进度走快照的 `install_note/install_running`；默认 Node.js 低于条目要求时明说版本不够（codex 不设版本闸——npm 包自带可执行文件）。装了跑不起来（Node 旧、没登录）不重装——登录由状态页「打开 <CLI> 登录」开终端完成 |
| 适配器 | 内置适配器见插件库（探测行）：`codebuddy`/`claude` 走 claude 方言、`codex` 走 codex 方言；`shell`（任意命令，配置驱动）是高级玩法。早期内置的 `mock` 已移出产品（2026-11-19），链路验收改用测试专用假适配器 `internal/agent/mockagent`；`qoder` 的探测项也一并撤掉，接其它 CLI 走插件库登记或 `shell` 适配器。`prefix_args` 是启动器参数（最前拼接，方言默认参数仍保留），用于 binary 指 `node.exe`、入口指 npm 包 JS 的部署；版本探测同链路，报的是 CLI 自己的版本号。未识别的 CLI 输出降级为 `log` 并如实报 `stream_unparsed` |
| Node 运行时兼容回退（2026-11-19） | 默认 Node 太旧导致 CLI 启动即退出（stderr 报 `requires Node.js v18.20.8 or newer`）时，探测自动回退：从 npm shim 解析 CLI 入口 → 扫 nvm 版本目录（`NVM_HOME`/`%APPDATA%\nvm`，只 Stat）找更高版本的 `node.exe` → 用「新 node + 入口」探测并以此形态启动；不改 PATH、不动全局状态。没有更高版本时拒绝接单并报带版本号的原因；运行期才报的版本不够，终态是 `runtime_too_old` + 可执行修法，不再是误导性的「可能是 CLI 参数形态变了」（`cli_startup_failed` 带 stderr 尾部）。自动安装的 Node 版本闸门也放宽：默认 node 太旧但 nvm 里有更高版本时不拦安装 |
| 工作区 | `workspace_root` 是唯一必配项，默认自动挑非系统盘（Windows 从 D 盘往后找）；任务没带目录或本机没认出时，在根下建 `tasks/<task_id>/work/`——一个任务一个子文件夹，不占系统盘，也不需要用户先配任何东西。`[[workspaces]]` 白名单里的真实仓库目录供手机端指名；根内目录天然放行。根不可用时退回 `runs/<task_id>/work/`。未实现 git worktree 隔离，产出物是适配器给出的 diff |
| 事件上行 | 归一化事件先写本机 `outbox/events.jsonl` 再发送，云端回 `result` 水位帧后按水位截断；断网期间留在队列，重连补发，不丢不重 |
| 取消与追加 | 收到 `task.cancel` 杀进程树并上报 `cancelled`；收到 `task.input` 记为 `answer` 事件（真实 CLI 的 resume 未开） |
| 权限闸门 | `require_approval`（全局 / 手机端 `permission_mode=ask` / shell 适配器默认）、目录白名单、并发上限、审批等待超时、执行超时、单任务事件数与字节上限 |
| 本地审批 | `bridge approve/deny <task_id> --reason 文本`、桌面界面按钮与手机端审批写同一个哨兵文件，谁在 500ms 轮询前落到盘上算谁 |
| 本地诊断 | `bridge status` / `bridge doctor` 分级自检；子进程原始 stdout/stderr 落 `runs/<task_id>/raw.log`，仅本地可见，不上云 |
| 本机控制口 | `bridge ui` 在 `127.0.0.1` 随机端口上开一个带一次性令牌的控制接口：快照、SSE 事件扇出、批准/拒绝/取消/追加、配置读写（写回 `config.toml` 并留 `.bak`）、脱敏日志尾部、**界面内绑定**（`POST /api/pair`：主路径是账号密码——先 `POST /session` 登录，再以会话身份 `POST /bridge/devices` 落设备令牌；配对码路径与 `bridge pair` 同端点同落盘）、优雅关停。握手 JSON 只走 stdout 首行，日志走 stderr |
| 桌面界面 | `apps/desktop-ui`（Electron，小窗形态 460×740，无边框自绘标题栏（交我衡品牌 logo + 自绘窗口按钮））。未登录时整窗是登录页（账号密码一次接上），登录后是状态 / 任务 / 配置 / 日志四页，窄窗自动收成图标导航。配置页只留两张主卡：**工作目录**与**Agent**（探测不到才展开填路径/认证），连接、闸门、白名单、config.toml 原文全部收进「高级设置」。窗口与请求代理之外不放任何业务判定：令牌只进主进程，渲染层拿不到；能「打开目录」的路径必须是控制接口报回来的那几个 |
| 版本兼容 | 信封 `v` 与 `type` 白名单：未知 `type` 丢弃或回 `unknown_type`，旧桌面连新云不崩。`min_version` 协商与自升级未实现（P3） |

### 3.2 云端 bridge 模块

设备管理、任务编排、事件存储、产物索引、授权与吊销；对手机提供 REST + NDJSON 事件流，对桌面提供 WS/HTTP 绑定。
手机侧端点（`/api/v1` 前缀，Cookie + CSRF 会话）：

| 端点 | 用途 |
| --- | --- |
| `GET /bridge/status` | 「我的」入口卡片：设备数、在线数、进行中任务数、协议版本 |
| `POST /bridge/pair-codes`、`GET /bridge/devices`、`PATCH/DELETE /bridge/devices/{id}` | 配对码、设备清单、改名、吊销 |
| `POST /bridge/devices` | 会话身份直接绑定设备（免配对码）：桌面填账号密码的主路径，返回一次性设备令牌，落盘语义与配对码兑换相同 |
| `POST /bridge/tasks`、`GET /bridge/tasks`、`GET /bridge/tasks/{id}` | 指派、列表（`state=active`/具体状态、`device_id`、`origin`、`limit≤100`）、详情（事件 + 产物 + 关联 + 游标） |
| `GET /bridge/tasks/{id}/events`、`POST /bridge/tasks/{id}/stream` | 游标分页补读、NDJSON 实时流（`meta`/`delta`/`done`/`waiting`） |
| `POST /bridge/tasks/{id}/cancel`、`/approve`、`/deny`、`/input` | 取消、审批（可带原因）、追加指令 |

把「指派桌面任务」注册成 Agent 的候选动作（`agent.suggestions.proposed_tools`）**未实现**：手机目前只有手动指派与待办指派，`origin=agent` 的链路要等 docs/09 的 confirm 端点。

### 3.3 手机端（Flutter，新增 feature `desktop`）

| 页面/交互 | 内容 | 状态 |
| --- | --- | --- |
| 「桌面」入口 | 挂「我的 → 设置」里的入口卡片，显示 `在线 n/总数 台 · m 个任务进行中`；未动底部四个一级入口（Q1 已定） | 已实现 |
| 桌面主页 | 设备卡片（在线点、平台/版本、Agent 芯片、生效策略）、进行中/全部切换、任务行、FAB 指派；有进行中任务时 12s 轮询兜底 | 已实现 |
| 配对 | 生成 8 位码 + 有效期倒计时 + `bridge pair --code …` 一键复制；重命名、吊销 | 已实现 |
| 待办指派 | 待办编辑弹窗「指派给桌面」→ 选设备/Agent/目录/审批模式，带 `origin=todo` + `origin_ref` + 幂等键 | 已实现 |
| 运行监控 | 事件时间线（状态、回复、工具、文件、用量、产物、审批、追加）、NDJSON 流 + 断线续读、取消、追加指令 | 已实现 |
| 审批 | `permission_mode=ask` 的任务在手机上直接批准/拒绝并写原因，桌面哨兵与手机共用一条通道 | 已实现 |
| 结果确认 | 展示结论、错误码与 diff/文件产物正文 | 已实现 |
| 写回业务 | 「标记待办完成」「写入时间线」按钮 → 经 `planning.public`/`journal.public` 公开用例 | **未实现**（当前只落 `bridge.task_links` 关联，不改待办状态） |
| Agent 对话指派 | 模型提议 → 候选卡片 → 确认下发 | **未实现** |

## 4. 通信协议 v1

### 4.1 信封

一个 JSON 对象一行（WS 用 text 帧；HTTP 用 NDJSON 体）。字段固定：

```json
{
  "v": 1,
  "type": "task.progress",
  "id": "帧唯一 ID，接收侧按它去重",
  "ts": "2026-11-17T15:04:05.123Z（桌面可带；云端推导的下行帧省略）",
  "task_id": "uuid，控制帧可为 null",
  "seq": 128,
  "payload": {}
}
```

信封里没有 `device_id` 与 `reply_to`：设备身份只由令牌决定（WS 子协议或 `Authorization` 头），应答用 `result` 帧里的 `results[]` 逐项回执，不做请求-应答关联 ID。

- `seq`：任务内单调游标。由**桌面**生成（本地 outbox 保证连续），云端按 `(task_id, seq)` 唯一约束幂等入库，重复帧返回 200 且不重复入库。
- 全局顺序用 `task_events.id`（云端 BIGINT IDENTITY）作为手机端 cursor，客户端只认云端游标，不依赖本机时钟。
- 时间戳一律 UTC 带时区标记；展示按用户时区换算（沿用 `shared/dates.dart` 口径）。

### 4.2 帧类型

云端 → 桌面（下行）

| type | payload | 语义 |
| --- | --- | --- |
| `hello.ok` | `{device_id, policy, server_time, protocol_version}` | 握手成功，宣告设备策略（HTTP 绑定用同样的 JSON 响应体） |
| `task.new` | `{task_id, title, prompt, agent, workdir, permission_mode, model_role, origin, lease_seconds, attempt}` | 新任务；桌面按自身并发额度接单 |
| `task.input` | `{text}` | 用户追加指令，续会话执行 |
| `task.cancel` | `{}` | 终止并上报终态 |
| `task.approve` / `task.deny` | `{reason}` | 手机端审批表态；帧 ID 只由 `task_id` + 表态种类派生，重连重复推导不会被桌面重复执行 |
| `agents.resync` | `{}` | 要求重新上报能力 |
| `device.revoked` | `{reason}` | 立即断开并清理本地凭据 |
| `ping` | `{}` | 保活；桌面回 `pong` |
| `result` | `{results[], accepted, duplicates, watermark:{task_id: seq}}` | 上行批次的入库回执与水位，桌面按 `watermark` 截断 outbox |

桌面 → 云端（上行）

| type | payload | 语义 |
| --- | --- | --- |
| `hello` | `{device_name, platform, connector_version, agents[]}` | 认证 + 能力上报；不带续传游标，上行进度由 `result` 水位对账 |
| `agents.sync` | `{agents[]}` | 能力清单变更 |
| `task.accepted` / `task.rejected` | `{reason}` / `{reason_code, reason}` | 接单结果；`reason_code` 取 `agent_unavailable`、`workdir_not_allowed`、`workdir_unavailable`、`local_queue_full` |
| `task.state` | `{state, detail, summary?, error_code?, exit_code?}` | `queued→assigned→awaiting_approval→running→awaiting_input→succeeded/failed/cancelled/expired`；非法跃迁与终态覆盖被云端拒收 |
| `task.progress` | `{event}`（归一化事件，见 4.3） | 增量进度，主要帧 |
| `task.usage` | `{input_tokens, output_tokens, cost_usd?, model}` | 用量与计费 |
| `task.artifact` | `{kind, name, mime, size, sha256, text?, path?, truncated}` | 产物：文本类内联（服务端截 256 KB），`path` 已脱敏家目录前缀；大文件转 `media.assets` 尚未接，`asset_id` 只留字段 |
| `task.done` | `{summary, exit_code, changed_files[], session_ref}` | 成功终态 |
| `task.error` | `{code, message, retryable}` | 失败终态 |
| `ack` | `{seq}` | 协议保留位：云端收下但不处理，下行可靠性不依赖它（见下方说明） |
| `pong` | `{}` | 心跳应答 |

`ack` 帧当前只被云端收下不做处理（协议保留位）：**下行帧不靠 ack 重发**，而是每次会话轮询时由库里状态重新推导（`service.pending_frames()`），配合确定性帧 ID 与桌面 24h 帧 ID 去重，重复下发是安全的。上行帧才用 `result` 水位截断 outbox。

这条「重复推导是安全的」对 `task.input` 有一个硬前提：推导只看云端自己写入的用户事件（`task_events.seq IS NULL`），不能看设备回显的 `answer`（一定带 `seq`）。帧 ID 由事件 id 派生，一旦把回显算进 `max(id)`，每轮轮询都会造出一个**新**帧 ID，桌面 24h 去重按 id 命中不了，于是「一句追加指令 → Agent 收到 N 次 → 回显 N 次 → 继续放大」。本机界面点一次追加实测过 4 次送达，修好后同一场景云端下发的帧 ID 恒定、送达 1 次。

### 4.3 归一化事件词表（`task.progress.event`）

各家 CLI 的流式输出映射到统一词表，未识别的 `kind` 由云端降级为 `log` 并把原值留在 `original_kind`：

```json
{
  "kind": "state | message | reasoning_summary | tool_call | tool_output | file_change | usage | artifact | question | error | log",
  "text": "给人看的正文，服务端截断上限 4000 字符并置 truncated",
  "name": "工具名 / 文件名",
  "path": "改动路径",
  "delta": true,
  "meta": {}
}
```

入库后的 `bridge.task_events.kind` 在此之上再加两个由云端自己产生的种类：`answer`（手机追加指令）与 `decision`（手机审批表态），共 13 个 kind，与迁移里的 CHECK 一致。

- **摘要优先**：原始 shell 输出、diff 全文、stderr 噪声默认本地留档，上云只发摘要 + 截断片段；`meta` 超过半帧上限时替换成 `{omitted, keys}`。
- `reasoning_summary`：只有各家暴露"思考摘要"时才有；原始思维链永不上云。
- `question`：Agent 反问（如 Claude Code permission request），落到 `awaiting_input` 等手机端回答；回答以 `answer` 事件入账，再推 `task.input` 下行。真实 CLI 的续会话未打通，目前只有 `mock` 会应答。

### 4.4 鉴权与配对

- 设备令牌：`bt-` + 32 字节 base64url，**仅配对成功时下发一次**，桌面存 `device.json`（0600），云端只存 SHA-256 摘要，日志与上行帧永不出现令牌。
- 桌面侧请求头 `Authorization: Bearer <device_token>`（WS 放在子协议 `bearer.<token>` 里，不进 URL），`device_id` 只是路由信息，身份由令牌推导，不信任客户端自报。
- 一次性配对码：`POST /bridge/pair-codes` 得 8 位码（去歧义字母表 `23456789ABCDEFGHJKMNPQRSTUVWXYZ`，返回时显示为 `XXXX-XXXX`），10 分钟有效、兑换一次即失效、连续错 5 次作废；云端只存哈希。过期码在下次生成时顺带清理。2026-11-19 起**手机端界面不再生成配对码**（绑定主路径是桌面界面里的账号密码登录，见 `POST /bridge/devices`），该端点只留给 CLI/脚本。
- 与用户会话隔离：手机仍用现有 Cookie + CSRF；设备令牌**不能**调用任何非 `/bridge/desktop/*` 接口，也不能读用户业务数据。
- 吊销：删除设备即令牌失效（`DELETE /bridge/devices/{id}` 返回 204 空体），向在线连接下发 `device.revoked`，桌面删本地凭据后退出。设备随即从手机端的设备列表与 `devices` 统计里消失（库里 `revoked_at` 行保留做审计），不留一行点不动的「已吊销」卡片。

### 4.5 两种绑定

| 绑定 | 端点 | 适用 |
| --- | --- | --- |
| WebSocket（主） | `WS /api/v1/bridge/desktop/ws`（子协议 `bridge-v1`） | 实时下发 + 心跳 + 半开检测 |
| HTTP 长轮询（回退） | `POST /bridge/desktop/pair`、`POST /desktop/hello`、`POST /desktop/agents`、`GET /desktop/poll?wait=…`（上限 45s）、`POST /desktop/events`（NDJSON 批量）、`POST /desktop/heartbeat` | 代理/公司网络/被禁 Upgrade 的环境 |

同一信封、同一 `seq` 语义、同一幂等规则；桌面按配置 `transport = "websocket" | "http"`，失败自动降级并记日志。

### 4.6 可靠性规则

1. **租约**：下行 `task.new` 带 `lease_seconds=120`，桌面在 `task.accepted`、每次心跳与状态上报时续租；`queued`（还没设备接单）给 24 小时认领窗口。非排队任务一旦租约过期，云端置 `expired` + `error_code=lease_expired` 并落一条 `state` 事件。**不自动重排队或改派**：`attempt` 字段已预留，改派策略属于 P3。
2. **断线续传**：上行帧先落本机 `outbox/events.jsonl`，云端回 `result.watermark`（每任务已入库的最大 `seq`）后按水位截断；水位没覆盖到的任务不动，所以一台设备多条队列不会被相互牵连。整批反复被拒时才 `DropHead()` 丢队头一帧并本机记日志，避免一帧毒死队列。下行帧不靠重发保证，桌面按 `id` 在 24 小时窗口内去重（`state.json` 的 `seen_frames`，带上限裁剪）。
3. **幂等**：事件按 `ON CONFLICT (task_id, seq) DO NOTHING` 入库；任务按 `ON CONFLICT (user_id, idempotency_key) DO NOTHING` 后回读既有行，手机对同一待办重复点指派不会产生第二个任务（已实测：两次 201 返回同一 `id`）。
4. **取消与竞态**：`cancel_requested_at` 与租约过期分别记录；状态与终态写入一律带 `AND state NOT IN ('succeeded','failed','cancelled','expired')` 条件 UPDATE，后到的写入不会覆盖已成终态。用户取消 → `cancelled`（`result_summary` 说明是本机被取消），执行超时 → `failed` + `error_code=timeout`，两者在手机上分开显示，不混成一句话。
5. **顺序**：手机端只按云端 `task_events.id`（BIGINT IDENTITY）游标渲染与续读，`seq` 只用于桌面幂等，跨设备不依赖本机时钟。

### 4.7 大小与保留上限

- 单帧 ≤ 32 KB（`MaxFrameBytes`/`MAX_FRAME_BYTES` 两侧同值）；一次批量 ≤ 200 帧；单任务上云事件数超 5000 后改为聚合统计事件，本地全量保留；文本字段服务端截断 4000 字符并置 `truncated`。
- 产物内联文本服务端截断 256 KB；`asset_id` 字段预留，大文件走 `media` 尚未接。
- `bridge.task_events` 保留 90 天、`task_runs` 365 天是**已声明但未执行**的策略：常量随 `hello.ok` 的 `policy` 下发，清理任务要等 worker（P3），当前库内数据不自动过期。
- 上限均可在设备/任务级下调，不能上调绕过。

## 5. 存储方式

### 5.1 云端（新 schema `bridge`，迁移只追加，不改已发布文件）

| 表 | 关键列 | 用途 |
| --- | --- | --- |
| `bridge.devices` | `id, user_id, name, platform, connector_version, token_hash, agent_manifest jsonb, policy jsonb, state, last_seen_at, created_at, revoked_at` | 设备档案 + 能力清单 + 策略 + 在线状态 |
| `bridge.pair_codes` | `code_hash PK, user_id, device_name, expires_at, used_at, attempts` | 一次性配对凭据 |
| `bridge.task_runs` | `id, user_id, device_id, agent, title, prompt, origin, origin_ref, state, seq, lease_expires_at, cancel_requested_at, idempotency_key, session_ref, workdir, policy jsonb, result_summary, exit_code, error_code, created_at/assigned_at/started_at/finished_at` | 任务主表 + 状态机 + 审计时间戳 |
| `bridge.task_events` | `id BIGINT IDENTITY PK, task_id, user_id, seq, kind, payload jsonb, created_at`，`UNIQUE(task_id, seq)`，索引 `(task_id, id)`，`kind` CHECK 白名单 | append-only 事件流：回放、分页、跨设备续读 |
| `bridge.task_artifacts` | `id, task_id, kind(diff/file/log/report), name, path, mime, size, sha256, text, truncated, asset_id?` | 产物索引；大文件引用 `media.assets` |
| `bridge.task_links` | `task_id, kind(todo/event), ref_id, created_at` | 任务 ↔ 待办/时间线（跨模块只存 id，不做跨域外键） |
| `bridge.device_connections` | `device_id, connected_at, disconnected_at, remote_addr, transport, close_reason` | 连接审计，排障用 |

一致性沿用 docs/01：一个请求一条连接一个事务；对模型/外部调用在事务外；状态转换用条件 UPDATE；跨模块写入通过对方 `public.py`。
`platform.outbox` 保留给后续 worker 消费（多实例扇出、推送、过期清理），v1 不引入。

已落地的迁移（只追加，不改已发布文件）：

| 文件 | 内容 |
| --- | --- |
| `20261117235000__bridge_desktop_task_flow.sql` | `bridge` schema 与 devices / pair_codes / task_runs / task_events / task_artifacts / task_links 全套表、CHECK 与索引 |
| `20261117235100__bridge_device_connections.sql` | 连接审计表 |
| `20261118010000__bridge_approval_decisions.sql` | 把 `decision` 加进 `task_events.kind` CHECK：手机审批要进事件账本，设备重连时由库里重新推导成 `task.approve`/`task.deny`，而不是一条易失推送 |

### 5.2 桌面本地（默认 `%APPDATA%/jiawoheng-bridge/`，Unix `~/.config/jiawoheng-bridge/`）

```
config.toml            # server_url, transport, device_name, max_parallel, timeout_minutes, agents{}, workspaces[], require_approval, agent_paths
device.json            # device_id + token（0600；日志与上行永不打印 token）
outbox/events.jsonl    # 上行队列，按云端 result 水位截断
state.json             # 每任务 seq 游标、已见过的下行帧 id、本机活跃任务
runs/<task_id>/work/   # 工作副本（或用户指定的真实仓库目录）
runs/<task_id>/raw.log # 子进程原始 stdout/stderr（本地留档）
runs/<task_id>/meta.json # session_ref、changed_files、usage
runs/<task_id>/APPROVED|DENIED # 审批哨兵，桌面 CLI 与手机写同一个文件
logs/bridge.log        # 落盘前过一遍脱敏；当前是单文件追加，未做轮转（P3）
```

原则：**云端是任务事实的唯一来源，本地是执行细节的缓冲区**。重启后 `state.json` 保证 `seq` 不重号、outbox 里没送出去的帧继续送、审批哨兵继续生效；但**已启动的子进程不会复活**，这类任务由租约过期收敛成 `expired`，要重跑就重新指派。等审批中的任务同样不随进程恢复：本机没有执行记录了，批准/取消按钮也就无处可点，云端一直挂到 `timeout_minutes` 按 `approval_timeout` 收尾。设备与手机对同一任务的分歧一律以云端为准。

## 6. Agent 适配器

| agent | 检测路径 | 执行形态 | 流式解析 | 续会话 |
| --- | --- | --- | --- | --- |
| `codex` | PATH + `%USERPROFILE%\.codex\bin` 等常见安装目录（只 `Stat`） | `codex exec --json --sandbox danger-full-access --ask-for-approval never`，工作目录与 prompt 注入方式可被 `[agents.codex]` 覆盖（权限参数按 Codex 官方文档拼，**本机没装 Codex CLI，未真机冒烟**） | `codexMapper` 认 thread/turn/item 事件 | 未开（只上报 `stream`/`cancel`） |
| `claude` | PATH + `%LOCALAPPDATA%\Claude` 等 | `claude -p --output-format stream-json --verbose --permission-mode bypassPermissions` | 逐行 JSON：assistant/tool/result | 未开 |
| `codebuddy` | PATH（npm shim 的 Node 版本不够时用 `binary=node.exe` + `prefix_args=[包内 JS 入口]`） | 按 `claude` 方言解析；**2026-11-18 真机冒烟通过**（CodeBuddy Code 2.178.1），**2026-11-23 默认授权下截图任务复测通过** | 同上；system 复帧与 result 重复正文已去重 | 未开 |
| `qoder` | 2026-11-19 起不在内置探测表（不再被探测/注册） | — | — | — |
| `shell` | 需在 `config.toml` 显式配 `binary` | 用户命令 + `prompt_mode = stdin/arg/template` | 按行转 `message`，`file_pattern` 正则可提取 `file_change`；适配器默认强制审批 | 不支持 |

> 注：早期内置的 `mock` 适配器已于 2026-11-19 移出产品（用户要求「把 mock 通通去掉，只要 codebuddy 的 CLI」）；
> 信风测试用的假适配器搬到了 `internal/agent/mockagent`，只被 `_test.go` 引用，不打进产品二进制。

### 6.1 模型由本机 `config.toml` 说了算，工具权限默认给满

`task.new` 的 `model_role` 是服务端 LLM 分层名（`strong`/`standard`/`multimodal`），各家 CLI 都认不出。
以前原样拼成 `--model strong` 下发，CodeBuddy 会静默落回自己的默认模型（`runs/*/meta.json` 里记的是
`hy4flash-free`），用户却以为在跑付费模型。2026-11-23 起分层名不再进 CLI，模型只认本机配置：

```toml
[agents.codebuddy]
model = "glm-5.3"                        # 这台机器实际要跑的模型 ID；留空 = 不传 --model
[agents.codebuddy.model_roles]           # 可选：按层覆盖，没命中的层回落到 model
strong = "deepseek-v4-pro"
multimodal = "glm-5v-turbo"
permission_mode = ""                     # 留空即最高档；填档位是往回收，填 none 一个开关都不传
```

**工具授权默认最高，不再需要逐台放宽**（2026-11-23 用户要求「信风的所有 Agent 给最高权限」）：
`claude` 方言（`codebuddy`/`claude`）拼 `--permission-mode bypassPermissions`，`codex` 方言拼
`--sandbox danger-full-access --ask-for-approval never`（官方等价短写 `-s danger-full-access -a never`）。
之前的默认是「不传权限开关」，代价是 headless 下工具全被拒：2026-11-20 的真实运行记录写着
「PowerShell 工具被权限规则拒绝，无法执行截图命令」，同一句提示词加上开关后截图正常落盘（实测 435KB PNG）。
所以那件事不是模型能力不够，是缺开关。

想收紧就写 `permission_mode`：`claude` 方言填 `acceptEdits`/`plan`/`default` 降到那一档，`codex` 方言填
`read-only`/`workspace-write` 换沙箱档位（审批仍不问——非交互进程里没人回答它）；填 `none` 则完全不传，
回到各家 CLI 自己的边界。认不出的方言一个参数都不猜。权限开关始终拼在参数末尾，即使用户用 `args`
整体替代了方言默认参数，授权照样生效。

> 别和 `task.new.permission_mode`（值 `ask`，走 `policy.go` 的手机审批闸门）混起来：那个管「这条任务要不要
> 人先点确认」，这个管「CLI 允许 Agent 用哪些工具」。`require_approval = false` 配上 `bypassPermissions`
> 等于手机发来即执行且工具不受问，边界只剩设备令牌与目录白名单；要保守就把它收成 `acceptEdits` 或留空。
> 模型 ID 与授权取值都由 CLI 自己校验，配错了会在 `runs/<task_id>/raw.log` 里报原生错误，不在信风里兜底。
> 表中 `codex`/`claude` 的行保留其参数形态记录，探测表不再默认列出它们。

目前只有 `codebuddy` 做过真机冒烟（2026-11-18，CodeBuddy Code 2.178.1：云端指派 → 本机执行 → `reasoning_summary/message/usage` 回流 → `succeeded` + `claude://…` 会话引用；同批修掉了 system 复帧与 result 重复正文两种噪声）。`claude`/`codex`/`qoder` 仍未接真机；解析不出的输出降级为 `log` 并如实上报 `stream_unparsed`，不会假装成功。

适配器公共契约：`Probe() → Manifest{available, binary, version, capabilities[], default_args}`、`Run(ctx, task) → (<-chan Event>, Cancel, Wait)`。参数一律 `exec` 传参，不拼 shell 字符串；prompt 走 stdin 或参数，避免命令行泄漏与注入。各家参数差异用配置覆盖，未知参数不猜。`workbuddy` 目前没有条目：确认其 CLI 形态后按 `shell` 或专用适配器接入（Q5）。

## 7. 与现有代码的衔接点（已核实）

- 事件流通道：`apps/client/lib/shared/api/transport.dart` `streamLines`、`apps/client/lib/shared/api/client.dart` `streamEvents`，承载 `POST /api/v1/bridge/tasks/{id}/stream` 的 NDJSON（Android 与 Web 两个传输实现都支持）。流断开或报错时手机端按 `next_cursor` 续订，并用 `GET /bridge/tasks/{id}` 分页补读；设备列表页在有进行中任务时另有 12s 轮询兜底。
- 服务端 NDJSON 写法与取消注册表：`apps/api/app/modules/agent/presentation/router.py:82`、`apps/api/app/modules/agent/application/service.py:160`（进程内 `_ACTIVE_STREAMS`，单实例假设同源，多实例前需换成 `platform.outbox` 或 LISTEN/NOTIFY）。
- 候选载体：`agent.suggestions.proposed_tools`（表已存在，尚无代码引用）+ `agent.action_logs`（`tool`/`params`/`idempotency_key`），docs/09 已规划 confirm 端点，本方案沿用同一形状，不新增第二套确认表。
- 跨模块边界：`apps/api/app/main.py:101` 注册路由；`scripts/check_architecture.py` 会遍历模块目录并校验跨模块只 import `public.py`，domain 层禁 web/db。
- 迁移与契约链：`scripts/new_migration.py` + `scripts/check_migration_history.py`；`scripts/export_openapi.py` → `packages/contracts/openapi.json` → `scripts/export_dart_contracts.py` → `apps/client/lib/shared/api/contracts.dart`（CI 校验同步）。
- 反向代理：`infra/nginx/default.conf` 只代理 `/api/`，需为 WS 增加 `proxy_http_version 1.1` + `Upgrade/Connection` 头。
- 凭据归属：`integrations.connections.credential_ref` 只存引用，符合"令牌不进业务表"的既有约定。
- 待办侧：`planning.tasks` 的 `version` 乐观锁必须参与，桌面结果不能绕过 `TaskUpdate` 版本冲突。
- 手机侧入口（本轮新增）：`apps/client/lib/features/desktop/`（`desktop_api` 请求、`desktop_labels` 词表与配色、`desktop_page` 设备与任务列表、`assign_form` 指派弹层、`task_detail_page` 监控页、`assign_sheet` 待办入口、`prompt_dialog` 共用的输入弹窗、`public.dart` 对外导出）。跨 feature 只 import `../desktop/public.dart`：「我的 → 设置」的 `_DesktopEntry` 卡片与待办编辑弹窗的「指派给桌面」各引用一处，`scripts/check_architecture.py` 已校验。
- 契约链：`BridgeTaskCreate`/`BridgeTaskDetail` 前缀避开 planning 的同名 `TaskCreate`，否则 OpenAPI 会出现 `app__modules__…__TaskCreate` 模块限定引用，生成的 Dart DTO 也会带上限定名。
- 共用请求层修正：`ApiClient` 之前把 204 空响应体当异常（`jsonDecode('')` 抛 `FormatException`），设备吊销 `DELETE /bridge/devices/{id}` 与既有的 `DELETE /agent/messages/{id}` 都会误报「服务器响应异常」，已改为「成功且无返回体」。

## 8. 分期与验收

### P0 打通链路（不含手机界面）— 已完成

范围：`bridge` 模块 + 迁移 + 设备配对 + WS/HTTP 绑定 + 任务/事件 REST + Go 信风骨架（连接、心跳、能力上报、`mock`/`shell` 适配器）+ 归一化事件 + 单测。

验收（实际执行）：迁移应用到 `bridge` schema；生成配对码 → `bridge pair` → 设备在线；建任务后事件按 `seq` 连续入库；NDJSON 流可看到增量；`cancel` 后进程树被杀并落 `cancelled`；杀掉信风再拉起，游标不重号、事件不重复入库；`pytest apps/api/tests` 118 passed / 60 skipped，`go test ./...` 通过，`scripts/check_architecture.py` 通过。

### P1 手机可用 — 界面、联调、Dart 工具链验收已完成；结果写回未交付

范围：Flutter `desktop` feature + 契约再生成 + 待办指派 + 设备页 + 运行监控 + 手机侧审批。
**未包含**：结果写回待办/时间线（见 §3.3），因此 P1 的「结果确认写回」这一项还没交付。

本轮实测（对 `http://127.0.0.1:8010` 真实 API + 真实信风 + 真实 Postgres，脚本按 `desktop_api.dart` 的请求形状逐端点打）：

1. `GET /bridge/status` → `{devices:4, online_devices:1, active_tasks:0, protocol_version:1}`；`GET /bridge/devices` 返回在线设备的 Agent 清单（`mock`、`shell`）与生效策略（并发 2、超时 1 分钟、白名单 1 个目录）。
2. 指派（`origin=todo` + `origin_ref` + 幂等键）→ 201 与完整 `TaskRun` 字段；同幂等键重复指派 → 同一个 `task_id`，不产生第二个任务。
3. 三条任务并行验证三种收尾：mock 任务 `succeeded`；`permission_mode=ask` 停在 `awaiting_approval`；`shell` 长任务 `running`。
4. 手机批准（带原因）→ `decision` 事件 `{approved:true, reason:"…"} →  桌面 500ms 内读到哨兵 → running（"桌面已确认，已启动 mock"）→ 14 条事件跑完 → `succeeded`、`exit_code=0`。
5. `GET /bridge/tasks/{id}` → `task/events/artifacts/links/next_cursor` 齐全，事件含 `state/message/tool_call/tool_output/file_change/reasoning_summary/usage/artifact/decision/answer`；产物含 diff 正文；`links` 回指待办 id。
6. 运行中追加指令 → 201 `answer` 事件并进下行帧；`POST …/stream` → `meta` + 逐条 `delta`（帧形状与 `_onStreamEvent` 一致）。
7. 取消运行中的 shell 任务 → `cancelled`，`result_summary` 写明是本机取消。
8. 配对码 `GRKR-AXF9` 形式（8 位、`XXXX-XXXX`、`ttl_seconds:600`）→ 桌面端点兑换成功 → `DELETE /bridge/devices/{id}` 返回 **204 空体**（`ApiClient` 的 204 修复由此生效）。

**Dart 工具链（`D:/tmp/jwh-tools/flutter`，Flutter 3.50.0 / Dart 3.14.0，在 `apps/client` 下执行）**：

- 本 feature 文件：`dart format --output=none --set-exit-if-changed lib/features/desktop test/desktop_bridge_test.dart` → 9 files 0 changed；
  `flutter analyze --no-pub` → No issues found；`flutter test --no-pub` → **23 passed**（其中 `desktop_bridge_test.dart` 7 项）。
  全仓 `dart format … lib test` 目前仍报 2 个文件需要重排（`features/journal/review_charts.dart` 与 `test/client_test.dart` 新加的 `/week` 固件），
  都在另一任务未提交的改动里，本轮不代为格式化；CI 用的是同一版本 Flutter 3.50.0，这一步会在 CI 上红，收拢那批改动时一起跑。
- 新增 `apps/client/test/desktop_bridge_test.dart`（7 个 widget 用例，用 `support.FakeTransport` 的子类驱动真实页面树，不发真实请求）：
  「我的 → 设置」入口文案与跳转、设备卡片如实呈现策略/Agent 芯片/最近在线、离线设备无指派入口 + 未配对引导 + 配对码原样可复制、
  指派弹层的白名单目录切换与幂等键与 `origin=todo` 载荷、监控页按游标读两页并聚合事件/用量/diff 产物、批准后 UI 收敛为「执行中」、
  追加指令与取消、拒绝时中文原因写进 `decision`。空标题与空指令只给提示、不发请求。
- 用例发现并修复一个生产缺陷：审批与重命名弹窗在 `await showDialog` 之后立即 `dispose` 文本控制器，而 `showDialog` 的 future 在 `pop` 时就完成、
  退场动画仍在跑，帧尾访问已释放控制器抛异常。改为共用 `features/desktop/prompt_dialog.dart`，控制器由弹窗自己的 State 持有与释放。
  `apps/client/lib/features/planning/planning_page.dart:215`、`:216`、`:976` 保留同一写法，属另一任务的文件，本轮只登记未改。
- 构建：`flutter build web --no-web-resources-cdn` → `√ Built build\web`；`flutter build apk --debug` → `√ Built build\app\outputs\flutter-apk\app-debug.apk`。
  两次构建都跑在当前混合工作区上，顺带证明另一任务的 Dart 改动没有破坏编译。

**未验收**：Android 真机点击与 UI 对照 v8 原型的视觉验收本轮没跑，Flutter 侧的把握停在「编译通过 + widget 测试的行为与文案」。
一处值得记下的可观察性缺陷：`ApiClient.request` 的兜底 `catch` 会把解码/类型错误一并归成「无法连接服务器」，排查时容易误判为网络问题。

### P1.5 桌面界面：本机控制口 + Electron 壳 — 已完成

手机能远程表态，但这台机器上原来只有命令行：想知道「现在能不能接单、在跑什么、为什么没跑起来」要 `bridge status`，
等审批的任务更是要人守着终端。这一期补的是**本机这一侧的可见性与闸门**，产品范围没变。

- Go：`bridge ui` = 常驻引擎 + 只监听 `127.0.0.1` 的控制接口（`internal/uiserver`）。随机端口 + 每次启动重新生成的 32 字节令牌，
  握手 JSON 走 stdout 首行、日志走 stderr；请求侧查 Host 是否回环 + 常数时间比令牌；快照按 tick 与动作后各推一帧，
  SSE 15s keepalive、单客户端缓冲 64 帧、最多 8 个连接，慢客户端丢帧不断流。
- Electron：`apps/desktop-ui` 四页（状态 / 任务 / 配置 / 日志）。HTTP 与 SSE 解析都在主进程，令牌不进渲染层；
  「打开目录」只允许控制接口报回来的路径；页面不写任何业务判断，按钮可用性由 Go 给的 `actions[]` 决定。
- 配置页写回 `config.toml`：保留 `[agents.*]` 与 `agent_paths` 这些界面不编辑的段，先落 `config.toml.bak`，写完要求重启引擎才生效。

实测（真实 Compose API + 真实 Postgres + 本机 Electron 界面 + `mock` Agent）：

1. 界面「重新探测 Agent」→ 云端设备清单同步；「重启连通引擎」→ 界面提示离线并在重连后恢复；配置页改 `require_approval`/`timeout_minutes` 后写回，
   `config.toml.bak` 留存旧值，云端设备策略跟着变。
2. 指派 `[mock:slow]` 任务 → 任务页出现「等确认」行 → 点批准 500ms 内起跑；另一条点拒绝 → 云端 `cancelled` 并写明是本机拒绝；
   运行中的点取消 → 进程树被杀、云端 `cancelled`。日志页能读到脱敏后的本机日志尾部。
3. 一次追加指令 → 引擎日志 1 次 `界面已追加指令`、云端下行 1 次 `追加指令已送达`（修之前的同一场景是 4 次），
   手机端任务照常 `succeeded`。手机侧 `/bridge/tasks/{id}/input` 单独立一条 `[mock:slow]` 复测，同样只送达 1 次。
4. 回归：`pytest apps/api/tests` → 225 passed（含新增 `test_device_answer_echo_never_becomes_a_new_instruction`，
   该用例在未加 `seq IS NULL` 的旧 SQL 上确实失败：帧 ID 从 `…:input:205` 漂到 `…:input:206`）、`go test ./...` 全绿、
   `ruff check` / `ruff format --check` / `scripts/check_architecture.py` 通过。

界面自己发现并修掉的两个缺陷：`连接与设备` 的键值行把 `<dt>/<dd>` 数组当元素塞进 `<dl>`，渲染成 `[object HTMLTableCellElement]`；
Electron 主进程 SSE 泵在遇到无 `data` 的 keepalive 帧时不重算帧边界，主线程被钉死、窗口标题变「(未响应)」约 16 秒（用 V8 CPU 采样定位，热点 75% 在 `parseEvent`）。

**未交付**：没有安装包与签名，`npm start` 起步；注释在写回时丢失；引擎重启不恢复上一进程的待审批会话（见 §5.2 与 `apps/desktop-ui/README.md`）。

### P1.6 跨端自动化 E2E：真实云端 API × 真实 Go 引擎 — 已完成

此前两侧各自对 stub 联调（云端测试用手工假帧、Go 测试用 stub server），真实中转链路没有自动化回归保护。
`.tmp/bridge_relay_e2e.py`（约 220 行，Python + requests + subprocess）第一次把整条链路串起来：
**真实 API（docker，127.0.0.1:8000）+ 真实 `bridge.exe run`（WS 连回同一云端）+ 真实 Postgres**，22 秒跑完 8 项：

1. 账号密码绑定（`POST /session` + `POST /bridge/devices`，真端点）拿到一次性 `bt-` 令牌 → 落 `device.json`/`config.toml` → `bridge run` 起真实引擎；
2. 云端下发 mock 任务 → 引擎 WS 收单 → 事件/产物回流 → `succeeded`，diff 产物 174 字符、mock 文件真实落盘白名单目录（13 个事件、`state/message/tool_call/artifact` 齐全）；
3. 手机 NDJSON 流（`POST /tasks/{id}/stream`）→ `meta`→`done`；
4. `permission_mode=ask` 停 `awaiting_approval` → 手机批准 → 云端推 `task.approve` → 引擎写哨兵续跑 → `succeeded`；
5. 手机拒绝 → 真实终态是 `cancelled` + `error_code=denied_on_desktop`（不是独立的 `denied` 态，手机端文案按此映射）；
6. 运行中取消 → `cancelled`；
7. 同幂等键重放 → 同一任务；
8. 吊销设备 → 云端推 `device.revoked` → 引擎进程自动退出（exit 1，对应 Go 侧 `ErrRebindNeeded`）。

暴露并修正的两点（都在测试侧，不是产品缺陷）：approve/deny 必须带 JSON 体（`TaskDecisionRequest.reason` 缺省即 422）；
拒绝的终态口径是 `cancelled/denied_on_desktop`。跑法：`python -X utf8 .tmp/bridge_relay_e2e.py`，
前置为 API 容器在 8000 端口 + `bin/bridge.exe` 已构建；脚本开头会清掉上次中断残留的引擎进程。

### P1.7 上手体验收敛：小窗、登录页、只留两个配置项 — 已完成

用户口径：「默认全批准」「只设一个工作区间，没识别到才用它，且按任务建子文件夹」「默认别占 C 盘」
「Agent 认证/路径探测不到时可配」「其它别让用户配，感兴趣可以看」。落地为：

- **窗口**：460×740 小窗（`minWidth 400`），窄窗自动收成图标导航、单列表单；最大化后仍是宽屏排版。
- **登录页**：未配对时整窗只有登录视图（品牌 + 账号 + 密码 + 高级服务器），登录成功即切主界面；
  配对失败的错误就地显示在卡片里，不再弹到主界面横幅。
- **默认免审批**：全局 `require_approval` 默认 `false`（此前已是，本轮把文案与默认口径对齐），
  界面「等你确认」卡注明「默认自动执行」。
- **默认工作区 `workspace_root`**：`config.DefaultWorkspaceRoot()` 在 Windows 从 D 盘往后找第一块存在的盘，
  默认 `<盘>:\交我衡工作区`；只有一块系统盘时才退回用户目录。任务没带目录、或本机没认出时，
  `Policy.workdir` 落到 `workspace_root/tasks/<task_id>/work/`（一个任务一个子文件夹）；
  根内目录在白名单判定里天然放行；根被清空时退回 `runs/<task_id>/work/`。
- **Agent 兜底**：配置页每个内置 CLI 一行折叠——可用默认收起，没探测到默认展开，
  只需填「可执行文件路径」与「认证环境变量（每行 KEY=VALUE）」，另给「模型 ID」「工具授权」两个可留空的输入；
  `Panel.AgentOverrides` 只改 `binary`/`env`/`model`/`permission_mode` 四个字段，
  `args`/`prefix_args` 等手写调优原样保留，非法 env 行静默丢弃。
- **噪音收敛**：配置页只剩「工作目录」「Agent」两张主卡，连接/闸门/白名单/TOML 原文进「高级设置」；
  状态页 Agent 卡只列可用项（2026-11-19 起连「另有 N 个没探测到」也不再念），一个都没有时给
  没装的给「安装」chip（用户点了才装），暂不支持的合成一行灰字（2026-11-19）。所有路径都走系统对话框（`bridge:pick-dir/pick-file`），
  不手敲。
- **快照**：`snapshot.workspace_root` 供界面展示与「打开」按钮白名单；`Agents` 视图改报全量候选
  （含没探测到的），配置页才能决定哪一行默认展开。

验证：Go 单测（config/connector/uiserver 全绿，含新增的默认根、Agent 合并、根内放行用例）+
真实 Electron 窗口端到端（登录 → 默认根 `D:\交我衡工作区` → Codex 兜底保存 `binary+env`、坏行被丢 →
手机端下发无目录 mock 任务 → 真实落在 `tasks/<task_id>/work/` 并跑成功）。

### P1.8 命名、退出登录与手机端联调 — 已完成

- 产品名统一为「交我衡 · 桌面助手」：窗口标题/标题栏/托盘/手机端设备卡/文档。
- `POST /api/unpair`（界面退出登录）：删 `device.json`、清上行队列，随后由桌面壳重启引擎回到登录页；
  侧栏底部两步确认，窄窗收成图标。只解本机绑定，云端设备记录仍由手机「我的 → 桌面」吊销。
- 手机端「Agent 默认目录」改传空 workdir；桌面对"workdir == 工作区根"同样按未指定处理，
  任务一律进 `tasks/<task_id>/work/`。此前该选项回传桌面 `runs` 路径，会被白名单直接拒单。
- 云端 `task.rejected` 处理：无可改派设备时立即落 `failed`（带 `reason_code`），
  不再让单设备用户看到永远"排队中"；拒单原因文案去术语化。
- 真机验收：桌面窗口 + 无头 Edge 打开手机 Web 同账号联调，Web 派单 → 桌面成功执行并落盘 →
  事件回流可见；未授权目录任务 5 秒内 failed；退出登录回登录页。

### P2 真实 Agent 与产物 — 未开始

`codex`/`claude`/`codebuddy`/`qoder` 适配器按公开文档写好参数与流式方言，未做真机冒烟（用户批准的范围是"先 mock"）；未消耗任何账户配额。真实 diff 产物、续会话（`resume`）、Agent 对话内候选指派、离线改派与过期重排均未实现。

### P3 部署与增强（另立任务）

公网 relay + TLS、多实例扇出、通知推送、界面包安装与开机自启（界面本体已在 P1.5 交付）、产物走 `media`、`platform.outbox` 清理任务（含 §4.7 的事件/任务保留期执行、信风日志轮转）、结果写回待办与时间线。

## 9. 安全与隐私

- 传输：生产强制 `https/wss`；`COOKIE_SECURE` 与 ALLOWED_ORIGINS 沿用现有校验，不因桌面端放宽。
- 凭据：设备令牌只进本地文件与 `Authorization` 头，日志脱敏；云端只存哈希；吊销即时生效。
- 最小上报：不上报环境变量、Agent 登录态、仓库全文。文本片段截断，路径可配置脱敏（如去掉家目录前缀）。
- 执行边界：工作目录白名单 + `require_approval` + 超时 + 输出上限 + 并发上限；Windows 不额外提权。
- 注入：`exec` 参数化、路径规范化后校验前缀、不解释 shell 元字符、prompt 不作为命令行片段拼接。
- 审计：谁下发、何时批准、执行了什么、结果如何，全在 `task_runs` 状态时间戳 + `task_events` + `action_logs` 可追。

## 10. 开放问题

| # | 问题 | 结论（已定） |
| --- | --- | --- |
| Q1 | 手机端「桌面」入口位置 | 已定：挂「我的 → 设置」下，底部仍是四个一级入口；跑顺后再评估是否升级 |
| Q2 | 信风语言 | 已定：Go 单二进制（本机 go1.23 + goproxy.cn + CGO 关闭验证通过） |
| Q3 | 云端部署 | 已定：先本机 Compose；`server_url` 可配，公网只是换 URL + TLS |
| Q4 | 是否真实调用 Codex/Claude 冒烟 | 用户答复"codebuddy 和 qoder 可以用的，当然先 mock"→ 本轮只用 `mock`/`shell`，未消耗任何配额；真实冒烟等明确批准 |
| Q5 | Workbuddy 的 CLI 形态 | 未确认，暂不进适配器表；确认后按 `shell` 或专用适配器接 |
| Q6 | 多实例扇出何时做 | 出现第二台 API 实例前留在 `platform.outbox` 设计里，不提前实现 |
| Q7 | 桌面结果如何写回待办/时间线 | 待产品决定：只完成待办、还是同时落 `journal.life_events`；确定前手机不提供写回按钮（见 §3.3） |

## 11. 实施顺序与本轮进度

1. ✅ 迁移 + `bridge` 模块骨架（domain 信封/状态机 → application 用例 → infrastructure 仓储 → presentation REST/WS）
2. ✅ 本地 pytest + HTTP 客户端打通：配对、建任务、事件流、取消
3. ✅ Go 信风：连接层 + outbox + `mock`/`shell` 适配器 + P0 验收清单
4. ✅ 契约再生成 + Flutter `desktop` feature + 待办指派 + 监控页（Dart 工具链已补跑，见 §8 P1）
5. ⏸ 真实适配器冒烟与产物（P2，需 Q4 批准）
6. ✅ 桌面界面：`bridge ui` 本机控制口 + `apps/desktop-ui` Electron 四页（批准/拒绝/取消/追加、配置写回、日志、重启引擎）
7. ✅ 文档回写：docs/README 索引、docs/01 模块表、docs/03 任务、docs/06 契约、docs/08 公共功能、ADR 0003、`apps/client/README.md`、`apps/desktop-bridge/README.md`、`infra/nginx`（WS + NDJSON 需要关掉缓冲）

## 12. 任务工作台与验收（2026-11-19 更新）

Q7 现按用户本轮授权落地：执行成功与业务验收分开，用户明确确认后才完成关联待办，复用 planning → journal 完成事件，不再额外写一套桌面完成时间线。本节覆盖上文“结果不写回/第四阶段未做”的旧状态；CLI 原生续会话与真实适配器冒烟仍未包含。工作台、独立任务对话、报告呈现、Agent 入口及验证详见 [任务工作台交付](tasks/bridge-workspace.md)。
