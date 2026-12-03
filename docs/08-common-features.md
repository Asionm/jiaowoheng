# 公共功能：账号、Agent 与「我的」

当前交付公共模块的基础版，后续按当前任务从这些入口集成功能。
本地默认账号和密码均为 `jiaowoheng`，SQL 位于 `database/seeds/development.sql`。
数据保存在 PostgreSQL，SQL 结构通过两份新增迁移追加，不修改前八份迁移。

## 已实现的使用流程

登录 → Agent 工作台 → 发消息/查看历史 → 计划页新增待办 → 我的时间线与近七天图表 →
保存回顾 → 修改资料/偏好/数据授权 → 我的 → 桌面：在电脑上登录连上设备，把待办指派给桌面 Agent 并看进度 → 退出 → 重新登录后记录与偏好仍在。

| 公共能力 | 当前行为 | 存储 |
| --- | --- | --- |
| 账号 | 账号密码校验；失败计数，连续 10 次失败后锁定 15 分钟 | identity.users / credentials |
| 会话 | 7 天有效期；刷新恢复；重新登录轮换；退出注销；无演示身份旁路 | identity.sessions |
| 资料 | 修改称呼和 IANA 时区，服务端校验 | identity.users |
| 偏好 | 保存主动建议、健康关怀、低碳建议、健康/碳显示、周总结偏好 | identity.users.preferences |
| 授权 | 分别允许/撤销 Agent 读取健康、计划事件；新请求立即生效 | preferences + identity.consents |
| Agent | 保存文字对话；配置环境变量后走 openJiuwen ReActAgent 大模型回复（失败回退规则模式并标注）；未配置时规则回复；已授权事件汇总与功能指引；同一请求 ID 幂等 | agent.messages |
| 健康记录 | 手工记录饮食（条目 + 可选能量区间）、运动（内容 + 时长）、身心打卡（睡眠/压力/精力至少一项）；全部写入时间线 | health.meals / exercises / checkins |
| 计划 | 待办创建（列表末尾入口 + 底部表单，截止日期语义）、编辑、完成、重开与取消（乐观锁）；星标重要、子待办（清单步骤）与自定义列表归集（分组可收起、内联新建）；已完成待办在折叠区内可找回；我的一天/重要/已计划/列表/全部视图 + 日历（周/月视图可切换，默认隐藏，按需打开）+ 全屏专注模式（只剩计时，可关联待办，完成后写时间线）；完成/重开写时间线，「我的」区分计划与完成 | planning.tasks + planning.task_lists + planning.task_steps + planning.focus_sessions + journal.life_events |
| 我的 | 按时区与日期查看最新 50 条时间线；近七天事件计数与构成 | journal.life_events |
| 回顾 | 手动保存日/七天回顾；同一用户、日期、类型和时区重新生成时更新快照 | journal.reports |
| 桌面 Agent | 配对电脑设备（8 位一次性码、改名、吊销）、把待办或临时任务指派给桌面 CLI Agent、实时进度/取消/追加指令/审批、查看 diff 产物；执行闸门（可用 Agent、目录白名单、并发、超时、审批）全在电脑本机，云端与手机绕不过；结果暂不写回待办与时间线 | bridge.devices / pair_codes / task_runs / task_events / task_artifacts / task_links |

偏好关闭不会删除历史；撤销 Agent 读取权限不删除既有对话。
主动建议与自动日/周回顾已接入应用内和后台调度。系统通知、健康/低碳提醒尚未接通。
后续交互方案见 [主动建议与回顾规划](09-proactive-suggestions.md)：默认原地轻提示、跨页共用同一议题、执行前确认；自动日报/自然周报与可选通知分阶段接入，规划不代表已交付。
当前“完成事件”计数来自 timeline 中 completed 状态，不等同于待办总数或出席次数。

## UI 与图表口径

森林绿、暖白与暖金用于品牌及健康/计划区分。正式 Flutter 客户端使用全屏应用布局、底部四入口和全局 Agent 输入，宽屏限制内容宽度，不显示原型展示外壳。
登录页包含密码显隐与错误提示；公共页面提供加载态、空数据态、失败提示和退出确认。

- 统计卡：近七天生活事件数、健康事件数、计划事件数、完成事件数。
- 趋势图：以所选日期为末日，连续七个用户本地自然日，按健康/计划/其他堆叠。
- 环形图：同一七天范围的生活事件构成，零数据为中性空环。
- 图表附可展开的数据表，使用真实计数；未记录的天显示 0，不伪造健康指标或示例趋势。
- 时间线：区分计划、已记录、完成、估算；日期范围为本地日界 `[start,end)`，处理夏令时。
- 回顾文本：规则计数整理，无医疗判断、模型推理或未记录行为推断。

图表数据从 journal 公共事件读取，健康与计划功能后续通过 journal.public.append_event
写入事件后即可出现在公共回顾中。健康数据展示关闭时，个人回顾排除 health/carbon 事件；
Agent 读取许可与这个展示开关独立。当前没有记录时，空图是正确结果。

## API 与扩展入口

| 方法 / 路径（除健康检查外均为 /api/v1 前缀） | 用途 |
| --- | --- |
| POST /session | 登录并设置会话与 CSRF Cookie |
| DELETE /session | 注销当前会话 |
| GET /me、PATCH /me | 读取/编辑个人资料 |
| PUT /me/preferences | 保存完整偏好与授权对象 |
| GET /agent/status | 返回当前模式（local_rules / llm）和能力范围 |
| GET /agent/messages、POST /agent/messages | 最近 100 条消息 / 发送消息，request_id 为客户端 UUID |
| POST /health/meals、GET /health/meals | 记录/查询饮食（items 数组，能量区间选填） |
| POST /health/exercises、GET /health/exercises | 记录/查询运动 |
| POST /health/checkins、GET /health/checkins | 记录/查询身心打卡（睡眠/压力/精力至少一项） |
| PATCH /planning/tasks/{id} | 编辑/完成/重开/取消待办、星标重要，乐观锁 version 冲突返回 409 |
| GET /planning/tasks?due_from=&due_to=&status= | 按到期时间区间（日历月）或状态过滤查询，含每条待办的步骤进度 |
| GET /planning/tasks/{id}、/tasks/{id}/steps CRUD | 待办详情与 Microsoft To Do 式清单步骤（增改删、勾选完成） |
| POST/GET/PATCH/DELETE /planning/lists | 自定义待办列表归集；删列表保留待办（变未分组） |
| POST /planning/focus、GET /planning/focus | 番茄钟专注会话：客户端计时、后端只记结果；完成的专注写时间线 `planning.focus.completed.v1` |
| GET /journal/overview?day=YYYY-MM-DD | 日期时间线与近七天统计 |
| POST /journal/reports?day=YYYY-MM-DD&kind=daily 或 weekly | 保存回顾快照 |
| GET /bridge/status、GET /bridge/devices | 桌面设备与任务概览、设备与策略清单（配对码端点只留给 CLI/脚本，客户端界面已不生成） |
| POST /bridge/tasks、GET /bridge/tasks?state=active、POST /bridge/tasks/{id}/stream | 指派（`idempotency_key` 去重）、任务列表、NDJSON 进度流（meta → delta* → done/waiting） |
| POST /bridge/tasks/{id}/cancel、/approve、/deny、/input | 取消、审批表态、追加指令 |

桌面链路复用 Agent 对话的同一套 NDJSON 传输与游标口径，不另起一套事件词表；进度事件的 `kind` 白名单与前端标签表见 `features/desktop/desktop_labels.dart`。
`DELETE /bridge/devices/{id}` 与 `DELETE /agent/messages/{id}` 都返回 204 空体，shared/api 的请求层已按「成功且无返回体」处理。

请求发送 Cookie；登录之外的写入操作需 `X-CSRF-Token`（从 jwh_csrf Cookie 读取）。
前端 shared/api/client 已统一处理。没有有效会话返回 401，CSRF / 来源错误返回 403。
消息重试使用同一个 request_id；相同 ID 不同内容返回 409；整个消息与回复同事务提交。

模型扩展接口为 agent.public.ChatProvider。智能体框架统一使用 openJiuwen agent-core（Apache-2.0，
`github.com/openJiuwen-ai/agent-core`），采用分层模型配置：强模型（`LLM_STRONG_*`，深度规划与复杂推理）、
一般模型（`LLM_STANDARD_*`，日常对话）、多模态模型（`LLM_MULTIMODAL_*`，图片理解）三层，各层独立配置
`PROVIDER / API_KEY / BASE_URL / MODEL`，未单独配置的项回退通用 `LLM_*`。一层配置齐全才算接通，
缺项的层保持不可用，不静默降级；对话默认使用一般模型层，仅配置强模型层时回退强模型层。
对话层选择对用户无感知：默认 provider 逐消息自动路由，命中深度信号词（分析/为什么/对比/总结/
规划等）或消息过长走强模型层，日常对话走一般模型层；multimodal 层保留给图片输入，不参与文本路由。
API 层仍允许按请求显式指定 `model_role`（strong / standard / multimodal），选择未接入的层返回 400。
配置后 Agent 消息由 openJiuwen ReActAgent 处理（`LLM_MAX_ITERATIONS` / `LLM_TIMEOUT_SECONDS` 控制迭代与超时）。
回复前先保存并提交用户消息，模型在事务外调用网络服务，回复再用短事务保存；模型失败时回退规则模式
并在回复尾部如实标注。`/agent/status` 如实反映当前模式与三层接入状态（connected / active）。
Agent 会话始终只有一个，但消息接口是游标分页动态加载（`GET /agent/messages?limit&before`），
不会一次拉取全部历史。上下文窗口在后端分层组装（人设规则 / 用户称呼与当前时间 / 长期记忆 /
授权数据摘要 / 字符预算内的近期对话），用户不可见。长期记忆存于 `agent.memories`：每轮对话结束后
后台线程用一般模型层提取用户明确陈述的稳定事实（去重、强化时间戳），下轮自动注入；提取失败静默跳过，
不影响回复。客户端无消息时展示 Panel 首屏（问候 + 功能入口 + 建议开场），有消息后切换为聊天视图，
顶部可"查看更早"按页加载。
图片模态已接入：发送消息可携带 `image`（base64，限 JPG/PNG/WebP、4MB，同健康识图传输方式），
服务端经 media 模块落盘并挂到 `agent.messages.attachment_id`（已预留外键），本轮由多模态层
（`LLM_MULTIMODAL_*`）直接应答，人设与分层上下文与文本回合共用；失败诚实降级规则模式并标注。
图片回读用 `GET /agent/images/{id}`（JSON base64，仅限本人资产）；客户端输入框照片按钮选图、
预览可移除，气泡内渲染缩略图，纯图片消息用占位文本落库。
流式回复已接入：`POST /agent/stream`（NDJSON：meta → delta* → done | stopped | error），
OpenAI 兼容层真 token 流式（SSE），规则层整段下发；模型失败在同一段流里诚实降级并标注。
`POST /agent/stop` 幂等中断（进程内事件，在增量间隙生效；多实例部署不跨进程）；
零事件时客户端自动回退一次性 `POST /agent/messages`。长按自己的消息可取回原文重新编辑
（`DELETE /agent/messages/{id}` 连同其回复一并删除）。
业务工具已注册到同一 openJiuwen ReActAgent：23 项工具覆盖授权查询、知识检索、待办/列表/步骤、
饮食/运动/自报心情、番茄钟与页面导航、称呼和偏好。写工具生成待确认操作卡，
经确认、所有权/授权/有效期/业务版本检查后执行，并记录审计及时间线；重复确认不重复写入。
心情文字不会自动转成评分。番茄钟由客户端实际运行，不伪造完成记录。
模型日记/周记、偏好与 worker 的行为见 [交付记录](tasks/agent-tools-reflections.md)。
规则回复不会把“收到消息”当作“已经执行业务操作”。登录页已提供无需外部验证的公开注册，注册成功直接登录；找回密码和校园 SSO 尚未接入。

## 本地启动与安全边界

`docker compose up -d --build` 会按 DB → 迁移 → 本地账号初始化 → API → Web 启动。
BOOTSTRAP_LOCAL_ACCOUNT=true 且 APP_ENV=development 才自动初始化；已存在的账号/密码不被重置。
密码使用带随机盐的 scrypt，DB 仅存哈希；会话和 CSRF 令牌在 DB 也只存 SHA-256 摘要。
Cookie 为 SameSite=Lax，会话 HttpOnly；写请求校验来源与会话绑定的 CSRF 值。
实现参考 [OWASP 密码存储](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
与 [会话管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

当前 Docker 已支持从仓库自动构建 Web 并通过 0.0.0.0 提供 HTTP 访问，APK 由独立 `downloads/` 目录提供，默认不初始化示例账号。公网配置与单独上传 APK 见 [部署手册](runbooks/server-deployment.md)。正式开放时替换已知默认密码、配置 HTTPS / Secure Cookie、
最小 DB 权限、备份与额外的边缘限流；账号失败锁定不能替代完整的网络层限流。
