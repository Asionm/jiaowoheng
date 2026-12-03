# 每日三问与主页主动性

日期：2026-11-19。分支：`main`（未提交，见文末）。状态：待验收。

## 本轮目标与交付

用户要求：主页必须"智能体主动给状态、主动问"，不能被动；Android 侧按用户的习惯时间在通知栏之类的系统入口一天主动问三个问题；
主动性先在主页体现，后续接入无感知的用户画像支撑个性化主动性。
两轮修正把主页定性为：主动性建立在无感知上，所以页面不能显示"什么时候会问"，问题必须默认给可点的选项；
主页正文主要是给建议（ddl 快到了、提前几天、哪些事重要）与主动关心（夜很深了别熬夜），
不要"从这里开始"那排领域入口卡，也不要"可以试试"这类功能推荐。

交付一条完整链路，覆盖后端、契约、Flutter、Android 原生与「我的」开关：

1. 主页首屏由智能体开场：`GET /api/v1/agent/initiative` 一包返回它自己看到的现状（`state`，今天记了几笔、完成几件、截至几点）、
   主动提醒与关心（`notices`）与当下该问的那一条。没有任何一条来自客户端拼装。
   `notices` 是这一屏的正文：`deadline` 按"已过截止 N 天 → 今天到期 → N 天后到期"写成具体的一句话（最多三条，点进去直接到计划页），
   `caring` 只有两种——23:00—04:59 的"夜已经很深了"和"平时会记、但断了 2—5 天"的记录空档；一直没用过的人不催。
   到期/逾期只在 `notices` 说一次，`state` 那句只讲记录，避免同一件事重复出现。
   主页不显示排期——没有"下一问在几点"、没有三问进度、没有槽位药丸；主动性建立在无感知上，不该让用户按点等待。
   `plan`/`upcoming` 里的时刻只交给系统闹钟登记，不落到画面上。
2. 一天三问，钟点来自用户真实记录节奏：`agent.inquiries` 以 `(user_id, local_date, slot)` 唯一约束一天最多三条；
   时刻取 `journal.public.record_rhythm` 近 28 个完整日的首/末次记录中位钟点，样本不足 4 天退回 09:00／14:00／20:30。
3. 问法一律先点选、不先打字：今日安排给到期/逾期任务当选项，晚间收束优先给今天真实发生过的事件标题，
   没有可用事实时退回三条现成的话；当下精力是 1–5 分点选。只有确实拼不出选项（未授权读计划、也没有待办）才让用户写一句话。
   回答走 `POST /agent/inquiries/{id}/answer`，"先不用"走 `/dismiss` 只关正在看的这一条。
4. Android 到点通知：MethodChannel `jiawoheng/proactive` → `ProactiveReminders.kt` 挂 `AlarmManager`，
   `ProactiveReceiver` 到点发通知栏，点通知回到应用只决定主页先问哪一条；开机与更新后按本地清单重挂。
5. 「我的 → 设置 → 每日三问」新增 `proactive_questions` 开关，关掉后不再生成问询，主页的现状那句与到期提醒、关心仍然保留。

无感知画像的落点已留出：本轮的个性化只读 `record_rhythm` 这一张事实表，主页正文只引用已授权模块的真实事实
（任务截止时间、当日记录、连续没记录的天数），没有新增任何"让用户填偏好"的入口。后续画像应继续长在这条链路上。

## 打扰与安全的边界（已实现并有用例）

- 静默时段 22:00—08:00 不抛问题；主页仍报那句现状并照常给出到期提醒，深夜那条"别熬夜"的关心正是这个时段说的，
  但页面不写"下一问几点"、不显示三问进度。
- 到点未答满 6 小时按 `expired` 作废，不积压、不补发；同一槽位连续三次"先不用"后该槽位静默 7 天。
- 关闭总开关 `proactive` 后当日既不问也不提醒；只关 `proactive_questions` 是不问，`notices` 该说的照说。
  两种情况都不会让主页空屏，`GET /agent/initiative` 仍返回状态句。
- `deadline` 提醒受 `agent_planning_access` 把关，未授权时一条都不出现；`caring` 只说钟点与"多少天没留下记录"这类看得见的实事，
  不评价人、不猜身体状态，且只在"平时会记、这几天断了"时才开口，今天已经有记录就不再提。
- 回答本身总存在问询行里（用户明确说出的话），但只有 `health_nudge` 在写入那一刻仍授权才补一条健康自报；
  计划类问题只引用已有待办事实，不改任务状态、不新建待办。重复提交返回第一次结果，不重复写记录。
- 状态句与问题只按 `health_visible` / `agent_planning_access` 等现有授权取数，不为主动性另建旁路。
  晚间选项同样受 `agent_planning_access` 把关，未授权时退回通用说法而不是事件标题。
- 通知不等于已读：Android 未授权通知时不假装送达，主页卡片写明"系统通知没开权限，我只能在你回到应用时问一句"；
  拿不到"闹钟和提醒"授权时退化成 15 分钟窗口，同样不把窗口说成准点。

## 产品验收

1. 冷启动进主页：第一屏顶部即智能体开场那句现状，正文是它主动给的提醒与关心（哪件事过了截止、哪件今天到期、哪件几天后到期、
   夜很深了别熬夜），有到期任务时不出现"这会儿没什么要问的"；页面上不出现"想聊点什么？"这类被动问候，
   也没有"从这里开始"那排领域入口卡和"可以试试"功能推荐，更不出现任何"几点问、今天问了几问、还剩几问"的排期线索。
2. 到期那条一点就跳到计划页去处理，卡片不解释自己是第几问、也不复述规则；当下有该问的一条时问法默认给可点的选项，
   选一句 → 卡片接着问下一条已到点的问题；精力那条点 1–5 分只提交那个数字；
   只有那条本身没有选项（未授权读计划的今日安排）才出现输入框。提交后不需要用户再操作，也不显示这条是"第几问"。
3. 点"先不用"后只换掉当前这条问题，其余两条的状态不变（时刻不再显示在页面上）；连点三天同一槽位"先不用"，第四天该槽位不再出现。
4. 22:00—08:00 打开主页：不弹问题，现状那句照说，已过截止/今天到期的事仍然提醒，23 点后多一句"夜已经很深了"；不报"下一问几点"。
5. 「我的 → 设置 → 每日三问」关闭后重开主页：不再排新问题，但到期提醒与深夜关心仍在；只有同时关掉总开关 `proactive`，
   页面才只剩那句现状与"这会儿没什么要问的，你先忙"。重新打开后恢复。
6. Android 真机：到点通知出现在通知栏，锁屏只显示"交我衡想问你一句"；点开后主页先问那一条；
   先在系统里关掉通知权限，主页应出现未授权那句说明。

## 本轮验证与兼容性

实际执行的检查：

- 后端单测与集成测试：`apps/api/tests/integration/test_agent_inquiries.py` 15 项全过（三问唯一、时点派生与退回、
  过期作废、静默规则、关闭开关、晚间问题只能点选项、选项取自当日事件、回答落健康自报的授权重验、幂等重放、明日预告，
  以及本轮新增的：到期提醒按"已过截止/几天后"落到 `notices` 且不重复出现在 `state`、关掉每日三问后提醒仍在、
  `deadline` 需要 `agent_planning_access` 与 `proactive` 同时打开、深夜关心与记录空档这两句且只有这两句、当天已有记录就不再提空档）；
  全量 `pytest apps/api/tests` 在 `LLM_*` 清空、`DATABASE_URL` 指向专用测试库（`jiawoheng_test`）下
  **503 passed**（2026-11-19）。带真实模型密钥跑同一集会因"回复正文由模型生成"而打断确定性断言，属既有测试口径，不是本轮回归。
- 架构边界 `scripts/check_architecture.py`、本轮文件的 `ruff check` 与 `ruff format --check` 通过
  （`ruff format` 重排了 `initiative.py` 里两处本就该合并的单行返回）。
- 契约：`scripts/export_openapi.py` 重新生成 `packages/contracts/openapi.json`，
  `openapi-typescript` 生成 `schema.d.ts`，`scripts/export_dart_contracts.py` + `dart format` 生成 `contracts.dart`；
  新增 `Initiative`/`InitiativeNotice`/`AgentInquiry`/`ProactiveState`/`InquiryAnswer` 与 `Preferences.proactive_questions`，未手改生成物。
  上一轮"选项优先"只改了服务端给出的 `prompt`/`options` 取值、没改字段形状；本轮主页正文换成人话提醒才是真的加了 `notices`，
  所以三处生成物都重新跑过，Dart 侧多出 `InitiativeNotice`。
- 客户端：`flutter analyze` 只剩另一项任务里 `lib/features/desktop/desktop_page.dart` 的 `unused_import`（本轮未触碰）；
  `flutter test test/proactive_initiative_test.dart` 11 项全过（首屏开场、提醒一句直接跳计划页而不是自我解释、
  既无提醒也无问题时才安静、选项/评分/兜底输入三种答法、先不用范围、主页不出现任何时刻与槽位与额度、也不再出现
  "从这里开始"与"可以试试"、旧后端退回、交给系统通道的时刻数据、通知未授权说明）；全量 `flutter test` **76 项全过**。
- Android：`flutter build apk --debug` 在本轮最后一次改动后重跑（产物 10:26，晚于所有 Dart 与 Kotlin 改动）；
  用 `aapt dump xmltree` 核对这个 APK 的已合并清单含
  `POST_NOTIFICATIONS`、`RECEIVE_BOOT_COMPLETED`、`USE_EXACT_ALARM`、`SCHEDULE_EXACT_ALARM`（清单里限 `maxSdkVersion=32`）与
  `ProactiveReceiver`（`exported=false`，`BOOT_COMPLETED` + `MY_PACKAGE_REPLACED`），
  并用 `dexdump -f` 在全部 14 个 dex 里确认 `com.jiawoheng.jiawoheng_client` 下
  `ProactiveReminders`/`ProactiveReceiver` 与 `MainActivity` 同时在包内。debug 包不含 `libapp.so`（Dart 走 JIT，
  装在 `kernel_blob.bin` 里），所以 Dart 侧改动只能靠"APK 时间戳晚于源码"确认，不能靠 native 库里搜字符串。
- `flutter build web --no-web-resources-cdn` 通过，`apps/client/build/web/main.dart.js`（10:25，5.2 MB）已按最后一次改动重新构建
  （本机 5174 直接读这个目录）。契约复核：重新跑 `export_openapi.py` + `openapi-typescript` + `export_dart_contracts.py` + `dart format`，
  `openapi.json` 与 `contracts.dart` 与仓库现状逐字节一致，说明没有漏生成。
- 未在真实浏览器里看过这一屏：桌面端的浏览器面板当时没有可见画布（viewport 0x0、`visibilityState=hidden`），
  截图与点击都不可用，Flutter Web 在隐藏页里不构建语义树，所以拿不到结构快照。
  画面证据来自 widget 测试的真实渲染，不是浏览器；需要人在打开的浏览器里过一遍。
- 本机 5174 现在仍在跑旧镜像：`GET /api/v1/agent/initiative` 返回 404，而 `/agent/briefing`、`/agent/status` 返回 401
  （路由存在，只是要登录）。404 会让客户端按设计退回旧首屏，所以不重建 API 容器、不迁移本机库，
  在浏览器里看到的是"旧问候首屏"，不是本轮主动性。这一步需要人确认后执行，未代为重启容器或跑迁移。

兼容性：

- 旧后端没有 `/agent/initiative`（404）时，客户端退回原来的问候首屏，不报错、不空屏；`/agent/briefing` 保持原样，
  主页把主动问询与已有那条建议合并进同一张卡，一屏仍只有一个主动区。
- 通知能力是纯增量：Web/iOS 侧 `proactive_web.dart` 是无操作适配，主页不因此多任何提示；
  Android 未装插件或通道异常被吞掉，不阻塞首屏（`applyInitiative` 为 fire-and-forget）。
- 没有新增第三方依赖：Android 用平台 API + MethodChannel 实现，`pubspec.yaml` 未改动（本机 pub.dev 不可达）。
- 迁移 `20261118161047__agent_inquiries.sql` 为追加；`preferences` 是整份 JSONB 替换、字段缺省为 true，
  所以新字段无需迁移，但旧客户端点一次"保存偏好与授权"会把每日三问重置回开启（与既有布尔偏好同样的行为，已在 06 记录）。

## 未完成项

- 待做的两步验收前置：重建本机/服务器的 api 与 worker 容器并应用迁移 `20261118161047`，然后在浏览器里过一遍主页；
  这一步涉及重启正在服务的环境，未擅自执行。
- 真机未验证：通知是否按点到达、各厂商省电/后台限制下的送达率、开机重挂的实际效果、授权弹窗时序。
  本轮只证明了编译、清单合并与类进入 APK。
- 灵动岛是 iOS 形态，本应用不交付 iPhone；Android 侧对应形态是通知栏 + 系统闹钟，没有实时活动等价物。
- Web 无后台通道，到点不会提醒，只能进应用看。
- 跨模块统一的曝光预算计数器、建议质量反馈回收仍未实现；三问额度目前由问询引擎自身把关。
- 个性化目前只有"记录节奏"一项；用户画像（作息、压力周期、常用模块）尚未接入，`initiative.py` 的
  `habit_anchors()` 与 `plan_day()` 是后续接入点。
- 主页卡片未做视觉稿对照验收（V8 原型没有主动问询这一屏），样式沿用现有深绿主卡的排版。

## 先前拦路的一项（本轮不复现）

早一轮全量 `flutter test` 里 `apps/client/test/planning_usability_test.dart` 的
"week is expanded by default and month shares date selection and task creation" 失败
（`find.bySemanticsLabel(RegExp('^选择日期：'))` 命中 42 个，期望 7 个）。那条断言只存在于工作区未提交的计划页改动中，
属另一项进行中的任务，本轮未触碰计划页选择器语义。本轮最后一次全量 `flutter test` 76 项已全过，该用例不再失败。

## 工作区撞车（本轮实际遇到并已恢复）

同日另一个会话在同一批文件上推进"委派建议"，09:17 的一次回退把本轮已改好的
`agent.dart`/`chat_controller.dart`/`chat_actions.dart` 打回提交前状态：`chat_initiative.dart` 成了孤儿 `part`，
`flutter analyze` 报 213 项、9 条主动性用例连带失败。处理方式是先证明这些文件从 stash 基线 `2ba9766` 起没有新提交
（`git log --oneline 2ba9766..HEAD -- <path>` 为空），再逐个 `git show "stash@{0}:<path>"` 恢复，
没有 `git stash pop`、没有覆盖对方同时在改的 `mine_page.dart` 与计划页测试；`initiative.py` 里对方的 `delegation_plan` 挂钩
与本轮的 `notices` 一起保留。结论：同一工作区并行写主页会互相回退，需要串行或隔离工作区。

## 提交

按会话授权执行，本轮尚未提交。注意工作区同时存在其他任务的未提交改动
（桌面连通器、委派/主管、知识语料、计划页易用性），生成契约 `openapi.json`/`schema.d.ts`/`contracts.dart` 里混有这些功能的字段，
且索引里已有上一轮 `git add` 暂存的一半改动，需要人决定是整体现状提交还是先按功能拆分。
