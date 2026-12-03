# 文档导航

| 文档 | 解决的问题 |
| --- | --- |
| [01 架构](01-architecture.md) | 技术栈、模块边界、依赖与业务流程 |
| [02 开发](02-development.md) | 启动、调试、检查、生成契约 |
| [03 任务](03-work-breakdown.md) | 单人推进、实现顺序、验收标准 |
| [04 Git](04-git-workflow.md) | 分支、同功能协作、冲突与合并 |
| [05 数据库](05-database.md) | SQL 入 Git、迁移、种子、多人改库 |
| [06 接口](06-api-contracts.md) | API、错误、权限、事件和跨模块协作 |
| [07 质量](07-quality-release.md) | 完成定义、版本号规范、CI、发布和回滚 |
| [08 公共功能](08-common-features.md) | 登录账号、公共页面、图表口径与扩展入口 |
| [09 主动建议与回顾规划](09-proactive-suggestions.md) | 四个模块的出现时机与交互；当前已实现主页每日三问与 Android 到点通知、部分建议、模型回顾与工具，完整规划尚未全部实现 |
| [10 闪卡提案](10-flashcards-proposal.md) | 计划内学习入口、背书卡型、间隔复习与 Agent/回顾衔接（提案，未实现） |
| [12 桌面连通器](12-desktop-bridge.md) | 手机把待办指派给桌面编码 Agent：三段链路、通信协议、存储与分期验收 |
| [桌面连通器](../apps/desktop-bridge/README.md) | Go 单二进制的命令、配置、本机闸门与隐私边界 |
| [桌面界面](../apps/desktop-ui/README.md) | Electron 四页怎么起、怎么连本机连通器、边界在哪 |
| [编码 Agent 任务模板](templates/agent-task.md) | 如何给编码 Agent 说明目标与验收 |
| [任务登记](tasks/README.md) | 记录当前任务目标和验收进度 |
| [画像与清单推荐](tasks/portrait-recommendations.md) | 随机演示库、实际推荐算法、刷卡与采纳验收 |
| [Flutter 客户端](../apps/client/README.md) | Android / Web 环境、构建与会话适配 |
| [手机与手表演示素材](../demos/phone-watch/README.md) | HTML 实时交互、离线展示与演示截图 |
| [60 秒比赛短片分镜](../demos/competition-film-60s/README.md) | 三类校园用户的分镜图、台词、字幕和视频模型生成提示 |
| [30 秒首中尾关键帧](../demos/competition-film-30s/README.md) | 当前版本：一个可灵4.0任务、10张关键帧、紧凑叙事与完整上传包 |
| [手表待办录音](tasks/watch-life-capture.md) | 录音设置、计划待办附件、逐段转写及真机验收边界 |
| [录音待办缺陷复查](tasks/recording-todo-bugfix.md) | 同步、缓存、转写并发与上传中断的复现及修复 |
| [录音入口与项目导航](tasks/recording-project-navigation.md) | 原有四栏导航、本机模拟录音与转写演示 |
| [首页堆叠卡片](tasks/home-card-stack.md) | 首页卡片切换、模拟生活碎片与录音转写 |
| [ADR 0002](adr/0002-flutter-client.md) | Flutter 平台决策与迁移范围 |
| [ADR 0003](adr/0003-desktop-bridge.md) | 为什么桌面端要经过云端中继，而不是手机直连电脑 |
| [ADR 0001](adr/0001-modular-monolith.md) | 为什么采用这个框架 |
| [备份恢复](runbooks/database-backup.md) | 数据库备份与恢复步骤 |
| [服务器部署](runbooks/server-deployment.md) | 仓库拉取、仅配置 .env、Docker 构建 Web、公开注册与 APK 独立上传 |

产品行为参考：`UI/jiawoheng-ui-v8-source/jiawoheng-ui-v8/UI-SPEC.md`。
原型能力与正式需求不完全相同；本目录明确了正式实现约束。
需求或公共约定变化时，在同一个 PR 更新文档和契约；架构变更新增 ADR。
