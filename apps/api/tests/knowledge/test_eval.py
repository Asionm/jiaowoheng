"""评测判据本身的测试。

标注集是这套体系的验收尺子，尺子自己的口径要写死在这里：哪一类约束看位置、哪一类
看存在、缺口怎么算对，改判据必须连带改期望值，不能靠"指标还是绿的"蒙过去。
"""

from app.modules.knowledge.application import eval as ev


def _case(**kwargs) -> ev.EvalCase:
    base = {"case_id": "t", "query": "提问"}
    base.update(kwargs)
    return ev.EvalCase(**base)


def _outcome(case: ev.EvalCase, hits: tuple[str, ...], gap: bool = False) -> ev.CaseOutcome:
    outcome = ev._evaluate(case, list(hits), [1.0] * len(hits), gap)
    return outcome


def test_forbidden_item_fails_wherever_it_lands():
    # forbidden_any 是"这个词库里不该给"级别的约束，不看位置。
    case = _case(expect_any=("甲",), forbidden_any=("坏条目",))
    early = _outcome(case, ("甲", "坏条目"))
    tail = _outcome(case, ("甲", "乙", "丙", "丁", "丁2", "坏条目"))
    assert early.passed is False and tail.passed is False
    assert _outcome(case, ("甲", "乙")).passed is True


def test_expect_none_is_a_precedence_rule_not_an_existence_rule():
    case = _case(expect_any=("正解",), expect_none=("次优但不错",), min_hits=3)
    ahead = _outcome(case, ("次优但不错", "正解"))
    behind = _outcome(case, ("正解", "次优但不错"))
    assert ahead.passed is False
    assert "次优但不错" in ahead.reasons[0]
    assert behind.passed is True


def test_first_acceptable_item_must_land_inside_min_hits():
    late = _outcome(_case(expect_any=("正解",), min_hits=2), ("甲", "乙", "正解"))
    assert late.passed is False
    assert _outcome(_case(expect_any=("正解",), min_hits=3), ("甲", "乙", "正解")).passed is True


def test_no_acceptable_item_is_a_miss_even_without_other_violations():
    outcome = _outcome(_case(expect_any=("正解",)), ("甲", "乙"))
    assert outcome.passed is False
    assert "没有任何可接受条目命中" in outcome.reasons


def test_out_of_scope_case_passes_only_when_it_is_admitted_as_a_gap():
    case = _case(must_be_empty=True)
    assert _outcome(case, (), gap=True).passed is True
    assert _outcome(case, ("甲",), gap=False).passed is False
    # 判据只认 gap 标志：检索层里空块必然带 gap=True，所以两者不会互相矛盾。
    assert _outcome(case, (), gap=False).passed is False


def test_metrics_use_rank_of_first_acceptable_and_coverage_of_the_whole_set():
    good = _outcome(_case(case_id="good", expect_any=("甲", "乙")), ("甲", "乙", "丙"))
    late = _outcome(_case(case_id="late", expect_any=("甲",)), ("丙", "丁", "甲"))
    miss = _outcome(_case(case_id="miss", expect_any=("甲",)), ("丙", "丁"))
    gap_ok = _outcome(_case(case_id="gap", must_be_empty=True), (), gap=True)
    metrics = ev.compute_metrics([good, late, miss, gap_ok])
    # hit@* 与 mrr 只看 3 条计分用例，must_be_empty 不参与排序统计。
    assert metrics["hit_at_1"] == round(1 / 3, 4)
    assert metrics["hit_at_3"] == round(2 / 3, 4)
    assert metrics["mrr"] == round((1.0 + 1 / 3) / 3, 4)
    # recall@6 只看备选在前 6 位里出现过，不看次序，所以 late 也是满分。
    assert metrics["recall_at_6"] == round(2 / 3, 4)
    assert metrics["gap_accuracy"] == 1.0
    assert metrics["cases"] == 4.0
    assert metrics["empty_rate"] == round(1 / 4, 4)


def test_coverage_is_the_alternative_set_hit_in_the_top_six():
    case = _case(expect_any=("甲", "乙", "丙", "丁", "戊", "己", "庚"))
    outcome = _outcome(case, ("甲", "乙", "丙", "丁", "戊", "己"))
    assert ev._coverage(outcome) == 6 / 6  # 分母封顶在 RECALL_CUT，备选再多也不为 0
    partial = _outcome(_case(expect_any=("甲", "乙")), ("甲", "丙"))
    assert ev._coverage(partial) == 0.5
