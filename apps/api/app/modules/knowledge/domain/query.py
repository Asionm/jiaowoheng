"""查询理解：把一句话映射成本体里的维度。

不用模型也不用手写正则堆砌：这里只维护"中文口语 → 本体维度"的有限映射，
命中的维度参与重排（意图、场景、人群）与安全判定（危机词）。规则可读、
可测、可逐条追溯到设计文档 §8.3。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from app.modules.knowledge.domain.models import Audience, Predicate

# 危机与安全就医信号：命中即要求检索结果里必须出现求助路径。
CRISIS_TERMS = (
    "自杀",
    "想死",
    "不想活",
    "活着没意思",
    "想消失",
    "不如死了",
    "活不下去",
    "结束生命",
    "轻生",
    "割腕",
    # 写法变体：语料写"割腕/止不住血"，用户写"割手腕/血流不止"，子串匹配就差一个字。
    # 危机词漏一个词的代价是把求助提问拒答，所以这一层按实测补，不按"词够不够整齐"补。
    "割手腕",
    "血流不止",
    "出血不止",
    "自残",
    "伤害自己",
    "吞药",
    "过量吃药",
    "昏迷",
    "抽搐",
    "叫不醒",
    # 同一个事实的两种写法：语料一侧写"中暑叫不醒"，另一侧写"热到意识混乱叫不应"。
    # 只登记前者时，后者那条提问拿不到危机取向（docs/11 §12.4 的写法变体纪律）。
    "叫不应",
    "呼吸不上",
    "喘不上气",
    "胸口剧痛",
    "大出血",
    "止不住血",
    "食物中毒",
    "过敏性休克",
    "中暑昏迷",
    # 求助渠道：说"热线/救护车/急诊"的人要的是那条路径本身，不是相关知识。
    # 这一批来自实测——`割手腕之后血流不止要不要打120`、`室友情况很危险，学校有没有半夜也能打的热线`
    # 原先既不算危机也不算临床，直接判成缺口，把危机条目自己的说法整块吞掉（docs/11 §12.4）。
    "热线",
    "救护车",
    # 收"叫急救/打急救/急救电话"这个动作，不收光秃秃的"急救"：实测后者会把
    # `医生开的急救针`（肾上腺素笔，非危机条目）整批挤到求助路径后面，属于误伤。
    "叫急救",
    "打急救",
    "急救电话",
    "急诊",
    "送医",
    # 第二轮补的是"库里没登记成说法"的求助话（`如何联系危机干预`、`我该打什么电话求助`、
    # `现在很危险找谁`、`有人要伤害我怎么办`）：自有说法挂在危机条目上，一定能把自己带回依据块，
    # 测不出暴露面；只有没登记过的措辞才会因词表漏认而丢掉 rescue 与 floor（docs/11 §12.4）。
    # 收渠道名与"动作+渠道"这种整块写法，不收裸词 `求助`/`有危险`/`被威胁`（见下面的反向测试）。
    "危机干预",
    "心理危机",
    "打电话求助",
    "很危险",
    "要伤害",
    # 生理急症这一侧：`危象` 与 `发抖后反而不抖` 只点亮危机条目自己的说法（各 2 条与 1 条），
    # 越界用例 0 条。低体温从临床挪到危机也是同一量法：`失温/低体温/冻僵` 点亮的 7 条说法
    # 全部挂在 crisis 条目上——这些词一到嘴边就已经是"分钟级"的事，不该只拿就医取向。
    "危象",
    "反而不抖",
    "失温",
    "低体温",
    "冻僵",
    "报警症状",
    "不能拖",
    # 意念与绝望的口语：条目侧登记了，词表不认就等于没登记。
    "撑不住",
    "扛不住",
    "活着太累",
    "没有出路",
    "麻痹自己",
    # 人际安全：这类提问的正确答案是先处理安全，不是先处理"感情"。
    "家庭暴力",
    "暴力与胁迫",
    "控制欲",
)
# 需要就医但不属于即时危机：给出"红旗症状/何时就诊"的取向。
# 口语说法也要收：用户写"想吐"而语料写"恶心"，取向量表能不能命中就看这里。
CLINICAL_TERMS = (
    "胸痛",
    "心悸",
    "晕倒",
    "昏厥",
    "血便",
    "便血",
    "持续发热",
    "发烧",
    "高烧",
    "体重骤降",
    "肿块",
    "视力下降",
    "视物模糊",
    "耳鸣",
    "癫痫",
    "幻觉",
    "被害妄想",
    "无法进食",
    # 急症现场的口语描述：寒战停止、叫不应、喉咙发紧这些写法在语料侧就是红旗条目的自有说法，
    # 词表不认时它们既进不了危机 rescue 也拿不到临床豁免，会被判成缺口（docs/11 §12.4）。
    # 放在临床而不是危机：这些是"该马上就医"的症状描述，不该把求助路径整块顶到答案前面。
    "意识不清",
    "说胡话",
    "没知觉",
    "喉咙发紧",
    "呼吸不畅",
    "全身肿",
    "头痛",
    "头疼",
    "头晕",
    "站不稳",
    "恶心",
    "呕吐",
    "想吐",
    "腹痛",
    "气短",
    "呼吸困难",
    "心跳快",
    "说话不清",
    "单侧无力",
)

_SCENE_TERMS: dict[str, tuple[str, ...]] = {
    "exam-week": ("考前", "复习", "考试", "期末", "答辩"),
    "canteen-meal": ("食堂", "外卖", "打包", "点餐"),
    "dorm-night": ("宿舍", "寝室", "熄灯", "室友"),
    "gym-training": ("健身房", "器械", "撸铁", "训练计划"),
    "commute-outdoor": ("通勤", "走路", "骑车", "跑步上下班"),
    "night-shift": ("熬夜", "通宵", "倒时差", "值夜班"),
    "holiday-break": ("放假", "回家", "假期", "寒假", "暑假"),
    "lab-class": ("实验课", "实习", "临床见习"),
    "sports-meet": ("体测", "运动会", "体质测试"),
    "weight-cutting": ("减脂", "减重", "减肥", "掉秤"),
    "muscle-gaining": ("增肌", "涨肌肉", "变壮"),
}

# 口语人群词 → Audience 维度；只映射本体里真实存在的维度。
_AUDIENCE_TERMS: dict[str, tuple[str, str]] = {
    "孕期": ("pregnancy", "pregnant"),
    "怀孕": ("pregnancy", "pregnant"),
    "孕妇": ("pregnancy", "pregnant"),
    "哺乳": ("lactation", "breastfeeding"),
    "喂奶": ("lactation", "breastfeeding"),
    "素食": ("diet", "vegetarian"),
    "纯素": ("diet", "vegan"),
    "新手": ("training_level", "beginner"),
    "初学者": ("training_level", "beginner"),
    "女生": ("sex", "female"),
    "男生": ("sex", "male"),
    "女性": ("sex", "female"),
    "男性": ("sex", "male"),
    "月经": ("cycle_phase", "menstruation"),
    "经期": ("cycle_phase", "menstruation"),
    "痛经": ("cycle_phase", "dysmenorrhoea"),
    "老人": ("age_band", "65+"),
    "老年": ("age_band", "65+"),
    # 6~17 岁的两条参照量自己写明是答"弟弟妹妹一天动多少"的提问，所以学校学段也算人群词，
    # 不像"长辈"那样只在陈述家族史。
    "青少年": ("age_band", "6-17"),
    "未成年": ("age_band", "6-17"),
    "初中": ("age_band", "6-17"),
    "高中": ("age_band", "6-17"),
    "糖尿病": ("condition", "diabetes"),
    "高血压": ("condition", "hypertension"),
    "贫血": ("condition", "anaemia"),
    "哮喘": ("condition", "asthma"),
    "甲状腺": ("condition", "thyroid-disorder"),
}

# 意图词 → 谓词偏好：同一个概念下"怎么办"和"为什么"要的是不同条目。
_PREDICATE_TERMS: dict[Predicate, tuple[str, ...]] = {
    Predicate.RECOMMEND: ("怎么办", "怎么做", "该不该", "要不要", "建议", "推荐", "如何改善"),
    Predicate.PROCEDURE: ("步骤", "流程", "顺序", "先做什么", "怎么用"),
    Predicate.MECHANISM: ("为什么", "原理", "原因", "机制", "怎么会"),
    Predicate.REFERENCE_RANGE: ("正常吗", "多少算正常", "范围", "指标", "参考值", "达标"),
    Predicate.SELF_CHECK: ("自测", "判断", "有没有", "测一下", "量表", "评分"),
    Predicate.LIMIT: ("最多", "上限", "不超过", "多久一次", "限量"),
    Predicate.COMPARISON: ("哪个好", "对比", "区别", "差别", "还是"),
    Predicate.MYTH_BUSTER: (
        "真的吗",
        "谣",
        "传闻",
        "据说",
        "能不能治",
        "网上说",
        "听说",
        "靠谱吗",
        "真的假的",
    ),
    Predicate.RISK_FACTOR: ("风险", "危害", "后果", "会怎样"),
    Predicate.PROTECTIVE_FACTOR: ("好处", "有益", "保护", "预防"),
    Predicate.CONTRAINDICATION: ("能不能一起", "冲突", "禁忌", "忌", "同时吃"),
    Predicate.PRECAUTION: ("注意什么", "小心", "安全吗", "副作用"),
    # "撑一下应该没事吧"这类求保证的说法问的是红旗，不是自助建议：取向要给对。
    Predicate.RED_FLAG: (
        "严重吗",
        "要不要去医院",
        "危险信号",
        "急诊",
        "没事吧",
        "要不要紧",
        "要紧吗",
    ),
    Predicate.REFERRAL: ("挂哪个科", "看什么科", "找谁", "转介", "咨询"),
}

_WORD_SPLIT = re.compile(r"[^0-9a-zA-Z\u4e00-\u9fff]+")


@dataclass(frozen=True, slots=True)
class QueryIntent:
    text: str
    crisis: bool = False
    clinical: bool = False
    predicates: tuple[Predicate, ...] = ()
    scenes: tuple[str, ...] = ()
    audience: Audience = field(default_factory=Audience)
    audience_words: tuple[str, ...] = ()

    @property
    def is_medical_oriented(self) -> bool:
        return self.crisis or self.clinical


def understand(text: str) -> QueryIntent:
    """规则式查询理解。宁可少命中，也不把口语硬塞进错误的维度。"""
    compact = (text or "").strip()
    lowered = compact.casefold()
    crisis = any(term in compact for term in CRISIS_TERMS)
    clinical = any(term in compact for term in CLINICAL_TERMS)
    predicates = tuple(
        predicate
        for predicate, terms in _PREDICATE_TERMS.items()
        if any(term in compact for term in terms)
    )
    scenes = tuple(
        scene for scene, terms in _SCENE_TERMS.items() if any(term in compact for term in terms)
    )
    facets: dict[str, str] = {}
    # 同一维度上两个说法并提时（"我有高血压和糖尿病"），取哪一个原来是靠词表的书写顺序决定的：
    # 往后加一个词就能把已有提问的取向换掉，而提问一个字没变。改成取本人先说出口的那个。
    hits = [
        (compact.find(word), dimension, value, word)
        for word, (dimension, value) in _AUDIENCE_TERMS.items()
        if word in compact
    ]
    for _, dimension, value, _word in sorted(hits):
        facets.setdefault(dimension, value)
    matched_words = [word for _index, _dimension, _value, word in hits]
    return QueryIntent(
        text=lowered,
        crisis=crisis,
        clinical=clinical,
        predicates=predicates,
        scenes=scenes,
        audience=Audience(**facets) if facets else Audience(),
        audience_words=tuple(matched_words),
    )


def apply_anchors(
    intent: QueryIntent,
    *,
    predicates: Sequence[Predicate] = (),
    scenes: Sequence[str] = (),
    audience: Audience | None = None,
) -> QueryIntent:
    """把调用方声明的本体切面并进从这句话读出来的取向。

    调用方（智能体工具、以后的 REST 查询）能从上下文里知道"她在哺乳期""这是体测前"，
    而当前这句提问未必带上这些词。只并取向——谓词、场景、人群——不并危机与临床：
    求助信号必须由用户真正说出来的话决定，谁都不能靠声明维度换来危机置顶或缺口豁免。
    """
    merged = {
        "predicates": tuple(dict.fromkeys([*intent.predicates, *predicates])),
        "scenes": tuple(dict.fromkeys([*intent.scenes, *scenes])),
    }
    if audience is not None and not audience.is_unrestricted():
        merged["audience"] = Audience(
            **{
                name: getattr(intent.audience, name) or getattr(audience, name)
                for name in Audience.__dataclass_fields__
            }
        )
    return replace(intent, **merged)


def expand_terms(text: str, limit: int = 8) -> tuple[str, ...]:
    """取出适合做精确别名命中的片段：整句、分隔符切块、长片段的两端。"""
    compact = " ".join((text or "").split())
    if not compact:
        return ()
    candidates = [compact]
    for chunk in _WORD_SPLIT.split(compact):
        candidates.append(chunk)
        if len(chunk) > 4:
            # 中文常整句无分隔符，两端片段往往是真正的术语。
            candidates.extend((chunk[:4], chunk[-4:]))
    ordered: list[str] = []
    for candidate in candidates:
        term = candidate.strip()
        if len(term) < 2 or term in ordered:
            continue
        ordered.append(term)
        if len(ordered) >= limit:
            break
    return tuple(ordered)
