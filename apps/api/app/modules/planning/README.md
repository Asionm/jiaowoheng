# 计划模块

功能归属：计划功能线；范围：日程、待办、专注、提醒。

- `domain/`：实体、值对象、纯业务规则；不引用 FastAPI 或数据库。
- `application/`：用例、事务边界、端口；不直接写 SQL。
- `infrastructure/`：本模块 SQL 仓储和外部适配器。
- `presentation/`：路由、请求与响应模型；不包含业务规则。
- `public.py`：其他模块唯一导入入口；优先复用 core 中的契约。

已实现第一阶段与 To Do 增强：待办创建、编辑、完成、重开与取消（PATCH，乐观锁
version，冲突 409）、星标重要、清单步骤（`planning.task_steps`，含列表步骤进度）、
自定义列表归集（`planning.task_lists`，tasks.list_id；删列表保留待办）、
番茄钟专注会话（客户端计时，`POST /planning/focus` 只记结果；完成的专注写
`planning.focus.completed.v1` 到时间线）、按到期时间区间查询与状态过滤；
完成/重开写 journal 事件（`planning.task.completed.v1` / `planning.task.reopened.v1`）。
`GET /planning/summary` 给计划页右上角徽标与首页紧急项用：一条 SQL 里按 `status='pending'`
数出 `open_today / overdue / important_open / unscheduled`，日界取
`identity.users.timezone` 的自然日（与到期建议同一口径），不按 UTC 也不按设备时区。
逾期只算严格早于今天 00:00 的到期时间；`important_open` 不看日期，与客户端「重要」
分页的过滤一致；`due_at IS NULL` 才算未排期。四个桶会重叠，别相加当总量。
固定日程（planning.events）与提醒（planning.reminders）的表结构已预留，接口属于第三阶段；
Agent 查询与调整计划属于第二阶段。
认领、接口、验收见 `docs/03-work-breakdown.md`。

公开用例补充清单结构读取、可用名称建议和批量导入。灵感页及 Agent 共用同一个导入流程，
在当前事务中创建列表、待办与步骤，任务默认待完成且无截止日期，实际创建写入原有时间线。
