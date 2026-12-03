# API、事件与协作契约

API 前缀 `/api/v1`。后端 Pydantic / FastAPI 模型是契约源，导出到
`packages/contracts/openapi.json`，`npm run api:types` 生成 schema.d.ts。
生成物提交 Git，CI 重生成后比较；不得手改。每个 operation_id 稳定且唯一。
其他业务 API 先合模型和契约，再由不同成员并行开发用例与 UI。

健康、计划功能按当前任务实现所需 Agent 交互；模型端口、工具协议、API 与生成契约由编码 Agent
按功能需要统一补齐和维护，先复用已有实现，冲突在功能合并时修复。
不按核心编排、工具、接口单独分配人员，也不要求人逐项审批技术契约。
当前已有登录、消息及个人回顾 API；完整清单见 [公共功能](08-common-features.md)，模型与业务工具继续按功能接入。

## 已实现

| 路径 | 行为 |
| --- | --- |
| GET /health/live | 进程存活 |
| GET /health/ready | 可连接数据库且迁移登记表存在 |
| GET /api/v1/planning/tasks?limit=50&offset=0 | 仅当前用户，按创建时间和 ID 倒序；limit 最大 100 |
| POST /api/v1/planning/tasks | title，due_at（含时区或 null），estimated_minutes（1–1440 或 null）；201 Task |
| POST/DELETE /api/v1/session | 登录/注销，数据库会话 |
| GET/PATCH /api/v1/me、PUT /api/v1/me/preferences | 资料、偏好及读取授权 |
| GET /api/v1/agent/status、GET/POST /api/v1/agent/messages | 规则模式能力、消息列表与幂等发送 |
| GET /api/v1/journal/overview、POST /api/v1/journal/reports | 按时区的日期回顾/七天图表、保存快照 |
| GET /api/v1/bridge/status、POST /pair-codes、GET/PATCH/DELETE /devices[/{id}] | 桌面设备清单、配对码、改名与吊销（204 空体） |
| POST/GET /api/v1/bridge/tasks、GET /tasks/{id}、GET /tasks/{id}/events | 指派（支持 `idempotency_key` 去重）、列表、详情与游标分页 |
| POST /api/v1/bridge/tasks/{id}/stream | NDJSON 进度流：`meta` → `delta`* → `done`/`waiting`，与 Agent 对话流同一套词表 |
| POST /api/v1/bridge/tasks/{id}/cancel、/approve、/deny、/input | 取消、审批（带原因，落 `decision` 事件）、追加指令（落 `answer` 事件） |
| POST /api/v1/bridge/desktop/pair、/hello、/agents、/events、/heartbeat、WS /ws | 桌面连通器绑定：设备令牌鉴权，同一信封两种传输，不进手机契约消费 |

业务 API 需要会话 Cookie；写操作需 X-CSRF-Token。初始登录和安全约定见 08-common-features.md。
公开例外除注册/登录（`POST /accounts`、`POST /session`）外还有 `GET /about/app`：
「关于交我衡」页的发布清单（功能介绍、更新日志、最新版本与下载地址），内容随服务端
`app_release.json` 文件热更新；只读静态信息，不落库，无接口特有错误码。

创建任务同时追加 planned 时间线；不是完成记录。当前新增任务不支持跨请求 Idempotency-Key，
前端禁用重复点击不等于服务端幂等；客户端不得自动重试 POST。AGT-02 开发前必须补齐确认执行幂等。
待办 API 默认每页 50 条；Flutter 客户端已提供“加载更多”，完整编辑/完成仍待 PLN-01。

Flutter 响应模型通过 `python scripts/export_dart_contracts.py` 从同一 OpenAPI 生成，再在 apps/client 执行 `dart format lib/shared/api/contracts.dart`。Android 会话 Cookie 在客户端安全存储中按服务器来源隔离，Web 使用浏览器同源 Cookie；不增加鉴权旁路。
生成契约时模块内模型名要全局唯一：`bridge` 的指派入参与 `planning` 的 `TaskCreate` 撞名会让 OpenAPI 出现 `app__modules__…__TaskCreate` 这类模块限定引用，已改名 `BridgeTaskCreate`/`BridgeTaskDetail`。

两套鉴权域互不通用：`/api/v1/bridge/*`（手机）走会话 Cookie + CSRF；`/api/v1/bridge/desktop/*`（连通器）走设备令牌，
令牌只能调用自己的绑定端点，读不到任何业务数据。设备令牌只在配对成功那一次下发，云端只存 SHA-256 摘要。
`bridge` 是第一个提供服务端幂等的写端点：`POST /bridge/tasks` 带 `idempotency_key` 时按 `(user_id, idempotency_key)` 唯一约束回读既有任务，
手机对同一待办重复点指派不会产生第二个任务；其他业务 POST 仍不具备该保证。
`DELETE /bridge/devices/{id}` 返回 204 空响应体，客户端请求层不得把它当异常（此前 `jsonDecode('')` 会把 204 报成「服务器响应异常」）。

错误统一：

```json
{"error":{"code":"VALIDATION_ERROR","message":"请求参数不符合接口契约","details":[],"request_id":"uuid"}}
```

每次响应带 X-Request-ID。422 参数错误；401 未登录；403 无 scope；404 资源不存在或不属于当前用户；
409 版本/幂等键冲突；503 服务不可用。日志禁止存令牌、原始健康输入和图片内容。
通用错误格式和 OpenAPI 错误模型已统一；增加业务 API 时须补充该接口特有的错误码与含义。

## Agent 工具与回顾（当前可调用）

`GET /agent/tools` 返回带参数 JSON Schema 的统一工具目录；`POST /agent/actions` 查询或创建
待确认提案，写提案必须带本人 `source_message_id`。`GET /agent/actions` 返回未过期、未延后的候选。
`POST /agent/actions/{id}/confirm` 接受提案 version；`feedback` 接受 dismiss/later。
重复成功确认返回原结果；过期、拒绝或旧业务版本返回 409；缺少数据读取授权返回 403。
确认番茄钟/页面返回 `client_action`，不等于已生成完成记录。

`GET /agent/briefing` 返回可空的单条主动主卡，`POST /agent/briefing/{kind}/{id}/dismiss` 忽略。
`GET /agent/initiative` 是主页主动性的唯一入口，一包返回 `state`（智能体自己看到的现状一句话 + 截至时间 + 时区）、
`notices`（主页主体：`deadline` 到期/逾期/提前 `LEAD_DAYS` 天的提醒，与 `caring` 只按钟点和记录事实说的关心）、
`question`（到点待答的那一条，可为空）、`plan`（今日三问，含 pending/answered/dismissed/expired 状态与依据说明）、
`upcoming`（明日预告时刻）；读取它会补算当日计划，但不写任何业务数据。
`notices` 跟着 `proactive` 总开关走，关掉"每日三问"只是不问，该提醒的 ddl 照旧提醒；
`deadline` 一条需要 `agent_planning_access`，没有授权就只剩 `caring`。
`plan`/`upcoming` 的时刻只用于客户端登记系统闹钟，主页不把它显示成"几点问、今天问了几问"——主动性建立在无感知上，
新增首屏元素时不要把这些线索放回画面。问询内容一律选项优先（真实待办标题、当日事件标题、可点的说法或 1–5 分），
`prompt=text` 只在服务端取不到任何可用事实（未授权读计划且当日无到期任务）时才出现。
`POST /agent/inquiries/{id}/answer` 接受 `text`／`option`／`rating` 三者之一（按该条 `prompt`；`option` 必须命中该条的 `options`，否则 422），
`POST /agent/inquiries/{id}/dismiss` 只关这一条。回答按 `(user, local_date, slot)` 唯一约束幂等重放：
重复提交返回第一次的结果，不重复写业务记录。回答原话总保存在问询里；
只有 `health_nudge` 在写入那一刻仍授权，才额外落一条健康自报（精力评分或那句原话），未授权时如实不落、也不报错。
`PUT /me/preferences` 增加 `proactive_questions` 开关。偏好是整份 JSONB 替换且字段缺省为 true，
所以旧客户端保存偏好时会把"每日三问"重置回开启——与既有布尔偏好同样的行为，新增开关时需要留意。
`GET /journal/reports?day=` 只读所选日期覆盖的报告；`POST` 支持 `refresh=true` 明确重写。
报告 `content.method=model_diary_v1` 才有模型正文；`facts_only` 附 generation_note。
新增身心记录字段 `mood_note` 可独立于数字评分存在，仍标注 self_report。
完整字段以已生成 OpenAPI 与 Dart/TypeScript 契约为准。

公开注册已交付：`POST /api/v1/accounts` 接受 `RegisterInput`（username、password、可选 display_name），成功返回 201 + `LoginResult`，同时发放既有会话与 CSRF Cookie。无需任何外部验证；账号统一小写，冲突 409，非法输入 422，不回显密码。跨站来源检查继续生效，注册本身无需已登录会话。

聊天历史 `GET /agent/messages` 额外返回 `parent_message_id`、`request_id`、`revision_of` 和 `actions`。操作卡保存在所属用户消息上，包含已执行、取消、过期、稍后提醒状态；`GET /agent/actions` 仍只返回当前可确认项，旧调用方兼容。
编辑重发/重新生成通过现有发送端点的可选 `revises_message_id` 引用本人用户消息，新回合保留原文，仅取消旧轮待确认项，不撤销业务记录。引用越权或不存在返回 404，同一 request_id 对应不同内容/修订来源返回 409。删除仍为整轮删除（用户消息与回复），须携带 CSRF。

## 规划接口（不是当前可调用接口）

| 模块 | 拟定资源 | 关键要求 |
| --- | --- | --- |
| identity | 密码管理、SSO；独立授权历史查询 | 当前已有公开注册、Cookie 登录/注销与偏好授权更新 |
| planning | /events、/tasks/{id}、/focus-sessions、/reminders | version 条件更新，跨天与固定约束 |
| health | /meals、/exercises、/checkins | 确认候选再保存，manual 来源始终可用 |
| carbon | /activities、/estimates、/factors | factor_id 版本、来源和区间 |
| media | /uploads、/assets/{id} | 大小/MIME/所有权校验；短期签名 URL |
| agent | /suggestions、/suggestions/{id}/confirm 或 dismiss、流式回复 | 用户确认、过期、version、Idempotency-Key |
| journal | 独立分页时间线、历史报告查询、自动周报 | 本地日期 + timezone、分页，状态语义一致 |

## 公开用例与事件

跨模块接口只经 public.py。若共享 DB 事务，显式传 conn；被调方不得独立 commit。
正式版需要 `planning.public.reschedule_task`、`health.public.confirm_meal` 等类型化用例，
Agent 只能调用白名单公开能力，不拼 SQL、不动态执行模型提供的代码。

LifeEventInput 定义在 core/events.py。事件名 `模块.实体.动作.v1`；记录源实体、用户、发生时间和状态。
`planned` 是计划，`recorded` 是实际自报，`completed` 是完成，`estimated` 是估算。
同步时间线不作为业务真值源；源实体可纠正，报告投影需要重建或失效。

outbox 只预留表，后续事件信封必须有 event_id、event_type、occurred_at、user_id、aggregate_id、
payload_version、payload、correlation_id。消费者按 event_id 去重，版本变化优先增加字段，
破坏性变化升级事件名版本。多订阅者需独立消费记录，不能把单一 processed_at 当广播确认。

## 桌面任务关联与验收（2026-11-19）

`GET /bridge/tasks?todo_id=…` 查询关联待办的历次执行；详情新增 `todos` 展示标题、状态、version 和 accepted。`POST /bridge/tasks/{id}/todo` 绑定已有待办，`POST /bridge/tasks/{id}/accept` 以 todo_id/version 明确验收。成功终态、关联和所有权均需校验；版本冲突返回 409；验收重放幂等。创建任务支持可选 todo_id，Agent 来源与待办关联可同时保留。模型工具 desktop_assign 同步支持该字段。类型已由 OpenAPI 再生成，见 [工作台交付](tasks/bridge-workspace.md)。
