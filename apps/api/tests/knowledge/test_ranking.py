"""排序层契约测试：BM25、RRF、规则重排与多样性抑止。

这些数字是检索质量的底座。改权重是允许的，但必须连带改这里的期望值——
不允许出现"代码改了、测试还在绿"的静默漂移。
"""

import pytest

from app.modules.knowledge.domain import ranking as rk
from app.modules.knowledge.domain.models import (
    Applicability,
    EvidenceQuality,
    Predicate,
    ReviewStatus,
    SafetyClass,
)


def _document(doc_id: str, token_tf: dict[str, int]) -> rk.Bm25Document:
    return rk.Bm25Document(doc_id, token_tf, sum(token_tf.values()))


def test_bm25_scores_matching_document_above_non_matching():
    idf = {"睡眠": 2.0, "不足": 1.5}
    hit = _document("a", {"睡眠": 2, "不足": 1})
    miss = _document("b", {"饮食": 3})
    assert rk.bm25_score(["睡眠", "不足"], hit, idf, 3.0) > 0.0
    assert rk.bm25_score(["睡眠", "不足"], miss, idf, 3.0) == 0.0


def test_bm25_reference_value_matches_hand_computed_okapi():
    # tf=1, idf=1, doc 长度等于平均长度 → norm=k1=1.4，得分恰为 (1*2.4)/(1+1.4)=1.0
    document = _document("a", {"睡眠": 1})
    score = rk.bm25_score(["睡眠"], document, {"睡眠": 1.0}, 1.0)
    assert score == pytest.approx(1.0)


def test_bm25_penalises_longer_document_at_same_term_frequency():
    idf = {"睡眠": 1.0}
    short = _document("short", {"睡眠": 1, "其他": 4})
    long_ = _document("long", {"睡眠": 1, **{f"其他{i}": 1 for i in range(40)}})
    average = 22.0
    assert rk.bm25_score(["睡眠"], short, idf, average) > rk.bm25_score(
        ["睡眠"], long_, idf, average
    )


def test_bm25_degrades_to_zero_on_degenerate_inputs():
    document = _document("a", {"睡眠": 1})
    assert rk.bm25_score([], document, {"睡眠": 1.0}, 10.0) == 0.0
    assert rk.bm25_score(["睡眠"], document, {"睡眠": 1.0}, 0.0) == 0.0


def test_idf_is_rare_term_heavy_and_never_negative():
    idf = rk.inverse_document_frequencies({"罕见": 1, "常见": 100}, 100)
    assert idf["罕见"] > idf["常见"] > 0.0
    assert rk.inverse_document_frequencies({"任何": 5}, 0) == {}


def test_rrf_rewards_documents_agreed_across_routes():
    fused = rk.reciprocal_rank_fusion([["a", "b"], ["b", "c"]])
    assert fused["b"] == pytest.approx(1 / 61 + 1 / 62)
    assert fused["b"] > fused["a"] > fused["c"]


def test_crisis_is_forced_to_the_top_by_the_floor():
    ranked = rk.rerank(
        [
            rk.RerankInput("普通", 50.0),
            rk.RerankInput("危机", 0.01, safety_class=SafetyClass.CRISIS, crisis_query=True),
        ]
    )
    assert ranked[0].assertion_id == "危机"
    assert ranked[0].score > rk.DEFAULT_WEIGHTS.crisis_floor


def test_crisis_floor_does_not_hijack_ordinary_queries():
    # 非危机提问里不置顶危机条目：否则"食堂怎么吃"会先看到急救内容，挤掉真正相关的依据。
    ranked = rk.rerank(
        [
            rk.RerankInput("普通", 50.0),
            rk.RerankInput("危机", 0.01, safety_class=SafetyClass.CRISIS),
        ]
    )
    assert ranked[0].assertion_id == "普通"
    assert dict(ranked[1].explain).get("crisis_floor") is None


def test_rerank_explain_keeps_relevance_as_its_own_component():
    ranked = rk.rerank([rk.RerankInput("a", 3.5)])
    parts = dict(ranked[0].explain)
    assert parts["relevance"] == 3.5
    assert ranked[0].score > 3.5  # 证据/时效等加性项


def test_exact_alias_and_evidence_quality_move_scores_predictably():
    baseline = rk.rerank([rk.RerankInput("a", 1.0)])[0].score
    # 别名分两档：条目自己登记的说法才算"用户说出了这条"，概念级别名只点亮子树。
    own = rk.rerank(
        [rk.RerankInput("a", 1.0, exact_alias_hit=True, alias_weight=rk.OWN_ALIAS_WEIGHT)]
    )[0].score
    inherited = rk.rerank(
        [rk.RerankInput("a", 1.0, exact_alias_hit=True, alias_weight=rk.CONCEPT_ALIAS_WEIGHT)]
    )[0].score
    assert own - baseline == pytest.approx(rk.DEFAULT_WEIGHTS.exact_alias)
    assert inherited - baseline == pytest.approx(rk.DEFAULT_WEIGHTS.concept_alias)
    assert own > inherited
    high = rk.rerank([rk.RerankInput("a", 1.0, evidence_quality=EvidenceQuality.HIGH)])[0].score
    low = rk.rerank([rk.RerankInput("a", 1.0, evidence_quality=EvidenceQuality.VERY_LOW)])[0].score
    assert high > low


def test_unpublished_status_is_penalised():
    published = rk.rerank([rk.RerankInput("a", 1.0)])[0].score
    reviewed = rk.rerank([rk.RerankInput("a", 1.0, status=ReviewStatus.REVIEWED)])[0].score
    assert reviewed < published


def test_audience_overlap_scales_with_specificity():
    weights = rk.DEFAULT_WEIGHTS

    def delta(**kwargs) -> float:
        return (
            rk.rerank([rk.RerankInput("a", 1.0, **kwargs)])[0].score
            - rk.rerank([rk.RerankInput("a", 1.0)])[0].score
        )

    full = delta(audience_specificity=2, audience_overlap=2)
    half = delta(audience_specificity=2, audience_overlap=1)
    partial = delta(audience_specificity=0, audience_overlap=1)
    assert full == pytest.approx(weights.audience_match)
    assert half < full
    assert partial < half < full


def test_clinical_query_prefers_care_oriented_applicability():
    professional = rk.rerank(
        [rk.RerankInput("a", 1.0, clinical_query=True, applicability=Applicability.PROFESSIONAL)]
    )[0].score
    background = rk.rerank([rk.RerankInput("a", 1.0, clinical_query=True)])[0].score
    assert professional > background


def _output(doc_id: str, score: float) -> rk.RerankOutput:
    return rk.RerankOutput(doc_id, score, (("relevance", score),))


def test_diversify_caps_per_concept_and_per_source():
    ranked = [_output(f"a{i}", 10.0 - i) for i in range(5)]
    concepts = {doc_id: "同一概念" for doc_id in ("a0", "a1", "a2", "a3", "a4")}
    kept, dropped = rk.diversify(ranked, concepts, {}, limit=5)
    assert [item.assertion_id for item in kept] == ["a0", "a1"]
    assert dropped == ["a2", "a3", "a4"]

    same_source = [_output(f"s{i}", 10.0 - i) for i in range(5)]
    sources = {doc_id: ("同一个来源",) for doc_id in ("s0", "s1", "s2", "s3", "s4")}
    kept, dropped = rk.diversify(same_source, {}, sources, limit=5)
    assert [item.assertion_id for item in kept] == ["s0", "s1", "s2"]
    assert dropped == ["s3", "s4"]


def test_diversify_never_suppresses_crisis_items():
    # 重排后危机条目排在最前，但抑止逻辑仍要放过它：同概念的第三条危机不能被"多样性"挤掉。
    ranked = [_output("危机甲", 9.0), _output("危机乙", 8.0), _output("危机丙", 7.0)]
    concepts = {item.assertion_id: "自杀风险" for item in ranked}
    crisis = frozenset({"危机甲", "危机乙", "危机丙"})
    kept, dropped = rk.diversify(ranked, concepts, {}, crisis_ids=crisis)
    assert [item.assertion_id for item in kept] == ["危机甲", "危机乙", "危机丙"]
    assert dropped == []

    # 同样三条如果不标危机，第三条就会撞上每概念上限 2。
    suppressed, dropped = rk.diversify(ranked, concepts, {})
    assert [item.assertion_id for item in suppressed] == ["危机甲", "危机乙"]
    assert dropped == ["危机丙"]


def test_crisis_items_are_kept_even_beyond_the_limit():
    ranked = [_output(f"a{i}", 10.0 - i) for i in range(3)] + [_output("危机", 1.0)]
    kept, dropped = rk.diversify(ranked, {}, {}, crisis_ids=frozenset({"危机"}), limit=2)
    assert [item.assertion_id for item in kept] == ["a0", "a1", "危机"]
    assert dropped == ["a2"]


def test_diversify_respects_limit_for_ordinary_items():
    ranked = [_output(f"a{i}", 10.0 - i) for i in range(6)]
    kept, dropped = rk.diversify(ranked, {}, {}, limit=3)
    assert len(kept) == 3
    assert dropped == ["a3", "a4", "a5"]


def test_diversify_counts_assertions_per_source_not_citation_repeats():
    # 一条内容常常逐字引同一份来源两三次。按引文次数计数会让它吃掉整条同源配额，
    # 把同一来源下的另一条正确内容挤出依据块（实测在疫苗那条问答上丢的就是正确答案）。
    ranked = [_output("多引条目", 10.0), _output("同源另一条", 9.0), _output("别源条目", 8.0)]
    sources_of = {
        "多引条目": ("WHO高血压", "WHO高血压", "WHO高血压"),
        "同源另一条": ("WHO高血压",),
        "别源条目": ("MedlinePlus",),
    }
    kept, dropped = rk.diversify(ranked, {}, sources_of, limit=3)
    assert [item.assertion_id for item in kept] == ["多引条目", "同源另一条", "别源条目"]
    assert dropped == []

    # 配额本身仍然生效：每来源 3 条，第 4 条同来源引用要抑止。
    four = ranked + [_output("同源第三条", 7.0), _output("同源第四条", 6.0)]
    kept, dropped = rk.diversify(
        four,
        {},
        {**sources_of, "同源第三条": ("WHO高血压",), "同源第四条": ("WHO高血压",)},
        limit=5,
    )
    assert [item.assertion_id for item in kept] == [
        "多引条目",
        "同源另一条",
        "别源条目",
        "同源第三条",
    ]
    assert dropped == ["同源第四条"]


def test_block_worthy_admits_on_relevance_or_on_stronger_evidence():
    # 依据块长度由内容质量决定：只蹭到 bigram 的条目不配占依据位。
    candidates = [
        rk.RerankInput("蹭词条目", 0.05),
        rk.RerankInput("相关条目", 0.25),
        rk.RerankInput("急症条目", 0.02, safety_class=SafetyClass.CRISIS),
        rk.RerankInput("说法命中", 0.02, alias_weight=rk.OWN_ALIAS_WEIGHT),
    ]
    assert rk.block_worthy(candidates, 0.20) == {"相关条目", "急症条目", "说法命中"}


def test_red_flag_suppression_only_trusts_the_assertions_own_wording():
    relief = rk.RerankInput(
        "缓解建议", 0.4, concept="睡眠/呼吸中断", predicate=Predicate.PRECAUTION
    )
    flagged = rk.RerankInput(
        "红旗",
        0.5,
        concept="睡眠/呼吸中断",
        predicate=Predicate.RED_FLAG,
        alias_weight=rk.OWN_ALIAS_WEIGHT,
    )
    assert rk.red_flag_suppressed([flagged, relief]) == {"缓解建议"}

    # 概念级别名会点亮整棵子树，不足以断定用户就是在描述那个危险信号。
    inherited = rk.RerankInput(
        "红旗",
        0.5,
        concept="睡眠/呼吸中断",
        predicate=Predicate.RED_FLAG,
        alias_weight=rk.CONCEPT_ALIAS_WEIGHT,
    )
    assert rk.red_flag_suppressed([inherited, relief]) == set()

    # 用户主动问"怎么减轻打呼"时命中的是缓解建议自己的说法，更不该被压。
    self_said = rk.RerankInput(
        "缓解建议",
        0.4,
        concept="睡眠/呼吸中断",
        predicate=Predicate.PRECAUTION,
        alias_weight=rk.OWN_ALIAS_WEIGHT,
    )
    assert rk.red_flag_suppressed([flagged, self_said]) == set()


def test_governance_bonus_is_scaled_down_when_relevance_is_weak():
    weights = rk.DEFAULT_WEIGHTS
    strong = dict(
        rk.rerank([rk.RerankInput("a", 1.0, evidence_quality=EvidenceQuality.HIGH)])[0].explain
    )
    weak = dict(
        rk.rerank([rk.RerankInput("a", 0.1, evidence_quality=EvidenceQuality.HIGH)])[0].explain
    )
    assert strong["evidence"] == pytest.approx(weights.evidence[EvidenceQuality.HIGH])
    assert weak["evidence"] == pytest.approx(strong["evidence"] * weights.bonus_relevance_floor)


def test_safety_bonuses_are_not_scaled_by_the_floor():
    # 危机置顶与逐字说法命中本身就是相关性证据，缩放它们会让急症条目在弱词面下掉出块。
    crisis = dict(
        rk.rerank([rk.RerankInput("a", 0.05, crisis_query=True, safety_class=SafetyClass.CRISIS)])[
            0
        ].explain
    )
    assert crisis["crisis_floor"] == pytest.approx(rk.DEFAULT_WEIGHTS.crisis_floor)
    alias = dict(
        rk.rerank(
            [rk.RerankInput("a", 0.05, exact_alias_hit=True, alias_weight=rk.OWN_ALIAS_WEIGHT)]
        )[0].explain
    )
    assert alias["exact_alias"] == pytest.approx(rk.DEFAULT_WEIGHTS.exact_alias)
