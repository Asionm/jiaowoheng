"""知识体系的值对象与枚举。

纯领域层：不依赖 Web 框架、数据库或第三方 SDK。
设计依据见 docs/11-knowledge-system.md。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

# --------------------------------------------------------------------------- 枚举


class Predicate(StrEnum):
    DEFINITION = "definition"
    MECHANISM = "mechanism"
    RECOMMEND = "recommend"
    LIMIT = "limit"
    REFERENCE_RANGE = "reference_range"
    RISK_FACTOR = "risk_factor"
    PROTECTIVE_FACTOR = "protective_factor"
    MYTH_BUSTER = "myth_buster"
    PROCEDURE = "procedure"
    SELF_CHECK = "self_check"
    RED_FLAG = "red_flag"
    REFERRAL = "referral"
    EXPECTATION = "expectation"
    COMPARISON = "comparison"
    PRECAUTION = "precaution"
    CONTRAINDICATION = "contraindication"


class SafetyClass(StrEnum):
    INFORMATIONAL = "informational"
    SELF_CARE = "self-care"
    CAUTION = "caution"
    CLINICAL = "clinical"
    CRISIS = "crisis"


class Applicability(StrEnum):
    ACTIONABLE = "actionable"
    PROFESSIONAL = "professional"
    BACKGROUND = "background"
    EMERGENCY = "emergency"


class EvidenceQuality(StrEnum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    VERY_LOW = "very-low"


class EvidenceDirection(StrEnum):
    CONSISTENT = "consistent"
    MIXED = "mixed"
    LIMITED = "limited"
    CONTRADICTORY = "contradictory"


class RecommendationStrength(StrEnum):
    STRONG = "strong"
    CONDITIONAL = "conditional"
    NOT_A_RECOMMENDATION = "not-a-recommendation"


class EvidenceClass(StrEnum):
    GUIDELINE = "guideline"
    SYSTEMATIC_REVIEW = "systematic-review"
    RCT = "rct"
    COHORT_STUDY = "cohort-study"
    CONSENSUS_STATEMENT = "consensus-statement"
    REFERENCE_DATABASE = "reference-database"
    AUTHORITATIVE_WEBSITE = "authoritative-website"
    REGISTRY_SURVEILLANCE = "registry-surveillance"
    SINGLE_STUDY = "single-study"
    TRADITIONAL_MEDICAL_TEXT = "traditional-medical-text"


class LicenseClass(StrEnum):
    PUBLIC_DOMAIN = "public-domain"
    OPEN_LICENSE = "open-license"
    REFERENCE_ONLY = "reference-only"
    RESTRICTED = "restricted"


class RelationKind(StrEnum):
    RELATED_TO = "related_to"
    REDUCES_RISK = "reduces_risk"
    WORSENS = "worsens"
    CONTRADICTS = "contradicts"
    REQUIRES_REFERRAL = "requires_referral"
    ASSESSED_BY = "assessed_by"
    INTERACTS_WITH = "interacts_with"


class ReviewStatus(StrEnum):
    DRAFT = "draft"
    REVIEWED = "reviewed"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"


class Strategy(StrEnum):
    EXACT = "exact"
    LEXICAL = "lexical"
    STRUCTURAL = "structural"
    FUZZY = "fuzzy"
    SEMANTIC = "semantic"


# --------------------------------------------------------------------------- 概念层


@dataclass(frozen=True, slots=True)
class Concept:
    slug: str
    parent_slug: str | None
    level: int
    path: str
    title_zh: str
    title_en: str | None = None
    aliases: tuple[str, ...] = ()
    safety_class: SafetyClass = SafetyClass.INFORMATIONAL
    sort: int = 0

    @property
    def is_leaf(self) -> bool:
        return self.level == 3


@dataclass(frozen=True, slots=True)
class ConceptRelation:
    kind: RelationKind
    from_slug: str
    to_slug: str
    note: str | None = None


# --------------------------------------------------------------------------- 来源层


@dataclass(frozen=True, slots=True)
class Source:
    source_id: str
    publisher: str
    publisher_slug: str
    title: str
    url: str
    license: str
    license_class: LicenseClass
    evidence_class: EvidenceClass
    credibility_tier: int
    accessed_at: str
    language: str = "en"
    http_status: int | None = None
    content_type: str | None = None
    raw_path: str | None = None
    extracted_path: str | None = None
    sha256: str | None = None
    bytes: int | None = None
    topics: tuple[str, ...] = ()
    status: str = "ok"
    status_note: str | None = None
    recheck_after: str | None = None
    anchor_count: int = 0


@dataclass(frozen=True, slots=True)
class ExcerptSection:
    source_id: str
    locator: str
    heading: str
    body: str
    body_sha256: str
    ordinality: int


# --------------------------------------------------------------------------- 断言层


@dataclass(frozen=True, slots=True)
class Citation:
    source_id: str
    locator: str
    quote: str
    note: str | None = None


@dataclass(frozen=True, slots=True)
class Quantity:
    """带单位与区间的事实量。区间下限不得大于上限，由构建期校验保证。"""

    value: float | None = None
    low: float | None = None
    high: float | None = None
    unit: str | None = None
    basis: str | None = None
    comparison: str | None = None

    def interval(self) -> tuple[float, float] | None:
        if self.low is not None and self.high is not None:
            return (self.low, self.high)
        if self.value is not None:
            return (self.value, self.value)
        return None


# 人群切面的受控取值：语料登记、口语词表、检索工具参数都以这一张表为准。
# 检索侧按「维度＋取值」全等比对，取值写错的切面既不报错也永远不会命中——静默失效比编译
# 失败难查得多，所以取值和它的中文读法都只在这里登记一次。
AUDIENCE_VALUES: dict[str, dict[str, str]] = {
    "age_band": {"6-17": "6~17 岁", "65+": "65 岁以上"},
    "sex": {"female": "女性", "male": "男性"},
    "cycle_phase": {"menstruation": "经期", "dysmenorrhoea": "痛经"},
    "diet": {"vegetarian": "素食", "vegan": "纯素"},
    "training_level": {"beginner": "新手"},
    "pregnancy": {"pregnant": "孕期"},
    "lactation": {"breastfeeding": "哺乳期"},
    "bmi_class": {},
    "condition": {
        "diabetes": "糖尿病",
        "hypertension": "高血压",
        "anaemia": "贫血",
        "asthma": "哮喘",
        "thyroid-disorder": "甲状腺问题",
    },
}


def normalize_audience(values: Mapping[str, object]) -> dict[str, str]:
    """把 {维度: 取值} 收成规范化的切面，写错的维度与取值当场报错。

    三处入口（语料登记、评测标注、检索参数）都走这里：切面靠全等比对命中，
    一个拼错的取值不会报错、只会永远检不到，比编译失败难查得多。
    """
    unknown = set(values) - set(AUDIENCE_VALUES)
    if unknown:
        raise ValueError(f"人群维度不认识：{sorted(unknown)}；可用维度 {sorted(AUDIENCE_VALUES)}")
    normalized: dict[str, str] = {}
    for dimension, raw in values.items():
        value = str(raw).strip() if raw not in (None, "") else ""
        if not value:
            continue
        allowed = AUDIENCE_VALUES[dimension]
        if value not in allowed:
            raise ValueError(
                f"audience.{dimension} 的取值 {value!r} 不在受控词表里，"
                f"可写：{sorted(allowed) or '（这一维度还没有登记过取值）'}"
            )
        normalized[dimension] = value
    return normalized


@dataclass(frozen=True, slots=True)
class Audience:
    age_band: str | None = None
    sex: str | None = None
    cycle_phase: str | None = None
    diet: str | None = None
    training_level: str | None = None
    pregnancy: str | None = None
    lactation: str | None = None
    bmi_class: str | None = None
    condition: str | None = None

    def is_unrestricted(self) -> bool:
        return all(getattr(self, name) is None for name in self.__dataclass_fields__)

    def facets(self) -> tuple[tuple[str, str], ...]:
        """已登记的 (维度, 取值)，按维度声明顺序。"""
        return tuple(
            (name, str(value))
            for name in self.__dataclass_fields__
            if (value := getattr(self, name)) is not None
        )

    def labelled(self) -> tuple[tuple[str, str, str], ...]:
        """(维度, 取值, 中文读法)，按维度声明顺序。

        取值不在词表里就整个跳过这一条：库里存的是各语料版本各自的切面，词表改过写法
        （`age_band` 的"老年"→`65+`）之后，回滚激活指到旧版本是正常操作。旧切面宁可少
        显示一个标记，也不能让依据层渲染时抛 KeyError 把整条回答打挂。
        """
        return tuple(
            (dimension, value, AUDIENCE_VALUES[dimension][value])
            for dimension, value in self.facets()
            if value in AUDIENCE_VALUES[dimension]
        )

    def labels(self) -> tuple[str, ...]:
        """切面的中文读法，给依据层与工具结果用；没登记过的取值不落进这张表。"""
        return tuple(label for _dimension, _value, label in self.labelled())


@dataclass(frozen=True, slots=True)
class Uncertainty:
    interval: str | None = None
    basis: str | None = None
    disagreement: str | None = None


@dataclass(frozen=True, slots=True)
class ReferralTarget:
    """转介去向：概念路径加上它在 ontology 里的中文标题。

    条目里写的是 slug，而对话里要说的是"该找谁"——slug 到了模型手里既读不出来也
    没法核对，只有名字能直接被念出来。标题在读取时从概念表联结出来，库里不另存一份，
    改名只需要改 taxonomy 一处。
    """

    slug: str
    title_zh: str


@dataclass(frozen=True, slots=True)
class Assertion:
    assertion_id: str
    title: str
    predicate: Predicate
    primary_concept: str
    body: str
    related_concepts: tuple[str, ...] = ()
    quantity: Quantity | None = None
    audience: Audience = Audience()
    scenes: tuple[str, ...] = ()
    uncertainty: Uncertainty | None = None
    applicability: Applicability = Applicability.BACKGROUND
    safety_class: SafetyClass = SafetyClass.INFORMATIONAL
    requires_referral: bool = False
    referral_concepts: tuple[str, ...] = ()
    referral_targets: tuple[ReferralTarget, ...] = ()
    contraindications: tuple[str, ...] = ()
    evidence_quality: EvidenceQuality = EvidenceQuality.LOW
    evidence_direction: EvidenceDirection = EvidenceDirection.LIMITED
    recommendation_strength: RecommendationStrength = RecommendationStrength.NOT_A_RECOMMENDATION
    citations: tuple[Citation, ...] = ()
    aliases: tuple[str, ...] = ()
    status: ReviewStatus = ReviewStatus.DRAFT
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    stale_after: str | None = None
    supersedes: str | None = None
    note: str | None = None

    def is_published(self) -> bool:
        return self.status is ReviewStatus.PUBLISHED

    def expiry_date(self) -> date | None:
        """复核期限。语料存 ISO 文本、库里存 date 对象，这里统一成一个读法。"""
        if self.stale_after in (None, ""):
            return None
        try:
            return date.fromisoformat(str(self.stale_after)[:10])
        except ValueError:
            return None

    def is_expired(self, today: date | None = None) -> bool:
        """期限当天还算现行结论，与检索侧的时效降权同一口径（docs/11 §12.5）。"""
        deadline = self.expiry_date()
        return deadline is not None and deadline < (today or date.today())

    def referral_line(self, limit: int) -> str | None:
        """把转介目标写成一行可以直接念的名字；没有目标时返回 None，不编。"""
        names = [target.title_zh for target in self.referral_targets]
        if not names:
            return None
        head = "、".join(f"「{name}」" for name in names[:limit])
        return head + "等" if len(names) > limit else head


# --------------------------------------------------------------------------- 检索层


@dataclass(frozen=True, slots=True)
class RetrievalQuery:
    text: str
    audience: Audience = Audience()
    scenes: tuple[str, ...] = ()
    predicates: tuple[Predicate, ...] = ()
    concepts: tuple[str, ...] = ()
    limit: int = 6

    def normalized(self) -> "RetrievalQuery":
        return RetrievalQuery(
            text=self.text.strip(),
            audience=self.audience,
            scenes=tuple(s.strip() for s in self.scenes if s.strip()),
            predicates=self.predicates,
            concepts=self.concepts,
            limit=self.limit,
        )


@dataclass(frozen=True, slots=True)
class HitSource:
    """命中条目的出处，用于向用户展示"这条依据来自哪里"。"""

    source_id: str
    publisher: str
    title: str
    url: str
    license: str
    evidence_class: str
    credibility_tier: int


def assertion_view(assertion: Assertion) -> dict[str, object]:
    """断言的对外表示：条目本身 + 证据 + 数值 + 引用（不含排序信息）。"""
    quantity = assertion.quantity
    uncertainty = assertion.uncertainty
    return {
        "assertion_id": assertion.assertion_id,
        "title": assertion.title,
        "body": assertion.body,
        "predicate": assertion.predicate.value,
        "concept": assertion.primary_concept,
        "related_concepts": list(assertion.related_concepts),
        "safety_class": assertion.safety_class.value,
        "applicability": assertion.applicability.value,
        # 人群切面连中文读法一起给：模型要说的是"这条是写给孕期的"，不是维度名。
        "audience": [
            {"dimension": dimension, "value": value, "label": label}
            for dimension, value, label in assertion.audience.labelled()
        ],
        "requires_referral": assertion.requires_referral,
        "referral_concepts": list(assertion.referral_concepts),
        "referral_targets": [
            {"slug": target.slug, "title_zh": target.title_zh}
            for target in assertion.referral_targets
        ],
        "contraindications": list(assertion.contraindications),
        "status": assertion.status.value,
        "evidence": {
            "quality": assertion.evidence_quality.value,
            "direction": assertion.evidence_direction.value,
            "strength": assertion.recommendation_strength.value,
        },
        "quantity": (
            {
                "value": quantity.value,
                "low": quantity.low,
                "high": quantity.high,
                "unit": quantity.unit,
                "basis": quantity.basis,
                "comparison": quantity.comparison,
            }
            if quantity
            else None
        ),
        "uncertainty": (
            {
                "interval": uncertainty.interval,
                "basis": uncertainty.basis,
                "disagreement": uncertainty.disagreement,
            }
            if uncertainty
            else None
        ),
        "stale_after": assertion.stale_after,
        # 到期与否直接给结论：读的人（模型）手里没有当天日期时，光给一个 ISO 日期判不出来。
        "expired": assertion.is_expired(),
        "citations": [
            {
                "source_id": citation.source_id,
                "locator": citation.locator,
                "quote": citation.quote,
                "note": citation.note,
            }
            for citation in assertion.citations
        ],
    }


@dataclass(slots=True)
class RetrievalHit:
    assertion: Assertion
    score: float
    strategies: tuple[Strategy, ...]
    sources: tuple[HitSource, ...] = ()
    reason: str | None = None
    explain: tuple[tuple[str, float], ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            **assertion_view(self.assertion),
            "score": round(self.score, 6),
            "strategies": [strategy.value for strategy in self.strategies],
            "sources": [
                {
                    "source_id": source.source_id,
                    "publisher": source.publisher,
                    "title": source.title,
                    "url": source.url,
                    "license": source.license,
                    "evidence_class": source.evidence_class,
                    "credibility_tier": source.credibility_tier,
                }
                for source in self.sources
            ],
            "reason": self.reason,
            "explain": [[name, round(value, 6)] for name, value in self.explain],
        }


@dataclass(slots=True)
class RetrievalResult:
    query: str
    hits: list[RetrievalHit] = field(default_factory=list)
    strategies: tuple[Strategy, ...] = ()
    # 本次真正驱动结构路由的概念路径（文本匹配到的 + 调用方声明的），供调用方复查询。
    concepts: tuple[str, ...] = ()
    gap: bool = False
    truncated: bool = False
    dropped: tuple[str, ...] = ()
    corpus_version: str | None = None
    latency_ms: int | None = None
    crisis_present: bool = False
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "hits": [h.to_dict() for h in self.hits],
            "strategies": [s.value for s in self.strategies],
            "concepts": list(self.concepts),
            "gap": self.gap,
            "truncated": self.truncated,
            "dropped": list(self.dropped),
            "corpus_version": self.corpus_version,
            "latency_ms": self.latency_ms,
            "crisis_present": self.crisis_present,
            "notes": list(self.notes),
        }


@dataclass(frozen=True, slots=True)
class RankedRef:
    """单路检索的排名结果，用于 RRF 融合。"""

    assertion_id: str
    score: float
