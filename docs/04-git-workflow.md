# Git 工作流程

## 单人日常开发

默认一人串行推进，直接在 main 实现、提交并按会话授权推送，日常本地和远程只保留 main，不为每项任务创建分支。当前工作区、Compose 项目与开发数据库可复用。
只有多个会话同时写代码时才使用独立 clone / worktree、Compose 项目、端口及数据库；首次 worktree 前先建立基线提交。
保留已有改动，开工先检查 git status 和最近提交，不覆盖其他任务。

## 及时提交

首次开发先保存现有基线。完成一个可验证阶段就本地 commit；切换任务、大范围重构或结束会话前保存检查点。
检查点尚未通过验证时，在提交说明和交付中明确记录；不把暂存或未提交文件当成备份。
提交前检查 diff，按任务选择文件；.env、密钥、数据库卷、上传图片、备份和用户数据不入 Git。
提交格式 type(scope): 描述，type 使用 feat/fix/docs/refactor/test/chore/ci。

```powershell
git status --short
git switch main
git fetch origin
# 有远程更新时先整合，保留已有工作区改动
# 实现并运行相关验证
git diff --check
git add <本任务文件>
git commit -m "fix(web): align layout with V8 reference"
```

本地阶段提交已由日常“及时 Git”约定授权；当前会话已授权直接推送 main。其他会话的 push 和发布仍按当时授权执行。
未配置远程时继续本地提交，并在交付中说明；不擅自创建远程仓库。

## 整合与合并

合并前基于最新 main 验证受影响场景，由人验收用户行为；单人不要求另一位开发者确认。
已配置远程与 CI 时遵守已有分支保护和 PR 规则；没有远程时不虚构 push 或 CI 结果。
main 不强推，不覆盖发布标签；共享分支不 rebase 或强推。
推送成功并核对远程 main 后，用 `git branch -d <已合入分支>` 清理本地临时分支；远程临时分支也仅在确认其提交已合入 main 后删除，再执行 `git fetch --prune`。未整合分支先保留并整合，不用强制删除掩盖遗漏。

冲突由编码 Agent 理解双方功能后整合，不盲选 ours/theirs。
锁文件先整合依赖再重新生成；契约先整合后端模型再导出。
SQL 保留已发布迁移，只追加修复；冲突仅调整未发布迁移并验证回放。
公共代码修改后验证健康、计划、Agent 和「我的」中受影响的场景。
