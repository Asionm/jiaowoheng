"""转介去向测试：条目里的概念路径怎么变成模型能念出来的"该找谁"。

语料只在条目上写 `requires_referral` 与目标概念路径；名字在读取时从概念表联结出来。
这一组钉三件事：目标缺失时不编名字、名字按声明顺序进依据层、以及一行不铺得太长。
"""

from app.modules.knowledge.application.service import (
    REFERRAL_NAMES_IN_CONTEXT,
    grounding_block,
)
from app.modules.knowledge.domain.models import (
    Assertion,
    Predicate,
    ReferralTarget,
    RetrievalHit,
    RetrievalResult,
    ReviewStatus,
    SafetyClass,
    Strategy,
    assertion_view,
)


def _assertion(**overrides) -> Assertion:
    base = {
        "assertion_id": "car.demo.entry",
        "title": "示例条目",
        "predicate": Predicate.REFERRAL,
        "primary_concept": "care-navigation/when-to-seek-care/urgent-emergency-signs",
        "body": "这是一条用于测试的正文，长度足够。",
        "status": ReviewStatus.PUBLISHED,
        "safety_class": SafetyClass.CRISIS,
        "requires_referral": True,
    }
    return Assertion(**{**base, **overrides})


def _target(slug: str, title: str) -> ReferralTarget:
    return ReferralTarget(slug=slug, title_zh=title)


def _block(assertion: Assertion) -> str:
    hit = RetrievalHit(assertion=assertion, score=1.0, strategies=(Strategy.EXACT,))
    return grounding_block(RetrievalResult(query="提问", hits=[hit]))


def test_a_declared_referral_lands_on_the_grounding_block_as_a_name():
    assertion = _assertion(
        referral_concepts=("care-navigation/emergency-crisis-lines/emergency-number-120",),
        referral_targets=(
            _target("care-navigation/emergency-crisis-lines/emergency-number-120", "急救电话"),
        ),
    )
    assert "转介去向：「急救电话」" in _block(assertion)


def test_targets_keep_the_order_the_corpus_declared_them():
    """先说哪个渠道是语料里的顺序，重排等于把"先打 120"改成"先去校医院"。"""
    assertion = _assertion(
        referral_targets=(
            _target("a/b/one", "急救电话"),
            _target("a/b/two", "校内危机联系人"),
            _target("a/b/three", "精神科急诊"),
        ),
    )
    block = _block(assertion)
    assert "「急救电话」、「校内危机联系人」、「精神科急诊」" in block


def test_a_long_target_list_is_capped_and_says_so():
    assertion = _assertion(
        referral_targets=tuple(
            _target(f"a/b/{index}", f"渠道{index}")
            for index in range(REFERRAL_NAMES_IN_CONTEXT + 2)
        ),
    )
    block = _block(assertion)
    assert f"「渠道{REFERRAL_NAMES_IN_CONTEXT - 1}」" in block
    assert f"「渠道{REFERRAL_NAMES_IN_CONTEXT + 1}」" not in block
    line = next(line for line in block.splitlines() if "转介去向：" in line)
    assert line.endswith("等")


def test_no_targets_means_no_referral_line():
    """没登记目标就不写这一行：宁可少说一句，也不让模型自己去猜一个科室。"""
    assert "转介去向" not in _block(_assertion())
    assert _assertion().referral_line(REFERRAL_NAMES_IN_CONTEXT) is None


def test_the_line_follows_declared_targets_not_the_flag():
    """依据层认的是登记过的目标，不是那面旗：旗子只说"要转介"，没目标就没名字可念。"""
    with_targets = _assertion(
        requires_referral=False,
        referral_targets=(_target("a/b/one", "校医院与转诊"),),
    )
    assert "转介去向：「校医院与转诊」" in _block(with_targets)
    assert "转介去向" not in _block(_assertion(requires_referral=True))


def test_the_tool_payload_carries_both_the_slug_and_the_readable_name():
    assertion = _assertion(
        referral_concepts=("care-navigation/when-to-seek-care/campus-clinic-referral",),
        referral_targets=(
            _target("care-navigation/when-to-seek-care/campus-clinic-referral", "校医院与转诊"),
        ),
    )
    view = assertion_view(assertion)
    assert view["requires_referral"] is True
    assert view["referral_concepts"] == ["care-navigation/when-to-seek-care/campus-clinic-referral"]
    assert view["referral_targets"] == [
        {
            "slug": "care-navigation/when-to-seek-care/campus-clinic-referral",
            "title_zh": "校医院与转诊",
        }
    ]


def test_an_entry_without_referrals_exposes_an_empty_target_list():
    view = assertion_view(_assertion(requires_referral=False))
    assert view["referral_targets"] == []
