import os
from datetime import UTC, date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.db import connection
from app.main import app
from app.modules.agent.infrastructure.provider import (
    FALLBACK_NOTE,
    ModelUnavailable,
)
from app.modules.agent.presentation.router import get_provider
from app.modules.identity.infrastructure.security import DUMMY_HASH, digest
from app.modules.journal.application.service import date_bounds

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")

REPLY_BODY = {"output": "模型回复", "result_type": "answer"}


def configure_llm(**overrides):
    from app.core.config import Settings

    settings = Settings()
    values = {
        "llm_api_key": "test-key",
        "llm_base_url": "https://model.example/v1",
        "llm_model": "test-model",
        **overrides,
    }
    for key, value in values.items():
        object.__setattr__(settings, key, value)
    return settings


@pytest.fixture
def account():
    user, username = uuid4(), f"test_{uuid4().hex}"
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Test')", (user,))
        conn.execute(
            "INSERT INTO identity.credentials(user_id,username,password_hash) VALUES (%s,%s,%s)",
            (user, username, DUMMY_HASH),
        )
    yield user, username
    with psycopg.connect(DSN) as conn:
        for table in [
            "agent.action_logs",
            "agent.inquiries",
            "agent.suggestions",
            "agent.memories",
            "agent.messages",
            "journal.reports",
            "journal.life_events",
            "planning.tasks",
            "health.meals",
            "health.exercises",
            "health.checkins",
            "media.assets",
            "identity.sessions",
            "identity.consents",
            "identity.credentials",
        ]:
            # Table names are fixed test constants, never user input.
            conn.execute(f"DELETE FROM {table} WHERE user_id=%s", (user,))
        conn.execute("DELETE FROM identity.users WHERE id=%s", (user,))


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
    return response.json()["user"]


def test_login_csrf_preferences_logout_and_replay(client, account):
    assert client.get("/api/v1/me").status_code == 401
    assert (
        client.post(
            "/api/v1/session", json={"username": account[1], "password": "wrong"}
        ).status_code
        == 401
    )
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT failed_attempts FROM identity.credentials WHERE user_id=%s", (account[0],)
            ).fetchone()[0]
            == 1
        )
    me = sign_in(client, account[1])
    token = client.cookies["jwh_session"]
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT user_id FROM identity.sessions WHERE token_hash=%s", (digest(token),)
            ).fetchone()[0]
            == account[0]
        )
    missing_csrf = client.post(
        "/api/v1/planning/tasks", json={"title": "csrf"}, headers={"X-CSRF-Token": ""}
    )
    assert missing_csrf.status_code == 403
    denied_origin = client.put(
        "/api/v1/me/preferences", json=me["preferences"], headers={"Origin": "https://evil.example"}
    )
    assert denied_origin.status_code == 403
    me["preferences"]["agent_planning_access"] = True
    assert client.put("/api/v1/me/preferences", json=me["preferences"]).status_code == 200
    assert client.get("/api/v1/me").json()["preferences"]["agent_planning_access"] is True
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT revoked_at FROM identity.consents "
                "WHERE user_id=%s AND scope='agent:planning:read'",
                (account[0],),
            ).fetchone()[0]
            is None
        )
    assert (
        client.patch(
            "/api/v1/me", json={"display_name": "新称呼", "timezone": "Unknown/Timezone"}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/v1/me", json={"display_name": "新称呼", "timezone": "Asia/Shanghai"}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/me").json()["display_name"] == "新称呼"
    assert client.delete("/api/v1/session").status_code == 200
    assert client.get("/api/v1/me", headers={"Cookie": f"jwh_session={token}"}).status_code == 401


def test_message_persistence_idempotency_and_authorization(client, account):
    me = sign_in(client, account[1])
    client.post("/api/v1/planning/tasks", json={"title": "Private task"})
    body = {"content": "回顾最近的记录", "request_id": str(uuid4())}
    first = client.post("/api/v1/agent/messages", json=body)
    assert first.status_code == 201, first.text
    assert "授权" in first.json()[1]["content"]
    assert client.post("/api/v1/agent/messages", json=body).json() == first.json()
    assert len(client.get("/api/v1/agent/messages").json()) == 2
    body["content"] = "different"
    assert client.post("/api/v1/agent/messages", json=body).status_code == 409
    me["preferences"]["agent_planning_access"] = True
    client.put("/api/v1/me/preferences", json=me["preferences"])
    with psycopg.connect(DSN) as conn:
        conn.execute(
            """INSERT INTO journal.life_events
            (user_id,source_module,source_entity_id,event_type,occurred_at,status,title)
            VALUES (%s,'health',%s,'health.meal.recorded.v1',now(),'recorded','Secret meal')""",
            (account[0], uuid4()),
        )
    result = client.post(
        "/api/v1/agent/messages", json={"content": "总结", "request_id": str(uuid4())}
    )
    assert "计划 1 条" in result.json()[1]["content"]
    assert "健康 0 条" in result.json()[1]["content"]
    me["preferences"]["agent_planning_access"] = False
    client.put("/api/v1/me/preferences", json=me["preferences"])
    result = client.post(
        "/api/v1/agent/messages", json={"content": "总结", "request_id": str(uuid4())}
    )
    assert "授权" in result.json()[1]["content"]
    assert client.get("/api/v1/agent/status").json()["model_connected"] is False


def test_chart_matches_events_and_reports_are_upserted(client, account):
    sign_in(client, account[1])
    chosen = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    client.post("/api/v1/planning/tasks", json={"title": "Timeline task"})
    result = client.get(f"/api/v1/journal/overview?day={chosen}")
    assert result.status_code == 200, result.text
    data = result.json()
    assert len(data["days"]) == 7
    assert data["total"] == data["planning"] == 1
    assert data["completed"] == 0
    assert data["timeline"][0]["status"] == "planned"
    url = f"/api/v1/journal/reports?day={chosen}&kind=weekly"
    first = client.post(url).json()
    second = client.post(url).json()
    assert first["id"] == second["id"]
    assert "journal.life_events" in first["content"]["source"]
    assert "planning.focus_sessions" in first["content"]["source"]
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM journal.reports WHERE user_id=%s", (account[0],)
            ).fetchone()[0]
            == 1
        )


def test_task_update_completion_and_calendar_query(client, account):
    sign_in(client, account[1])
    due = "2026-12-01T09:00:00+08:00"
    task = client.post(
        "/api/v1/planning/tasks",
        json={"title": "复习英语", "due_at": due, "estimated_minutes": 45},
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]
    missing = client.patch(
        f"/api/v1/planning/tasks/{uuid4()}", json={"status": "completed", "version": 1}
    )
    assert missing.status_code == 404
    stale = client.patch(
        f"/api/v1/planning/tasks/{task_id}", json={"status": "completed", "version": 9}
    )
    assert stale.status_code == 409
    empty_month = client.get(
        "/api/v1/planning/tasks",
        params={"due_from": "2027-01-01T00:00:00+00:00", "due_to": "2027-02-01T00:00:00+00:00"},
    )
    assert empty_month.json() == []
    month = client.get(
        "/api/v1/planning/tasks",
        params={"due_from": "2026-11-25T00:00:00+00:00", "due_to": "2026-12-31T00:00:00+00:00"},
    )
    assert [row["id"] for row in month.json()] == [task_id]

    completed = client.patch(
        f"/api/v1/planning/tasks/{task_id}", json={"status": "completed", "version": 1}
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"
    assert completed.json()["version"] == 2
    chosen = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    data = client.get(f"/api/v1/journal/overview?day={chosen}").json()
    assert data["completed"] >= 1
    assert any(e["status"] == "completed" for e in data["timeline"])

    edited = client.patch(
        f"/api/v1/planning/tasks/{task_id}",
        json={"title": "复习英语单词", "due_at": None, "version": 2},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "复习英语单词"
    assert edited.json()["due_at"] is None
    reopened = client.patch(
        f"/api/v1/planning/tasks/{task_id}", json={"status": "pending", "version": 3}
    )
    assert reopened.json()["status"] == "pending"
    listed = client.get("/api/v1/planning/tasks", params={"status": "pending"})
    assert any(row["id"] == task_id for row in listed.json())
    cancelled = client.patch(
        f"/api/v1/planning/tasks/{task_id}", json={"status": "cancelled", "version": 4}
    )
    assert cancelled.json()["status"] == "cancelled"
    assert client.get("/api/v1/planning/tasks", params={"status": "pending"}).json() == []


def test_task_important_and_checklist_steps(client, account):
    sign_in(client, account[1])
    created = client.post("/api/v1/planning/tasks", json={"title": "准备小组展示"})
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]

    starred = client.patch(
        f"/api/v1/planning/tasks/{task_id}", json={"important": True, "version": 1}
    )
    assert starred.status_code == 200, starred.text
    assert starred.json()["important"] is True
    assert starred.json()["version"] == 2
    unstarred = client.patch(
        f"/api/v1/planning/tasks/{task_id}", json={"important": False, "version": 2}
    )
    assert unstarred.json()["important"] is False
    client.patch(f"/api/v1/planning/tasks/{task_id}", json={"important": True, "version": 3})

    first = client.post(f"/api/v1/planning/tasks/{task_id}/steps", json={"title": "写大纲"})
    assert first.status_code == 201, first.text
    step_id = first.json()["id"]
    dup = client.post(f"/api/v1/planning/tasks/{task_id}/steps", json={"title": "写大纲"})
    assert dup.status_code == 409
    second = client.post(f"/api/v1/planning/tasks/{task_id}/steps", json={"title": "做幻灯片"})
    assert second.status_code == 201

    missing_owner = client.post(
        f"/api/v1/planning/tasks/{uuid4()}/steps", json={"title": "孤儿步骤"}
    )
    assert missing_owner.status_code == 404

    listed = client.get("/api/v1/planning/tasks").json()
    row = next(t for t in listed if t["id"] == task_id)
    assert row["important"] is True
    assert row["total_steps"] == 2 and row["done_steps"] == 0

    done = client.patch(
        f"/api/v1/planning/tasks/{task_id}/steps/{step_id}",
        json={"completed": True},
    )
    assert done.status_code == 200, done.text
    assert done.json()["completed"] is True
    renamed = client.patch(
        f"/api/v1/planning/tasks/{task_id}/steps/{step_id}",
        json={"title": "写提纲"},
    )
    assert renamed.json()["title"] == "写提纲"

    detail = client.get(f"/api/v1/planning/tasks/{task_id}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["task"]["done_steps"] == 1
    assert [s["title"] for s in body["steps"]] == ["写提纲", "做幻灯片"]

    removed = client.delete(f"/api/v1/planning/tasks/{task_id}/steps/{step_id}")
    assert removed.status_code == 200, removed.text
    gone = client.get(f"/api/v1/planning/tasks/{task_id}").json()
    assert len(gone["steps"]) == 1 and gone["task"]["total_steps"] == 1
    assert client.delete(f"/api/v1/planning/tasks/{task_id}/steps/{step_id}").status_code == 404


def test_task_lists_group_and_keep_tasks(client, account):
    sign_in(client, account[1])
    created = client.post("/api/v1/planning/lists", json={"title": "学习"})
    assert created.status_code == 201, created.text
    list_id = created.json()["id"]

    dup = client.post("/api/v1/planning/lists", json={"title": "学习"})
    assert dup.status_code == 409

    task = client.post(
        "/api/v1/planning/tasks",
        json={"title": "复习英语单词", "list_id": list_id},
    )
    assert task.status_code == 201, task.text
    assert task.json()["list_id"] == list_id

    other = client.post("/api/v1/planning/tasks", json={"title": "自由待办"})
    assert other.json()["list_id"] is None

    orphan = client.post(
        "/api/v1/planning/tasks",
        json={"title": "孤儿", "list_id": str(uuid4())},
    )
    assert orphan.status_code == 404

    renamed = client.patch(f"/api/v1/planning/lists/{list_id}", json={"title": "课程学习"})
    assert renamed.status_code == 200 and renamed.json()["title"] == "课程学习"

    removed = client.delete(f"/api/v1/planning/lists/{list_id}")
    assert removed.status_code == 200
    kept = client.get("/api/v1/planning/tasks").json()
    assert any(t["title"] == "复习英语单词" and t["list_id"] is None for t in kept)


def test_focus_session_records_timeline(client, account):
    sign_in(client, account[1])
    created = client.post("/api/v1/planning/tasks", json={"title": "晨跑五公里"})
    task_id = created.json()["id"]

    bad = client.post(
        "/api/v1/planning/focus",
        json={"minutes": 0, "status": "completed"},
    )
    assert bad.status_code == 422
    orphan = client.post(
        "/api/v1/planning/focus",
        json={"task_id": str(uuid4()), "minutes": 25, "status": "completed"},
    )
    assert orphan.status_code == 404

    linked = client.post(
        "/api/v1/planning/focus",
        json={"task_id": task_id, "minutes": 25, "status": "completed"},
    )
    assert linked.status_code == 201, linked.text
    body = linked.json()
    assert body["task_title"] == "晨跑五公里"
    assert body["minutes"] == 25 and body["status"] == "completed"

    cancelled = client.post(
        "/api/v1/planning/focus",
        json={"minutes": 0, "status": "cancelled"},
    )
    assert cancelled.status_code == 201
    assert cancelled.json()["minutes"] == 0

    sessions = client.get("/api/v1/planning/focus").json()
    assert len(sessions) == 2
    assert {s["status"] for s in sessions} == {"completed", "cancelled"}

    overview = client.get("/api/v1/journal/overview").json()
    focus_events = [e for e in overview["timeline"] if "专注" in e["title"]]
    assert any("晨跑五公里" in e["title"] for e in focus_events)


def test_health_manual_records_reach_timeline(client, account):
    sign_in(client, account[1])
    assert client.post("/api/v1/health/meals", json={"items": ["  "]}).status_code == 422
    assert (
        client.post(
            "/api/v1/health/meals",
            json={"items": ["米饭"], "energy_min_kcal": 500, "energy_max_kcal": 400},
        ).status_code
        == 422
    )
    assert client.post("/api/v1/health/checkins", json={}).status_code == 422
    meal = client.post(
        "/api/v1/health/meals",
        json={"items": ["米饭", "青菜"], "energy_min_kcal": 400, "energy_max_kcal": 600},
    )
    assert meal.status_code == 201, meal.text
    assert meal.json()["items"] == ["米饭", "青菜"]
    assert meal.json()["source"] == "manual"
    exercise = client.post(
        "/api/v1/health/exercises", json={"activity": "跑步", "duration_minutes": 30}
    )
    assert exercise.status_code == 201, exercise.text
    checkin = client.post("/api/v1/health/checkins", json={"sleep_hours": 7.5, "stress_rating": 3})
    assert checkin.status_code == 201, checkin.text
    assert client.get("/api/v1/health/meals").json()[0]["id"] == meal.json()["id"]
    assert len(client.get("/api/v1/health/exercises").json()) == 1
    assert len(client.get("/api/v1/health/checkins").json()) == 1
    chosen = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    data = client.get(f"/api/v1/journal/overview?day={chosen}").json()
    assert data["health"] == 3
    titles = [event["title"] for event in data["timeline"]]
    assert any("米饭" in title for title in titles)
    assert any("跑步" in title for title in titles)
    assert any("睡眠" in title for title in titles)
    # 回顾要给出健康的实质内容，而不只是事件条数。
    digest = data["health_digest"]
    assert digest["meals"] == 1 and digest["energy_kcal"] == 500  # (400+600)/2
    assert digest["exercises"] == 1 and digest["exercise_minutes"] == 30
    assert digest["checkins"] == 1 and digest["sleep_hours"] == 7.5
    assert digest["stress_rating"] == 3
    assert "运动 30 分钟" in data["day_summary"]
    assert "约 500 千卡" in data["day_summary"]
    today_point = data["days"][-1]
    assert today_point["exercise_minutes"] == 30
    assert today_point["energy_kcal"] == 500
    assert today_point["sleep_hours"] == 7.5
    week = client.get(f"/api/v1/journal/week?day={chosen}").json()
    assert week["health_digest"]["exercise_minutes"] == 30
    assert "健康方面：运动 30 分钟" in week["summary"]
    assert week["days"][date.fromisoformat(chosen).weekday()]["exercise_minutes"] == 30
    report = client.post(f"/api/v1/journal/reports?day={chosen}&kind=daily").json()
    assert report["content"]["facts"]["health"]["exercise_minutes"] == 30


class _BrokenProvider:
    def reply(self, content, context):
        raise ModelUnavailable("model endpoint down")


def test_agent_uses_configured_model_and_degrades_honestly(client, account):
    sign_in(client, account[1])
    from app.modules.agent.infrastructure.provider import OpenJiuwenProvider

    model_provider = OpenJiuwenProvider(
        configure_llm(),
        agent_factory=lambda settings, context: object(),
        runner=lambda agent, content: REPLY_BODY,
    )
    app.dependency_overrides[get_provider] = lambda: model_provider
    try:
        body = {"content": "你好", "request_id": str(uuid4())}
        first = client.post("/api/v1/agent/messages", json=body)
        assert first.status_code == 201, first.text
        assert first.json()[1]["content"] == "模型回复"
        assert client.post("/api/v1/agent/messages", json=body).json() == first.json()
    finally:
        app.dependency_overrides.pop(get_provider, None)
    app.dependency_overrides[get_provider] = lambda: _BrokenProvider()
    try:
        result = client.post(
            "/api/v1/agent/messages",
            json={"content": "你好", "request_id": str(uuid4())},
        )
        assert result.status_code == 201, result.text
        assert result.json()[1]["content"].endswith(FALLBACK_NOTE)
    finally:
        app.dependency_overrides.pop(get_provider, None)


def test_expired_session_and_account_lock(client, account):
    sign_in(client, account[1])
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "UPDATE identity.sessions SET expires_at=now()-interval '1 second' WHERE user_id=%s",
            (account[0],),
        )
        conn.execute(
            "UPDATE identity.credentials SET failed_attempts=9 WHERE user_id=%s", (account[0],)
        )
    assert client.get("/api/v1/me").status_code == 401
    credentials = {"username": account[1], "password": "wrong"}
    assert client.post("/api/v1/session", json=credentials).status_code == 401
    credentials["password"] = "jiaowoheng"
    assert client.post("/api/v1/session", json=credentials).status_code == 401


def test_dst_date_boundaries():

    start, end = date_bounds(date(2026, 3, 8), "America/New_York")
    assert (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() == 23 * 3600


def test_other_users_messages_and_events_are_not_exposed(client, account):
    other = uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Other')", (other,))
        conn.execute(
            "INSERT INTO agent.messages(user_id,role,content) VALUES (%s,'user','Private other')",
            (other,),
        )
        conn.execute(
            """INSERT INTO journal.life_events
            (user_id,source_module,source_entity_id,event_type,occurred_at,status,title)
            VALUES (%s,'health',%s,'health.meal.recorded.v1',now(),'recorded','Private other')""",
            (other, uuid4()),
        )
    try:
        sign_in(client, account[1])
        assert client.get("/api/v1/agent/messages").json() == []
        data = client.get("/api/v1/journal/overview").json()
        assert data["total"] == 0 and data["timeline"] == []
    finally:
        with psycopg.connect(DSN) as conn:
            conn.execute("DELETE FROM agent.messages WHERE user_id=%s", (other,))
            conn.execute("DELETE FROM journal.life_events WHERE user_id=%s", (other,))
            conn.execute("DELETE FROM identity.users WHERE id=%s", (other,))
