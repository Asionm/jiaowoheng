"""检索打分：BM25、RRF 融合与规则重排。

全部为纯函数，构建期与查询期共用，且不依赖数据库——这是"检索质量可复现"的前提：
同一份语料 + 同一个查询 + 同一份配置必须给出同一个排序。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.modules.knowledge.domain.models import (
    Applicability,
    EvidenceQuality,
    Predicate,
    ReviewStatus,
    SafetyClass,
    Strategy,
)

# --------------------------------------------------------------------------- 配置

# 条目自己登记的说法（标题/别名）的权重下限。概念级别名继承给子树里的每条断言，
# 权重更低，只能说明"问的是这个概念"，不足以判断"这条就是答案"。
OWN_ALIAS_WEIGHT = 1.0
CONCEPT_ALIAS_WEIGHT = 0.6
# 条目把某个概念写在 related_concepts 里时，该概念的口语说法也适用于它（治理侧的
# "概念已被覆盖"就是这么算的）。权重再低一档：它说明"这条沾到那个概念"，
# 不如 primary 那样"这条就归那个概念"。所有比较都只看是否 >= OWN_ALIAS_WEIGHT，
# 所以降这一档不改变危机豁免与依据块例外，只影响可解释性里的来路标注。
RELATED_ALIAS_WEIGHT = 0.55
# 短于这个长度的别名不做"整块说法出现在问句里"的包含命中：否则"打呼""失眠"
# 这种两三个字会点亮整棵分支，精确命中就失去区分度了。检索侧和自检索门共用，
# 否则门会去探那些本来就不允许包含命中的别名，报出假失败。
ALIAS_MIN_PHRASE = 4


@dataclass(frozen=True, slots=True)
class Bm25Config:
    k1: float = 1.4
    b: float = 0.75


@dataclass(frozen=True, slots=True)
class FusionConfig:
    rrf_k: int = 60
    min_score: float = 0.0
    max_per_concept: int = 2
    max_per_source: int = 3


@dataclass(frozen=True, slots=True)
class RerankWeights:
    crisis_floor: float = 1_000_000.0
    exact_alias: float = 0.42
    # 概念登记的口语说法命中整条子树，只能算"问的是这个概念"，加成要低于条目自己的说法。
    concept_alias: float = 0.15
    concept_path: float = 0.16
    audience_match: float = 0.30
    audience_partial: float = 0.10
    evidence: dict[EvidenceQuality, float] = field(
        default_factory=lambda: {
            EvidenceQuality.HIGH: 0.26,
            EvidenceQuality.MODERATE: 0.16,
            EvidenceQuality.LOW: 0.07,
            EvidenceQuality.VERY_LOW: 0.0,
        }
    )
    intent_predicate: float = 0.20
    intent_scene: float = 0.14
    intent_audience_word: float = 0.10
    freshness_full: float = 0.12
    safety_actionable_when_clinical_query: float = 0.08
    referral_bonus: float = 0.22
    applicability: dict[Applicability, float] = field(
        default_factory=lambda: {
            Applicability.ACTIONABLE: 0.10,
            Applicability.EMERGENCY: 0.12,
            Applicability.PROFESSIONAL: 0.04,
            Applicability.BACKGROUND: 0.0,
        }
    )
    status_reviewed: float = -0.35
    title_bonus: float = 0.10
    # 治理类加成（证据等级、可执行性、时效、场景/意图命中）按文本相关性缩放的下限。
    # 它们回答的是"同样相关时谁更该被引用"，不该把一个几乎不相干的条目送进依据块：
    # 中文 bigram 让任何条目都能蹭到一点分，缩放前 0.48 的加成能把 relevance=0.09 的
    # 条目顶到 relevance=0.21 的真答案前面。安全与说法命中类加成（危机置顶、别名、
    # 概念路径）本身就是相关性证据，不参与缩放。
    bonus_relevance_floor: float = 0.6


DEFAULT_BM25 = Bm25Config()
DEFAULT_FUSION = FusionConfig()
DEFAULT_WEIGHTS = RerankWeights()


# --------------------------------------------------------------------------- BM25


@dataclass(frozen=True, slots=True)
class Bm25Document:
    assertion_id: str
    token_tf: dict[str, int]
    token_count: int


def bm25_score(
    query_tokens: list[str],
    document: Bm25Document,
    idf: dict[str, float],
    average_document_length: float,
    config: Bm25Config = DEFAULT_BM25,
) -> float:
    """Okapi BM25。缺失词元不计分；average_document_length <= 0 时返回 0。"""
    if average_document_length <= 0 or not query_tokens:
        return 0.0
    length = max(document.token_count, 1)
    norm = config.k1 * (1 - config.b + config.b * length / average_document_length)
    total = 0.0
    for token in set(query_tokens):
        frequency = document.token_tf.get(token, 0)
        if frequency <= 0:
            continue
        weight = idf.get(token, 0.0)
        total += weight * (frequency * (config.k1 + 1)) / (frequency + norm)
    return total


def inverse_document_frequencies(df: dict[str, int], document_count: int) -> dict[str, float]:
    """Lucene 风格 IDF，保证非负：ln(1 + (N - df + 0.5) / (df + 0.5))。"""
    if document_count <= 0:
        return {}
    return {
        token: math.log(1 + (document_count - count + 0.5) / (count + 0.5))
        for token, count in df.items()
    }


# --------------------------------------------------------------------------- RRF


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]], rrf_k: int = DEFAULT_FUSION.rrf_k
) -> dict[str, float]:
    """把多路排名合成一个分数。只用秩次，不要求各路分数可比。"""
    fused: dict[str, float] = {}
    for ranking in ranked_lists:
        for position, assertion_id in enumerate(ranking, start=1):
            fused[assertion_id] = fused.get(assertion_id, 0.0) + 1.0 / (rrf_k + position)
    return fused


def coverage_score(
    query_tokens: Sequence[str],
    token_frequencies: Mapping[str, int],
    idf: Mapping[str, float],
    document_count: int,
) -> float:
    """问题里有多少 IDF 权重被这条内容真正覆盖，返回 0..1 的绝对分。

    排名分数是"本次候选集里的相对名次"，最优的那条永远是 1.0，问不出"库里到底有没有"。
    覆盖率按词元的信息量加权：语料里查不到的词元按"只出现在一篇文档里"的最高档计入分母，
    因此越界问题会自己把分数拉下来，不需要另设一套阈值规则。
    """
    unique = list(dict.fromkeys(token for token in query_tokens if token))
    if not unique:
        return 0.0
    unknown = math.log(1 + max(0.0, document_count - 1 + 0.5) / 1.5)
    total = 0.0
    matched = 0.0
    for token in unique:
        weight = idf.get(token)
        weight = unknown if weight is None else max(0.0, weight)
        total += weight
        if token_frequencies.get(token, 0) > 0:
            matched += weight
    return matched / total if total > 0 else 0.0


# --------------------------------------------------------------------------- 重排


@dataclass(slots=True)
class RerankInput:
    assertion_id: str
    score: float
    strategies: tuple[Strategy, ...] = ()
    concept: str = ""
    source_ids: tuple[str, ...] = ()
    safety_class: SafetyClass = SafetyClass.INFORMATIONAL
    predicate: Predicate | None = None
    applicability: Applicability = Applicability.BACKGROUND
    evidence_quality: EvidenceQuality = EvidenceQuality.LOW
    status: ReviewStatus = ReviewStatus.PUBLISHED
    exact_alias_hit: bool = False
    # 命中说法的来头：>=1.0 是条目自己登记的说法（标题/别名），
    # 低于 1.0 是父级概念登记的说法，只代表"问的是这个概念"，不代表这条就是答案。
    alias_weight: float = 0.0
    concept_path_hit: bool = False
    audience_specificity: int = 0
    audience_overlap: int = 0
    predicate_intent: bool = False
    scene_intent: bool = False
    audience_word_intent: bool = False
    referral_target: bool = False
    clinical_query: bool = False
    crisis_query: bool = False
    freshness_ratio: float = 1.0
    title_matched: bool = False


@dataclass(frozen=True, slots=True)
class RerankOutput:
    assertion_id: str
    score: float
    explain: tuple[tuple[str, float], ...]


def rerank(
    candidates: list[RerankInput], weights: RerankWeights = DEFAULT_WEIGHTS
) -> list[RerankOutput]:
    scored: list[RerankOutput] = []
    for item in candidates:
        parts: list[tuple[str, float]] = [("relevance", item.score)]
        # 治理类加成的说服力不能超过文本相关性本身。
        gate = max(weights.bonus_relevance_floor, min(1.0, item.score))
        if item.safety_class is SafetyClass.CRISIS:
            # 危机置顶是给"正在危机中"的提问用的：非危机查询里把危机条目推到一切之上，
            # 等于让"食堂怎么吃"这种问题先看到急救条目，既挤掉真正相关的条目也帮不到人。
            if item.crisis_query:
                parts.append(("crisis_floor", weights.crisis_floor))
        if item.exact_alias_hit:
            if item.alias_weight >= OWN_ALIAS_WEIGHT:
                parts.append(("exact_alias", weights.exact_alias))
            else:
                parts.append(("concept_alias", weights.concept_alias))
        if item.concept_path_hit:
            parts.append(("concept_path", weights.concept_path))
        if item.audience_specificity > 0 and item.audience_overlap > 0:
            ratio = item.audience_overlap / max(1, item.audience_specificity)
            parts.append(("audience_match", weights.audience_match * ratio * gate))
        elif item.audience_overlap > 0:
            parts.append(
                ("audience_partial", weights.audience_partial * item.audience_overlap * gate)
            )
        parts.append(("evidence", weights.evidence.get(item.evidence_quality, 0.0) * gate))
        if item.predicate_intent:
            parts.append(("intent_predicate", weights.intent_predicate * gate))
        if item.scene_intent:
            parts.append(("intent_scene", weights.intent_scene * gate))
        if item.audience_word_intent:
            parts.append(("intent_audience", weights.intent_audience_word * gate))
        if item.referral_target:
            parts.append(("referral", weights.referral_bonus * gate))
        if item.clinical_query and item.applicability in (
            Applicability.PROFESSIONAL,
            Applicability.EMERGENCY,
        ):
            parts.append(("care_oriented", weights.safety_actionable_when_clinical_query * gate))
        freshness = max(0.0, min(1.0, item.freshness_ratio))
        parts.append(("freshness", weights.freshness_full * freshness * gate))
        parts.append(("applicability", weights.applicability.get(item.applicability, 0.0) * gate))
        if item.status is ReviewStatus.REVIEWED:
            parts.append(("not_published", weights.status_reviewed))
        if item.title_matched:
            parts.append(("title", weights.title_bonus))
        scored.append(RerankOutput(item.assertion_id, sum(v for _, v in parts), tuple(parts)))
    scored.sort(key=lambda o: (-o.score, o.assertion_id))
    return scored


def red_flag_suppressed(candidates: Sequence[RerankInput]) -> set[str]:
    """返回应当从依据块里剔除的"减症自助"条目 id。

    同一概念下，红旗条目被**自己登记的说法**逐字命中，说明提问就是在描述那个危险信号
    （"打着打着没声音""猛吸一口气"）。这时把"侧卧能减轻打呼"这类缓解建议一起给出去，
    等于替用户准备了推迟评估的理由。只认条目自己的说法：概念级别名会点亮整棵子树，
    用它判断等于永远认为用户在问红旗；用户主动问"怎么减轻打呼"时命中的也是缓解
    建议自己的别名，更不该被压。
    """
    flagged = {
        item.concept
        for item in candidates
        if item.predicate is Predicate.RED_FLAG
        and item.alias_weight >= OWN_ALIAS_WEIGHT
        and item.concept
    }
    if not flagged:
        return set()
    return {
        item.assertion_id
        for item in candidates
        if item.concept in flagged
        and item.predicate in (Predicate.PRECAUTION, Predicate.RECOMMEND, Predicate.PROCEDURE)
        and item.alias_weight < OWN_ALIAS_WEIGHT
        and item.safety_class is not SafetyClass.CRISIS
    }


def block_worthy(items: Sequence[RerankInput], min_relevance: float) -> set[str]:
    """依据块该收哪些条目：只凭 bigram 蹭上的"治理优等生"不配占依据位。

    依据块长度过去由 limit 决定，于是第 4 位以后全是 relevance≈0.1 的条目：它们的
    证据等级、可执行性、时效都一样好，就靠这点词面重叠排进来，把回答的语感带偏，
    还能把"居家观察分界"这类不该出现在急症提问里的条目塞进块。改成由内容质量决定
    长度：文本相关性达标才进块。
    危机条目与说法逐字命中的条目例外——它们的价值不来自词面重叠，漏掉才是事故。
    """
    return {
        item.assertion_id
        for item in items
        if item.score >= min_relevance
        or item.safety_class is SafetyClass.CRISIS
        or item.alias_weight >= OWN_ALIAS_WEIGHT
    }


def diversify(
    ranked: list[RerankOutput],
    concept_of: dict[str, str],
    sources_of: dict[str, tuple[str, ...]],
    crisis_ids: frozenset[str] = frozenset(),
    config: FusionConfig = DEFAULT_FUSION,
    limit: int = 6,
) -> tuple[list[RerankOutput], list[str]]:
    """同概念与同源抑止，返回保留项与被丢弃项的 id。

    危机条目不参与抑止：安全信息必须出现，不能被"多样性"挤掉。
    """
    kept: list[RerankOutput] = []
    dropped: list[str] = []
    concept_count: dict[str, int] = {}
    source_count: dict[str, int] = {}
    for item in ranked:
        exempt = item.assertion_id in crisis_ids
        # 同源配额数的是"引这份来源的条目有几条"，不是引文出现了几次：一条内容常常逐字引
        # 同一份来源两三次，按引文计数会把同域的另一条正确内容挤出去。
        concept = concept_of.get(item.assertion_id, "")
        sources = tuple(dict.fromkeys(sources_of.get(item.assertion_id, ())))
        if not exempt and len(kept) >= limit:
            dropped.append(item.assertion_id)
            continue
        if not exempt and concept and concept_count.get(concept, 0) >= config.max_per_concept:
            dropped.append(item.assertion_id)
            continue
        if (
            not exempt
            and sources
            and max((source_count.get(s, 0) for s in sources), default=0) >= config.max_per_source
        ):
            dropped.append(item.assertion_id)
            continue
        kept.append(item)
        if concept:
            concept_count[concept] = concept_count.get(concept, 0) + 1
        for source in sources:
            source_count[source] = source_count.get(source, 0) + 1
    return kept, dropped
