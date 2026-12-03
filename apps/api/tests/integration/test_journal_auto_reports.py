"""自动每日小结与自然周回顾集成测试（docs/09 §7/§8）。

覆盖：worker 生成昨日日报与修订（晚到数据并入）、自然周报告周期口径、
偏好开关静默、rolling weekly（近七天回顾）语义不变、无记录不评价。
"""

import os
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.bootstrap_services import configure_services
from app.core.db import connection
from app.main import app
from app.modules.agent.application.proactive import scheduled_reflections
from app.modules.identity.infrastructure.security import DUMMY_HASH
from tests.integration.conftest import purge_user

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")


@pytest.fixture
def account():
    user, username = uuid.uuid4(), f"rpt_{uuid.uuid4().hex}"
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Rpt')", (user,))
        conn.execute(
            "INSERT INTO identity.credentials(user_id,username,password_hash) VALUES (%s,%s,%s)",
            (user, username, DUMMY_HASH),
        )
    yield user, username
    purge_user(user)


@pytest.fixture
def client():
    def db():
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            yield conn

    app.dependency_overrides[connection] = db
    with TestClient(app) as test:
        yield test
    app.dependency_overrides.clear()


def sign_in(client, username):
    response = client.post("/api/v1/session", json={"username": username, "password": "jiaowoheng"})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = client.cookies["jwh_csrf"]


def add_event(user, module, event_type, occurred_at, title="测试记录"):
    with psycopg.connect(DSN) as conn:
        conn.execute(
            """INSERT INTO journal.life_events(user_id,source_module,source_entity_id,
                event_type,occurred_at,status,title)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (user, module, uuid.uuid4(), event_type, occurred_at, "completed", title),
        )
        conn.commit()


def add_focus(user, start, end):
    with psycopg.connect(DSN) as conn:
        conn.execute(
            """INSERT INTO planning.focus_sessions(user_id,start_at,end_at,status)
            VALUES (%s,%s,%s,'completed')""",
            (user, start, end),
        )
        conn.commit()


def daily_reports(client):
    return [r for r in client.get("/api/v1/journal/reports?kind=daily").json()]


def run_worker(user):
    """独立于 GET，模拟本地上午 worker 的一次处理。"""

    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(ZoneInfo("Asia/Shanghai")).replace(hour=9).astimezone(tz)

    configure_services()
    with patch("app.modules.agent.application.proactive.datetime", Morning):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            scheduled_reflections(conn, user)


def test_daily_report_generated_and_revised(client, account):
    user, username = account
    sign_in(client, username)
    # 昨天（本地 Asia/Shanghai）：UTC 昨日 10:00 落在本地昨天 [00:00,24:00)
    base = datetime.now(ZoneInfo("Asia/Shanghai")).replace(
        hour=10, minute=0, second=0, microsecond=0
    ).astimezone(UTC) - timedelta(days=1)
    add_event(user, "planning", "planning.task.completed.v1", base, "写完引言")
    add_event(user, "health", "health.meal.recorded.v1", base, "午餐记录")
    add_focus(user, base - timedelta(hours=1), base)

    assert daily_reports(client) == []  # 读取页面不会隐式调用模型
    run_worker(user)
    daily = daily_reports(client)
    assert len(daily) == 1
    content = daily[0]["content"]
    assert "完成" in content["headline"] or "专注" in content["headline"]
    assert content["facts"]["tasks_completed"] == 1
    assert content["facts"]["focus_minutes"] == 60
    assert content["facts"]["health_records"] == 1

    # 晚到数据并入：同一天再补一条 → 修订（同一条报告，generated_at 更新）
    generated_before = daily[0]["generated_at"]
    add_event(user, "planning", "planning.task.completed.v1", base, "又完成一件")
    run_worker(user)
    daily = daily_reports(client)
    assert len(daily) == 1
    assert daily[0]["content"]["facts"]["tasks_completed"] == 2
    assert daily[0]["generated_at"] >= generated_before


def test_natural_week_period_is_last_monday_to_sunday(client, account):
    sign_in(client, account[1])
    run_worker(account[0])
    reports = client.get("/api/v1/journal/reports?kind=natural_week").json()
    weeks = [r for r in reports if r["report_type"] == "natural_week"]
    assert len(weeks) == 1
    start = datetime.fromisoformat(weeks[0]["period_start"]).date()
    end = datetime.fromisoformat(weeks[0]["period_end"]).date()
    assert (end - start).days == 6  # 周一至周日
    assert start.weekday() == 0 and end.weekday() == 6
    # 完整周期都在过去（不含今天所在的进行中一周）
    assert end < datetime.now().date()


def test_empty_period_does_not_invent_records(client, account):
    sign_in(client, account[1])
    run_worker(account[0])
    daily = daily_reports(client)
    assert len(daily) == 1
    # docs/09 §7.3：完全无记录显示"还没有留下记录"，不生成"你今天休息了"
    assert "还没有留下记录" in daily[0]["content"]["headline"]
    assert daily[0]["content"]["facts"]["tasks_completed"] == 0


def test_preference_switches_silence_auto_reports(client, account):
    user, username = account
    sign_in(client, username)
    client.put("/api/v1/me/preferences", json={"daily_summary": False, "weekly_summary": False})
    run_worker(user)
    assert client.get("/api/v1/journal/reports").json() == []
    # 手动生成不受偏好影响（docs/09 §11：事实报告与手动查看始终可用）
    manual = client.post("/api/v1/journal/reports?kind=daily")
    assert manual.status_code == 200


def test_rolling_weekly_semantics_unchanged(client, account):
    """近七天回顾（以所选日结束）口径保持不变，docs/09 §8.1。"""
    sign_in(client, account[1])
    report = client.post("/api/v1/journal/reports?kind=weekly").json()
    start = datetime.fromisoformat(report["period_start"]).date()
    end = datetime.fromisoformat(report["period_end"]).date()
    assert (end - start).days == 6
    # natural_week 是独立类型，rolling weekly 不受其影响
    kinds = {r["report_type"] for r in client.get("/api/v1/journal/reports").json()}
    assert "natural_week" not in kinds or report["report_type"] == "weekly"


def test_completion_deduplicates_and_later_reopening_does_not_rewrite_the_past(account):
    from app.modules.journal.infrastructure.repository import activity_stats

    configure_services()
    end = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=1)
    entity = uuid.uuid4()
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        for occurred_at, event in [
            (start + timedelta(hours=1), "completed"),
            (start + timedelta(hours=2), "completed"),
            (end + timedelta(hours=1), "reopened"),
        ]:
            conn.execute(
                """INSERT INTO journal.life_events(user_id,source_module,source_entity_id,
                event_type,occurred_at,status,title)
                VALUES (%s,'planning',%s,%s,%s,%s,'biology')""",
                (
                    account[0],
                    entity,
                    f"planning.task.{event}.v1",
                    occurred_at,
                    "completed" if event == "completed" else "planned",
                ),
            )
        assert activity_stats(conn, account[0], start, end)["tasks_completed"] == 1
        assert (
            activity_stats(conn, account[0], start, end + timedelta(days=1))["tasks_completed"] == 0
        )
