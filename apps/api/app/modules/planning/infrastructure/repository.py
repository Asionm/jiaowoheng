from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import Connection

from app.modules.planning.domain.models import (
    StepCreate,
    StepUpdate,
    TaskCreate,
    TaskUpdate,
)

TASK_COLUMNS = (
    "id, title, due_at, estimated_minutes, status, important, "
    "list_id, recurrence, version, created_at"
)
STEP_COLUMNS = "id, task_id, title, completed, created_at"
LIST_COLUMNS = "id, title, position, created_at"


def insert_task(conn: Connection, user_id: UUID, data: TaskCreate) -> dict:
    return conn.execute(
        f"""INSERT INTO planning.tasks(user_id, title, due_at, estimated_minutes,
            list_id, recurrence)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING {TASK_COLUMNS}""",
        (
            user_id,
            data.title.strip(),
            data.due_at,
            data.estimated_minutes,
            data.list_id,
            data.recurrence,
        ),
    ).fetchone()


def fetch_task(conn: Connection, user_id: UUID, task_id: UUID) -> dict | None:
    return conn.execute(
        f"SELECT {TASK_COLUMNS} FROM planning.tasks WHERE id = %s AND user_id = %s",
        (task_id, user_id),
    ).fetchone()


def update_task(
    conn: Connection,
    user_id: UUID,
    task_id: UUID,
    data: TaskUpdate,
    *,
    title_changed: bool,
    due_at_changed: bool,
    estimated_changed: bool,
    important_changed: bool,
    list_changed: bool,
    recurrence_changed: bool = False,
) -> dict:
    """Apply a partial update guarded by optimistic locking (expected version)."""
    sets = ["version = planning.tasks.version + 1", "updated_at = now()"]
    params: list[object] = []
    if title_changed:
        sets.append("title = %s")
        params.append(data.title.strip())
    if due_at_changed:
        sets.append("due_at = %s")
        params.append(data.due_at)
    if estimated_changed:
        sets.append("estimated_minutes = %s")
        params.append(data.estimated_minutes)
    if data.status is not None:
        sets.append("status = %s")
        params.append(data.status)
    if important_changed:
        sets.append("important = %s")
        params.append(data.important)
    if list_changed:
        sets.append("list_id = %s")
        params.append(data.list_id)
    if recurrence_changed:
        sets.append("recurrence = %s")
        params.append(data.recurrence)
    params += [task_id, user_id, data.version]
    return conn.execute(
        f"""UPDATE planning.tasks SET {", ".join(sets)}
        WHERE id = %s AND user_id = %s AND version = %s
        RETURNING {TASK_COLUMNS}""",
        params,
    ).fetchone()


def list_tasks(
    conn: Connection,
    user_id: UUID,
    limit: int,
    offset: int,
    due_from: object | None = None,
    due_to: object | None = None,
    status: Literal["pending", "completed", "cancelled"] | None = None,
) -> list[dict]:
    where = "WHERE user_id = %s"
    params: list[object] = [user_id]
    if due_from is not None:
        where += " AND due_at >= %s"
        params.append(due_from)
    if due_to is not None:
        where += " AND due_at < %s"
        params.append(due_to)
    if status is not None:
        where += " AND status = %s"
        params.append(status)
    if due_from is not None or due_to is not None:
        order = "ORDER BY due_at ASC NULLS LAST, created_at ASC, id ASC"
    else:
        order = "ORDER BY created_at DESC, id DESC"
    return conn.execute(
        f"""SELECT {TASK_COLUMNS} FROM planning.tasks {where} {order}
        LIMIT %s OFFSET %s""",
        [*params, limit, offset],
    ).fetchall()


def summary_counts(conn: Connection, user_id: UUID, day_start: datetime, day_end: datetime) -> dict:
    """一天的 pending 计数。客户端只翻到前 50 条，badge 必须在 SQL 里数一次才不谎报。"""
    return conn.execute(
        """SELECT
            COUNT(*) FILTER (WHERE due_at >= %s AND due_at < %s) AS open_today,
            COUNT(*) FILTER (WHERE due_at < %s) AS overdue,
            COUNT(*) FILTER (WHERE important) AS important_open,
            COUNT(*) FILTER (WHERE due_at IS NULL) AS unscheduled
        FROM planning.tasks WHERE user_id = %s AND status = 'pending'""",
        (day_start, day_end, day_start, user_id),
    ).fetchone()


def step_counts(conn: Connection, user_id: UUID) -> dict[UUID, tuple[int, int]]:
    """Per-task checklist progress: task_id -> (total steps, done steps)."""
    rows = conn.execute(
        """SELECT t.id, COUNT(s.id) AS total, COUNT(s.id) FILTER (WHERE s.completed) AS done
        FROM planning.tasks t
        LEFT JOIN planning.task_steps s ON s.task_id = t.id
        WHERE t.user_id = %s
        GROUP BY t.id""",
        (user_id,),
    ).fetchall()
    return {row["id"]: (row["total"], row["done"]) for row in rows}


def list_steps(conn: Connection, task_id: UUID) -> list[dict]:
    return conn.execute(
        f"""SELECT {STEP_COLUMNS} FROM planning.task_steps
        WHERE task_id = %s ORDER BY sort_order ASC, created_at ASC, id ASC""",
        (task_id,),
    ).fetchall()


def insert_step(conn: Connection, task_id: UUID, data: StepCreate) -> dict:
    return conn.execute(
        f"""INSERT INTO planning.task_steps(task_id, title)
        VALUES (%s, %s)
        RETURNING {STEP_COLUMNS}""",
        (task_id, data.title.strip()),
    ).fetchone()


def update_step(
    conn: Connection,
    task_id: UUID,
    step_id: UUID,
    data: StepUpdate,
    *,
    title_changed: bool,
    completed_changed: bool,
) -> dict | None:
    sets = ["updated_at = now()"]
    params: list[object] = []
    if title_changed:
        sets.append("title = %s")
        params.append(data.title.strip())
    if completed_changed:
        sets.append("completed = %s")
        params.append(data.completed)
    params += [task_id, step_id]
    return conn.execute(
        f"""UPDATE planning.task_steps SET {", ".join(sets)}
        WHERE task_id = %s AND id = %s
        RETURNING {STEP_COLUMNS}""",
        params,
    ).fetchone()


def delete_step(conn: Connection, task_id: UUID, step_id: UUID) -> bool:
    row = conn.execute(
        "DELETE FROM planning.task_steps WHERE task_id = %s AND id = %s RETURNING id",
        (task_id, step_id),
    ).fetchone()
    return row is not None


def insert_list(conn: Connection, user_id: UUID, title: str, position: int) -> dict:
    return conn.execute(
        f"""INSERT INTO planning.task_lists(user_id, title, position)
        VALUES (%s, %s, %s)
        RETURNING {LIST_COLUMNS}""",
        (user_id, title, position),
    ).fetchone()


def list_lists(conn: Connection, user_id: UUID) -> list[dict]:
    return conn.execute(
        f"""SELECT {LIST_COLUMNS} FROM planning.task_lists
        WHERE user_id = %s ORDER BY position ASC, created_at ASC, id ASC""",
        (user_id,),
    ).fetchall()


def fetch_list(conn: Connection, user_id: UUID, list_id: UUID) -> dict | None:
    return conn.execute(
        f"SELECT {LIST_COLUMNS} FROM planning.task_lists WHERE id = %s AND user_id = %s",
        (list_id, user_id),
    ).fetchone()


def rename_list(conn: Connection, user_id: UUID, list_id: UUID, title: str) -> dict | None:
    return conn.execute(
        f"""UPDATE planning.task_lists SET title = %s
        WHERE id = %s AND user_id = %s
        RETURNING {LIST_COLUMNS}""",
        (title, list_id, user_id),
    ).fetchone()


def delete_list(conn: Connection, user_id: UUID, list_id: UUID) -> bool:
    row = conn.execute(
        "DELETE FROM planning.task_lists WHERE id = %s AND user_id = %s RETURNING id",
        (list_id, user_id),
    ).fetchone()
    return row is not None


def insert_focus(
    conn: Connection,
    user_id: UUID,
    task_id: UUID | None,
    start_at: object,
    end_at: object,
    status: Literal["completed", "cancelled"],
) -> dict:
    return conn.execute(
        """INSERT INTO planning.focus_sessions(user_id, task_id, start_at, end_at, status)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, task_id, start_at, end_at, status""",
        (user_id, task_id, start_at, end_at, status),
    ).fetchone()


def list_focus(conn: Connection, user_id: UUID, limit: int) -> list[dict]:
    return conn.execute(
        """SELECT s.id, s.task_id, t.title AS task_title, s.start_at, s.end_at, s.status
        FROM planning.focus_sessions s
        LEFT JOIN planning.tasks t ON t.id = s.task_id
        WHERE s.user_id = %s
        ORDER BY s.end_at DESC, s.id DESC
        LIMIT %s""",
        (user_id, limit),
    ).fetchall()


# ---- 待办主动建议（第一期：到期任务准备）----


def sync_due_suggestions(conn: Connection, user_id: UUID, kinds: dict[UUID, str]) -> None:
    """把当前待办任务的到期事实同步进建议表；已存在的记录保持原状态
    （dismissed/postponed 不换措辞复活），新事实按 (user, task, kind) 幂等插入。"""
    for task_id, kind in kinds.items():
        conn.execute(
            """INSERT INTO planning.suggestions(user_id, task_id, kind)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id, task_id, kind) DO NOTHING""",
            (user_id, task_id, kind),
        )


def fetch_active_suggestions(
    conn: Connection, user_id: UUID, day_start, day_end, limit: int = 1
) -> list[dict]:
    """可展示的建议（active 且已到展示时间），最紧急在前；同屏最多 limit 条。

    任务的当前 due_at 必须仍与建议的 kind 匹配（目标已变更不按旧版本展示）。
    """
    return conn.execute(
        """SELECT s.id, s.kind, s.task_id, t.title, t.due_at
        FROM planning.suggestions s
        JOIN planning.tasks t ON t.id = s.task_id AND t.user_id = s.user_id
        WHERE s.user_id = %s AND s.status IN ('active', 'postponed')
          AND s.show_after <= now()
          AND t.status = 'pending'
          AND (
            (s.kind = 'due_today' AND t.due_at >= %s AND t.due_at < %s)
            OR (s.kind = 'overdue' AND t.due_at < %s)
          )
        ORDER BY t.due_at ASC NULLS LAST
        LIMIT %s""",
        (user_id, day_start, day_end, day_start, limit),
    ).fetchall()


def fetch_suggestion(conn: Connection, user_id: UUID, suggestion_id: UUID) -> dict | None:
    return conn.execute(
        "SELECT id, kind, status, task_id FROM planning.suggestions WHERE id = %s AND user_id = %s",
        (suggestion_id, user_id),
    ).fetchone()


def set_suggestion_status(
    conn: Connection, user_id: UUID, suggestion_id: UUID, status: str, show_after=None
) -> dict | None:
    """更新建议状态；返回更新后的行（kind/task_id），不存在时返回 None。"""
    return conn.execute(
        """UPDATE planning.suggestions SET status = %s,
            show_after = COALESCE(%s, show_after), updated_at = now()
        WHERE id = %s AND user_id = %s
        RETURNING id, kind, task_id""",
        (status, show_after, suggestion_id, user_id),
    ).fetchone()


def focus_minutes(conn, user, start, end):
    row = conn.execute(
        """SELECT COALESCE(SUM(EXTRACT(EPOCH FROM (end_at-start_at))/60),0) AS minutes
        FROM planning.focus_sessions WHERE user_id=%s AND status='completed'
        AND end_at>=%s AND end_at<%s""",
        (user, start, end),
    ).fetchone()
    return int(row["minutes"] or 0)
