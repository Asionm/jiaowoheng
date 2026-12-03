from uuid import uuid4

from app.core.events import LifeEventInput
from app.modules.integrations.domain.life_capture import same_recording_metadata
from app.modules.integrations.infrastructure import recording_tasks
from app.modules.journal import public as journal

SELECT_RECORD = """SELECT r.*, CASE WHEN p.record_id IS NULL THEN NULL ELSE
    jsonb_build_object('list_id',p.list_id,'task_ids',p.task_ids,'title',p.title,
    'source_version',p.source_version,'created_at',p.created_at) END AS plan
    FROM integrations.life_records r LEFT JOIN integrations.life_record_plans p
    ON p.record_id=r.id AND p.user_id=r.user_id """


def find(conn, user, clip_id):
    return conn.execute(
        SELECT_RECORD + "WHERE r.user_id=%s AND r.clip_id=%s",
        (user, clip_id),
    ).fetchone()


def list_records(conn, user):
    return conn.execute(
        SELECT_RECORD + "WHERE r.user_id=%s ORDER BY r.created_at DESC,r.id DESC LIMIT 100",
        (user,),
    ).fetchall()


def _event(conn, user, row):
    if recording_tasks.find(conn, user, row["clip_id"]):
        return  # The ordinary task already owns its planning timeline event.
    label = "生活片段（待核对转写）" if row["review_status"] == "needs_review" else "生活片段"
    if row["data_origin"] == "simulated":
        label = "模拟" + label
    journal.append_event(
        conn,
        LifeEventInput(
            user_id=user,
            source_module="integrations",
            source_entity_id=row["id"],
            event_type="life_clip_transcribed",
            occurred_at=row["occurred_at"],
            status="recorded",
            title=f"{label} · {row['transcript'][:80]}",
        ),
    )


def remove_transcript_event(conn, user, record_id):
    journal.remove_source_events(conn, user, "integrations", [record_id])


def save(conn, user, data, text, digest, request_digest):
    # The clip key makes retries and cross-device submissions create one journal event.
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"life:{user}:{data.clip_id}",)
    )
    existing = find(conn, user, data.clip_id)
    if existing:
        if existing["audio_sha256"] != digest or not same_recording_metadata(existing, data):
            raise ValueError("片段标识已对应其他内容，请刷新")
        return existing
    row = conn.execute(
        """INSERT INTO integrations.life_records
        (id,user_id,clip_id,occurred_at,duration_seconds,baseline_bpm,peak_bpm,transcript,data_origin,audio_sha256,request_sha256)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (
            uuid4(),
            user,
            data.clip_id,
            data.occurred_at,
            data.duration_seconds,
            data.baseline_bpm,
            data.peak_bpm,
            text,
            data.data_origin,
            digest,
            request_digest,
        ),
    ).fetchone()
    _event(conn, user, row)
    return row


def update(conn, user, record_id, data):
    row = conn.execute(
        "UPDATE integrations.life_records SET transcript=%s,"
        "review_status='reviewed',version=version+1 "
        "WHERE id=%s AND user_id=%s AND version=%s RETURNING *",
        (data.transcript.strip(), record_id, user, data.version),
    ).fetchone()
    if row:
        journal.remove_source_events(conn, user, "integrations", [record_id])
        _event(conn, user, row)
        return find(conn, user, row["clip_id"])
    return None


def lock_record(conn, user, record_id):
    return conn.execute(
        "SELECT * FROM integrations.life_records WHERE user_id=%s AND id=%s FOR UPDATE",
        (user, record_id),
    ).fetchone()


def find_plan(conn, user, record_id):
    return conn.execute(
        "SELECT * FROM integrations.life_record_plans WHERE user_id=%s AND record_id=%s",
        (user, record_id),
    ).fetchone()


def save_plan(conn, user, record, title, imported):
    return conn.execute(
        "INSERT INTO integrations.life_record_plans "
        "(record_id,user_id,list_id,task_ids,title,source_version) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (record["id"], user, imported["list_id"], imported["task_ids"], title, record["version"]),
    ).fetchone()


def delete(conn, user, record_id):
    row = conn.execute(
        "DELETE FROM integrations.life_records WHERE id=%s AND user_id=%s RETURNING id",
        (record_id, user),
    ).fetchone()
    if row:
        journal.remove_source_events(conn, user, "integrations", [record_id])
    return row
