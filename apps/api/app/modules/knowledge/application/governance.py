"""复核期限门：过期不是排序里的一点降权，而是要被人看见的一次回头核对。

检索侧早就读了 `stale_after`（过期条目时效降权），但"降权"没有读者：没有人因为它掉到
第 3 位就回去翻来源。这一门把同一份数据变成一个可验收的事实——每条已发布知识都有期限
（期限缺失说明推导机制被改坏了，直接拦），安全档的条目到期未复核也拦。其余档位到期
只报告：拦下来的代价是让整条 CI 在某个日历日突然变红，那会让人去改政策而不是去复核，
而它们本来就在排序与依据层里被标成"待核对"。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from psycopg import Connection

from app.modules.knowledge.domain.governance import HARD_EXPIRY_VALUES, parse_date
from app.modules.knowledge.infrastructure import repository as repo

DEFAULT_WARN_DAYS = 90
TOP_LIST = 10

# 报告里按这个顺序排列安全档，跟 §7 的风险次序一致。
SAFETY_ORDER = ("crisis", "clinical", "caution", "self-care", "informational")


@dataclass(frozen=True, slots=True)
class ExpiryRow:
    assertion_id: str
    title: str
    domain: str
    safety_class: str
    reviewed_at: str | None
    stale_after: str | None
    days_left: int | None

    @property
    def expired(self) -> bool:
        return self.days_left is not None and self.days_left < 0

    @property
    def hard(self) -> bool:
        return self.safety_class in HARD_EXPIRY_VALUES

    @property
    def key(self) -> str:
        return self.assertion_id


@dataclass(slots=True)
class GovernanceReport:
    corpus_version: str | None
    today: str
    warn_days: int
    rows: list[ExpiryRow] = field(default_factory=list)

    @property
    def published(self) -> int:
        return len(self.rows)

    @property
    def missing(self) -> list[ExpiryRow]:
        """已发布却定不出期限：编译期推导已经失效，这一档必须拦。"""
        return [row for row in self.rows if row.stale_after is None]

    @property
    def expired(self) -> list[ExpiryRow]:
        return [row for row in self.rows if row.expired]

    @property
    def expiring(self) -> list[ExpiryRow]:
        return [
            row
            for row in self.rows
            if row.days_left is not None and 0 <= row.days_left <= self.warn_days
        ]

    @property
    def hard_expired(self) -> list[ExpiryRow]:
        return [row for row in self.expired if row.hard]

    @property
    def failures(self) -> list[ExpiryRow]:
        return [*self.missing, *self.hard_expired]

    @property
    def horizon_coverage(self) -> float:
        return round(1.0 - len(self.missing) / self.published, 4) if self.published else 0.0

    @property
    def passed(self) -> bool:
        return self.published > 0 and not self.failures

    def by_domain(self) -> dict[str, dict[str, int]]:
        buckets: dict[str, dict[str, int]] = {}
        for row in self.rows:
            item = buckets.setdefault(row.domain, {"published": 0, "expired": 0, "expiring": 0})
            item["published"] += 1
            if row.expired:
                item["expired"] += 1
            elif row.days_left is not None and row.days_left <= self.warn_days:
                item["expiring"] += 1
        return buckets

    def by_safety(self) -> dict[str, dict[str, int]]:
        buckets: dict[str, dict[str, int]] = {
            name: {"published": 0, "expired": 0} for name in SAFETY_ORDER
        }
        for row in self.rows:
            item = buckets.setdefault(row.safety_class, {"published": 0, "expired": 0})
            item["published"] += 1
            if row.expired:
                item["expired"] += 1
        return buckets


def run(
    conn: Connection, warn_days: int = DEFAULT_WARN_DAYS, today: date | None = None
) -> GovernanceReport:
    day = today or date.today()
    report = GovernanceReport(
        corpus_version=repo.active_version(conn), today=day.isoformat(), warn_days=warn_days
    )
    rows = conn.execute(
        """SELECT a.assertion_id, a.title, a.safety_class,
                  split_part(a.primary_concept, '/', 1) AS domain,
                  to_char(a.reviewed_at, 'YYYY-MM-DD') AS reviewed_at,
                  to_char(a.stale_after, 'YYYY-MM-DD') AS stale_after
           FROM knowledge.assertions a
           WHERE a.status = 'published'
             AND a.corpus_version = (SELECT corpus_version FROM knowledge.activation WHERE id = %s)
           ORDER BY a.stale_after NULLS FIRST, a.assertion_id""",
        (repo.ACTIVATION_ID,),
    ).fetchall()
    for row in rows:
        deadline = parse_date(row["stale_after"])
        report.rows.append(
            ExpiryRow(
                assertion_id=row["assertion_id"],
                title=row["title"],
                domain=row["domain"],
                safety_class=row["safety_class"],
                reviewed_at=row["reviewed_at"],
                stale_after=row["stale_after"],
                days_left=(deadline - day).days if deadline else None,
            )
        )
    return report


def _line(row: ExpiryRow) -> str:
    days = "无期限" if row.days_left is None else f"{row.days_left:+d} 天"
    return (
        f"{row.stale_after or '-'}  {days:>9}  {row.safety_class:<13} "
        f"{row.domain:<18} {row.assertion_id}  {row.title}"
    )


def format_report(report: GovernanceReport, as_json: bool = False) -> str:
    payload = {
        "corpus_version": report.corpus_version,
        "today": report.today,
        "warn_days": report.warn_days,
        "published": report.published,
        "missing_horizon": len(report.missing),
        "expired": len(report.expired),
        "expired_hard": len(report.hard_expired),
        "expiring": len(report.expiring),
        "horizon_coverage": report.horizon_coverage,
        "by_domain": report.by_domain(),
        "by_safety": report.by_safety(),
        "passed": report.passed,
        "soonest": [
            {
                "assertion_id": row.assertion_id,
                "title": row.title,
                "safety_class": row.safety_class,
                "stale_after": row.stale_after,
                "days_left": row.days_left,
            }
            for row in sorted(
                (item for item in report.rows if item.days_left is not None),
                key=lambda item: item.days_left,
            )[:TOP_LIST]
        ],
    }
    if as_json:
        return json.dumps(payload, ensure_ascii=False, indent=2)
    lines = [
        f"corpus_version={report.corpus_version} 今天={report.today} 提醒窗={report.warn_days} 天"
        f" 条目={report.published} 缺期限={len(report.missing)}"
        f" 已过期={len(report.expired)}（安全档 {len(report.hard_expired)}）"
        f" {report.warn_days} 天内到期={len(report.expiring)}"
        f" horizon_coverage={report.horizon_coverage}"
        f" passed={'是' if report.passed else '否'}"
    ]
    for name, item in sorted(
        report.by_safety().items(),
        key=lambda pair: SAFETY_ORDER.index(pair[0]) if pair[0] in SAFETY_ORDER else 99,
    ):
        lines.append(f"  {name:<14} 条目={item['published']} 已过期={item['expired']}")
    if report.failures:
        for row in report.failures[:TOP_LIST]:
            lines.append(f"  失败 {_line(row)}")
    elif report.expired:
        for row in report.expired[:TOP_LIST]:
            lines.append(f"  待复核（非安全档，不拦构建）{_line(row)}")
    if report.expiring:
        lines.append(f"  最先到期的是 {min(TOP_LIST, len(report.expiring))} 条：")
        for row in sorted(report.expiring, key=lambda item: item.days_left)[:TOP_LIST]:
            lines.append(f"  {_line(row)}")
    if report.passed and not report.expired and not report.expiring:
        lines.append("  全部条目都在期限内")
    return "\n".join(lines)
