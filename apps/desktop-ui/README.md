# 桌面界面（apps/desktop-ui）

交我衡 · 信风的本机窗口：状态、任务、配置、日志四页。

它只是**壳**。判定、执行、上行、配置落盘全在 `apps/desktop-bridge` 的 Go 信风里，
这个目录里没有一条业务规则：按钮该不该出现、任务算什么阶段、配置改哪几项要重启，
都由 Go 的 `/api/*` 返回的字段决定，JS 只负责画出来和把点击转成一次请求。

信风与协议见 [../desktop-bridge/README.md](../desktop-bridge/README.md)，
设计细节见 [docs/12-desktop-bridge.md](../../docs/12-desktop-bridge.md)。

## 跑起来

```bash
cd apps/desktop-ui
npm install                 # 需要 Node ≥ 22.12（electron 的安装脚本用了 @electron/get 5）
npm run engine              # 先编出 ../desktop-bridge/bin/bridge(.exe)
npm start
```

国内网络装 electron 二进制时可能要换镜像：`ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/ npm install`。

窗口启动时会自己带起一个信风进程（`bridge ui`）。关闭窗口或最小化默认收至托盘，继续后台执行；双击托盘或再次打开 EXE 恢复原窗口。托盘菜单「退出桌面助手」或 Ctrl+Q 才会退出：先等引擎收尾，正在跑的任务取消并写上云，再结束进程。已经有一个 `bridge run` 在跑时别再开这个窗口，两个信风抢同一份上行队列。

联调用的两个环境变量：`JIAWOHENG_BRIDGE_BIN` 指定信风二进制，`JIAWOHENG_BRIDGE_HOME` 指定数据目录
（打包后前者改用 `resources/` 下的产物，后者由用户在配置里给）。

## 上手只有两步

窗口是无边框的：顶部那条深绿标题栏由界面自绘（交我衡品牌 logo、拖拽移动、双击最大化、
右侧最小化/最大化/关闭走 IPC 回主进程），不再显示 Windows 原生系统框，与侧栏连成一片；
任务栏/alt-tab 图标是 `assets/icon.ico`（`scripts/make_brand_assets.py` 生成，与手机/PWA 同一套品牌几何）。

没绑定时整窗就是登录页（居中：品牌 + 账号 + 密码 + 一个按钮）：填交我衡账号密码 → 点「登录并连接」。
界面不再提供服务器地址输入，调 `POST /api/pair` 时只发 `{username, password}`（`server_url` 只留给 CLI/脚本）；
信风先用这对凭据登录 `POST /session`，再以会话身份
`POST /bridge/devices` 拿到设备令牌、落盘 `device.json`，随后自动整进程重启引擎，状态变绿即接上。
**不需要配对码、也不需要开终端敲 `bridge pair`**（配对码只是 CLI/脚本排障用的旁路，
手机端界面已经不再生成它）。密码只用于这一次登录，不落盘。

## 四页各有分工

| 页面 | 看得到的事实 | 做得动的动作 |
| --- | --- | --- |
| 状态 | 是否有任务在执行、本机哪些 Agent 可用（没装的按插件库给「安装」按钮——用户点了才装，装了没登录的给「打开 <CLI> 登录」与登录指引）、默认工作区与授权目录 | 打开默认工作区、重启 |
| 任务 | 本机每个任务的阶段与已跑时长 | 批准 / 拒绝 / 取消 / 追加指令，按钮由 Go 按阶段给 |
| 配置 | 当前 `config.toml` 原文与表单 | 重新探测 Agent、写回文件并提示哪些项要重启才生效 |
| 日志 | `logs/bridge.log` 末尾若干行 | 换尾部行数、刷新、打开日志目录 |

状态页刻意只留"要不要我动手"和"能不能干活"两件事：连接状态在标题栏的胶囊里，设备 ID、
云端地址、并发/超时/审批开关、数据目录与队列这类排障信息都在「配置」和「日志」里，
不在首页重复一遍。界面不写说明文字：只留标签、状态数字、控件与必要报错，用法看本文档。

## 本机控制口

信风的 `ui` 子命令只监听 `127.0.0.1`，端口随机，启动时往 **stdout** 打一行握手 JSON
（`{bridge, port, token, home}`，日志一律走 stderr）。窗口拿这行里的端口和令牌访问
`/api/snapshot`、`/api/tasks/{id}/{action}`、`/api/config`、`/api/logs`、`/api/pair`、`/api/events`。

- 令牌只待在 Electron 主进程：所有 HTTP 与 SSE 都由主进程代发，渲染进程是 sandbox +
  contextIsolated，看不到 Bearer 值，也拿不到任意路径的打开权——`bridge:open-path`
  只放行信风在快照里报出来的那些目录。
- 路径一律用系统对话框选，不手敲：`bridge:pick-dir` / `bridge:pick-file` 弹原生选择器，
  回包只有用户挑中的那一个路径；`bridge:open-cli-login` 按 CLI 名（白名单内的
  codebuddy/claude/codex/gemini/qwen）开一个跑对应 CLI 的终端，登录本身由用户完成。
- `/api/events` 是 SSE，主进程解析后按名字转成 `snapshot` / `activity` 两路消息给界面；
  断线自己重连，界面只显示「事件流还活着吗」。
- 状态变化不等下一个轮询：动作（批准、取消、保存配置）之后 Go 立刻补一帧快照。

## 已知边界

- `npm start` 是开发跑法；发行版是带品牌图标的 Windows 安装包，代码签名与开机自启尚未配置。
- 保存配置会重写 `config.toml`：表单没覆盖的 `[agents.*]`、`agent_paths` 原样保留，
  但**行内注释不保留**，改前那份另存为 `config.toml.bak`。
- 信风重启后不恢复上一个进程里等待审批的任务：那类任务在云端仍挂在 `awaiting_approval`，
  直到 `timeout_minutes` 到点按 `approval_timeout` 收尾。

## Windows 安装包分发

官网入口提供 `jiawoheng-bridge-windows.exe`（Windows x64 NSIS 安装包）：包含图形界面和 Go 引擎，双击一键装到当前用户目录（`%LOCALAPPDATA%\Programs\jiawoheng-desktop-ui`），不弹向导、不选目录、不要管理员权限，也不要求安装 Node/Electron。构建机在本目录 `npm ci` 后，回仓库根目录运行 `python scripts/package_bridge.py --node <Node22路径>`；`PUBLIC_ORIGIN` 来自根 .env 或环境，也可 `--server-url` 指定部署 Web 地址。打包采用 electron-builder nsis、品牌 ICO 和 extraResources/bridge.exe；卸载不动 config.toml 与已有绑定。发布包目前未配置 Windows 代码签名。

`JIAWOHENG_BRIDGE_HOME` 用于隔离测试时，界面的 userData 也隔离到该目录的 desktop-ui 子目录，不会占用真实用户的单实例窗口。

登录页与状态页直接显示当前引擎使用的服务器地址。发行包默认地址由打包脚本内置；已有 config.toml 仍优先。安装包正被机器上的应用使用时可用 `--output-dir .tmp/bridge-candidate` 先生成候选包，不覆盖正在使用的文件。

## 应用内更新与版本号

标题栏显示桌面助手版本（`app.getVersion()`，即本目录 package.json 的 version），「关于与更新」卡片同时列出连通引擎版本与更新源。更新源就是打包脚本写出的 `downloads/bridge.json`：客户端按 `version` 比点分段大小，新则下载同名安装包并按 `sha256` 校验，校验不过直接删掉不装；origin 取自引擎报出的 `server_url`，文件名只认清单里那一个 exe。

动手装之前进程必须退干净：NSIS 发现应用还在跑会弹模态框等人点「确定」，静默模式也一样。所以由一个批处理等本进程 PID 消失后再 `start "" /wait … /S`。批处理里 `tasklist`、`ping` 一律写 `%SystemRoot%\System32` 绝对路径——cmd 找命令只看 cwd 和 PATH，PATH 被 Shell 排到前面时裸 `find` 命中的是 GNU find，脚本会静默跑歪；判断进程存活因此留在 `for /f` + `if` 里，不借道 find。安装包路径用 `%~dp0` 现算，正文里不出现绝对路径，免得用户名是中文时被系统代码页读坏。NSIS 静默装不会自己重开应用，装完由批处理按环境变量给出的 exe 路径开回来，然后删掉临时包和自身。更新逻辑不引 electron-updater：发行包只拷 main/preload/renderer，没有 node_modules，而服务端本来就在发这份 manifest。

发布时 `bridge.json` 要连同安装包一起覆盖 `downloads/`，客户端才看得到新版本。
