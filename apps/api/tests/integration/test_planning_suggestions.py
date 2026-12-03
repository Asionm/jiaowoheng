"""待办主动建议（第一期：到期任务准备）集成测试。

覆盖：事实生成与幂等去重、同屏一条、先不用不复活、稍后按日恢复、
确认改期（乐观锁重验、重复确认拦截）、proactive 关闭静默、目标变更失效。
"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.db import connection
from app.main import app
from app.modules.identity.infrastructure.security import DUMMY_HASH
from tests.integration.conftest import purge_user

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")


@pytest.fixture
def account():
    user, username = uuid.uuid4(), f"sugg_{uuid.uuid4().hex}"
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Sugg')", (user,))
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


def create_task(client, title, due_at):
    response = client.post("/api/v1/planning/tasks", json={"title": title, "due_at": due_at})
    assert response.status_code == 201, response.text
    return response.json()


def due_today():
    # 客户端/服务端默认时区 Asia/Shanghai；给一个今天 23:59 的到期时间（UTC 表示）。
    local_end = datetime.now(UTC) + timedelta(hours=8)
    end_of_day = local_end.replace(hour=15, minute=59, second=0, microsecond=0)  # 本地 23:59
    return end_of_day.isoformat()


def test_due_today_and_overdue_one_at_a_time(client, account):
    sign_in(client, account[1])
    overdue = create_task(client, "已逾期三天", (datetime.now(UTC) - timedelta(days=3)).isoformat())
    today = create_task(client, "今天到期", due_today())

    data = client.get("/api/v1/planning/suggestions").json()
    # 同屏最多一条：最紧急（最早 due_at）在前
    assert len(data) == 1
    assert data[0]["kind"] == "overdue"
    assert data[0]["task"]["id"] == overdue["id"]
    assert data[0]["days_over"] == 3

    # 处理掉 overdue 后，due_today 这条补位
    assert client.post(f"/api/v1/planning/suggestions/{data[0]['id']}/dismiss").status_code == 200
    data = client.get("/api/v1/planning/suggestions").json()
    assert len(data) == 1 and data[0]["task"]["id"] == today["id"]


def test_dismiss_never_revives_and_idempotent_generation(client, account):
    sign_in(client, account[1])
    create_task(client, "今天到期", due_today())
    first = client.get("/api/v1/planning/suggestions").json()[0]
    client.post(f"/api/v1/planning/suggestions/{first['id']}/dismiss")
    # 再次访问（重新同步事实）也不复活
    assert client.get("/api/v1/planning/suggestions").json() == []


def test_postpone_resumes_next_day(client, account):
    sign_in(client, account[1])
    create_task(client, "今天到期", due_today())
    first = client.get("/api/v1/planning/suggestions").json()[0]
    client.post(f"/api/v1/planning/suggestions/{first['id']}/postpone")
    assert client.get("/api/v1/planning/suggestions").json() == []
    # 稍后 = show_after 明早 08:00；把时间拨回过去模拟到点恢复
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "UPDATE planning.suggestions SET show_after = now() - interval '1 hour' WHERE id=%s",
            (first["id"],),
        )
        conn.commit()
    again = client.get("/api/v1/planning/suggestions").json()
    assert len(again) == 1 and again[0]["id"] == first["id"]


def test_reschedule_validates_version_and_runs_once(client, account):
    sign_in(client, account[1])
    task = create_task(client, "今天到期", due_today())
    first = client.get("/api/v1/planning/suggestions").json()[0]
    new_due = (datetime.now(UTC) + timedelta(days=2)).isoformat()

    ok = client.post(
        f"/api/v1/planning/suggestions/{first['id']}/reschedule",
        json={"new_due_at": new_due, "version": task["version"]},
    )
    assert ok.status_code == 200
    assert ok.json()["due_at"].startswith(new_due[:19])
    # 改期后原建议 acted，不再展示
    assert client.get("/api/v1/planning/suggestions").json() == []
    # 重复确认不重复执行
    replay = client.post(
        f"/api/v1/planning/suggestions/{first['id']}/reschedule",
        json={"new_due_at": new_due, "version": ok.json()["version"]},
    )
    assert replay.status_code == 409
    # 旧版本乐观锁拦截
    other = create_task(client, "另一条", due_today())
    second = client.get("/api/v1/planning/suggestions").json()[0]
    stale = client.post(
        f"/api/v1/planning/suggestions/{second['id']}/reschedule",
        json={"new_due_at": new_due, "version": other["version"] + 1},
    )
    assert stale.status_code == 409


def test_completed_task_suggestion_lapses(client, account):
    sign_in(client, account[1])
    task = create_task(client, "今天到期", due_today())
    assert len(client.get("/api/v1/planning/suggestions").json()) == 1
    client.patch(
        f"/api/v1/planning/tasks/{task['id']}",
        json={"status": "completed", "version": task["version"]},
    )
    assert client.get("/api/v1/planning/suggestions").json() == []


def test_proactive_off_stays_silent(client, account):
    sign_in(client, account[1])
    create_task(client, "今天到期", due_today())
    client.put("/api/v1/me/preferences", json={"proactive": False})
    assert client.get("/api/v1/planning/suggestions").json() == []


def test_task_without_due_date_stays_quiet(client, account):
    sign_in(client, account[1])
    client.post("/api/v1/planning/tasks", json={"title": "没有日期的任务"})
    assert client.get("/api/v1/planning/suggestions").json() == []
