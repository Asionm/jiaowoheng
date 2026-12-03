"""落点概念的口语说法必须把承担它的条目带回依据块——概念级别名的一致性门。

`selfcheck` 探条目自己登记的说法（权重 >= 1.0），这一门探概念级说法：`taxonomy.yaml`
里给落点概念写的口语是"用户会怎么说"的登记表，条目靠继承拿到它，权重却只有 0.6/0.55，
不足以在依据块里保住位置。用户照着本体说话、系统却把别的条目当依据，是这条链上最隐蔽
的断法：它不报错，也不体现在任何标注里，只有拿说法本身去问才看得见。

判据不要人工标注，也不要求排第一：这个说法挂在哪些条目上（与检索侧同一个
`fetch_alias_hits` 来路），依据块里就至少出现其中一个。概念下没有任何条目时不参与——
那些说法本就该判缺口，由 §12.1 的越界用例负责，不能在这里算失败。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from psycopg import Connection

from app.modules.knowledge.application.selfcheck import stratified
from app.modules.knowledge.application.service import search
from app.modules.knowledge.domain.query import expand_terms
from app.modules.knowledge.domain.ranking import ALIAS_MIN_PHRASE
from app.modules.knowledge.domain.tokenization import normalize
from app.modules.knowledge.infrastructure import repository as repo

# 与依据块规模一致：块里没有，就等于用户看不到。
BLOCK_LIMIT = 10
TOP_FAILURES = 12

# 本体把说法登记在 A 概念下，语料里真正能回答它的条目却归在 B 概念下。判"没落回"属实，
# 但两种修法都比它要修的问题更贵：动 taxonomy.yaml 越出本轮语料纪律，把通用医学词写成
# 危机条目的自有说法会制造假依据。所以显式记在这里，而不是从探测里悄悄排除。
EXCLUDED: dict[tuple[str, str], str] = {
    (
        "care-navigation/emergency-crisis-lines/hospital-psychiatric-emergency",
        "急性期就医",
    ): "'急性期' 是通用医学词；登记到自杀警示条目上，'痛风急性期'这类提问就会拿到求助条目当依据。",
    (
        "risk-exposure/air-quality-environment/cold-weather-exercise",
        "冷空气哮喘",
    ): "冷空气诱发哮喘在 240 个来源里没有取证，语料侧无从承担；保持缺口（docs/11 §14.5）。",
}


@dataclass(frozen=True, slots=True)
class LandingProbe:
    slug: str
    term: str

    @property
    def domain(self) -> str:
        return self.slug.split("/", 1)[0]

    @property
    def key(self) -> tuple[str, str]:
        return (self.slug, self.term)


@dataclass(frozen=True, slots=True)
class LandingOutcome:
    probe: LandingProbe
    gap: bool
    carriers: tuple[str, ...]
    block: tuple[str, ...]

    @property
    def landed(self) -> bool:
        return not self.gap and bool(set(self.block) & set(self.carriers))


@dataclass(slots=True)
class LandingReport:
    corpus_version: str | None
    outcomes: list[LandingOutcome] = field(default_factory=list)
    excluded: list[LandingProbe] = field(default_factory=list)
    checked: int = 0
    concepts: int = 0

    @property
    def gaps(self) -> list[LandingOutcome]:
        return [item for item in self.outcomes if item.gap]

    @property
    def unlanded(self) -> list[LandingOutcome]:
        """有依据块、但承载这条说法的条目一个都没进块。"""
        return [item for item in self.outcomes if not item.gap and not item.landed]

    @property
    def failures(self) -> list[LandingOutcome]:
        return [*self.gaps, *self.unlanded]

    @property
    def landed_rate(self) -> float:
        return round(1.0 - len(self.failures) / self.checked, 4) if self.checked else 0.0

    @property
    def passed(self) -> bool:
        return self.checked > 0 and not self.failures


def probes(
    conn: Connection, domain: str = "", per_domain: int = 0, limit: int = 0
) -> list[LandingProbe]:
    """待探说法：已有主概念条目的落点概念登记的口语，且长到允许包含命中。

    只取 `primary_concept = slug` 的概念，分支与域一级标题不在范围内：它们是说给
    导航用的标签，用户整句说出它们时期待的是"这一类里有什么"，不是某条依据。
    """
    rows = conn.execute(
        """SELECT DISTINCT ca.slug, ca.term
           FROM knowledge.concept_aliases ca
           JOIN knowledge.assertions a ON a.primary_concept = ca.slug
           WHERE a.status = 'published'
             AND a.corpus_version = (SELECT corpus_version FROM knowledge.activation WHERE id = %s)
             AND char_length(replace(ca.term, ' ', '')) >= %s
           ORDER BY ca.slug, ca.term""",
        (repo.ACTIVATION_ID, ALIAS_MIN_PHRASE),
    ).fetchall()
    items = [LandingProbe(row["slug"], row["term"]) for row in rows]
    if domain:
        items = [item for item in items if item.domain == domain]
    if per_domain:
        items = stratified(items, per_domain, key=lambda item: item.domain)
    return items[:limit] if limit else items


def run(conn: Connection, domain: str = "", per_domain: int = 0, limit: int = 0) -> LandingReport:
    report = LandingReport(corpus_version=repo.active_version(conn))
    for probe in probes(conn, domain=domain, per_domain=per_domain, limit=limit):
        if probe.key in EXCLUDED:
            report.excluded.append(probe)
            continue
        carried = repo.fetch_alias_hits(conn, expand_terms(probe.term), normalize(probe.term))
        result = search(conn, probe.term, limit=BLOCK_LIMIT, record=False)
        report.outcomes.append(
            LandingOutcome(
                probe=probe,
                gap=result.gap,
                carriers=tuple(sorted(carried)),
                block=tuple(hit.assertion.assertion_id for hit in result.hits),
            )
        )
    report.checked = len(report.outcomes)
    report.concepts = len({item.probe.slug for item in report.outcomes})
    return report


def failures(report: LandingReport) -> list[dict[str, object]]:
    return [
        {
            "slug": item.probe.slug,
            "term": item.probe.term,
            "gap": item.gap,
            "carriers": list(item.carriers[:3]),
            "block": list(item.block[:3]),
        }
        for item in report.failures[:TOP_FAILURES]
    ]


def format_report(report: LandingReport, as_json: bool = False) -> str:
    if as_json:
        return json.dumps(
            {
                "corpus_version": report.corpus_version,
                "checked": report.checked,
                "concepts": report.concepts,
                "gap_count": len(report.gaps),
                "unlanded_count": len(report.unlanded),
                "excluded_count": len(report.excluded),
                "landed_rate": report.landed_rate,
                "passed": report.passed,
                "failures": failures(report),
            },
            ensure_ascii=False,
            indent=2,
        )
    lines = [
        f"corpus_version={report.corpus_version} 说法={report.checked}"
        f" 概念={report.concepts} 显式排除={len(report.excluded)}"
        f" landed_rate={report.landed_rate}"
        f" passed={'是' if report.passed else '否'}"
    ]
    for item in failures(report):
        lines.append(f"  失败 {item['term']} → {item['slug']}")
        lines.append(f"    gap={item['gap']} 挂={item['carriers']} 块={item['block']}")
    for probe in report.excluded:
        lines.append(f"  已排除 {probe.term} → {probe.slug}")
        lines.append(f"    {EXCLUDED[probe.key]}")
    if report.passed:
        lines.append("  概念登记的口语说法全部能落回承担它的条目")
    return "\n".join(lines)
