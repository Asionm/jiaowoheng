"""Agent 长期记忆与消息游标分页集成测试（专用测试库）。"""

import os
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.db import connection
from app.main import app
from app.modules.agent.infrastructure.provider import OpenJiuwenProvider
from app.modules.agent.presentation.router import get_provider
from app.modules.identity.infrastructure.security import DUMMY_HASH

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")

REPLY_BODY = {"output": "模型回复", "result_type": "answer"}


def _model_provider() -> OpenJiuwenProvider:
    from app.core.config import Settings

    settings = Settings()
    for key, value in {
        "llm_api_key": "test-key",
        "llm_base_url": "https://model.example/v1",
        "llm_model": "test-model",
    }.items():
        object.__setattr__(settings, key, value)
    return OpenJiuwenProvider(
        settings,
        agent_factory=lambda s, context: object(),
        runner=lambda agent, content: REPLY_BODY,
    )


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
        conn.execute("DELETE FROM agent.memories WHERE user_id=%s", (user,))
        conn.execute("DELETE FROM agent.messages WHERE user_id=%s", (user,))
        conn.execute("DELETE FROM identity.sessions WHERE user_id=%s", (user,))
        conn.execute("DELETE FROM identity.credentials WHERE user_id=%s", (user,))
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


def sign_in(client: TestClient, username: str) -> dict:
    response = client.post("/api/v1/session", json={"username": username, "password": "jiaowoheng"})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = client.cookies["jwh_csrf"]
    return response.json()["user"]


def _insert_messages(user: UUID, texts: list[str]) -> None:
    with psycopg.connect(DSN) as conn:
        for text in texts:
            conn.execute(
                "INSERT INTO agent.messages(user_id,role,content) VALUES (%s,'user',%s)",
                (user, text),
            )


def test_messages_are_cursor_paginated(client, account):
    user = account[0]
    _insert_messages(user, [f"消息 {i:02d}" for i in range(25)])
    sign_in(client, account[1])

    first = client.get("/api/v1/agent/messages?limit=10").json()
    assert len(first) == 10
    assert [m["content"] for m in first] == [f"消息 {i:02d}" for i in range(15, 25)]

    second = client.get(f"/api/v1/agent/messages?limit=10&before={first[0]['sequence']}").json()
    assert len(second) == 10
    assert second[0]["content"] == "消息 05"  # 页内升序，最旧在最前

    last = client.get(f"/api/v1/agent/messages?limit=10&before={second[0]['sequence']}").json()
    assert len(last) == 5

    # 各页拼接后按 sequence 单调递增且不重叠
    sequences = [m["sequence"] for m in last + second + first]
    assert sequences == sorted(set(sequences))


def test_memories_dedupe_and_inject_into_context(client, account):
    user = account[0]
    sign_in(client, account[1])
    app.dependency_overrides[get_provider] = _model_provider
    try:
        result = client.post(
            "/api/v1/agent/messages",
            json={"content": "你好", "request_id": str(uuid4())},
        )
        assert result.status_code == 201, result.text
        reply_id = result.json()[1]["id"]
    finally:
        app.dependency_overrides.pop(get_provider, None)

    # 提取本身依赖外部模型；这里验证存储、去重强化与召回注入链路。
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        for _ in range(2):  # 重复出现 = 再次确认，去重为一条
            conn.execute(
                """INSERT INTO agent.memories(user_id,content,dedup_key,source_message_id)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT (user_id, dedup_key) DO UPDATE SET updated_at = now()""",
                (user, "用户偏好清淡饮食", "用户偏好清淡饮食", reply_id),
            )
        count = conn.execute(
            "SELECT count(*) AS n FROM agent.memories WHERE user_id=%s", (user,)
        ).fetchone()["n"]
        assert count == 1

    from app.modules.agent.application.service import build_context
    from app.modules.agent.infrastructure.provider import _system_prompt

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        context = build_context(conn, user)
    assert any("清淡饮食" in m for m in context["memories"])
    assert context["user_name"] == "Test"
    assert "长期记住" in _system_prompt(context)
    assert "用户称呼" in _system_prompt(context)


def test_extraction_prompt_constrains_output():
    from app.modules.agent.application.service import _extraction_prompt

    prompt = _extraction_prompt("我叫小明，我喜欢清淡饮食", "好的，已记住。")
    assert "JSON 数组" in prompt
    assert "我叫小明" in prompt


def test_upsert_memory_normalizes_caps_and_skips_empty(client, account):
    from app.modules.agent.infrastructure import repository as repo

    with psycopg.connect(DSN, row_factory=dict_row) as conn, conn.transaction():
        saved = repo.upsert_memories(
            conn,
            account[0],
            ["  我喜欢   清晨跑步  ", "x" * 500, "", None],
        )
    assert len(saved) == 2  # 空串与 None 被跳过
    assert saved[0]["content"] == "我喜欢 清晨跑步"
    assert len(saved[1]["content"]) == 400  # 超长截断
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        assert len(repo.list_memories(conn, account[0], limit=8)) == 2
