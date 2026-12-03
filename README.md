# 交我衡

Agent 主导的个人学习与健康生活助手。原型见 `UI/jiawoheng-ui-v8-source/jiawoheng-ui-v8/`。
当前主客户端迁移为 Flutter，目标为 Android 与 Web；iPhone 暂不做。已有公共功能接通数据库，健康与计划完整业务仍在开发。

技术栈：Flutter 3.50.0（Android / Web）/ Python 3.13 + FastAPI + Psycopg 3 /
PostgreSQL 16 / Docker Compose。后端是按业务隔离的模块化单体，前后端用 OpenAPI 统一契约。

开发方式：默认单人按任务推进，编码 Agent 完成实现与联调，人负责目标与验收；每个可验证阶段及时本地 Git 提交。UI 以 V8 原始页面、样式与预览为准。
详见 [任务推进](docs/03-work-breakdown.md) 和 [编码任务模板](docs/templates/agent-task.md)。

## Android 与 Flutter Web

客户端位于 [apps/client](apps/client/README.md)。使用 Flutter 3.50.0，执行 `flutter pub get`、`flutter build web --no-web-resources-cdn` 和 `flutter build apk --debug`。
根目录执行 `sh start.sh`，默认使用国内镜像在 Docker 内构建 Flutter Web 并启动全部服务，打开 http://localhost:5174（端口以 `.env` 为准）。已有 Web 产物可用 `sh start.sh --prebuilt` 跳过 Web 构建；只启动后端用 `--api-only`。这些命令均不构建 APK。
APK 为 `apps/client/build/app/outputs/flutter-apk/app-{debug,release}.apk`，可安装到 Android 7.0+ 手机。
客户端默认后端是 `http://localhost:5174`（明文 HTTP，正式包仅白名单放行该来源），部署真实后端时用 `--dart-define=API_BASE_URL=...` 覆盖。
调试包登录页可设置服务器地址；真机调试可连接同一局域网电脑的 `http://电脑IP:5174`。
手机浏览器访问时，在 .env 的 `MOBILE_ALLOWED_ORIGINS` 中加入精确来源地址，然后重建 API 容器；原生 APK 不发送浏览器 Origin。
iPhone、正式发布签名和公开 HTTPS 部署暂不交付。React 原型页面的服务已下线，`apps/web` 源码保留为迁移参考，不再对外提供。

## 后端启动

服务器从仓库拉取 main 或上传源码包后，替换自己的 `.env`，执行 `sh start.sh`；后续更新执行 `sh restart.sh`。Flutter、Dart、Python 与 Debian 依赖默认使用国内镜像，Docker 镜像仓库可在 `.env` 单独配置。设置 `PUBLIC_ORIGIN` 为实际访问来源，Web 默认监听 `0.0.0.0:5174`，API 经 Web 的 `/api/` 对外提供。登录页支持直接公开注册，无手机号、邮箱或验证码。
APK 本地运行 `python scripts/package_release.py --apk-only` 构建，将 `dist/android/jiawoheng.apk` 单独上传服务器的 `downloads/jiawoheng.apk` 即可下载，APK 不进入 Git。完整步骤见 [服务器部署与 Android 下载](docs/runbooks/server-deployment.md)。

1. 阅读 [文档目录](docs/README.md)、[任务与验收](docs/03-work-breakdown.md) 和 [Git 协作](docs/04-git-workflow.md)。
2. 启动 Docker Engine / Docker Desktop，使用 Docker Compose v2.20+。
3. 根目录执行 `sh start.sh`（Linux、macOS、WSL 或 Windows Git Bash）。脚本在缺少 `.env` 时从 `.env.example` 复制，保留已有配置，构建 Web、启动数据库、迁移、API 和后台任务，等待服务就绪后输出地址。本机无需 Python、Node、Flutter 或 Android SDK；`--prebuilt` 使用上传的 `apps/client/build/web`。
4. 登录页点击「没有账号？注册」，注册后直接进入。新部署默认不创建示例账号；已有账号不受影响。本地开发可显式启用 `BOOTSTRAP_LOCAL_ACCOUNT=true` 初始化 `jiaowoheng` / `jiaowoheng`。
5. 可选：填充一套演示数据（一周健康记录 + 本月待办 + Agent 对话，幂等可重复执行）
   `../.venv/Scripts/python.exe scripts/seed_demo_data.py`（默认写 http://127.0.0.1:18000）。
6. API 文档默认 http://localhost:8000/docs ，端口以 .env 为准。

默认端口：Flutter Web 5174、API 8000、PostgreSQL 55432。Flutter Web 绑定所有网卡以支持局域网手机访问，API 和数据库仅绑定本机。
PowerShell 可通过 Git Bash 执行上述脚本。直接执行 `docker compose up` 不会构建 Web，首次部署请使用 `sh start.sh`。
查看状态用 `docker compose ps -a`，排错用 `docker compose logs --tail=100 api migrate worker db`。

停止和重启（同样在 Git Bash / WSL 等 Shell 执行）：

```sh
sh stop.sh                 # 停止全部服务，保留容器、数据库和上传文件
sh restart.sh              # 重启全部服务，应用代码、Web 产物与 .env 改动
sh restart.sh --api-only   # 只重启后端服务
```

重启复用启动脚本的迁移和就绪检查，强制重建容器，保留数据卷。PowerShell 可用 `docker compose stop` 停止；如需删除容器和网络，可执行 `docker compose down`，仍保留数据库卷。
示例密码仅用于本地；修改密码请使用 URL 安全字符，或同步对 DATABASE_URL 中的密码做 URL 编码。
应用初始账号的哈希种子在 `database/seeds/development.sql`；仅 development + BOOTSTRAP_LOCAL_ACCOUNT=true 自动导入。数据库连接账号与应用登录账号独立。

## 当前交付范围

- 已实现：数据库账号登录/注销、会话与 CSRF、资料与偏好/授权保存、Agent 规则对话及消息持久化、按日时间线、七天图表和手动回顾快照；待办创建/分页查询与时间线联动。
- Flutter 客户端：森林绿主题、全屏应用布局、底部四入口与全局 Agent 输入、安全区和键盘避让；登录、Agent、待办、个人档案与设置均使用真实后端接口。
- 待实现：完整日历/待办管理/专注/提醒、健康记录、碳估算、真实大模型、Agent 业务确认执行、图片上传、自动周报与外部集成。
- 本地 Docker 已可运行；上线需更换默认密码、禁用默认账号初始化并补齐 HTTPS、最小权限与运维。功能与图表口径见 [公共功能说明](docs/08-common-features.md)。
- 原始 UI 文件保留，开发骨架没有声称完成 V8 的全部交互。

## 目录

```text
apps/client/               Flutter Android / Web，app / features / shared
apps/web/                  React 迁移参考（源码保留，服务已下线）
apps/api/                  FastAPI，core / modules/<业务>/<四层>
apps/worker/               后台任务设计预留
packages/contracts/        后端导出的 OpenAPI 与生成的 TS 类型
packages/design-tokens/    跨端设计 token 预留
database/migrations/       Git 管理的追加 SQL 迁移
database/seeds/            开发账号种子（仅本地可选初始化）
database/queries/          经评审的排查 SQL
infra/                     Dockerfile、Nginx
scripts/                   契约导出、架构检查、迁移创建
docs/                      架构、分工、协作、数据、验收与运维
.github/                   CI、PR / Issue 模板、代码归属
UI/                        原始产品设计参考
```

本地开发与验证命令见 [开发指南](docs/02-development.md)。

## 开源协议

本项目以 [PolyForm Noncommercial License 1.0.0](LICENSE) 发布：仅允许个人学习、研究与公益等**非商业用途**的使用、修改与再分发，**任何商业用途均不授权**（包括但不限于销售、付费服务、商业产品集成等盈利目的使用）。再分发时必须保留本协议并在用户界面或文档中注明来源。如需商业授权，请与项目作者另行协商。
