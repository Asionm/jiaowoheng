import hashlib
import json

from fastapi import HTTPException

from app.core.config import settings
from app.modules.integrations.domain.life_capture import decode_audio, same_recording_metadata
from app.modules.integrations.domain.life_planning import extract_actions
from app.modules.integrations.infrastructure import life_records as repo
from app.modules.integrations.infrastructure import recording_tasks as attachments
from app.modules.integrations.infrastructure import transcription
from app.modules.planning import public as planning


def status():
    return {
        "transcription_ready": bool(settings.asr_base_url and settings.asr_model),
        "demo_mode": settings.demo_mode,
        "processor": transcription.processor_origin(),
        "retains_audio": False,
    }


def transcribe_clip(conn, user, data, transcriber):
    if data.data_origin == "simulated" and not settings.demo_mode:
        raise HTTPException(403, "仅演示环境可以处理模拟片段")
    attachment = attachments.find(conn, user, data.clip_id)
    if attachment and not same_recording_metadata(attachment["metadata"], data):
        raise HTTPException(409, "录音信息已变更，请刷新")
    try:
        audio = decode_audio(data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    digest = hashlib.sha256(audio).hexdigest()
    request_digest = hashlib.sha256(
        json.dumps(
            data.model_dump(mode="json", exclude={"audio_base64"}),
            sort_keys=True,
        ).encode()
    ).hexdigest()
    existing = repo.find(conn, user, data.clip_id)
    if existing:
        if existing["audio_sha256"] != digest or not same_recording_metadata(existing, data):
            raise HTTPException(409, "片段标识已对应其他内容，请刷新")
        return existing
    # Release the read-only transaction while the external recognizer works.
    conn.commit()
    try:
        text = (
            "【模拟转写】今天先完成英语复习，再整理阅读笔记。"
            if data.data_origin == "simulated"
            else transcriber(audio)
        )
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    # Recognition intentionally runs outside a transaction. Serialize with metadata
    # registration and recheck its result before committing the transcript.
    attachments.lock(conn, user, data.clip_id)
    attachment = attachments.find(conn, user, data.clip_id)
    if attachment and not same_recording_metadata(attachment["metadata"], data):
        raise HTTPException(409, "录音信息已变更，请刷新")
    try:
        return repo.save(conn, user, data, text, digest, request_digest)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


def list_records(conn, user):
    return repo.list_records(conn, user)


def update(conn, user, record_id, data):
    row = repo.update(conn, user, record_id, data)
    if row is None:
        raise HTTPException(409, "记录已变更或不存在，请刷新后重试")
    return row


def delete(conn, user, record_id):
    if not repo.delete(conn, user, record_id):
        raise HTTPException(404, "生活片段不存在")


def generate_plan(conn, user, record_id, data):
    record = repo.lock_record(conn, user, record_id)
    if record is None:
        raise HTTPException(404, "生活卡片不存在")
    existing = repo.find_plan(conn, user, record_id)
    if existing:
        return existing
    if record["version"] != data.version:
        raise HTTPException(409, "生活记录已更新，请刷新后生成计划")
    tasks = extract_actions(record["transcript"])
    simulated = record["data_origin"] == "simulated"
    task_ids = []
    for task in tasks:
        title = ("【模拟】" if simulated else "") + task["title"]
        created = planning.create_task(conn, user, planning.TaskCreate(title=title[:200]))
        task_ids.append(created["id"])
    title = "录音待办"
    imported = {"list_id": None, "task_ids": task_ids}
    return repo.save_plan(conn, user, record, title, imported)


def register_recording_task(conn, user, data):
    if data.data_origin == "simulated" and not settings.demo_mode:
        raise HTTPException(403, "仅演示环境可以载入模拟录音")
    attachments.lock(conn, user, data.clip_id)
    old = repo.find(conn, user, data.clip_id)
    if old and not same_recording_metadata(old, data):
        raise HTTPException(409, "录音信息与已保存的转写不一致")
    existing = attachments.find(conn, user, data.clip_id)
    if existing:
        if not same_recording_metadata(existing["metadata"], data):
            raise HTTPException(409, "录音标识已对应其他内容")
        task_id = existing["task_id"]
    else:
        task = planning.create_task(
            conn,
            user,
            planning.TaskCreate(
                title=("【模拟】" if data.data_origin == "simulated" else "") + "录音待办"
            ),
        )
        task_id = attachments.save(conn, user, data, task["id"])["task_id"]
        # Legacy transcripts may already have a separate timeline entry.
        if old:
            repo.remove_transcript_event(conn, user, old["id"])
    return {**data.model_dump(), "task_id": task_id, "record": repo.find(conn, user, data.clip_id)}


def list_recording_tasks(conn, user):
    return [
        {**row["metadata"], "task_id": row["task_id"], "record": row["record"]}
        for row in attachments.list_for_user(conn, user)
    ]
