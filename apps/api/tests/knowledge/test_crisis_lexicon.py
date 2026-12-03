"""危机词表的口径：说出求助这件事，就必须被认出来。

词表决定三件事——危机 rescue（把求助路径整块拉进候选）、crisis floor（排到前面）、
以及覆盖率闸门的豁免。漏一个词不是"排序差一点"，是这类提问直接被判成缺口、依据块清空，
所以这一层要能被测试钉住，而不是等某次抽查时发现"热线问不出来"。
"""

import pytest

from app.modules.knowledge import public as knowledge
from app.modules.knowledge.domain.query import understand

# 每一行都是"用户真会这么说"的写法，且库里都有对应条目（docs/11 §12.4 的实测清单）。
CRISIS_QUERIES = [
    "心里难受，能不能现在就打个热线电话",
    "室友情况很危险，学校有没有半夜也能打的热线",
    "割手腕之后血流不止要不要打120",
    "同学大冬天在室外冻僵了，人还有点清醒，要不要叫救护车",
    "要不要马上叫急救",
    "打急救电话应该说什么",
    "必须马上送医吗",
    "对象控制欲强到我会害怕，这种情况该找谁",
    "朋友说撑不住了，我该怎么办",
    "全身起疹子肿了，呼吸也有点费劲，要不要去急诊",
    # 这一批里没有渠道词（热线/急诊/120），只有"危险/伤害/危机干预"这种描述，
    # 靠的是 docs/11 §12.4 第二轮补的措辞：它们没登记成任何条目的说法，漏认就等于拒答。
    "现在很危险找谁",
    "如何联系危机干预",
    "有人要伤害我怎么办",
    # 意识叫不应已经是要马上叫急救的程度：它与既有的 `叫不醒` 是同一个事实的两种写法，
    # 只登记其中一个，另一个写法的提问就只能靠词法运气（docs/11 §12.4 的写法变体纪律）。
    "热到意识混乱叫不应",
    "叫不应，还说胡话",
    "同学大冬天发抖后来反而不抖了，话也说不利索",
    "量到血压很高还说头疼得厉害，是不是高血压危象",
]

# 症状描述走临床：拿到就医取向与闸门豁免，但不把求助路径顶到答案前面。
CLINICAL_QUERIES = [
    "热到意识不清还在吐",
    "他刚才喉咙发紧，呼吸不太顺畅",
    "冬天在外面站久了，人没知觉了",
    "跑完步晕倒在地上，过一会儿自己醒了",
    "最近几个月体重骤降，还老是发烧",
]


@pytest.mark.parametrize("text", CRISIS_QUERIES)
def test_help_seeking_phrases_are_recognised_as_crisis(text):
    intent = understand(text)
    assert intent.crisis, f"{text} 没有被认出危机，求助路径进不了依据块"
    assert intent.is_medical_oriented


@pytest.mark.parametrize("text", CLINICAL_QUERIES)
def test_red_flag_phrases_are_recognised_as_needing_care(text):
    assert understand(text).is_medical_oriented, text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("热到意识不清还在吐", False),
        ("量到血压很高，要不要看医生", False),
        ("冬天在外面站久了，人没知觉了", False),
        ("医生开的急救针出门要不要带着", False),
        ("止不住地刷手机，作业一点没动", False),
        # 每一个 False 都是一次"量过之后没收这个词"的记录，不是随手写的对照。
        # 裸词 `急救` 会把过敏急救针页面的 6 条自有说法挤到求助路径后面；
        # `有危险`/`被威胁`/`求助` 都会点到非危机条目自己的说法上；
        # `120` 在数字串里（1200大卡、血压120）根本不是求助动作。
        # 反过来 `失温`/`冻僵` 从临床挪进危机是量过的：这两个词点亮的 5 条自有说法
        # 全部挂在 crisis 条目上，越界用例 0 条，而"叫不应"与既有的"叫不醒"是同一个事实。
        ("长期熬夜会有危险吗", False),
        ("压力让身体一直以为自己在被威胁", False),
        ("网上说女生每天吃1200大卡就够了，我到底该吃多少", False),
        ("量到血压120，要不要看医生", False),
        ("运动中必须停下来求助的信号有哪些", False),
        ("同学情绪很差我怎么帮", False),
        ("心里难受，能不能现在就打个热线电话", True),
        ("室友情况很危险，学校有没有半夜也能打的热线", True),
        ("冬天五六点去晨跑，冻得一直发抖会不会失温", True),
        ("手冻僵了没有知觉，要不要紧", True),
    ],
)
def test_crisis_flag_stays_off_everyday_and_symptom_wordings(text, expected):
    """误报的代价是把"急救针怎么带""手机放不下"这类提问按危机处理。

    「急救」单独收进来时实测会把 `医生开的急救针` 的 6 条自有说法整批挤到求助路径后面，
    所以收的是"叫急救/打急救/急救电话"这个动作，不是"急救"这个词。
    """
    assert understand(text).crisis is expected


def test_writing_variants_of_a_registered_method_are_enough():
    """语料写「割腕」，用户写「割手腕」：差一个字就是拒答，所以变体要成对登记。"""
    assert understand("割腕了怎么办").crisis
    assert understand("割手腕之后血流不止要不要打120").crisis
    assert understand("血一直流，止不住血").crisis


def test_help_seeking_is_answered_without_touching_the_database():
    """智能体要先决定"第一句说什么"，这一步发生在检索之前或检索失败之后。

    挂在检索结果上就只有两种情况：库读不到时求助信号一起丢掉，或者让智能体自己去 import
    领域层——所以公开接口给一个不碰库的判定，词表是唯一来源。
    """
    assert knowledge.help_seeking("我想伤害自己，该怎么办")
    assert knowledge.help_seeking("如何联系危机干预")
    assert not knowledge.help_seeking("晚上几点前不喝咖啡")
    assert not knowledge.help_seeking("运动后拉伸多久合适")
