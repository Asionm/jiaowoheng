# 项目协作约定

修改前阅读 docs/README.md、docs/03-work-breakdown.md 与相关模块 README；原型以 UI/jiawoheng-ui-v8-source/jiawoheng-ui-v8/ 的 UI-SPEC.md、index.html、styles.css 和预览图为准，视觉验收需对照原型，不能只复用配色。
默认单人按任务推进，不设人员分工或功能线认领。健康、计划、Agent、「我的」及底层能力按当前目标统一完善。
人负责目标、优先级与功能验收，编码 Agent 负责完整实现、底层适配、联调与冲突修复。

## 按功能完成工作

每项任务按用户目标交付，覆盖需要的前端、后端、数据库、Agent 交互与「我的」联动。
为完成已授权功能，可直接修改所需公共文件、接口、依赖和注册入口，并同步契约、文档与调用方。
不要求逐个公共文件登记、串行认领或为正常技术适配另行请求批准；任务明确排除的范围仍须遵守。
共享已有公共实现，保留其他功能的行为；不要复制模型客户端、工具体系或时间线形成两套实现。
发生合并冲突时理解双方功能，完成整合并验证受影响场景，不能盲选 ours/theirs 或删除对方代码。
只有业务目标相互矛盾、需要改变产品范围或存在无法推断的需求时，才请求人决定。

## 保留的工程约定

按 docs/01-architecture.md 的业务边界组织实现，跨模块只导入 public.py，前端跨 feature 只导入 index.ts。
正式客户端使用 apps/client Flutter，当前目标为 Android 与 Web，iPhone 暂不交付；跨 Flutter feature 只导入 public.dart。apps/web React 暂留作迁移参考，不把原型展示壳作为手机端产品。
不把业务规则堆进 main.py、App.tsx 或 shared/core。SQL 只通过 database/migrations 追加，不改已发布迁移。
API 改动重新生成并提交契约；依赖统一 npm package-lock 与 Python requirements 锁文件。
Flutter 依赖单独使用 pubspec.yaml 与 pubspec.lock，Dart 响应类型从已提交 OpenAPI 生成，不手写第二套契约。
单人串行开发默认直接在 main 实现、提交并按会话授权推送，不为每项任务创建分支；推送成功后清理已合入 main 的临时分支，日常本地和远程只保留 main。可复用当前工作区、Compose 项目与数据库；只有并行写代码时才使用临时分支并隔离工作区、Compose 项目与数据库，完成整合和推送后清理。首次 worktree 前需已有基线提交。完成一个可验证阶段就及时本地 commit，切换任务或大范围修改前保存检查点；不强推 main，不删除尚未整合的提交。
保留工作区已有改动，不覆盖其他任务；提交、push、PR 按会话中的授权执行，main 合并仍按 Git 规则。
开发检查见 docs/02-development.md，冲突和合并见 docs/04-git-workflow.md。

## 交付

交付用户可验收行为、实际执行的验证、未完成项和兼容性影响；公共改动需验证相关功能未被破坏。
不将占位模块或模拟数据描述为已实现。任务模板见 docs/templates/agent-task.md。
