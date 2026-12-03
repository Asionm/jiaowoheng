# 从仓库部署服务器

服务器只需 Docker Engine + Compose v2.20+；不需要本机 Python、Node、Flutter 或 Android SDK。`sh start.sh` 默认在 Docker 内构建 Web 和后端，使用国内镜像下载依赖，不访问 GitHub、pub.dev 或 Google Storage。`mobile-web` 托管构建产物并把 `/api/` 反代到 API。启动、重启均不构建 APK。

## 首次部署和更新

日常只需拉取 main、上传自己的 `.env`，然后在仓库根目录执行：

```sh
sh start.sh               # 首次：国内镜像构建 Web、后端并启动全部服务
sh restart.sh             # 更新：重新构建并应用代码和 .env，保留数据库与上传文件
sh stop.sh                # 停止，保留数据
```

构建使用 Docker 缓存，源码改动不会每次重新下载 SDK。GitHub 仓库拉取本身仍需可达：服务器无法拉取时，在本机打源码包上传解压，或使用自己可访问的 Git 仓库；依赖换源不能解决 GitHub 仓库的连接。

也可本机构建 Web，上传到服务器 `apps/client/build/web` 后使用 `sh start.sh --prebuilt` / `sh restart.sh --prebuilt` 跳过 Web 构建。本机构建方式（二选一）：

```sh
# 已有本机 Flutter SDK
sh -c "cd apps/client && flutter build web --release --no-web-resources-cdn"
# 或连同 APK、服务器包一起出，产物同步到 dist/web
python scripts/package_release.py --flutter D:/tmp/jwh-tools/flutter/bin/flutter.bat
```

将 Web 产物单独上传后，运行：

```sh
sh start.sh --prebuilt
```

`--prebuilt` 下产物缺失会直接报错。只改后端可用 `sh restart.sh --api-only`。`--web` 和 `--build-web` 均为默认构建行为的别名；直接 `docker compose up` 不会运行 Web 构建器，首次部署请使用脚本。

`demos/phone-watch/` 的HTML与截图仅作用户本地演示，不上线。发布脚本从 `dist/web` 排除 `phone-watch-preview.html` 和 `recording-todo-demo.html`；若人工上传 `apps/client/build/web`，也必须排除这两个本地预览文件。本地HTML与演示服务保留。

服务器配置集中在 `.env`：

| 配置 | 用途 |
| --- | --- |
| `PUBLIC_ORIGIN=http://localhost:5174` | 浏览器实际访问的完整来源；改为自己的 IP/域名及端口，无路径和末尾斜杠 |
| `WEB_BIND_HOST=0.0.0.0` | Web 监听所有网卡，支持外网访问 |
| `MOBILE_WEB_PORT=5174` | 对外 Web 端口；API 也通过此端口的 `/api/` 提供 |
| `POSTGRES_PASSWORD` | 数据库密码，使用 URL 安全字符；已有数据库密码须与库内密码一致，不能只改环境变量 |
| `BOOTSTRAP_LOCAL_ACCOUNT=false` | 新服务器不创建示例账号，用户直接注册；不会删除已有账号 |
| `LLM_*` | 沿用原有模型配置 |

`API_BIND_HOST`、`DB_BIND_HOST` 默认 `127.0.0.1`，用于服务器本机维护；公网请求统一经 Web 反向代理，Android 也使用 Web 地址，无需另开数据库端口。额外手机局域网来源仍可填写 `MOBILE_ALLOWED_ORIGINS`。
防火墙和云安全组需放行 Web 端口。当前支持 HTTP 直连；如前置 HTTPS 反向代理，填写 HTTPS 的 `PUBLIC_ORIGIN`，并设置 `COOKIE_SECURE=true`。TLS 证书不由此 Compose 管理。
默认源已在 Compose 和 Dockerfile 中设置，旧 `.env` 没有这些键也会生效；如果旧配置显式填写官方源，需删除这些旧键或按 `.env.example` 改成国内地址：

| 配置 | 默认国内源 |
| --- | --- |
| `FLUTTER_GIT_REPO` | `https://gitee.com/mirrors/flutter` |
| `PUB_HOSTED_URL` | `https://pub.flutter-io.cn` |
| `FLUTTER_STORAGE_BASE_URL` | `https://storage.flutter-io.cn` |
| `PIP_INDEX_URL` | `https://pypi.tuna.tsinghua.edu.cn/simple` |
| `DEBIAN_MIRROR` | `https://mirrors.tuna.tsinghua.edu.cn` |

Flutter 镜像依据 [Flutter 中国网络文档](https://docs.flutter.cn/community/china/)。构建只改容器内锁文件的托管地址，保留依赖版本及 SHA-256，并通过 `--enforce-lockfile` 校验。
Docker 基础镜像默认也走国内 [DaoCloud 镜像站](https://docs.daocloud.io/tf/community/mirror/)，无需访问 Docker Hub，也不需要修改 Docker daemon：

```dotenv
PYTHON_IMAGE=m.daocloud.io/docker.io/library/python:3.13-slim
POSTGRES_IMAGE=m.daocloud.io/docker.io/library/postgres:16-alpine
NGINX_IMAGE=m.daocloud.io/docker.io/library/nginx:alpine
```

如果服务器到上述镜像站的网络也不通，可在 `.env` 改成自己的可用镜像仓库，或在可联网机器 `docker save` 后上传服务器 `docker load`，并把这三项设置为导入的镜像名。Web 构建器复用 Python 基础镜像，不额外拉取 Alpine。

## 公开注册

登录页点击「没有账号？注册」，填写账号、密码和可选昵称，无需手机号、邮箱、验证码或人工审批。账号为 3–64 位字母、数字、下划线、点或横线，首位不为点或横线，不区分大小写；密码为 8–256 位且不能全为空格。注册后直接登录，新用户的 Agent 健康/计划数据读取授权默认关闭。
注册使用现有用户、凭据和会话表，无需额外手工 SQL。

## APK 本地打包、独立上传

APK 和上传目录均不进入 Git。首次拉仓库后 `downloads/` 是空目录，Web 仍可正常使用，下载按钮会提示安装包暂不可用。
本地在仓库根目录运行：

```powershell
python scripts/package_release.py --apk-only --flutter D:/tmp/jwh-tools/flutter/bin/flutter.bat
```

输出 `dist/android/jiawoheng.apk`；将它单独上传到服务器仓库根目录下的 **`downloads/jiawoheng.apk`**，立即可以从登录页、「我的 → 设置」或 `/downloads/jiawoheng.apk` 下载，覆盖 APK 无需重建镜像。可同时上传 `dist/android/android.json` 作为 SHA-256 清单。
打包时默认沿用客户端后端 `http://localhost:5174`，换 HTTPS 后端可加 `--api-base-url https://实际域名`。Windows 中文项目路径自动使用临时英文目录编译；缓存依赖齐全时可加 `--offline`。
当前 release APK 仍使用项目 debug 签名，长期分发需配置固定发布签名并递增版本号。只有本次新构建的 APK 才包含注册界面，旧 APK 可继续登录。

### 「关于」页发布清单热更新

「关于交我衡」页（我的 → 设置 → 关于交我衡）展示的功能介绍、更新日志、最新版本号与下载地址，
全部来自发布清单 `apps/api/app/modules/about/content/app_release.json`（随镜像打包）。
客户端每次打开「关于」页都实时读取 `GET /api/v1/about/app`，因此只需更新服务端这份文件：

1. 发布新 APK 时：按[版本号规范](../07-quality-release.md)递增 `pubspec.yaml` 版本与清单 `latest_version`、在 `changelog` 顶部追加一条版本记录，再上传 `downloads/jiawoheng.apk`。
2. 只改介绍文案或日志：直接改 `features` / `changelog`，与发版无关。

服务器上把新清单覆盖到仓库根目录 **`downloads/app_release.json`**（api 容器只读挂载该目录，
环境变量 `ABOUT_RELEASE_PATH` 默认指向它）即可，文件一改立即生效，无需重建镜像或重启容器；
没有这份文件时 API 回退到镜像内打包的那份。接口按文件改动时间缓存，改动内容必须换文件才会被读到。

Android 端检测到 `latest_version` 比本机版本新时，「关于」页出现「下载并安装更新」，
从 `/downloads/jiawoheng.apk` 下载后调起系统安装器（需要用户允许安装未知来源应用）；
Web 端则是「刷新页面更新」——页面资源本身就是最新发布物。

完整本地打包命令仍生成 `dist/web` 和 `dist/jiawoheng-server.zip`。zip 是源码部署包，不含 APK，也不含 Web 产物：解压后运行 `sh start.sh` 由服务器构建 Web；若要跳过 Web 构建，将 `dist/web` 内容放到服务器 `apps/client/build/web` 后运行 `sh start.sh --prebuilt`。

## 数据与检查

更新时保留同一个 `COMPOSE_PROJECT_NAME` 和服务器 `.env`，数据库、媒体继续使用 Docker 命名卷，APK 保留在被 Git 忽略的 downloads 目录。不要执行 `down -v` 或 `git clean -fdx`；新服务器不会自动继承本机数据库。
Web 产物是只读挂载的：覆盖同名文件立即生效，被删除或改名的旧文件在容器内可能短暂残留，遇到这种情况执行 `docker compose restart mobile-web`。
查看状态用 `docker compose ps -a`，查看日志用 `docker compose logs --tail=100 api migrate worker mobile-web`。验收首页、注册、注销/再次登录、读写本人记录、下载 APK；不存在的 `/downloads/missing.apk` 应返回 404。

## Windows 连通器安装包与部署地址

下载文件固定为 `downloads/jiawoheng-bridge-windows.exe`，不是 ZIP。它是带图形界面的 Windows x64 NSIS 安装包，包含连通引擎，双击一键装到当前用户目录、不要管理员权限。在 Windows 构建机安装 apps/desktop-ui 的 npm 锁定依赖后执行：

```powershell
python scripts/package_bridge.py --node C:/实际路径/node.exe
# 为另一部署出包时显式指定它的 Web 来源；也可在根 .env 设置 PUBLIC_ORIGIN
python scripts/package_bridge.py --server-url https://实际部署域名 --node C:/实际路径/node.exe
```

打包会重编 Go 引擎并内置该部署的 /api/v1 地址；缺少来源配置直接失败，避免把用户连到开发机。上传 EXE 与 bridge.json 到相同部署的 downloads 目录即可。换部署必须重新出包，不能把其他实例的包直接拿来分发。已有用户配置、令牌不进发行包，也不被更新覆盖。

`bridge.json` 里的 `version` 取 apps/desktop-ui/package.json，桌面助手按它做应用内更新判定：只覆盖 EXE 不改 manifest，用户看不到新版本；只改 package.json 不出包，客户端会去下一个不存在的包。两者要一起提交、一起上传。

Android 的 package_release.py 默认使用同一 PUBLIC_ORIGIN（仍可 --api-base-url 覆盖），并在构建前重新生成品牌资源；正式 Android 仍遵守客户端/系统明文来源白名单，换 HTTP 来源时需按客户端 README 同步白名单。新 APK 成功并核对版本后，再更新 downloads/jiawoheng.apk 和 app_release.json。


## 官网与应用入口（2026-11-22）

`/` 提供滚动官网，`/app` 提供正式 Flutter 应用，`/app?auth=register` 打开注册。旧 `/?page=...` 收藏会保留参数转到应用。API 与安装包路径不变。

Docker Web 构建器和 `scripts/package_release.py` 自动调用 `scripts/package_landing.py`，将 Flutter 原入口存为 app.html，再复制官网及独立命名的资源。手动构建时，执行 `python scripts/package_landing.py apps/client/build/web` 后再用 `--prebuilt`。不要只上传官网 index.html 而覆盖 Flutter 原入口。

组装时根据 main.dart.js 的内容校验值为应用入口脚本和主程序添加版本参数；Nginx 对入口脚本、主程序、旧 Service Worker 退出脚本与 version.json 要求缓存重新验证，避免已有浏览器继续使用旧程序。此参数随程序内容变化，不依赖手工递增网页版本。仅拉取代码不代表 API/worker 已更新，完整发布后须核对容器内实际文件及网页资源校验值。

本次只更新 Web 产物与 Nginx；更新挂载目录后执行 `docker compose up -d --no-deps --force-recreate --wait mobile-web`，API、worker、数据库及 downloads 保持原状。发布前备份旧 Web、Nginx、提交号和校验值。验收 `/`、`/app`、注册初始态、旧页面参数、下载和缺失文件 404。正式客户端不包含私人预览 HTML。
