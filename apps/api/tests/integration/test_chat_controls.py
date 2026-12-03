import base64
import json
import os
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import psycopg
import pytest
from PIL import Image

from app.main import app
from app.modules.agent.application.service import request_stop
from app.modules.agent.presentation.router import get_provider
from tests.integration.conftest import purge_user
from tests.integration.test_common import sign_in

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Dedicated migrated test database required")


class PlainProvider:
    def reply(self, content, context):
        return f"Reply: {content}"


@pytest.fixture(autouse=True)
def controlled_provider():
    app.dependency_overrides[get_provider] = PlainProvider
    yield
    app.dependency_overrides.pop(get_provider, None)


@pytest.fixture
def foreign_source():
    user = uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO identity.users(id,display_name) VALUES (%s,'Other chat user')", (user,)
        )
        source = conn.execute(
            "INSERT INTO agent.messages(user_id,role,content) "
            "VALUES (%s,'user','Private') RETURNING id",
            (user,),
        ).fetchone()[0]
    yield str(source)
    purge_user(user)


def send(client, content="开始专注", **changes):
    body = {"content": content, "request_id": str(uuid4()), **changes}
    result = client.post("/api/v1/agent/messages", json=body)
    assert result.status_code == 201, result.text
    return body, result.json()


def propose(client, source, tool="start_focus", arguments=None):
    result = client.post(
        "/api/v1/agent/actions",
        json={
            "tool": tool,
            "arguments": arguments or {"minutes": 20},
            "source_message_id": source,
        },
    )
    assert result.status_code == 200, result.text
    return result.json()["proposal"]


@pytest.mark.parametrize("state", ["pending", "executed", "dismissed", "expired", "deferred"])
def test_message_history_retains_cards_and_their_status(client, account, state):
    sign_in(client, account[1])
    _, pair = send(client)
    source = pair[0]["id"]
    action = propose(client, source)
    if state == "executed":
        assert (
            client.post(
                f"/api/v1/agent/actions/{action['id']}/confirm", json={"version": action["version"]}
            ).status_code
            == 200
        )
    elif state in {"dismissed", "deferred"}:
        assert (
            client.post(
                f"/api/v1/agent/actions/{action['id']}/feedback",
                json={"action": "later" if state == "deferred" else "dismiss"},
            ).status_code
            == 200
        )
    elif state == "expired":
        with psycopg.connect(DSN) as conn:
            conn.execute(
                "UPDATE agent.suggestions SET expires_at=now()-interval '1 second' WHERE id=%s",
                (action["id"],),
            )
    for _ in range(2):
        history = client.get("/api/v1/agent/messages").json()
        assert history[0]["actions"][0]["id"] == action["id"]
        assert history[0]["actions"][0]["status"] == state
        assert history[0]["actions"][0]["source_message_id"] == source
        assert history[1]["parent_message_id"] == source
    if state != "pending":
        assert client.get("/api/v1/agent/actions").json() == []
    if state == "executed":
        assert history[0]["actions"][0]["result"]["client_action"] == "start_focus"


def test_edit_resend_keeps_original_and_invalidates_only_unexecuted_actions(client, account):
    sign_in(client, account[1])
    _, original = send(client, "20分钟")
    source = original[0]["id"]
    pending = propose(client, source)
    completed = propose(client, source, "create_task", {"title": "Keep this task"})
    assert (
        client.post(
            f"/api/v1/agent/actions/{completed['id']}/confirm", json={"version": 1}
        ).status_code
        == 200
    )
    body, revised = send(client, "改成25分钟", revises_message_id=source)
    assert revised[0]["revision_of"] == source
    replay = client.post("/api/v1/agent/messages", json=body)
    assert replay.status_code == 201
    assert replay.json()[0]["id"] == revised[0]["id"]
    history = client.get("/api/v1/agent/messages").json()
    assert len(history) == 4
    assert history[0]["content"] == "20分钟"
    statuses = {action["id"]: action["status"] for action in history[0]["actions"]}
    assert statuses[pending["id"]] == "dismissed"
    assert statuses[completed["id"]] == "executed"
    assert len(client.get("/api/v1/planning/tasks").json()) == 1
    assert client.delete(f"/api/v1/agent/messages/{source}").status_code == 204
    remaining = client.get("/api/v1/agent/messages").json()
    assert len(remaining) == 2
    assert remaining[0]["revision_of"] is None
    assert len(client.get("/api/v1/planning/tasks").json()) == 1


def test_edit_reference_is_owned_and_csrf_protected(client, account, foreign_source):
    sign_in(client, account[1])
    _, pair = send(client)
    for invalid in (foreign_source, str(uuid4()), pair[1]["id"]):
        response = client.post(
            "/api/v1/agent/messages",
            json={
                "content": "edit",
                "request_id": str(uuid4()),
                "revises_message_id": invalid,
            },
        )
        assert response.status_code == 404
    result = client.post(
        "/api/v1/agent/messages",
        headers={"X-CSRF-Token": ""},
        json={
            "content": "edit",
            "request_id": str(uuid4()),
            "revises_message_id": pair[0]["id"],
        },
    )
    assert result.status_code == 403
    assert len(client.get("/api/v1/agent/messages").json()) == 2


def test_stop_cancels_proposals_and_retry_reuses_the_original_message(client, account):
    sign_in(client, account[1])
    request_id = str(uuid4())

    class StoppingProvider:
        def reply_stream(self, content, context, cancel):
            context["tool_runtime"].call("start_focus", {"minutes": 20})
            assert request_stop(account[0], request_id)
            yield "Should not be saved"

    app.dependency_overrides[get_provider] = StoppingProvider
    body = {"content": "开始20分钟专注", "request_id": request_id}
    response = client.post("/api/v1/agent/stream", json=body)
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["event"] == "stopped"
    history = client.get("/api/v1/agent/messages").json()
    assert len(history) == 1
    assert history[0]["request_id"] == request_id
    assert history[0]["actions"][0]["status"] == "dismissed"
    app.dependency_overrides[get_provider] = PlainProvider
    replay = client.post("/api/v1/agent/stream", json=body)
    assert json.loads(replay.text.splitlines()[-1])["event"] == "done"
    assert len(client.get("/api/v1/agent/messages").json()) == 2


def test_streamed_image_is_persisted_and_idempotent(client, account, monkeypatch, tmp_path):
    from app.modules.agent.application import service
    from app.modules.media import public as media

    sign_in(client, account[1])
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    seen = []

    def image_provider(settings, mime, image):
        seen.append((mime, image))
        return PlainProvider()

    monkeypatch.setattr(service, "ImageTurnProvider", image_provider)
    image = BytesIO()
    Image.new("RGB", (8, 8), "green").save(image, format="PNG")
    encoded = base64.b64encode(image.getvalue()).decode()
    body = {
        "content": "看看这张图",
        "request_id": str(uuid4()),
        "image": {"mime_type": "image/png", "data_base64": encoded},
    }
    for _ in range(2):
        response = client.post("/api/v1/agent/stream", json=body)
        events = [json.loads(line) for line in response.text.splitlines()]
        assert events[0]["user"]["attachment_id"] is not None
        assert events[-1]["event"] == "done"
    assert seen == [("image/png", encoded)]
    assert len(client.get("/api/v1/agent/messages").json()) == 2
