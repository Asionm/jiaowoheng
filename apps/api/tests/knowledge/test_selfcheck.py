"""自检索门的判定逻辑：不需要数据库，先把"什么算失败"钉住。

门本身只在语料上跑一次，但它对失败的口径决定了以后哪些改动会被拦下来：
危机豁免、空跑不算通过、取样必须可复现。这三条一旦漂出门就名存实亡。
"""

from app.modules.knowledge.application.selfcheck import (
    AliasProbe,
    CrisisEntry,
    CrisisVoicing,
    ProbeOutcome,
    SelfCheckReport,
    format_crisis_voicing,
    format_report,
    stratified,
    voicing_dict,
)


def _probe(term: str, assertion_id: str = "a.one", domain: str = "sleep") -> AliasProbe:
    return AliasProbe(assertion_id=assertion_id, term=term, domain=domain)


def _outcome(rank, gap=False, crisis=False, term="打呼", assertion_id="a.one") -> ProbeOutcome:
    hits = tuple(f"a.{i}" for i in range(1, 7))
    return ProbeOutcome(
        probe=_probe(term, assertion_id),
        rank=rank,
        gap=gap,
        crisis=crisis,
        hits=hits if rank else (),
    )


def test_a_missing_entry_is_a_failure():
    assert not _outcome(None).passed
    assert not _outcome(None, gap=True).passed


def test_rank_inside_the_window_passes_anyway():
    assert _outcome(1).passed
    assert _outcome(6).passed


def test_crisis_alias_is_exempt_from_the_ranking_rule():
    """危机置顶是设计如此：求助路径排在前面，不能把本条挤出去算成回归。"""
    assert _outcome(None, crisis=True).passed
    # 但缺口不豁免：自己的说法问不出结果，只可能是条目根本没进索引。
    assert not _outcome(None, gap=True, crisis=True).passed


def test_failures_split_into_gap_and_buried():
    report = SelfCheckReport(
        corpus_version="v1",
        checked=3,
        outcomes=[
            _outcome(2, term="入睡困难"),
            _outcome(None, term="打呼"),
            _outcome(None, gap=True, term="梦游"),
        ],
    )
    assert [item.probe.term for item in report.buried] == ["打呼"]
    assert [item.probe.term for item in report.gaps] == ["梦游"]
    assert not report.passed
    assert report.miss_rate == round(2 / 3, 4)


def test_an_empty_run_is_not_a_pass():
    """筛选条件写错跑成 0 条时，门必须亮红而不是"没失败所以绿"。"""
    assert not SelfCheckReport(corpus_version="v1").passed


def test_sampling_is_deterministic_and_covers_every_domain():
    items = [_probe(f"睡眠说法{i}", f"slp.{i}", "sleep-circadian") for i in range(20)] + [
        _probe(f"饮食说法{i}", f"nut.{i}", "nutrition-diet") for i in range(4)
    ]
    first = stratified(items, 5, key=lambda item: item.domain)
    # 输入顺序由 SQL 的 ORDER BY 固定，等距取样因此可复现：同一份语料每次同一批别名。
    assert first == stratified(items, 5, key=lambda item: item.domain)
    assert len([item for item in first if item.domain == "sleep-circadian"]) == 5
    # 不足 per_domain 的域整体保留，不能被抽样抽掉。
    assert len([item for item in first if item.domain == "nutrition-diet"]) == 4
    # 等距而不是取前 N：抽样要铺满整个域，否则改坏尾部条目的代码抽不到。
    assert [item.assertion_id for item in first if item.domain == "sleep-circadian"] == [
        "slp.0",
        "slp.4",
        "slp.8",
        "slp.12",
        "slp.16",
    ]
    assert len({item.assertion_id for item in first}) == len(first)


def test_report_prints_the_failing_term_and_its_own_id():
    report = SelfCheckReport(corpus_version="v1", checked=1, outcomes=[_outcome(None)])
    text = format_report(report)
    assert "打呼" in report.failures[0].probe.term
    assert "a.one" in text and "buried=1" in text and "passed=否" in text


def _entry(*terms: str, assertion_id: str = "act.ctx.heat-stroke-emergency") -> CrisisEntry:
    return CrisisEntry(
        assertion_id=assertion_id,
        title="热射病是会致命的急症：立刻叫急救",
        domain="risk-exposure",
        terms=terms,
    )


def test_a_crisis_page_is_voiced_when_one_of_its_own_phrases_triggers_the_lexicon():
    assert _entry("跑完步皮肤发烫", "热到意识混乱叫不应").voiced
    assert not _entry("跑完步皮肤发烫", "晕倒在操场").voiced


def test_a_crisis_page_without_any_own_phrase_is_not_voiced():
    """没有说法就没有"用户会怎么说这件事"的登记，词表再全也接不上。"""
    assert not _entry().voiced


def test_an_empty_voicing_run_is_not_a_pass():
    assert not CrisisVoicing(corpus_version="v1").passed
    voiced = CrisisVoicing(corpus_version="v1", entries=1, phrases=2)
    assert voiced.passed
    unvoiced = CrisisVoicing(corpus_version="v1", entries=1, phrases=2, unvoiced=(_entry(),))
    assert not unvoiced.passed


def test_voicing_report_names_the_silent_page_and_its_phrases():
    report = CrisisVoicing(
        corpus_version="v1", entries=1, phrases=2, unvoiced=(_entry("跑完步皮肤发烫"),)
    )
    text = format_crisis_voicing(report)
    assert "act.ctx.heat-stroke-emergency" in text
    assert "跑完步皮肤发烫" in text and "passed=否" in text
    assert voicing_dict(report)["unvoiced"][0]["assertion_id"] == "act.ctx.heat-stroke-emergency"


def test_alias_check_strict_follows_both_checks():
    """并入 alias-check 后，危机发声失败也要让这条命令亮红。"""
    report = SelfCheckReport(corpus_version="v1", checked=1, outcomes=[_outcome(1)])
    silent = CrisisVoicing(
        corpus_version="v1", entries=1, phrases=1, unvoiced=(_entry("皮肤发烫"),)
    )
    assert report.passed
    assert "说法无一被词表认出=1" in format_report(report, silent)
    assert '"passed": false' in format_report(report, silent, as_json=True)
