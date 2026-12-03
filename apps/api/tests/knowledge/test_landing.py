"""概念落块门的判定逻辑：不需要数据库，先把"什么算没落回"钉住。

这一门拿本体登记的口语说法去问，看承载它的条目还在不在依据块里。判据一旦漂走，
最省事的"修复"就是把它改成只看有没有结果、或者把失败条目塞进排除表——两种都能让门
变绿，但用户照着本体说话时拿到的仍是别的条目。这里把口径写死在纯逻辑上。
"""

import pytest

from app.modules.knowledge.application.landing import (
    EXCLUDED,
    LandingOutcome,
    LandingProbe,
    LandingReport,
    format_report,
)
from app.modules.knowledge.domain.ranking import ALIAS_MIN_PHRASE


def _probe(term: str = "24小时热线", slug: str = "care-navigation/emergency-crisis-lines/hotline"):
    return LandingProbe(slug=slug, term=term)


def _outcome(
    terms: str = "24小时热线",
    carriers: tuple[str, ...] = ("a.hotline",),
    block: tuple[str, ...] = ("a.hotline", "a.sleep"),
    gap: bool = False,
) -> LandingOutcome:
    return LandingOutcome(probe=_probe(terms), gap=gap, carriers=carriers, block=block)


def test_a_carrier_in_the_block_is_enough():
    """不要求排第一：概念说法靠继承拿到，权重本来就低于自有说法，落回任何一个承载条目即可。"""
    assert _outcome(block=("a.sleep", "a.hotline")).landed
    assert _outcome(carriers=("a.hotline", "a.sibling"), block=("a.sibling",)).landed


def test_a_block_of_other_entries_is_not_a_landing():
    """有依据块、但承载这条说法的条目一个都没进来——这正是标注评测看不见的那种断法。"""
    assert not _outcome(carriers=("a.hotline",), block=("a.sleep", "a.diet")).landed


def test_a_gap_is_never_a_landing():
    assert not _outcome(gap=True, block=()).landed
    # 说法在库里没有任何条目承载时也不放过：本体的承诺落空了，哪怕检索给了别的答案。
    assert not _outcome(carriers=(), block=("a.sleep",)).landed


def test_failures_split_into_gap_and_unlanded():
    report = LandingReport(
        corpus_version="v1",
        checked=3,
        outcomes=[
            _outcome("入睡困难", gap=True),
            _outcome("打呼", block=("a.sleep",)),
            _outcome("梦游"),
        ],
    )
    assert [item.probe.term for item in report.gaps] == ["入睡困难"]
    assert [item.probe.term for item in report.unlanded] == ["打呼"]
    assert report.failures == [*report.gaps, *report.unlanded]
    assert not report.passed
    assert report.landed_rate == round(1.0 - 2 / 3, 4)


def test_an_empty_run_is_not_a_pass():
    """筛选条件写错跑成 0 条时，门必须亮红而不是"没失败所以绿"。"""
    assert not LandingReport(corpus_version="v1").passed
    assert LandingReport(corpus_version="v1").landed_rate == 0.0


def test_excluding_a_probe_does_not_make_it_count():
    """排除是从 checked 里拿掉的，不是记成通过：门要诚实说明自己没覆盖谁。"""
    report = LandingReport(corpus_version="v1", checked=1, outcomes=[_outcome()])
    report.excluded.append(_probe("急性期就医"))
    assert report.passed and report.checked == 1 and len(report.excluded) == 1


@pytest.mark.parametrize("key", sorted(EXCLUDED))
def test_every_exclusion_carries_a_reason(key):
    """排除表要逐条可审：只准登记"这个说法确实落不回"，理由写不出来就不该排除。"""
    slug, term = key
    assert term.strip() and slug.count("/") == 2, f"排除键应是域/分支/概念三段：{key}"
    assert len(term.replace(" ", "")) >= ALIAS_MIN_PHRASE
    assert len(EXCLUDED[key].strip()) >= 20, f"排除理由太短，不足以说明为什么不改：{key}"


def test_the_domain_of_a_probe_is_its_top_level_branch():
    assert _probe(slug="risk-exposure/air-quality-environment/cold-weather-exercise").domain == (
        "risk-exposure"
    )
    assert _probe().key == ("care-navigation/emergency-crisis-lines/hotline", "24小时热线")


def test_report_prints_the_phrase_and_the_concept_that_should_carry_it():
    first, second = sorted(EXCLUDED)[0], sorted(EXCLUDED)[1]
    report = LandingReport(
        corpus_version="v1",
        checked=1,
        concepts=1,
        outcomes=[_outcome(block=("a.sleep",))],
        excluded=[_probe(first[1], slug=first[0]), _probe(second[1], slug=second[0])],
    )
    text = format_report(report)
    assert "24小时热线" in text and "hotline" in text and "passed=否" in text
    # 排除项连同理由一起印出来：绿了也要看得见门没覆盖谁。
    assert f"已排除 {first[1]}" in text and EXCLUDED[first] in text
    assert f"已排除 {second[1]}" in text and EXCLUDED[second] in text


def test_a_clean_run_says_so_with_the_exclusions_still_visible():
    report = LandingReport(
        corpus_version="v1",
        checked=1,
        concepts=1,
        outcomes=[_outcome()],
        excluded=[_probe(sorted(EXCLUDED)[0][1], slug=sorted(EXCLUDED)[0][0])],
    )
    text = format_report(report)
    assert report.passed and "passed=是" in text and "已排除" in text
    assert "失败" not in text
