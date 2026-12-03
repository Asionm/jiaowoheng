# 交我衡客户端

画像与清单推荐演示见 `docs/tasks/portrait-recommendations.md`。计划内「灵感」提供沉浸式竖向刷卡，
我的增加画像，设置内提供设备连接管理与模拟导入记录，Agent 增加推荐工具及样例附件。

Flutter Android 与 Web 应用，iPhone 暂不纳入交付。V8 是产品视觉与行为参考；应用不包含原型展示导航或手机外壳。

同一 Android APK 提供 OPPO Watch 2 小屏布局，自动识别手表并切换为可滚动单列操作；手机保留现有布局。功能和真机验收边界见 [手表适配](../../docs/tasks/oppo-watch2-layout.md)。

录音直接作为原有计划待办的附件，支持播放与进度，点击转写后按钮直接替换成文字，不弹确认框。首页生活碎片卡复用同一份明确标注的模拟数据，不增加生活记录页面；「录音设置」只管理开启、暂停与本机音频。实际手表和 ASR 待联调，见 [待办录音说明](../../docs/tasks/watch-life-capture.md)。

当前样式与交互验收见 [客户端体验优化](../../docs/tasks/client-experience-polish.md)：页面切换保留草稿与筛选，健康录入按需展开，手机键盘避让及桌面侧栏导航使用同一套界面。

现有 FastAPI、PostgreSQL、账号与业务接口继续复用。当前提供登录、会话、健康手工记录、待办与列表、待办月/周日历、专注、Agent 对话与主页主动问询、时间线、七天回顾、资料和偏好设置、桌面 Agent 指派与运行监控；Android 到点通知已接入（真机送达待验收），Web 无后台通道，图片识别仍待接入。

## 环境与运行

当前锁定 Flutter 3.50.0 / Dart 3.14；需要 Android SDK、JDK 17+。提交 `pubspec.lock`，不提交 SDK、密钥或构建缓存。

在本目录执行：

```powershell
flutter pub get
flutter analyze
flutter test
flutter build web --no-web-resources-cdn
flutter build apk --debug
flutter build apk --release
```

默认后端是本地部署入口 `http://localhost:5174`（明文 HTTP，尚无证书），打包不用再带 `--dart-define`；部署真实后端用 `--dart-define=API_BASE_URL=https://实际服务器地址` 覆盖。
正式包只接受 HTTPS，明文仅放行 `shared/api/client.dart` 中 `cleartextApiOrigins` 列出的白名单来源；Android 系统层的同名白名单在 `android/app/src/main/res/xml/network_security_config.xml`（按主机匹配，端口仍由客户端校验），两处必须一起改。
调试包允许任意明文：模拟器与真机在登录页展开“开发服务器”填写可访问地址（如模拟器用 `http://10.0.2.2:5174`，真机用电脑局域网地址），会话与服务器选择保存在 Android 安全存储中。
APK 产物在 `build/app/outputs/flutter-apk/`：三 ABI 合并的 `--release` 约 67 MB，`--release --split-per-abi` 的手机包约 28 MB（versionCode 会变成 2001，不能与合并包互相覆盖安装），`--debug` 约 200 MB。
release 的 AOT 步骤在含中文的仓库路径下会失败：`gen_snapshot` 拿到乱码路径、读不到 `app.dill`，所以 `scripts/package_release.py` 需要先把 `apps/client` 复制到无中文路径（如 `D:/tmp/jwh-client`，去掉 `build` 与 `.dart_tool`）构建，再取回 APK。

Web 使用同源 `/api/v1`，需由反向代理连接后端，不能直接把 Flutter 静态开发服务器当作完整后端。
Cookie 仍由浏览器管理；原生会话按服务器来源隔离保存，并携带 CSRF Token，不改变服务端鉴权。

## Android 下载与部署打包

Web 登录页和「我的 → 设置」共用 Android 下载入口；原生 Android 不显示。下载文件为同源 `/downloads/jiawoheng.apk`，由独立上传目录挂载到 Nginx，缺包不会回退到 Flutter 首页，也不影响注册和登录。
服务器只需 Docker：`sh start.sh` 默认通过国内镜像构建 Web 和后端，`--prebuilt` 可直接托管已上传的 `apps/client/build/web`。启动和重启都不构建 APK。APK 本地运行 `python scripts/package_release.py --apk-only`，将 `dist/android/jiawoheng.apk` 单独上传服务器的 `downloads/jiawoheng.apk`，APK 不入 Git。当前 release APK 仍用 debug 签名。部署步骤及签名限制见 [部署手册](../../docs/runbooks/server-deployment.md)。

## 公开注册

Android 和 Web 登录页均可切换注册，填写账号、密码、确认密码和可选昵称，无手机号、邮箱或验证码；账号重复会提示修改。注册成功直接进入应用，资料和偏好保存到当前账号，「我的」显示本人信息，Agent 数据读取授权默认关闭。

## 未登录着陆页

生产 Web 首页为 `demos/landing-scroll/` 的独立 HTML，`scripts/package_landing.py` 将它与 Flutter Web 产物组合：官网占 `/`，原 Flutter 入口保存为 `app.html`，Nginx 通过 `/app` 提供应用。Flutter 资源仍以 `/` 为基址，API、Cookie 和下载路径不变。

官网「登录」进入 `/app`，「开始使用」进入 `/app?auth=register`；已有会话直接恢复应用。匿名会话检查不会重置注册初始态，登出和会话过期回到登录表单。Android 与本地 Flutter 根入口也直接显示登录表单；`features/landing/` 仅保留为历史参考，不再作为应用路由。

官网页尾链接到 Android `/downloads/jiawoheng.apk` 与 Windows 信风 `/downloads/jiawoheng-bridge-windows.exe`，复用服务器已有安装包。「我的 → 设置」的下载能力保持不变。生产首页收到旧的 `?page=...` 收藏参数时转到 `/app` 并保留参数。

## 目录约定

Web 可用 `?page=agent|planning|health|mine` 指定原有页面，`?page=planning&view=all` 直接进入全部待办。入口由 `app/start_location.dart` 解析，只选择现有页面，不执行写操作。相同参数在手表布局打开对应页面；没有参数时手机仍进 Agent、手表仍进首页。录音演示壳嵌入这一正式应用，不另做导航和业务。详情见 [手机与手表素材](../../demos/phone-watch/README.md)。

`app` 仅组合应用与导航；`features` 存放模块 UI、请求与状态；跨模块只导入 `public.dart`。
`shared/api/contracts.dart` 由根目录 `python scripts/export_dart_contracts.py` 生成，再执行 `dart format`；不得手改。
`shared/api` 提供统一接口与 Android/Web 传输适配，`shared/ui` 提供通用样式组件。

## 桌面 Agent 指派

「我的 → 设置」里的桌面入口卡片和 `features/desktop/` 负责把待办或临时任务指派给电脑上常驻的连通器（`apps/desktop-bridge`），
并实时看进度、取消、追加指令、审批与 diff 产物。设备、目录白名单、并发与超时、审批闸门都由电脑本机决定，手机只能选不能绕。
待办编辑弹窗的「指派给桌面」带 `origin=todo` 与幂等键，同一次弹层重复点击不会产生第二个任务。
桌面执行成功后不会自动改待办。用户可在任务工作台查看原始报告、对话与交付物，明确验收后完成关联待办，并复用原有完成事件进入时间线；报告可带回 Agent 解读，保留已有草稿。见 [任务工作台交付](../../docs/tasks/bridge-workspace.md)。
链路与验收见 [docs/12-desktop-bridge.md](../../docs/12-desktop-bridge.md)。

## 主页主动性与每日三问

主页的提醒、问询与新增的生活碎片采用堆叠卡片，可左右滑动或点击前后按钮切换。生活碎片是明确标注的本机模拟数据，显示生成时间、发生时间、心率与录音，点击转写直接显示样例文字，不增加独立页面。既有问询回答、提醒跳转与待确认操作复用原逻辑。行为与验收见 [首页堆叠卡片](../../docs/tasks/home-card-stack.md)。

首屏不再是一句被动问候：`features/agent/chat_initiative.dart` 的主动卡先由智能体交代自己看到的现状
（今天记了几笔、完成几件、截至几点），主体是 `notices`——**到期提醒与主动关心**：「实验报告」2 天后到期、
「补交报销」已过截止 2 天（点一条直接进计划页），以及只按钟点与记录事实说的一句关心（夜已经很深了、已经几天没留下记录）。
内容全部来自 `GET /agent/initiative`，客户端不判断"该说什么"，同一件事实也不说两遍。
「从这里开始」两张域卡和「可以试试」三个 chips 已删除：与底部导航重复，主页不是入口目录。
问询排在提醒后面。**主页不显示任何排期线索**——不写"下一问几点"、不列槽位状态、不显示"今天问了几问"，
提醒和问句都没有时才留一句"这会儿没什么要问的，你先忙。"；主动性建立在无感知上，用户不必按点等待，也不该看出这是定时机制。
答法一律选项优先（真实待办标题、可点的说法、1–5 分），只有服务端拿不到任何可用事实时才要求用户自己写一句。
回答只走 `POST /agent/inquiries/{id}/answer`，"先不用"只关用户正看着的这一条。
服务端还没有这个接口（旧后端）时退回原来的问候首屏，不报错也不空屏。

到点提醒走系统通道：`features/agent/proactive_native.dart` 用 MethodChannel `jiawoheng/proactive`
把未回答问询的时刻交给 Android（`ProactiveReminders.kt` 挂 `AlarmManager`，`ProactiveReceiver` 到点发通知栏消息，
开机与应用更新后按本地清单重挂）。这些时刻只在通道里使用，不回到界面上。点通知回到应用只影响主页先问哪一条，
任何写入仍要在应用内明确确认。平台差别如实处理：灵动岛是 iOS 的形态，本项目不交付 iPhone；
Web 没有后台闹钟与通知授权，主动性只在应用内体现；Android 未授予通知权限时卡片写明
"系统通知没开权限，我只能在你回到应用时问一句"；拿不到"闹钟和提醒"授权时退化成 15 分钟窗口，不谎报准点。
开关在「我的 → 设置 → 每日三问」。

`flutter test test/proactive_initiative_test.dart` 覆盖首屏开场、选项/评分/兜底输入三种答法、先不用范围、
主页不出现任何时刻/槽位/额度、旧后端退回、交给系统通道的时刻数据与通知未授权说明。真机到点送达与厂商省电策略下的表现尚未验证。

## 声音反馈与专注背景声

界面音效使用短促、低音量的反馈，快速连续操作会抑制叠音；短音效不抢占 Android 的音频焦点。专注页提供雨声、海浪、溪流和“无”，使用本地自然录音，音量与选择在本次应用会话内保留。

背景声切换/开关有渐变，暂停计时、退出确认和应用失去前台时暂停；继续后恢复，结束/离开专注页停止。播放受限或加载失败可重新点选重试，计时和记录不依赖声音播放成功。

素材、复现脚本与验收见[音效与专注背景声调整](../../docs/tasks/client-audio-quality.md)。Android 实际听感与系统打断仍需真机验收。
