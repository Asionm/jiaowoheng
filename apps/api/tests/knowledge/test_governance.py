"""复核期限与过期治理测试。

这一组管的是"知识会不会悄悄变旧"：期限怎么定、到期怎么判、过期之后模型看到的依据层
里有没有这句话。政策表是人为选的，选错会让某档条目几年无人回头看，所以档位覆盖、
次序和月末边界都要钉住；语料级编译规则在 test_corpus.py。
"""

from datetime import date

import pytest

from app.modules.knowledge.application.service import grounding_block
from app.modules.knowledge.domain.governance import (
    HARD_EXPIRY_VALUES,
    REVIEW_HORIZON_MONTHS,
    add_months,
    parse_date,
    resolve_stale_after,
)
from app.modules.knowledge.domain.models import (
    Assertion,
    Predicate,
    RetrievalHit,
    RetrievalResult,
    ReviewStatus,
    SafetyClass,
    Strategy,
    assertion_view,
)


def _assertion(**overrides) -> Assertion:
    base = {
        "assertion_id": "slp.demo.entry",
        "title": "示例条目",
        "predicate": Predicate.DEFINITION,
        "primary_concept": "sleep-circadian/insomnia-maintenance/cbt-i-core-elements",
        "body": "这是一条用于测试的正文，长度足够。",
        "status": ReviewStatus.PUBLISHED,
        "safety_class": SafetyClass.CLINICAL,
        "stale_after": "2099-01-01",
    }
    return Assertion(**{**base, **overrides})


def test_policy_covers_every_safety_class():
    assert set(REVIEW_HORIZON_MONTHS) == set(SafetyClass)
    assert all(months > 0 for months in REVIEW_HORIZON_MONTHS.values())


def test_riskier_tiers_are_reviewed_sooner():
    horizon = REVIEW_HORIZON_MONTHS
    assert horizon[SafetyClass.CRISIS] < horizon[SafetyClass.CLINICAL]
    assert horizon[SafetyClass.CLINICAL] < horizon[SafetyClass.SELF_CARE]
    assert horizon[SafetyClass.SELF_CARE] <= horizon[SafetyClass.INFORMATIONAL]


def test_only_safety_critical_tiers_block_a_build():
    assert HARD_EXPIRY_VALUES == frozenset({"crisis", "clinical"})


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (date(2026, 11, 18), 12, date(2027, 11, 18)),
        (date(2026, 11, 18), 18, date(2028, 5, 18)),
        # 月末溢出截到当月最后一天，不滚到 3 月 3 日。
        (date(2027, 1, 31), 1, date(2027, 2, 28)),
        (date(2024, 8, 31), 6, date(2025, 2, 28)),
        (date(2026, 12, 15), 14, date(2028, 2, 15)),
    ],
)
def test_add_months_walks_calendar_months(day, months, expected):
    assert add_months(day, months) == expected


def test_declared_deadline_wins_over_the_policy():
    resolved = resolve_stale_after(
        status=ReviewStatus.PUBLISHED,
        safety_class=SafetyClass.CRISIS,
        reviewed_at="2026-11-18",
        declared="2027-06-30",
    )
    assert resolved == "2027-06-30"


def test_policy_deadline_is_counted_from_the_review_date():
    resolved = resolve_stale_after(
        status=ReviewStatus.PUBLISHED,
        safety_class=SafetyClass.CRISIS,
        reviewed_at="2026-11-18",
        declared=None,
    )
    assert resolved == "2027-11-18"


def test_draft_entries_are_not_given_a_deadline():
    assert (
        resolve_stale_after(
            status=ReviewStatus.DRAFT,
            safety_class=SafetyClass.CRISIS,
            reviewed_at="2026-11-18",
            declared=None,
        )
        is None
    )


def test_a_draft_keeps_the_deadline_it_declared():
    assert (
        resolve_stale_after(
            status=ReviewStatus.DRAFT,
            safety_class=SafetyClass.CRISIS,
            reviewed_at=None,
            declared="2027-06-30",
        )
        == "2027-06-30"
    )


def test_no_dates_at_all_leaves_the_deadline_undefined():
    assert (
        resolve_stale_after(
            status=ReviewStatus.PUBLISHED,
            safety_class=SafetyClass.SELF_CARE,
            reviewed_at=None,
            declared=None,
        )
        is None
    )


def test_unparseable_dates_are_refused_not_guessed():
    assert parse_date("2027-13-45") is None
    assert parse_date("明年再说") is None
    assert parse_date("") is None


def test_the_deadline_day_is_still_current_and_the_next_day_is_expired():
    today = date(2027, 11, 18)
    assert not _assertion(stale_after="2027-11-18").is_expired(today=today)
    assert _assertion(stale_after="2027-11-17").is_expired(today=today)
    assert not _assertion(stale_after=None).is_expired(today=today)
    assert not _assertion(stale_after="明年再说").is_expired(today=today)


def test_a_library_date_object_is_read_the_same_as_text():
    assert _assertion(stale_after=date(2027, 11, 17)).is_expired(today=date(2027, 11, 18))


def test_expired_flag_reaches_the_outward_view():
    assert assertion_view(_assertion(stale_after="2020-01-01"))["expired"] is True
    assert assertion_view(_assertion(stale_after="2099-01-01"))["expired"] is False


def _block(assertion: Assertion) -> str:
    hit = RetrievalHit(assertion=assertion, score=1.0, strategies=(Strategy.EXACT,))
    return grounding_block(RetrievalResult(query="提问", hits=[hit]))


def test_the_grounding_block_marks_an_expired_entry():
    block = _block(_assertion(stale_after="2020-01-01"))
    assert "复核已过期 2020-01-01" in block


def test_the_grounding_block_stays_clean_for_a_current_entry():
    assert "复核已过期" not in _block(_assertion(stale_after="2099-01-01"))
