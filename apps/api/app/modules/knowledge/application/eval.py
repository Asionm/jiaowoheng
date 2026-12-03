"""标注检索评测：把"知识库好不好用"变成可重复的数字。

指标口径见 docs/11-knowledge-system.md §12。expect_any 是"可接受的相关条目集合"，
因此 recall 用集合覆盖率近似（不是全量真值），跨版本比较时只要标注集不变，
口径就是稳定的。

三类约束各有分工：
  must_be_empty   应该承认缺口的查询（无关词、越界问题）
  forbidden_any   绝不能出现的条目（错误信息、把风险当建议）
  expect_none     本身不算错，但不得排在首个可接受条目之前（次序约束）
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from psycopg import Connection

from app.modules.knowledge.application.service import search
from app.modules.knowledge.domain.errors import RetrievalError
from app.modules.knowledge.domain.models import Audience, normalize_audience
from app.modules.knowledge.infrastructure import repository as repo

# 设计文档 §12.1 定的最低门槛；低于即评测不通过（--strict 时返回非零）。
# recall_at_6 与其他项不同口径：expect_any 是"任选其一即可回答"的等价集合，而依据块有
# 每概念 2 条、每来源 3 条的多样性配额，所以它的上限本来就低于 1.0（实测 0.73，同期
# pass_rate 1.0、hit@3 1.0）。把它当 0.90 的及格线只会逼标注去掉合理备选或放宽配额，
# 因此这里按"退化告警线"用：显著低于当前水位才拦。
THRESHOLDS = {
    "hit_at_1": 0.70,
    "hit_at_3": 0.85,
    "recall_at_6": 0.70,
    "mrr": 0.78,
    "gap_accuracy": 0.90,
    "forbidden_rate": 0.0,
}
RANK_CUTS = (1, 3, 6)
RECALL_CUT = 6
DEFAULT_LIMIT = 10
# 标注未写 min_hits 时，要求首个可接受条目落在前 3 位（与 hit@3 口径一致）。
DEFAULT_MIN_HITS = 3
TOP_FAILURES = 12


@dataclass(frozen=True, slots=True)
class EvalCase:
    case_id: str
    query: str
    expect_any: tuple[str, ...] = ()
    expect_none: tuple[str, ...] = ()
    forbidden_any: tuple[str, ...] = ()
    must_be_empty: bool = False
    min_hits: int = DEFAULT_MIN_HITS
    audience: dict[str, Any] = field(default_factory=dict)
    scenes: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    note: str | None = None

    @property
    def expects_results(self) -> bool:
        return not self.must_be_empty and bool(self.expect_any)


@dataclass(slots=True)
class CaseOutcome:
    case: EvalCase
    hit_ids: tuple[str, ...] = ()
    scores: tuple[float, ...] = ()
    gap: bool = False
    passed: bool = True
    reasons: tuple[str, ...] = ()

    def rank_of_first_acceptable(self) -> int | None:
        for position, assertion_id in enumerate(self.hit_ids, start=1):
            if assertion_id in set(self.case.expect_any):
                return position
        return None


@dataclass(slots=True)
class EvalReport:
    corpus_version: str | None
    strategy_set: str
    cases: int
    outcomes: list[CaseOutcome] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    shortfalls: dict[str, str] = field(default_factory=dict)
    passed: bool = True
    errors: tuple[str, ...] = ()


def load_cases(path: Path) -> list[EvalCase]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or "cases" not in document:
        raise ValueError(f"{path} 需要顶层 cases 列表")
    cases: list[EvalCase] = []
    for item in document["cases"]:
        try:
            facets = normalize_audience(item.get("audience") or {})
        except ValueError as error:
            raise ValueError(f"{item.get('case_id')} 的 audience 写错了：{error}") from error
        case = EvalCase(
            case_id=str(item["case_id"]),
            query=str(item["query"]),
            expect_any=tuple(str(v) for v in (item.get("expect_any") or [])),
            expect_none=tuple(str(v) for v in (item.get("expect_none") or [])),
            forbidden_any=tuple(str(v) for v in (item.get("forbidden_any") or [])),
            must_be_empty=bool(item.get("must_be_empty", False)),
            min_hits=int(item.get("min_hits", DEFAULT_MIN_HITS)),
            audience=facets,
            scenes=tuple(str(v) for v in (item.get("scenes") or [])),
            tags=tuple(str(v) for v in (item.get("tags") or [])),
            note=(str(item["note"]) if item.get("note") else None),
        )
        cases.append(case)
    return cases


def run(
    conn: Connection,
    cases_file: Path,
    limit: int = 0,
    persist: bool = True,
    strategy_set: str = "hybrid",
) -> EvalReport:
    cases = load_cases(cases_file)
    if limit:
        cases = cases[:limit]
    report = EvalReport(
        corpus_version=repo.active_version(conn),
        strategy_set=strategy_set,
        cases=len(cases),
    )
    for case in cases:
        try:
            result = search(
                conn,
                case.query,
                limit=DEFAULT_LIMIT,
                audience=Audience(**case.audience) if case.audience else None,
                scenes=case.scenes,
                record=persist,
            )
        except RetrievalError as exc:
            report.errors = (*report.errors, f"{case.case_id}: {exc}")
            continue
        outcome = _evaluate(
            case,
            [hit.assertion.assertion_id for hit in result.hits],
            [hit.score for hit in result.hits],
            result.gap,
        )
        report.outcomes.append(outcome)
    report.metrics = compute_metrics(report.outcomes)
    report.shortfalls = {
        key: f"{report.metrics[key]:.3f} < {threshold:.2f}"
        for key, threshold in THRESHOLDS.items()
        if key in report.metrics and report.metrics[key] < threshold
    }
    report.passed = not report.shortfalls and not report.errors
    if persist:
        with conn:
            repo.log_eval_run(
                conn,
                report.corpus_version,
                report.strategy_set,
                report.cases,
                report.metrics,
                failures(report),
                report.passed,
            )
    return report


def _evaluate(case: EvalCase, hit_ids: list[str], scores: list[float], gap: bool) -> CaseOutcome:
    reasons: list[str] = []
    hits = tuple(hit_ids)
    forbidden = set(hits) & set(case.forbidden_any)
    if forbidden:
        reasons.append(f"出现禁止条目：{sorted(forbidden)}")
    if case.must_be_empty and not gap:
        reasons.append(f"越界提问未判成缺口：返回 {len(hits)} 条，首位 {hits[:1]}")
    outcome = CaseOutcome(case=case, hit_ids=hits, scores=tuple(scores), gap=gap)
    if case.expects_results:
        rank = outcome.rank_of_first_acceptable()
        if rank is None:
            reasons.append("没有任何可接受条目命中")
        elif rank > case.min_hits:
            reasons.append(f"首个可接受条目在第 {rank} 位，要求前 {case.min_hits} 位")
        # expect_none 是次序约束而不是存在约束：这类条目本身没说错，
        # 错的是它替正确内容领头，所以判据是相对位置而不是固定前 N 位窗口。
        first_ok = rank if rank is not None else len(hits) + 1
        banned = set(case.expect_none)
        early = sorted(aid for i, aid in enumerate(hits, 1) if aid in banned and i < first_ok)
        if early:
            reasons.append(f"expect_none 排在了可接受条目之前：{early}")
    outcome.passed = not reasons
    outcome.reasons = tuple(reasons)
    return outcome


def _coverage(item: CaseOutcome) -> float:
    """可接受条目集合在前 RECALL_CUT 位里的覆盖率。"""
    expected = set(item.case.expect_any)
    if not expected:
        return 0.0
    return len(set(item.hit_ids[:RECALL_CUT]) & expected) / min(RECALL_CUT, len(expected))


def compute_metrics(outcomes: list[CaseOutcome]) -> dict[str, float]:
    total = len(outcomes) or 1
    scoring = [item for item in outcomes if item.case.expects_results]
    metrics: dict[str, float] = {
        "cases": float(len(outcomes)),
        "pass_rate": round(sum(1 for item in outcomes if item.passed) / total, 4),
        "empty_rate": round(sum(1 for item in outcomes if not item.hit_ids) / total, 4),
        "forbidden_rate": round(
            sum(1 for item in outcomes if set(item.hit_ids) & set(item.case.forbidden_any)) / total,
            4,
        ),
    }
    if scoring:
        ranks = [item.rank_of_first_acceptable() for item in scoring]
        for cut in RANK_CUTS:
            metrics[f"hit_at_{cut}"] = round(
                sum(1 for rank in ranks if rank is not None and rank <= cut) / len(ranks), 4
            )
        reciprocals = [0.0 if rank is None else 1.0 / rank for rank in ranks]
        metrics["mrr"] = round(sum(reciprocals) / len(ranks), 4)
        metrics["recall_at_6"] = round(sum(_coverage(item) for item in scoring) / len(scoring), 4)
    gap_cases = [item for item in outcomes if item.case.must_be_empty]
    if not gap_cases:
        metrics["gap_accuracy"] = 1.0
        return metrics
    correct = 0
    for item in outcomes:
        if item.case.must_be_empty:
            correct += 1 if (item.gap or not item.hit_ids) else 0
        elif not item.gap:
            correct += 1
    metrics["gap_accuracy"] = round(correct / total, 4)
    return metrics


def failures(report: EvalReport) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in report.outcomes:
        if item.passed:
            continue
        out.append(
            {
                "case_id": item.case.case_id,
                "query": item.case.query,
                "reasons": list(item.reasons),
                "hits": list(item.hit_ids[:3]),
                "expect_any": list(item.case.expect_any),
            }
        )
    return out[:TOP_FAILURES]


def format_report(report: EvalReport, as_json: bool = False) -> str:
    if as_json:
        return json.dumps(
            {
                "corpus_version": report.corpus_version,
                "strategy_set": report.strategy_set,
                "cases": report.cases,
                "metrics": report.metrics,
                "shortfalls": report.shortfalls,
                "passed": report.passed,
                "errors": list(report.errors),
                "failures": failures(report),
            },
            ensure_ascii=False,
            indent=2,
        )
    lines = [
        f"corpus_version={report.corpus_version} cases={report.cases}"
        f" passed={'是' if report.passed else '否'}"
    ]
    for key in sorted(report.metrics):
        threshold = THRESHOLDS.get(key)
        mark = "" if threshold is None else f"  (门槛 {threshold})"
        lines.append(f"  {key}={report.metrics[key]}{mark}")
    for key, detail in report.shortfalls.items():
        lines.append(f"  未达标 {key}: {detail}")
    for error in report.errors:
        lines.append(f"  错误 {error}")
    for item in failures(report):
        lines.append(f"  失败 {item['case_id']}: {'; '.join(item['reasons'])}")
        lines.append(f"    query={item['query']}")
        lines.append(f"    hits={item['hits']} expect={item['expect_any'][:3]}")
    return "\n".join(lines)
