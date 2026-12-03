"""bridge 仓储：本模块 SQL 集中在此，全部参数化，不读写其他模块的表。"""

from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.modules.bridge.domain import protocol

DEVICE_COLUMNS = (
    "id, user_id, name, platform, connector_version, agents, policy, state, "
    "last_seen_at, created_at, revoked_at"
)
TASK_COLUMNS = (
    "id, user_id, device_id, agent, title, prompt, origin, origin_ref, workdir, "
    "permission_mode, model_role, state, seq, attempt, lease_expires_at, cancel_requested_at, "
    "idempotency_key, session_ref, result_summary, exit_code, error_code, created_at, "
    "assigned_at, started_at, finished_at"
)
ACTIVE_STATES = ("queued", "assigned", "awaiting_approval", "running", "awaiting_input")
_TERMINAL = ("succeeded", "failed", "cancelled", "expired")


def _json(value: Any) -> Jsonb:
    return Jsonb(value if value is not None else {})


# ---------------------------------------------------------------- 配对与设备
def create_pair_code(conn: Connection, user: UUID, code_hash: str, device_name: str) -> dict:
    return conn.execute(
        """INSERT INTO bridge.pair_codes(code_hash, user_id, device_name, expires_at)
        VALUES (%s, %s, %s, now() + make_interval(secs => %s))
        RETURNING code_hash, user_id, device_name, expires_at""",
        (code_hash, user, device_name, protocol.PAIR_CODE_TTL_SECONDS),
    ).fetchone()


def drop_expired_pair_codes(conn: Connection, user: UUID) -> None:
    conn.execute("DELETE FROM bridge.pair_codes WHERE user_id=%s AND expires_at < now()", (user,))


def find_pair_code(conn: Connection, code_hash: str) -> dict | None:
    return conn.execute(
        """SELECT code_hash, user_id, device_name, attempts, expires_at, used_at
        FROM bridge.pair_codes WHERE code_hash=%s FOR UPDATE""",
        (code_hash,),
    ).fetchone()


def bump_pair_code_attempts(conn: Connection, code_hash: str) -> None:
    conn.execute(
        "UPDATE bridge.pair_codes SET attempts=attempts+1 WHERE code_hash=%s", (code_hash,)
    )


def consume_pair_code(conn: Connection, code_hash: str) -> None:
    conn.execute("UPDATE bridge.pair_codes SET used_at=now() WHERE code_hash=%s", (code_hash,))


def insert_device(
    conn: Connection,
    *,
    user: UUID,
    name: str,
    platform: str,
    connector_version: str,
    token_hash: str,
    agents: list[dict],
    policy: dict,
) -> dict:
    row = conn.execute(
        f"""INSERT INTO bridge.devices(user_id, name, platform, connector_version, token_hash,
            agents, policy, state, last_seen_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'online', now())
        RETURNING {DEVICE_COLUMNS}""",
        (
            user,
            name,
            platform,
            connector_version,
            token_hash,
            _json(agents),
            _json(policy),
        ),
    ).fetchone()
    return row


def find_device_by_token(conn: Connection, token_hash: str) -> dict | None:
    return conn.execute(
        f"""SELECT {DEVICE_COLUMNS} FROM bridge.devices
        WHERE token_hash=%s AND revoked_at IS NULL""",
        (token_hash,),
    ).fetchone()


def get_device(conn: Connection, user: UUID, device_id: UUID) -> dict | None:
    return conn.execute(
        f"SELECT {DEVICE_COLUMNS} FROM bridge.devices WHERE id=%s AND user_id=%s",
        (device_id, user),
    ).fetchone()


def list_devices(conn: Connection, user: UUID) -> list[dict]:
    # 已吊销的设备不出现：手机端不该残留一行永远点不动的「已吊销」卡片，
    # 统计里的设备数也要跟着减一，吊销才算真的生效。
    return conn.execute(
        f"""SELECT {DEVICE_COLUMNS},
            (state='online' AND last_seen_at > now() - make_interval(secs => %s)) AS online
        FROM bridge.devices WHERE user_id=%s AND revoked_at IS NULL
        ORDER BY created_at DESC""",
        (protocol.ONLINE_WINDOW_SECONDS, user),
    ).fetchall()


def touch_device(
    conn: Connection,
    device_id: UUID,
    *,
    agents: list[dict] | None = None,
    policy: dict | None = None,
    connector_version: str = "",
    platform: str = "",
    name: str = "",
) -> None:
    """设备上线时刷新自报信息；缺省字段保持原值，避免 hello 覆盖成空。"""
    updates = ["state='online'", "last_seen_at=now()"]
    params: list[object] = []
    if agents is not None:
        updates.append("agents=%s")
        params.append(_json(agents))
    if policy is not None:
        updates.append("policy=%s")
        params.append(_json(policy))
    if connector_version:
        updates.append("connector_version=%s")
        params.append(connector_version)
    if platform:
        updates.append("platform=%s")
        params.append(platform)
    if name:
        updates.append("name=%s")
        params.append(name)
    params.append(device_id)
    conn.execute(
        f"UPDATE bridge.devices SET {', '.join(updates)} WHERE id=%s",
        params,
    )


def set_device_offline(conn: Connection, device_id: UUID) -> None:
    conn.execute(
        """UPDATE bridge.devices SET state='offline', last_seen_at=now()
        WHERE id=%s AND revoked_at IS NULL""",
        (device_id,),
    )


def device_revoked(conn: Connection, device_id: UUID) -> bool:
    row = conn.execute("SELECT revoked_at FROM bridge.devices WHERE id=%s", (device_id,)).fetchone()
    return bool(row and row["revoked_at"] is not None)


def revoke_device(conn: Connection, user: UUID, device_id: UUID) -> dict | None:
    return conn.execute(
        f"""UPDATE bridge.devices SET state='revoked', revoked_at=now(),
                token_hash='revoked-'||id::text, last_seen_at=now()
        WHERE id=%s AND user_id=%s AND revoked_at IS NULL
        RETURNING {DEVICE_COLUMNS}""",
        (device_id, user),
    ).fetchone()


def rename_device(conn: Connection, user: UUID, device_id: UUID, name: str) -> dict | None:
    return conn.execute(
        f"UPDATE bridge.devices SET name=%s WHERE id=%s AND user_id=%s RETURNING {DEVICE_COLUMNS}",
        (name, device_id, user),
    ).fetchone()


def expire_device_tasks(conn: Connection, device_id: UUID, user: UUID) -> list[dict]:
    """设备吊销后未结束的任务不再可信，一律标过期（执行结果无法确认）。"""
    return conn.execute(
        """UPDATE bridge.task_runs SET state='expired', finished_at=now(), lease_expires_at=NULL,
                error_code='device_revoked'
        WHERE device_id=%s AND user_id=%s
          AND state NOT IN ('succeeded','failed','cancelled','expired')
        RETURNING id""",
        (device_id, user),
    ).fetchall()


def record_connection(
    conn: Connection, *, device_id: UUID, user: UUID, transport: str, remote_addr: str, version: str
) -> int:
    row = conn.execute(
        """INSERT INTO bridge.device_connections(
                device_id, user_id, transport, remote_addr, connector_version)
        VALUES (%s, %s, %s, %s, %s) RETURNING id""",
        (device_id, user, transport, remote_addr, version),
    ).fetchone()
    return row["id"]


def close_connection(conn: Connection, connection_id: int, reason: str) -> None:
    conn.execute(
        "UPDATE bridge.device_connections SET disconnected_at=now(), close_reason=%s WHERE id=%s",
        (reason[:120], connection_id),
    )


# ---------------------------------------------------------------- 任务
def insert_task(conn: Connection, data: dict) -> tuple[dict, bool]:
    """写入任务；命中 (user_id, idempotency_key) 时返回既有任务而不是重复下发。"""
    row = conn.execute(
        """INSERT INTO bridge.task_runs(
                user_id, device_id, agent, title, prompt, origin, origin_ref,
                workdir, permission_mode, model_role, idempotency_key, lease_expires_at)
        VALUES (
                %(user)s, %(device_id)s, %(agent)s, %(title)s, %(prompt)s,
                %(origin)s, %(origin_ref)s, %(workdir)s, %(permission_mode)s,
                %(model_role)s, %(idempotency_key)s, now() + interval '24 hours')
        ON CONFLICT (user_id, idempotency_key) DO NOTHING
        RETURNING """
        + TASK_COLUMNS,
        data,
    ).fetchone()
    if row:
        return row, True
    return (
        conn.execute(
            f"SELECT {TASK_COLUMNS} FROM bridge.task_runs WHERE user_id=%s AND idempotency_key=%s",
            (data["user"], data["idempotency_key"]),
        ).fetchone(),
        False,
    )


def get_task(conn: Connection, user: UUID, task_id: UUID) -> dict | None:
    return conn.execute(
        f"SELECT {TASK_COLUMNS} FROM bridge.task_runs WHERE id=%s AND user_id=%s",
        (task_id, user),
    ).fetchone()


def delete_task(conn: Connection, user: UUID, task_id: UUID) -> bool:
    """终态行原子删除，事件/产物/关联由外键级联；未命中不改变任何数据。"""
    row = conn.execute(
        """DELETE FROM bridge.task_runs
        WHERE id=%s AND user_id=%s AND state = ANY(%s::text[]) RETURNING id""",
        (task_id, user, list(_TERMINAL)),
    ).fetchone()
    return row is not None


def list_tasks(
    conn: Connection,
    user: UUID,
    *,
    state: str | None = None,
    device_id: UUID | None = None,
    origin: str | None = None,
    limit: int = 50,
    offset: int = 0,
    todo_id: UUID | None = None,
) -> list[dict]:
    where = ["user_id=%s"]
    params: list[object] = [user]
    if todo_id is not None:
        where.append(
            "EXISTS (SELECT 1 FROM bridge.task_links l WHERE l.task_id=task_runs.id "
            "AND l.user_id=task_runs.user_id AND l.kind='todo' AND l.ref_id=%s)"
        )
        params.append(todo_id)
    if state == "active":
        where.append("state = ANY(%s::text[])")
        params.append(list(ACTIVE_STATES))
    elif state:
        where.append("state=%s")
        params.append(state)
    if device_id:
        where.append("device_id=%s")
        params.append(device_id)
    if origin:
        where.append("origin=%s")
        params.append(origin)
    params.extend([limit, offset])
    return conn.execute(
        f"""SELECT {TASK_COLUMNS} FROM bridge.task_runs
        WHERE {" AND ".join(where)} ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
        params,
    ).fetchall()


def count_active_tasks(conn: Connection, user: UUID) -> int:
    return conn.execute(
        "SELECT count(*) AS n FROM bridge.task_runs WHERE user_id=%s AND state = ANY(%s::text[])",
        (user, list(ACTIVE_STATES)),
    ).fetchone()["n"]


def queued_tasks(conn: Connection, device_id: UUID, limit: int = 8) -> list[dict]:
    """设备重新上线时补发：排队中且未被排队上限淘汰的任务。"""
    return conn.execute(
        f"""SELECT {TASK_COLUMNS} FROM bridge.task_runs
        WHERE device_id=%s AND state='queued'
        ORDER BY created_at LIMIT %s""",
        (device_id, limit),
    ).fetchall()


def claim_task(conn: Connection, device_id: UUID, task_id: UUID) -> dict | None:
    """accepted 帧即接单。已接单或已结束时命中不到，由调用方按重复处理。"""
    return conn.execute(
        f"""UPDATE bridge.task_runs SET state='assigned', assigned_at=now(),
                lease_expires_at = now() + make_interval(secs => %s)
        WHERE id=%s AND device_id=%s AND state='queued'
        RETURNING {TASK_COLUMNS}""",
        (protocol.LEASE_SECONDS, task_id, device_id),
    ).fetchone()


def reject_task(conn: Connection, device_id: UUID, task_id: UUID, reason: str) -> dict | None:
    """设备明确拒单（目录不存在、Agent 不可用）时回到 queued 并记录原因，可改派。"""
    return conn.execute(
        f"""UPDATE bridge.task_runs SET error_code=%s,
                lease_expires_at = now() + interval '24 hours'
        WHERE id=%s AND device_id=%s AND state='queued'
        RETURNING {TASK_COLUMNS}""",
        (reason[:60], task_id, device_id),
    ).fetchone()


def transition_task(conn: Connection, task_id: UUID, state: str) -> dict | None:
    """非终态迁移；进入 running 时补 started_at，并续租约。终态行由 finish_task 写。"""
    started = (
        ", started_at=COALESCE(started_at, now())"
        if state
        in {
            "running",
            "awaiting_input",
            "awaiting_approval",
        }
        else ""
    )
    return conn.execute(
        f"""UPDATE bridge.task_runs SET state=%s{started},
                lease_expires_at = now() + make_interval(secs => %s)
        WHERE id=%s AND state NOT IN ('succeeded','failed','cancelled','expired')
        RETURNING {TASK_COLUMNS}""",
        (state, protocol.LEASE_SECONDS, task_id),
    ).fetchone()


def finish_task(
    conn: Connection,
    task_id: UUID,
    *,
    state: str,
    summary: str = "",
    exit_code: int | None = None,
    error_code: str = "",
    session_ref: str = "",
) -> dict | None:
    return conn.execute(
        f"""UPDATE bridge.task_runs SET state=%s, finished_at=now(), lease_expires_at=NULL,
                result_summary=%s, exit_code=%s, error_code=%s,
                session_ref=COALESCE(NULLIF(%s, ''), session_ref)
        WHERE id=%s AND state NOT IN ('succeeded','failed','cancelled','expired')
        RETURNING {TASK_COLUMNS}""",
        (state, summary[:4000], exit_code, error_code[:60], session_ref[:120], task_id),
    ).fetchone()


def touch_lease(conn: Connection, device_id: UUID, task_ids: list[UUID]) -> list[UUID]:
    """心跳续租：只续本设备仍在跑的任务，返回实际续上的 id。"""
    renewed = []
    for task_id in task_ids:
        row = conn.execute(
            """UPDATE bridge.task_runs SET lease_expires_at = now() + make_interval(secs => %s)
            WHERE id=%s AND device_id=%s AND state = ANY(%s::text[]) RETURNING id""",
            (protocol.LEASE_SECONDS, task_id, device_id, list(ACTIVE_STATES)),
        ).fetchone()
        if row:
            renewed.append(row["id"])
    return renewed


def request_cancel(conn: Connection, user: UUID, task_id: UUID) -> dict | None:
    return conn.execute(
        f"""UPDATE bridge.task_runs SET cancel_requested_at = COALESCE(cancel_requested_at, now())
        WHERE id=%s AND user_id=%s AND state NOT IN ('succeeded','failed','cancelled','expired')
        RETURNING {TASK_COLUMNS}""",
        (task_id, user),
    ).fetchone()


def cancel_queued_task(conn: Connection, user: UUID, task_id: UUID) -> dict | None:
    """还没被设备接走的任务直接取消，避免等一个可能永远不上线的设备。"""
    return conn.execute(
        f"""UPDATE bridge.task_runs SET state='cancelled', finished_at=now(),
                cancel_requested_at=COALESCE(cancel_requested_at, now()), lease_expires_at=NULL,
                error_code='cancelled_by_user'
        WHERE id=%s AND user_id=%s AND state='queued'
        RETURNING {TASK_COLUMNS}""",
        (task_id, user),
    ).fetchone()


def expiring_queued_tasks(conn: Connection, device_id: UUID) -> list[dict]:
    return conn.execute(
        f"""SELECT {TASK_COLUMNS} FROM bridge.task_runs
        WHERE device_id=%s AND state='queued' AND created_at < now() - interval '24 hours'""",
        (device_id,),
    ).fetchall()


def stale_tasks(conn: Connection, device_id: UUID) -> list[dict]:
    """租约过期且设备没再报活：任务事实已不可信，标 expired。"""
    return conn.execute(
        f"""SELECT {TASK_COLUMNS} FROM bridge.task_runs
        WHERE device_id=%s AND state = ANY(%s::text[])
          AND state <> 'queued' AND lease_expires_at IS NOT NULL AND lease_expires_at < now()""",
        (device_id, list(ACTIVE_STATES)),
    ).fetchall()


def latest_decision_events(conn: Connection, device_id: UUID) -> list[dict]:
    """仍在等审批的任务上最后一次手机端表态，重连时补发为 task.approve / task.deny 帧。"""
    return conn.execute(
        """SELECT e.id AS event_id, e.task_id, e.payload
        FROM bridge.task_events e
        JOIN bridge.task_runs t ON t.id = e.task_id
        WHERE t.device_id=%s AND t.state = 'awaiting_approval'
          AND e.kind='decision'
          AND e.id = (SELECT max(x.id) FROM bridge.task_events x
                      WHERE x.task_id = e.task_id AND x.kind='decision')""",
        (device_id,),
    ).fetchall()


def pending_cancellations(conn: Connection, device_id: UUID) -> list[dict]:
    return conn.execute(
        f"""SELECT {TASK_COLUMNS} FROM bridge.task_runs
        WHERE device_id=%s AND cancel_requested_at IS NOT NULL
          AND state NOT IN ('succeeded','failed','cancelled','expired')""",
        (device_id,),
    ).fetchall()


# ---------------------------------------------------------------- 事件与产物
def append_event(
    conn: Connection, *, task_id: UUID, user: UUID, seq: int | None, kind: str, payload: dict
) -> dict | None:
    """(task_id, seq) 唯一：桌面重传同一条事件时返回 None，由调用方计成重复。"""
    return conn.execute(
        """INSERT INTO bridge.task_events(task_id, user_id, seq, kind, payload)
        VALUES (%s, %s, %s, %s, %s) ON CONFLICT (task_id, seq) DO NOTHING
        RETURNING id, task_id, user_id, seq, kind, payload, created_at""",
        (task_id, user, seq, kind, _json(payload)),
    ).fetchone()


def latest_answer_events(conn: Connection, device_id: UUID) -> list[dict]:
    """未结束任务的最后一条用户追加指令，重连时补发为 task.input 帧。

    只认 seq 为空的行：那是云端自己写入的用户指令。桌面回传的 answer 带 seq，
    若一并计入，它会成为新的 max(id)，重连补发就把同一条指令又推回桌面，
    桌面再回传……每次轮询都放大一遍。
    """
    return conn.execute(
        """SELECT e.id AS event_id, e.task_id, e.payload
        FROM bridge.task_events e
        JOIN bridge.task_runs t ON t.id = e.task_id
        WHERE t.device_id=%s AND t.state = ANY(%s::text[]) AND t.cancel_requested_at IS NULL
          AND e.kind='answer' AND e.seq IS NULL
          AND e.id = (SELECT max(x.id) FROM bridge.task_events x
                      WHERE x.task_id = e.task_id AND x.kind='answer' AND x.seq IS NULL)""",
        (device_id, list(ACTIVE_STATES)),
    ).fetchall()


def advance_watermark(conn: Connection, task_id: UUID, seq: int) -> None:
    conn.execute("UPDATE bridge.task_runs SET seq = GREATEST(seq, %s) WHERE id=%s", (seq, task_id))


def list_events(
    conn: Connection, *, user: UUID, task_id: UUID, after: int = 0, limit: int = 200
) -> list[dict]:
    return conn.execute(
        """SELECT id, task_id, user_id, seq, kind, payload, created_at
        FROM bridge.task_events
        WHERE task_id=%s AND user_id=%s AND id > %s ORDER BY id LIMIT %s""",
        (task_id, user, after, limit),
    ).fetchall()


def insert_artifact(
    conn: Connection,
    *,
    task_id: UUID,
    user: UUID,
    kind: str,
    name: str,
    path: str,
    mime: str,
    size: int,
    sha256: str,
    text: str,
    truncated: bool,
    asset_id: UUID | None = None,
) -> dict | None:
    return conn.execute(
        """INSERT INTO bridge.task_artifacts(
                task_id, user_id, kind, name, path, mime, size, sha256, text, truncated, asset_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, kind, name, path, mime, size, sha256, text, truncated, asset_id, created_at""",
        (
            task_id,
            user,
            kind,
            name[:200],
            path[:500],
            mime[:80],
            size,
            sha256[:80],
            text,
            truncated,
            asset_id,
        ),
    ).fetchone()


def get_artifact(conn: Connection, *, user: UUID, task_id: UUID, artifact_id: UUID) -> dict | None:
    return conn.execute(
        """SELECT id, kind, name, path, mime, size, sha256, text, truncated, asset_id, created_at
        FROM bridge.task_artifacts WHERE id=%s AND task_id=%s AND user_id=%s""",
        (artifact_id, task_id, user),
    ).fetchone()


def list_artifacts(conn: Connection, *, user: UUID, task_id: UUID, limit: int = 50) -> list[dict]:
    return conn.execute(
        """SELECT id, kind, name, path, mime, size, sha256, text, truncated, asset_id, created_at
        FROM bridge.task_artifacts WHERE task_id=%s AND user_id=%s
        ORDER BY created_at LIMIT %s""",
        (task_id, user, limit),
    ).fetchall()


def link_task(conn: Connection, *, task_id: UUID, user: UUID, kind: str, ref_id: UUID) -> None:
    conn.execute(
        """INSERT INTO bridge.task_links(task_id, user_id, kind, ref_id)
        VALUES (%s, %s, %s, %s) ON CONFLICT (task_id, kind, ref_id) DO NOTHING""",
        (task_id, user, kind, ref_id),
    )


def task_links(conn: Connection, *, user: UUID, task_id: UUID) -> list[dict]:
    return conn.execute(
        "SELECT kind, ref_id, created_at FROM bridge.task_links WHERE task_id=%s AND user_id=%s",
        (task_id, user),
    ).fetchall()


def lock_task(conn: Connection, user: UUID, task_id: UUID) -> dict | None:
    return conn.execute(
        f"SELECT {TASK_COLUMNS} FROM bridge.task_runs WHERE id=%s AND user_id=%s FOR UPDATE",
        (task_id, user),
    ).fetchone()


def accepted_todos(conn: Connection, *, user: UUID, task_id: UUID) -> set[str]:
    rows = conn.execute(
        """SELECT payload->>'todo_id' AS todo_id FROM bridge.task_events
        WHERE task_id=%s AND user_id=%s AND kind='decision'
          AND payload->>'action'='accept_result'""",
        (task_id, user),
    ).fetchall()
    return {row["todo_id"] for row in rows}


def count_events(conn: Connection, task_id: UUID) -> int:
    return conn.execute(
        "SELECT count(*) AS n FROM bridge.task_events WHERE task_id=%s", (task_id,)
    ).fetchone()["n"]
