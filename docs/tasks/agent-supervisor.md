# 秘书式桌面 Agent 管家（交我衡 ↔ 桌面 Agent 交互设计）

日期：2026-11-19。状态：开发中（M1-M3 已实现待联调验收；M4 未开始）。

## 1. 用户目标

用户（老板）通过交我衡（秘书/主管）与各桌面 Agent（员工）交互：

1. 指派入口不打架：聊天框、待办、设置（桌面模块）三个地方都能派活。
2. 派完之后随时问进度：交我衡能答"跑到哪了、结果如何"。
3. 交我衡能总结：把一次任务的运行过程/结果浓缩成人话。
4. 交我衡能从上到下管理各 Agent：全景、批量处理、持续监督。
5. 用户也能跳过交我衡直接管控 Agent（桌面模块页、桌面助手 UI）。
6. 用户能直接看桌面 Agent 的原话回答。
7. 桌面 Agent 的事件是海量的，要优化展示与上下文占用。
8. 秘书无感知地主动建议："这条待办要不要派给桌面 Agent？"

## 2. 角色与事实源（不变式）

- **老板 = 用户**；**秘书 = 交我衡**（agent 模块的聊天工具 + 主动性）；**员工 = 桌面 Agent**（bridge 的 device × agent，一次执行即 `task_runs`）。
- **不建第二套链路**：交我衡只是 bridge 的又一个客户端。所有管控动作（指派/审批/取消/追加）无论从聊天发起还是从桌面模块发起，最终都落在同一个 bridge API 与同一份云端事实（`bridge` schema 库表），因此两条路看到的状态永远一致，不存在"秘书记的"和"系统记的"两本账。
- **直接管控的语义**：用户在桌面模块页/桌面助手 UI 的操作是"越级直管"，交我衡不拦截、不代理、不记账；聊天里问起时，交我衡通过查询工具如实汇报即可。这就是管理学口径：秘书有建议权与执行权（经确认），老板保留直管权。
- **跨模块边界**：agent 模块只 import `bridge` 的 `public.py`；bridge 不反向依赖 agent（主动性建议由 agent 侧发起）。

## 3. 场景设计

### 3.1 聊天框指派（新工具 `desktop_assign`）

- 交我衡新增 agent 工具 `desktop_assign`：先调 `bridge.list_devices`+`bridge.agents` 拿可用设备/Agent/白名单目录，生成**候选卡**（title/prompt/agent/workdir/permission_mode/origin=`chat`），用户点确认后才真正 `POST /bridge/tasks`——符合 ADR 0001「Agent 只提候选，写业务必须用户确认」。
- prompt 缺省由交我衡根据对话上下文起草（用户原话 + 必要工程化改写），title 一句话。
- 无设备在线 / Agent 不可用时，工具返回可行动文案（"到桌面打开助手并登录"），不静默失败。

### 3.2 待办指派（已有，补写回）

- 已有「待办编辑弹窗 → 指派给桌面」（`origin=todo`），不动。
- 补阶段四遗留（docs/12 §10 Q7）写回口径：任务 `succeeded` 且 `task_links` 指向待办时，生成**候选**（不直接改待办状态）：待办标 completed + 一行结果摘要；用户确认或忽略。失败/取消不写回，只在详情页可见。

### 3.3 设置模块指派与偏好

- 已有「我的 → 设置 → 桌面」设备管理 + 指派，不动。
- 新增 Agent 偏好（存 `preferences` JSONB，不建迁移）：默认 Agent、默认 `permission_mode`、是否允许交我衡主动建议委派（默认开）、建议频率（每次会话 ≤1 条）。

### 3.4 进度与状态查询（新工具 `desktop_status` / `desktop_task_detail`）

- `desktop_status`（无参）：设备在线数、排队/执行中/待审批/最近失败数、最近 5 条任务一句话状态。用户问"现在桌面什么情况"用它。
- `desktop_task_detail(task_id, latest=true)`：单任务状态 + 事件摘要 + **末条 assistant 回答原文节选**（用户"让我直接看 Agent 的回答"）+ 产物列表。

### 3.5 运行总结（新工具 `desktop_digest`）

- 服务端采样（见 §4）后由 LLM 浓缩为固定三段：**干了什么 / 结果与产物 / 异常与待办**，≤600 字。
- 回答末尾附"完整时间线见 桌面 → 该任务"，长内容不进聊天。

### 3.6 监督者模式（`desktop_overview` + 主动性）

- `desktop_overview`：每设备一行（在线/在跑/排队/待审批）+ 每任务一行（标题/Agent/状态/耗时）。
- **异常主动上报**：客户端进入聊天页或收到推送时调 status，出现 `awaiting_approval` / `failed` / 租约超时 → 交我衡以候选卡提出："任务 X 在等你批准：批准 / 看详情 / 先放着"。批量动作一次一张卡，避免一屏 N 个弹窗。
- **持续监督**为会话内行为（不引入后台常驻）：每轮回复末尾若存在异常任务，附一行异常提示。

### 3.7 海量事件优化（四层）

| 层 | 机制 | 现状 |
| --- | --- | --- |
| 采集 | Go `redact` + `clamp_event` 截断 + 每任务 5000 事件上限 | 已有 |
| 存储 | 事件保留期清理（`EVENT_RETENTION_DAYS=90`），定期任务/worker 删过期 `task_events`，任务与产物保留 | **未实现，M4 补** |
| 服务 | `desktop_digest` 采样：`state/question/answer/artifact/error` 全保留；`tool_call` 取前 5 条 + 尾 5 条；`tool_output`/`log` 只取尾 10 条与重复计数；`file_change` 只留计数与目录清单。LLM 二次浓缩。tool_output 永不全文进 LLM 上下文 | M1 实现 |
| 展示 | 详情页已有两页游标分页；新增"关键事件"过滤开关（隐藏重复 tool_output/心跳 log）、同类事件折叠（"tool_output ×38 ▸"） | M4 补 |

## 4. 秘书主动性（待办 → 委派建议）

- 复用 initiative/inquiries 机制：进入待办页或每日主动性窗口时，扫 pending 待办，启发式判定可委派（描述 ≥30 字、含委派关键词"编码/生成/整理/批量/写/改"、无精确时间约束、未委派过），生成 inquiry："这条《X》要不要派给桌面 Agent？派 / 这条不派 / 本周不再提"。
- 点击"派"直接进入 §3.1 候选卡流程；"本周不再提"写偏好。
- 降噪铁律：每次会话/主页窗口最多 1 条委派建议；已在线设备数为 0 时永不提。

## 5. 分期与验收

| 期 | 内容 | 验收 |
| --- | --- | --- |
| M1 管家查询面 | `desktop_status` / `desktop_task_detail` / `desktop_digest` 三个只读工具 + 聊天问答打通 + digest 采样 | pytest agent/bridge 子集绿；真实聊天"现在桌面怎么样/总结下任务 X"得到人话回答 |
| M2 聊天指派闭环 | `desktop_assign` 候选卡 + confirm + `origin=chat`；无设备文案 | 候选卡确认后任务真出现在桌面；拒绝不落库 |
| M3 监督者与主动性 | `desktop_overview` + 异常候选卡 + 待办委派建议 + 设置偏好 + "本周不再提" | 待审批任务进入聊天页即出卡；待办页出委派建议且每会话 ≤1 条 |
| M4 写回与海量优化 | 待办写回候选 + 事件保留期清理 + 客户端关键事件过滤/折叠 | 任务成功后出"标完成"候选；90 天前事件被清理；时间线可切"关键事件" |

每期共同验收：`pytest`（agent+bridge 子集）、`flutter analyze` + `flutter test`、契约再生成（openapi.json / schema.d.ts / contracts.dart）、`scripts/check_architecture.py`；UI 对照 v8 原型。

### M1 实施记录（2026-11-19）

- `bridge/domain/protocol.py` 新增纯函数 `sample_events()`：state/question/answer/artifact/error/decision 全保留（文本截到 400 字），`tool_call` 留头尾各 5、`tool_output`/`log` 只留尾部 10/5 与计数、`file_change` 去重路径 ≤20、usage 留最后一条；素材体量与事件总数无关（9000+ 条事件回归锁定）。
- `bridge/application/service.py` 新增 `task_event_sample()`：分页读完事件账本（上限 5000）、产物取自产物表且**不带正文**。
- `bridge/public.py` 暴露只读查询：`status/devices/tasks/task/task_event_sample` + 终态/活跃态常量；写操作仍不暴露（M2 指派时再补 `create_task`）。
- `agent/application/tools.py` 新增三个 `query=True` 工具：`desktop_status`（设备在线/活跃任务/最近任务/待审批）、`desktop_task`（状态+事件采样+`last_agent_message`——用户"直接看 Agent 的回答"）、`desktop_digest`（素材+三段式总结指令）；`_desktop_brief` 保证 prompt 全文不进聊天上下文。
- `provider.py` system prompt 工具层补桌面工具使用引导（先 status 后深入、数值照素材念、时间线引导去桌面页）。
- 契约：工具是运行时目录不经 OpenAPI，`export_openapi.py` 重导出哈希稳定、无契约变化；Flutter 端 `/agent/tools` 自动列出新工具，query 结果沿用既有 read 渲染路径，无需客户端改动。
- 回归：`pytest tests` = **326 passed, 150 skipped**（新增 bridge 采样 4 条 + agent 工具 4 条）；仅 2 条既有失败为本地缺 `openjiuwen` 模块的环境问题（CI 装依赖后通过）；`scripts/check_architecture.py` 通过。
- 待办：真实聊天验收（需起 compose + 配置模型层）在 M2 联调时一起做。

### M2 实施记录（2026-11-19）

- `bridge/public.py` 补暴露写入口 `create_task`（kwargs 包装 `BridgeTaskCreate`，origin 固定 `agent`）；设备/Agent 可用性/白名单校验复用用例层（422/404 带人话）。
- `agent/application/tools.py` 新增：
  - `desktop_devices`（query=True）：设备名、在线、可用 Agent、白名单目录（截前 10 条），供指派前选定 `device_id/agent/workdir`。
  - `desktop_assign`（候选卡）：`DesktopAssign{device_id, agent, title≤80, prompt≤4000, workdir, permission_mode=auto, model_role?}`；确认执行时才调 `bridge.create_task`（ADR 0001），失败由 bridge 用例层兜底 404/422。
  - `_assign_checks` 候选落库前预检（错误在确认前就给人话出路）：无已配对设备 → 409「先在桌面打开助手并登录完成配对」；设备不存在 → 404 列出可选设备名；Agent 不可用 → 422 列出可用 Agent；workdir 出白名单 → 422 列出可选目录（反斜杠归一）；设备离线**不拦截**——候选卡证据标 `queued_until_online=true`（bridge 排队 24h 语义）。
- `provider.py` system prompt 补指派引导（先 devices 后 assign、确认前不宣称已开跑）。
- 回归：全量 `pytest tests` = **333 passed, 150 skipped**（新增 M2 测试 7 条：schema 默认值/非法 mode、无设备 409、设备与 Agent 422/404 人话、白名单外 422、离线排队放行、devices 列表、确认后执行下传 origin=agent）；架构检查通过；REST 契约无变化（运行时工具目录）。

### M3 实施记录（2026-11-19）

- **监督者工具**：`desktop_overview`（query）每设备一行 + 每任务一行 + 异常清单（awaiting_approval / failed / 排队接单超 24h 租约期 `stalled_over_lease`）；`desktop_decide` 候选卡（approve/deny，仅对 `state=awaiting_approval` 的任务出卡——invoke 预检 409 拦截其它状态，避免用户白确认），执行走 `bridge.public.decide_task`（新暴露，语义：只表态，闸门在桌面）。system prompt 补监督者引导（全景、异常如实提出、一次一张卡、失败先报错原文）。
- **待办委派建议**（§4）：新迁移 `20261119120000__agent_delegation_slot.sql` 把 `agent.inquiries.slot` CHECK 放宽到 0..4，slot=4 为委派建议位（UNIQUE(user, local_date, slot) 幂等，一天至多一条，不与每日三问抢位——`initiative()` 里只有到点的日常问题都处理完才轮到它出场）。新模块 `agent/application/delegation.py`：启发式纯函数（pending + 标题含委派关键词或 ≥20 字"够具体" + 到期 24h 内不提，按关键词命中数排序取前 3）；降噪「同一待办被问过后短期不再上榜：这条不派 3 天 / 本周不再提 7 天」（从 `delegation_history` 的 evidence.task_id+answer.option 计算，无需新表）；`plan_delegation` 由 `initiative()` 与 `scheduled_inquiries` 触发（进入聊天/待办窗口即生成），**无在线设备或偏好关闭时一行不写**。选项「派给桌面 Agent」由客户端带到待办页接既有指派弹窗。
- **偏好**：`identity.Preferences` 新增 `agent_delegation_suggest`（默认开，JSONB 免迁移）；OpenAPI/Dart 契约再生成（顺带把工作区里既有未提交的 bridge 契约一并落盘——此前基线落后于代码）。
- **客户端**：`chat_initiative.dart` 候选选项统一走 `_answerChoice`——委派建议选「派给桌面 Agent」答完自动切到待办页（那里有既有「指派给桌面」入口）；`mine_page.dart` 设置页新增「委派建议」开关（prefs 由 `preferences.toJson()` 自动带上新字段）。
- 回归：全量 `pytest tests` = **345 passed, 153 skipped**（新增 delegation 6 条 + overview/decide 3 条）；架构检查通过；`flutter analyze` 无新增问题（2 条既有）；`flutter test` 仅 `planning_usability_test.dart` 7 条失败——属工作区另一项进行中的计划页计数改动（task_calendar.dart 未提交），与本任务无关。
- **事后补记（并发会话事故与恢复）**：M3 收官后，另一个会话在同一工作区提交了 `feat(bridge)`（6c4496f，其中已包含本任务的 `bridge/public.py`）与 `feat(about)`（81ff121），期间多个本任务已改的跟踪文件（tools.py / provider.py / identity 偏好 / mine_page / agent 客户端接线 / 契约）被回退，一度丢失。已从遗留 stash 快照按文件精确恢复（与并发会话 WIP 冲突的 planning/android 文件一律以对方新版本为准），契约三件套（openapi.json / contracts.dart / schema.d.ts）全部重新生成，恢复后回归与 M3 收官一致：pytest 345 passed、flutter test 71 passed。教训：共享工作区上多会话并发改码时，未提交改动随时可能被对方的 git 操作覆盖——每个可验证阶段必须立即本地提交检查点。

## 6. 明确不做

- 不做交我衡后台常驻轮询推送（会话内与进入页面时检查足够；推送通知属既有系统）。
- 不做多实例扇出/跨设备改派（bridge 拒单已兜底失败，重派由用户/秘书手动）。
- 不把 tool_output 全文塞进模型上下文——只走采样与摘要。
- 不绕过审批闸门：`permission_mode=ask` 的任务即使秘书候选卡也不能免审。
