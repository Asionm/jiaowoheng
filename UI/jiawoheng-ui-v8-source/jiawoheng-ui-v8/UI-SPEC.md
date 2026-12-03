# 交我衡 UI 方案 V8（可交给开发 Agent）

## 一、定位

**Agent 主导的个人学习和健康生活助手**。包含两个可独立工作的功能域：**健康**（饮食、运动、生理/心理、碳足迹）与**计划**（日程、待办、专注、提醒）。**我的**是生活档案和用户设置中心。

产品原则：**AI 重要，但基础功能不依赖 AI；主动建议，但不擅自执行；一条数据，多处复用；可回溯、可纠正、可关闭。**

## 二、一级导航（固定四个）

1. **Agent**：最值得处理的一条主动提醒、跨模块概览、常用任务直达、全局文字/图片输入。
2. **健康**：饮食与估计热量、运动、睡眠与压力自评、活动碳足迹。用户可不用 Agent 直接记录。
3. **计划**：完整月/周日历、任意日期日程与待办、番茄钟、提醒。用户可不用 Agent 直接操作。
4. **我的**：按日时间线、周报、Agent 与数据开关、连接授权状态、退出登录。

不再额外设置独立的“历史/轨迹”一级页：历史细节留在两个功能域，跨域反思汇总放在「我的」。

## 三、关键交互链路

### A. 输入框拍照 / 上传（重点修订）

- 始终存在的 Agent 底部输入框，在左侧有 **＋**。
- 点击弹出：`拍照`、`上传图片`；选择后缩略图出现在输入框上方，可删除。
- 用户点击发送，生成有图片的聊天消息。
- 图片识别真正接入后，Agent 通过多模态模型返回候选菜品、份量和置信度；展示可编辑确认界面。
- **用户确认后才保存**：同一个 `meal_id` 关联食物、能量估值、碳估值、照片、模型版本与估算来源。
- 直接点击「健康 → 记录饮食」可走手工表单，不要求拍照。
- 当前 V8 原型仅进行本地图片预览和手动候选确认；不调用视觉模型。

### B. 主动日程协调

- Agent 从用户授权的应用内日程与待办识别冲突。
- 展示依据、建议与将要修改的项目，提供「确认执行 / 忽略」。
- 用户确认后调用同一套待办/日历服务，更新时间并生成事件日志。
- 忽略后同类同一事件不重复提醒；配置开关可彻底关闭主动建议。

### C. 日历

- 可跨月跨年切换，月视图与周视图。
- 日期点击后加载当天日程/待办；可对任意未来日期创建计划。
- 固定日程在 Agent 规划中作为不可修改约束。
- 建议增加日期/时区统一服务端校验、跨天事件、重复事件和日历同步，但不属于最小交互原型。

### D. 「我的」时间线日报与周报

- 日报结构：日期 → 一句话 Agent 总结 → 完成任务/专注/饮食/运动统计 → 时间排序的生活事件。
- 时间线事件可附图片，覆盖饮食、运动、完成待办、计划日程、Agent 执行行为。
- **计划事件不等于实际出席**，展示文案中区分计划和完成。
- 缺失记录不等于没有发生。真实日志需区分`planned`、`recorded`、`completed`和`estimated`。
- 周报统一汇总持久化事件与统计，提供可解释的阶段性观察，不能诊断心理/身体疾病。

### E. 「我的」设置与退出

- 开关：主动建议、健康主动询问、低碳建议、健康页面数据、碳足迹展示、每周总结。
- 设置控制算法及通知服务，同时影响数据权限，但关闭功能不等于删除历史。
- 退出需要确认；真实版调用认证服务注销、删除敏感本地缓存，并返回登录页。
- V8 仅模拟前端退出（返回演示登录页），没有真实的校园 SSO。

## 四、推荐真实开发的数据结构（草案）

| 实体 | 建议字段 |
| --- | --- |
| UserProfile | user_id, preferences, enabled_features, consent_scopes, timezone |
| CalendarEvent | id, user_id, start_at, end_at, title, fixed, source, status |
| Task | id, user_id, due_at, estimated_minutes, title, status, linked_event_id |
| Reminder | id, user_id, remind_at, title, delivery_channel, enabled |
| MealRecord | id, user_id, occurred_at, image_ref, items, portions, energy_range, carbon_range, sources, confirmed |
| ExerciseRecord | id, user_id, occurred_at, activity, duration, estimated_activity_energy_range, source |
| WellbeingCheckin | id, user_id, occurred_at, sleep_hours, stress_self_rating, energy_self_rating, source |
| CarbonActivity | id, user_id, occurred_at, activity_type, quantity, factor_id, boundary, carbon_range, scenario_or_actual |
| LifeEvent | id, user_id, occurred_at, event_type, source_entity_id, status, attachment_ref |
| AgentSuggestion | id, user_id, trigger, evidence, suggested_tools, confidence, status, expires_at |
| AgentActionLog | id, suggestion_id, tool, params, approved_by_user, executed_at, result |

建议引入统一 `LifeEvent` 时间轴作为日报与周报的数据底层，避免每个模块各写一套统计。

## 五、可交付 MVP 的实现顺序

**P0：基础可用。** React + TypeScript H5；健康、计划、我的四页；日历增删改查；任务完成状态；全局图片上传；日报时间线；PostgreSQL 持久化。

**P1：Agent 闭环。** FastAPI Agent 编排；任务冲突检测；可追踪的工具调用；执行前确认；忽略策略；用户偏好开关。

**P2：多模态营养与碳足迹。** 图片安全上传、食物识别和份量确认；营养数据源；可追溯的碳排放因子；能量/碳区间的不确定性描述。

**P3：外部集成。** 校园日历与统一身份认证、穿戴设备、可靠的系统提醒渠道（仅在获得授权并满足平台条件后）。

## 六、视觉规范

- 品牌主色：深森林绿 `#285d4b`；暖白底 `#f8faf6`；薄荷绿 `#ecf5eb`。
- 标题层级：22–24px；卡片标题 12–14px；元信息 9–11px（生产版应按可访问性要求调大）。
- 移动端底部导航固定四项；Agent 输入栏始终固定在导航之上。
- 主动建议每次最多突出一条，附证据和确认操作。
- 照片不单独占据健康首页的视觉中心，而是以**全局输入附件**进入；健康记录列表和日报时间线可显示缩略图。

## 七、UI 评审演示脚本

1. 登录后进入 Agent 首页，发现下午论文待办与讨论时间冲突。
2. 点击「查看调整建议」，确认修改；切换计划查看调整后的时间。
3. 用 Agent 输入框左边的 `＋ → 上传图片` 选择一张食物照片。
4. 图片出现在输入框中，点击发送，再确认食物与份量。
5. 健康页显示热量和碳足迹估算；我的 → 每日时光显示带照片的事件。
6. 在计划页切换至下个月，选择未来日期创建日程。
7. 我的 → 设置 → 关闭主动建议；返回 Agent 验证无主动催促。
8. 我的 → 设置 → 退出登录 → 二次确认 → 演示登录页。
