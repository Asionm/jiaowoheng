"""Regression coverage for consent, synthetic signals and atomic list adoption."""

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.config import settings
from app.main import app
from app.modules.agent.application import profiling, recommendations
from app.modules.agent.domain.personalization import AdoptTemplate
from app.modules.agent.domain.topics import generic_tasks
from app.modules.health import public as health
from app.modules.identity.infrastructure.security import DUMMY_HASH
from app.modules.planning import public as planning

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="A dedicated migrated test DB is required")


@pytest.fixture
def population():
    users = [uuid4() for _ in range(12)]
    username = f"portrait_{uuid4().hex}"
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        for index, user in enumerate(users):
            conn.execute(
                "INSERT INTO identity.users(id,display_name) VALUES (%s,'Portrait test')", (user,)
            )
            conn.execute(
                "INSERT INTO identity.credentials(user_id,username,password_hash) "
                "VALUES (%s,%s,%s)",
                (user, username if index == 0 else f"peer_{user.hex}", DUMMY_HASH),
            )
            for scope in (
                "portrait:chat",
                "portrait:planning",
                "portrait:external",
                "recommendations:contribute",
                "recommendations:personalize",
            ):
                conn.execute(
                    "INSERT INTO identity.consents(user_id,scope,granted_at) VALUES (%s,%s,now())",
                    (user, scope),
                )
            planning.import_list(conn, user, "英语学习", generic_tasks("english"))
            profiling.rebuild_portrait(conn, user)
            recommendations.rebuild_contributions(conn, user)
    client = TestClient(app)
    response = client.post("/api/v1/session", json={"username": username, "password": "jiaowoheng"})
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["jwh_csrf"]
    yield client, users
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "DELETE FROM planning.task_steps WHERE task_id IN (SELECT id FROM "
            "planning.tasks WHERE user_id=ANY(%s))",
            (users,),
        )
        for table in [
            "agent.action_logs",
            "agent.tool_calls",
            "agent.suggestions",
            "agent.memories",
            "agent.messages",
            "agent.template_adoptions",
            "agent.recommendation_feedback",
            "agent.template_contributions",
            "agent.personalization_refresh",
            "planning.focus_sessions",
            "planning.tasks",
            "planning.task_lists",
            "health.device_records",
            "health.checkins",
            "health.exercises",
            "health.meals",
            "integrations.signals",
            "integrations.connections",
            "journal.reports",
            "journal.life_events",
            "identity.consents",
            "identity.sessions",
            "identity.credentials",
        ]:
            conn.execute(f"DELETE FROM {table} WHERE user_id=ANY(%s)", (users,))
        conn.execute("DELETE FROM identity.users WHERE id=ANY(%s)", (users,))


def test_portrait_correction_and_suppression_survive_rebuild(population):
    client, _ = population
    fact = client.get("/api/v1/agent/portrait").json()[0]
    changed = client.patch(
        f"/api/v1/agent/portrait/facts/{fact['id']}",
        json={
            "category": "interest",
            "content": "我更喜欢阅读",
            "feature_key": "reading",
        },
    )
    assert changed.status_code == 200
    rebuilt = client.post("/api/v1/agent/portrait/rebuild").json()
    assert any(f["id"] == fact["id"] and f["feature_key"] == "reading" for f in rebuilt)
    assert client.get("/api/v1/agent/recommendations").json()[0]["topic"] == "reading"
    assert client.delete(f"/api/v1/agent/portrait/facts/{fact['id']}").status_code == 200
    assert all(f["id"] != fact["id"] for f in client.post("/api/v1/agent/portrait/rebuild").json())


def test_ranking_feedback_and_atomic_adoption(population):
    client, users = population
    items = client.get("/api/v1/agent/recommendations").json()
    assert items[0]["topic"] == "english"
    item = items[0]
    assert item["source"] == "community" and item["contributor_count"] >= 10
    body = {
        "request_id": str(uuid4()),
        "version": item["version"],
        "title": "我的英语练习",
        "tasks": item["tasks"][:1],
    }
    route = f"/api/v1/agent/recommendations/{item['id']}/adopt"
    first = client.post(route, json=body)
    assert first.status_code == 200, first.text
    assert client.post(route, json=body).json() == first.json()
    conflict = client.post(route, json={**body, "title": "修改同一个请求"})
    assert conflict.status_code == 409
    task = client.get(f"/api/v1/planning/tasks/{first.json()['task_ids'][0]}").json()
    assert task["task"]["status"] == "pending" and task["task"]["due_at"] is None
    assert len(task["steps"]) == len(body["tasks"][0]["steps"])
    assert [step["title"] for step in task["steps"]] == body["tasks"][0]["steps"]
    next_item = client.get("/api/v1/agent/recommendations").json()[0]
    client.post(
        f"/api/v1/agent/recommendations/{next_item['id']}/feedback", json={"decision": "dismissed"}
    )
    assert all(
        r["id"] != next_item["id"] for r in client.get("/api/v1/agent/recommendations").json()
    )
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM agent.template_adoptions WHERE user_id=%s", (users[0],)
            ).fetchone()[0]
            == 1
        )


def test_consent_revocation_immediately_removes_cohort_and_private_facts(population):
    client, users = population
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "UPDATE identity.consents SET revoked_at=now() WHERE "
            "user_id=ANY(%s) AND scope='recommendations:contribute'",
            (users[1:3],),
        )
    item = next(
        r
        for r in client.get("/api/v1/agent/recommendations?limit=30").json()
        if r["topic"] == "english"
    )
    assert item["source"] == "builtin" and item["contributor_count"] == 0
    scope = next(
        s for s in client.get("/api/v1/me/consents").json() if s["scope"] == "portrait:planning"
    )
    assert (
        client.patch(
            "/api/v1/me/consents/portrait:planning",
            json={"enabled": False, "version": scope["version"]},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/agent/portrait").json() == []


def test_signals_are_owned_and_only_shared_records_enter_portrait(population, monkeypatch):
    client, users = population
    monkeypatch.setattr(
        "app.modules.integrations.application.service.settings", replace(settings, demo_mode=True)
    )
    signal = client.post("/api/v1/integrations/demo/signals", json={"kind": "voice"})
    assert signal.status_code == 200, signal.text
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        other = conn.execute(
            "INSERT INTO integrations.signals(user_id,kind,content) VALUES "
            "(%s,'voice','private') RETURNING id",
            (users[1],),
        ).fetchone()["id"]
    response = client.post(
        "/api/v1/agent/messages",
        json={
            "request_id": str(uuid4()),
            "content": "",
            "context_refs": [{"id": str(other), "kind": "voice"}],
        },
    )
    assert response.status_code == 404
    assert (
        client.post(
            "/api/v1/agent/stream",
            json={
                "request_id": str(uuid4()),
                "context_refs": [{"id": str(other), "kind": "voice"}],
            },
        ).status_code
        == 404
    )
    own = signal.json()
    preview_facts = client.post("/api/v1/agent/portrait/rebuild").json()
    assert not any(e.get("source_id") == own["id"] for f in preview_facts for e in f["evidence"])
    response = client.post(
        "/api/v1/agent/messages",
        json={
            "request_id": str(uuid4()),
            "content": "",
            "context_refs": [{"id": own["id"], "kind": "voice"}],
        },
    )
    assert response.status_code in (200, 201), response.text
    shared_facts = client.post("/api/v1/agent/portrait/rebuild").json()
    assert any(e.get("source_id") == own["id"] for f in shared_facts for e in f["evidence"])
    assert any(
        f["category"] == "time"
        and f["attributes"].get("minutes") == 25
        and f["attributes"].get("time_period") == "evening"
        for f in shared_facts
    )
    assert client.post("/api/v1/integrations/demo/sync").status_code == 200
    records = client.get("/api/v1/integrations/device-records").json()
    assert client.post("/api/v1/integrations/demo/sync").status_code == 200
    assert client.get("/api/v1/integrations/device-records").json() == records
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        day = date.fromisoformat(records[0]["day"])
        zone = ZoneInfo("Asia/Shanghai")
        first = datetime.combine(day, time.min, zone)
        last = first + timedelta(days=1)
        digest = health.health_digest(conn, users[0], first, last)
        assert digest["device_sources"][0]["days"] == 1
        assert digest["device_sources"][0]["steps"] == records[0]["steps"]
    previous_sync = client.get("/api/v1/integrations/connections").json()["last_synced_at"]
    paused = client.patch("/api/v1/integrations/connections/oppo_demo", json={"paused": True})
    assert paused.status_code == 200
    assert paused.json()["last_synced_at"] == previous_sync
    assert client.post("/api/v1/integrations/demo/sync").status_code == 409
    assert client.delete("/api/v1/integrations/connections/oppo_demo/records").status_code == 200
    assert client.get("/api/v1/integrations/device-records").json() == []
    timeline = client.get(f"/api/v1/journal/overview?day={records[0]['day']}").json()["timeline"]
    assert all(event["source_entity_id"] != records[0]["id"] for event in timeline)


def test_simultaneous_adoption_from_two_surfaces_creates_one_list(population):
    client, users = population
    item = client.get("/api/v1/agent/recommendations").json()[0]

    def adopt_once(_):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            data = AdoptTemplate(
                request_id=uuid4(), version=item["version"], title="并发采纳", tasks=item["tasks"]
            )
            return recommendations.adopt(conn, users[0], UUID(item["id"]), data).model_dump(
                mode="json"
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(adopt_once, range(2)))
    assert results[0] == results[1]
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM planning.task_lists WHERE user_id=%s AND title='并发采纳'",
                (users[0],),
            ).fetchone()[0]
            == 1
        )


def test_chat_recommendation_adoption_waits_for_the_same_confirmation_use_case(population):
    client, users = population
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "UPDATE identity.users SET preferences=preferences || "
            "'{\"agent_planning_access\":true}'::jsonb WHERE id=%s",
            (users[0],),
        )
    original_lists = len(client.get("/api/v1/planning/lists").json())
    response = client.post(
        "/api/v1/agent/messages",
        json={"request_id": str(uuid4()), "content": "添加第一张推荐清单"},
    )
    assert response.status_code == 201, response.text
    assert len(client.get("/api/v1/planning/lists").json()) == original_lists
    action = client.get("/api/v1/agent/actions").json()[0]
    assert action["tool"] == "adopt_recommended_list"
    confirmed = client.post(
        f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": action["version"]}
    )
    assert confirmed.status_code == 200, confirmed.text
    assert len(client.get("/api/v1/planning/lists").json()) == original_lists + 1
    again = client.post(
        f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": action["version"]}
    )
    assert again.json()["result"] == confirmed.json()["result"]


def test_similar_user_adoption_counts_before_their_list_is_aggregated(population):
    client, users = population
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        for peer in users[2:]:
            planning.import_list(conn, peer, "阅读", generic_tasks("reading"))
            recommendations.rebuild_contributions(conn, peer)
        template = next(
            item
            for item in recommendations.recommendations(conn, users[1])
            if item.topic == "reading"
        )
        recommendations.adopt(
            conn,
            users[1],
            template.id,
            AdoptTemplate(
                request_id=uuid4(), version=template.version, title="读书练习", tasks=template.tasks
            ),
        )
    item = next(
        r
        for r in client.get("/api/v1/agent/recommendations?limit=30").json()
        if r["topic"] == "reading"
    )
    assert item["source"] == "community"
    assert item["scores"]["neighbors"] > 0
