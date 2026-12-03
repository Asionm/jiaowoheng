import os
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest

from app.modules.agent.application.reflections import render_reflection
from app.modules.agent.infrastructure.tool_runtime import ToolRuntime
from app.modules.journal.application.reflections import configure_renderer
from tests.integration.test_common import sign_in

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Dedicated migrated test database required")


def source_message(client, user):
    with psycopg.connect(DSN) as conn:
        return str(
            conn.execute(
                """INSERT INTO agent.messages(user_id,role,content)
                VALUES (%s,'user','test action') RETURNING id""",
                (user,),
            ).fetchone()[0]
        )


def propose(client, user, tool, arguments):
    response = client.post(
        "/api/v1/agent/actions",
        json={
            "tool": tool,
            "arguments": arguments,
            "source_message_id": source_message(client, user),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["proposal"]


def test_proposal_is_not_a_write_and_confirmation_is_idempotent(client, account):
    sign_in(client, account[1])
    action = propose(client, account[0], "create_task", {"title": "review biology"})
    assert client.get("/api/v1/planning/tasks").json() == []
    url = f"/api/v1/agent/actions/{action['id']}/confirm"
    first = client.post(url, json={"version": action["version"]})
    assert first.status_code == 200, first.text
    second = client.post(url, json={"version": action["version"]})
    assert second.json()["result"]["id"] == first.json()["result"]["id"]
    assert len(client.get("/api/v1/planning/tasks").json()) == 1
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM agent.action_logs WHERE user_id=%s", (account[0],)
            ).fetchone()[0]
            == 1
        )


def test_mood_preserves_words_without_inventing_a_score(client, account):
    sign_in(client, account[1])
    action = propose(
        client, account[0], "record_checkin", {"mood_note": "今天心里有点烦，但想先休息一下"}
    )
    assert client.get("/api/v1/health/checkins").json() == []
    result = client.post(f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": 1})
    assert result.status_code == 200, result.text
    records = client.get("/api/v1/health/checkins").json()
    assert records[0]["mood_note"] == action["arguments"]["mood_note"]
    assert records[0]["stress_rating"] is None
    assert records[0]["energy_rating"] is None


def test_focus_command_does_not_forge_a_completed_session(client, account):
    sign_in(client, account[1])
    action = propose(client, account[0], "start_focus", {"minutes": 15})
    result = client.post(f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": 1})
    assert result.json()["result"]["client_action"] == "start_focus"
    assert result.json()["result"]["minutes"] == 15
    assert client.get("/api/v1/planning/focus").json() == []


def test_refined_focus_command_replaces_the_card_and_invalidates_old_confirmation(client, account):
    sign_in(client, account[1])
    source = source_message(client, account[0])

    def command(minutes):
        return client.post(
            "/api/v1/agent/actions",
            json={
                "tool": "start_focus",
                "arguments": {"minutes": minutes},
                "source_message_id": source,
            },
        ).json()

    first = command(25)["proposal"]
    revised = command(15)["proposal"]
    assert revised["id"] == first["id"] and revised["version"] == first["version"] + 1
    assert len(client.get("/api/v1/agent/actions").json()) == 1
    url = f"/api/v1/agent/actions/{first['id']}/confirm"
    assert client.post(url, json={"version": first["version"]}).status_code == 409
    assert client.post(url, json={"version": revised["version"]}).json()["result"]["minutes"] == 15
    after = command(5)
    assert after["status"] == "handled" and after["proposal"]["result"]["minutes"] == 15


def test_changed_target_requires_a_fresh_proposal_and_revoked_consent_blocks_it(client, account):
    sign_in(client, account[1])
    client.put("/api/v1/me/preferences", json={"agent_planning_access": True})
    task = client.post("/api/v1/planning/tasks", json={"title": "biology"}).json()
    action = propose(
        client,
        account[0],
        "update_task",
        {
            "task_id": task["id"],
            "version": task["version"],
            "status": "completed",
        },
    )
    assert action["evidence"]["target_title"] == "biology"
    client.patch(
        f"/api/v1/planning/tasks/{task['id']}",
        json={
            "version": task["version"],
            "title": "updated biology",
        },
    )
    response = client.post(f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": 1})
    assert response.status_code == 409
    assert client.get("/api/v1/planning/tasks").json()[0]["status"] == "pending"
    client.put("/api/v1/me/preferences", json={"agent_planning_access": False})
    assert (
        client.post(
            f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": 1}
        ).status_code
        == 403
    )


def test_briefing_respects_quiet_hours_consent_and_shared_dismissal(client, account):
    from unittest.mock import patch
    from zoneinfo import ZoneInfo

    sign_in(client, account[1])
    today = datetime.now(ZoneInfo("Asia/Shanghai"))
    client.post(
        "/api/v1/planning/tasks",
        json={
            "title": "today's biology",
            "due_at": today.replace(hour=20).isoformat(),
        },
    )

    class Clock(datetime):
        hour = 10

        @classmethod
        def now(cls, tz=None):
            return today.replace(hour=cls.hour).astimezone(tz)

    with patch("app.modules.agent.application.proactive.datetime", Clock):
        assert client.get("/api/v1/agent/briefing").json() is None
        client.put("/api/v1/me/preferences", json={"agent_planning_access": True})
        Clock.hour = 23
        assert client.get("/api/v1/agent/briefing").json() is None
        Clock.hour = 10
        item = client.get("/api/v1/agent/briefing").json()
        assert item["kind"] == "task" and "biology" in item["body"]
        response = client.post(f"/api/v1/agent/briefing/task/{item['id']}/dismiss")
        assert response.status_code == 200
        assert client.get("/api/v1/planning/suggestions").json() == []
        assert client.get("/api/v1/agent/briefing").json() is None


def test_tools_enforce_read_consent_and_reject_unknown_arguments(client, account):
    sign_in(client, account[1])
    assert (
        client.post(
            "/api/v1/agent/actions", json={"tool": "get_tasks", "arguments": {}}
        ).status_code
        == 403
    )
    assert (
        client.post("/api/v1/agent/actions", json={"tool": "shell", "arguments": {}}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/agent/actions",
            json={"tool": "create_task", "arguments": {"title": "x", "user_id": str(uuid4())}},
        ).status_code
        == 422
    )
    action = propose(client, account[0], "create_task", {"title": "x"})
    assert (
        client.post(
            f"/api/v1/agent/actions/{action['id']}/feedback", json={"action": "dismiss"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": 1}
        ).status_code
        == 409
    )


def test_every_tool_call_is_traced_with_its_outcome(client, account):
    """模型到底调没调用工具、参数错在哪，日志滚掉之后也要查得到。"""
    sign_in(client, account[1])
    message_id = source_message(client, account[0])
    runtime = ToolRuntime(DSN, account[0], message_id)
    assert runtime.call("get_preferences", {})["status"] == "read"
    rejected = runtime.call("start_focus", {"minutes": "many"})
    assert rejected["status"] == "error" and "minutes" in rejected["message"]
    assert runtime.proposed is False
    assert client.get("/api/v1/agent/actions").json() == []
    assert runtime.call("start_focus", {"minutes": 40})["status"] == "awaiting_confirmation"
    with psycopg.connect(DSN) as conn:
        rows = conn.execute(
            """SELECT tool,status,error,arguments FROM agent.tool_calls
            WHERE message_id=%s ORDER BY id""",
            (message_id,),
        ).fetchall()
    assert [(row[0], row[1]) for row in rows] == [
        ("get_preferences", "read"),
        ("start_focus", "error"),
        ("start_focus", "awaiting_confirmation"),
    ]
    assert "minutes" in rows[1][2]
    assert rows[2][3] == {"minutes": 40}


def test_diary_uses_authorized_snapshot_caches_and_redacts_after_revocation(client, account):
    me = sign_in(client, account[1])
    me["preferences"]["agent_planning_access"] = True
    client.put("/api/v1/me/preferences", json=me["preferences"])
    client.post("/api/v1/planning/tasks", json={"title": "plan a small biology review"})
    calls = []

    def renderer(snapshot):
        calls.append(snapshot)
        return {
            "method": "model_diary_v1",
            "headline": "A small beginning",
            "diary": "Today you left a small plan for biology. "
            "It is still a plan, rather than a completed session.",
        }

    configure_renderer(renderer)
    try:
        day = datetime.now(UTC).astimezone().date().isoformat()
        # Use the user's local date rather than the host's configured timezone.
        from zoneinfo import ZoneInfo

        day = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        url = f"/api/v1/journal/reports?day={day}&kind=daily"
        first = client.post(url)
        assert first.status_code == 200, first.text
        assert first.json()["content"]["method"] == "model_diary_v1"
        assert len(calls) == 1 and calls[0]["data_scopes"] == ["planning"]
        assert "health" not in calls[0]
        assert client.post(url).json()["id"] == first.json()["id"]
        assert len(calls) == 1
        me["preferences"]["agent_planning_access"] = False
        client.put("/api/v1/me/preferences", json=me["preferences"])
        reports = client.get("/api/v1/journal/reports").json()
        assert all("diary" not in r["content"] for r in reports)
        assert len(calls) == 1  # A GET never performs background model generation.
    finally:
        configure_renderer(render_reflection)
