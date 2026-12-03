from psycopg.types.json import Jsonb


def lock(conn, user, clip_id):
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        (f"recording-task:{user}:{clip_id}",),
    )


def find(conn, user, clip_id):
    return conn.execute(
        "SELECT * FROM integrations.recording_tasks WHERE user_id=%s AND clip_id=%s",
        (user, clip_id),
    ).fetchone()


def save(conn, user, data, task_id):
    return conn.execute(
        "INSERT INTO integrations.recording_tasks (user_id,clip_id,task_id,metadata) "
        "VALUES (%s,%s,%s,%s) RETURNING *",
        (user, data.clip_id, task_id, Jsonb(data.model_dump(mode="json"))),
    ).fetchone()


def list_for_user(conn, user):
    return conn.execute(
        "SELECT a.task_id,a.metadata,to_jsonb(r) AS record "
        "FROM integrations.recording_tasks a LEFT JOIN integrations.life_records r "
        "ON r.user_id=a.user_id AND r.clip_id=a.clip_id "
        "WHERE a.user_id=%s ORDER BY a.created_at DESC",
        (user,),
    ).fetchall()
