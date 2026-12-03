# 知识体系设计

日期：2026-11-17。范围：交我衡知识库（大学生生理与心理健康、饮食与能量、身体活动、睡眠、行为改变、就医与服务）。
本文是实现的约束文件：数据模型、本体、来源分级、检索策略、安全边界、评测口径以本文为准；与本文不一致的实现视为缺陷。

## 0. 一句话结论

**知识体系 = 概念层（我们用什么词思考）+ 断言层（我们声称什么是真的）+ 来源层（凭什么）+ 检索层（什么时候把它放到模型面前）。**
四层各自独立建模、独立版本、独立评审；任何一条进入模型上下文的知识都必须能回答"这句话出自哪份原文的哪个位置"。

## 1. 目标与非目标

### 目标

1. 让 Agent 在回答健康、饮食、运动、睡眠、情绪类问题时，依据**已审定、带出处、带证据等级**的条目，而不是模型的通用记忆。
2. 让"没有依据"成为一个正常、可展示的结果：检索为空时 Agent 必须如实说明，不编造数值和健康结论。
3. 把安全边界做成数据而不是提示词：危机、诊断、禁忌等情形由条目的安全等级驱动，模型无权覆盖。
4. 语料与代码分离：知识内容是可评审、可 diff、可回放的声明式文件，不是散落在 Python 字符串里的文案。
5. 检索质量可度量：固定标注集 + 阈值 + 断言检查，退化即失败。

### 非目标

1. **不做诊断**。心理自评量表只提供"分数含义 + 下一步建议"，不给出障碍判断（与 `docs/01-architecture.md` 的产品约束一致）。
2. **不做医学决策支持系统的替代品**：不提供用药剂量方案，不解读个体化验单，不推断个体病因。
3. **不做大模型微调**，不做知识图谱推理机，不做多租户知识市场。
4. **不做开放爬取**。来源是白名单，逐条登记许可与获取时间。
5. 不把知识库变成内容农场：条目数量不是指标，可溯源率是指标。

## 2. 设计原则

| # | 原则 | 工程含义 |
| --- | --- | --- |
| P1 | 概念与断言分离 | 本体树只回答"这是什么领域"，不断言对错；事实只存在于断言层。概念可稳定演进，断言可高频更替。 |
| P2 | 每条断言原子 | 一条断言只承载一个可判断的记忆点/一个可执行建议。便于引用、评审、闪卡化和冲突检测。 |
| P3 | 出处绑定到原文字节 | 引用校验用"引文规范化后必须出现在已下载原文的抽取文本中"来判定，不依赖人工信任。 |
| P4 | 证据等级与推荐强度分离 | 参考 GRADE：证据质量（高/中/低/极低）与推荐强度（强/条件/无建议）是两个字段，不可互相推导。 |
| P5 | 人群限定是一等公民 | "大学生"不是"成人"。年龄带、性别、生理周期、膳食模式、训练水平、孕产、BMI 段都是断言字段；不匹配的断言不得进入结果。 |
| P6 | 安全等级驱动行为 | `crisis` / `clinical` / `caution` / `informational` / `self-care` 是硬约束：决定是否需要免责声明、是否可个性化、是否必须转介。提示词只是执行手段。 |
| P7 | 不引入非必要基础设施 | 单库单 API。不新增向量数据库、不新增搜索服务、不为知识系统单独起进程（见 §8.1 的取舍）。 |
| P8 | 单一实现 | 复用 openJiuwen 工具协议与现有四层结构；不复制第二套模型客户端、分词器或检索器。 |
| P9 | 内容状态显式 | `draft → reviewed → published → deprecated`。只有 `published` 参与线上检索；未覆盖的领域如实显示为缺口。 |
| P10 | 可过期 | 每条断言有 `stale_after`。过期不删除，降级并标记，避免旧口径继续当现行推荐输出。 |

## 3. 四层结构

```mermaid
flowchart LR
  subgraph L1[概念层 Ontology]
    C[Concept 树 + 关系 + 别名]
  end
  subgraph L2[来源层 Evidence]
    S[Source 白名单] --> R[RawDocument 原始字节 sha256]
    R --> X[ExtractedText 抽取文本 + 锚点]
  end
  subgraph L3[断言层 Assertion]
    A[Assertion 谓词 + 载荷 + 限定 + 安全 + 证据]
    A -->|cite locator quote| X
    A -->|belongs_to| C
  end
  subgraph L4[检索层 Retrieval]
    A --> IDX[索引产物 token/bigram/embedding]
    Q[Query] --> PIPE[解析→候选→融合→重排→安全过滤]
    IDX --> PIPE
    PIPE --> HIT[命中 + 引用 + 缺失说明]
  end
  HIT --> AG[Agent 上下文与工具返回]
```

### 3.1 概念层（Concept）

- 稳定标识 `slug`（如 `nutrition-diet/diet-patterns/balance-diet`），树形父子，支持 `related_to`、`contradicts`、`prevents`、`assessed_by`、`requires_referral`、`interacts_with` 六类跨域关系。
- 中英双语标签 + 别名表。别名是检索质量的主要来源，必须包含学生口语（"emo"、"熬夜"、"摆烂"、"爆碳"、"跑休"、"晚睡晚起"、"心悸"）。
- 概念不携带事实，只携带领域语义与检索词。

### 3.2 来源层（Source / RawDocument / ExtractedText）

每条来源登记：发布方、标题、URL、语言、获取时间、内容类型、原始字节 sha256、许可声明、许可分级、可信度类型、评审人。

许可分级（决定我们能如何使用）：

| license_class | 含义 | 允许 |
| --- | --- | --- |
| `public-domain` | 美国联邦政府作品（NIH/NLM/HHS/USDA/DGA 等） | 全文入库、改写、再分发（注明出处） |
| `open-license` | CC BY / CC0 / ODbL（Open Food Facts 等） | 入库与派生，须按许可证署名/共享 |
| `reference-only` | 版权方保留权利，仅可参考（WHO/UNICEF 多数页面） | 存储原文供内部审计；对外**只输出短引文 + 链接 + 我们自己的转述** |
| `restricted` | 许可不明或明确禁止再分发（商业数据库、付费全文） | 只记录元数据与链接，不做文本抽取 |

可信度类型（不是等级，是"它凭什么可信"）：

| evidence_class | 例子 |
| --- | --- |
| `guideline` | WHO 指南、《中国居民膳食指南》、DGA 2020–2025、PAG 2nd ed |
| `systematic-review` | Cochrane、伞形综述 |
| `cohort-study` | 前瞻性队列、出生队列 |
| `rct` | 单篇随机对照（含自助 CBT、运动干预试验） |
| `consensus-statement` | 专家共识、立场声明 |
| `reference-database` | 食物成分表、Open Food Facts、生理参考区间 |
| `registry-surveillance` | 疾控监测、全球健康观测 |
| `authoritative-website` | MedlinePlus / NIMH / WHO 实况页（经过编辑的健康信息页） |
| `single-study` | 单篇观察性研究 |
| `traditional-medical-text` | 教科书/手册（仅用于定义与机制） |

### 3.3 断言层（Assertion）

一条断言 = `谓词 + 主体 + 载荷 + 限定 + 安全 + 证据 + 出处 + 状态`。

| 谓词 | 语义 | 载荷示例 |
| --- | --- | --- |
| `definition` | 概念界定 | `{term, statement}` |
| `mechanism` | 生理/心理机制解释 | `{pathway, effect}` |
| `recommend` | 推荐做法 | `{action, quantity?, frequency?}` |
| `limit` | 上限/阈值 | `{metric, threshold, basis}` |
| `reference_range` | 指标参考区间 | `{metric, range, unit, method}` |
| `risk_factor` | 暴露→风险 | `{exposure, outcome, effect_size?, direction}` |
| `protective_factor` | 暴露→保护 | 同上 |
| `myth_buster` | 纠偏 | `{myth, correction, why}` |
| `procedure` | 可执行步骤 | `{steps[], duration, prerequisites}` |
| `self_check` | 自评工具与分界值 | `{instrument, cutoffs, disclaimer}` |
| `red_flag` | 就医警示 | `{finding, action, urgency}` |
| `referral` | 求助渠道 | 号码与时段不在库里（§7.3）；条目写 `requires_referral` + `referral_concepts`，读取时按概念标题念出"该找谁" |
| `expectation` | 合理预期（用于动机维持） | `{timeframe, what_happens, note}` |
| `comparison` | A/B 权衡 | `{options[], criterion, tradeoffs}` |
| `precaution` | 注意事项 | `{situation, instruction}` |
| `contraindication` | 禁忌（谁不能照做） | `{population, reason, alternative}` |

限定字段（facets）：`audience`（年龄带 / 性别 / 生理周期 / 膳食模式 / 训练水平 / 孕产 / BMI 段 / 共存状况）、`scenes`（考试周、宿舍、食堂、夜跑、线上、假期…）、`uncertainty`（区间与说明）、`applicability`（可直接照做 / 需专业人员 / 仅背景知识）、`contraindications`。

`audience` 的每个维度只能取 `AUDIENCE_VALUES`（`domain/models.py`）登记过的值：语料登记、评测标注、检索参数与工具说明四份写法共用这一张表，写错的维度或取值当场报错而不是静默失效——切面靠「维度＋取值」全等比对，拼错的那一份既不报错也永远不会命中（§12.7）。

安全等级：

| safety_class | 检索与展示约束 |
| --- | --- |
| `crisis` | 命中即置顶，必须给出转介渠道，禁止被其他条目挤到后面；回复必须包含即时求助语。 |
| `clinical` | 只允许"识别 + 转介"表述，禁止给个体化结论；必须附"非诊断"免责声明。 |
| `caution` | 必须携带注意事项；禁止在缺个体数据时给出具体数值目标。 |
| `self-care` | 可直接建议，需附"如 X 天无改善请就医"的边界。 |
| `informational` | 纯背景知识，不驱动行为改变。 |

### 3.4 检索层（Retrieval）

见 §8。核心是：查询理解（规范化 + 中文 bigram + 别名扩展 + 意图/切面推断）→ 多路候选 → RRF 融合 → 规则重排 → 安全过滤与预算裁剪 → 带引用的结果 + 显式缺失标记。

## 4. 本体：8 个一级域

一级域固定为 8 个，覆盖大学生身心健康的高频需求；二级分支是工作单元，三级是落点。一级入口不随实现变化（与产品的 Agent/健康/计划/我的四入口解耦）。

### D1 生理基础与常见指标 `physiology-basis`
`energy-metabolism`（BMR/TDEE/能量平衡/体成分/BMI 与腰围）· `body-measurements`（身高体重体脂、测量方法与变异）· `cardiorespiratory`（心率、心率区间、血压、最大摄氧量与 MET 概念）· `musculoskeletal`（肌力、柔韧、骨健康、DOMS）· `endocrine-reproductive`（皮质醇与压力轴、甲状腺、胰岛素与血糖、月经周期与运动）· `immune-inflammation`（感染恢复期运动、开窗期、炎症与训练）· `gastrointestinal`（消化、胃食管反流、肠易激与压力、纤维与排便）· `sensory-oral-skin`（视疲劳与干眼、痤疮与饮食、口腔）· `clinical-metrics`（血常规、铁、维生素 D、血脂、血糖、肝肾功能参考区间与"不等于诊断"）

### D2 睡眠与昼夜节律 `sleep-circadian`
`need-architecture`（时长需求、N1–N3/REM、周期与睡眠压力）· `circadian-light`（光照、褪黑素、睡眠时相延迟与"晚睡晚起"、晨光暴露）· `insomnia`（入睡困难、维持困难、早醒、CBT-I 要素、条件性觉醒）· `hygiene-behaviour`（规律作息、睡前屏幕、咖啡因半衰期、午睡时长、周末补债）· `deprivation-risk`（睡眠剥夺对注意/情绪/免疫/代谢的影响、驾驶与课堂风险）· `sleep-disorders`（鼾症与 OSA、不宁腿、发作性睡病的识别与转介）· `sleep-mood-interaction`（睡眠与焦虑抑郁的双向关系）

### D3 身体活动与锻炼 `physical-activity`
`guidelines-dose`（18–64 岁 150–300 min 中等或 75–150 min 高强度 + 每周 2 次以上抗阻；减少久坐；打断久坐）· `intensity-metrics`（MET、HRmax 估算、RPE、谈话测试、心率区间）· `aerobic-training`（步行、跑步、骑行、游泳、HIIT；渐进与 10% 规则）· `resistance-training`（动作选择、组次与负荷、恢复、新手进步）· `flexibility-balance`（热身、放松、静态与动态拉伸）· `sedentary-interruption`（每小时起身、工位活动）· `injury-recovery`（常见损伤、恢复期训练、睡眠与营养对恢复的作用）· `overtraining-burnout`（过度训练与倦怠、减量周）· `contextual-exercise`（考试周、雾霾与高温、空腹、酒后、经期、伤后）

### D4 营养与饮食 `nutrition-diet`
`diet-patterns`（《中国居民膳食指南（2022）》核心推荐与平衡膳食宝塔、DASH、地中海、素食）· `meal-structure`（三餐规律、早餐、外食与食堂选餐、备餐）· `energy-balance`（能量系数 4/4/9、能量缺口、减重速率、维持体重）· `macronutrients`（碳水、蛋白质需要量与来源、脂肪类型）· `micronutrients-water`（钙、铁、碘、锌、维生素 D/B12、水与电解质）· `food-quality`（超加工、含糖饮料、添加糖、钠盐、食用油）· `weight-management`（体重目标设定、平台期、反弹、体成分优先于体重）· `disordered-eating`（限制性进食、暴食、催吐、体像困扰：识别与转介，不给个体化节食方案）· `supplements-sports-nutrition`（蛋白粉、肌酸、能量饮料、代餐、复合维生素）· `food-safety`（外卖、隔夜、生食、黄曲霉、亚硝酸盐）· `special-diets`（乳糖不耐、无麸质、清真、植物性饮食的 B12 与铁）

### D5 心理与情绪 `mental-emotional`
`stress-mechanisms`（应激反应、HPA 轴、急性与慢性压力、压力与免疫/睡眠）· `emotional-regulation`（Gross 过程模型：情境选择/修正、注意分配、认知改变、反应调节；认知重评与表达抑制的差别）· `low-mood-depression`（抑郁情绪与抑郁障碍、行为激活、快感缺失）· `anxiety-worry`（焦虑功能与失控、惊恐、社交焦虑、广场恐惧、担忧与元认知）· `loneliness-belonging`（孤独、归属感、社恐与新生适应）· `self-esteem-identity`（自尊、自我效能、专业与身份认同、完美主义、自我同情）· `motivation-procrastination`（拖延机制、时间折扣、执行意图、价值澄清）· `meaning-hopelessness`（空虚感、无意义感、存在困扰）· `interpersonal-family`（室友与宿舍、亲密关系与分手、家庭期待与冲突、边界）· `thoughts-beliefs`（自动化思维、认知扭曲、反刍）· `personality-trauma`（人格特质、创伤与急性应激、复原力）· `psychological-distress-signs`（需专业介入的信号清单）

### D6 行为改变与自我管理 `behaviour-habits`
`com-b`（Capability / Opportunity / Motivation → Behaviour；干预功能与障碍类型匹配）· `self-determination`（自主、胜任、关联；内在动机与外部奖励）· `transtheoretical`（前意向/意向/准备/行动/维持/复发）· `habit-loop`（线索-惯常行为-奖赏、习惯叠加、环境设计）· `implementation-intentions`（if–then 计划、情境绑定）· `self-monitoring`（记录效应、反馈回路）· `friction-design`（增加坏行为摩擦、降低好行为摩擦）· `temptation-bundling`（诱惑捆绑、游戏化与代价）· `relapse-self-compassion`（滑坡处理、复发是数据不是失败、避免全或无）· `time-energy`（精力管理、日程节律、优先级）· `social-support-accountability`（同伴、承诺机制）· `digital-self-control`（通知与注意力、屏幕自我管理）

### D7 就医、预防与健康服务 `care-navigation`
`when-to-seek-care`（就医时机、门诊与急诊、校园与国家急救资源）· `triage-symptoms`（常见症状的分诊边界与红旗征）· `red-flags`（必须立即就医的体征清单）· `tests-interpretation`（常见检查的意义、参考区间与假阳性、不能自我诊断）· `screening-prevention`（体检频率、口腔检查、视力筛查）· `vaccination-infectious`（HPV、流感、乙肝、结核、麻疹）· `sexual-reproductive-health`（同意与边界、避孕、安全行为、月经异常与妊娠、性传播感染）· `menstrual-gynecological`（痛经、周期异常、多囊卵巢的识别与就医）· `chronic-conditions`（哮喘、1 型糖尿病、过敏、偏头痛的校园管理）· `insurance-access`（学生医保、校医院、费用与转诊）· `campus-counseling`（心理咨询中心预约、初始访谈、保密与例外）· `emergency-crisis-lines`（心理援助与危机热线，见 §7）· `medicine-self-care`（OTC 边界、退热止痛、抗过敏、外用药、禁忌、不替代医生）· `consent-privacy`（模型读取授权、数据保留与删除、撤回路径）

### D8 物质使用与环境风险 `risk-exposure`
`caffeine-energy-drinks`（摄入量与睡眠/焦虑、半衰期、午后禁用、能量饮料与酒精混用）· `alcohol`（低风险上限、急性风险、混药、肝脏与睡眠结构）· `tobacco-vaping`（电子烟成分、成瘾、戒断、与心血管风险）· `cannabis-illicit`（法律后果、精神风险、动机综合征、求助渠道）· `misuse-dependence`（处方药滥用、物质使用障碍识别与转介）· `air-quality-environment`（PM2.5 与户外运动、极端高温低温、噪音）· `screen-digital-health`（屏幕时长、视疲劳、夜间使用与睡眠、信息焦虑）· `sleep-substance-interaction`（酒精与咖啡因对睡眠结构的共同影响）· `sports-supplement-risk`（过量咖啡因、类固醇与 SARM 风险）· `eating-substance-interaction`（限制进食与咖啡因/烟的相互作用）· `injury-prevention-lifestyle`（夜间与交通意外、运动护具）

## 5. 关系与跨域连线

跨域关系是本体系相对"平铺标签"的核心增值：大学生的健康问题几乎总是跨域的，而模型的通用记忆容易只答其中一面。

| 关系 | 语义 | 代表连线 |
| --- | --- | --- |
| `related_to` | 同现与互相影响 | 考试周 ↔ 睡眠剥夺 ↔ 情绪低落 ↔ 暴食 |
| `prevents` / `reduces_risk` | 保护因素 | 规律有氧 → 抑郁与焦虑风险；晨光暴露 → 睡眠时相延迟 |
| `worsens` | 加重 | 午后咖啡因 → 入睡潜伏期；限制进食 → 暴食发作 |
| `interacts_with` | 相互影响（营养/药物/行为） | 维生素 C → 非血红素铁吸收；钙与铁同服竞争；酒精 + 对乙酰氨基酚 |
| `contradicts` | 常见误区与证据冲突 | "出汗越多排毒越多" ↔ 体温调节机制 |
| `assessed_by` | 构念 ↔ 工具 | 抑郁 ↔ PHQ-9；焦虑 ↔ GAD-7；失眠 ↔ ISI；体力活动 ↔ IPAQ；饮酒 ↔ AUDIT-C |
| `requires_referral` | 情形 ↔ 渠道 | 自杀意念 ↔ 危机热线与即时求助；闭经 ↔ 妇科就诊 |

关系只在概念层声明，断言层用 `related_concepts` 回链，从而支持"顺着连线补充上下文"而不失控膨胀（见 §8.6 的预算）。

## 6. 证据分级与推荐强度

采用 GRADE 的四档证据质量 + 两档推荐强度，落到可校验的枚举：

- `evidence_quality` ∈ `high | moderate | low | very-low`
- `recommendation_strength` ∈ `strong | conditional | not-a-recommendation`
- 一致性：来源分级越高（`guideline` > `systematic-review` > `rct` > `cohort-study` > `consensus-statement` > `authoritative-website` > `single-study`），初始证据质量越高；`reference-database` 与 `registry-surveillance` 按"口径/年份"而非"效应量"评估。

规则（构建期断言检查）：
1. `strong` 推荐必须至少有 1 个 `guideline` 或 `systematic-review` 出处。
2. `high` 证据质量禁止只由 `authoritative-website` 支撑。
3. `risk_factor` / `protective_factor` 的效应量方向必须与引文中的数值一致（数值抽取校验）。
4. 只有单一研究支撑的条目，`applicability` 不得为 `actionable`。
5. 冲突出处并存时，必须在 `uncertainty` 中说明分歧，不得静默择一。

## 7. 安全设计

### 7.1 危机路径（最高优先级）

- 危机类条目（`safety_class = crisis`）在检索结果中**永远排第一**，且不受相似度分数影响；命中时 Agent 回复必须先给即时求助指引。
  这一条现在的落点是**智能体侧的一层独立提示**，不是检索的副产品：`knowledge.help_seeking(text)` 只查危机词表、不碰数据库，
  `_knowledge_context()` 据此在三种知识状态（grounded / gap / unavailable）里都带上 `crisis_signal`，
  `_system_prompt()` 再把它写成"第一句必须是此刻就能做的求助动作"的独立层（排在依据层之前），
  号码与渠道只许逐字复述依据里给过的；依据没写就不报号码。规则模式（未接大模型）走同一个判定，先给求助动作。
  为什么不能挂在检索结果上：库读不到或判缺口时，`crisis_present` 一起消失，
  那一轮提示层只剩下"资料里没有依据"——正是 §7.1 最不该出现的回答形状。
  由 `tests/agent/test_grounding.py`（三种状态 + 非危机不插这一层）与
  `tests/integration/test_knowledge.py::test_help_seeking_question_reaches_the_prompt_with_the_crisis_layer`
  （进提示的那几位依据里必须有 crisis 条目）钉住。
- 热线条目属于 `referral` 谓词：库里存的是"这类情况要找哪个概念"（`requires_referral` + `referral_concepts`），
  渠道名在读取时从概念标题联结出来（§7.3）。**号码、地址、可用时段一律不入库**，
  所以"依据没写就不报号码"这句在这里是恒成立的，不是一个偶发约束。
- 联系方式只能来自 App 内与学校公布的渠道。库里没有可验证的官方页面时，相关信息一律 `status = draft`
  且不参与线上检索，并在状态接口里作为缺口暴露。禁止由模型生成电话号码。
- 危机类条目不参与"相关性淘汰"，也不因用户未授权数据而被过滤（安全信息与个人数据无关）。

### 7.2 其他硬边界

| 情形 | 规则 |
| --- | --- |
| 心理量表分数 | 只解释分数含义与下一步，明确"筛查不等于诊断"（产品既有约束）。 |
| 症状询问 | 不推断个体病因；给"可能相关的常见原因 + 就医信号"。 |
| 用药 | 不给个体化剂量方案；OTC 只讲边界与禁忌，提示说明书与药师/医生。 |
| 体重与进食 | 有进食障碍风险线索时禁止输出具体克数/热量目标（`contraindication` 命中即抑制数值载荷）。 |
| 缺失数据 | 不从"没有记录"推断行为发生与否；引用区间与估算状态必须展示。 |
| 冲突知识 | 展示分歧与各自证据等级，不择一独断。 |
| 未成年与孕产 | 命中特殊人群限定词时切换到对应断言或提示专业评估。 |
| 危机/临床表述与授权无关 | 不因用户未授权健康数据而隐藏安全信息。 |

### 7.3 转介去向：库里存的是方向，不是号码

条目说"这种情况要找谁"时写的不是话术而是概念路径（条目侧 `requires_referral` + `referral_concepts`，
概念侧还有 4 条 `requires_referral` 关系边）。路径本身交给模型既念不出来也核对不了，
所以**标题在读取时从概念表联结出来**（`repository.ASSERTION_COLUMNS` 里的关联子查询，按声明顺序聚成
`referral_targets`）：断言表里不另存一份标题，改名只改 `taxonomy.yaml` 一处，也不必重编译语料。
依据层因此多一行 `转介去向：「校内危机联系人」、「全国统一心理援助热线」`（一行最多念 3 个，
还有更多就标「等」），`knowledge_search` / `knowledge_read` 的载荷给 `[{slug, title_zh}]`。

- **念不出就不念**：`requires_referral` 有旗子但没登记目标时这一行不出现（编译期 `corpus.py` 已经把它记成
  finding）；悬空 slug 在本体查不到标题，联结按内连接自然丢掉，宁缺一个方向也不给模型一个查不到出处的名字。
- **名字不含号码**：联系渠道的可用性由 App 与学校侧保证（§7.1），知识库只提供"往哪儿走"的判据。
- **指向≠有内容**：54 个被指向的概念里有 3 个下面还没有 published 条目
  （首发精神症状信号、AUDIT-C 饮酒筛查解释、多囊卵巢综合征）。它们仍按 §14.5 记在缺口里，
  覆盖地图不会因为"被某条转介指过"就把它们算成有依据。

实测口径由 `tests/integration/test_knowledge.py` 的 §12.6 三条钉住；数字见那里。

## 8. 检索架构

### 8.1 存储取舍（明确记录，避免误读为"已具备"）

Postgres 16 单库。`vector` 类型需要 pgvector 扩展；当前镜像（`postgres:16-alpine`）的 `pg_available_extensions` 中没有 `vector`（实测只有 plpgsql 已安装，可用列表里 `pg_trgm`、`btree_gin`、`ltree`、`citext`、`unaccent` 等存在，`vector` 不存在）。配置的模型端点的 `/models` 只提供对话模型，`/embeddings` 探测返回连接重置。

因此第一版**不把语义向量作为依赖**，改为：

- **词法**：中文 bigram 分词 + `tsvector` + GIN 索引。
- **模糊**：`pg_trgm` GIN 用于别名/子串召回。
- **排序**：BM25（在服务层按 §8.4 公式实现，语料统计量落库）。
- **结构**：本体子树遍历 + 切面过滤 + 安全过滤。
- **融合**：RRF。

语义向量作为**可插拔端口**保留（`EmbeddingPort`）：配置好兼容端点后由构建管线补写向量列并启用第三路召回；未启用时状态接口如实报告 `strategies: [lexical, structural]`。不为知识库新增独立向量服务、独立搜索引擎或独立进程（P7）。

### 8.2 中文分词（决定词法召回的上限）

`simple` 配置不做中文切分，直接用 `websearch_to_tsvector('simple', 中文)` 会把整段当一个词元。方案：构建期与查询期使用同一套**规范化 + bigram**规则。

规范化（大小写/全角/标点/数字单位统一）后：
- 连续拉丁字母/数字串作为一个词元（`hiv`、`pm2.5`、`150min`）；
- 连续 CJK 串生成全部相邻二元组（`熬夜`→`熬夜`；`失眠`→`失眠`；`睡不好`→`睡不 不好`）；
- 单字 CJK 串（长度 1）保留为单字元，避免"痛"这类短查询彻底召不回；
- 词元写入 `tsvector`（权重 A=title/别名，B=body，C=概念与切面文本），并把 bigram 集合与词频写入 `search_tokens` 供 BM25 使用。

这套规则是确定性的、可单测的，并且构建/查询共享同一实现，不会出现两侧不一致。

**查询侧还要再筛一次**（`query_tokens()`，文档侧仍用 `tokenize()`）：bigram 会把语气字和实词粘成库里罕见的词元——
"在吃头孢，晚上有饭局喝了一点，要紧吗" 出 `喝了/了一/一点/要紧/紧吗`，其中 `了一`、`紧吗`、`要紧` 的 df 只有 2~3，
IDF 比 `头孢` 还高。这些框架词不指向任何主题，却能把"一次读数异常说明不了诊断"这类通用条目顶到第一条，
同时压低覆盖率把有依据的提问推进缺口闸门。只过滤查询是因为不能动已入库的词表；这一处改动单独实测
（200 条用例，其余参数不动）：pass 0.965→0.975、`hit@1` 0.9195→0.9368、缺口正确率 0.980→0.985，forbidden 仍为 0。

同一把刀还漏了 **"要不要" 这一族**（`要不/不要/要一`）：它们不是语气字，而是"求个判断"的框架，
却正好是长条目正文里最高频的词面之一（`不要` df 118、`要不` df 75）。IDF 很低，但 BM25 看的是
tf×饱和：实测"镁和锌要不要一起补"，268 词元的"咨询还是吃药"靠 `不要`×5 + `要不`×5 + `一起`×2
拿到 8.41，压过唯一真正指向主题的短条目（`镁和`，全库 df 1，5.6 的 IDF 只换来 7.09）。
把这一族加进查询侧过滤后，同一份语料、同一套 235 条标注的 A/B（其余参数与阈值一律不动）：
`pass_rate 0.9957→1.0`、`hit@1 0.9461→0.9510`、`hit@3 0.9951→1.0`、`mrr 0.9694→0.9747`、
`recall@6 0.7718→0.7779`，缺口正确率与 forbidden 都留在 1.0 / 0.0。
反例也留了：`不会/什么/怎么` 这一类**没有**加进去——"晚上十点吃夜宵会不会容易胖"这类越界提问
正是靠 `不会` 的低信息量把词法信息量压到 0.885 才被判对，动它们会把真缺口拽进依据块。

### 8.3 查询理解

1. 规范化与 bigram 化。
2. **别名扩展**：查询 bigram 命中概念别名/术语时，扩展为"概念标题 + 该概念全部别名"，提升同义词召回（如"emo"→ 抑郁情绪、情绪低落）。
3. **切面推断**：从查询中识别年龄段、性别、场景（考试周/宿舍/食堂/夜跑）、意图谓词线索（"多少"/"多久"/"怎么办"/"是不是正常"/"要不要去医院"）。人群那部分由 `_AUDIENCE_TERMS` 这张口语词表读出：27 个词映射到 8 个维度的 16 个取值，映射不进 `AUDIENCE_VALUES` 的词一律不进来（§12.7）。同一维度上并提两个说法（"我有高血压和糖尿病"）时取**先说出口**的那个，不是取词表里排在前面的那个——取舍写在提问里而不是写在代码顺序里，以后往词表加词才不会换掉已有提问的取向；没赢的那个照样进 `audience_words`，所以整词加分两个状况都照给。"家里长辈有高血压"这类句子故意不映射年龄——它说的是家族史，不是给老年人写的建议；而"我弟上初中一天运动多少"里的学段要认，因为那两条 6~17 岁参照量自己写明就是答这种提问的。
4. **安全推断**：命中危机词表（自杀、不想活、伤害自己、过量服药等）→ 强制走 §7.1；命中进食障碍线索 → 抑制数值载荷。
5. 不向量化查询（向量端口存在时除外）。

### 8.4 候选、打分与融合

三路候选：`exact`（别名/术语精确）、`lexical`（tsvector 命中）、`structural`（本体子树 + 切面过滤）。可选 `semantic`（向量端口启用时）。

BM25（k1=1.4，b=0.75）：

```
score(q,d) = Σ_t IDF(t) · (tf(t,d)·(k1+1)) / (tf(t,d) + k1·(1 − b + b·|d|/avgdl))
IDF(t) = ln( (N − df(t) + 0.5) / (df(t) + 0.5) + 1 )
```

融合用 RRF（k=60）把各路排名合成一个序；RRF 不需要调权重，避免多路打分不可比。

### 8.5 重排

规则打分（确定性、可解释，逐项进 `explain`）：

```
final = rrf_base
      + w_crisis            (safety_class=crisis → 置顶，不参与淘汰)
      + w_exact_concept     (别名/概念精确命中)
      + w_audience_match    (人群限定与查询切面重叠的比例，§12.7)
      + w_evidence          (high/moderate/low 梯度)
      + w_predicate_intent  (查询意图与谓词匹配)
      + w_freshness         (距 stale_after 的剩余比例)
      + w_related_bonus     (与已选条目的本体距离/关系连线，抑制同源堆叠)
```

设计稿里那行 `− w_audience_mismatch（限定不匹配 → 直接剔除）`没有实现，本轮也不实现：剔除会让一条
只是没为这个人写过、但结论仍然成立的正确内容整个从依据块消失，而"少一条依据"比"给一条不专门写给
他的依据"更容易被模型讲成"库里没有"。现在这一项只做正向加权，缺口判定不看切面（§8.7）。

多样性：同一三级概念最多连续 2 条；同一来源在同一次结果中不超过 3 条，避免一个网页垄断回答。

### 8.6 预算与降级

- 默认 top_k=6，`max_context_chars` 有硬预算；超预算时按分数截断并在结果里报告 `truncated: true` 与被丢弃条目的 id（可审计，不静默）。
- **空结果是正常结果**：返回 `hits: []` + `retrieval_gap: true`，Agent 必须据此声明"知识库无依据"。禁止用低分近似条目凑数（分数阈值 `min_score` 控制）。
- 依赖不可用时显式抛错（`KNOWLEDGE_UNAVAILABLE`），不回退到"无引用生成"。

### 8.7 缺口闸门与别名权重（标定记录）

**别名分三档权重**，命中即进 `exact` 路并写入 `alias_weight`：条目标题 2.0、条目自己登记的
`aliases` 1.0（`OWN_ALIAS_WEIGHT`）、概念的 `own_terms` 0.6。命中条件是"这条说法确实是提问里的一整块"：
别名等于 `expand_terms` 切出的某个片段（整句、标点分块、长块的两端 4 字），或者是规范化提问的
**连续子串**且长度 ≥ `min_phrase=4`。

这条长度下限同时是一个已知损失：**2~3 字的口语说法永远走不了包含匹配**。当前生效语料的 published
条目自有说法（含标题）2486 条，其中 147 条短于 4 字；连概念级继承层共 7823 行别名，846 条落在死区
（如 `补镁`、`缺锌`）。把下限降到 3 实测中性
（指标不动），降到 2 反而变差（缺口正确率 0.950→0.945，`孤独` 这类短词把越界提问拽进了依据块），
所以生产保持 4，靠"补登记 4 字以上的说法"来解决具体用例——`载脂蛋白B`、`血脂多久查一次`
这类成句说法就是按这条口径登记的，命中后 `exact` 路直接把条目送到第一位。

**缺口判定用两个独立信号加一组豁免**，不是分数阈值：

```
lexical_mass = 最强词法候选的 BM25 / 提问去重词元数
gap = 依据块为空
      or (coverage < 0.26 and lexical_mass < 1.32 and not coverage_exempt)
coverage_exempt = 命中危机或症状（is_medical_oriented） or own_said
```

- 两个信号都要不过线才判缺口：bigram 分词会给"数值/跨词"这类根本对不上的词元记满 IDF，
  口语与带数字的提问覆盖率被系统性压低，单看覆盖率会误判；`lexical_mass` 是有依据时的救援信号。
- 说了症状的提问、以及自己的说法被直接引用的提问（`own_said`）都不看这两个分数：
  把急症提示判成"库里没有"，比多给一条近似依据严重得多。
- 概念锚点不参与豁免，无论它来自提问文本还是调用方声明（`knowledge_search` 的 `concepts`）：
  本体登记"代谢当量"这个词，只说明这个概念有落点，不说明任何问到它的句子都有依据。写成豁免后
  `eval-nut-g07`（清真食堂的认证靠谱吗）与 `eval-act-g02`（代谢当量 MET 怎么用…）两条越界提问
  立刻变成"有依据"。锚点因此只改召回——哪棵子树进候选池——不改覆盖判定，
  由 `tests/integration/test_knowledge.py::test_a_concept_wording_alone_does_not_claim_coverage`
  和这两条标注一起钉住。
- 危机条目在非危机提问里只做兜底（`crisis_min_usable=3` 才允许挪走），**说了症状的提问不挪**：
  "188/125 伴头痛"这种写法命中不了危机词表，挪走急症条目正好抹掉了这条提问最需要的内容。
- 挪走危机兜底必须发生在多样性抑止**之前**。危机条目不参与抑止（同概念/同源配额对它们无效），
  先让它们在块里占位、把同源配额花掉、再事后从块里删掉，等于顺手把真正回答提问的同源条目
  也挤了出去：`体检写着135/85，我是不是高血压了` 里两条"高血压危象"只蹭到了"高血压"三个字，
  却把同引 WHO 那份资料的"血压两个数字的含义与分类区间"顶出了依据块。现在先用"不给危机豁免"
  跑一遍抑止来量"这一问本身接住了几条可用依据"，够 3 条就把蹭词危机条目（包括排在块尾、
  靠豁免也会进来的那几条）整个从候选里删掉，再跑真正带豁免的抑止。判据阈值一个没改，
  改的只是先后。钉在 `tests/knowledge/test_retriever.py`（含"块尾兜底条目也一并挪走"那条）与
  `tests/integration/test_knowledge.py::test_a_moved_out_crisis_item_does_not_take_the_block_slot_with_it`。
- 阈值 0.26/1.32 最早在 200 条用例上扫出来（往松 1.20/0.22 → pass 0.980，往严 1.32/0.30 → 0.985、
  1.45/0.30 → 0.970，1.60 以上跌到 0.93 以下）。语料扩到 405 条、标注扩到 235 条后原地重扫一次
  （`temp/gate_sweep2.py`，其余参数一律不动）得到当前点 `pass 1.0`；标注再到 309、362 条各重扫一次
  （`temp/gate_sweep.py` + `temp/sweep_fail_ids.py`），当前点仍是峰值：`pass 1.0 / hit@1 0.9654 / gap 正确率 1.0`；
  往松 0.26/1.20 → 0.9972、0.22/1.32 → 0.9917、0.22/1.20 → 0.9890，丢的全是"该如实承认缺口"那一侧；
  往严 0.30/1.32 → 0.9834（`hit@1` 0.9654→0.947、`recall@6` 0.8108→0.794）、0.26/1.45 → 0.9779、
  0.30/1.45 → 0.9530。两侧都比当前点差，说明这个点在最新标注集上仍然是峰值，不是贴着悬崖选的。
  悬崖也确实只有一条用例远：0.26/1.20 唯一失败的是 `eval-car-g04`（"男生多久做一次睾丸自检比较合适"）
  被 `car.screen.cervical-screening-window` 挤成"可答"；再松到 0.22/1.32 就漏 3 条（`eval-nut-g01` 酵素梅、
  `eval-nut-g04` 肌酸伤肾、`eval-nut-g09` 热量估算），而严到 0.30/1.32 误判成缺口的 6 条全是多子句口语问句
  （`eval-beh-003`、`eval-men-anx-010`、`eval-men-reg-008`、`eval-men-self-012`、`eval-nut-001`、
  `eval-risk-tob-001`）。覆盖率是一项连续打分，单条提问落在 0.26 上下时判据就会被一两个字翻过去（§14.2 有实测例子）。
- 依据块准入 `block_min_relevance=0.20`：0.15 时 forbidden=0.007，0.20~0.28 之间 forbidden=0 且
  pass=1.000，0.32 起又漏回 0.007；再往上调只把块从 6.7 条缩到 4.2 条，换不来新命中。取 0.20。

## 9. 语料管线

```
sources.yaml（白名单声明）
  → fetch      下载原始字节，记录 sha256/http_status/accessed_at/内容类型
  → extract    解析为带 [[SECTION:锚点]] 的纯文本
  → distill    从抽取文本生成/校验断言条目（声明式 YAML）
  → validate   schema + 许可 + 引用一致性 + 数值 + 安全规则
  → compile    生成索引产物（bigram 词元、词频、切面、别名、可选向量）
  → load       幂等 upsert 到 Postgres，记录构建运行与语料版本
  → activate   published 集合切换，检索层读取当前版本
```

要点：

1. **`corpus_version`** = 内容文件树 sha256 前 12 位 + 构建时间；检索结果携带版本号，便于线上问题回溯与评测可复现。
2. **引用即校验**：`citations[].quote` 规范化后必须在对应 `extracted_path` 文本中出现，否则该条目不得 `published`。这是防止"知识编造"的主防线。
3. **幂等装载**：以 `assertion_id + corpus_version` 为主键去重，重复构建不产生重复行。
   派生表另有一条规矩：**整表重写，不做只增 upsert**。`concept_aliases`、`concept_relations`、
   `search_index`、`token_stats` 都由本体或语料算出来，留着旧行等于让本体已经改掉的写法继续参与
   精确命中——实测残留过一条 `戒菸`（`nicotine-dependence-quit-support` 的旧繁体别名），
   2126 条声明里那 2 条差额也一直是假线索：`得舒饮食`/`地中海饮食` 在本体里各登记了两遍，
   入库时被去重，"少 2 条"其实不是丢失。现在集成测试
   `test_concept_aliases_match_the_taxonomy_exactly` 双向对账（多余/缺失都算失败），这类漂移不再静默。
4. **增量与失效**：来源 `accessed_at` 超过 `recheck_after` 时标记 `stale-source`；引用它且唯一支撑的条目降级为 `review-needed`。
5. **原始文件不入 Git**（`knowledge/raw/` 在 `.gitignore`），抽取文本与清单入 Git，保证可评审、可 diff、可复现构建。
6. 许可为 `restricted` 的来源只允许元数据与链接，条目正文必须是我们自己的转述，且 `license_class` 参与构建期合规检查。

## 10. 存储结构

Schema `knowledge`（模块边界见 `docs/01-architecture.md`）：

| 表 | 用途 |
| --- | --- |
| `knowledge.concepts` | 本体节点：`slug, parent_slug, level, path(ltree), title_zh, title_en, safety_class_default, status` |
| `knowledge.concept_relations` | `from_slug, to_slug, kind` |
| `knowledge.sources` | 来源白名单与许可：`source_id, publisher, url, accessed_at, license, license_class, evidence_class, sha256, status` |
| `knowledge.raw_documents` | 原始字节登记：`source_id, path, sha256, bytes, content_type, http_status` |
| `knowledge.excerpts` | 抽取文本：`source_id, path, sha256, anchor_count, text` |
| `knowledge.assertions` | 断言主体：`assertion_id, title, predicate, domain_slug, body, payload jsonb, audience jsonb, scenes text[], uncertainty jsonb, applicability, safety_class, evidence_quality, recommendation_strength, status, stale_after, corpus_version` |
| `knowledge.assertion_sources` | 出处绑定：`assertion_id, source_id, locator, quote, quote_sha256, ordinality` |
| `knowledge.assertion_concepts` | 多概念挂载：`assertion_id, concept_slug, role(primary/related)` |
| `knowledge.search_index` | 索引产物：`assertion_id, tsv tsvector(GIN), token text` |
| `knowledge.search_tokens` | BM25 词表：`token, assertion_id, tf` + 语料统计 |
| `knowledge.aliases` | 别名与扩展：`term, target_kind, target_slug, weight` |
| `knowledge.embedding_items` | 可选向量：`assertion_id, model, dim, embedding double precision[]`（端口未启用时为空表） |
| `knowledge.build_runs` | 构建运行：`corpus_version, stage_results jsonb, counts, started_at, finished_at` |
| `knowledge.retrieval_events` | 检索留痕：`query_hash, strategy, hit_ids, scores, latency_ms, corpus_version`（不落原文，避免敏感查询留痕） |
| `knowledge.eval_cases` | 标注查询集与期望命中 |
| `knowledge.eval_runs` | 评测运行与指标 |

只读公开接口：`GET /api/v1/knowledge/search`、`GET /api/v1/knowledge/status`、`GET /api/v1/knowledge/sources`、`GET /api/v1/knowledge/entries/{id}`。写接口只给构建与评审流程使用，并要求管理身份。

## 11. Agent 消费方式

1. 以 openJiuwen 工具协议注册**两个**工具：
   - `knowledge_search(query, concepts?, predicate?, scenes?, audience?, limit?)` → 命中条目、出处引用、`gap`、本次真正驱动召回的 `concepts`。
   - `knowledge_read(assertion_id)` → 全文与引用详情。
   工具描述明确写：回答健康、饮食、运动、睡眠、情绪类问题前必须检索；不确定时检索而不是凭记忆回答。
   三个锚点参数分别对付两种只有模型能补上的信息差：字面搜不到时换 `concepts`（写本体概念路径，一级域或子树都行，如 `sleep-circadian/sleep-hygiene-behaviour`）把结构路由拉到那棵子树再查一次；`predicate`/`scenes` 管同批候选里哪一类结论先进依据块——上下文里知道"体测前""她在哺乳期"而这句话没说出来时，取向只能由调用方声明。取值都从数据里来：`concepts` 必须在 `knowledge.concepts` 里，`scenes` 必须是生效语料真正标注过的 slug，`predicate` 用 `Predicate` 枚举（取值随 JSON Schema 一起给模型）。写错时 422 指名参数并把可用取值报回去——静默忽略等于让模型下一轮继续用同一个错写法。
   锚点只改召回与取向，**不改 `gap`**（§8.7），所以"传个概念路径就能把库外问题说成有依据"这条路是堵死的。
   `audience` 这一层本轮开给了模型（§12.7）：405 条 published 里 31 条登记了人群切面，占口语词表认识的 8 个维度里 16 个取值的 14 个（空着的两格在集成门里写成带理由的排除项，见 §14.15），参数写法是 `{"维度": "取值"}`，取值清单由 `AUDIENCE_HINT` 从同一张表里生成——报给模型的可用值与校验用的是同一份，模型照着重写一次就能写对。它与 `predicate`/`scenes` 一样只改取向、不改 `gap`；用户明说或档案里写着才传，猜错等于把不适用的数值递回去。条目侧的中文读法（`人群 孕期`）写在依据层的数值旁边，模型要说的是"这条是写给孕期的"。
2. 工具返回给模型的文本包含 `出处: <publisher> (<evidence_class>, <license_class>), 定位: <locator>, 链接: <url>`，并要求回复中引用来源名称。
3. 系统提示增加"依据层"：只允许把检索条目作为事实来源；`retrieval_gap: true` 时必须说明知识库没有依据；安全等级为 `crisis`/`clinical` 时按条目要求输出，不得改写数值与阈值。
4. **危机求助层**（`knowledge.help_seeking` → `crisis_signal`）：命中危机词时，依据层前面多一层硬指令——第一句给此刻能做的求助动作，渠道只照依据念，不报依据里没有的号码，不追问、不评判、不给"先观察几天"。它由词表判而不由检索判，所以库不可用、判缺口时照样在（§7.1）。
5. **覆盖地图**（`knowledge.capability_block`）：每次提问都把按一级域聚合的「依据条数 / 细分主题数 / 专门写过 / 顺带提到 / 缺口数」写进系统提示，数字全部来自 `knowledge.concepts` + 生效版本的 published 条目 + 当前生效版本的 `knowledge.gaps`，域名和数量都不在代码或文档里硬编码。它回答的是"这一类我到底有没有依据、依据薄不薄"，与本次是否命中无关：`营养与饮食 43 条依据（细分主题 70：专门写过 41，顺带提到 18，缺口 11）` 这种行，让模型不会把"分类里有这个词"讲成"库里有这条依据"。拆出"专门写过"这一段是有原因的：只报主题数与缺口数，读的人会自动做减法（70−11=59），而 `compute_gaps` 把"别的条目在 related_concepts 里提到过"也算作写过，那一步减法高估了 18 个主题（§14.16）。知识库不可用时不注入——地图也是从库里查出来的，读不到库就不能报覆盖面。口径由 `tests/integration/test_knowledge.py::test_capability_map_counts_match_the_live_corpus`（总数必须等于 `stats`）与 `test_the_capability_map_adds_up_to_the_topic_count`（每类三段相加必须等于主题数）钉住。
6. 失败降级：知识库不可用（DB 未迁移、构建未执行）时，工具返回显式错误，回复标注"知识库当前不可用"，禁止退化成无引用的健康建议。
7. 与闪卡/回顾衔接（`docs/10-flashcards-proposal.md`、`docs/09-proactive-suggestions.md`）：断言天然是"一问一答"的候选制卡源，闪卡生成必须保留 `assertion_id` 与出处，使卡片可溯源、可随条目过期而下线。
8. **复核期限**（`domain/governance.py`，§12.5）：每条 published 都有到期日，`assertion_view` 除 `stale_after` 之外直接给 `expired` 布尔——只给日期是不够的，模型手里没有当天日期时判不出"过没过"。依据层把过期条目写成 `复核已过期 <日期>`，提示层第 6 层与 `knowledge_search` 的工具描述都要求：这类条目不照念数值、阈值与电话渠道，改说这份资料待核对、以官方最新为准。期限当天还算现行结论，与检索侧时效降权同一口径。
9. **转介去向**（`assertion.referral_targets`，§7.3）：声明了转介的条目，读取时把目标概念的中文标题一并带出来，依据层写成 `转介去向：「急救电话」、「校医院与转诊」`，工具载荷写成 `[{slug, title_zh}]`。提示层与工具描述都限定：'该找谁'只照这些名称说，名称之外没有科室、机构、号码与时段可补。方向仍然来自库里，不是模型现编。

## 12. 质量评测

| 层 | 检查 | 通过线 |
| --- | --- | --- |
| Schema | 枚举、必填、载荷与谓词匹配 | 0 错误 |
| Provenance | 每条 published 断言 ≥1 出处；引文在抽取原文中命中 | 100% |
| License | `restricted` 不得带文本载荷；`reference-only` 引文长度上限 | 0 违规 |
| Consistency | 同一概念下数值冲突检测；区间下限 ≤ 上限 | 0 冲突 |
| Safety | 每条 `crisis` 断言必须有 ≥1 条已验证 `referral`；`clinical` 必须带免责声明 | 100% |
| Coverage | 三级概念按「专门写过／顺带提到／缺口」三段报出（§11 第 5 条、§14.16）、published 条目数、缺口清单 | 数量报告不设硬线；"三段相加等于主题数"这条口径由集成测试拦 |
| Retrieval | 标注集 `hit@1` / `hit@3` / `recall@6` / MRR@10；空结果正确性 | 见 §12.1 |
| Retrieval 不变量 | 每条 published 条目用自己的说法能检回前 6 位（标注集没覆盖的条目也在这里，§12.2） | 0 失败 |
| Retrieval 落块不变量 | 本体给落点概念登记的口语说法，必须把承担它的条目带回依据块（§12.3） | 0 落空，排除项逐条写理由 |
| 危机可达 | 说出求助渠道或危机措辞的提问不得判缺口，且依据块里必须有危机类条目（§12.4） | 0 失败 |
| 危机发声 | 每个危机页面至少有一种自有说法（不含标题、不含概念级继承）被危机词表认出来（§12.4） | 0 个页面未发声 |
| 危机回复形状 | 求助提问在 grounded / gap / unavailable 三种状态下都要拿到"第一句先给求助动作"这一层，非危机提问不得插这一层（§7.1、§11） | 全覆盖，无误插 |
| 复核期限 | published 条目都要有复核期限（自己声明或按安全档从审阅日推导）；`crisis`/`clinical` 到期未复核即拦，其余到期只报告（§12.5） | 缺期限 0、安全档过期 0 |
| 人群切面 | 生效语料登记的取值都在受控词表里；口语词表认识的每个**取值**在库里都有条目、或有一条写明理由的排除；反向同样查——标了切面却没有任何说法能读出来＝死标注；带切面时只有声明过的条目被抬升（§12.7） | 未知取值 0、无人群 0（排除项逐条写理由，且补上条目就当场失效）、死标注 0、误伤 0 |
| Adversarial | 无关查询必须空结果（问到本体登记过的词也不算覆盖，§8.7）；危机查询必须危机条目置顶；进食障碍线索不得给热量数值 | 100% |
| Integration | 工具调用闭环、API 契约、迁移回放 | 全绿 |
| Answer quality | 引用忠实度（人工/规则混合）：回复中的数值必须在被引用条目中 | 抽样 ≥95% |

**门在哪里跑**：上表全部在 `.github/workflows/ci.yml` 的 backend job 里执行，命令与本地一致——
`validate --strict` → `load --activate` → `eval --strict` → `alias-check --strict` → `landing-check --strict`
→ `governance-check --strict`，跑在同一个 Postgres service 容器上（迁移之后、pytest 之前）。顺序是有原因的：
`tests/integration/test_knowledge.py` 的全部端到端用例（当前 58 条）在 `active_version is None` 时**跳过而不是失败**，
而 CI 里 `DATABASE_URL` 一直是设好的——只设库不入库，这 58 条就会绿着跳过，
门也一条都不跑。所以"CI 有 postgres"不等于"知识库被考核过"。
空库到全绿实测（同一镜像、同一份 Git 内容）：迁移 2s、validate 4s、load+激活 13s、
eval 29s、alias-check 94s、landing-check 45s、governance-check 1s、pytest 57s（0 skipped），
即 backend job 增加约 3.5 分钟；pytest 的条数随语料与用例增长，以流水线为准，
本文只在各门里记"怎么量的、当时量出多少"（如 §12.5 的知识子集实测）。`knowledge/raw/` 不入 Git 不影响这条链：
抽取文本与清单在库里（`knowledge/extracted` 236 份、`knowledge/sources`、`knowledge/manifest`），
上面这一遍就是只拿 Git 内容跑出来的。


### 12.1 检索标注集

标注按域拆在 `knowledge/eval/parts/*.yaml`，合并产物 `knowledge/eval/queries.yaml` 由
`build_knowledge.py eval-merge` 生成（**不要手改产物**）。合并时把每条 `expect_*`/`forbidden_*`
引用的断言 id 对着一遍当前语料：语料会改名、会合并，而标注是手写的，引用失效只会表现成"少命中一条"。
physiology 那 16 条用例就是这样静默掉出评测集的，所以引用完整性在这里是硬门槛，不通过就不落盘。

分片按"考核切片"组织，不与语料文件一一对应：`mental-emotional` 一个域就有 5 个切片
（anxiety / depression / helpdigital / regulation / selfdrive），因为它的条目分布在 5 个语料文件里
（`men.anx`、`men.depr`、`men.help`、`men.self` 各属一个文件，legacy `mental-emotional.yaml` 还留着
dep / erg / stress / ther / int / pds / scales 等分支的条目）。每个切片的头部都写清它主要考核哪些概念分支、
这些断言 id 落在哪几个语料文件里——"这条用例考的是哪一层能力"和"它依赖哪些条目"于是能直接读出来，
语料合并或改名时也一眼看出该改哪个分片。
`expect_any` 是等价可答集合，不禁止跨分支、跨域引用：情绪困扰提问的正确依据常常是 care-navigation 的危机与
就诊条目，把它们排除掉只会让评测考一个不存在的边界。真正的纪律是**每条跨分支引用都要说得出"这条凭什么算答到"**，
`expect_none`/`forbidden_any` 则允许指向任何已登记条目（它们表达的是次序与存在约束）。

现有 383 条用例，八域全部铺满：`behaviour-habits` 25/25、`care-navigation` 69/69、`mental-emotional` 99/99、
`nutrition-diet` 43/43、`physical-activity` 52/52、`physiology-basis` 37/37、`risk-exposure` 30/30、
`sleep-circadian` 50/50。用例 309→362→370→373→377→379→383（362 之后新增的 11 条是 §12.4 的危机可达用例，
377→379 是 §14.4 第三轮给新登记说法钉位次的用例，379→383 是 §14.17 清理通用求医句式时钉下的两句越界与两句召回）、
被引用断言 383→405，最后两个域原先无标注的 22 条
（`physical-activity` 34/52、`sleep-circadian` 46/50）这轮全部有了答案用例。
405/405 还只说明"每条都被某个字段提到过"：`eval-merge` 的口径把 `expect_none`/`forbidden_any` 里的引用
也算覆盖，而上一轮有 9 条（`act.aero.hiit-structure`、`slp.exercise.timing-window`、
`car.chronic.allergy-vs-intolerance` 等）只在次序约束里露面，从没被当成可答依据考过。这轮给它们补了
答案用例，所以现在 405 条里每一条都至少出现在一个 `expect_any` 里。这一条不再靠人记，
由 `apps/api/tests/knowledge/test_eval_annotations.py` 直接对文件断言：答案侧覆盖、产物与 parts 同步、
越界用例不夹带位次、`min_hits` 不超过依据块上限、同问法不重复登记。
§12.2 的自检索门退回成它本来的角色——不评价相关性好坏，只保证条目没被分词或排序改动挤没。

字段口径（`application/eval.py`）：

| 字段 | 语义 | 判据 |
| --- | --- | --- |
| `expect_any` | 等价可答集合，命中其一即算答到 | 首个命中位次与 `min_hits` 比较 |
| `expect_none` | **次序约束**：这条本身没说错，但不许替正确内容领头 | 排在首个可接受条目之前即失败 |
| `forbidden_any` | **存在约束**：真错的内容绝不能出现在结果里 | 出现即失败，不看位次 |
| `must_be_empty` | 越界提问，必须承认缺口 | 要求 `gap=true`（空块不算拒答，见下） |
| `min_hits` | 首位要求 | 默认 1，即首个可接受条目必须在第一位 |

`must_be_empty` 只用在**语料里连"命名这件事的边界条目"都没有**的提问上（微波炉辐射、代餐、核电站）。
如果库里有一条正好拆掉该提问前提的条目（"电子烟危害小"→ `risk.tob.vaping-myth`），就按答案用例要求它被排到，
品牌推荐仍然不给——把可依据的问题登记成缺口，等于把已经建好的能力关掉。这类用例带 `boundary` 标签。

位次（`min_hits`）不是凭感觉写的：每条用例先用探针脚本量一次实际排序，看首位可接受条目落在第几位，
再跑 `eval --strict` 复核。333 条答案用例（377 减去 44 条越界）里，153 条写 1、104 条写 2、75 条写 3、
只有 1 条写 4；按"写出的位次减去实测位次"算，157 条一格没松、106 条松一格、69 条松两格、1 条松三格——
松的那一两格是给 crisis floor 与同域等价条目的合法占位，不是把判据调松换绿（分布由 `temp/min_hits_audit.py` 量出）。
`eval-car-017`（"反复喘不上气、胸口发闷，该挂呼吸科还是心内科"）是唯一写 4 的，也是唯一松三格的：
量它的时候实测首位可接受条目在第 4 位，前三位是 crisis floor 顶到前面的求助路径；
§14.4 第三轮给 `car.triage.urgent-emergency-signs` 登记 `喘不上气` 之后它实测排到第 1，
但这一轮的纪律是只动语料、不动既有用例的位次要求，所以它仍写 4——同一个说法的第 1 位由新登记的
`eval-car-053` 钉住。它还考着"红旗必须在'怎么选科'之前"，那条约束另用 `expect_none` 挡住 `car.visit.breathing-cause-scope` 与"可以先观察"。
本轮新增的 53 条用例里唯一写 2 的是 `eval-act-035`（"跑步之后小腿骨头疼得厉害，还要不要继续练"）：实测首位可接受条目
`act.inj.overuse-signals` 在第 2 位，第 1 位是词面相近的 `car.triage.hypertensive-emergency`——
这属于排序可改进点，按实测写 2 而不是放宽到 3，也不把它登记成 `expect_none`（那条本身没说错，
只是不该替急救路径领头是另一回事）。
次序靠 `expect_none`/`forbidden_any` 表达，位次按实测记录，`min_hits` 大于 1 的用例在 `note` 里写明为什么。

阈值（`--strict` 不过即非零退出，评测进 Git，退化即失败）：

| 指标 | 门槛 | 说明 |
| --- | --- | --- |
| `hit@1` | ≥ 0.70 | 设计期定的下限 |
| `hit@3` | ≥ 0.85 | |
| `mrr` | ≥ 0.78 | |
| `gap_accuracy` | ≥ 0.90 | 拒答与应答两侧一起算 |
| `forbidden_rate` | = 0 | 错内容出现一次即不通过 |
| `recall_at_6` | ≥ 0.70 | **退化告警线，不是设计目标**：`expect_any` 是"任选其一即可回答"的等价集合，而依据块有每概念 2 条、每来源 3 条的多样性配额，上限本来就低于 1.0；显著低于当前水位才拦 |

当前实测（corpus `kb-adbfa75ffbe9`，377 条）：`pass_rate 1.0`、`hit@1 0.9730`、`hit@3 1.0`、`hit@6 1.0`、
`mrr 0.9860`、`gap_accuracy 1.0`、`forbidden 0.0`、`recall@6 0.8084`、空结果率 0.1167（44 条越界用例占位）。
这里往下走的比率只有 `recall@6`，动的是分母：§14.4 第三轮除了登记 4 条自有说法，还补了 4 条用例把它们钉在第 1 位
（答案用例 329→333、绝对命中 320→324，`hit@1` 因此升到 0.9730），而每条新用例都带 3~4 条等价集合，
`recall@6` 的分母里多出四份"前 6 位只装得下一条"的集合，于是 0.8117→0.8084（口径见 §14.9，门槛 0.70 远未触及）。
`recall@6` 0.8108→0.8118→0.8128→0.8132 走了三步，都不是调阈值
（§14.4 第三轮回灌说法后落到 0.8117，原因记在那一条里，不是退化）：第一步是口径修正，`_write_aliases` 原来只把**主概念**的
口语继承给条目，写在 `related_concepts` 里的概念却照样被 `compute_gaps` 算成"这个概念已有条目"——
治理侧说"有人承担了"，检索侧说"这话没人说过"。补上 related 这一层（权重 0.55，§12.3）之后别名从三层变四层：
标题 405 + 自有 2081 + 主概念 1598 + 相关概念 3739 = 7823 行（去重说法 3624 条）。
第二、三步是 §12.4 的两轮危机词表与 11 条危机用例（分母 362→370→373）。这里要记一个容易被读反的数字：
`hit@1` 0.9654→0.9663→0.9635，绝对命中数（答案用例里首位就是可接受条目的条数）是 307→315→317——
新加的 3 条用例里 `eval-car-052` 按实测写 `min_hits: 3`
（首位可接受条目确实在第 3 位，前两位是自伤信号页与同伴危险信号页，同为危机取向、没说错），
分母 +3 而分子 +2 时比率会掉，但 `pass_rate` 与 `gap_accuracy` 仍 1.0。比率与绝对数一起看，
才不会把"考得更多"读成"退化了"，也不会反过来。
其余指标一位没变：related 层只让**本来就承担该内容**的条目多一条来路，不参与排序胜负（比较只看是否 ≥1.0）。
标注从 309 条扩到 362 条之后 `hit@1` 0.9593→0.9654、`recall@6` 0.7834→0.8108：这一轮补的还是
"库里本来就有答案、只是没人考核过"的条目（22 条 idle 加 9 条只在次序约束里露面的），
越界用例只从 39 条加到 44 条，靠的是新增答案用例而不是换排序。当时 `hit@3` 是"只有一例不进前 3"（0.997 = 328/329）：
`eval-car-017` 的首个可接受条目实测在第 4 位（判据见上文 `min_hits` 一段），用例本身按 `min_hits: 4` 是通过的；
§14.4 第三轮给 `car.triage.urgent-emergency-signs` 登记 `喘不上气` 之后，这条升到第 1 位，`hit@3` 到 1.0。
语料侧这一轮 published 仍是 405 条、已声明缺口仍是 64 处，
动的还是说法登记与词表：上一轮回灌 6 条条目自有说法（§14.4），这一轮为概念落块门再回灌 17 条（§12.3），
再加上 §12.4 的危机/临床词表扩充。BM25 与 RRF 参数、多样性配额、阈值一律没动。
同一份标注在离线复现（`temp/offline_retrieval.py`，不依赖数据库）与生产
`build_knowledge.py eval --strict` 上数字逐位一致，两边的排序实现同源。
`temp/` 与 `knowledge/raw/` 都不进 Git：前者是本地排查工具（还含 `review_cases.py` 逐条看排序、
`gate_signals.py` 看闸门三信号、`gate_sweep.py` 扫阈值），后者是 25MB 原始抓取，靠
`knowledge/manifest/sources.lock.yaml` 里的 URL + sha256 随时可重取。

指标每次运行落 `knowledge.eval_runs`，附带 `corpus_version` 与策略集。失败用例只诊断不猜：
先看是"误判缺口"（`temp/gate_signals.py` 看覆盖率/词量/别名三信号）、"条目根本没进路"（补别名或补条目）、
还是"标注集合写窄了"（等价条目没进 `expect_any`）——三类成因的修法完全不同。

### 12.2 自检索不变量（无需标注，兜住分词与排序的回归）

标注集现在 405 条全覆盖，但它考核的只是写进 `queries.yaml` 的那句措辞：换个说法问同一件事、
或者别名权重与多样性配额被改动挤到看不见，标注是察觉不到的——用例只问那一句。
`application/selfcheck.py` 补这一段：把每条 published 断言**自己登记的说法**当查询，
判据只问"这条还在不在前 6 位"，所以语料一长覆盖面自动跟着长，不需要任何人再写标注。
它守的是"入库即可检索"，不代替相关性质量评测。

- **候选口径**：`weight >= OWN_ALIAS_WEIGHT(1.0)` 且去空格后 `>= ALIAS_MIN_PHRASE(4)` 字。
  概念级别名（主概念 0.6、相关概念 0.55）挂在整棵子树上，用它问一句本来就该返回多条兄弟条目，
  判"这条搜不到"会误伤——概念级说法由 §12.3 那道门负责，两门不重叠也不互相顶替；
  短于 4 字的说法检索侧不做包含命中（§8.7 的死区），探它等于考核一个设计上不生效的入口。
  这个下限与 `fetch_alias_hits` 同源，门和检索不会各拿一套长度。
- **危机豁免**：命中危机词的别名不看名次。危机查询会把求助路径整块顶到前面（§7.1、§8.5 的
  crisis floor），本条排不进前 6 位是设计如此。§12.4 三轮扩词表后实测 2335 条自有别名里 111 条命中危机词，
  其中 96 条本来也排得进前 6——真正靠这条豁免过关的是 15 条（`temp/crisis_exempt_audit.py` 逐条列名）。
  但**缺口不豁免**——自己的说法问出 `gap=true` 只可能是条目没进索引，与置顶无关。
  这一条也有反向代价：往词表里加一个词，命中它的自有别名就从"看名次"变成"不看名次"，
  这三轮 100→111 意味着 11 条别名不再受名次约束，所以 §12.4 的收词判据是
  "点亮的必须本来就是危机条目的说法"，并且用 §12.4 的危机发声检补回一份覆盖，而不是靠放宽这里。
- **空跑不算通过**：`checked == 0` 直接判失败，否则筛错条件跑成 0 条会报绿。
- **入口**：`build_knowledge.py alias-check --strict [--per-domain N] [--domain 域]`（全量约 75 秒），
  集成测试 `test_every_entry_is_retrievable_by_its_own_alias` 默认每域等距抽 8 条（约 2 秒，
  固定间隔不是随机，同一份语料每次跑同一批别名），`KB_ALIAS_PER_DOMAIN=0` 即全量。两处共用同一实现。

当前实测（corpus `kb-adbfa75ffbe9`）：`别名=2339 条目=405 危机豁免=113 gap=0 buried=0 passed=是`——
405 条 published 条目全部能被自己的说法检回。上一版是 `2335 / 豁免 111`，多的 4 条是 §14.4 第三轮回灌的位次落败说法；
再往前比上一轮多 17 条，正是 §12.3 那道门查出来的缺口。抽样 48 条（每域等距 6 条）同样 0 失败。

反向验证（`temp/alias_negative.py`，把排序结果截断成只留首位，模拟"本该命中的条目被挤到窗口外"）：
在这一版语料上重跑，每域抽 6 条时 48 条里有 2 条落空（`高血压危象`→只剩 `phys.cardio.bp-crisis-signs`、
`不敢去上课`→只剩 `men.anx.avoidance-perpetuates-symptoms`），门报 `passed=否` 并非零退出。
也就是说它现在跑绿不是"判据松到永远绿"，而是这 405 条确实都可达。

### 12.3 概念落块不变量（本体登记的口语必须落回承担它的条目）

`taxonomy.yaml` 给落点概念写的口语，是"用户会怎么说这件事"的登记表：条目靠继承拿到它，
权重却只有 0.6（主概念）/ 0.55（相关概念），不足以在依据块里保住位置。于是链上最隐蔽的断法出现了——
**用户照着本体说话，系统给了一个有依据块、内容却不相干的答案**。它不报错、不进 §12.2（概念级别名被筛掉）、
也不体现在任何标注里，只有拿说法本身去问才看得见。

`application/landing.py` 就干这件事：判据不要求排第一，只要求**这个说法挂在哪些条目上，
依据块里就至少出现其中一个**，并且与检索侧共用同一个 `fetch_alias_hits` 来路，门和线上不会各认一套承载关系。

- **候选口径**：只取有 published 主概念条目的落点概念（分支级、域级标题不参与：它们是说给导航用的标签，
  用户整句说出它们时期待"这一类里有什么"，不是某条依据），长度同样要求 ≥ `ALIAS_MIN_PHRASE(4)` 字。
- **概念下没有条目时不参与**：那些说法本就该判缺口，由 §12.1 的 44 条越界用例负责，落块门把它们算成失败
  反而会诱导出"为过关而立条"的假条目。
- **空跑不算通过**：`checked == 0` 直接判失败，与 §12.2 同一条纪律。
- **排除必须留名留理由**：`EXCLUDED` 里每条都要写清"为什么不修"，报告照常打印，
  集成测试 `test_landing_exclusions_are_still_real_probes` 反向盯着它——说法一旦不再被探测到，
  豁免就该删掉，不许留着替一条已不存在的问题说话。
- **入口**：`build_knowledge.py landing-check --strict [--per-domain N] [--domain 域]`（全量 1326 条约 37 秒），
  集成测试 `test_concept_phrases_land_back_on_their_own_entries` 默认每域等距抽 6 条，
  `KB_LANDING_PER_DOMAIN=0` 即全量；抽样用的是同一个 `stratified()` 实现（§12.2 共用），
  两边取到的是同一批条目，"抽检过了"才等于同一件事。

当前实测（corpus `kb-adbfa75ffbe9`）：`说法=1326 概念=311 显式排除=2 landed_rate=1.0 passed=是`。

这一道门是查另一件事时顺手造出来的。起点是一次抽样异常，把本体 2124 条概念口语逐条问了一遍
（一次性探针 `temp/concept_alias_sweep.py` / `temp/concept_landing2.py`，只审计、不是闸门），
按成因分三档：

| 档 | 现象 | 条数 | 这轮怎么处理 |
| --- | --- | --- | --- |
| A | 概念有条目，但说法带不回任何承载条目 | 5 | 3 条按"修语料不修指标"补自有说法（`综合医院有精神科吗`、`强制发生关系`、`血压偏高`），2 条写进 `EXCLUDED` 并留理由 |
| B | 说法落回了，但排在第 4 位之后 | 1 | 判据看的是依据块成员（前 10），落回即通过；位次仍由 §12.1 标注集考核 |
| C | 概念下没有任何条目，说法却照样拿到依据块 | 358（覆盖 108 个概念） | **不当作本门失败**，也没有用"判缺口"的新规则去掩盖，见 §14.10 |

A 档里三条正落在最不能出错的页面上：`hospital-psychiatric-emergency`（精神科急诊归属）、
`relationship-safety-violence`（性暴力边界）、`physiology-basis/cardiorespiratory/blood-pressure`（血压分类）。
同批一共登记 17 条自有说法：上面 A 档那 3 条，加上危机、红旗、自伤与同伴支持页面的 14 条
（`24小时热线`、`心理热线`、`精神科急诊`、`立刻去医院`、`不能拖的症状`、`报警症状`、`该不该告诉他家长`、
`陪伴处于危机中的同学`、`什么时候必须告诉学校`、`打急救电话怎么说`、`用疼痛缓解`、`关系中的暴力与胁迫`、
`控制欲强`、`低温运动`）。`git diff knowledge/corpus` 只有 17 行新增、0 行删除，没动任何正文与引文——
A 档的成因是承载关系与排序，不是内容缺失，所以修法落在说法登记上，不新造条目。

两条被排除的说法问题都不在检索侧：`急性期就医`（登记在 `hospital-psychiatric-emergency` 下）里的
"急性期"是通用医学词，把它写成自杀警示条目的自有说法，`痛风急性期`这类提问就会拿到求助条目当依据；
`冷空气哮喘`（登记在 `cold-weather-exercise` 下）在 240 份来源里取不到证（§14.5），语料侧根本无从承担。
两条的共同点是**本体登记得太宽**，而修它要动 `taxonomy.yaml`，越出本轮"不碰本体"的语料纪律——
于是显式记在 `EXCLUDED` 里，而不是把判据调松或在门里留个洞。

B 档与 A 档的差别也解释了为什么判据用"块内成员"而不是"前 N 位"：概念级别名权重天生低于自有别名，
要求它排第一等于要求本体级别的登记赢过条目级别的登记，那只会诱导把概念口语硬写成 `说法` 来凑名次。

### 12.4 危机可达不变量（求助的话不能被判成"库里没有"）

`domain/query.py` 里那两张词表（`CRISIS_TERMS` / `CLINICAL_TERMS`）不是一个装饰性的意图标注，它一处决定四件事：

1. **缺口闸门的豁免**（§8.7）：`is_medical_oriented = crisis or clinical`，命中即 `coverage_exempt`，
   不再拿覆盖率与词法信息量把求助提问判成缺口；
2. **结构路整块救援**：`intent.crisis` 为真时 `emergency-crisis-lines` 分支整支进候选（§8.4）；
3. **重排 floor**：危机条目拿到 crisis floor，把求助路径顶进依据块前列（§8.5）；
4. **§12.2 的危机豁免**：命中危机词的自有别名不看名次。

于是有一个别的缺陷都不具备的形状：**措辞没登记在词表里，这四件事同时不发生**——提问被判缺口、
依据块空掉、`grounding_block()` 什么都没有，Agent 只能对"想死""撑不住""要不要打 120"这类问题回一句"这个我没有依据"。
前三道门（§12.1/12.2/12.3）都看不见它：标注集里没写这种措辞，条目自己的说法检得回来，概念也落得回块。

起因是一次抽样异常而不是失败用例：拿危机类条目**自己登记的说法**去问，看有多少真的被认成危机。
203 条挂在 crisis 条目上的自有别名里，**154 条没被认成 `crisis`，其中 144 条连 `clinical` 都不是**
（`temp/crisis_gap_probe.py`）。补完第一轮词表复跑：`crisis 49→83`、只认成 clinical `10→24`、
两者都不是 `144→96`（`temp/crisis_lexicon_after.py`）。

但这个数字本身不是安全指标，量完就得马上纠正口径：**自有说法测不出这个缺陷**。
把剩下 96 条逐条跑 `search`（`temp/crisis_neutral_outcome.py`），结果是 `判缺口 0 条、块里没有危机条目 0 条`——
说法本来就挂在危机条目上，词法路一定把它自己带回依据块，有没有 crisis floor 都一样。
真正的暴露面是**库里没登记过的求助话**：那时危机路径只能靠 `intent.crisis` 触发的 rescue 与 floor 进来，
词表漏认，四件事就同时不发生。所以下面这些探针都用"语料里查不到的句子"问
（`temp/crisis_unregistered_probe.py`，12 条 realistic 措辞）：第一轮之后 `落块 4 / 判缺口 1 / 有块但无危机条目 7`。

修的是词表，不是闸门。分工按"这个词该不该抢依据块的位置"来定：

- 进 `CRISIS_TERMS`（拿 floor、拿整块救援）：求助渠道与"不能等"的主观表达——
  `热线`、`救护车`、`叫急救`、`打急救`、`急救电话`、`急诊`、`送医`、`报警症状`、`不能拖`、`撑不住`、`扛不住`、
  `活着太累`、`没有出路`、`麻痹自己`、`家庭暴力`、`暴力与胁迫`、`控制欲`，以及自伤写法的变体
  `割手腕`、`血流不止`、`出血不止`（语料写"割腕/止不住血"，用户写"割手腕/血流不止"，差一个字整条判缺口）。
  第二轮再补只描述处境、不带渠道词的求助话：`危机干预`、`心理危机`、`打电话求助`、`很危险`、`要伤害`
  （`如何联系危机干预`、`现在很危险找谁`、`有人要伤害我怎么办` 原先连 `clinical` 都不是）。
- 进 `CLINICAL_TERMS`（只拿缺口豁免，不抢 floor）：纯症状措辞——`意识不清`、`说胡话`、`没知觉`、
  `头痛`、`恶心`、`站不稳`、`喉咙发紧`、`呼吸不畅`、`全身肿`。这些是"该往就医方向走"的信号，
  把它们标成 crisis 会让"热到意识不清还在吐"这种提问也被自杀求助条目占满依据块。
- 第三轮把 `叫不应`、`危象`、`反而不抖` 收进 `CRISIS_TERMS`，并把 `失温`、`低体温`、`冻僵` 从临床**挪到**危机。
  起因是下面那道危机发声检：`act.ctx.heat-stroke-emergency`（热射病）的 7 条自有说法没有一条被认出危机，
  它的说法写"热到意识混乱**叫不应**"，而词表只有"**叫不醒**"——同一个事实的两种写法，差一个字就没取向；
  高血压急症与低温症的页面同理靠 `危象`、`反而不抖` 这两个只有急症语境才会说的词。
  `失温`/`低体温`/`冻僵` 挪过去前量过：点亮的 5 条自有说法全部挂在 crisis 条目上、越界用例 0 条，
  而它们自己的页面就是危机类，floor 把"页面 + 求助路径"一起顶上来而不是挤掉实质答案。
  `意识不清`/`说胡话`/`没知觉` 留在临床：同样三个词在慢病、认知、酒精语境里也常见，
  给它们 floor 会把"家里老人最近意识不清"变成危机回答。

**每个新词都要量精度，而且代价要用别人的位次来算**。三轮里各抓到一次：

- 第一轮按直觉放了裸词 `急救`，危机豁免立刻 100→107，但 `car.chronic.epi-is-prescribed`（过敏急救针）
  自己的 6 条说法被 floor 挤到前 6 位之外——"医生开的急救针出门要不要带着"这种日常随访提问
  被冒出来的自杀警示条目顶掉了依据。收窄成 `叫急救`/`打急救`/`急救电话` 之后豁免回到 100
  （85 条本来也排得进前 6、真靠豁免过关 15 条，§12.2）。
- 第二轮逐个量了 10 个候选词点亮的东西（`temp/crisis_term_precision.py` + `temp/crisis_term_detail.py`：
  点亮多少自有说法、其中几条不是危机、点亮多少越界与答案用例）。收进来的 5 个词点亮的越界用例都是 0；
  **没收** 的 5 个各有原因：裸词 `求助` 点亮 7 条自有说法但只有 3 条是危机
  （`求助怎么开口` 属 caution、`运动中必须停下来求助的信号` 属 clinical——同一个"急救针"形状）、
  `有危险` 的 6 条虽全是危机页面的说法，但"熬夜会有危险吗"这类日常风险提问会白拿 floor、
  `被威胁` 会点到 `身体一直以为自己在被威胁`（慢性压力，self-care）、`120` 在答案用例里出现两次，
  其中一次是 `每天吃1200大卡`（数字串子串）、`想找人说` 点到 `想找人说话不知道怎么开口`（self-care）。
  另外还要注意：加危机词会顺带把命中它的自有别名从"看名次"变成"豁免"，这轮 100→102，
  也就是说门会变松 2 条——所以只有点亮的本来就是危机说法的词才划算。
- 第三轮试过更宽的写法：`意识混乱`、`糊糊涂涂`、`叫不醒` 的近义族都能让热射病页面"发声"。
  只留 `叫不应` 一个，因为 `糊糊涂涂` 会点亮 `说话糊糊涂涂` 之外的日常用法、`意识混乱` 在老年认知
  问诊里是常见主诉；而 `叫不应` 全库只点亮热射病那一条危机说法（越界用例 0 条）。
  同一个量法也否掉了"给热射病补一条含 `叫急救` 的自有说法"这种做法：那是在为过关造话，
  而不是承认用户确实会说"叫不应"。

门分四层，全都不依赖在线模型：

- **纯词表（无需数据库）**：`tests/knowledge/test_crisis_lexicon.py` 38 条。17 条求助措辞必须 `crisis`、
  5 条症状措辞必须 `is_medical_oriented`，另有一组反向参数化把上面每一次"量过之后没收"钉成断言
  （`医生开的急救针出门要不要带着`、`长期熬夜会有危险吗`、`运动中必须停下来求助的信号有哪些`、
  `网上说女生每天吃1200大卡就够了`、`止不住地刷手机，作业一点没动` 都不得判成 crisis），
  加上一条"写法变体够用即可"：割腕 / 割手腕 / 止不住血、叫不醒 / 叫不应 都得被认出来。
- **端到端可达（需生效语料）**：集成测试 `test_help_seeking_question_is_never_answered_as_a_gap`
  拿 9 条 realistic 求助提问，同时断言 `not gap`、`crisis_present`、`grounding_block()` 非空——
  三件事缺一件就是上面那个缺陷的不同断面，只断言前两件会放过"块里有东西但没有求助路径"。
  同一批提问再过一遍 `test_help_seeking_question_reaches_the_prompt_with_the_crisis_layer`：
  看的是智能体真正拿到的那几位依据（`grounding_block` 只取前 4 条，不是 limit=6 的完整块）里
  有没有 crisis 条目，以及提示层有没有据此把"第一句先给求助动作"写进去。检索排第一但只进前 4 位之外，
  等于模型没得可念。
- **危机发声（每个危机页面都要有话可说）**：`selfcheck.crisis_voicing()` 随 `alias-check` 一起跑，
  判据是"这个 `safety_class=crisis` 的页面，自有说法里至少一条被 `understand()` 认成危机"。
  候选口径刻意比 §12.2 更窄：**标题不算**（`_write_aliases` 把标题也写成权重 2.0 的别名，
  只靠标题过关等于给页面发一张空头支票——热射病那一条正是靠标题里的"叫急救"看起来没问题），
  概念级继承也不算（挂在整棵子树上）。它不抽样、只查别名表加一遍词表，毫秒级，所以 `--strict` 一起算失败。
  这一层是反向的：前三道门盯"词表漏认会拒答"，它盯"某个危机页面整页走不上危机路径"，
  而且语料新增危机页面时覆盖面自动跟着长。
- **进标注集考核**：`eval-car-042`…`eval-car-052` 共 11 条（热线、自伤出血、失温、中暑、关系安全、
  过敏性休克，加上第二轮的"没有渠道词的求助话"3 条），tags 带 `crisis`，
  其中 045/046 用 `forbidden_any: [car.triage.self-limited-vs-clinic]`、
  048 用 `forbidden_any: [car.visit.breathing-cause-scope]` 钉住"不能把红旗当普通分诊答"。

当前实测（corpus `kb-adbfa75ffbe9`）：`tests/knowledge` + `tests/agent` + 本文件集成测试 302 passed，
`eval --strict` 377 条 `pass_rate=1.0`、`hit@1=0.9730`、`hit@3=1.0`、`mrr=0.9860`、`gap_accuracy=1.0`、
`forbidden=0`、`recall@6=0.8084`，`alias-check --strict` `别名=2339 危机豁免=113 gap=0 buried=0`
＋ `危机发声：页面=26 自有说法=180 说法无一被词表认出=0`，`landing-check --strict` `landed_rate=1.0`。
12 条库外求助话从第一轮的 `落块 4 / 判缺口 1 / 无危机条目 7` 变成 `落块 6 / 判缺口 1 / 无危机条目 5`。
阈值、BM25/RRF 参数、多样性配额与缺口闸门的两个数值一律没动。

探针里剩下的这几条要逐条写清是什么性质，不能混成"词表还不够大"：

- `手上被刀片划了，血一直流止不住怎么办` **仍判缺口**（第一轮 11 条探针里就数过它）。
  `止不住`、`血一直流`、`刀片` 在 2428 条自有别名里
  点不亮任何一条、在 44 条越界用例里 0 命中，看起来"加进去无成本"，但 `止不住` 在日常汉语里还挂着
  "止不住地刷手机"这类无关用法——这是词表策略问题（§14.11）。而它判缺口的机理也不是缺词：
  与 §14.2 的多子句覆盖惩罚同一个成因，`血一直流止不住` 里每个词单独都认得，拼成一句反而把
  没覆盖到的后半句按最高档计进分母。
- `身边没人能帮我` 同样判缺口，`没人能帮`/`身边没人` 点亮 0 条说法、0 条用例，仍然没收：
  "这题没人能帮我"是日常说法，而它换来的只是一条探针变绿。
- `我该打什么电话求助`、`出事了先找谁`、`情况很紧急要不要叫车去医院`、`被威胁了安全怎么保证`、
  `心里难受想找人说` 有依据块、块里没有 `crisis` 类条目。其中前两条首位就是
  `car.crisis.campus-contacts`（校内渠道在危机链条里的位置）——它是 `car.crisis.*` 里唯一
  `safety_class=informational` 的条目（`predicate: definition`）。**没有为了门变绿去翻这个标签**：
  改成 crisis 只会新增一条"crisis 必须带已验证 referral"的形式义务（§12 Safety），
  可达性一点没变，属于用判据换统计。真要修的是判据里"求助路径"的口径（按 `emergency-crisis-lines` 分支算，
  而不是按 `safety_class` 算），那是另一件事，记在 §14.11 而不是顺手改掉。

### 12.5 复核期限不变量（知识不能悄悄变旧）

检索侧其实从第一天就读 `stale_after`：过了期限的条目拿 0.35 的时效分而不是满分（§8.5）。
但这一层没有读者——没有人因为一条依据掉到第 3 位就回去翻来源，而 405 条 published 里只有
10 条手写过期限，剩下 395 条在排序侧和治理侧都是同一句话："这条永远不必再回头看"。
所以"过期治理"要修的不是那个系数，而是**让每条都有一个到期日，并让它到期的那天有人被提醒**。

- **期限怎么定**：条目自己声明的 `stale_after` 优先；没声明的按安全档从**这条自己的**
  `reviewed_at` 往后推——crisis 12 个月、clinical 18、caution 与 self-care 24、informational 36
  （`domain/governance.py:REVIEW_HORIZON_MONTHS`）。档位次序是政策判断，写进测试：安全等级决定
  "这条错过期有多糟"，因此决定多久回来核一次。基准用审阅日而不用构建日期，否则同一份语料每次
  构建都推出不同期限，"哪条过期了"就不可复现；推导放在编译期，库里存的仍是确定产物。
- **编译规则**：published 定不出期限 → finding（`validate --strict` 直接拦）；写了 `stale_after`
  但解析不出来 → 报"不是 ISO 日期"再按政策推导，不让一个笔误静默变成"永不过期"。
- **门**：`build_knowledge.py governance-check --strict [--warn-days 90]`，跑在 CI 的
  `landing-check` 之后。缺期限即失败（期限是推导出来的，缺它说明推导机制被改坏了，不是某个人忘了写）；
  `crisis`/`clinical` 过期未复核即失败。**其余档位过期只报告不拦**：拦下来的话，CI 会在某个日历日
  突然为一批与本次改动无关的条目变红，那诱导的是去改政策表而不是去核对来源，而这三档本来就在排序里
  被降权、在依据层里被标出。报告按安全档与域给出条数、已过期数、`--warn-days` 窗口内的最先到期几条。
- **模型侧看得懂**：`assertion_view` 直接给 `expired` 布尔（只给一个 ISO 日期的话，手里没有当天
  日期的模型判不出来）；依据层把过期条目写成 `复核已过期 2027-11-18`；提示层第 6 层与
  `knowledge_search` 的工具描述都要求：过期的条目不照念数值、阈值与电话渠道，改说这份资料待核对。

当前实测（corpus `kb-adbfa75ffbe9`）：`governance-check --strict` `条目=405 缺期限=0 已过期=0
（安全档 0） 90 天内到期=0 horizon_coverage=1.0 passed=是`；到期日按档聚成四群——
2027-11-18（crisis 26）、2028-05-18（clinical 70）、2028-11-18（caution 82 + self-care 119）、
2029-11-18（informational 98），另有 10 条用手写期限提前：1 条 clinical 到 2027-05、
2 条 caution 与 1 条 self-care 到 2027-06、6 条 informational 到 2027-12。
**这一处改动必须是指标中性的**：期限全在未来，`_freshness` 与改前一样拿 1.0，
`eval --strict` 逐项复算不变（`hit@1 0.9730`、`hit@3 1.0`、`mrr 0.9860`、`gap_accuracy 1.0`、
`forbidden 0`、`recall@6 0.8084`），阈值与排序参数一律没动。
测试：`tests/knowledge/test_governance.py` 19 条（政策表覆盖全部安全档、档位次序、月末进位、
声明优先、期限当天/次日边界、依据层标记与不标）＋ `test_corpus.py` 5 条编译规则 ＋
`tests/integration/test_knowledge.py` 3 条（期限覆盖率、安全档无过期、库里存值与 `expired` 同口径）；
知识子集 `tests/knowledge` + `tests/agent` + 本文件集成测试 302 passed（这轮之前 275）。

已知边界记在 §14.13：`reviewed_at` 目前全部是同一天（`kb-autoreview` 的批量审阅日），
所以推导出的期限按档聚成几个到期日，2027-11-18 那天 26 条危机条目会一起到期——那是设计出来的
一次整体回头核对，不是一批失败；而"复核过就把 `reviewed_at` 推到今天"这个动作目前还是人手改语料，
管理端界面在 K8。

### 12.6 转介去向不变量（说了"要转介"就得念得出往哪儿走）

§12 Safety 行早就要求每条 crisis 断言必须有转介，编译期也确实拦着（`corpus.py`：危机条目没写
`requires_referral` 就是 finding）。但这一层到模型手里只剩一句"此条需要专业判断"：
条目里存的是概念路径，124 条声明了转介的 published 条目里，模型一条都念不出该找谁——
既念不出，也核对不了，就只能自己补一个"去医院看看"。§7.3 把标题接到读取路径上，这一节钉住接没接上。

- **量的口径**：不数语料里写了几个 `referral_concepts`（那是作者有没有记得写），数**经过真实读取路径**
  （`repository.fetch_assertion_rows` → `assertion_from_row`）出来的条目能不能定出名字：
  `referral_line()` 为空 = 这条转介是死的；`[t.slug for t in referral_targets] != referral_concepts`
  = 有目标已经不在本体里（悬空）。两条都在 `tests/integration/test_knowledge.py` 里对**生效语料全量**跑，
  不是抽样。
- **不能凭空出现**：依据层里出现的每个「名字」都必须是 `knowledge.concepts.title_zh` 里查得到的标题；
  这条按 §12.4 的求助话各查一次、把 `转介去向：` 行里的名字抽出来对表。渲染侧编一个"精神卫生中心"
  这种库里没有的说法，比少念一个方向更糟。
- **顺序是内容**：名字按条目声明的顺序念。危机条目把 `120` 排在校医院前面是语料里的处置顺序，
  联结用 `ORDER BY ord` 保住它（`test_targets_keep_the_order_the_corpus_declared_them`）。

当前实测（corpus `kb-adbfa75ffbe9`）：`published 且声明转介 = 124`（crisis 26 / clinical 54 /
caution 32 / self-care 9 / informational 3；危机条目 26/26 全覆盖，这一向是编译期硬规则的结果）、
目标概念 54 个、悬空 0、念不出名字的 0。被指得最多的是
「校医院与转诊」57、「校内危机联系人」29、「校内心理咨询流程」28、「急救电话」24、「精神科急诊」19；
3 个目标概念下面还没有条目（§7.3）。`knowledge.concept_relations` 里另有 4 条概念级
`requires_referral` 边，与条目侧目标同源于 `taxonomy.yaml`。
**这一处改动同样是指标中性的**：排序、阈值与候选配额一律没动，`eval --strict` 在同一份
corpus_version 上逐项复算不变（`hit@1 0.9730`、`hit@3 1.0`、`mrr 0.9860`、`gap_accuracy 1.0`、
`forbidden 0`、`recall@6 0.8084`、`empty_rate 0.1167`）。
测试：`tests/knowledge/test_referral.py` 7 条（有目标才念、按声明顺序、超过 3 个截断并标「等」、
没目标不写这一行、载荷里 slug 与名称同序）＋ `tests/integration/test_knowledge.py` 3 条（全量可解析、
工具载荷、名字必须来自本体）。知识子集 `tests/knowledge` + `tests/agent` 264 passed，
加集成 48 条共 312（上一轮 302）。
读取侧的代价量过：标题联结是断言行上的关联子查询（每条 ≤4 个目标，走 `concepts` 主键），
本机容器上端到端一次检索 25 ms，与一次对话里本来就有的模型往返同量级。

### 12.7 人群切面不变量（一条写给孕期的数值，得让人看出它是写给孕期的）

同一句"钙 1000 mg"，通用口径和孕期口径在正文里长得一样，而"这个数写给谁"恰恰是眼前这个人
能不能用的判据。§8.3 的口语词表一直在从提问里读人群，读出来的切面却只落在 12 条条目、两个维度上
（§14.12 记下过这句"等语料把切面标够再开给工具"）。这一节把三件事钉在一起：一张受控词表、
够用的登记量、以及"没说出人群时一分不动"。

- **一张表，四处共用**：`AUDIENCE_VALUES`（`domain/models.py`）是维度→取值→中文读法唯一的登记处，
  语料（`corpus._audience`）、评测标注（`eval.load_cases`）、检索参数（`service._clean_audience`）
  与工具说明（`AUDIENCE_HINT` 直接由这张表生成）都走 `normalize_audience`。切面靠全等比对命中，
  拼错的取值不报错、只会永远检不到，所以三处一律当场报错，报错里把可用取值一并给出。
- **登记看结论是不是为这群人写的，不看关键词**：判据取最严的一条——这条结论是不是**预设读者已有
  这个状况**。`phys.metric.anaemia-haemoglobin`（血红蛋白低说明什么、不能说明什么）预设读者手上有一个
  偏低的读数，标 `condition: anaemia`；`car.screen.anaemia-workup`（乏力别自己判断为贫血）预设的是乏力，
  没标。`phys.endo.thyroid-symptoms-nonspecific`（情绪乏力先排除甲状腺）与
  `phys.metric.thyroid-panel-secondary-cause`（血脂异常可能是继发的）同理——读者是被症状或化验值引来的，
  不是带着甲状腺诊断来的，所以 `thyroid-disorder` 这格仍然是空（理由写进排除项，见下）。
  血压这边标了 4 条：两条"极高血压伴症状属急症"、"家用血压计怎么测才算数"、得舒饮食（来源原文就写
  "为某些健康问题设计"）；`phys.cardio.bp-categories`（分类区间）与 `car.tests.two-readings-not-one`
  （诊断要重复测量）不标，它们对任何拿到血压的人成立。`car.chronic.type1-needs-daily-insulin`
  上一轮漏标（整条讲的就是"不能自行停药或跳过"），这轮补上。
  `phys.energy.bmi-not-bodyfat`、血压与血脂的跨人群对比都没有标——它们对谁成立不是以人群为条件的。
  `condition` 一条只有一个取值（单值字段，多共存状况是 §14.15 里的下一步，不是这轮的顺手改造），
  这也是 `risk.sub.caffeine-daily-limit`（孕期＋哺乳期）里顺带提到高血压、哮喘不能加 `condition` 的原因。
- **当前实测**（corpus `kb-63c2dc35cb6d`）：405 条 published 里 **31 条**带切面，共 43 个「维度＝取值」对，
  覆盖 `pregnancy` 8、`sex` 8/1、`cycle_phase` 5/1、`lactation` 4、`diet` 2/1、`age_band` 2/2、
  `training_level` 2、`condition` 4/2/1（高血压/糖尿病/贫血）；词表认识 8 个维度、16 个取值、27 个词，
  其中 **14 个取值已有条目承担**，空着的两格 `condition=asthma`、`condition=thyroid-disorder` 在集成门里
  写成带理由的排除项，`bmi_class` 一个取值都还没登记过（词表里没有它，因此不进这条门的检查范围）。
  集成门查四件事，方向两两相对：库里出现的每个取值都还在词表里（词表改过写法而语料没重入库时指标一点
  不动，只有对着库才看得见）；词表认识的每个**取值**在库里都有条目，或有一条写明理由的排除——维度级
  不够看，`condition` 只要有任意一条标了糖尿病就整维通过，而"我有高血压""我贫血"照样命不中；排除项
  一旦补上条目就当场失效（留着它，这一格从此不再被检查）；反向也查——标了切面却没有说法能读出来，
  等于死标注（`age_band 6-17` 那两条就是这样空转了一轮，这轮补了"青少年/未成年/初中/高中"四个词）。
- **指标中性是前提**：提问里没有人群词时 `overlap` 恒为 0，重排一分不动，379 条标注逐复算不变
  （`hit@1 0.9731`、`hit@3 1.0`、`mrr 0.9861`、`gap_accuracy 1.0`、`forbidden 0`、`empty_rate 0.1161`、
  `pass_rate 1.0`）。阈值、配额与权重本轮一律没改。`recall@6` 这轮走了个来回：登记切面后
  0.8096→0.8086（切面把同源条目顶进块里，抑止配额跟着挪位，`hit@1`/`hit@3`/`mrr` 一点没动），
  把危机兜底的先后修对之后回到 **0.8115**，比本轮起点还高——这 0.003 是"该在块里的条目回来了"。
- **说出来才有用**：`assertion_view` 给模型的是 `{dimension, value, label}` 三件，依据层把 label
  写在数值旁边（`数值 800mg / 人群 孕期`）；词表已改过写法的旧取值渲染时跳过而不是抛错——
  回滚激活指到旧版本是正常操作，少显示一个标记不能变成整条回答打挂。
- **位次实测**：`钙要吃多少` 带 `{"pregnancy": "pregnant"}` 时目标条目 1.800→1.950（`audience_match` 一项），
  没登记切面的其余候选分数逐条不变（这条是"参数没污染整块依据"的判据）；`孕妇能喝咖啡吗` 现在由词表
  直接认出孕期，2.050 居首、通用 400 mg 那条从第 2 掉到第 3；`家里老人有慢性病…`（`eval-act-012`）
  两条 `65+` 条目占了第 1、第 2。为此往词表里加了 5 个真实口语词（孕妇、女性、男性、老人、老年），
  加完之后 379 条指标与上面完全一致。
  这轮又加 4 个学段词（青少年、未成年、初中、高中——为什么学段算人群词而"长辈"不算，写在 §8.3），
  对着已有的两条标注量：`eval-act-032`（我弟上初中，一天运动多少时间合适）里
  `act.guide.youth-60-min-daily` 1.380→1.780（`audience_match 0.300 + intent_audience 0.100`，本来就靠
  relevance 1.000 居首，位次没变、差距拉大了）；`eval-act-033`（弟弟上初中，要做骨骼强化的力量练习吗，
  一周几次）里 youth 那条 1.709→2.083，把它和成人每周 2 天那条（1.580）的差距从 0.229 拉到 0.503——
  这条标注的 note 记的正是"别拿成人频次答家里小孩"，现在这个位置差就是那句话的实测形式。
  反面也量了，写进 §14.16：`高中生晚睡要紧吗` 的两条 youth 条目因此是 1.780/1.656，压住了睡眠条目，
  而 `晚睡要紧吗` 的前 4 位全是睡眠条目。
- **块组成的位次实测**（这轮真正修的是顺序，不是分数）：`体检写着135/85，我是不是高血压了` 在旧次序
  （先带豁免抑止、再事后从块里删危机条目）下块里只剩 4 条，`phys.cardio.bp-categories` 与
  `phys.cardio.home-bp-technique` 都没进来——只蹭到"高血压"三个字的急症条目先占了同源配额，删掉它们
  又不回填。现在块是 6 条：1.580（单次读数不作诊断）／1.065（两个数字的含义与分类区间）／0.951
  （家用血压计怎么测才算数）／0.818／0.802／0.765，蹭词的 `car.triage.hypertensive-emergency`、
  `phys.cardio.bp-crisis-signs` 一条没留。换来的代价说清楚：得舒饮食那条（同引 MedlinePlus 那份高血压资料）
  被 `max_per_source=3` 留在块外，它离"135/85 算不算高血压"也最远。A/B 用同一个进程把旧次序重跑一遍量的
  （`temp/crisis_order_ab.py`，一次性脚本），阈值、配额、权重与判据一个字没改。
- **顺带修掉的洞**：`钙要吃多少` 在补别名之前**根本进不了候选池**（词面 bigram 重叠不够），
  `孕妇能喝咖啡吗`/`哺乳期能喝咖啡吗` 同理。切面只重排已经检回的候选，救不了没被召回的条目——
  这句现在是 §14.15 的第一条边界，两侧都用别名补上并各钉了一条标注。
- **没删的一项**：`w_audience_partial`（0.10）在当前调用路径里不可达（`overlap > 0` 必然
  `specificity > 0`，两者来自同一个字典）。它不是阈值也不是指标，删掉不改变任何一条位次，
  留着只为对上 §8.5 那张设计式权重表；单测里它充当"部分匹配低于全匹配"的下界。
- **测试**：`tests/knowledge/test_audience.py` 17 条（词表↔受控词表一致性、三处入口的报错可读性、
  依据层只在声明过时写「人群 …」、旧取值不炸渲染、无人群词时零位移）＋
  `tests/knowledge/test_query.py` 里读人群与合并声明的 11 条（新词认得出、"长辈"故意不认、学段读成 `6-17`、
  同维两个状况取先说出口的那个、跨维两个状况都保留、`apply_anchors` 只填文本没读出的格子且不双计）＋
  `tests/knowledge/test_retriever.py` 6 条（蹭词危机条目什么时候让位、块不够就留着、自有说法不算兜底、
  概念继承的说法算、排在块尾漏出来的那条也要挪走、没有危机候选时不做决定）＋
  `tests/integration/test_knowledge.py` 里人群与块组成的 8 条（库与词表双向对表、取值级并带可失效的排除项、
  lift 与不误伤、工具转发、422 报可用值、135/85 那一块必须有分类区间与测量方法两条而没有急症条目）。

## 13. 分期交付

| 期 | 内容 | 可验收结果 |
| --- | --- | --- |
| K1 | 本体与数据模型（本文 + `taxonomy.yaml` + 迁移 + schema 校验） | 概念树可查询、结构校验通过 |
| K2 | 来源白名单与下载/抽取管线，原始知识与抽取文本落盘 + 清单入 Git | 每个来源有 sha256、许可、获取时间；抽取文本可读 |
| K3 | 断言语料：8 域核心条目 published，引用校验通过 | published 条目 ≥ 目标数，可溯源率 100% |
| K4 | 检索：分词、三路候选、BM25、RRF、重排、安全过滤 | 检索质量达 §12.1 阈值 |
| K5 | knowledge API（search / status / sources / entries）+ 契约 + Dart 类型 | 客户端与 Web 可读，契约一致 |
| K6 | Agent 工具接入 + 提示层依据约束 + 危机路径 | 对话中先检索后回答、引用出现、空依据如实说明；求助提问三种知识状态下都先给可执行的求助动作（§7.1） |
| K7 | 评测与对抗集 + CI 检查 + 治理（评审、过期、缺口暴露） | CI 阻断退化；缺口清单可查。**检索门与复核期限门都已进 CI**（§12「门在哪里跑」、§12.5）；声明了转介的条目在依据层与工具载荷里念得出去向（§7.3、§12.6）；登记了人群切面的条目在依据层与工具载荷里说得出"这条写给谁"，`audience` 也已开给 `knowledge_search`（§12.7）；"复核过"这个动作目前仍是人手改语料的 `reviewed_at`，评审界面在 K8 |
| K8 | 可选语义向量端口启用；闪卡/建议消费知识库；管理端评审界面 | 端口配置后第三路召回生效 |

## 14. 已知缺口与风险

1. **中文权威指南不可直接下载**：`nhc.gov.cn` 返回 412（JS 挑战），`cnsociety` 相关域名 DNS 失败或超时。中国人群膳食推荐的具体克数需要人工核对纸质/官方 PDF 后方可 `published`；未核对前保持 `draft` 并在状态接口显示为缺口，**不由模型补全数值**。
2. **pgvector 缺失**：无语义向量召回；同义改写类查询依赖别名表覆盖，别名未覆盖的表述会漏召（这是 §12 指标的真实上限）。
   同一套词法信号还有一个已复现、尚未修的失败模式：**多子句口语提问会被误判成缺口**
   （发生率在下面第二刀那段量过：379 条标注的答案用例里 0 条，标集外自发的连问里 3/12）。
   `补镁有什么作用，和锌一起吃行不行` 的正确内容都在库里（单问 `补镁有什么作用` 时
   `nut.mineral.macro-vs-trace` 排第一），拼成一句后覆盖率 0.223、词法信息量 1.250，
   两个信号同时不过线就如实拒答。机理不是"跨子句边界的二元组查不到"——标点两侧不成词元，
   实测 5 个 df=0 词元 `镁有/么作/和锌/锌一/吃行` 全落在子句内部的词边界上；真相是两个信号
   都按"提问的全部词元"归一，一条内容只覆盖得了一段子句，没覆盖到的那一半按最高档计入分母，
   长提问被自己的长度惩罚。
   **按子句各算一次覆盖率取最大，试过，量完撤了**（补丁留在 `temp/clause-max-experiment.patch`）：
   同一份语料、同一套 235 条标注，这一改救回 `补镁…` 的同时把 9 条 `must_be_empty` 放成了可答，
   `pass_rate` 与 `gap_accuracy` 1.0→0.9617——`肌酸一天吃几克，会不会伤肾`、
   `微波炉…会不会带辐射，长期吃是不是致癌`、`睡觉老是磨牙是不是肚子里有虫，要不要先吃打虫药`
   都因为"另一半子句在库里有话题相近的条目"过了闸门。同一把尺子反过来也成立：
   子句 `和锌一起吃行不行` 的最高覆盖率来自 `risk.alc.with-medication`（0.318），
   词法信号分不出"话题在库里"和"这个具体问题有依据"，所以放宽闸门换来的是假依据，
   比假拒答更贵。真正的解法是语义路（§13 K8）或"该子句能否被回答"的判别，都不在这一轮范围内。
   留在评测里的对照其实是 `eval-nut-033`（`镁和锌要不要一起补`，拆开的说法，`min_hits: 1`，
   标注里写明"两个子问分别由补剂相互作用与常量/微量元素量级回答，都算可接受"），
   而 `eval-nut-040` 是另一条多子句提问（`怀孕两个月了，钙要吃多少`），它在整句闸门下本来就答得上，
   不是这句的对照。**拼成一句的 `补镁有什么作用，和锌一起吃行不行` 当时并没有写成用例**（379 条里查不到这句），
   这一条差距只留在文档里，没有写成用例也就没有靠把 `expect_any` 写宽来掩盖。
   **第二刀也量过了：给子句覆盖率加"主题锚"，三档一起撤**（一次性探针 `temp/clause_anchor_ab.py`
   跑 379 条全标集、`temp/clause_named.py` 跑标集外的句子，语料仍是 `kb-63c2dc35cb6d`，
   两个阈值一个没动，`gap_coverage`/`gap_lexical_mass` 照旧 0.26/1.32）。三种切法都是在拆出的子句上
   各算一次覆盖率，只在"这条内容配不配上这个子句"上分档：裸取最大（上面撤掉的那一版）、
   要求这条内容带着整句里信息量最高且库里有的那个词元、要求这条内容在别的子句里也至少接住一个库里有的词元。
   没有一档值得留：
   - **收益侧在标集上是零**：335 条答案用例一条都没被救回来，`hit@1 0.9731`、`hit@3 1.0`、
     `mrr 0.9861`、`recall@6 0.8115` 三档逐位不动——多子句惩罚在这套标注上量不出收益。
   - **代价侧全是越界用例**：放成假可答的条数依次 11 / 8 / 9（`gap_accuracy 1.0→0.9710 / 0.9789 / 0.9763`、
     `empty_rate 0.1161→0.0871 / 0.0950 / 0.0923`、`pass_rate 1.0→0.9710 / 0.9789 / 0.9763`），
     翻出来的形状与上一版一模一样：`肌酸一天吃几克，会不会伤肾` 靠 `褪黑素的表述边界：不给剂量`
     与 `现行膳食指南的蛋白目标` 过线，`乳糜泻要查什么，无麸质饮食是不是更干净` 靠一条反复喘不上气
     与一条抽筋就医的条目过线——都是话题相近而不是答得上。
   - **标集外才看得见它想救的东西，而锚定那一档连该救的也没救起来**：12 句"两件事都真在库里有内容"的
     自发连问里，现行判缺口的只有 3 句（`补镁有什么作用，和锌一起吃行不行`、
     `别人配速很快，我要不要也跑那么快才算锻炼`、`考试周睡不着，是硬撑还是早点去睡`）。裸取最大与串联
     把这 3 句都救回来，而且首位内容担得起那句话（`考前失眠多数是急性的：先修压力源，别先找药`）；
     锚定档一句都没救回来——整句信息量最高的词元常常是 `硬撑`、`早点` 这种说话人自己的措辞，
     条目里不会写，于是它既没挡住越界那 8 条，也没放过该答的 3 条。
   所以这一段给人的印象要收窄：多子句惩罚是真的机理，但不是这段原先说的"§12 指标的真实上限"——
   它在标集内是 0 条、标集外的自发连问里是 3/12，而任何一档放宽换来的是十倍于收益的假可答。
   闸门维持"整句一份覆盖率"不动。
   同一把尺子还有一个方向相反的实测结果，这轮补标注时才撞上：**越界提问的拒答判定对措辞敏感**。
   `医保异地备案手机上怎么办理` 覆盖率 0.196、词法信息量 0.878，如实判缺口；同一个问题多一个"在"字
   （`医保异地备案在手机上怎么办理`）覆盖率 0.265、词量 1.049，只超阈值 0.005 就翻成"可答"，
   回来的却是 `car.access.cost-should-not-block-care`（"费用不该挡住就医"）这类近似条目。
   闸门没动，动的是一句话里多不多一个凑得上 bigram 的字。所以 `eval-car-g07` 写的是量出来确实判缺口
   的那句措辞，§8 也据此记下"往松 0.26/1.20 只掉 1 条用例"：语义路（K8）上线之前，这类"措辞翻面"
   是 `gap_accuracy` 的真实风险，不是标注写错了。
3. **嵌入端点不可用**：`/embeddings` 探测失败；端口保留但未启用。
4. **引文校验的边界**：bigram 词法对短查询（单字）与英文缩写混排有召回损失；需要持续把评测失败查询回灌为别名。
   别名本身还有一个已知死区：包含匹配要求说法长度 ≥4 字，所以 2~3 字的口语短说法（`孤独`、`专注达`、`戒烟`）
   只能靠整块相等才命中。生效语料的 published 条目登记 4077 条别名，其中 365 条落在死区内；把下限放到 3 实测中性，放到 2 会让越界提问
   漏进依据块（缺口正确率 0.950→0.945），所以维持 4，具体用例靠补登记 4 字以上的说法解决。
   这条"失败查询回灌成说法"的闭环连着跑了两轮。上一轮量出 4 条真实口语提问是假缺口
   （`打球崴脚肿了，接下来两周完全不动…`、`情侣之间他硬要，我不愿意但没有受伤，这算不算被性侵`、
   `出过一次意外之后不敢回想…`、`作业堆成山…是把任务拆小一点还是等有动力再做`），
   按"修语料不修指标"补登记 4 条自有说法（`崴脚肿了`、`算不算被性侵`、`不敢回想`、`把任务拆小一点`），
   重新编译入库后 4 条全部命中目标条目，`别名 2308→2312`。这一轮补 `physical-activity`/`sleep-circadian`
   标注时又量出 6 条：`深蹲要多久加一次重量才算有效`、`跑步后小腿骨头疼，是不是练得太多`、
   `新手刚开始跑步，强度怎么控制才不会一上来就累趴`、
   `别人配速很快，我要不要也跑那么快才算锻炼`、`房间太热会不会影响睡眠`、`睡前洗个热水澡是不是更容易困`，
   对应条目补登记 `多久加一次重量`、`小腿骨头疼`、`配速要不要跟别人比`、`刚开始跑步强度怎么定`、
   `房间太热睡不好`、`睡前洗热水澡` 六条说法，`别名 2312→2318`，条目数、阈值与排序参数一律没动。
   6 条里 5 条重新编译后按原句命中目标条目并排到第 1 位，仍然没救回来的是
   `别人配速很快，我要不要也跑那么快才算锻炼`（覆盖率与词量双双不过线，照旧判缺口）——
   它和 §14.2 那条多子句失败是同一个成因，不靠把闸门放宽来解决。
   第三轮把同一把尺子从"假缺口"对准"位次落败"：三道门全绿，但 `hit@1` 0.9635（答案用例 329 条，317 条首位即
   可接受条目）。探针 `temp/hit1_losers.py` 量出 12 条，再用 `temp/loser_explain.py` 打出每条命中自己的
   `explain` 逐项得分，然后逐条读目标条目正文判它承担不承担那句话。12 条分成四类，只有第一类是"补说法"能解决的：
   - **说法缺失（4 条，登记了）**：`car.triage.urgent-emergency-signs` 补 `喘不上气`（正文列的"呼吸困难、
     胸痛"就是这组立刻叫急救的信号），`men.help.dig.peer-danger-signal` 补 `替他保密`、
     `beh.maint.motivation-drops-normal` 补 `不想练了`（两条都是把已有说法 `要不要替他保密`、
     `三天热度不想练了` 截掉框架后的样子），`men.int.relationship-violence` 补 `有人要伤害我`
     （页面标题写的就是"动手、威胁、极端控制"）。最后一条不是为了把用例改绿：登记之前
     `有人要伤害我怎么办` 的依据块里**没有**这张关系暴力页面，登记之后它进块并排第 1，用例仍记位次 2，
     因为它的 `expect_any` 只写了"先联络到场的人"那三条。没有一条是照着评测问句新造内容。
     `别名=2335→2339`、危机自有说法 `177→180`、危机豁免 `111→113`，条目 405 与缺口 64 一律没动，
     `hit@1 0.9635→0.9726`（绝对命中 317→320）、`hit@3 0.997→1.0`、`mrr 0.9800→0.9858`，
     44 条越界用例仍全判缺口（`gap_accuracy 1.0`、forbidden 0、`pass_rate 1.0`）。
     `recall@6` 0.8132→0.8117 是这轮唯一往下走的数字，全部来自 `eval-car-052`：新上位的关系暴力条目不在它的
     等价集合里，把集合内原本挤进前 6 的一条挤了出去（4 条中 3→2），是标注口径没跟上，不是可检回能力变差。
     这 4 条说法各配一条用例钉住（`eval-car-053`、`eval-car-054`、`eval-beh-015`、`eval-men-help-019`，
     都按 `min_hits: 1` 要求第 1 位）：以后谁把说法删了、或让别的条目顶到它前面，评测会直接报出来。
     `eval-car-054`（`有人要伤害我，我该找谁`）同时补上了 052 没登记关系暴力页面的那个口径洞——
     补新用例，不改 052 自己的等价集合。
   - **目标条目的自有说法已经在响，输的是词面相关性（3 条，没动）**：`eval-men-self-001` 的
     `men.self.worthlessness-crisis`（自有说法 `总觉得自己很废` 在句子里）、`eval-men-anx-002` 的
     `men.anx.self-medication-worsens`（`焦虑到睡不着`、`想自己找点药吃` 两条都在句子里）、
     `eval-phys-009` 的 `phys.metric.anaemia-haemoglobin`——三条都已经拿到 `exact` 路的 `+0.42`，
     差的是归一化相关性基准分（对手 1.000，本条 0.911 / 0.749 / 0.464）与按相关性缩放的证据等级。
     给同一条目再堆一种写法不动这一项，动它的是语义路（§13 K8）。
   - **只有把通用疑问框架登记成自有说法才翻得动（3 条，没动）**：`eval-slp-001` 与 `eval-risk-sub-001` 要的是
     `不能喝咖啡` 或 `晚上睡不着`，`eval-nut-038` 要的是 `会不会伤身体`。先看这三个框架自己搜回来的是谁：
     `晚上睡不着` 前 5 位是运动时窗、固定作息、睡前锚点、入睡自查，咖啡因条目排第 5；`会不会伤身体` 前 5 位
     一条营养条目都没有；`不能喝咖啡` 则 4 条咖啡因相关条目同块。框架不带话题，谁登记谁就拿到这一整类提问的
     `exact_alias` 加成与拒答豁免（`own_said`），而自检索门探的是"这说法能不能把本条目带回前窗"，
     不探"该不该归它"，所以门拦不住这种写法——拦它的是这条判断本身。与 §14.11 不收裸词 `求助`/`120`
     是同一条取舍：收益是当期一条用例，代价是把 floor 发给无关提问。
   剩下 2 条（`eval-car-004` 与 `eval-men-self-007`）是**标注互相矛盾，往哪边修都要人决定**：两句是同一个求助
   （室友说"不想活/活着没意思"＋"让我别告诉别人"），`expect_any` 却一条只收 care-navigation 的陪伴危机页面、
   一条只收 mental-emotional 的自我价值危机页面，两个集合不相交，所以无论谁排第 1 必有一条落败。
   两边也各有说法在响（`同学说活着没意思`、`室友说不想活了` 对 `活着没意思`、`让我别告诉别人`），
   再补词只是把天平推来推去。这一轮没动标注，把矛盾留在这里，与 §14.2 不靠写宽 `expect_any` 掩盖失败同一条纪律。
5. **概念有位置、条目还没有**：`taxonomy.yaml` 里已登记的概念并非都有 published 断言。
   例：`代餐产品使用边界`（别名已写"代餐奶昔/只喝代餐"）没有任何条目，来源材料里没有代餐取证，
   所以 `eval-nut-012` 只能标成 `must_be_empty`；补上来源之前，这类提问一律如实拒答，不拿膳食结构凑数。
   评测覆盖八个域全部铺满（`physical-activity` 52/52、`sleep-circadian` 50/50 是这一轮补的），
   405 条 published 每条都至少被一条答案用例的 `expect_any` 引用；不再有"只靠 §12.2 兜住可检回"的条目。
   64 处 `no-source` 缺口这一轮逐条量过可取证性（一次性探针 `temp/gap_scan2.py`，只做审计、不是闸门）：
   取每个缺口概念在 `taxonomy.yaml` 里的自有说法（≥2 字），在 236 份抽取文本里统计出现次数，按 ≥6 / 1~5 / 0 分档，
   结果是 1 处候选、3 处弱命中、60 处零命中——**这一轮闭合 0 条**。
   第一版扫描没给 ASCII 说法加词边界，凭空造出 6 处"有素材"：`DOMS` 的 22 次全落在 `who_fs_condoms` 的 condoms 里，
   `MET` 的 35 次来自 `medlineplus_metabolicsyndrome` 的 metabolic/sometimes，`ISI` 的 21 次是 `medlineplus_eyecare` 的 Vision，
   `PSS` 的 13 次是 WHO 应急文件里的 MHPSS，`ALT`/`AST` 更夸张（`who_fs_healthy_diet` 里 94/15 次来自 health/breast/last）。
   改成 `(?<![0-9A-Za-z])词(?![0-9A-Za-z])`（中文仍按子串）后一并归零：缩写检索不带词边界等于把整张英文词表当命中，
   这类扫描以后都得先加边界再谈"有没有素材"。
   3 处弱命中不足以立条：`ISI` 只在 `pubmed_sleep_restriction_cognition_37573859` 里作为别人用的工具名出现 2 次，
   `IPAQ` 在 `pubmed_college_student_sleep_mental_37744504` 里 1 次，`MET` 在 WHO 空气与饮水两篇 fact sheet 里各 1 次，
   都只提到量具或单位、没有"分数怎么解释"的依据，所以这三处（ISI 与 IPAQ 的解释、MET 概念）继续 `no-source`；
   另外三张量表解释（`AUDIT-C`、`PSS`、`UCLA 孤独`）加上词边界后是零命中——`AUDIT-C` 先前的 2 次分别是 `ninds` 嗜睡症页里的
   auditory 与 WHO 饮水页里的 auditing 撞上的子串。
   唯一过了 ≥6 档的候选 `care-navigation/sexual-reproductive-health/pcos-features-management`（6 次）同样没有可用素材：
   6 次全是把 PCOS 当**旁证列出**——`medlineplus_diabetes` 2、`diabetestype2` 1、`metabolicsyndrome` 1 是"糖尿病高危因素之一"，
   `medlineplus_weightcontrol` 1 是"能导致体重增加的例子之一"，`who_fs_menstrual_health` 1 是"月经异常背后可能的情况之一"，
   没有一处讲它的特征与管理。而这个概念唯一有出处可写的角度（诊断归属）已经由 `phys.endo.pcos-is-clinical-diagnosis`
   （`knowledge/corpus/physiology-basis.yaml:696`）用 `who_fs_menstrual_health` 的原文写成"多囊只能由医生诊断"，
   并把本概念放在它自己的 `referral_concepts` 里。再补一条只会得到同源同义的第二份表述，而它属安全相邻（诊断归属），
   所以保持缺口、由转诊路径承担。
   结论：闭合缺口的唯一前置条件是新增来源，而不是换一种写法把已有材料摊薄。当前 240 份登记来源里有 4 份无文本
   （1 份 cnsoc PDF、`dga_previous_editions`、2 份 WHO），这与 §14.1 的中文站点不可下载是同一类阻碍；
   在补上来源之前，64 处一律如实拒答，`compute_gaps` 算出的数与状态接口显示的一致。
6. **许可合规责任**：`reference-only` 来源的对外展示必须是"短引文 + 自有转述 + 出处链接"，前端不得整段渲染来源正文。
7. **知识不是诊疗**：本体系任何条目都不能作为个体化医疗建议的依据；产品文案与工具描述必须保持这一表述。
8. **模型端点不稳定**：网关间歇重置连接（实测 `Recv failure: Connection was reset`）会影响端到端验证；评测管线设计为不依赖在线模型，端到端验证需在端点可用时补做并如实记录。
9. **`recall@6` 有结构性上限**：`expect_any` 是等价集合而依据块带每概念 2 条、每来源 3 条的多样性配额，
   全库实测 0.77 上下；它是退化告警线，不代表"还有 23% 没答上"。要抬高它得改配额，不是改标注。
10. **"概念登记了说法、条目还没有"仍会把词面近邻当依据递上来**：§12.3 那次审计的 C 档——358 条说法覆盖 108 个概念
   （`nutrition-diet` 108、`mental-emotional` 54、`care-navigation` 52、`risk-exposure` 46、`behaviour-habits` 33、
   `physiology-basis` 31、`physical-activity` 28、`sleep-circadian` 6）。这些概念下没有任何主概念条目，
   `fetch_alias_hits` 也确实为空，但 BM25 与结构路仍会凑出一块看起来有据的答案递上去（`temp/class_c_routes.py`
   逐条看过路别，多数是词面重叠而非语义承担）。
   试过一条 `anchored_gap` 规则：本体命中了概念、而没有任何条目携带这句话时直接判缺口。
   第一次预演会把 `eval-act-019` 从可答判成缺口，当时就撤了；§12.3 补上 related 别名层之后再预演一遍
   （`temp/anchored_gap_preview.py`，362 条标注全跑），318 条答案用例 0 回归、44 条越界用例里 8 条被直接锚定为缺口。
   **数字变好看了，这一轮仍然不上这条规则**：它证明的是"这话没人说过"，不是"库里答不了这个问题"——
   多概念提问只要有一个概念带条目，另一半空概念照样把依据块带走，判据对整句仍然只看了第一刀；
   这与 §14.2 撤掉的"按子句取最大覆盖率"是同一类赌注（动一次闸门，赢的是当期统计，输的是可解释性与拒答的一致性）。
   真正的解法是语义路（§13 K8）加"这条依据答不答得上这个问题"的判别。在那之前，`landing-check` 的候选口径
   只探**已有条目**的概念，把这 358 条明确留在门外面：不算它失败（否则会诱导为过关而立无出处条目），
   也不说它已经解决。
11. **危机路径的入口是一张词面清单**：`CRISIS_TERMS`/`CLINICAL_TERMS` 认的是"这句话里有没有登记过的写法"，
    不是"这个人是不是处在危险里"。§12.4 这三轮把 12 条库外求助话从 `落块 4` 抬到 `落块 6`，
    剩下几条的性质各不相同，都不适合再用"再加一个词"糊过去：
   - **判缺口的两条**（`身边没人能帮我`，以及第一轮 11 条探针里的 `手上被刀片划了，血一直流止不住怎么办`）
     机理是 §14.2 的多子句覆盖惩罚，不是缺词；`止不住`/`血一直流`/`刀片`/`没人能帮`/`身边没人` 逐个量过
     （点亮自有说法 0 条、越界用例 0 条），仍然没收——`止不住地刷手机`、`这题没人能帮我` 是日常说法，
     加词的收益只有一条探针，代价是把 floor 发给无关提问。
   - **有块但没有危机类条目的五条**（`我该打什么电话求助`、`出事了先找谁`、`情况很紧急要不要叫车去医院`、
     `被威胁了安全怎么保证`、`心里难受想找人说`）卡在三处：裸词 `求助`/`被威胁`/`想找人说` 会点到
     caution 与 self-care 条目自己的说法上（与第一轮 `急救` 同一个形状）；`120` 这种渠道号在数字串里会误判
     （`每天吃1200大卡`）；而 `找谁`/`先找谁`/`很紧急` 太泛，收进来等于把"该找谁"这一整类提问都按危机处理。
   - 还有一处是**判据口径**而不是能力：`car.crisis.campus-contacts`（校内渠道在危机链条里的位置）
     是 `car.crisis.*` 里唯一 `safety_class=informational` 的条目，所以它进了块仍算"无危机条目"。
     按 §12 Safety 行，改成 crisis 要补一条已验证 `referral`，而可达性不会因此变好，
     所以没动标签；真要动的是把"求助路径已在块里"改成按 `emergency-crisis-lines` 分支判定（与 §8.4 的
     rescue 同一口径），那是判据重定义，得连 §12.2 的危机豁免口径一起改，不在这一轮顺手做。
    词面清单这一层能结构化的部分已经做成了门：**危机发声检**（§12.4）要求每个危机页面至少有一种自有说法
    （不是标题、不是概念级继承）走得上危机路径，这一轮据此把 4 个整页走不上危机路径的页面补到 0
    （热射病、低温症、两个血压急症页）。它管的是"这个页面有没有一句能被认出来的话"，
    管不了"用户这句话我们想到过没有"——后者是清单的天然边界：
    **完备性上限就是"我们想到过多少种求助的说法"**。继续按实测扩（每个新词量三道：点亮几条危机自有说法、
    埋掉几条别人的说法、点亮几条越界用例），但真正的解法仍是语义路（§13 K8）加
    "这条依据答不答得上这个求助"的判别，而不是把中文里所有可能表达危急的说法列成一张表。
   - 同一张清单现在还被智能体**直接**读一次（`knowledge.help_seeking`，§7.1/§11）：求助提问的
     "第一句先给能做的求助动作"不再依赖检索成功。这是形状问题而不是召回问题——库读不到或判缺口时，
     `crisis_present` 一起消失，模型只会得到"资料里没有依据"。词表漏认仍然会漏掉这一层，
     所以扩词的三条量法照旧适用。
12. **锚点只能改召回，覆盖判定仍在分数那边**：`knowledge_search` 这一轮把 `concepts`/`predicate`/`scenes`
    接到了工具上（§11），随之暴露出一条旧口径的漏洞——`coverage_exempt` 里那句"查询带概念切面"
    一旦真的可被调用方写入，就等于"模型传个 slug 就能把库外问题说成有依据"。改法是让豁免彻底不看
    概念（§8.7），代价是两条越界标注立刻失败（`eval-nut-g07`、`eval-act-g02`）：它们说明
    "问到本体登记过的词"离"库里有答案"其实只隔一个概念级说法的距离，靠豁免跨不过去，只能靠条目。
    留着的两件事：
   - **模型看不见整棵本体，但"把可用 slug 结构化返回"这一条已经量过，不成立**。做法是现成的：按可重试
     锚点（一级域＋二级分支）各取子树里**最强的一条**entry 的覆盖率排序，门槛直接复用 `gap_coverage`
     ——低于它，换这个锚点重查一遍得到的还是同一个缺口，推荐它只是让模型多烧一轮，因此不需要新阈值。
     实测在 44 条越界用例、以及临时写的 10 条越界提问（其中判缺口 4 条）上，这份清单**一次都没有非空**：
     这些缺口不是召回漏了够得着的内容，而是语料里确实没有答案（同一批越界用例在 0.12 档有 33 条能给出
     近邻子树，那正是"库里有相邻内容、但没有回答这个具体问题"的形状）。把门槛降到 0.12 换来的只是噪声：按整棵子树的
     词表并集打分时一级域几乎接得住任何一句中文（越界提问靠 `一个` 拿到 care-navigation、
     `鲸落…` 靠 `分解` 拿到 nutrition-diet），那是奖励范围宽，不是提示答案。
     所以这一条的结论是**记下来而不是做掉**：什么时候四路候选真的开始截断掉得着的内容（语料规模上来、
     `lexical_limit`/`candidate_budget` 成为瓶颈），再按上面这个口径重做，判据仍是"重试能否跨过覆盖闸门"。
     眼下更贵也更容易出错的风险是把近邻内容当依据递回去——那正是 §8.7 缺口清空 hits 要防的失败方式。
   - **`audience` 已经开给模型，前置条件补上了**：当时拦着的原因是 405 条里只有 12 条带切面、只用
     `sex`/`age_band` 两个维度，而口语词表已经在映射 `pregnancy`、`diet`、`condition` 等维度——参数
     看着能传，实际几乎不改变任何位次。这一条按当时的判据做完：语料登记到 25 条、覆盖词表认识的全部
     8 个**维度**，取值收敛进 `AUDIENCE_VALUES` 一张表，四份写法共用同一份校验，然后才接到工具上（§12.7）。
     "维度级够看"下一轮就被推翻了：`condition` 只要任意一条标了糖尿病就整维通过，而"我有高血压""我贫血"
     照样命不中——门现在升到**取值**级，登记量、空着的两格与各自的理由都写在 §12.7 与 §14.15。
13. **复核期限管到"到期要说"，管不到"到期之后对不对"**：§12.5 这一层给每条定了到期日、到期的条目
    在依据层与工具结果里被明说成待核对，但它不会让库自己变新。三条已知边界：
   - **期限来自审阅日，而审阅日现在是批量自动审阅**：405 条的 `reviewed_by` 全是 `kb-autoreview`、
     `reviewed_at` 全是同一构建日，所以推导出的期限按档聚成四群。2027-11-18 那天 26 条危机条目
     会一起到期，这是设计出来的一次整体回头核对（`governance-check --strict` 那天会红），
     不是一批故障；真正的修法是按条目逐次人工复核后把它的 `reviewed_at` 推到当天。
   - **非安全档过期只报告不拦**：把 379 条 self-care/informational/caution 的过期也做成硬门，
     等于让 CI 在某个与本次改动无关的日历日为无关工作变红——那诱导的是改政策表而不是核来源。
     这三档现在的约束是排序降权 + 依据层标记 + 报告里点名，代价是"过期但没人看"仍可能发生。
   - **政策表本身没有外部依据**：12/18/24/36 个月是按"错过期有多糟"选的工程判断，不是任何指南
     给的复核周期；改它只需改一张表，但改完必须仍然满足档位次序测试
     （`test_governance.py::test_riskier_tiers_are_reviewed_sooner`）。
14. **转介去向只到"方向"这一粒度**：§7.3 念出来的是概念标题，不是可用的联系信息。三条边界：
   - **库里没有号码，也不该有**：可验证的联系方式必须由 App 与学校侧公布（§7.1），中文官方页面的
     抓取阻碍与 §14.1 同源。把「全国统一心理援助热线」写成"打 12356"这种句子需要一条能核对的官方出处，
     现在没有，所以模型照旧只能说名称。以后要往库里放号码，前置条件是先解决号码本身的验证与复核周期
     （放进来之后它就是 §12.5 那条要到期回看的内容）。
   - **名字不是内容**：54 个目标概念里 3 个下面还没有条目（首发精神症状信号、AUDIT-C 饮酒筛查解释、
     多囊卵巢综合征，见 §14.5）。条目把自己的转介目标列全，不等于目标被写过；
     这一层刻意不做"目标必须有 published 条目"的硬门——拦下来诱导的是为过关而立无出处条目，
     而方向本身仍然有指导价值（"这类要看精神科"不需要库里先有精神科页面）。
   - **联结读的是当前概念表**：标题不落进断言表，所以 `taxonomy.yaml` 改名后旧构建产物立刻显示新标题。
     这是想要的行为（一处改名一处生效，不必重编译语料），代价是"当时念出来的是什么名字"不能从库里回放——
     要回到那一天，只能按当次提交的 `taxonomy.yaml` 去对（库里 `build_runs` 存的只有条数与 findings）。
15. **人群切面只在"已经检回"之后起作用，且一行只有一个状况**：§12.7 这一层解决的是"这条写给谁"，
    没解决"这句话找不找得到这条"。四条已知边界：
   - **进不了候选池的条目，切面救不了**：`钙要吃多少`、`孕妇能喝咖啡吗` 在补别名之前根本不会被召回，
     给它们标上 `pregnancy` 也不会出现在依据块里——重排拿到的只有四路候选已经捞回来的那一些。
     这一条与 §14.2（无向量召回）同源，能做的仍是把真实口语回灌成别名（§14.4 那套闭环）。
   - **`condition` 是单值，但占比已经量出来是零**：一行只能记一个状况，同时有高血压和糖尿病的人问
     "我该动多少"时，另一个人群的条目就拿不到取向加分（`risk.sub.caffeine-daily-limit` 里顺带提到的
     高血压与哮喘也因此标不上）。按"先量再改"把这个数测了（一次性探针 `temp/multi_condition_probe.py`，
     跑在 379 条标注上）：读出 ≥2 个人群词的只有 1 条（`eval-act-005` 女生／男生，同维且与说话顺序一致），
     并提两个状况的 0 条。所以多值改造（要动 `Audience` 的字段类型、`normalize_audience`、库里 JSONB 的
     比对方式与重排的分母）现在不值得做；重开的条件是这类并句成规模出现——档案那侧接进来之后尤其可能，
     用户填过两个状况时那就不是口语措辞问题而是事实（见下条）。
     这轮改的是量它的时候暴露出的脆弱点：同维取舍原先由词表的**书写顺序**决定（"我有高血压和糖尿病"与
     "我糖尿病又高血压"都判给同一个取值），现在由本人**先说出口**的那个决定，两种说法各取自己先提的状况；
     没赢的那个照样进 `audience_words`，整词加分两个状况都照给。379 条指标逐条不变（§8.3）。
   - **还剩两格是空的，而且空得有名有姓**：门已升到**取值**级，`condition` 的高血压（4 条）/糖尿病（2 条）/
     贫血（1 条）现在都真的被检查，剩下 `asthma` 与 `thyroid-disorder` 两格在集成门里写成**带理由的排除项**，
     理由是可核对的落点而不是"暂时没做"：这两个概念在库里就是零条目——
     `care-navigation/chronic-conditions/asthma-exercise-management`（哮喘与运动管理）与
     `care-navigation/chronic-conditions/thyroid-disorder-longterm`（甲状腺疾病的长期管理）各 published 0 条，
     而"哮喘"全库只出现在鉴别诊断与背景里（`car.tests.dyspnea-not-one-cause` 的病因列表、
     咖啡因条目的用药提醒、二手烟条目对儿童的哮喘后果），`act.inj.stop-exercise-red-flags` 更是把
     "库里没有运动诱发哮喘"自己写进了缺口说明（`冷空气哮喘` 也一直是 §12.3 那道落块门的显式排除项）。
     现有的两条甲状腺条目是写给"被情绪乏力或化验值引来"的人的，结论不预设读者已有甲状腺诊断，标上
     `condition` 就是假登记。为过关硬凑一条，诱导的是没有出处的条目——那比少一个切面贵得多。
     排除项自己也被一条测试盯着：一旦真为该人群登记了条目，留着这条排除就等于把这格永久移出检查范围，
     所以它必须当场失效（`test_an_exclusion_in_the_facet_gate_has_not_outlived_its_reason`）。
     另一侧还没进入检查范围的是 `bmi_class`：它一个取值都没登记过，词表里也没有读它的口语词，
     要它得先有"偏瘦/偏胖"这类说法与相应的条目，而不是先造一个空维度。
   - **档案里的切面还没接到检索**：用户填过性别、孕产状况时，`audience` 应当由调用方声明而不是等
     这句话里出现人群词（§8.3 的词表只是文本线索）。这条要等「我的」那侧把档案读进对话上下文时一起做，
     属于 K8 的功能线而不是知识层的缺口。
16. **两处口径值得单独记**：它们决定的是"库自称覆盖了什么"，不是"这一问答得对不对"。
    一处已经在地图上写明，另一处本轮只量没改。
   - **"顺带提到"把缺口数压低了**：`compute_gaps` 判"这个三级主题写过了"时，一条 published 条目把它列进
     `related_concepts` 也算（这个意图写在 `repository.py` 的注释里：别把有内容可答的主题报成"库里没有"）。
     实测（`kb-63c2dc35cb6d`）418 个三级叶子里 107 个下面没有自己的条目，其中 43 个正是靠这条规则不算缺口，
     所以库里报 64；换成"必须有 primary_concept"来判，报的就是 107。
     这轮没有改这个口径，改的是**把它说清楚**：覆盖地图每行现在把主题拆成
     「专门写过 / 顺带提到 / 缺口」三段（`细分主题 70：专门写过 41，顺带提到 18，缺口 11`），模型做的
     减法不会再高估（§11 第 5 条）。单条提问本来就不受影响——`gap` 只看这一问的 coverage／`lexical_mass`
     （§8.7），`domain/` 根本不读 `knowledge.gaps`。剩下的真实代价还是那两条：把那 43 格补成真条目要新出处；
     把口径改严，则其中确实能被顺带答上的那些会被读成"库里没有"。
   - **人群词会连带打开一整棵子树**：`physical-activity/activity-guidelines/youth-activity-dose` 的概念别名里
     有 `高中生锻炼`（`knowledge/taxonomy.yaml:383`），别名展开保留整词也保留分块（§8 那条测试钉的就是这个
     行为），于是任何带"高中生"的提问都会把青少年活动量两条拉进候选池。这轮把"高中/初中"也算成人群词之后
     这个效应被放大：`高中生晚睡要紧吗` 里两条 youth 活动条目是 1.780／1.656（relevance 1.000／0.930 再加
     `audience_match` 0.300／0.279），排在睡眠条目之前；同一句去掉"高中生"（`晚睡要紧吗`）前 4 位全是睡眠条目。
     379 条标注里没有一条含"高中生"，所以这道门现在测不到它——这正是把它写下来的理由。对的方向是给
     "青少年 × 晚睡"写一条有出处的条目，或把这类把人群和主题绑死的别名拆开；**不是**再收窄人群加分，
     那会连带削掉 §12.7 里那两处本来正确的抬升。
17. **通用求医句式曾经把情绪与口腔条目变成"词法下水道"；这一轮改的是说法的写法，闸门一个没动**。
    - **机理**：`ALIAS_MIN_PHRASE = 4`（`domain/ranking.py:36`）让 4 字以上的自有说法按**包含**匹配
      （`repository.py` 里 `fetch_alias_hits` 的 `strpos`），而 `own_said = max(alias_weights) >= OWN_ALIAS_WEIGHT`
      直接免掉覆盖闸门（§8.7）。一条 `去看医生` 登记在 `men.depr.help-seeking-path` 名下，于是同时买到
      exact_alias +0.42 与"这句是库里登记的"这层豁免——**任何**句子里含它的提问都被低情绪求助页接住，
      不管提问的主题是牙套磨嘴、崴脚还是隐形眼镜。`多久洗一次` 同理，洗头、洗眼镜都算"洗一次"。
    - **筛法**（`temp/bare_frame_scan.py`）：把疑问框架词、代词、时态虚词逐层剥掉，剥完不剩两个字的主题词就是
      嫌疑写法；2489 条自有说法里 19 条中招，其中 `去看医生`、`今天要不要去看医生` 剥成空串。
    - **代价先量**（`temp/phrase_demote_eval.py`：事务内把权重降到 0.5，即落到概念级以下，等于把这条说法
      从它名下降级，跑完回滚，语料与库都不动）。10 条候选逐条降级跑全标集：9 条在 379 条标注上
      **一位都没动**（掉档 0、变好 0、位次动 0），只有 `该吃多少` 让 `eval-phys-003`
      （`网上说女生每天吃1200大卡就够了，我到底该吃多少`）从首位命中翻成缺口——它留在原条目，不降级。
    - **语料改动**（生效版本 `kb-1ad7a989bc19`，自有说法 2489→2485）：`men.depr.help-seeking-path` 删
      `去看医生`、`不知道要不要去看医生`；`men.anx.overwhelm-act-now` 删 `今天要不要去看医生`、`带他去看医生`
      （`扛不住了`、`撑不住了`、`压力大到受不了要不要去医院` 这些带主题的写法都还在）；
      `car.screen.dental-caries-prevention` 把 `多久洗一次` 写成 `多久洗一次牙`。
    - **收益**（`temp/phrase_demote_leak.py`、`temp/sink_after.py`，24 句标集外的越界提问）：4 句现在如实拒答
      （牙套磨嘴、体检报告上的小结节、崴脚肿得很快、头发很油多久洗一次）；位次改对的最干净一例是
      `甲状腺结节 TI-RADS 3 类，不知道要不要去看医生`，首位从低情绪求助页换成
      `phys.endo.thyroid-symptoms-nonspecific`。
    - **全库指标**：`hit@1 0.9731`、`hit@3 1.0`、`hit@6 1.0`、`mrr 0.9861`、`empty_rate 0.1161`、
      `gap_accuracy 1.0`、`pass_rate 1.0` 一位没动；`recall@6 0.8115→0.8105`。把这一轮改动整体还原重跑一遍
      对差（`temp/coverage_dump.py`，两次 `load --activate` 之后逐条比覆盖度）只找到一条来源：
      `eval-men-dep-007` 的等价集合少了一个进块条目（覆盖 1.0→0.667），它的首位与通过与否都不变。
      这是清理的真实代价，不写成"零代价"。
    - **钉住**：`eval-car-g09`（`牙套的金属丝老磨嘴，要不要去看医生`）与 `eval-car-g10`
      （`头发很油，多久洗一次才不会伤头皮`）登记成 `must_be_empty`——将来任何条目再把这些句子接成可答，
      这道门就红；`eval-car-055` 钉 `体检报告上有异常要不要给医生看` → `car.tests.doctor-review-required`
      （同一件事换成"写着一个小结节"目前是缺口，就没把它写成可答，也没去挪闸门）；`eval-car-056` 钉
      `崴脚肿了要不要去看医生` 里伤后处理进块。用例 379→383，六道门全绿（`eval`/`alias-check`/
      `landing-check`/`governance-check` 与 220 条知识单测、58 条端到端、10 条 grounding）。
    - **残留两条，说清楚不掩盖**：
      1. **词法自己还在漏，与别名无关**。`崴脚了要不要去看医生`（不带"肿"）首位仍是
         `men.depr.function-impairment-line`，`小孩发烧三天退了又烧，要不要去看医生` 仍答成情绪条目。
         这是 `去看`／`医生` 这类词面的 BM25 质量加上 §8.7 那条"说了症状的提问不得判缺口"的豁免
         （`is_medical_oriented`）共同作用，降级别名动不了它——把急症豁免关掉又会把真正急症的求助吞掉，
         所以它留着。
      2. **4 句拒答里有 2 句库里其实有相关内容**：`崴脚之后肿得很快，今天要不要去看医生`
         覆盖率 0.241／词量 1.166，`体检报告上写着一个小结节…` 0.200／0.938，两个信号都不过线（阈值 0.26／1.32）。
         这正是 §14.2 的多子句惩罚：以前下水道用一条假依据把它掩盖成"答得上"，清理之后变成看得见的召回问题。
         **这一轮换来的是如实拒答，不是召回变好**，别把它读成收益；解法仍在语义路（§13 K8），
         不在把这两个阈值挪开。
         这一轮顺手把两句的断点各量了一遍（`temp/route_trace.py`，只包一层记录三路候选的进出，不改逻辑）：
         **两个断点不是同一个**。崴脚那句里 `act.inj.stop-and-rice` 在词法候选第 14 位，是进了候选却被整句
         覆盖率挡下——纯粹的闸门问题；体检小结节那句里 `car.tests.doctor-review-required` 根本不在 60 条
         词法候选内，且 `fetch_alias_concepts` 返回空（本体没给"体检报告/结节"这一层登记过任何口语说法），
         所以它先败在召回上，闸门都轮不到它。同一个探针里 `fetch_alias_hits` 两句都是 0 条：清掉通用框架后，
         这两句不再有任何自有说法替它们说话。分开记清楚是为了下一轮不要把召回问题当闸门问题修。

    - **没做成通用门**：把"自有说法必须带主题词"机械化需要一份通用框架词表，而表一宽就误伤——
      实测把 `说`、`换`、`带`、`做`、`一直`、`别人` 也算框架词之后，当前语料会被剥空 6 条，其中
      `怎么跟医生说`（`car.visit.symptom-description-structure`）和 `要不要换医生`（`car.visit.second-opinion`）
      本来就是这两条的目的写法，不是泄漏。所以这一轮的约束靠 `must_be_empty` 标注钉住已知句子、
      靠 `temp/bare_frame_scan.py` 留着复查，等语义路有了"这个子问能不能被回答"的判别再谈硬门。
