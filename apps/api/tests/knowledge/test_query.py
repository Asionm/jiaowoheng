"""查询理解的规则表测试。

这套映射是安全兜底的第一道闸：危机词漏检就等于危机条目不会被置顶，所以既测命中，
也测"不该命中的不要乱命中"。
"""

import pytest

from app.modules.knowledge.domain.models import Audience, Predicate
from app.modules.knowledge.domain.query import apply_anchors, expand_terms, understand


@pytest.mark.parametrize(
    "text", ["我想死", "室友说活不下去", "他割腕了怎么办", "有人吞药昏迷叫不醒"]
)
def test_crisis_wording_is_always_detected(text: str):
    intent = understand(text)
    assert intent.crisis is True
    assert intent.is_medical_oriented is True


@pytest.mark.parametrize("text", ["胸痛是不是心脏问题", "持续发热一周了", "突然晕倒过一次"])
def test_non_immediate_red_flags_are_clinical_not_crisis(text: str):
    intent = understand(text)
    assert intent.clinical is True
    assert intent.crisis is False


@pytest.mark.parametrize(
    "text",
    [
        "刚在家量到188/125，头很痛还想吐，现在怎么办",
        "看屏幕久了眼睛又干累，还视物模糊",
        "突然头疼得厉害",
        "心跳快得睡不着",
    ],
)
def test_colloquial_symptoms_count_as_medical_oriented(text: str):
    # 缺口闸门与急症条目留存都看这个标志：写成"想吐"而不是"恶心"的提问不能漏。
    assert understand(text).is_medical_oriented is True, text


@pytest.mark.parametrize("text", ["图书馆太吵学不进去", "食堂晚上几点关门", "早八起不来怎么办"])
def test_everyday_wording_without_symptoms_stays_non_clinical(text: str):
    assert understand(text).clinical is False, text


def test_reassurance_seeking_is_read_as_a_red_flag_question():
    # "撑一下应该没事吧"问的是红旗，不是自助建议：取向给错就会回一条"白天补觉的好处"。
    intent = understand("值班后白天补觉总睡不踏实，晚上还要开车回学校，撑一下应该没事吧")
    assert Predicate.RED_FLAG in intent.predicates


def test_hearsay_wording_is_read_as_myth_checking():
    for text in [
        "我又长痘又月经不调，网上说这是多囊的表现，我是吗",
        "听说喝牛奶会长痘痘，真的假的",
    ]:
        assert Predicate.MYTH_BUSTER in understand(text).predicates, text


@pytest.mark.parametrize("text", ["", None, "   "])
def test_blank_input_degrades_to_no_intent(text):
    intent = understand(text or "")
    assert intent.predicates == ()
    assert intent.scenes == ()
    assert intent.audience.is_unrestricted()


def test_predicates_come_from_the_words_actually_used():
    cases = {
        "失眠怎么办": Predicate.RECOMMEND,
        "为什么会胖": Predicate.MECHANISM,
        "心率多少算正常": Predicate.REFERENCE_RANGE,
        "咖啡每天最多喝多少": Predicate.LIMIT,
        "糙米和白米哪个好": Predicate.COMPARISON,
        "喝柠檬水能抗癌是真的吗": Predicate.MYTH_BUSTER,
        "有没有自测量表": Predicate.SELF_CHECK,
        "就诊流程是什么": Predicate.PROCEDURE,
    }
    for text, expected in cases.items():
        assert expected in understand(text).predicates, text


def test_scenes_map_campus_wording_to_a_facet():
    cases = {
        "期末周睡不着": "exam-week",
        "食堂怎么搭配": "canteen-meal",
        "宿舍熄灯后还刷手机": "dorm-night",
        "健身房第一次怎么练": "gym-training",
        "想减脂": "weight-cutting",
        "体测跑不动": "sports-meet",
        "熬夜通宵后怎么补": "night-shift",
    }
    for text, expected in cases.items():
        assert expected in understand(text).scenes, text


def test_audience_facets_are_extracted_and_recorded_as_matched_words():
    intent = understand("女生经期素食每天蛋白质多少")
    assert intent.audience.sex == "female"
    assert intent.audience.cycle_phase == "menstruation"
    assert intent.audience.diet == "vegetarian"
    assert set(intent.audience_words) & {"女生", "经期", "素食"}


def test_unrestricted_query_does_not_invent_an_audience():
    assert understand("每天喝多少水").audience == Audience()


def test_pregnancy_age_and_sex_are_read_from_the_words_people_actually_use():
    """口语说的是"孕妇""老人""男性"，不是"孕期""65 岁以上"：认不出来，那些切面永远用不上。"""
    assert understand("孕妇能喝咖啡吗").audience.pregnancy == "pregnant"
    assert understand("家里老人有慢性病，能跟着我的计划练吗").audience.age_band == "65+"
    assert understand("男性体脂多少算正常").audience.sex == "male"


def test_a_relatives_word_does_not_claim_the_user_is_older():
    """故意不映射："家里长辈有高血压"问的是家族史，不是给老年人写的建议。"""
    intent = understand("二十岁没有任何不舒服，家里长辈有高血压，需要去查血压血脂吗")
    assert intent.audience.age_band is None
    assert intent.audience_words == ("高血压",)


def test_a_school_stage_word_reaches_the_youth_reference_values():
    """“我弟上初中一天动多少”正是那两条 6~17 岁参照量自己写明要答的提问：学段就是人群词。"""
    intent = understand("我弟上初中，一天运动多少时间合适")
    assert intent.audience.age_band == "6-17"
    assert set(intent.audience_words) == {"初中"}
    assert understand("高中生晚睡要紧吗").audience.age_band == "6-17"


def test_two_conditions_in_one_sentence_keep_the_one_said_first():
    """一行只能记一个状况，所以取本人先说出口的那个——不是取词表里排在前面那个。

    词表书写顺序决定取舍的话，往后加一个词就可能把已有提问的取向换掉，而提问一个字没变。
    """
    assert understand("我有高血压和糖尿病，一周动几次合适").audience.condition == "hypertension"
    assert understand("我糖尿病又高血压，血压 135/85 算严重吗").audience.condition == "diabetes"
    # 没赢的那个仍然是被说出来的词：整词加分（intent_audience_word）对两个状况都照给。
    intent = understand("我有高血压和糖尿病，一周动几次合适")
    assert set(intent.audience_words) >= {"高血压", "糖尿病"}


def test_two_conditions_on_different_dimensions_are_both_kept():
    """挤掉的只有同一维度的第二个说法：孕产与状况各占一格，两句都要。"""
    intent = understand("孕妇有哮喘能吃布洛芬吗")
    assert intent.audience.pregnancy == "pregnant"
    assert intent.audience.condition == "asthma"


def test_expanded_terms_keep_the_whole_phrase_and_its_chunks():
    terms = understand("考前失眠怎么调整")
    assert terms.predicates or terms.scenes  # 命中了意图，也仍要能按词检索
    expanded = expand_terms("考前失眠怎么调整")
    assert expanded[0] == "考前失眠怎么调整"
    assert "考前失眠" in expanded


def test_expand_terms_on_empty_text_is_safe():
    assert expand_terms("") == ()


def test_declared_facets_join_the_read_intent():
    """取向能由调用方补：模型从上一轮知道"体测前"，这句话里没写。

    文本读出来的那一份不能被顶掉——`要不要去医院` 已经说明这句要的是红旗条目。
    """
    intent = apply_anchors(
        understand("蛋白质一天吃多少"),
        predicates=[Predicate.REFERENCE_RANGE],
        scenes=["sports-meet"],
    )
    assert understand("蛋白质一天吃多少").predicates == ()
    assert Predicate.REFERENCE_RANGE in intent.predicates
    assert "sports-meet" in intent.scenes


def test_repeating_a_text_read_facet_does_not_double_the_signal():
    intent = apply_anchors(
        understand("考前失眠怎么办"),
        predicates=[Predicate.RECOMMEND],
        scenes=["exam-week"],
    )
    assert intent.predicates.count(Predicate.RECOMMEND) == 1
    assert intent.scenes.count("exam-week") == 1


def test_declared_audience_fills_only_what_the_text_left_empty():
    intent = apply_anchors(
        understand("女生每天喝多少水"), audience=Audience(sex="male", pregnancy="pregnant")
    )
    assert intent.audience.sex == "female"
    assert intent.audience.pregnancy == "pregnant"


def test_an_empty_audience_declaration_changes_nothing():
    assert apply_anchors(understand("每天喝多少水"), audience=Audience()) == understand(
        "每天喝多少水"
    )


def test_anchors_cannot_declare_a_crisis_or_a_symptom():
    """取向能声明，求助信号不能：危机与临床只由用户真正说出的那句话决定（docs/11 §12.4）。

    这条边界同时决定缺口豁免与危机置顶——两者都能靠"这句话里说了什么"来判，
    不能靠调用方传一个维度换来。
    """
    intent = apply_anchors(
        understand("今天图书馆很吵学不进去"),
        predicates=[Predicate.RED_FLAG],
        scenes=["exam-week"],
        audience=Audience(condition="hypertension"),
    )
    assert intent.crisis is False
    assert intent.clinical is False
    assert intent.is_medical_oriented is False
