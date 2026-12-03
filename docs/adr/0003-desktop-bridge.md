# ADR 0003：手机经云端调度桌面编码 Agent

状态：采用，并已落地到 P0/P1（云端 `bridge` 模块、Go 信风、手机 `desktop` feature 三段连通，真实联调通过）。
P2 的真实 Agent 冒烟与结果写回未实现。日期：2026-11-17。

交我衡在手机上只能记录与决策，具体工作（改代码、跑分析、生成文件）留在桌面。
用户要求手机能把待办指派给 Codex、Claude Code、Qoder、CodeBuddy 等桌面 Agent 并看到进度，
因此需要一个常驻桌面进程、一个云端中转与一套跨端协议。详细方案见 [信风](../12-desktop-bridge.md)。

## 决策

1. **三段链路，云端是唯一事实源**。手机不直连桌面，桌面不直连手机。设备、任务、事件、产物
   全部落云端 `bridge` schema；桌面的本地目录只是执行缓冲与日志，分歧以云端为准。
2. **信风用 Go 单二进制**。桌面常驻进程要跨 Windows/macOS/Linux、无运行时依赖、能杀进程树、
   能自升级，Go 满足且本机已验证工具链与代理源。Node 被本机 v16 与仓库 engines 冲突挡掉，
   Python 需要用户额外安装解释器与虚拟环境。代价：项目新增一套 Go 构建，只影响 `apps/desktop-bridge`。
3. **版本化 JSON 信封 + 两种绑定**。同一批帧类型同时支持 WebSocket（实时双向，主）与
   HTTP 长轮询 + 批量 POST（弱网与被禁 Upgrade 的代理环境，兜底）。不引入 MQTT、gRPC 或自定义二进制帧。
   信封带 `v`、`id`、`seq`：上行靠云端 `result` 水位截断本地队列，下行靠库里推导 + 帧 ID 去重，
   因此重复投递安全，不需要 `last_ack_seq` 之类的续传游标（`ack` 帧作为协议保留位留下但未启用）。
4. **设备令牌与用户会话隔离**。手机沿用 Cookie + CSRF；桌面用一次性配对码换取长期设备令牌
   （`Authorization: Bearer`，云端只存摘要），设备令牌不能访问任何非 `/bridge/desktop/*` 接口。
   不扩展现有会话 Cookie 去覆盖桌面进程，也不引入 JWT。
5. **进度用 append-only 事件流**。`bridge.task_events` 按 `(task_id, seq)` 唯一，云端 BIGINT IDENTITY
   作为手机端游标；复用现有 NDJSON 通道推给手机，不新增 SSE/WebSocket 给手机。
6. **不新造第二套确认与时间线**。Agent 提议指派写 `agent.suggestions.proposed_tools`，用户确认后下发；
   任务完成是否打勾待办、是否写 `journal.life_events` 由用户点击并经 `planning`/`journal` 公开用例执行。
   目前落地的是「用户在手机上手动/从待办指派」这条路径（带 `origin=todo` 与幂等键，只回指关联，不改业务数据）；
   候选卡片与写回动作仍属未实现，等口径确定后按本条执行，不允许信风直接改待办或时间线。
7. **桌面侧保留独立授权闸门**。工作目录白名单、`require_approval`、超时与输出上限由设备本地策略决定，
   云端不能绕过；环境变量与 Agent 登录态一律不上云。

## 暂不做

- 多实例扇出（进程内注册表 + 数据库兜底扫描已够用；跨进程广播留给 `platform.outbox` 或 LISTEN/NOTIFY，
  出现第二个 API 实例时另立 ADR）。
- 推送通知、桌面托盘 UI、产物走 `media` 对象存储、跨任务产物去重与配额计费。
- 手机侧一级导航变更：桌面入口先挂在「我的」下。
