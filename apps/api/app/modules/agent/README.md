# Agent模块

功能归属：公共能力，随健康与计划功能共同完善；范围：聊天、候选建议、用户确认、工具编排和审计。

- `domain/`：实体、值对象、纯业务规则；不引用 FastAPI 或数据库。
- `application/`：用例、事务边界、端口；不直接写 SQL。
- `infrastructure/`：本模块 SQL 仓储和外部适配器。
- `presentation/`：路由、请求与响应模型；不包含业务规则。
- `public.py`：其他模块唯一导入入口；优先复用 core 中的契约。

已实现消息持久化、幂等发送、授权回顾、规则回复与 ChatProvider 端口；智能体框架统一使用
openJiuwen agent-core（PyPI 包 `openjiuwen`）：配置环境变量后由 `OpenJiuwenProvider` 构建并运行
ReActAgent（见 `infrastructure/provider.py`），模型在事务外调用，失败回退规则模式并如实标注；
`/agent/status` 反映当前模式；流式回复已接入。
系统提示按层拼接，知识依据层之前有一层危机求助指令：是否求助由 `knowledge.help_seeking` 查词表判定、
不依赖检索成功，所以知识库不可用或判缺口时回复第一句仍是可执行的求助动作，号码只照依据复述（`docs/11` §7.1）。

业务工具统一在 `application/tools.py` 定义，复用健康、计划、档案与身份的
`public.py` 用例，并与已有知识检索共用 ReActAgent。`knowledge_search` 除问句本身还可以带本体锚点
（`concepts` 概念路径、`predicate` 结论类型、`scenes` 场景）：锚点只改召回与取向，不改缺口判定，
写错的取值会收到点名参数并列出合法清单（`docs/11` §8.7、§11）。`infrastructure/tool_runtime.py`
把同一目录注册成 openJiuwen LocalFunction，不复制模型客户端。查询检查数据授权；写工具只
保存关联本轮消息的候选。客户端明确确认后，行锁、有效期与业务版本检查通过才执行，业务写入、
执行日志与时间线在一个事务中提交。重复确认返回同一结果；取消生成或删除消息会关闭待确认候选。
每次工具调用（名称、参数、结果或被打回的原因）都记入 `agent.tool_calls`，容器重启、日志滚掉
之后仍能分清"模型根本没调用"和"调用了但参数不合约束"；参数校验的回话会点名违规字段并列出该
工具的合法参数，让 ReAct 下一轮自己改对。用户明确要求番茄钟（含助手追问时长后只回"20""确认"
这类短答案）而整轮没有任何提案时，`OpenJiuwenProvider` 只挂载 `start_focus` 再补一轮，时长仍由
模型从对话里取；补不出卡片就如实说明没有生成，不允许留下"已经开始计时"的回答。

`GET /agent/tools` 提供 JSON Schema；`POST /agent/actions` 是认证后的查询/提案适配入口，
外部编排也不能绕过确认。当前没有连接华为云 AI Shell，也没有开放任意系统命令。
`start_focus` 只返回客户端启动指令，Flutter 打开已有计时页，不能当作完成记录。
`record_checkin` 保留用户明确陈述的 `mood_note`，不凭语气猜评分或诊断。

主动提示通过 `/agent/briefing` 在 Agent 面板单卡出现，复用计划建议及其忽略状态；
遵守 proactive、计划数据授权、22:00—08:00 静默、新议题每天三次和两小时间隔。
`application/initiative.py` 是主页主动性的实现：`GET /agent/initiative` 一包返回智能体自己看到的现状（`_state`，
只用 `journal.overview` 的真实聚合，没记录就直说没记录）、主动提醒与关心（`notices`）、今日三问与明日预告。
主页正文说的是 `notices`：`deadline` 按"已过截止几天 → 今天到期 → 3 天内到期"写好具体句子（受 `agent_planning_access` 把关，最多三条），
`caring` 只说看得见的钟点与记录事实——23:00—04:59 提醒别熬夜，平时会记但断了 2—5 天时说一句"多少天没留下记录"，
一直没用过就不催；到期与逾期不重复写进 `_state`，同一件事实只说一遍。三问的钟点取
`journal.public.record_rhythm` 里本人近 28 个完整日的首末记录中位时刻，样本不足 4 天退回 09:00／14:00／20:30，
这是后续无感知画像的落点；`agent.inquiries` 的 `(user_id, local_date, slot)` 唯一约束保证一天只三问，
超过 6 小时未答按 expired，同一槽位连着三次"先不用"后静默 7 天。
总开关 `proactive` 关掉后既不问也不提醒，`proactive_questions` 关掉只是不问，该提醒的 ddl 照旧提醒。
选题一律选项优先：晚间那一句优先用今天真实事件的标题（`_keep_options`），取不到才退回通用说法；精力给 1–5 分；
只有完全没有可用事实（例如未授权读取计划）时才用 `prompt=text` 让用户自己写。回答本身总存在问询行里，
只有 `health_nudge` 在写入那一刻仍授权才补一条健康自报（评分或用户选中/写下的原话），不改计划状态、不猜诊断。
`plan`/`upcoming` 里的时刻供客户端登记系统闹钟使用，主页本身不显示排期。
`worker` 每 60 秒调 `scheduled_inquiries` 预排当天三问，客户端才可能在到点前把通知挂上系统闹钟。
日记模型适配器见 `application/reflections.py`，定时调度由 `app.worker` 负责。
跨模块统一的曝光预算、建议质量反馈与更多建议类型仍未完成；Web 与 iOS 没有后台投递通道。
接口与实际验收见 `docs/tasks/agent-tools-reflections.md`；主页三问与通知栏见 `docs/tasks/proactive-daily-questions.md`。

画像与清单推荐使用现有记忆、工具确认及模型端口。规则画像按来源授权提取，支持纠正与排除；
推荐采用真实相似度、同好采纳、反馈和时长排序，公共模板由至少十位授权贡献者的通用结构提炼。
随机数据、接口与刷卡采纳验收见 `docs/tasks/portrait-recommendations.md`。

聊天历史现通过 `Message.actions` 返回所属用户消息的全部操作卡状态，`parent_message_id` 将回复关联到原消息；只读历史会将已过期或延后的待确认项标注为 expired/deferred，不会执行操作。
`MessageInput.revises_message_id` 支持编辑重发和重新生成，校验本人用户消息后新建回合，原文和已执行结果保留，仅关闭原轮 pending 提案。`Message.revision_of` 保存关联；原请求 `request_id` 用于中断后幂等恢复。
迁移 `20261118183000__chat_message_revisions.sql` 追加回合修订关联。流式图片回合复用现有媒体存储和多模态入口，重放不重复上传；停止信号会在回复落库前检查并关闭待确认提案。
