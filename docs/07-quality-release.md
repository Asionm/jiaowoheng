# 质量、发布与完成定义

## PR 完成定义

业务验收通过；权限与数据校验在后端；有空/错/加载态；业务联动有事务；
契约、迁移、文档随实现更新。纯样式/文案变更不要求机械添加单元测试。
新增用例至少验证成功路径及实际风险：越权、非法时间/区间、版本冲突、重复执行或事务失败。
健康与计划必须在禁用 Agent 后可用，任何演示/估计数据必须明确标注。

默认单人按任务验收；编码 Agent 完成相关 Agent、「我的」和底层实现与调试。
公共代码冲突由编码 Agent 整合，不要求人逐项审批技术修改；共享改动要验证其他受影响功能仍正常。
人按用户场景验收功能结果，单人无需额外开发者确认。交付说明区分实际验证与未执行检查，并列出未实现行为。
发布仍按下方步骤执行。

## 自动检查

backend：Ruff、模块边界、pytest、全量 SQL 回放、重复执行迁移、约束与事务回滚集成测试。
frontend：npm ci、类型检查、Prettier、构建。
契约：后端导出 OpenAPI 和 TS 类型后，与已提交文件 diff。
架构脚本检查后端跨模块 import 与前端跨 feature 的公开入口；不是完整静态安全证明，SQL 所属仍需评审。

当前尚无全量浏览器 E2E；INT-01 负责基于 V8 评审脚本补充。
合主干前 CI 必须全部通过；仓库分支保护需要维护者手动启用。

## 版本号规范

应用版本号采用语义化三段式 `MAJOR.MINOR.PATCH`（x.y.z），唯一来源是 `apps/client/pubspec.yaml` 的 `version: x.y.z+build`：

- **MAJOR**：不兼容变更——账号体系、本地数据结构、服务端契约的破坏性改动，旧版无法继续正常使用。
- **MINOR**：新增功能或既有能力的明显扩展。
- **PATCH**：缺陷修复、文案与样式调整。
- `+build` 是 Android 的 `versionCode`，只需单调递增，不参与「是否新版本」的比较与展示。

判定规则只有一个：客户端比较本机 `versionName` 与服务端发布清单的 `latest_version`（`compareVersions` 只比 x.y.z，忽略 build 号）。因此**只升 build 号不发版，用户会看到「已是最新」**。

每次发布客户端新版本，按顺序做四件事，缺一不可：

1. 升 `apps/client/pubspec.yaml` 的版本号（x.y.z 按上面规则递增，build 号 +1）。
2. 更新 `apps/api/app/modules/about/content/app_release.json`：递增 `latest_version`，并在 `changelog` 顶部追加该版本条目（`released_at` 用真实日期）。
3. 打 release APK 并上传到服务器 `downloads/jiawoheng.apk`（覆盖同名文件）。
4. 服务器上覆盖 `downloads/app_release.json`（api 容器只读挂载的那份；文件一改即生效，无需重建镜像）。

三处版本号必须一致：`pubspec.yaml` 的 versionName、`app_release.json` 最新 `changelog` 条目的 `version`、APK 实际的 versionName；`latest_version` 永远等于最新已发布版本。`min_supported_version` 表示仍可正常使用的最低版本，必须 ≤ `latest_version`，只在最低版本之后再发过版本时才递增；目前客户端尚未用做强升拦截。

禁止事项：只改 build 号不升 x.y.z；发布后回退 `latest_version`（撤包需在 changelog 注明）；手工改动 APK 产物后未同步清单。Web 端版本随页面资源发布、刷新即更新，不依赖 `latest_version`；服务端内容（功能介绍、日志文案）热更新与版本发布无关，见 [部署手册](runbooks/server-deployment.md)。

## 发布检查顺序

1. 账号登录已接入；上线前禁用默认账号初始化、更换默认密码、接入 HTTPS / Secure Cookie、最小 DB 权限、备份和监控。
2. 在测试环境恢复最近备份、先验证迁移与旧代码兼容，执行权限与联动验收。
3. 构建并标记不可变应用镜像；当前基础镜像仅锁主版本，上线前固定 digest 并记录更新策略。
4. 备份生产数据库并验证文件可读，单次迁移作业成功后再更新 API/worker/Web。
5. 检查 readiness、创建与查询、队列积压、错误率；记录版本、迁移清单、操作者和时间。

当前 compose.yaml 支持仓库源码部署：Docker 自动构建 Flutter Web，对外 Web 默认监听 0.0.0.0，提供公开注册，APK 独立挂载且不入 Git。服务器只需 Docker 和 `.env`，见 [部署手册](runbooks/server-deployment.md)；TLS、外部存储和告警仍由部署环境负责。
应用回滚到兼容当前 schema 的上一个镜像；SQL 用新增修复迁移向前修复。
数据恢复必须在单独数据库验证并确认丢失窗口后，由运维按备份手册操作。
