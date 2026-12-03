import calendar
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg import Connection

from app.core.events import LifeEventInput
from app.modules.identity.public import profile
from app.modules.journal.public import append_event
from app.modules.planning.domain.models import (
    FocusCreate,
    StepCreate,
    StepUpdate,
    SuggestionReschedule,
    Task,
    TaskCreate,
    TaskDetail,
    TaskSuggestion,
    TaskUpdate,
)
from app.modules.planning.infrastructure import repository


def _load_owned(conn: Connection, user_id: UUID, task_id: UUID) -> dict:
    task = repository.fetch_task(conn, user_id, task_id)
    if task is None:
        raise HTTPException(404, "待办不存在或已被删除")
    return task


def _check_list(conn: Connection, user_id: UUID, list_id: UUID | None) -> None:
    if list_id is not None and repository.fetch_list(conn, user_id, list_id) is None:
        raise HTTPException(404, "列表不存在或已被删除")


# ---- 自定义列表（Microsoft To Do 式归集） ----


def create_list(conn: Connection, user_id: UUID, title: str) -> dict:
    title = title.strip()
    try:
        position = len(repository.list_lists(conn, user_id))
        return repository.insert_list(conn, user_id, title, position)
    except Exception as exc:  # duplicate title for the same user
        raise HTTPException(409, "已存在同名列表") from exc


def list_lists(conn: Connection, user_id: UUID) -> list[dict]:
    return repository.list_lists(conn, user_id)


def rename_list(conn: Connection, user_id: UUID, list_id: UUID, title: str) -> dict:
    if repository.fetch_list(conn, user_id, list_id) is None:
        raise HTTPException(404, "列表不存在或已被删除")
    try:
        renamed = repository.rename_list(conn, user_id, list_id, title.strip())
    except Exception as exc:
        raise HTTPException(409, "已存在同名列表") from exc
    if renamed is None:
        raise HTTPException(404, "列表不存在或已被删除")
    return renamed


def delete_list(conn: Connection, user_id: UUID, list_id: UUID) -> None:
    if not repository.delete_list(conn, user_id, list_id):
        raise HTTPException(404, "列表不存在或已被删除")


def _attach_steps(conn: Connection, user_id: UUID, tasks: list[dict]) -> list[dict]:
    counts = repository.step_counts(conn, user_id) if tasks else {}
    return [
        {
            **task,
            "total_steps": counts.get(task["id"], (0, 0))[0],
            "done_steps": counts.get(task["id"], (0, 0))[1],
        }
        for task in tasks
    ]


def _next_occurrence(base: datetime, recurrence: str) -> datetime:
    """Next due datetime for a recurring task, keeping the time of day."""
    if recurrence == "daily":
        return base + timedelta(days=1)
    if recurrence == "weekly":
        return base + timedelta(days=7)
    if recurrence == "monthly":
        year = base.year + (1 if base.month == 12 else 0)
        month = 1 if base.month == 12 else base.month + 1
        day = min(base.day, calendar.monthrange(year, month)[1])
        return base.replace(year=year, month=month, day=day)
    # weekdays: skip Saturday/Sunday
    nxt = base + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def create_task(conn: Connection, user_id: UUID, data: TaskCreate) -> dict:
    _check_list(conn, user_id, data.list_id)
    task = repository.insert_task(conn, user_id, data)
    append_event(
        conn,
        LifeEventInput(
            user_id=user_id,
            source_module="planning",
            source_entity_id=task["id"],
            event_type="planning.task.created.v1",
            occurred_at=datetime.now(UTC),
            status="planned",
            title=task["title"],
        ),
    )
    return {**task, "total_steps": 0, "done_steps": 0}


def update_task(conn: Connection, user_id: UUID, task_id: UUID, data: TaskUpdate) -> dict:
    current = _load_owned(conn, user_id, task_id)
    if current["version"] != data.version:
        raise HTTPException(
            409,
            "内容已被其他设备修改，请刷新后重试",
        )
    if "list_id" in data.model_fields_set:
        _check_list(conn, user_id, data.list_id)
    task = repository.update_task(
        conn,
        user_id,
        task_id,
        data,
        title_changed="title" in data.model_fields_set,
        due_at_changed="due_at" in data.model_fields_set,
        estimated_changed="estimated_minutes" in data.model_fields_set,
        important_changed="important" in data.model_fields_set,
        list_changed="list_id" in data.model_fields_set,
        recurrence_changed="recurrence" in data.model_fields_set,
    )
    if task is None:  # racing write between fetch and update
        raise HTTPException(409, "内容已被其他设备修改，请刷新后重试")
    if data.status == "completed" and current["status"] != "completed":
        append_event(
            conn,
            LifeEventInput(
                user_id=user_id,
                source_module="planning",
                source_entity_id=task["id"],
                event_type="planning.task.completed.v1",
                occurred_at=datetime.now(UTC),
                status="completed",
                title=task["title"],
            ),
        )
        recurrence = current["recurrence"]
        if recurrence:
            # 周期待办：完成即生成下一期实例（含同样的周期与归属信息）。
            base = current["due_at"] or datetime.now(UTC)
            create_task(
                conn,
                user_id,
                TaskCreate(
                    title=task["title"],
                    due_at=_next_occurrence(base, recurrence),
                    estimated_minutes=current["estimated_minutes"],
                    list_id=task["list_id"],
                    recurrence=recurrence,
                ),
            )
    elif data.status == "pending" and current["status"] == "completed":
        append_event(
            conn,
            LifeEventInput(
                user_id=user_id,
                source_module="planning",
                source_entity_id=task["id"],
                event_type="planning.task.reopened.v1",
                occurred_at=datetime.now(UTC),
                status="planned",
                title=task["title"],
            ),
        )
    total, done = repository.step_counts(conn, user_id).get(task["id"], (0, 0))
    return {**task, "total_steps": total, "done_steps": done}


def list_tasks(
    conn: Connection,
    user_id: UUID,
    limit: int,
    offset: int,
    due_from=None,
    due_to=None,
    status=None,
) -> list[dict]:
    tasks = repository.list_tasks(
        conn, user_id, limit, offset, due_from=due_from, due_to=due_to, status=status
    )
    return _attach_steps(conn, user_id, tasks)


def summary(conn: Connection, user_id: UUID) -> dict:
    """一天的 pending 计数，供计划页 badge 与后续首页紧急项共用同一口径。

    "今天"的边界按用户在 identity 里登记的 IANA 时区算，与到期建议用的是同一个日界。
    """
    me = profile(conn, user_id)
    zone = ZoneInfo(me.timezone)
    day_start = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    counts = repository.summary_counts(conn, user_id, day_start, day_start + timedelta(days=1))
    return {"date": day_start.date(), "timezone": me.timezone, **counts}


def get_task_detail(conn: Connection, user_id: UUID, task_id: UUID) -> TaskDetail:
    task = _load_owned(conn, user_id, task_id)
    total, done = repository.step_counts(conn, user_id).get(task["id"], (0, 0))
    return TaskDetail(
        task={**task, "total_steps": total, "done_steps": done},
        steps=repository.list_steps(conn, task_id),
    )


def create_step(conn: Connection, user_id: UUID, task_id: UUID, data: StepCreate) -> dict:
    _load_owned(conn, user_id, task_id)
    try:
        return repository.insert_step(conn, task_id, data)
    except Exception as exc:  # duplicate title within one task
        raise HTTPException(409, "已存在同名步骤") from exc


def update_step(
    conn: Connection, user_id: UUID, task_id: UUID, step_id: UUID, data: StepUpdate
) -> dict:
    _load_owned(conn, user_id, task_id)
    step = repository.update_step(
        conn,
        task_id,
        step_id,
        data,
        title_changed="title" in data.model_fields_set,
        completed_changed="completed" in data.model_fields_set,
    )
    if step is None:
        raise HTTPException(404, "步骤不存在或已被删除")
    return step


def delete_step(conn: Connection, user_id: UUID, task_id: UUID, step_id: UUID) -> None:
    _load_owned(conn, user_id, task_id)
    if not repository.delete_step(conn, task_id, step_id):
        raise HTTPException(404, "步骤不存在或已被删除")


def _focus_minutes(started: datetime, ended: datetime) -> int:
    return max(0, round((ended - started).total_seconds() / 60))


def _focus_record(row: dict) -> dict:
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "task_title": row.get("task_title"),
        "minutes": _focus_minutes(row["start_at"], row["end_at"]),
        "status": row["status"],
        "started_at": row["start_at"],
        "ended_at": row["end_at"],
    }


def create_focus(conn: Connection, user_id: UUID, data: FocusCreate) -> dict:
    """Record a finished focus session; completed sessions join the timeline."""
    if data.status == "completed" and data.minutes < 1:
        raise HTTPException(422, "完成的专注至少需要 1 分钟")
    task_title = None
    if data.task_id is not None:
        task_title = _load_owned(conn, user_id, data.task_id)["title"]
    ended = datetime.now(UTC)
    started = ended - timedelta(minutes=data.minutes)
    row = repository.insert_focus(conn, user_id, data.task_id, started, ended, data.status)
    record = {**_focus_record(row), "task_title": task_title}
    if data.status == "completed":
        title = f"专注 {record['minutes']} 分钟"
        if record["task_title"]:
            title += f" · {record['task_title']}"
        append_event(
            conn,
            LifeEventInput(
                user_id=user_id,
                source_module="planning",
                source_entity_id=record["id"],
                event_type="planning.focus.completed.v1",
                occurred_at=ended,
                status="completed",
                title=title,
            ),
        )
    return record


def list_focus(conn: Connection, user_id: UUID, limit: int) -> list[dict]:
    return [_focus_record(row) for row in repository.list_focus(conn, user_id, limit)]


# ---- 待办主动建议（第一期：到期任务准备，docs/09 第 9 节场景目录）----


SUGGESTION_LIMIT = 1  # 同屏最多一个主动建议区（09 文档 6.2 默认额度）
POSTPONE_HOUR = 8  # 稍后 = 次日 08:00 恢复候选


def list_suggestions(conn: Connection, user_id: UUID) -> list[TaskSuggestion]:
    """同步到期事实并返回当前可展示的建议（0 或 1 条）。

    proactive 关闭时不生成也不展示（09 文档 6.3 与 11 节偏好语义）。
    事实只来自真实数据：pending 且有 due_at 的任务；无日期不猜。
    """
    me = profile(conn, user_id)
    if not me.preferences.proactive:
        return []
    tz = ZoneInfo(me.timezone)
    day_start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)

    rows = conn.execute(
        """SELECT id, due_at FROM planning.tasks
        WHERE user_id = %s AND status = 'pending' AND due_at IS NOT NULL""",
        (user_id,),
    ).fetchall()
    kinds: dict[UUID, str] = {}
    for row in rows:
        due_local = row["due_at"].astimezone(tz)
        if due_local < day_start:
            kinds[row["id"]] = "overdue"
        elif due_local < day_end:
            kinds[row["id"]] = "due_today"
    if kinds:
        repository.sync_due_suggestions(conn, user_id, kinds)

    suggestions = []
    step_map = repository.step_counts(conn, user_id)
    active = repository.fetch_active_suggestions(
        conn, user_id, day_start, day_end, SUGGESTION_LIMIT
    )
    for s in active:
        task = repository.fetch_task(conn, user_id, s["task_id"])
        if task is None or task["status"] != "pending" or task["due_at"] is None:
            continue  # 目标已变更/完成/删除：不按旧版本展示
        total, done = step_map.get(task["id"], (0, 0))
        due_local = task["due_at"].astimezone(tz)
        days_over = max(0, (day_start.date() - due_local.date()).days)
        suggestions.append(
            TaskSuggestion(
                id=s["id"],
                kind=s["kind"],
                days_over=days_over,
                task=Task(**{**task, "total_steps": total, "done_steps": done}),
            )
        )
    return suggestions


def dismiss_suggestion(conn: Connection, user_id: UUID, suggestion_id: UUID) -> None:
    """先不用：这件事不要再劝，不换措辞复活（09 文档 5.2）。"""
    if repository.set_suggestion_status(conn, user_id, suggestion_id, "dismissed") is None:
        raise HTTPException(404, "建议不存在或已处理")


def postpone_suggestion(conn: Connection, user_id: UUID, suggestion_id: UUID) -> None:
    """稍后：次日 08:00 恢复候选（仍需当时有效）。"""
    me = profile(conn, user_id)
    tz = ZoneInfo(me.timezone)
    tomorrow = (datetime.now(tz) + timedelta(days=1)).replace(
        hour=POSTPONE_HOUR, minute=0, second=0, microsecond=0
    )
    updated = repository.set_suggestion_status(
        conn, user_id, suggestion_id, "postponed", tomorrow.astimezone(UTC)
    )
    if updated is None:
        raise HTTPException(404, "建议不存在或已处理")


def reschedule_suggestion(
    conn: Connection, user_id: UUID, suggestion_id: UUID, data: SuggestionReschedule
) -> dict:
    """确认行动：按建议改期。确认前重验建议状态与乐观锁版本，重复确认不重复执行。"""
    suggestion = repository.fetch_suggestion(conn, user_id, suggestion_id)
    # 稍后恢复（到点）的建议同样可以确认执行；先不用/已执行的不接受旧方案。
    if suggestion is None or suggestion["status"] not in ("active", "postponed"):
        raise HTTPException(409, "建议已失效或已被处理，请刷新查看最新安排")
    updated = update_task(
        conn,
        user_id,
        suggestion["task_id"],
        TaskUpdate(due_at=data.new_due_at, version=data.version),
    )
    repository.set_suggestion_status(conn, user_id, suggestion_id, "acted")
    return updated
