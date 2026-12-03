import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.identity.infrastructure.security import digest, verify_password
from tests.integration.conftest import purge_user

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")


@pytest.fixture
def registered_users():
    users = []
    yield users
    for user in users:
        purge_user(user)


def payload(**changes):
    return {"username": f"signup_{uuid4().hex}", "password": "Signup-test-123", **changes}


def test_public_registration_creates_session_profile_and_salted_password(client, registered_users):
    body = payload(display_name="  新同学  ")
    body["username"] = f"  {body['username'].upper()}  "
    result = client.post("/api/v1/accounts", json=body)
    assert result.status_code == 201, result.text
    user = result.json()["user"]
    registered_users.append(user["id"])
    assert user["username"] == body["username"].strip().lower()
    assert user["display_name"] == "新同学"
    assert user["timezone"] == "Asia/Shanghai"
    assert not user["preferences"]["agent_health_access"]
    assert not user["preferences"]["agent_planning_access"]
    assert client.get("/api/v1/me").json() == user
    cookies = result.headers.get_list("set-cookie")
    assert any("jwh_session=" in cookie and "HttpOnly" in cookie for cookie in cookies)
    assert any("jwh_csrf=" in cookie and "HttpOnly" not in cookie for cookie in cookies)
    with psycopg.connect(DSN) as conn:
        encoded = conn.execute(
            "SELECT password_hash FROM identity.credentials WHERE user_id=%s", (user["id"],)
        ).fetchone()[0]
        assert body["password"] not in encoded
        assert verify_password(body["password"], encoded)
    assert client.patch("/api/v1/me", json={"display_name": "Changed"}).status_code == 403
    client.headers["X-CSRF-Token"] = client.cookies["jwh_csrf"]
    assert client.delete("/api/v1/session").status_code == 200
    assert client.get("/api/v1/me").status_code == 401
    assert (
        client.post(
            "/api/v1/session",
            json={
                "username": user["username"].upper(),
                "password": body["password"],
            },
        ).status_code
        == 200
    )


def test_duplicate_registration_keeps_existing_account_and_session(client, registered_users):
    body = payload()
    first = client.post("/api/v1/accounts", json=body).json()["user"]
    registered_users.append(first["id"])
    token = client.cookies["jwh_session"]
    duplicate = client.post(
        "/api/v1/accounts",
        json={
            **body,
            "username": body["username"].upper(),
            "display_name": "Should not remain",
        },
    )
    assert duplicate.status_code == 409
    assert not duplicate.headers.get_list("set-cookie")
    assert client.cookies["jwh_session"] == token
    assert client.get("/api/v1/me").json()["id"] == first["id"]
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM identity.users WHERE display_name='Should not remain'"
            ).fetchone()[0]
            == 0
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"username": "ab"},
        {"username": "bad account"},
        {"password": "short"},
        {"password": "        "},
        {"display_name": "   "},
        {"email_verified": True},
    ],
)
def test_registration_rejects_invalid_input_without_echoing_password(client, changes):
    body = payload(**changes)
    result = client.post("/api/v1/accounts", json=body)
    assert result.status_code == 422
    assert json.dumps(body["password"]) not in result.text


def test_registration_checks_origin_and_fetch_site(client):
    for headers in ({"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
        assert client.post("/api/v1/accounts", json=payload(), headers=headers).status_code == 403


def test_concurrent_duplicate_registration_has_one_winner(client, registered_users):
    body = payload(display_name=f"Race-{uuid4().hex}")
    with TestClient(app) as second, ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(browser.post, "/api/v1/accounts", json=body) for browser in (client, second)
        ]
        results = [future.result() for future in futures]
    for result in results:
        if result.status_code == 201:
            registered_users.append(result.json()["user"]["id"])
    assert sorted(result.status_code for result in results) == [201, 409]
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM identity.users WHERE display_name=%s", (body["display_name"],)
            ).fetchone()[0]
            == 1
        )


def test_registration_rotates_old_session_and_keeps_user_data_isolated(client, registered_users):
    first = client.post("/api/v1/accounts", json=payload()).json()["user"]
    registered_users.append(first["id"])
    old_token = client.cookies["jwh_session"]
    client.headers["X-CSRF-Token"] = client.cookies["jwh_csrf"]
    assert (
        client.post("/api/v1/planning/tasks", json={"title": "First user's task"}).status_code
        == 201
    )
    second = client.post("/api/v1/accounts", json=payload()).json()["user"]
    registered_users.append(second["id"])
    assert first["id"] != second["id"]
    assert client.get("/api/v1/planning/tasks").json() == []
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM identity.sessions WHERE token_hash=%s", (digest(old_token),)
            ).fetchone()[0]
            == 0
        )
