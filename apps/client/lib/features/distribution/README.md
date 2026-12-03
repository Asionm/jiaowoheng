# 客户端分发

Web 登录页和「我的 → 设置」共用 `AndroidDownload`，Android 内隐藏。
通过同源 `/downloads/jiawoheng.apk` 下载，先 HEAD 检查，缺包或静态托管误回 HTML 时提示重试。
安装包由 `scripts/package_release.py --apk-only` 本地构建为 `dist/android/jiawoheng.apk`，单独上传服务器仓库的 `downloads/jiawoheng.apk`，Docker 只读挂载。目录和 APK 均不入 Git；Nginx 对下载目录单独返回 404，禁止 SPA 回退。缺包不影响 Web 注册和登录。
不新增业务 API、账号或数据库表；未登录也能下载。

通用下载函数在 `download.dart` 条件导出（Web 真下载，其它平台空实现）：
`downloadAndroid()` 下载 APK；`downloadWindowsBridge()` 下载 Windows 安装包：
`/downloads/jiawoheng-bridge-windows.exe`。它是 NSIS 一键安装包，双击即装到当前用户目录并打开桌面助手，包含 Electron 窗口和 Go 引擎，不要求解压 ZIP、选目录或管理员权限。

在 Windows 执行 `python scripts/package_bridge.py --node <Node22路径>`，默认从环境变量或根 `.env` 的 `PUBLIC_ORIGIN` 读取部署地址，也可用 `--server-url https://实际部署域名` 显式覆盖。每次重编引擎并写入该地址，不复用旧二进制的本机默认配置；已有设备绑定与用户配置不覆盖。产物和含部署地址、SHA-256 的 bridge.json 放在 downloads，并同步 Web 预览及 dist/desktop。bridge.json 的 `version` 同时是桌面助手应用内更新的判定来源：只覆盖安装包不改 manifest，老客户端看不到新版本；只改版本号不出包，客户端会去下载不存在的文件，两者必须一起上传。

Web、Windows EXE/窗口和 Android 使用同一套深绿底、米白折线、橙色端点几何。make_brand_assets.py 统一生成桌面 ICO/PNG、Web 图标和 Android 密度图；APK 实际启动图标为相同几何的 brand_icon.xml。发布前从真实 EXE 和 APK 核对图标。
