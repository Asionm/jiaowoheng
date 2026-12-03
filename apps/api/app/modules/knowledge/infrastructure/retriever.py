"""混合检索：四路候选 → BM25 排序 → RRF 融合 → 规则重排 → 多样性抑止。

四路各自负责一种"用户可能怎么说"：
  exact      本体别名逐字命中（"睡前刷手机"这类成句口语）
  lexical    中文 bigram / 拉丁整词重叠（召回主力）
  structural 概念路径前缀，命中一个概念即覆盖其子树
  fuzzy      pg_trgm 相似，兜住错别字与半截词

只用秩次做 RRF 融合，因此各路分数不可比并不是问题；融合分数再按本次最优值
归一化后才进入重排，让"文本相关性"与"规则加成"在同一量级上博弈，而不是被
加成淹没。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from time import perf_counter
from typing import Any

from psycopg import Connection

from app.modules.knowledge.domain.errors import RetrievalError
from app.modules.knowledge.domain.models import (
    Applicability,
    HitSource,
    RetrievalHit,
    RetrievalQuery,
    RetrievalResult,
    ReviewStatus,
    SafetyClass,
    Strategy,
)
from app.modules.knowledge.domain.query import (
    QueryIntent,
    apply_anchors,
    expand_terms,
    understand,
)
from app.modules.knowledge.domain.ranking import (
    DEFAULT_BM25,
    DEFAULT_FUSION,
    DEFAULT_WEIGHTS,
    OWN_ALIAS_WEIGHT,
    Bm25Config,
    Bm25Document,
    FusionConfig,
    RerankInput,
    RerankOutput,
    RerankWeights,
    block_worthy,
    bm25_score,
    coverage_score,
    diversify,
    reciprocal_rank_fusion,
    red_flag_suppressed,
    rerank,
)
from app.modules.knowledge.domain.tokenization import normalize, query_tokens
from app.modules.knowledge.infrastructure import repository as repo

# 危机求助路径：命中危机词时无论排序如何都必须出现（设计文档 §7）。
CRISIS_BRANCH = "care-navigation/emergency-crisis-lines"
# 没有词法分数的候选（别名/概念/模糊路）最多能拿到的文本相关度。
OFF_ROUTE_RELEVANCE = 0.45
EXPLAIN_PARTS = 4


@dataclass(frozen=True, slots=True)
class RetrievalConfig:
    exact_limit: int = 20
    lexical_limit: int = 60
    structural_limit: int = 30
    fuzzy_limit: int = 25
    candidate_budget: int = 150
    # 覆盖率是"提问里有多少信息量被这条内容真正接住"，但它对匹配不到的词元按最高档计分母，
    # 中文二元切分下跨词边界的词元永远匹配不到，所以它只作为"两个弱信号之一"参与缺口判断。
    # 阈值来自实测取舍曲线（泄漏×2+误杀 最小）：0.26 配词法信息量 1.32 时误杀 86→6、
    # 越界判对仍留 26/32。
    gap_coverage: float = 0.26
    # 最强候选的 BM25 / 提问词元数：不罚匹配不到的词元，补覆盖率对口语提问的那一刀。
    gap_lexical_mass: float = 1.32
    # 依据块的文本相关性门槛（按本次最优值缩放后）。实测 0.15 forbidden=0.007、0.20~0.28
    # forbidden=0 且 pass=1.000、0.32 起反而掉回 0.007；recall@6 在 0.20 是 0.726，
    # 再往上只把块缩短（块长 6.7→5.7→4.2）不换来命中。取 0.20：挡住蹭 bigram 的无关条目，
    # 又保留"宁可多给一条依据"的余量。
    block_min_relevance: float = 0.20
    # 非危机提问里，危机兜底条目至少留几条才不许被挪走。
    crisis_min_usable: int = 3
    widen_structural_below: int = 4
    bm25: Bm25Config = DEFAULT_BM25
    fusion: FusionConfig = DEFAULT_FUSION
    weights: RerankWeights = DEFAULT_WEIGHTS


@dataclass(slots=True)
class CandidateRoutes:
    routes: dict[Strategy, list[str]] = field(default_factory=dict)
    concepts: tuple[str, ...] = ()
    # 精确别名命中的权重（条目自己的说法 >=1.0，概念继承的说法更低）。
    alias_weights: dict[str, float] = field(default_factory=dict)

    def ordered_ids(self) -> list[str]:
        return list(dict.fromkeys(sum(self.routes.values(), [])))

    def hit_count(self) -> int:
        return sum(len(ranking) for ranking in self.routes.values())


class HybridRetriever:
    def __init__(self, conn: Connection, config: RetrievalConfig | None = None):
        self._conn = conn
        self._config = config or RetrievalConfig()

    def search(self, query: RetrievalQuery) -> RetrievalResult:
        started = perf_counter()
        version = repo.active_version(self._conn)
        if version is None:
            raise RetrievalError("知识库尚未构建生效，无法给出有依据的回答")
        documents, average_length = repo.fetch_document_stats(self._conn)
        if documents == 0:
            raise RetrievalError("知识库索引为空，无法给出有依据的回答")

        intent = apply_anchors(
            understand(query.text),
            predicates=query.predicates,
            scenes=query.scenes,
            audience=query.audience,
        )
        tokens = query_tokens(query.text)
        routes = self._routes(query, intent, tokens, version)
        ids = routes.ordered_ids()[: self._config.candidate_budget]
        if not ids:
            return self._result(query, routes, intent, [], [], version, started, gap=True)

        rows = repo.fetch_assertion_rows(self._conn, ids)
        index_rows = repo.fetch_index_rows(self._conn, ids)
        citation_rows = repo.fetch_citation_rows(self._conn, ids)
        source_rows = repo.fetch_source_rows(self._conn, _source_ids(citation_rows))
        idf = repo.fetch_idf(self._conn, tokens)
        strategies_of = strategies_by_id(routes.routes)

        lexical_scores = {
            assertion_id: bm25_score(
                tokens,
                Bm25Document(
                    assertion_id=assertion_id,
                    token_tf=_frequencies(index_rows[assertion_id]["token_tf"]),
                    token_count=int(index_rows[assertion_id]["token_count"]),
                ),
                idf,
                average_length,
                self._config.bm25,
            )
            for assertion_id in routes.routes.get(Strategy.LEXICAL, [])
            if assertion_id in index_rows
        }
        if lexical_scores:
            # SQL 里的词元重叠只用于截断，真正的词法排序在这里用 BM25 完成。
            routes.routes[Strategy.LEXICAL] = sorted(
                routes.routes[Strategy.LEXICAL],
                key=lambda assertion_id: (-lexical_scores.get(assertion_id, 0.0), assertion_id),
            )

        fused = reciprocal_rank_fusion(
            [ranking for ranking in routes.routes.values() if ranking],
            self._config.fusion.rrf_k,
        )
        best = max(fused.values(), default=0.0) or 1.0
        best_lexical = max(lexical_scores.values(), default=0.0)

        def relevance(assertion_id: str) -> float:
            # 文本相关用 BM25 的绝对量（IDF 全库共用，跨文档可比），只按本次最优缩放到 0..1。
            # 融合分不能当相关性：它是秩次倒数归一化的结果，本次第一条永远是 1.0，
            # 前十名彼此相差不到 10%，等于把排序权全交给证据等级、可执行性这些小加成。
            lexical = lexical_scores.get(assertion_id)
            if lexical is not None and best_lexical > 0:
                return min(1.0, lexical / best_lexical)
            # 只从别名/概念/模糊路进来的候选没有词法分数，给一个上限更低的秩次分：
            # 允许它出现在结果里，但不许盖掉真正的文本匹配。
            return OFF_ROUTE_RELEVANCE * fused[assertion_id] / best

        needle = normalize(query.text)
        candidates = [
            _rerank_input(
                assertion_id=assertion_id,
                row=rows[assertion_id],
                relevance=relevance(assertion_id),
                strategies=strategies_of.get(assertion_id, []),
                citation_rows=citation_rows.get(assertion_id, []),
                intent=intent,
                needle=needle,
                alias_weight=routes.alias_weights.get(assertion_id, 0.0),
            )
            for assertion_id in ids
            if assertion_id in rows
        ]
        # 依据块由内容质量决定长度：低相关且不靠说法/危机进来的候选不进块。
        worthy = block_worthy(candidates, self._config.block_min_relevance)
        if worthy:
            candidates = [item for item in candidates if item.assertion_id in worthy]
        # 红旗描述压住减症建议：先筛候选，再排布，最后才做多样性抑止。
        suppressed = sorted(red_flag_suppressed(candidates))
        if suppressed:
            candidates = [item for item in candidates if item.assertion_id not in set(suppressed)]
        ranked = rerank(candidates, self._config.weights)
        concept_of = {key: rows[key]["primary_concept"] for key in rows}
        sources_of = {
            key: tuple(row["source_id"] for row in citations)
            for key, citations in citation_rows.items()
        }
        # 非危机提问里，蹭词的危机条目只做兜底，不当填充。
        # 这一步必须排在多样性抑止之前：危机条目不参与抑止，先让它们在块里占位、把同源配额
        # 花掉，再事后挪走，等于顺手把真正回答提问的同源条目也挤了出去（实测"体检写着135/85，
        # 我是不是高血压了"里，两条"高血压危象"就是这样顶掉了"血压两个数字的含义与分类区间"）。
        # 判据"块里够几条可用依据"用不给危机豁免的那一遍抑止来量。
        # 说了症状的提问不算"非危机"：188/125 伴头痛这种写法命中不了危机词，
        # 但把急症条目挪走正好抹掉了这条查询最需要的内容。
        trial, _ = diversify(
            ranked,
            concept_of=concept_of,
            sources_of=sources_of,
            config=self._config.fusion,
            limit=query.limit,
        )
        crisis_fillers = (
            set()
            if intent.is_medical_oriented
            else _crisis_fillers(candidates, trial, self._config.crisis_min_usable)
        )
        if crisis_fillers:
            candidates = [item for item in candidates if item.assertion_id not in crisis_fillers]
            ranked = [item for item in ranked if item.assertion_id not in crisis_fillers]
        kept, dropped = diversify(
            ranked,
            concept_of=concept_of,
            sources_of=sources_of,
            crisis_ids=frozenset(
                item.assertion_id for item in candidates if item.safety_class is SafetyClass.CRISIS
            ),
            config=self._config.fusion,
            limit=query.limit,
        )
        hits = [_hit(item, rows, citation_rows, source_rows, strategies_of) for item in kept]
        # 缺口判断要用两个绝对信号，且都弱才算没答案：
        #   coverage —— 提问的信息量有多少被一条内容真正接住。它对匹配不到的词元按最高档
        #     计分母，而中文只切二元组，跨词边界的词元（刚在、还想、点纤）在任何文档里都
        #     不可能出现，于是口语提问会被系统性误杀（实测：单用它时 9/116 条正常提问被判成缺口）。
        #   lexical_mass —— 最强候选的 BM25 / 提问词元数，不罚匹配不到的词元，专门补覆盖率的这一刀。
        # 取全体候选的最大值，而不是只取留下的前几条——多样性抑止掉的那条可能正是答案。
        coverage = max(
            (
                coverage_score(
                    tokens,
                    _frequencies(row["token_tf"]),
                    idf,
                    documents,
                )
                for row in index_rows.values()
            ),
            default=0.0,
        )
        lexical_mass = max(lexical_scores.values(), default=0.0) / max(
            1, len(dict.fromkeys(tokens))
        )
        # 两类提问不看这些分数：说了危机或症状的必须给出求助与红旗条目（判成缺口等于把
        # 急症提示吞掉）；条目自己登记的说法被用户说出来时，这就是"库里有这条"的直接证据，
        # 词面覆盖率再低也不该说没有。
        # 概念锚点不算豁免，无论来自文本还是调用方：本体登记"代谢当量"这个词，只说明
        # 这个概念有落点，不说明任何问到它的句子都有依据（实测：文本匹配到概念就豁免时，
        # eval-nut-g07 `清真食堂的认证靠谱吗`、eval-act-g02 `代谢当量 MET 怎么用…` 两条
        # 越界提问立刻变成"有依据"）。锚点因此只改召回，不改覆盖判定。
        own_said = max(routes.alias_weights.values(), default=0.0) >= OWN_ALIAS_WEIGHT
        coverage_exempt = intent.is_medical_oriented or own_said
        gap = not hits or (
            coverage < self._config.gap_coverage
            and lexical_mass < self._config.gap_lexical_mass
            and not coverage_exempt
        )
        return self._result(
            query,
            routes,
            intent,
            hits,
            list(dropped),
            version,
            started,
            gap,
            suppressed,
            coverage,
            lexical_mass,
            own_said,
        )

    # ------------------------------------------------------------------ 候选路
    def _routes(
        self, query: RetrievalQuery, intent: QueryIntent, tokens: list[str], version: str
    ) -> CandidateRoutes:
        terms = expand_terms(query.text)
        needle = normalize(query.text)
        concepts = list(
            dict.fromkeys([*repo.fetch_alias_concepts(self._conn, terms, needle), *query.concepts])
        )
        routes: dict[Strategy, list[str]] = {}
        hits = repo.fetch_alias_hits(self._conn, terms, needle)
        exact = list(hits)[: self._config.exact_limit]
        alias_weights = {assertion_id: hits[assertion_id] for assertion_id in exact}
        if exact:
            routes[Strategy.EXACT] = exact
        lexical = repo.fetch_lexical_candidates(
            self._conn, tokens, version, self._config.lexical_limit
        )
        if lexical:
            routes[Strategy.LEXICAL] = lexical
        prefixes = _prefixes(concepts, len(exact) + len(lexical), self._config)
        structural = repo.fetch_structural_candidates(
            self._conn, prefixes, version, self._config.structural_limit
        )
        if structural:
            routes[Strategy.STRUCTURAL] = structural
        if routes and sum(len(ranking) for ranking in routes.values()) < 5:
            fuzzy = repo.fetch_fuzzy_candidates(
                self._conn, normalize(query.text), version, self._config.fuzzy_limit
            )
            if fuzzy:
                routes[Strategy.FUZZY] = fuzzy
        if intent.crisis:
            rescue = repo.fetch_structural_candidates(
                self._conn, [CRISIS_BRANCH], version, self._config.exact_limit
            )
            if rescue:
                routes[Strategy.STRUCTURAL] = [*rescue, *routes.get(Strategy.STRUCTURAL, [])]
        return CandidateRoutes(routes=routes, concepts=tuple(concepts), alias_weights=alias_weights)

    # ------------------------------------------------------------------ 结果
    def _result(
        self,
        query: RetrievalQuery,
        routes: CandidateRoutes,
        intent: QueryIntent,
        hits: list[RetrievalHit],
        dropped: list[str],
        version: str,
        started: float,
        gap: bool,
        suppressed: Sequence[str] = (),
        coverage: float = 0.0,
        lexical_mass: float = 0.0,
        own_said: bool = False,
    ) -> RetrievalResult:
        notes: list[str] = []
        if gap:
            notes.append(
                "没有达到置信阈值的条目，按知识缺口处理"
                f"（覆盖率 {coverage:.3f}<{self._config.gap_coverage}，"
                f"词法信息量 {lexical_mass:.3f}<{self._config.gap_lexical_mass}）"
            )
            if hits:
                # 缺口就是"这次没有依据"：候选只能留在诊断字段里，不能继续作为可引用命中返回。
                # 否则工具与提示层会把最不相干的条目当依据写进回答——这是知识库最伤信任的失败方式。
                near = [hit.assertion.assertion_id for hit in hits]
                notes.append("缺口候选（仅供排查，不作为依据）：" + ", ".join(near[:3]))
                dropped = [*dropped, *near]
                hits = []
        if intent.crisis:
            notes.append("命中危机信号，已强制纳入求助路径")
        if dropped:
            notes.append(f"多样性抑止丢弃 {len(dropped)} 条同概念/同源结果")
        if suppressed:
            notes.append(
                "提问里逐字出现了红旗描述，已抑制同概念的减症自助条目："
                + ", ".join(list(suppressed)[:3])
            )
        if routes.concepts:
            notes.append("概念锚点：" + ", ".join(routes.concepts[:3]))
        return RetrievalResult(
            query=query.text,
            hits=hits,
            strategies=tuple(strategy for strategy in routes.routes),
            concepts=routes.concepts,
            gap=gap,
            truncated=bool(dropped),
            dropped=tuple(dropped),
            corpus_version=version,
            latency_ms=int((perf_counter() - started) * 1000),
            crisis_present=any(hit.assertion.safety_class.value == "crisis" for hit in hits),
            notes=tuple(notes),
        )


# --------------------------------------------------------------------------- 组装


def strategies_by_id(routes: dict[Strategy, list[str]]) -> dict[str, list[Strategy]]:
    out: dict[str, list[Strategy]] = {}
    for strategy, ranking in routes.items():
        for assertion_id in ranking:
            out.setdefault(assertion_id, []).append(strategy)
    return out


def _frequencies(raw: object) -> dict[str, int]:
    if isinstance(raw, dict):
        return {str(key): int(value) for key, value in raw.items()}
    return {}


def _source_ids(citation_rows: dict[str, list[dict[str, Any]]]) -> list[str]:
    return list(dict.fromkeys(row["source_id"] for rows in citation_rows.values() for row in rows))


def _prefixes(concepts: list[str], strong_hits: int, config: RetrievalConfig) -> list[str]:
    """别名命中的概念太少时向上扩到所在分支，让整棵子树参与召回。"""
    if not concepts:
        return []
    prefixes = list(concepts)
    if strong_hits < config.widen_structural_below:
        prefixes.extend(slug.rsplit("/", 1)[0] for slug in concepts if "/" in slug)
    return list(dict.fromkeys(prefixes))


def _crisis_fillers(
    candidates: Sequence[RerankInput],
    usable: Sequence[RerankOutput],
    min_usable: int = 3,
) -> set[str]:
    """块里已经有足够可用条目时，把没被说法命中的危机条目整个挪出去。

    求助类条目写得泛（"出现这些信号要马上联系…"），中文 bigram 很容易让它蹭进无关提问的尾部，
    既占依据位又把回答带向说教。判据看 `usable`——那是**不给危机豁免**跑出来的块，回答的是
    "这一问本身接住了几条依据"；豁免过的那一遍会把可用条目算少，而只数块内的危机条目又会漏掉
    排在块尾、照样靠豁免进来的那几条。说出危机说法的提问走 crisis_floor、说出症状的提问在调用处
    就不进这里：后者把急症条目留在块里，比腾出依据位重要。
    """
    piggyback = {
        item.assertion_id
        for item in candidates
        if item.safety_class is SafetyClass.CRISIS and item.alias_weight < OWN_ALIAS_WEIGHT
    }
    if not piggyback:
        return set()
    if len([item for item in usable if item.assertion_id not in piggyback]) < min_usable:
        return set()
    return piggyback


def _rerank_input(
    *,
    assertion_id: str,
    row: dict[str, Any],
    relevance: float,
    strategies: list[Strategy],
    citation_rows: list[dict[str, Any]],
    intent: QueryIntent,
    needle: str,
    alias_weight: float = 0.0,
) -> RerankInput:
    audience = repo.load_json(row.get("audience"))
    overlap = sum(
        1
        for dimension, value in audience.items()
        if value and getattr(intent.audience, dimension, None) == value
    )
    scenes = tuple(row.get("scenes") or ())
    title = normalize(row["title"])
    return RerankInput(
        assertion_id=assertion_id,
        score=relevance,
        strategies=tuple(strategies),
        concept=row["primary_concept"],
        source_ids=tuple(dict.fromkeys(citation["source_id"] for citation in citation_rows)),
        safety_class=SafetyClass(row["safety_class"]),
        predicate=repo.predicate_of(row),
        applicability=Applicability(row["applicability"]),
        evidence_quality=repo.evidence_quality(row),
        status=ReviewStatus(row["status"]),
        exact_alias_hit=Strategy.EXACT in strategies,
        alias_weight=alias_weight,
        concept_path_hit=Strategy.STRUCTURAL in strategies,
        audience_specificity=len([value for value in audience.values() if value]),
        audience_overlap=overlap,
        predicate_intent=repo.predicate_of(row) in intent.predicates,
        scene_intent=bool(set(scenes) & set(intent.scenes)),
        audience_word_intent=any(word in needle for word in intent.audience_words),
        referral_target=bool(row["requires_referral"]) and intent.is_medical_oriented,
        clinical_query=intent.is_medical_oriented,
        crisis_query=intent.crisis,
        freshness_ratio=_freshness(row.get("stale_after")),
        title_matched=bool(title and title in needle),
    )


def _freshness(stale_after: object) -> float:
    """过期只降权不剔除：过期知识仍比"没有依据"更可信，但必须降序。"""
    if stale_after in (None, ""):
        return 1.0
    try:
        deadline = date.fromisoformat(str(stale_after)[:10])
    except ValueError:
        return 1.0
    return 0.35 if deadline < date.today() else 1.0


def _hit(
    item: RerankOutput,
    rows: dict[str, dict[str, Any]],
    citation_rows: dict[str, list[dict[str, Any]]],
    source_rows: dict[str, dict[str, Any]],
    strategies_of: dict[str, list[Strategy]],
) -> RetrievalHit:
    assertion_id = item.assertion_id
    citations = [repo.citation_from_row(row) for row in citation_rows.get(assertion_id, [])]
    assertion = repo.assertion_from_row(rows[assertion_id], citations)
    sources = tuple(
        HitSource(**source_rows[citation.source_id])
        for citation in citations
        if citation.source_id in source_rows
    )
    return RetrievalHit(
        assertion=assertion,
        score=item.score,
        strategies=tuple(strategies_of.get(assertion_id, [])),
        sources=sources,
        reason=_reason(item.explain),
        explain=item.explain,
    )


def _reason(explain: tuple[tuple[str, float], ...]) -> str:
    """把加成项写成人能读懂的一句话，供"为什么给我这条"的界面与测试断言使用。"""
    labels = {
        "relevance": "文本相关",
        "crisis_floor": "危机优先级",
        "exact_alias": "术语精确命中",
        "concept_path": "概念路径命中",
        "audience_match": "人群匹配",
        "audience_partial": "人群部分匹配",
        "evidence": "证据等级",
        "intent_predicate": "意图匹配",
        "intent_scene": "场景匹配",
        "intent_audience": "人群词命中",
        "referral": "需要转介",
        "care_oriented": "就医取向",
        "freshness": "时效",
        "applicability": "可执行性",
        "not_published": "未发布降权",
        "title": "标题命中",
    }
    parts = [
        f"{labels.get(name, name)}+{value:.2f}"
        for name, value in explain[:EXPLAIN_PARTS]
        if name != "relevance" or value > 0
    ]
    return "、".join(parts) or "规则排序"
