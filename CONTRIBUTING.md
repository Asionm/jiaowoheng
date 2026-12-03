# 开发入口

默认单人按用户目标推进，不设功能线认领。先读 [任务与验收](docs/03-work-breakdown.md) 和 [Git 流程](docs/04-git-workflow.md)。
任务分支完成实现、联调与阶段验证，并及时本地提交。串行开发可复用工作区，只有并行会话才隔离环境。
使用 [任务模板](docs/templates/agent-task.md) 说明目标与验收；公共能力统一复用，保留模块边界和 SQL 历史。
UI 以 UI/ 中 V8 原始页面、样式与预览为准。人验收行为，push、PR 和合并按授权执行。
