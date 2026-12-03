from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.agent.application.initiative import _deadline_notices, _row_view


def test_today_is_not_crowded_out_by_overdue_tasks():
    zone = ZoneInfo("Asia/Shanghai")
    now = datetime(2026, 11, 19, 16, tzinfo=zone)
    due = [{"title": "今天的报告", "due_at": now}]
    overdue = [{"title": f"旧任务 {i}", "due_at": now - timedelta(days=i)} for i in range(1, 4)]
    notices = _deadline_notices(due, overdue, [], zone, now.date())
    assert len(notices) == 3
    assert "今天的报告" in notices[0].text
    assert "还来得及" not in notices[0].text


def test_progress_does_not_claim_a_conversation_that_never_happened():
    row = {
        "id": uuid4(),
        "slot": 2,
        "kind": "progress",
        "prompt": "choice",
        "question": "上午说的那件事，现在到哪一步了？",
        "options": [],
        "planned_at": datetime.now(UTC),
        "status": "pending",
        "answer": None,
        "evidence": {"note": "没有进展也算一句实话。"},
    }
    assert "上午说的" not in _row_view(row, None).question
    note = "早上你说的是「整理数据」。"
    assert _row_view(row, note).evidence_note == note
    assert _row_view(row, note).question == row["question"]
