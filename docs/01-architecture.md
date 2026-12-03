# 架构与边界

## 产品约束

一级入口固定为 Agent、健康、计划、我的。健康和计划可脱离模型独立工作。
Agent 只能提出候选；写业务数据必须由用户确认，经相同业务用例执行。
日程安排不代表实际出席；缺失健康记录不代表没有发生。
能量与碳排量展示来源、单位、区间和估算状态，心理自评不用于诊断。

## 结构

```mermaid
flowchart TD
  CLIENT[Flutter Android / Web] --> API[FastAPI 路由与身份依赖]
  API --> IAM[identity / media]
  API --> PLAN[planning]
  API --> HEALTH[health / carbon]
  API --> AGENT[agent 编排]
  API --> BRIDGE[bridge 设备/任务/事件]
  BRIDGE <-->|WS 或 HTTP 长轮询| DESKTOP[桌面连通器 Go 单二进制]
  DESKTOP -->|stdio 行式 JSON| CLI[本地编码 Agent CLI]
  UI[桌面界面 Electron 四页] <-->|127.0.0.1 控制口| DESKTOP
  AGENT -->|确认后的公开用例| PLAN
  AGENT -->|确认后的公开用例| HEALTH
  PLAN --> JOURNAL[journal 时间线]
  HEALTH --> JOURNAL
  IAM --> DB[(PostgreSQL 模块 schema)]
  JOURNAL --> DB
  PLAN --> DB
  HEALTH --> DB
  AGENT --> DB
  BRIDGE --> DB
  DB -. outbox，后续实现 .-> WORKER[worker / integrations]
```

当前登录/会话/设置、Agent 对话（openJiuwen ReActAgent 大模型或规则模式）、时间线与七天统计及回顾快照、
待办与健康手工记录写入时间线、手机把待办指派给桌面 Agent 并回收进度均已贯通；
图中的碳业务写入、Agent 工具执行和 worker 仍是后续方向。
桌面连通器是独立 Go 二进制（`apps/desktop-bridge`），不是 API 的一部分：云端只存设备、任务与事件事实，
能不能跑、跑在哪个目录、要不要先确认全由本机配置决定。它上面的 Electron 界面（`apps/desktop-ui`）只是窗口与请求代理，
状态、闸门、配置写回这些判定都留在 Go 里，同一套动作命令行也能做。
一个 API 部署单元、一个数据库，避免小团队先承担微服务部署与分布式事务成本。
后台耗时任务后续独立进程部署，复用 application 层。

## 开发方式与产品 Agent

默认单人按任务完整实现，健康、计划是业务边界，不对应人员分工。
Agent、「我的」、身份、附件及运行框架统一复用并按需完善。
人决定目标和验收，编码 Agent 完成适配与联调，详见 [任务推进](03-work-breakdown.md)。

底层仍复用统一前端 API、模型端口与工具协议，业务规则由公开用例维护。
当前已提供 Agent 消息 API、ChatProvider 模型端口；智能体框架统一使用 openJiuwen agent-core，
配置环境变量后由 ReActAgent 生成回复（模型在事务外调用，失败回退规则模式）；
健康/计划工具注册与修改业务的确认执行仍待接入。
AGT-00 的剩余内容随功能完善，不单独分配核心负责人。详见 08-common-features.md。

## 模块所有权

| 模块 | 拥有的数据 / 规则 | 对外能力（待办示例以外待开发） |
| --- | --- | --- |
| identity | users、credentials、sessions、consents；设置与权限 | 验证身份、读偏好、验证授权 |
| planning | events、tasks、focus_sessions、reminders | 查询约束、创建/修改日程和待办、提醒 |
| health | meals、exercises、checkins | 确认饮食、手工记录、按日查询 |
| carbon | factors、activities | 按版本因子估算；不重复拥有 Meal |
| agent | messages、suggestions、action_logs | 候选、确认、忽略、可追踪执行 |
| bridge | devices、pair_codes、task_runs、task_events、task_artifacts、task_links、device_connections | 桌面设备配对与吊销、任务下发与状态机、事件/产物存储、手机与桌面两条绑定 |
| journal | life_events、reports | 追加生活事件、日报周报读模型 |
| media | assets，图片字节在对象存储 | 上传验证、所有者校验、签名访问 |
| integrations | connections，外部令牌只存凭据引用 | SSO/课表/设备供应商适配 |
| core / platform | 配置、DB、事件基础类型、outbox | 基础设施，不放业务决策 |

`bridge` 不 import 任何其他模块：与待办/时间线的关联只存 `origin_ref` 与 `task_links.ref_id`，写回业务必须等用户确认并走对方 `public.py`。

禁止跨模块直接查询或写入其他模块表。跨模块只 import 对方 `public.py`，传递明确 DTO。
依赖方向：agent → planning/health/carbon/identity/media；health → carbon/media/journal；
planning → journal；carbon → journal；journal 不反向导入业务模块。
表间外键是完整性约束，不授予跨域 SQL 权限；身份、附件关联使用复合外键避免跨用户引用。
当前隔离主要靠代码边界与查询条件，数据库尚未配置模块角色或 RLS。

## 客户端平台

正式客户端为 `apps/client` Flutter，当前支持 Android 与 Web，iPhone 暂不交付。
React `apps/web` 保留为迁移参考；不复制后端业务服务。决策见 [ADR 0002](adr/0002-flutter-client.md)。
Android 使用安全存储中的来源隔离会话，Web 使用同源 Cookie，均携带既有 CSRF 校验。

## 后端四层与前端边界

- presentation：FastAPI 路由与参数校验，调用 application，不写 SQL。
- application：用例、流程、事务协调；复杂能力以端口注入。当前简单示例调用仓储适配器，后续按需抽 Protocol。
- domain：纯业务规则与值对象，不依赖 Web / DB。Pydantic 用于示例数据模型。
- infrastructure：本模块仓储与外部服务适配器，SQL 必须参数化。

前端 `app` 只组合页面、路由和全局 provider；`features/<模块>` 拥有业务组件、请求、hooks；
Flutter 跨 feature 只从对方 `public.dart` 导入；保留的 React 使用 `index.ts`。`shared` 只容纳无业务的 UI、请求客户端、时间和样式工具。
全局请求集中到 shared/api；业务响应类型使用生成契约，不手工复制后端字段。
避免中央巨型 store，服务端业务数据按 feature 管理，表单草稿就近管理。

## 关键一致性

1. 请求建立一个 DB 连接和事务；应用用例调用仓储以及 journal 公开接口，任一步失败全部回滚。
2. 当前时间线同步写入，立即一致；后续异步通知/模型任务使用同事务 outbox。
3. 外部请求在事务外执行，模型输出先保存候选；确认时校验偏好、所有权、有效期、目标 version。
4. Agent 确认状态通过条件更新 / 行锁转换，Idempotency-Key 加用户唯一约束防重；冲突返回 409 重新确认。
5. 固定日程不可由 Agent 改动；用户忽略要留痕并用 trigger_key 抑制重复建议。
6. 撤销/更正应产生修正事件，更新对应报告投影，不能让旧估算继续作为实际数据统计。

Agent 已实现候选提案、确认时行锁与业务版本校验、幂等执行、审计和同步事件；
报告生成通过组合根注入模型适配器，事务外调用模型后重查授权与修订指纹。
独立 worker 调度日记/周记，完整 outbox 消费与通知投递仍未实现，后续任务见 OPS-02。
读用户资料及健康数据前检查授权；关闭页面展示、撤销模型读取授权、删除历史是三种独立操作。

桌面执行的用户验收由 bridge → planning.public 调用同一待办更新用例，完成事件继续由 planning → journal 产生；bridge 只保存执行、关联及验收决定，不直接写其他模块表。见 docs/tasks/bridge-workspace.md。
