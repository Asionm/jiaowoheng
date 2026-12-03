# Windows EXE 与统一图标分发

目标：官网直接下载可双击的 Windows 连通器 EXE；Android、Web、桌面窗口与 EXE 使用同一品牌图标，发行包默认连接对应部署。

## 已交付

- Windows x64 便携包 `downloads/jiawoheng-bridge-windows.exe`，版本 0.1.1，内含 Electron 界面与 Go 引擎，无需解压、安装 Node 或手动启动引擎。官网按钮为「下载 Windows EXE」。
- 2026-11-23 同一文件名改为 NSIS 安装包（一键装到当前用户目录、不弹向导、不要管理员权限），标题栏显示版本号，并支持在应用内检查/下载/静默安装更新；桌面助手版本 0.1.5。细节见 apps/desktop-ui/README.md。
- 默认地址在打包时从 `--server-url`、环境 `PUBLIC_ORIGIN`、根 `.env` 顺序读取并规范化为 `/api/v1`；缺少部署配置会停止构建。已有用户配置与绑定仍优先。
- 当前构建地址 `http://localhost:5174/api/v1`。更换部署须重新构建，不会静默更改已绑定设备。
- Android 0.1.1+2 已重新构建并发布到原下载路径；关于页热更新版本号与产物一致。
- 图标统一采用绿色底、米白折线与橙色圆点。修正 PNG 生成器橙色的蓝色通道，使生成资产与 Android vector、Web SVG 一致。Windows 外层 EXE、窗口、独立托盘模式、Android launcher 和 Web/PWA 均包含品牌图标；托盘待审批时增加角标。
- Nginx 正确返回 EXE/APK 下载类型，缺失文件返回 404；发布不影响已有账号、设备绑定、任务或数据。

## 实际验证

- Go `go test ./...` 全部通过。
- Python 关于页与打包地址测试 10 项通过；相关脚本 Ruff 与 Electron 配置语法检查通过。
- Flutter 首页测试 4 项通过，Web 与 Android release 构建成功；实际 APK 元数据为 0.1.1、versionCode 2，启动图标资源与品牌几何、颜色一致。
- 双击路径启动最终单文件 EXE，在隔离本机数据目录检查登录窗口、内置引擎与默认服务器地址，测试结束关闭引擎与窗口。未使用真实账号或执行真实 Agent 任务。
- 提取最终 EXE 图标并目视核对；下载 HTTP 200、内容类型、文件长度与完整 SHA-256 均与本机构建产物一致；缺失下载 404；线上 Web 脚本与最终构建校验和一致。
- 2026-11-23 NSIS 静默安装在本机装到 `%LOCALAPPDATA%\Programs\jiawoheng-desktop-ui`，开始菜单有快捷方式，启动后连上生产并沿用原设备绑定；桌面 UI 更新逻辑 9 项测试通过（版本按段比数字、manifest 合法性、SHA-256 校验、退出批处理内容）。
- 2026-11-23 在本机走完一次真实升级：已装的 0.1.4 从生产 `downloads/bridge.json` 查到 0.1.5，界面按 400ms 刷新「下载中 x MB / 118.1 MB」，校验通过后退出，批处理确认旧进程已结束再静默安装，装完自动重开为 v0.1.5，临时安装包与批处理自身都已删除。
- 2026-11-23 顺带修掉日志页「Incorrect function」：本机 `logs/bridge.log` 是一个空目录，引擎打不开日志文件时只退回控制台输出，界面因此读不到；清掉该目录后日志恢复落盘，日志页显示 3 行真实记录。

## 边界

- 已更新本机 Compose 下载入口；远程 `localhost:5174` 由用户稍后部署，本次未修改远程实例。发行包继续使用此地址。
- Windows 包未配置代码签名；Android 沿用项目当前 release 的 debug 签名配置。
- Android 未进行真机安装验收。本次没有再次运行消耗配额的真实 Agent 任务。
- 产物在忽略目录 `downloads/`、`dist/`，源码、锁文件、构建配置与品牌资源纳入版本控制。
