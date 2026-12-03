"""计划页 badge 的计数口径（GET /planning/summary）集成测试。

覆盖：今天/逾期/重要/未排期四个桶各自的边界、完成与取消后退出计数、
日界按用户登记的 IANA 时区而不是 UTC。
"""

import os
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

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

# identity.users.timezone 的默认值；日界用例都按这个时区排。
ZONE = ZoneInfo("Asia/Shanghai")


@pytest.fixture
def account():
    user, username = uuid.uuid4(), f"summ_{uuid.uuid4().hex}"
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Summ')", (user,))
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


def local_day(offset: int, hour: int) -> str:
    """用户时区里某天某刻的 ISO 串：跨日界的断言不能靠 UTC 偏移凑出来。"""
    day = datetime.now(ZONE).date() + timedelta(days=offset)
    return datetime.combine(day, time(hour, 30), ZONE).isoformat()


def create(client, title, due=None, important=False):
    body = {"title": title}
    if due is not None:
        body["due_at"] = due
    response = client.post("/api/v1/planning/tasks", json=body)
    assert response.status_code == 201, response.text
    task = response.json()
    if important:
        response = client.patch(
            f"/api/v1/planning/tasks/{task['id']}",
            json={"important": True, "version": task["version"]},
        )
        assert response.status_code == 200, response.text
        task = response.json()
    return task


def settle(client, task, status):
    response = client.patch(
        f"/api/v1/planning/tasks/{task['id']}",
        json={"status": status, "version": task["version"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_badges_split_pending_tasks_into_four_buckets(client, account):
    sign_in(client, account[1])
    create(client, "今早到期", local_day(0, 8))
    create(client, "今晚到期", local_day(0, 23))
    create(client, "昨天就到期了", local_day(-1, 9), important=True)
    create(client, "明天再说", local_day(1, 9))
    create(client, "没定时间", important=True)

    data = client.get("/api/v1/planning/summary").json()
    assert data["date"] == datetime.now(ZONE).date().isoformat()
    assert data["timezone"] == "Asia/Shanghai"
    assert data["open_today"] == 2
    assert data["overdue"] == 1
    # 重要按「还没办完的重要」算，和「重要」分页的口径一致，不看日期。
    assert data["important_open"] == 2
    assert data["unscheduled"] == 1


def test_local_day_bounds_not_utc(client, account):
    sign_in(client, account[1])
    # 本地今天 00:30 在 UTC 里还是昨天：必须落在 open_today，不能算成逾期。
    create(client, "本地凌晨", local_day(0, 0))
    create(client, "本地昨天深夜", local_day(-1, 23))
    data = client.get("/api/v1/planning/summary").json()
    assert (data["open_today"], data["overdue"]) == (1, 1)


def test_completed_and_cancelled_leave_every_bucket(client, account):
    sign_in(client, account[1])
    today = create(client, "今天要办", local_day(0, 20), important=True)
    late = create(client, "已经过期", local_day(-2, 20))
    loose = create(client, "没定时间", important=True)

    settle(client, today, "completed")
    data = client.get("/api/v1/planning/summary").json()
    assert data["open_today"] == 0
    assert data["important_open"] == 1  # 只剩没定时间那条
    assert (data["overdue"], data["unscheduled"]) == (1, 1)

    settle(client, late, "cancelled")
    settle(client, loose, "cancelled")
    data = client.get("/api/v1/planning/summary").json()
    assert data == {
        "date": datetime.now(ZONE).date().isoformat(),
        "timezone": "Asia/Shanghai",
        "open_today": 0,
        "overdue": 0,
        "important_open": 0,
        "unscheduled": 0,
    }
