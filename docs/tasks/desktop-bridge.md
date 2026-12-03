# 桌面连通器与手机指派

日期：2026-11-17/18。分支：未提交，工作区当前检出 `feat/agent-tools-and-reflections`（另一任务已在该分支提交 `fe337f7`，其中不含 bridge 文件）。状态：待验收。

## 用户目标与实现

交我衡只是手机软件，希望成为「集合器」：手机上把待办指派给桌面的编码 Agent（Codex / Claude Code / Qoder / CodeBuddy），
进度与结果回到手机，并先造好桌面连通软件、定义三段之间的通信协议与存储方式。

链路固定三段，云端是唯一事实源，桌面本地只是执行缓冲：

```
手机 Flutter ──REST + NDJSON──▶ 云端 apps/api（新增 bridge 模块）
                                    │ WS(bridge-v1) / HTTP 长轮询
                                    ▼
                          apps/desktop-bridge（Go 单二进制，常驻）──stdio──▶ 本地 Agent CLI
```

- **云端**：`apps/api/app/modules/bridge/`（domain 信封与状态机 / application 用例 / infrastructure 仓储 / presentation 手机 REST + 桌面绑定），
  三份迁移建 `bridge` schema 的 devices、pair_codes、task_runs、task_events、task_artifacts、task_links、device_connections。
  下行帧不持久化队列，而是每轮询从库里推导（`pending_frames()`），配合确定性帧 ID 让重复投递安全。
- **桌面**：`apps/desktop-bridge/`，命令 `pair / run / ui / tray / status / agents / doctor / approve / deny / unpair / config / version`。
  本机闸门：Agent 可用性、目录白名单（解析符号链接后比前缀）、`require_approval`、并发上限 + 本地 FIFO、`timeout_minutes` 杀进程树。
  隐私边界：环境变量、CLI 登录态、仓库正文与 `raw.log` 不出本机；上行前过 `internal/redact`。
- **桌面界面**：`bridge ui` 起引擎 + 只监听 `127.0.0.1` 的控制口（随机端口、每次启动重新生成的令牌、stdout 首行握手），
  `apps/desktop-ui/`（Electron）画状态 / 任务 / 配置 / 日志四页并代理请求与 SSE。判定全在 Go：按钮可用性来自快照里的 `actions[]`，
  令牌不进渲染层，「打开目录」只允许控制接口报回来的路径；配置页写回 `config.toml` 前留 `config.toml.bak`。
- **手机**：`apps/client/lib/features/desktop/`，入口挂「我的 → 设置」，待办编辑弹窗另有「指派给桌面」。
  设备与策略、8 位配对码、指派弹层、实时进度时间线、取消 / 追加 / 审批、diff 产物正文。
- **契约**：`packages/contracts/openapi.json` 与 `apps/client/lib/shared/api/contracts.dart` 已再生成；
  `BridgeTaskCreate` / `BridgeTaskDetail` 前缀命名避开 planning 同名模型，防止契约出现模块限定引用。

## 验收操作

1. 起 API 与连通器：`docker compose up -d api`（或本机 uvicorn），
   手机「我的 → 桌面」生成配对码 → 桌面 `bridge pair --code XXXX-XXXX --server … --workspace D:/project/xxx` → `bridge run`。
2. 手机设备卡片出现该电脑在线、Agent 芯片与策略（并发 / 超时 / 是否审批 / 白名单目录数）。
3. 计划页打开一条待办 → 「指派给桌面」→ 选 Agent 与目录 → 指派；任务列表立刻出现，进度逐条刷新。
4. 关掉「执行前要我批准」时任务直接起跑；打开后手机与 `bridge approve <id>` 都能表态，先落到桌面磁盘的算。
5. 执行中可追加指令、可取消；结束后能展开 diff 产物正文。
6. 断网或杀掉连通器再拉起：`bridge status` 看游标与待发行列，云端事件不重复、不重号；正在跑的子进程不复活，按租约收敛为 `expired`。
7. 不想开终端就在电脑上直接看：`cd apps/desktop-ui && npm install && npm start`（引擎没起时会自己拉 `bridge ui --home …`）。
   状态页给在线/离线与本机能不能接单，任务页对每条本机任务给「批准 / 拒绝 / 取消 / 追加指令」，配置页改完点保存写回 `config.toml`，日志页读脱敏后的尾部。

上面 2~5 的界面行为已有可重复的替身：在 `apps/client` 下 `flutter test test/desktop_bridge_test.dart`（7 项，假传输，不需要起服务），
但真机上的版式、动效与 v8 原型对照仍需人工过一遍。

## 验证与边界

实际执行（真实 API + 真实 Postgres + 真实连通器，`mock`/`shell` 两个 Agent）：

- 状态、设备、策略读取正确；指派返回 201 与完整任务字段；**同幂等键重复指派返回同一个 `task_id`**。
- 三条任务分别收敛为 `succeeded` / `awaiting_approval` / `running`；手机批准后桌面 500ms 内读到哨兵，`running` 的 detail 写明「桌面已确认」，
  随后 14 条事件跑到 `succeeded`、`exit_code=0`；`decision` 事件带 `approved` 与中文原因。
- 事件覆盖 `state/message/tool_call/tool_output/file_change/reasoning_summary/usage/artifact/answer/decision`；产物含 diff 正文、`truncated=false`、脱敏后的 `path`。
- `POST /bridge/tasks/{id}/stream` 返回 `meta` + 逐条 `delta`，帧形状与客户端解析一致；取消 shell 长任务落 `cancelled` 并写明是本机取消。
- 配对码为 8 位 `XXXX-XXXX`、`ttl_seconds=600`；桌面端点兑换成功；`DELETE /bridge/devices/{id}` 返回 **204 空体**。
- 回归：`pytest` 118 passed / 60 skipped（bridge 子集 24 passed / 11 skipped）、`go test ./...` 全绿、`scripts/check_architecture.py` 通过；
  `nginx -t` 在 `nginx:alpine` 里校验新配置通过（WS 升级透传 + 关闭缓冲，NDJSON 才能逐条推到手机）。
- Flutter 工具链（`D:/tmp/jwh-tools/flutter`，Flutter 3.50.0 / Dart 3.14.0，在 `apps/client` 下执行）：
  `dart format --output=none --set-exit-if-changed lib/features/desktop test/desktop_bridge_test.dart` → 9 files 0 changed、
  `flutter analyze --no-pub` → No issues found、`flutter test --no-pub` → **23 passed**（新增 `test/desktop_bridge_test.dart` 7 个 widget 用例，用假传输驱动真实页面树）、
  `scripts/check_architecture.py` → Architecture boundaries passed。用例覆盖：「我的 → 设置」入口文案与跳转、设备卡片的策略/Agent 芯片/最近在线、
  离线设备无指派入口 + 未配对引导 + 配对码原样展示 `bridge pair --code …`、指派弹层的目录切换与幂等键与 `origin=todo` 载荷、
  详情页两页事件游标 + 批准后状态收敛、追加指令与取消、拒绝时中文原因写进 `decision`。
- 构建：`flutter build web --no-web-resources-cdn` → `√ Built build\web`；`flutter build apk --debug` → `√ Built build\app\outputs\flutter-apk\app-debug.apk`（Gradle 54s）。
  两条都跑在当前混合工作区上，所以同时证明另一任务的 Dart 改动没把编译弄坏。CI 里 Flutter 那几步已在本地复现，只有全仓 format 还差另一任务那两个文件（见下）。
- 这轮测试发现并修掉一个真机才会暴露的缺陷：审批/重命名弹窗在 `await showDialog` 之后立刻 `dispose` 文本控制器，
  而 `showDialog` 的 future 在 `pop` 时就完成（退场动画未结束），帧尾仍会访问已释放控制器并抛异常。
  改为共用 `apps/client/lib/features/desktop/prompt_dialog.dart`（控制器由弹窗 State 自己持有和释放）。
  `apps/client/lib/features/planning/planning_page.dart:215`、`:216`、`:976` 有同一写法，属另一任务未提交的文件，本轮只登记不改。

- 命令行实跑（`go build -o bin/bridge.exe ./cmd/bridge`，9.9MB 单文件）：`version / agents / status / config / doctor` 输出如实。
  `doctor` 会分级指出「配对时用的云端与当前配置不一致」「Agent 装了但跑不起来」，云端没起时直接 `×` 并让退出码为 1。
- 本机真实 Agent 现状：CodeBuddy 已安装，但它的 npm shim 写死同目录的 `node.exe`（这台机器是 v16.20.2，CLI 要求 ≥18.20.8），
  所以探测如实报「无法执行 --version」；用 Node 22 直接跑真实入口 `…/node_modules/@tencent-ai/codebuddy-code/bin/codebuddy` 可以起来（2.178.1）。
  配上 `[agents.codebuddy] binary=<node22 绝对路径>` + 自带 claude 方言参数的 `args`（args 一旦配置就完全替代方言默认值）后，
  `bridge agents` 显示可用，`bridge run` 连上本机 Compose 的 API，云端设备行转 `online`，手机 `/bridge/devices` 能看到 CodeBuddy 芯片与策略；
  杀掉连通器后 WS 关闭即刻落 `offline`。Claude Code / Codex 本机只有 `~/.claude`、`~/.codex` 配置目录，没找到可执行文件；Qoder 桌面端没有对外 CLI。
- 实跑中发现并修掉：启动日志打的是 `device.json` 里配对当时记的 `server_url`，换云端后会和真正拨的地址不一致（实测连 8000 却印 8010），已改为打印生效地址；`go test ./...` 全绿。
- 桌面界面实跑（本机 Compose API + 真实 Postgres + Electron 界面 + `mock`）：`重新探测 Agent` 与 `重启连通引擎` 两个动作在界面上走完并同步云端设备清单；
  配置页改 `require_approval`/`timeout_minutes` 写回后旧值留在 `config.toml.bak`，云端设备策略跟着变；
  指派的 `[mock:slow]` 任务在任务页分别走完批准、拒绝、取消三条闸门，云端依次为 `succeeded` / `cancelled`（写明本机拒绝）/ `cancelled`。
- 界面这一轮发现并修掉三个缺陷：① `连接与设备` 把 `<dt>/<dd>` 成对返回的数组当成单个节点插入，页面渲染成 `[object HTMLTableCellElement]`；
  ② Electron 主进程的 SSE 泵遇到没有 `data` 的 keepalive 帧时不重算帧边界，主线程空转把窗口钉死成「(未响应)」约 16 秒（V8 CPU 采样热点 75% 在 `parseEvent`）；
  ③ **一次追加指令被反复送达**：界面点一次追加，引擎日志 1 次 `界面已追加指令` 却跟着 4 次 `追加指令已送达`。
  根因在云端下行推导——`pending_frames()` 取「最后一条 `answer` 事件」时把设备回显也算进去了，帧 ID 跟着回显事件每轮漂一次，
  桌面 24h 帧 ID 去重命不中，于是回显→再下发→再回显。修法是推导只看云端写入的用户事件（`repository.latest_answer_events` 加 `seq IS NULL`，外层与子查询都要）。
  复测：同一场景本机界面 `追加指令已送达` 0 次（回显不再下行）、手机端 `/bridge/tasks/{id}/input` 1 次；
  回归用例 `test_device_answer_echo_never_becomes_a_new_instruction` 在旧 SQL 上确实失败（帧 ID `…:input:205` 漂到 `…:input:206`）。
- 另修一处更早的落盘缺陷：`Paths.Ensure()` 把 `logs/bridge.log` 当成目录建了出来，日志文件因此永远写不下去（`OpenFile` 失败只是退化成控制台，不易察觉），现按 `filepath.Dir` 建目录。

## 续作（2026-11-18）：真实 CLI 打通 + 界面重做

用户反馈「连通器太丑了，而且你的 CLI 得真正实现」，本轮做两件事：

**1. CLI 真正跑起来**

- 新增 `[agents.*] prefix_args`：启动器参数拼在方言默认参数之前。真实部署形态是
  `binary = <node22>、prefix_args = [npm 包内 JS 入口]`，这样 `-p --output-format stream-json --verbose`
  不必手抄；`args` 保持「配置即完全替代默认」的原语义。
- 版本探测改为候选链：先「启动器 + 入口 + `--version`」（报 CLI 自己的版本），失败再退回「启动器 + `--version`」。
  `bridge agents` 现在对 CodeBuddy 报 **2.178.1** 而不是 Node 的 22.12.0；`describeVersion` 与可用性判定合为一次探测。
- 全链路真机冒烟（脚本 `.tmp/smoke_codebuddy_e2e.py`，跑完即删）：真实 API + 真实 Postgres + 真实连通器 +
  真实 CodeBuddy Code 2.178.1。云端 `POST /bridge/tasks` 指派 → 本机接单执行 → 事件回流
  （`state / reasoning_summary / message / usage`）→ `succeeded`、`exit_code=0`、`session_ref=claude://01a1ee…`。
  连同版本探测与去重共复跑 3 次，稳定通过。
- 真机流里发现两种重复噪声并修掉（`claudeMapper`）：① CodeBuddy 在 `system init` 之后还会发一条
  `system/status` 空帧，原先会再报一条「会话已建立」；② `result` 的正文常与最后一条 assistant 文本相同，
  原先正文在手机上出现两遍。修法：system 只认第一条、result 正文与上一条相同则不再发 message（usage 照发）。
  单测 `TestClaudeMapperDeduplicatesSystemStatusAndRepeatedResult` 锁死；真机事件数从 9 条降到 7 条。
- 回归：`go test ./...` 全绿（新增 `effectiveArgs` 拼接顺序、`versionProbeArgSets` 顺序、
  启动器链路版本探测、跑不起来要说明原因、mapper 去重共 5 条断言）。

**2. 桌面界面重做（`apps/desktop-ui/renderer`）**

- 左导航改深森林绿渐变面板 + 内联 SVG 图标 + 选中白色竖条，底栏在线状态点带呼吸动画；
  主区暖白、卡片 16px 圆角与柔和双层阴影、标题带小图标。
- 状态页：四张概览卡带图标与左侧色条（等你确认琥珀色），Agent 行改为「版本胶囊 + 能力词条 + 默认目录」三行；
  任务卡左侧色条按阶段（执行中为滚动条纹），活动流新事件薄荷底。
- 配置页：下拉框统一 `appearance:none` + 自绘 chevron（`background-color` 而非 `background` 简写，避免把箭头抹掉）；
  保存条、白名单行、原始配置折叠区重排。日志页：深色终端底 + 行高与等宽字体。
- 顺手修掉一个真缺陷：任务列表为空时签名为空串、与初值相同导致首屏空态永远隐藏（`taskSignature` 初值改 `null`）。
- 真机验证：Electron（`--remote-debugging-port=9333`）连真实引擎逐页截图（`.tmp/ui-shots/`），
  DOM 断言 7 项全过；**手机端 Flutter 版式本轮未重新验收**。

**3. 傻瓜式收口（用户追加要求：简单、傻瓜式、别再有 Windows 原生 header）**

- **界面内配对**：新增 `POST /api/pair`（`internal/uiserver/pair.go`）。未配对时状态页只有一张引导卡：
  手机「我的 → 桌面」生成配对码 → 粘进框 → 点「连接」。后端用配对码换令牌、写 `device.json` 与
  `config.toml`（与 `bridge pair` 同端点同落盘，不是第二套语义），界面随后调 `bridge:restart`
  整进程重启引擎，新进程读到令牌即连上。配对码容错：`XXXX-XXXX` / 小写 / 带空格都能过。
  未配对态把全 0 统计、跑不起来的设备信息、顶部两个动作整块隐藏，只留引导卡；
  未配对的红条也撤掉（原因由引导卡讲）。
- **无边框窗口**：`BrowserWindow{ frame:false }`，去掉 Windows 原生标题栏。整条 44px 深绿标题栏
  由界面自绘并与侧栏连成一片：品牌 + 版本、右侧连接胶囊、最小化/最大化/关闭三个按钮；
  `-webkit-app-region: drag` 拖拽移动、双击最大化交给系统，按钮三件套走 `win:minimize/maximize/close`
  的 `ipcMain.on`（fire-and-forget），最大化状态由主进程推 `bridge:win-state` 回来切图标与提示。
- **文案降噪**：页面副标题与卡片说明改成用户视角（「接没接上、在跑什么，一眼看清」「批准、取消
  这些按钮只在合适的状态下出现」「这些设置只存在这台电脑上」），白名单空态改成下一步做什么。
- 回归：`go test ./...` 全绿（新增 3 条 pair 断言：连字符码被归一化且落盘、空码 400 且不写凭据、
  云端拒绝转 502 并给出「配对码 10 分钟有效」的下一步说法）。真机 E2E（`.tmp/ui_pair_e2e.py`）：
  未配对 home 启动 → 引导卡可见、胶囊「未配对」→ 粘码点「连接」→ 引擎自动重启 → 10 秒内胶囊
  变「在线」、引导卡消失（截图 `.tmp/ui-shots/setup-unpaired.png` / `setup-paired.png`）；
  窗口按钮 E2E 断言 `-webkit-app-region: drag`、最大化图标与提示在「最大化 ↔ 还原」之间正确切换。

**4. 账号密码绑定 + 交我衡品牌 logo（用户：主要靠账号密码建立关系，logo 用交我衡的）**

- 云端新增 `POST /api/v1/bridge/devices`（会话认证）：与配对码兑换同一套落盘（`insert_device` +
  `device_connections` 的 `pair` 事件 + 一次性令牌），区别只是身份证明是用户会话而不是手机出示的码。
  集成测试锁死：登录后可建设备、令牌能跑 hello/派活、未登录 401。
- Go：`internal/api/password.go` 的 `BindWithPassword`——`POST /session` 拿会话 Cookie（jwh_session +
  jwh_csrf），带 `X-CSRF-Token` 调 `/bridge/devices`；`uiserver` 的 `POST /api/pair` 现在账号密码与
  配对码二选一（密码错回 401 人话，配对码路径保留「10 分钟有效」的下一步说明）。密码只出现在
  登录请求体，不落盘、不进日志；界面绑定成功后清空输入框。
- 界面：引导卡从「粘配对码」改为「账号 + 密码 + 连接」（服务器地址收进「高级」折叠区），
  文案压到两步。真机 E2E（真实 API + 真实 Electron + CDP）：未绑定启动 → 引导卡与账号密码框就位、
  胶囊「未配对」→ 填账号点连接 → **4 秒内引擎重启完成、胶囊「在线」**、密码框已清空
  （截图 `.tmp/ui-shots/login-unpaired.png` / `login-paired.png`）。
- Logo：标题栏换成交我衡品牌标记（深绿圆角方块 + 暖白之字波 + 橙点，几何与
  `apps/client/web/brand.svg`、`scripts/make_brand_assets.py` 同一套）；`make_brand_assets.py`
  新增桌面目标，生成 `apps/desktop-ui/assets/icon.png` 与多尺寸 `icon.ico`，
  `BrowserWindow.icon` 指向它，任务栏/alt-tab 不再是默认图标。
- 契约：`scripts/export_openapi.py` + `export_dart_contracts.py` 再生成（`packages/contracts/openapi.json`、
  `schema.d.ts`、`apps/client/lib/shared/api/contracts.dart`），`flutter analyze` 无问题。
- 回归：`go test ./...` 全绿（新增账号密码两条：登录+CSRF 链路与落盘、密码错误 401 人话）；
  云端 bridge 集成 14 passed；`node --check` / `go vet` 通过。
- 顺手修掉的真缺陷：`app.js` 的 `$` 是 `getElementById`，我写成 `$('#setup-user')` 返回 null 并在
  模块顶层抛错，导致整个渲染脚本中断（首屏空白、连接胶囊卡在「连接中」）。已改为裸 id 并就地注释。

**5. 跨端中转自动化 E2E（用户：我可能就登录连通器，云服务器就得起到中转作用了）**

- 现状核实（代码级排查，非猜测）：中转链路本身是完整闭环——绑定、`POST /bridge/tasks` 下发、WS 中转、
  事件账本、审批/追加/取消下行、重连补发、幂等、NDJSON 手机流全部有真实实现与单测；
  最大的回归盲区是**真实 Go 引擎与真实云端 API 从来没被自动化测试接起来**（云端测试用手工假帧、
  Go 测试用 stub server）。
- 新增 `.tmp/bridge_relay_e2e.py`：真实 API 容器 + 真实 `bridge.exe run`（WS 连回云端）+ 真实 Postgres，
  22 秒跑完 8 项——账号密码绑定拿令牌→落盘→引擎在线；mock 任务真实中转执行（13 事件、diff 产物、
  文件落白名单目录）；NDJSON 流 meta→done；ask 审批→批准→续跑 succeeded；拒绝→真实终态
  `cancelled`+`denied_on_desktop`；取消→cancelled；幂等键重放同任务；吊销→`device.revoked`→引擎自动退出。
- 两个口径修正记进 docs/12 §8 新增的 P1.6 小节：approve/deny 必须带 JSON 体（缺省 422）；
  拒绝的终态不是独立的 `denied` 而是 `cancelled`+`denied_on_desktop`（手机端文案已按此映射）。
  结论：**这两处都是测试侧修正，中转产品链路本身零缺陷通过**。

**6. 上手体验收敛（用户：默认全批准、只设一个工作区间、别占 C 盘、其它别让用户配）**

- **小窗 + 登录页**：窗口 460×740；未登录整窗是独立登录视图（品牌 + 账号密码 + 高级服务器），
  登录成功切主界面；窄窗收成图标导航与单列表单。
- **默认免审批**：全局 `require_approval` 默认 `false`，文案改为「默认自动执行，只有被要求确认的才停下」；
  手机端 `permission_mode=ask` 与 shell 适配器仍按各自口径拦。
- **默认工作区 `workspace_root`**：Windows 自动挑 D 盘往后的第一块盘（`<盘>:\交我衡工作区`），
  只有单盘才退回用户目录；无目录任务落 `tasks/<task_id>/work/`（一个任务一个子文件夹），
  根内目录在白名单判定里天然放行，根不可用退回 `runs/`。
- **Agent 兜底**：配置页每个内置 CLI 一行折叠，探测不到默认展开，可填可执行文件路径与
  认证环境变量（每行 KEY=VALUE，只落本机）；只合并 `binary`/`env`，手写的 `args` 等高级字段不被界面抹掉。
- **噪音收敛**：配置页只留「工作目录」「Agent」两张主卡，连接/闸门/白名单/TOML 原文进「高级设置」；
  状态页 Agent 卡只列可用项，缺的用一句话带过；快照新增 `workspace_root`，Agents 视图改报全量候选。
- 验证：Go 单测全绿（新增默认根、Agent 合并、根内放行/兜底用例）+ 真实 Electron 窗口端到端
  （登录 → 默认根是 D 盘 → Codex 兜底保存成功且坏 env 行被丢 → 手机下发无目录 mock 任务
  → 真实落在 `tasks/<id>/work/` 并 succeeded）。

**7. 改名「桌面助手」+ 退出登录 + 与手机 Web 真机联调**

- **改名**：所有用户可见处（窗口标题、标题栏、托盘首行与版本行、手机端设备卡的
  「桌面助手 0.1.0」）从"桌面连通器/连通器"统一为「交我衡 · 桌面助手」；文档同步。
- **退出登录**：引擎控制口新增 `POST /api/unpair`（删 `device.json` + 清上行队列，与 CLI `unpair` 同语义），
  侧栏底部按钮两步确认（先点亮成红色「确认退出？」，5 秒不点自动复位），成功后重启引擎回到登录页；
  窄窗里收成图标按钮。退出只影响本机绑定，云端设备记录仍要在手机「我的 → 桌面」吊销。
- **联调抓到并修掉的真缺陷**：
  1. 手机端「Agent 默认目录」把桌面上报的 `runs` 路径当 workdir 发下来 → 桌面策略拒单
     （`workdir_not_allowed`），任务卡在排队。修复三处：桌面上报的默认目录改为工作区根；
     手机端该选项改为**不传 workdir**（`desktop_api.assign` 空值就省略字段）；桌面收到 workdir
     等于工作区根时按"没指定"处理，照样进 `tasks/<task_id>/work/`。
  2. 桌面拒单后云端只记 `error_code` 并保持 `queued`（本意是改派），单设备用户会看到永远"排队中"。
     修复：`_on_rejected` 检查账号下是否还有别的在线设备，没有就立刻落 `failed` 并带回原因；
     拒单文案也从 `config.toml 的 [[workspaces]]` 改成「到桌面『配置 → 高级设置 → 额外授权目录』里添加」。
- **真机联调证据**（桌面 460×740 真实窗口 + 无头 Edge 打开手机 Web 5174，同一账号）：
  Web 登录 → 我的 → 设置 → 「桌面 Agent 1/1 台电脑在线」→ 指派 mock 任务（「Agent 默认目录」）→
  桌面接单执行 succeeded → 真实落盘 `D:\交我衡工作区\tasks\6d58f536-…\work\JIAWOHENG_MOCK_8f456baf.md` →
  13 条事件回流，Web 任务列表可见；随后故意下发未授权目录任务，5 秒内 `failed / workdir_not_allowed`；
  最后点两次「退出登录」→ `device.json` 消失、顶栏变「未配对」、回到登录页。

**8. 首页再简化（用户：首页还是太复杂了，指的是 bridge 这个首页）**

- 状态页原来有 4 个数字卡 + 4 张卡（连接与设备 / 本机 Agent / 能动哪些目录 / 本机文件），
  其中「连接与设备」与标题栏的连接胶囊重复、「本机文件」5 行是排障信息，全部撤掉。
- 现在首屏只有三块：**等你确认 / 执行中两个数字** → **本机 Agent（每行一个名字 + 可用标记）** →
  **Agent 能动哪些目录（默认工作区 + 打开按钮）**。
- 数字卡从 4 个减到 2 个：「本地排队」「待上行事件」是内部管道，排队任务在「任务」页本来就看得见；
  「等你确认」为 0 时的说明改成「默认自动执行，不用盯着」。
- Agent 行去掉能力胶囊（流式/可取消/可追加/产物）与重复的默认目录，这两类信息归「配置 → Agent」；
  「另有 N 个没探测到」的提示收成一句。
- 顶栏「重新探测 Agent」移到「配置 → Agent」卡标题右侧（按钮不换行），顶栏只剩「重启连通引擎」。
- 顺手修：窗口标题仍是「交我衡 · 桌面连通器」→「交我衡 · 桌面助手」；日志页副标题同样去掉旧名。
- 验证：真实 Electron（`--remote-debugging-port=9333`）配真实云端账号，登录后 DOM 断言
  `stats=2`、状态页只剩 2 张卡、`#agents .cap-chip = 0`、顶栏只剩 1 个按钮；配置页探测按钮
  点击后仍弹「已重新探测本机 Agent」、任务页空态与列表正常、无控制台异常；
  截图 `.tmp/ui-bridge/home-final.png` / `config2.png`（已清理临时账号与脚本）。

**9. 去掉 mock，只留 CodeBuddy CLI（用户：把 mock 通通去掉 我现在只要 codebuddy 的 cli）**

- 产品探测表 `internal/agent/detect.go` 只留 `codebuddy`：不再无条件塞入内置 `mock`，
  也不再内置探测 `claude`/`codex`/`qoder`（需要时走 config.toml 的 `[agents.<id>]` 或 `shell`）。
  `bridge agents` 现在输出 `codebuddy 可用 / shell 未配置`，没有任何假条目。
- 删掉 `internal/agent/mock.go`；测试依赖的假适配器搬到 `internal/agent/mockagent`
  （只被 `_test.go` 引用，不进产品注册表、不被 main 链接）。
- `config.BuiltinAgentIDs` 与桌面界面 `BUILTIN_AGENTS` 同步收成 `codebuddy` 一项——
  配置页 Agent 卡只剩一行 CodeBuddy，不再列四个装不上的 CLI。
- 测试侧：`connector`/`uiserver` 的 harness 改用 `mockagent`；`Options` 新增可注入的
  `DiscoverFunc`，让 resync/重探测也走测试替身（原先 `handleAgentsResync → redetect()`
  直接调真实 `agent.Discover`，测试会读本机环境）；配置合并测试改用 `codebuddy` 作为内置 id，
  断言清单外 id 不被表单写入。
- 验证：`go build ./...`、`go vet ./...`、`go test ./...` 全绿（agent / mockagent / connector /
  uiserver / config / trayui / api / protocol / store 全部 ok）；重建 `bin/bridge.exe` 后
  真实 Electron + 真实云端账号登录：状态页 `#agents` 只有 `CodeBuddy Code`、页面无 "Mock" 字样，
  配置页 Agent 卡只剩一行 CodeBuddy（可用），截图 `.tmp/ui-bridge/`（已清理）；
  随后退出登录、删除临时账号与脚本。文档同步：`apps/desktop-bridge/README.md`、
  `docs/12-desktop-bridge.md` 的适配器表与能力表。

**10. 客户端撤掉配对码 + 名字不再叫「桌面助手」（用户：web端设备码之类的通通不要 然后连通器名称不应该叫桌面助手）**

- **手机/网页端（apps/client）**：`desktop_page.dart` 删掉整条配对码链路——顶栏「生成配对码」按钮、
  「添加设备」入口、`_pair`/`_askDeviceName`/`_PairCodeSheet`（倒计时弹层）与 `Clipboard` 引用；
  `desktop_api.dart` 删掉 `createPairCode` 封装。「我的 → 桌面」空态改为「在电脑上打开「交我衡」
  并用同一个账号登录」，吊销提示改为「想再连回来需要在电脑上重新登录」。
  绑定主路径只有桌面界面的账号密码登录；`POST /bridge/pair-codes` 端点保留，只给 CLI/脚本。
- **改名**：桌面窗口标题/标题栏品牌、托盘（「交我衡 · 在线」「本机 X · 桌面端 vX.Y.Z」）、
  手机端设备行（「windows · 交我衡桌面端 0.3.1 · 最近在线 …」）、指派表单与 README/设计文档
  （`docs/12-desktop-bridge.md` 标题改为「交我衡桌面连通器」）统一不再出现「桌面助手」。
- **CLI（`bridge pair`）**：缺 `--code` 的提示不再指向「手机生成配对码」（该入口已删），
  改为说明脚本可用已登录会话 `POST /bridge/pair-codes` 自取；用法与 flag 说明同步。
- 验证：`flutter analyze` 0 告警、`flutter test` 62 passed（未配对用例改为断言「添加设备/生成配对码
  入口不存在、不出现 pair-codes 调用」）、`go build/test ./...` 全绿（trayui 文案断言同步）；
  重建 `bin/bridge.exe` 后真实 Electron：登录页与登录后窗口标题/品牌均为「交我衡」、
  页面无「配对码/设备码」字样（截图 `.tmp/ui-bridge/`，已清理临时账号与脚本）。

**11. 首页不再摆「等你确认」面板（用户：只需要知道连上了哪些 Agent、有没有任务在执行）**

- `renderStats` 只留「执行中」一张卡（0 时文案「没有在跑的任务，手机派活后这里开始计数」），
  删掉 `STAT_ICONS.wait` 与 `.stat.is-wait` 样式；`.stats .stat:only-child` 让单卡占满整行。
- `renderAgents` 去掉「另有 N 个没探测到，去配置补路径」那一行——`shell` 这类未配置项永远会被点出，
  与「连上了谁」无关；没探测到任何 Agent 时仍显示 `agent_report` 明细。
- 任务页空态从「现在没有在跑、也没有等你确认的任务」收短为「现在没有在跑的任务」。
- 保留：任务 tab 的待确认角标与窗口标题的「等你确认 N」——批准仍要有个入口，只是不再占首页版面。
- 验证：真机 Electron（真实云端账号）首页只有「执行中 / 本机 Agent（CodeBuddy 可用）/ 工作区」三块，
  页面无「等你确认」字样，`#agents` 无多余提示行；随后退出登录、删临时账号与探针脚本。

**12. 路径改成目录浏览 + CodeBuddy CLI 无感安装（用户：选择路径应该不是 input、能不能直接浏览目录；CLI 按需安装，没带 CLI 要无感安装，用户顶多负责登录）**

- **路径不再是手敲 input**：Electron 主进程新增 `bridge:pick-dir` / `bridge:pick-file`（`dialog.showOpenDialog`，
  `openDirectory/createDirectory` 与可执行文件过滤），preload 暴露 `pickDirectory/pickFile/openCliLogin`。
  默认工作区、白名单目录每一行、Agent 兜底的可执行文件路径全部带「浏览…」按钮；渲染层只收到用户挑中的那一个
  路径，权限边界没放开。白名单行的取值从 `row.children` 改成按类名查（`dir-path/dir-label/dir-mode`）。
- **CLI 无感安装**：`internal/agent/install.go` 走 `npm install -g @tencent-ai/codebuddy-code`
  （15 分钟超时、失败带末段输出），先 `node --version` 卡 18.20.8——太旧就明说版本不够，装了也跑不起来。
  触发闸门在 connector：只有「原因以 `PATH 与常见安装目录里没找到` 开头 + 没配 `[agents.codebuddy].binary`
  + 没禁用」才算"没装"；用户填了自己路径还找不到是路径写错，不偷偷装。启动（`bridge ui`）发现待装就后台装完
  自动重新探测，进度走快照新增的 `install_note/install_running`（横幅显示，成功 30 秒自动收起，失败留给人看）；
  `POST /api/agents/install` 供界面手动补装（单飞，`202` 立即返回，安装用 Background ctx 不受请求取消影响）。
- **登录**：不代劳。状态页在 Agent 一柱没有可用项时给「自动安装 **/ 打开 CodeBuddy 登录**」两个动作，
  后者由 `bridge:open-cli-login` 开一个 `cmd /k codebuddy` 终端，用户在里面登录一次即可。
- **顺带修掉残留旧名**：`main.cjs` 的 `BrowserWindow title` 仍是「交我衡 · 桌面助手」→「交我衡」。
- 测试：`internal/agent/install_test.go`（版本解析/阈值/原因判别/假 node+npm 全链路跑通/Node 太旧拒绝）、
  `internal/connector/install_test.go`（待装清单门控、装完 redetect、拒绝未知 id 与自定义 binary）、
  `internal/uiserver` 新增三条安装端点用例（原因与 `can_auto_install`、202→自动探测可用、409 门控）、
  `cmd/bridge/ui_test.go`（无感安装胶水：无人点按钮也装上）。`go vet/test ./...` 全绿。
- 真机 Electron（真实云端账号）：状态页只剩「执行中 / 本机 Agent（CodeBuddy 可用）/ 工作区」；
  配置页默认工作区与白名单行都有「浏览…」，Agent 兜底路径也有；`POST /api/agents/install` 对已装好的
  codebuddy 回 409「不需要自动安装」，preload 三个新函数都在。随后退出登录、删临时账号与脚本、关窗。

**10.1 桌面 Agent 定名「交我衡 · 信风」（用户：应该是交我衡 桌面AgentXXX 文艺点；名字候选经用户拍板）**

- 命名过程：桌面助手 → 交我衡 → 连通器（用户指出这只是连通器不算桌面端）→ **信风**（四选一由用户选定：
  信风/青鸟/雁书/风驿）。寓意：信风是稳定可靠、常年吹拂的风，又含「信使/守信」之意——常驻电脑替用户跑腿的桌面 Agent。
- 界面只出现名字，不配「桌面 Agent / 连通器」等角色说明，角色靠文档解释。
- 全量替换（35 个文件）：窗口标题与登录页品牌（`交我衡 · 信风 · 未连上/在线`）、托盘
  （「交我衡 · 信风」「本机 X · 信风 vX.Y.Z」「退出信风」）、手机端设备行
  （「windows · 信风 0.3.1 · 最近在线 …」）与指派表单提示、CLI 用法抬头、doctor 自检样本、
  Electron 菜单与错误文案、README/`docs/12`/ADR、全部代码注释——仓库内不再出现「连通器」
  （`docs/tasks` 历史记录除外）。`docs/12` 标题为「交我衡 · 信风（Desktop Agent）方案」。
- 验证：go vet + trayui/connector/uiserver 测试全绿、`go build`、desktop_bridge_test 7 passed、
  node --check 三件套；重建引擎后真机登录页 `title=交我衡 · 信风 · 未连上`、品牌「交我衡 · 信风」、
  页面无「连通器」残留；随后关窗清理。
- 工作区注意：`apps/client/lib/features/agent/` 下有其它会话今天新增的未提交文件
  （chat_initiative.dart 等，`part of` 未被声明导致 flutter analyze 220 条报错）——非本轮改动，
  未触碰；desktop 域测试不受影响。

**10.2 界面提示文字全部砍掉（用户：提示文字通通不要，我要的就只是简单使用，太啰嗦了）**

- 原则：界面只留标签、控件、状态数字与必要的错误反馈；解释性文字一律删除，作用说明交给文档。
- 删除：登录页标语/两段安全说明/页脚、四页页头副标题、任务与事件流卡片的说明注、
  配置页「默认工作区/Agent/执行闸门/白名单」四段 field-hint、弹窗说明行、Agent 修复卡的原因段
  与探测报告长段落；空态收短（「暂无任务/暂无事件/暂无」）；占位符收短（路径/KEY=VALUE/目录）。
- 收短：按钮与提示——「重启连通引擎」→「重启」、flash 成功提示不带标题（仅失败显示「操作失败」）、
  「已保存/已连接/已退出登录/已重启/已重新探测/正在安装…/已打开登录终端」、
  横幅标题（「引擎未运行/只读状态/事件流断开」）与保存校验等错误只留一句话。
- CSS 清理：删掉 login-tag/login-hint/login-foot/page-hint/modal-hint/field-hint 样式，
  日志行数改用新增 `.logs-meta`。
- 验证：node --check 三件套；真机登录页实测提示类元素 0 个、只剩「账号/密码/登录并连接/连接其他服务器」；
  随后关窗清理。

**10.3 登录页重做：居中、去暗绿色块、删服务器输入（用户：太low了 页面居中 不需要连接其它服务器）**

- 布局：整窗改浅底（`--bg` + 顶部极淡薄荷径向），品牌标记 + 名字 + 卡片收成一列，`place-items:center`
  真正上下居中（实测上下留白 181/181），窗口 460×740 时卡片宽 338。
- 去「low」元素：删掉 560px 品牌水印、深绿渐变底、24px 字距大标题、暖白卡片发光投影；
  改为白卡 + 1px 边框 + 轻投影，名字 14.5px/字距 1.6。
- 删「连接其他服务器」折叠与 `#setup-server`：界面只发 `{username, password}`（`server_url` 仍留给 CLI/脚本），
  回车键只挂账号/密码两个框。
- 文档：desktop-ui README 同步登录页形态与「界面不写说明文字」原则。
- 验证：node --check 三件套；真机 CDP 截图两轮确认居中与无高级项，随后关窗删图。

**10.4 修登录页焦点被快照抢走（用户：一输入密码就自动跳回输入账号）**

- 根因：快照每秒推送，`renderSetup` 每帧都执行 `$('setup-user').focus()`——在密码框打字时
  下一帧焦点即被拉回账号框；同一段还每帧 `clearError()`，登录错误提示也秒被清掉。
- 修复：只在「刚切到未配对」这一帧（`is-unpaired` 类从无到有）聚焦账号框，之后不再抢焦点；
  `clearError` 只保留在提交路径里（`pairFromUI` 提交前显式清）。
- 验证：`node --check`；用 `JIAWOHENG_BRIDGE_HOME` 临时目录强制未配对，CDP 实测——首帧聚焦
  `setup-user`，手动聚焦 `setup-pass` 后 6 秒（跨多个快照帧）焦点仍停在密码框；随后关窗清理。

**10.5 修「web 端吊销不了」（用户：web端 对于设备的吊销交互不正常 吊销不了）**

- 真机复现（Playwright + 真实 API/DB）：点吊销 → 确认 → `DELETE /bridge/devices/{id}` 返回 **204**，
  toast「已吊销」也对；坏在后续可见性——`list_devices` 没过滤 `revoked_at`，已吊销设备仍留在列表、
  统计「设备」也不减一，卡片上「吊销 / 重命名 / 指派」照旧可点，再点一次就弹
  「设备不存在或已吊销」——用户看到的就是「吊销不了」。
- 后端：`repository.list_devices` 加 `AND revoked_at IS NULL`（列表与 `bridge_status` 统计共用它，
  两处一起生效；库里 `revoked_at` 行保留做审计）。
- 客户端：吊销后设备从列表消失；`_knownDeviceNames` 记住见过的设备名，历史任务不退回「未知设备」；
  已吊销卡片兜底不再渲染任何动作按钮。
- 测试：集成测试 `test_queued_task_cancels_without_the_device_and_revoke_expires_it` 改为断言
  吊销后 `/devices` 为空、`/status.devices == 0`（此前后端测试断言的正是「仍列出已吊销」）；
  Flutter 新增「吊销成功后设备从列表与统计消失、历史任务仍记得名字」，desktop_bridge_test 8 passed。
- 验证：pytest 该用例 1 passed（jiawoheng_test 库）；ruff check/format 通过；重建 api 容器后用
  Playwright 真机走一遍——吊销后设备立即消失、设备数归 0、toast 正常。
- 遗留：探测用的 `revoke_probe` 账号与 `.tmp/pw-profile` 需要清理（清理命令当时没拿到审批）。

未完成 / 未验收：

- Android 真机点击与对照 v8 原型的视觉验收本轮没跑；构建与 widget 测试只保证编译通过、行为与文案正确，不等于版式与手感验收。
- 全仓 `dart format --set-exit-if-changed lib test` 仍报 2 个文件需重排：`features/journal/review_charts.dart` 与 `test/client_test.dart` 新加的 `/week` 固件。
  两处都在另一任务的未提交改动里；CI 用的是同一版本 Flutter 3.50.0，这一步会在 CI 上红。本任务不代为格式化，收拢那批改动时需一起跑。
- 任务结果**不写回**待办状态与时间线，只在 `task_links` 回指；写回口径待产品决定（docs/12 §10 Q7）。
- 真实 CLI 只冒烟了 CodeBuddy；Codex / Claude Code / Qoder 仍未接真机（本机没有可用可执行文件）。
- `resume`（续会话）与运行中追加指令对真实 CLI 仍未打开，能力清单只报 `stream` / `cancel`。
- 多实例扇出、推送通知、产物走 `media`、事件保留期清理与连通器日志轮转未实现。
- 桌面界面只到「本机 `npm start` 能跑」：没有安装包与开机自启（窗口/任务栏品牌图标已有）；
  配置写回会丢注释（旧值留 `config.toml.bak`）；引擎重启不恢复上一进程的待审批会话，
  这些任务在云端挂到 `timeout_minutes` 才按 `approval_timeout` 收尾。
- 公网 TLS 部署未做；当前只按本机 Compose / LAN 验证。
- 本轮改动**尚未提交**。独占的本任务文件：`apps/api/app/modules/bridge/`、`apps/desktop-bridge/`、`apps/desktop-ui/`、`apps/client/lib/features/desktop/`、`apps/client/test/desktop_bridge_test.dart`、
  三份 bridge 迁移、`docs/12-desktop-bridge.md`、`docs/adr/0003-desktop-bridge.md` 与本任务卡；共享文件里未提交的部分只属于本任务的有
  `apps/api/app/main.py`（只多两个 bridge 路由注册）与 `apps/client/lib/shared/api/client.dart`（204 空响应体的修复）。
  `apps/desktop-ui` 需要单独的 `package.json` + `package-lock.json`（Electron 依赖不进 npm workspaces，见其 README）。
  与另一任务混在同一批未提交改动里的共享文件是 `packages/contracts/openapi.json`+`schema.d.ts`、`apps/client/lib/shared/api/contracts.dart`、
  `apps/client/lib/features/journal/mine_page.dart`（该文件同时含本任务的桌面入口卡片与对方上千行的 journal/反思改动）、
  `apps/client/test/client_test.dart`、`infra/nginx/default.conf` 与 docs 索引。另一任务已把 agent/health/journal 的主体提交为 `fe337f7`（不含 bridge 文件，
  `shell.dart` 的未提交改动全部属于它），剩下的这一片要按任务拆开提交时 `mine_page.dart` 需要按行拆。
