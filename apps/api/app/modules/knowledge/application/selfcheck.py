"""条目自检索回归门：拿条目自己登记的说法去问它，看它还在不在答案里。

标注评测只看写进 queries.yaml 的那部分条目（当前 320/405），其余条目一旦被分词、
别名权重或多样性配额改动挤到看不见，评测发现不了。这里不需要人工标注：问句直接取
语料自己的别名，判据只问"这条在不在前 N 位"，语料一长覆盖面自动跟着长。它守的是
"入库即可检索"这个不变量，不代替相关性质量评测。

危机类别名不参与名次判定：命中危机词时排序会把求助路径整块顶到前面（设计如此，
见 docs/11-knowledge-system.md §8.4），本条排不进前 N 位是预期行为。缺口仍然算失败：
自己的说法问不出结果，只可能是条目没进索引或权重被改坏，与危机置顶无关。

`crisis_voicing()` 是同一条命令里的第二道检：每个危机页面至少要有一条**自有说法**被危机词表认出来
（标题与概念级继承都不算，理由见函数内注释）。它不跑检索，所以永远全量、不抽样。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from psycopg import Connection

from app.modules.knowledge.application.service import search
from app.modules.knowledge.domain.query import understand
from app.modules.knowledge.domain.ranking import ALIAS_MIN_PHRASE, OWN_ALIAS_WEIGHT
from app.modules.knowledge.infrastructure import repository as repo

# 与标注评测的 recall 窗口、依据块规模一致：前 6 位进不了就等于用户看不到。
RANK_WINDOW = 6
TOP_FAILURES = 12


@dataclass(frozen=True, slots=True)
class AliasProbe:
    assertion_id: str
    term: str
    domain: str


@dataclass(frozen=True, slots=True)
class ProbeOutcome:
    probe: AliasProbe
    rank: int | None
    gap: bool
    crisis: bool
    hits: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.gap and (self.crisis or self.rank is not None)


@dataclass(slots=True)
class SelfCheckReport:
    corpus_version: str | None
    checked: int = 0
    entries: int = 0
    crisis_exempt: int = 0
    outcomes: list[ProbeOutcome] = field(default_factory=list)

    @property
    def gaps(self) -> list[ProbeOutcome]:
        return [item for item in self.outcomes if item.gap]

    @property
    def buried(self) -> list[ProbeOutcome]:
        """有结果、也不是危机置顶让位，但本条不在前 RANK_WINDOW 位。"""
        return [
            item for item in self.outcomes if not item.gap and not item.crisis and item.rank is None
        ]

    @property
    def failures(self) -> list[ProbeOutcome]:
        return [*self.gaps, *self.buried]

    @property
    def miss_rate(self) -> float:
        return round(len(self.failures) / self.checked, 4) if self.checked else 0.0

    @property
    def passed(self) -> bool:
        return self.checked > 0 and not self.failures


def probes(
    conn: Connection, per_domain: int = 0, limit: int = 0, domain: str = ""
) -> list[AliasProbe]:
    """待探别名：只取条目自己登记的、且长到允许包含命中的说法。

    概念级别名（权重更低）挂在整棵子树上，拿它问一句本来就该返回多条兄弟条目，
    用它判"这条搜不到"会误伤；短于 ALIAS_MIN_PHRASE 的说法检索侧不做包含命中，
    探它们等于考核一个设计上不生效的入口。
    """
    rows = conn.execute(
        """SELECT al.assertion_id, al.term, split_part(a.primary_concept, '/', 1) AS domain
           FROM knowledge.assertion_aliases al
           JOIN knowledge.assertions a USING (assertion_id)
           WHERE a.status = 'published'
             AND a.corpus_version = (SELECT corpus_version FROM knowledge.activation
                                     WHERE id = %s)
             AND al.weight >= %s
             AND char_length(replace(al.term, ' ', '')) >= %s
           ORDER BY domain, al.assertion_id, al.term""",
        (repo.ACTIVATION_ID, OWN_ALIAS_WEIGHT, ALIAS_MIN_PHRASE),
    ).fetchall()
    items = [AliasProbe(row["assertion_id"], row["term"], row["domain"]) for row in rows]
    if domain:
        items = [item for item in items if item.domain == domain]
    if per_domain:
        items = stratified(items, per_domain, key=lambda item: item.domain)
    return items[:limit] if limit else items


def stratified[Item](
    items: list[Item], per_domain: int, *, key: Callable[[Item], str]
) -> list[Item]:
    """按域等距取样。固定间隔而不是随机，同一份语料每次跑到的是同一批条目。

    自检索门与概念落块门都要抽样，两边必须取到同一批，否则"抽检过了"不等于同一件事。
    """
    by_domain: dict[str, list[Item]] = {}
    for item in items:
        by_domain.setdefault(key(item), []).append(item)
    sampled: list[Item] = []
    for domain in sorted(by_domain):
        pool = by_domain[domain]
        if len(pool) <= per_domain:
            sampled.extend(pool)
            continue
        stride = len(pool) / per_domain
        sampled.extend(pool[int(index * stride)] for index in range(per_domain))
    return sampled


def run(
    conn: Connection,
    per_domain: int = 0,
    limit: int = 0,
    domain: str = "",
    window: int = RANK_WINDOW,
) -> SelfCheckReport:
    report = SelfCheckReport(corpus_version=repo.active_version(conn))
    for probe in probes(conn, per_domain=per_domain, limit=limit, domain=domain):
        result = search(conn, probe.term, limit=window, record=False)
        hits = tuple(hit.assertion.assertion_id for hit in result.hits)
        rank = next(
            (
                position
                for position, assertion_id in enumerate(hits, 1)
                if assertion_id == probe.assertion_id
            ),
            None,
        )
        report.outcomes.append(
            ProbeOutcome(
                probe=probe,
                rank=rank,
                gap=result.gap,
                crisis=understand(probe.term).crisis,
                hits=hits,
            )
        )
    report.checked = len(report.outcomes)
    report.entries = len({item.probe.assertion_id for item in report.outcomes})
    report.crisis_exempt = sum(1 for item in report.outcomes if item.crisis)
    return report


def failures(report: SelfCheckReport) -> list[dict[str, object]]:
    return [
        {
            "term": item.probe.term,
            "assertion_id": item.probe.assertion_id,
            "domain": item.probe.domain,
            "gap": item.gap,
            "hits": list(item.hits[:3]),
        }
        for item in report.failures[:TOP_FAILURES]
    ]


@dataclass(frozen=True, slots=True)
class CrisisEntry:
    """一个危机页面：它的标题与自有说法（不含标题、不含概念级继承）。"""

    assertion_id: str
    title: str
    domain: str
    terms: tuple[str, ...]

    @property
    def voiced(self) -> bool:
        """自有说法里至少有一种被危机词表认出来。

        标题不算：`_write_aliases` 会把标题也写成权重 2.0 的别名，而标题是条目的内部名字，
        不是用户的说法——只靠标题过关等于给这个页面发一张"词表认得它"的空头支票。
        """
        return any(understand(term).crisis for term in self.terms)


@dataclass(slots=True)
class CrisisVoicing:
    corpus_version: str | None
    entries: int = 0
    phrases: int = 0
    unvoiced: tuple[CrisisEntry, ...] = ()

    @property
    def passed(self) -> bool:
        # 一条都没探到不算通过：与 §12.2/§12.3 同一条纪律（筛错条件会跑成空绿）。
        return self.entries > 0 and not self.unvoiced


def crisis_entries(conn: Connection, domain: str = "") -> list[CrisisEntry]:
    """所有 published 危机条目的自有说法（`weight >= OWN_ALIAS_WEIGHT` 且不是标题本身）。"""
    rows = conn.execute(
        """SELECT a.assertion_id, a.title, al.term,
                  split_part(a.primary_concept, '/', 1) AS domain
           FROM knowledge.assertions a
           JOIN knowledge.assertion_aliases al USING (assertion_id)
           WHERE a.status = 'published'
             AND a.safety_class = 'crisis'
             AND a.corpus_version = (SELECT corpus_version FROM knowledge.activation
                                     WHERE id = %s)
             AND al.weight >= %s
             AND al.term <> a.title
             AND char_length(replace(al.term, ' ', '')) >= %s
           ORDER BY a.assertion_id, al.term""",
        (repo.ACTIVATION_ID, OWN_ALIAS_WEIGHT, ALIAS_MIN_PHRASE),
    ).fetchall()
    grouped: dict[str, list[str]] = {}
    meta: dict[str, tuple[str, str]] = {}
    for row in rows:
        grouped.setdefault(row["assertion_id"], []).append(row["term"])
        meta[row["assertion_id"]] = (row["title"], row["domain"])
    entries = [
        CrisisEntry(entry_id, title, domain, tuple(grouped[entry_id]))
        for entry_id, (title, domain) in meta.items()
    ]
    if domain:
        entries = [entry for entry in entries if entry.domain == domain]
    return sorted(entries, key=lambda entry: entry.assertion_id)


def crisis_voicing(conn: Connection, domain: str = "") -> CrisisVoicing:
    """危机页面必须至少有一种自己的说法走得上危机路径（不抽样：只查表，成本是几毫秒）。"""
    entries = crisis_entries(conn, domain=domain)
    unvoiced = tuple(entry for entry in entries if not entry.voiced)
    return CrisisVoicing(
        corpus_version=repo.active_version(conn),
        entries=len(entries),
        phrases=sum(len(entry.terms) for entry in entries),
        unvoiced=unvoiced,
    )


def voicing_dict(report: CrisisVoicing) -> dict[str, object]:
    return {
        "corpus_version": report.corpus_version,
        "entries": report.entries,
        "phrases": report.phrases,
        "unvoiced": [
            {
                "assertion_id": entry.assertion_id,
                "title": entry.title,
                "domain": entry.domain,
                "terms": list(entry.terms),
            }
            for entry in report.unvoiced
        ],
        "passed": report.passed,
    }


def format_crisis_voicing(report: CrisisVoicing) -> str:
    lines = [
        f"危机发声：页面={report.entries} 自有说法={report.phrases}"
        f" 说法无一被词表认出={len(report.unvoiced)} passed={'是' if report.passed else '否'}"
    ]
    for entry in report.unvoiced[:TOP_FAILURES]:
        lines.append(f"  未发声 {entry.assertion_id} | {entry.title}")
        lines.append(f"    说法={list(entry.terms[:4])}")
    if report.entries and not report.unvoiced:
        lines.append("  每个危机页面都至少有一种自己的说法被危机词表认出来")
    return "\n".join(lines)


def format_report(
    report: SelfCheckReport, voicing: CrisisVoicing | None = None, as_json: bool = False
) -> str:
    if as_json:
        payload: dict[str, object] = {
            "corpus_version": report.corpus_version,
            "checked": report.checked,
            "entries": report.entries,
            "crisis_exempt": report.crisis_exempt,
            "gap_count": len(report.gaps),
            "buried_count": len(report.buried),
            "miss_rate": report.miss_rate,
            "passed": report.passed,
            "failures": failures(report),
        }
        if voicing is not None:
            payload["crisis_voicing"] = voicing_dict(voicing)
            payload["passed"] = bool(report.passed and voicing.passed)
        return json.dumps(payload, ensure_ascii=False, indent=2)
    lines = [
        f"corpus_version={report.corpus_version} 别名={report.checked}"
        f" 条目={report.entries} 危机豁免={report.crisis_exempt}"
        f" passed={'是' if report.passed else '否'}"
    ]
    lines.append(
        f"  gap={len(report.gaps)} buried={len(report.buried)} miss_rate={report.miss_rate}"
    )
    for item in failures(report):
        lines.append(f"  失败 {item['term']} → {item['assertion_id']}")
        lines.append(f"    gap={item['gap']} hits={item['hits']}")
    if report.checked and not report.failures:
        lines.append("  全部自检索可达")
    if voicing is not None:
        lines.append(format_crisis_voicing(voicing))
    return "\n".join(lines)
