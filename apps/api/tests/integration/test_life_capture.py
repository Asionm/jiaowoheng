import base64
import io
import os
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row

from app.core.config import settings
from app.main import app
from app.modules.integrations.application import life_capture as service
from app.modules.integrations.application.life_capture import transcribe_clip
from app.modules.integrations.domain.life_capture import LifeClipInput
from app.modules.integrations.infrastructure import transcription
from app.modules.integrations.presentation.life_capture_router import get_transcriber
from app.modules.journal.public import overview
from tests.integration.test_common import sign_in

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Dedicated migrated test database required")
BASE = "/api/v1/integrations/life-capture"


def payload(**overrides):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x01\x00" * 16000)
    return {
        "clip_id": str(uuid4()),
        "occurred_at": datetime.now(UTC).isoformat(),
        "duration_seconds": 1,
        "baseline_bpm": 72,
        "peak_bpm": 105,
        "audio_base64": base64.b64encode(stream.getvalue()).decode(),
        "upload_confirmed": True,
        "data_origin": "user",
        **overrides,
    }


def test_home_card_timestamp_and_one_click_plan_are_persisted_once(client, account):
    sign_in(client, account[1])
    app.dependency_overrides[get_transcriber] = lambda: (
        lambda _: "今天先完成英语复习，再整理阅读笔记。"
    )
    record = client.post(
        BASE + "/transcribe", json=payload(occurred_at="2026-01-01T00:00:00Z")
    ).json()
    assert record["created_at"] != record["occurred_at"]
    response = client.post(BASE + "/records/" + record["id"] + "/plan", json={"version": 1})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["list_id"] is None
    assert client.get("/api/v1/planning/lists").json() == []
    assert len(plan["task_ids"]) == 2
    assert (
        client.post(BASE + "/records/" + record["id"] + "/plan", json={"version": 1}).json() == plan
    )
    rows = client.get("/api/v1/planning/tasks", params={"status": "pending"}).json()
    assert {r["title"] for r in rows} == {"英语复习", "整理阅读笔记"}
    assert all(r["status"] == "pending" and r["due_at"] is None for r in rows)
    assert client.get(BASE + "/records").json()[0]["plan"] == plan
    # Removing the source card must preserve the user's explicitly created tasks.
    assert client.delete(BASE + "/records/" + record["id"]).status_code == 204
    assert len(client.get("/api/v1/planning/tasks", params={"status": "pending"}).json()) == 2


def test_plan_uses_record_version_and_never_overwrites_existing_tasks(client, account):
    sign_in(client, account[1])
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "整理笔记"
    record = client.post(BASE + "/transcribe", json=payload()).json()
    path = BASE + "/records/" + record["id"]
    assert client.patch(path, json={"version": 1, "transcript": "复习英语"}).status_code == 200
    assert client.post(path + "/plan", json={"version": 1}).status_code == 409
    plan = client.post(path + "/plan", json={"version": 2}).json()
    client.patch(path, json={"version": 2, "transcript": "阅读文献"})
    assert client.post(path + "/plan", json={"version": 3}).json() == plan
    assert (
        client.get("/api/v1/planning/tasks", params={"status": "pending"}).json()[0]["title"]
        == "复习英语"
    )


def test_concurrent_plan_clicks_create_tasks_once(client, account):
    sign_in(client, account[1])
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "复习英语，再整理笔记"
    record = client.post(BASE + "/transcribe", json=payload()).json()
    from app.modules.integrations.domain.life_capture import LifePlanInput

    barrier = threading.Barrier(2)

    def submit(_):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            barrier.wait(timeout=10)
            return service.generate_plan(conn, account[0], record["id"], LifePlanInput(version=1))

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(submit, [0, 1]))
    assert rows[0]["task_ids"] == rows[1]["task_ids"]
    assert len(client.get("/api/v1/planning/lists").json()) == 0
    assert len(client.get("/api/v1/planning/tasks").json()) == 2


def test_plan_import_rolls_back_on_failure(client, account, monkeypatch):
    sign_in(client, account[1])
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "复习英语"
    record = client.post(BASE + "/transcribe", json=payload()).json()
    original = service.planning.create_task

    def failing(*args):
        original(*args)
        raise RuntimeError("storage failure")

    monkeypatch.setattr(service.planning, "create_task", failing)
    from app.modules.integrations.domain.life_capture import LifePlanInput

    with pytest.raises(RuntimeError):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            service.generate_plan(conn, account[0], record["id"], LifePlanInput(version=1))
    assert client.get("/api/v1/planning/lists").json() == []
    assert client.get("/api/v1/planning/tasks").json() == []


def test_confirmed_upload_idempotency_review_and_delete(client, account):
    sign_in(client, account[1])
    called = []
    app.dependency_overrides[get_transcriber] = lambda: (
        lambda audio: called.append(audio) or "复习英语"
    )
    body = payload()
    first = client.post(BASE + "/transcribe", json=body)
    assert first.status_code == 200, first.text
    record = first.json()
    assert record["review_status"] == "needs_review"
    assert "audio_base64" not in record
    assert client.post(BASE + "/transcribe", json=body).json()["id"] == record["id"]
    assert len(called) == 1
    assert len(client.get(BASE + "/records").json()) == 1
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        day = datetime.now(UTC).date()
        visible = overview(conn, account[0], day, "UTC", include_health=True)
        hidden = overview(conn, account[0], day, "UTC", include_health=False)
        assert any("待核对" in row.title for row in visible.timeline)
        assert all(row.source_module != "integrations" for row in hidden.timeline)
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM journal.life_events WHERE source_entity_id=%s",
                (record["id"],),
            ).fetchone()["n"]
            == 1
        )
    changed = client.patch(
        BASE + "/records/" + record["id"],
        json={
            "version": record["version"],
            "transcript": "已核对：完成英语复习",
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["review_status"] == "reviewed"
    assert (
        client.patch(
            BASE + "/records/" + record["id"],
            json={
                "version": record["version"],
                "transcript": "旧版本",
            },
        ).status_code
        == 409
    )
    assert client.delete(BASE + "/records/" + record["id"]).status_code == 204
    assert client.get(BASE + "/records").json() == []
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM journal.life_events WHERE source_entity_id=%s",
                (record["id"],),
            ).fetchone()[0]
            == 0
        )


@pytest.mark.parametrize(
    "change",
    [
        {"upload_confirmed": False},
        {"audio_base64": "X" * 100},
        {"duration_seconds": 10},
        {"baseline_bpm": 0},
        {"occurred_at": "2026-11-21T12:00:00"},
    ],
)
def test_invalid_or_unapproved_audio_never_calls_asr(client, account, change):
    sign_in(client, account[1])

    def reject(_):
        raise AssertionError("Invalid clip reached recognizer")

    app.dependency_overrides[get_transcriber] = lambda: reject
    response = client.post(BASE + "/transcribe", json=payload(**change))
    assert response.status_code == 422, response.text
    assert client.get(BASE + "/records").json() == []


def test_same_key_with_changed_metadata_is_rejected(client, account):
    sign_in(client, account[1])
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "文字"
    body = payload()
    assert client.post(BASE + "/transcribe", json=body).status_code == 200
    assert client.post(BASE + "/transcribe", json={**body, "peak_bpm": 130}).status_code == 409


def test_record_ownership(client, account):
    sign_in(client, account[1])
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "仅本人"
    record = client.post(BASE + "/transcribe", json=payload()).json()
    with psycopg.connect(DSN) as conn:
        # Authenticate as another owner without changing the original record.
        other = uuid4()
        conn.execute("INSERT INTO identity.users(id,display_name) VALUES (%s,'Other')", (other,))
        conn.execute(
            "UPDATE identity.sessions SET user_id=%s WHERE user_id=%s", (other, account[0])
        )
    try:
        assert client.get(BASE + "/records").json() == []
        assert (
            client.post(
                BASE + "/records/" + record["id"] + "/plan", json={"version": 1}
            ).status_code
            == 404
        )
        assert client.delete(BASE + "/records/" + record["id"]).status_code == 404
        assert (
            client.patch(
                BASE + "/records/" + record["id"],
                json={
                    "version": 1,
                    "transcript": "篡改",
                },
            ).status_code
            == 409
        )
    finally:
        with psycopg.connect(DSN) as conn:
            conn.execute(
                "UPDATE identity.sessions SET user_id=%s WHERE user_id=%s", (account[0], other)
            )
            conn.execute("DELETE FROM identity.users WHERE id=%s", (other,))


def test_demo_gate_and_disabled_real_asr(client, account, monkeypatch):
    sign_in(client, account[1])
    configured = replace(settings, demo_mode=False, asr_base_url="", asr_model="")
    monkeypatch.setattr(service, "settings", configured)
    monkeypatch.setattr(transcription, "settings", configured)
    assert not client.get(BASE + "/status").json()["transcription_ready"]
    assert (
        client.post(BASE + "/transcribe", json=payload(data_origin="simulated")).status_code == 403
    )
    assert client.post(BASE + "/transcribe", json=payload()).status_code == 503
    monkeypatch.setattr(service, "settings", replace(configured, demo_mode=True))
    response = client.post(BASE + "/transcribe", json=payload(data_origin="simulated"))
    assert response.status_code == 200, response.text
    assert "模拟" in response.json()["transcript"]
    assert response.json()["data_origin"] == "simulated"


@pytest.mark.parametrize("different", [False, True])
def test_concurrent_retries_commit_one_event_and_reject_changed_content(account, different):
    barrier = threading.Barrier(2)
    body = payload()

    def submit(index):
        value = LifeClipInput(**{**body, "peak_bpm": 130 if different and index else 105})

        def recognize(_):
            barrier.wait(timeout=10)
            return "并发转写"

        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            try:
                return str(transcribe_clip(conn, account[0], value, recognize)["id"])
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, [0, 1]))
    if different:
        assert 409 in results
    else:
        assert results[0] == results[1]
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM journal.life_events WHERE user_id=%s", (account[0],)
            ).fetchone()[0]
            == 1
        )


def test_recording_is_an_ordinary_todo_with_private_audio_attachment(client, account):
    sign_in(client, account[1])
    data = payload()
    metadata = {k: v for k, v in data.items() if k not in {"audio_base64", "upload_confirmed"}}
    response = client.post(BASE + "/tasks", json=metadata)
    assert response.status_code == 200, response.text
    attached = response.json()
    assert attached["record"] is None
    assert "audio_base64" not in attached
    assert client.post(BASE + "/tasks", json=metadata).json() == attached
    assert client.post(BASE + "/tasks", json={**metadata, "peak_bpm": 120}).status_code == 409
    tasks = client.get("/api/v1/planning/tasks").json()
    assert len(tasks) == 1
    task = tasks[0]
    assert task["id"] == attached["task_id"]
    assert task["title"] == "录音待办"
    assert task["list_id"] is None and task["due_at"] is None
    assert client.get("/api/v1/planning/lists").json() == []
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "复习英语，再整理笔记"
    bad = client.post(BASE + "/transcribe", json={**data, "peak_bpm": 120})
    assert bad.status_code == 409
    result = client.post(BASE + "/transcribe", json=data)
    assert result.status_code == 200, result.text
    attached = client.get(BASE + "/tasks").json()[0]
    assert attached["record"]["transcript"] == "复习英语，再整理笔记"
    # Transcription does not introduce another task or independent life timeline record.
    assert len(client.get("/api/v1/planning/tasks").json()) == 1
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM journal.life_events "
                "WHERE user_id=%s AND source_module='integrations'",
                (account[0],),
            ).fetchone()["n"]
            == 0
        )
    done = client.patch(
        "/api/v1/planning/tasks/" + task["id"],
        json={"version": task["version"], "status": "completed"},
    )
    assert done.status_code == 200
    assert client.get("/api/v1/planning/tasks", params={"status": "pending"}).json() == []


def test_recording_task_registration_is_owner_scoped_and_concurrent(client, account):
    sign_in(client, account[1])
    from app.modules.integrations.domain.life_capture import RecordingTaskInput

    data = RecordingTaskInput(
        **{k: v for k, v in payload().items() if k not in {"audio_base64", "upload_confirmed"}}
    )
    barrier = threading.Barrier(2)

    def submit(_):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            barrier.wait(timeout=10)
            return service.register_recording_task(conn, account[0], data)

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(submit, [0, 1]))
    assert rows[0]["task_id"] == rows[1]["task_id"]
    assert len(client.get("/api/v1/planning/tasks").json()) == 1
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        assert service.list_recording_tasks(conn, uuid4()) == []


def test_register_rejects_metadata_that_conflicts_with_an_existing_transcript(client, account):
    sign_in(client, account[1])
    data = payload()
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "原录音文字"
    assert client.post(BASE + "/transcribe", json=data).status_code == 200
    metadata = {k: v for k, v in data.items() if k not in {"audio_base64", "upload_confirmed"}}
    response = client.post(BASE + "/tasks", json={**metadata, "peak_bpm": 140})
    assert response.status_code == 409
    assert client.get("/api/v1/planning/tasks").json() == []


def test_transcription_rechecks_metadata_after_the_recognizer_returns(client, account):
    sign_in(client, account[1])
    data = LifeClipInput(**payload())
    from app.modules.integrations.domain.life_capture import RecordingTaskInput

    entered = threading.Event()
    release = threading.Event()

    def recognize(_):
        entered.set()
        assert release.wait(timeout=10)
        return "原录音文字"

    def submit():
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            try:
                service.transcribe_clip(conn, account[0], data, recognize)
            except HTTPException as exc:
                return exc.status_code
            return 200

    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(submit)
        assert entered.wait(timeout=10)
        metadata = {
            k: v
            for k, v in data.model_dump(mode="json").items()
            if k not in {"audio_base64", "upload_confirmed"}
        }
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            service.register_recording_task(
                conn, account[0], RecordingTaskInput(**{**metadata, "peak_bpm": 140})
            )
        release.set()
        assert running.result(timeout=10) == 409
    assert client.get(BASE + "/records").json() == []


def test_registration_accepts_equivalent_timestamp_offsets(client, account):
    sign_in(client, account[1])
    metadata = {
        k: v
        for k, v in payload(occurred_at="2026-11-21T12:00:00Z").items()
        if k not in {"audio_base64", "upload_confirmed"}
    }
    first = client.post(BASE + "/tasks", json=metadata)
    assert first.status_code == 200
    retried = client.post(
        BASE + "/tasks", json={**metadata, "occurred_at": "2026-11-21T20:00:00+08:00"}
    )
    assert retried.status_code == 200
    assert retried.json()["task_id"] == first.json()["task_id"]


def test_transcription_retry_accepts_the_same_instant_in_another_timezone(client, account):
    sign_in(client, account[1])
    data = payload(occurred_at="2026-11-21T12:00:00Z")
    app.dependency_overrides[get_transcriber] = lambda: lambda _: "同一段录音"
    first = client.post(BASE + "/transcribe", json=data)
    assert first.status_code == 200

    def should_not_run(_):
        raise AssertionError("an idempotent retry must not call ASR again")

    app.dependency_overrides[get_transcriber] = lambda: should_not_run
    retried = client.post(
        BASE + "/transcribe", json={**data, "occurred_at": "2026-11-21T20:00:00+08:00"}
    )
    assert retried.status_code == 200
    assert retried.json()["id"] == first.json()["id"]
