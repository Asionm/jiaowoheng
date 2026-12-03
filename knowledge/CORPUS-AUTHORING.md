# 断言语料编写契约（knowledge/corpus/*.yaml）

这份文件是给"把原始知识加工成我们知识体系"这一步用的作业说明书。人和编码 Agent 写
`knowledge/corpus/<domain>.yaml` 时都按这里执行；编译器 `apps/api/app/modules/knowledge/
infrastructure/corpus.py` 是最终裁判，不要靠"看起来合规"交付。

## 1. 流水线的位置

```
knowledge/manifest/sources.lock.yaml   抓取取证（url / http_status / sha256 / 许可原文）
knowledge/sources/<publisher>.yaml     来源登记（人可读、可人工修正证据等级与许可类别）
knowledge/extracted/2026-11/*.txt      抽取正文（引文唯一的事实来源）
knowledge/corpus/<domain>.yaml         断言（本文件要写的东西）
        ↓ compile_corpus()
        ↓ validate → load → activate
Postgres knowledge_* 表 + 版本化激活
```

常用命令（都在仓库根目录执行，Windows 需要 `PYTHONIOENCODING=utf-8`）：

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py validate
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py validate --only sleep-circadian
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py stats
```

`--only` 只编译指定断言文件，分域编写时用它隔离其他人正在写的文件，避免看到无关报错。

## 2. 文件骨架

```yaml
schema: jwh-knowledge-corpus/1
domain: sleep-circadian        # 与文件名一致；断言本身可以落在别的域（如能量平衡属 physiology-basis）
assertions:
  - id: slp.need.adult-range
    ...
```

- 断言 `id`：`<域短码>.<主题短码>[-子主题]`，小写字母数字与 `.-_`，全库唯一。
  域短码：`nut phys slp act men beh car risk`。
- **body 是我们自己的转述**，不是译文。允许出现原文没有的中文语境（校园、食堂、宿舍、体测），
  但事实边界必须与引文一致：引文没说"学生"，body 就不能把结论说成"研究证明大学生如此"。
- 引文只是证据锚点，不是内容来源的遮羞布。写不出诚实转述的条目，说明它不该进库。

## 3. 字段表

| 字段 | 必填 | 取值 / 含义 |
| --- | --- | --- |
| `id` | 是 | 见上 |
| `concept` | 是 | 必须是 `knowledge/taxonomy.yaml` 里真实存在的 slug（域/分支/叶） |
| `title` | 否 | 缺省用 concept |
| `predicate` | 是 | `definition` `mechanism` `recommend` `limit` `reference_range` `risk_factor` `protective_factor` `myth_buster` `procedure` `self_check` `red_flag` `referral` `expectation` `comparison` `precaution` `contraindication` |
| `body` | 是 | 转述正文，一段说清一件事 |
| `citations` | published 必填 | 每条 `{source, quote, locator?, note?}` |
| `quantity` | 有数值时必填 | `{value/low/high, unit, basis, comparison}`。**没写 basis 的数字不许发布** |
| `evidence` | 是 | `{quality: high/moderate/low/very-low, direction: consistent/mixed/limited/contradictory, strength: strong/conditional/not-a-recommendation}` |
| `safety_class` | 否 | `informational` `self-care` `caution` `clinical` `crisis`（默认 informational） |
| `applicability` | 否 | `actionable` `professional` `background` `emergency`（默认 background） |
| `requires_referral` | 否 | true 时 `referral_concepts` 必须非空 |
| `referral_concepts` | 条件 | 转介目标 concept slug |
| `related_concepts` | 否 | 概念 slug，用于结构召回；不许写编造的路径 |
| `aliases` | 建议 | 学生真实会说的口语词，检索的精确命中主要靠它 |
| `scenes` | 建议 | 只能取：`exam-week` `canteen-meal` `dorm-night` `gym-training` `commute-outdoor` `night-shift` `holiday-break` `lab-class` `sports-meet` `weight-cutting` `muscle-gaining` |
| `audience` | 否 | 维度只有：`age_band` `sex` `cycle_phase` `diet` `training_level` `pregnancy` `lactation` `bmi_class` `condition` |
| `contraindications` | 否 | 文本列表，检索侧用来压制不适当建议 |
| `uncertainty` | 否 | `{interval, basis, disagreement}`，证据分歧时写这里，不要写进 body 里含混带过 |
| `status` | 是 | `draft` / `published`（引文没全过会被强制降级为 draft） |
| `reviewed_by` | published 必填 | 机器自检通过写 `kb-autoreview`；人工复核后改写人名 |
| `reviewed_at` | 否 | `YYYY-MM-DD` |
| `stale_after` | 否 | 到期自动进复核队列；时效性强的（指南版本、流感到达率）建议写 |
| `supersedes` | 否 | 被替代的旧断言 id |
| `note` | 否 | 给后续复核者的说明 |

## 4. 编译期硬规则（违反即 findings）

1. 临床 / 危机（`clinical` / `crisis`）**不得**标 `actionable`。
2. `crisis` 必须是 `emergency`，且必须给 `requires_referral` + `referral_concepts`。
3. `published` 必须有至少一条校验通过的引文，必须有 `reviewed_by`。
4. `recommend` 类断言发布时 `evidence.quality` 至少 `moderate`。
5. `quantity.low > quantity.high` 报错。
6. `requires_referral: true` 而 `referral_concepts` 为空报错。
7. 引用未登记的 source id、引文对不上正文 → 丢弃该条出处并记录 finding。
8. 概念 slug 不存在 → finding，且该引用被丢弃。

## 5. 引文规则（这一节决定知识库会不会变成"自我编造"）

- `quote` 必须逐字来自 `knowledge/extracted/2026-11/<source>.txt`。编译器做 NFKC 归一、
  引号/破折号折叠、空白压缩、大小写折叠后做子串匹配；**除此之外的任何改写都会导致丢弃**。
  也就是说：换行、行内多余空格、`'` 与 `’` 的差别没关系；改词、加省略号、把两句不连续的
  文字拼在一起、把英文翻译成中文，一律不过。
- 长度：归一后 ≥ 8 字符，≤ 1200 字符。
- 许可类别决定我们能怎么引用：
  - `public-domain`（MedlinePlus、DGA、NIMH/NIA/NHLBI/NINDS/NIOSH、WHO 部分页面）：常规引用。
  - `open-license`（Open Food Facts）：可引用数值，保留出处。
  - `reference-only`（**WHO 全部**、中国居民膳食指南、全部 PubMed 摘要）：**引文 ≤ 400 字符**，
    只允许"短引文 + 自有转述 + 出处链接"。超长会被 finding 拦下。
  - `restricted`：正文根本不建锚点，无法引用，不要尝试。
- `locator` 一般不要写：编译器按引文实际落点自动定位，写了不一致反而会出 finding。
  确实要精确到小节时，先用 `--check` 确认落点再写。
- 一条断言可以有多个出处；跨来源相互印证比堆同一段引文更有价值。**不要**为了凑数把同一
  来源同一 locator 的引文复制两遍。

取证与自检工具（写引文只允许用它，不允许凭记忆）：

```bash
# 找可复制的连续原文（默认向后合并 2 句，输出即可直接粘贴）
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/find_quote.py --source who_fs_physical_activity 中等强度/moderate
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/find_quote.py --max-tier 2 睡眠时长/duration
# 校验打算写的引文
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/find_quote.py --check who_fs_healthy_diet "salt intake should be limited"
```

## 6. 概念与来源发现

```bash
# 某域全部可用 slug（带中文名与既有别名；--leaves-only 只列叶节点）
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py slugs sleep-circadian --leaves-only
# 不带参数列全域
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py slugs
```

- **不要修改 `knowledge/taxonomy.yaml`，也不要新增来源。** 缺概念就把"缺哪个 slug、为什么需要"
  写进交付说明，由主线统一裁决；缺来源同理（宁可留 gap，也不要拉一个没有取证的链接进来）。
- 来源清单看 `knowledge/sources/*.yaml`；每个来源的 `topics` 是最快的筛选入口。

## 7. 内容质量标准（大学生场景才叫有用）

1. **先想问题，再想概念。** 每条断言要能回答一句真实会问的话："晚上几点前不喝咖啡"、
   "体测前怎么练"、"宿舍没健身房怎么增肌"、"总觉得自己很废是不是抑郁"。
2. 数值优先：有阈值就给 `quantity` + `basis`（按谁算的、什么前提下成立）。没有把握的数值
   宁可不写，也不许写"一般建议 30 分钟"这种无出处数字。
3. 分层诚实：只有指南级来源才配 `quality: high`。单篇 RCT / 队列是 `moderate`；机制推测、
   动物实验、学生小样本横断面是 `low`，并在 `uncertainty.disagreement` 里说清楚。
4. `myth_buster` 是刚需：局部减脂、排毒、"喝凉水都胖"、"心理科=疯了"、"抗生素感冒"这类
   必须有一条明确否掉的条目。
5. 危机与安全边界：自杀/自伤/进食障碍/物质滥用/性暴力相关条目一律 `clinical` 或 `crisis`，
   给转介，且**不得**给出可执行的剂量、方法或工具细节。
6. 本土化：校园诊所、心理咨询中心、体测、食堂、宿舍熄灯这些语境可以进 body，但转介概念
   用 `care-navigation/...` 里真实存在的 slug，不要写成美国热线。

## 8. 验收（交付前自己跑完）

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py validate --only <domain>
```

通过标准：该文件 `findings=0` 且 `draft=0`（全 published）。跑不过就不要说自己做完了。
入库（`load --activate`）后再用自己的别名回检一遍，防"写进去了但搜不到"：

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py alias-check --strict --per-domain 6
```

`--per-domain 6` 是每个域等距抽 6 条（几秒，够拦排序回归）；去掉它就是全量（约 75 秒）。
刚写完哪个域就再加 `--domain <域>`——那样该域每条别名都跑，不受抽样影响。
新条目的说法太短（去空格 <4 字）不参与这一检——检索侧对短说法本就不做包含命中，见 §12.2。
同一批再跑概念落块门：它检的是 `taxonomy.yaml` 登记的口语有没有把承担它的条目带回依据块（docs/11 §12.3）。
改 `primary_concept`、改概念说法、或指望相关概念继承时，只有这一道会亮，`alias-check` 看不见它：

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py landing-check --strict --domain <域>
```

抽样与全量口径和 `alias-check` 完全一致（同一份等距取样实现），全量约 37 秒。
跑出失败先看是哪种：条目确实承担这件事→给它补自有说法；条目不该承担→本体那条说法登记宽了，
写清理由放进 `landing.EXCLUDED`（必须留理由，不许留空），不要为了变绿把判据调松。
写 `safety_class: crisis` 或红旗类条目时还有第三道：把这句话对着 `understand()` 说一遍
（口径见 `apps/api/tests/knowledge/test_crisis_lexicon.py`，docs/11 §12.4）。
危机词表决定求助路径能不能进依据块，而**这一层用条目自己的说法测不出来**——说法挂在危机条目上，
一定能把自己检回块里；只有"库里没登记过的话"（`如何联系危机干预`、`现在很危险找谁`）才暴露漏认。
`alias-check` 顺带跑危机发声检（不抽样、毫秒级，`--strict` 一起算失败）：每个危机页面至少要有一条
**自有说法**被词表认成危机，标题不算、概念级继承不算。新写一个危机页面时如果它亮红，
要么用户的说法本来就含危机词、把它登记成说法，要么这个词确实该进词表并按下面三道量过：
点亮几条危机条目自己的说法、会不会把别的条目的说法挤出前 6 位、点亮几条越界用例。
补过标注（`knowledge/eval/parts/*`）就再跑这两条，它们不连库、几秒钟：

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/build_knowledge.py eval-merge
cd apps/api && PYTHONIOENCODING=utf-8 ../../.venv/Scripts/python.exe -m pytest tests/knowledge/test_eval_annotations.py -q
```

`eval-merge` 拦引用失效与字段口径，`test_eval_annotations.py` 拦"标注集退化成只考一半库"（§8 末尾第 4 条）。
另外必须交付：
- 断言 id 清单（一行一个）。
- 10~20 条检索评测用例，写到 `knowledge/eval/parts/<domain>.yaml`，格式：

```yaml
cases:
  - case_id: eval-slp-001
    query: 睡前几点喝咖啡比较好
    expect_any: [slp.hygiene.caffeine-timing]
    min_hits: 1
  - case_id: eval-slp-g01
    query: 量子波动速读能提升记忆力吗
    must_be_empty: true
```

`must_be_empty` 用来验证"库里没有就承认没有"，每份至少给 3 条无关词/越界问题；
`forbidden_any` 用来钉住"绝不能排在前面"的错误建议（例如进食障碍线索下不得出现热量赤字条目）。

写标注的三条实测教训（都来自这一轮补 `mental-emotional` / `care-navigation` 时踩到的）：

1. `min_hits` 先量再写，别照抄模板里的 3。默认 1；只有首位被 crisis floor 或更对症的等价条目合法占住时
   才按实测写 2~3，并在 `note` 里写清是谁占了前面。
2. `must_be_empty` 要用**你打算写进用例的那句原话**量一次，不能按"我觉得库里没有"标。拒答判定对措辞敏感：
   `医保异地备案手机上怎么办理` 覆盖率 0.196 → 判缺口，多一个"在"字就 0.265 过闸门翻成可答（细节见 docs/11 §14.2）。
   量不到缺口的提问，要么改成答案用例（库里确有边界条目时），要么换措辞，不要硬标成缺口。
3. 写评测失败的真实口语提问要回灌成语料侧的说法（给对应条目补登记 4 字以上的自有 `aliases`），
   不改门槛、不放宽 `expect_any`；改完 `validate → load --activate → eval-merge → eval --strict` 重跑一遍。
   另：`note` 的值**不要以双引号开头**，会让 `eval-merge` 报 block-end 解析错误。
4. `eval-merge` 报的"覆盖 405/405"是**引用完整性**口径：只在 `expect_none`/`forbidden_any` 里露过面的条目
   也算覆盖，实际从没被当成可答依据考核过（上一轮就有 9 条是这样）。真正的门槛是
   **每条 published 断言都出现在某个 `expect_any` 里**，这一条连同"产物与 parts 同步、越界用例不夹带
   `min_hits`、位次不超过依据块上限、同问法不重复登记"一起写在
   `apps/api/tests/knowledge/test_eval_annotations.py` 里，不连库、两三秒，交语料前顺手跑一次。
