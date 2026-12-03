# 开发指南

## 环境统一

Docker Engine + Compose v2.20+；本机开发使用 Node 22.12+、Python 3.13、Git。
Windows PowerShell 执行本文命令；不要使用机器自带的旧 Node 16 构建当前前端。
仅需要演示时使用根 README 中的完整 Docker 启动步骤。

## Flutter Android 与 Web

正式客户端在 `apps/client`，当前使用 Flutter 3.50.0 / Dart 3.14 与完整 JDK 21、Android SDK。
Android 与 Web 共享界面和接口适配，iPhone 暂不纳入交付。命令与真机连接说明见 [客户端 README](../apps/client/README.md)。
本机 SDK 装在 `D:/tmp/jwh-tools/flutter`（Flutter 3.50.0 / Dart 3.14.0，与 CI 的 `flutter-version` 一致），没进 PATH 时临时前置它再执行：
`set PATH=D:\tmp\jwh-tools\flutter\bin;%PATH% && flutter analyze`。`flutter doctor` 另确认 Android SDK 36、Chrome 与 JDK 齐备，Web 与 debug APK 都能本机构建。
Dart 依赖提交 `pubspec.lock`；生成响应模型需执行 `python scripts/export_dart_contracts.py` 再 `dart format`。
不要以 React 原型页面或仅构建 APK 代替真机验收。

## 原 React 与后端热更新开发

```powershell
Copy-Item .env.example .env
docker compose up -d db
python -m venv .venv
.venv/Scripts/python -m pip install -r apps/api/requirements-dev.txt
```

在 `apps/api` 目录运行以下命令（路径相对该目录）：

```powershell
../../.venv/Scripts/python -m app.migrate up
```

本机首次开发在 apps/api 设置 `$env:BOOTSTRAP_LOCAL_ACCOUNT='true'`，执行 `../../.venv/Scripts/python -m app.bootstrap` 初始化本地账号，再启动：

```powershell
../../.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

另一个终端在根目录：`npm ci`、`npm run dev`。Vite 的 `/api` 代理到 localhost:8000。
本机 Python 默认连接示例的 55432 数据库；改端口/密码后需在当前终端显式设置 `$env:DATABASE_URL`，
Python 不会自动读取根 .env。Compose 使用 .env 设置容器环境。
所有业务 API 已要求数据库会话，禁止增加客户端指定 user_id 的后门。账号/密码均为 jiaowoheng。
写请求携带 jwh_csrf Cookie 对应的 X-CSRF-Token；shared/api/client 自动处理。
API/Web 换端口时，服务端 ALLOWED_ORIGINS 也需包含实际浏览器来源；Compose 根据端口自动设置。

## 常用检查（根目录）

```powershell
.venv/Scripts/python scripts/check_architecture.py
.venv/Scripts/python -m ruff check apps/api scripts
.venv/Scripts/python -m ruff format --check apps/api scripts
.venv/Scripts/python -m pytest apps/api/tests
.venv/Scripts/python scripts/export_openapi.py
npm run api:types
npm run typecheck
npm run format:check
npm run build
```

数据库集成测试需设置 DATABASE_URL 指向**专用测试库**，详见 tests/integration。
CI 自动创建独立数据库，并执行迁移、回放、集成测试、契约一致性检查。

## 依赖与配置

前端只用 npm workspaces；提交根 package-lock.json，禁止混用 pnpm/yarn lock。
后端 requirements.in 是直接依赖范围，requirements.txt 是锁定版本。
修改后在干净 Python 3.13 虚拟环境安装并冻结依赖；dev 锁文件包含运行和测试依赖。
根 `requirements*.txt` 不作为入口，所有后端依赖统一在 apps/api。
不要把团队特定 registry 地址写入 lockfile。

当前 Docker 为构建后的运行环境，不挂载热更新源码。重建执行 `docker compose up -d --build`。
检查：`docker compose ps -a`、`docker compose logs api migrate`。
停服务使用 `docker compose down`，保留命名卷；删除卷会删除本地数据，禁止作为常规排障步骤。
