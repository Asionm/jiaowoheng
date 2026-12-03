"""每日三问与主页主动状态。

时刻来自用户自己留下记录的真实节奏，内容只由已授权的事实决定；模型不参与选题，
后续接入用户画像时替换 `habit_anchors` 的依据即可，其余链路不变。
"""

import json
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.modules.agent.application import delegation as delegation_plan
from app.modules.agent.domain.actions import (
    AgentInquiry,
    Initiative,
    InitiativeNotice,
    InquiryAnswer,
    ProactiveState,
)
from app.modules.agent.infrastructure import inquiries as repo
from app.modules.health import public as health
from app.modules.identity import public as identity
from app.modules.journal import public as journal
from app.modules.planning import public as planning

DEFAULT_ANCHORS = (9.0, 14.0, 20.5)  # 历史记录不足时的兜底时刻
SILENT_START, SILENT_END = 8, 22  # docs/09 §6.2 静默时段
STALE_HOURS = 6  # 过点 6 小时没回答即作废，不积压到第二天补发
QUIET_DAYS = 7  # 同槽位连续"先不用"3 次后安静一周
LEAD_DAYS = 3  # 截止前几天的提前提醒
LATE_NIGHT = (23, 5)  # 深夜关怀的本地钟点：23:00—04:59
SLOTS = (1, 2, 3)
PROGRESS_OPTIONS = ["推进了一些", "卡住了", "还没开始"]
# 晚上那一句没有可用事实时的自报选项：是给用户选的说法，不是我们替他下的结论。
EVENING_OPTIONS = ["推进了一点", "有件小事算数", "就是撑着过了一天"]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _shorten(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return []


def _dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return {}


def habit_anchors(rhythm, timezone: str, day: date) -> list[datetime]:
    """三个本地问询时刻：通常第一次记录的钟点、首末记录的中点、通常最后一次记录的钟点。"""
    zone = ZoneInfo(timezone)
    if rhythm.usable:
        morning = _clamp(rhythm.first_hour, 8.0, 11.0)
        evening = _clamp(rhythm.last_hour if rhythm.last_hour is not None else 20.5, 18.0, 21.5)
        hours = [morning, _clamp((morning + evening) / 2, 12.0, 17.0), evening]
    else:
        hours = list(DEFAULT_ANCHORS)
    start = datetime.combine(day, time.min, zone)
    anchors = [start + timedelta(hours=hour) for hour in hours]
    for index in range(1, 3):  # 严格递增，通知不会挤在同一分钟
        anchors[index] = max(anchors[index], anchors[index - 1] + timedelta(minutes=45))
    return anchors


def _due_tasks(conn, user, zone, day) -> tuple[list[dict], list[dict], list[dict]]:
    """今天到期、已逾期、未来 `LEAD_DAYS` 天内到期——三组待办一次查完。"""
    day_start = datetime.combine(day, time.min, zone).astimezone(UTC)
    due = planning.list_tasks(
        conn,
        user,
        10,
        0,
        due_from=day_start,
        due_to=day_start + timedelta(days=1),
        status="pending",
    )
    overdue = planning.list_tasks(conn, user, 10, 0, due_to=day_start, status="pending")
    soon = planning.list_tasks(
        conn,
        user,
        10,
        0,
        due_from=day_start + timedelta(days=1),
        due_to=day_start + timedelta(days=LEAD_DAYS + 1),
        status="pending",
    )
    return due, overdue, soon


def _days_left(due_at, zone, day) -> int:
    return (due_at.astimezone(zone).date() - day).days


def _deadline_notices(due, overdue, soon, zone, day) -> list[InitiativeNotice]:
    """今天能处理的优先，再提醒逾期和临近事项，避免旧欠账挤掉今天。"""
    notices: list[InitiativeNotice] = []
    for task in due[:2]:
        title = _shorten(str(task["title"]), 24)
        notices.append(
            InitiativeNotice(
                kind="deadline", text=f"「{title}」今天到期，可以先确认进展或安排下一步。"
            )
        )
    for task in overdue[:2]:
        title = _shorten(str(task["title"]), 24)
        days = abs(_days_left(task["due_at"], zone, day)) or 1
        notices.append(
            InitiativeNotice(
                kind="deadline", text=f"「{title}」已过截止 {days} 天，先挪个时间也好。"
            )
        )
    for task in soon[: max(0, 3 - len(notices))]:
        title = _shorten(str(task["title"]), 24)
        days = max(1, _days_left(task["due_at"], zone, day))
        notices.append(
            InitiativeNotice(kind="deadline", text=f"「{title}」{days} 天后到期，提前留点时间。")
        )
    return notices[:3]


def _caring_notice(now, today) -> InitiativeNotice | None:
    """关心只说看得见的钟点与记录事实：不评价人，也不猜身体状态。"""
    if now.hour >= LATE_NIGHT[0] or now.hour < LATE_NIGHT[1]:
        return InitiativeNotice(
            kind="caring", text="夜已经很深了，今天没做完的先放着，剩下的明早再说。"
        )
    if today.day_total:
        return None
    idle = 0
    for point in sorted(today.days, key=lambda item: item.date, reverse=True):
        if point.date == now.date():
            continue
        if point.health + point.planning + point.other:
            break
        idle += 1
    # 只在"平时会记、这几天断了"时说一句；一直没用过就不催。
    if 2 <= idle <= 5:
        return InitiativeNotice(
            kind="caring", text=f"已经有 {idle} 天没留下记录了，说一句今天最在意的事也行。"
        )
    return None


def _notices(conn, user, me, now, today) -> list[InitiativeNotice]:
    zone = ZoneInfo(me.timezone)
    day = now.date()
    notices: list[InitiativeNotice] = []
    if me.preferences.agent_planning_access:
        due, overdue, soon = _due_tasks(conn, user, zone, day)
        notices += _deadline_notices(due, overdue, soon, zone, day)
    caring = _caring_notice(now, today)
    if caring:
        notices.append(caring)
    return notices


def _morning(me, zone, day, due, overdue) -> dict:
    if not me.preferences.agent_planning_access:
        return _text_question(
            "day_intent", "今天想让哪件事有点进展？", "这句只留在这里，不会替你新建待办。"
        )
    picked = (due + overdue)[:3]
    if not picked:
        return _text_question(
            "day_intent", "今天想让哪件事有点进展？", "今天没有到期任务，也不用硬找一件事。"
        )
    return {
        "kind": "task_intent",
        "prompt": "choice",
        "question": "今天先推进哪一件？",
        "options": [_shorten(str(task["title"]), 40) for task in picked],
        "note": f"今天到期 {len(due)} 件"
        + (f"，另有 {len(overdue)} 件到期后还没处理" if overdue else ""),
        "tasks": [
            {
                "id": str(task["id"]),
                "title": _shorten(str(task["title"]), 60),
                "due_at": task["due_at"].astimezone(zone).isoformat() if task["due_at"] else None,
            }
            for task in picked
        ],
    }


def _midday(me) -> dict:
    if me.preferences.health_nudge:
        return {
            "kind": "energy",
            "prompt": "rating",
            "question": "现在精力怎么样？1 到 5 分。",
            "options": [],
            "note": "按你自报的分数记一笔，不诊断、不和人比较。",
            "tasks": [],
        }
    return {
        "kind": "progress",
        "prompt": "choice",
        "question": "上午说的那件事，现在到哪一步了？",
        "options": PROGRESS_OPTIONS,
        "note": "没有进展也算一句实话。",
        "tasks": [],
    }


def _keep_options(today, allowed: bool) -> list[str]:
    """晚上"最想留下的一件"优先用今天真做过的事当选项；没授权或没事件就退回通用说法。"""
    if not allowed:
        return []
    events = [event for event in today.timeline if event.source_module == "planning"]
    picked = [event for event in events if event.status == "completed"] or events
    titles: list[str] = []
    for event in picked:
        title = _shorten(str(event.title), 40)
        if title and title not in titles:
            titles.append(title)
    return titles[:3]


def _evening(me, day_total: int, keeps: list[str]) -> dict:
    reported = (
        "会按你选的那句记一条身心自报。"
        if me.preferences.health_nudge
        else "只留在这里，不写进健康记录。"
    )
    if keeps:
        return {
            "kind": "evening_note",
            "prompt": "choice",
            "question": "今天最想留下的一件是什么？",
            "options": keeps,
            "note": f"选项来自今天的事件。{reported}",
            "tasks": [],
        }
    return {
        "kind": "evening_note" if day_total else "gap_note",
        "prompt": "choice",
        "question": "今天最想留下的一句是什么？",
        "options": EVENING_OPTIONS,
        "note": (
            f"今天没有可点的事，选一句就好。{reported}"
            if day_total
            else f"今天还没有留下记录，选一句也行。{reported}"
        ),
        "tasks": [],
    }


def _text_question(kind: str, question: str, note: str) -> dict:
    return {
        "kind": kind,
        "prompt": "text",
        "question": question,
        "options": [],
        "note": note,
        "tasks": [],
    }


def plan_day(conn, user, me, day: date) -> None:
    """为一个自然日幂等生成至多三条问询；被忽略满额的槽位不生成。"""
    zone = ZoneInfo(me.timezone)
    rhythm = journal.record_rhythm(conn, user, me.timezone)
    anchors = habit_anchors(rhythm, me.timezone, day)
    quiet = repo.quiet_slots(conn, user, datetime.now(UTC) - timedelta(days=QUIET_DAYS), SLOTS)
    due, overdue, _soon = (
        _due_tasks(conn, user, zone, day) if me.preferences.agent_planning_access else ([], [], [])
    )
    today = journal.overview(
        conn, user, day, me.timezone, include_health=me.preferences.health_visible
    )
    content = (
        _morning(me, zone, day, due, overdue),
        _midday(me),
        _evening(me, today.day_total, _keep_options(today, me.preferences.agent_planning_access)),
    )
    rows = []
    for slot, item in zip(SLOTS, content, strict=True):
        if slot in quiet:
            continue
        rows.append(
            {
                "local_date": day,
                "slot": slot,
                "kind": item["kind"],
                "question": item["question"],
                "prompt": item["prompt"],
                "options": item["options"],
                "evidence": {
                    "note": item["note"],
                    "tasks": item["tasks"],
                    "basis": "history" if rhythm.usable else "default",
                    "anchor_hours": [
                        round(anchor.hour + anchor.minute / 60, 2) for anchor in anchors
                    ],
                },
                "planned_at": anchors[slot - 1].astimezone(UTC),
            }
        )
    repo.ensure(conn, user, rows)


def scheduled_inquiries(conn, user) -> None:
    """worker 入口：先把当天的问询准备好，客户端才可能在到点前收到通知。"""
    me = identity.profile(conn, user)
    if not me.preferences.proactive or not me.preferences.proactive_questions:
        return
    day = datetime.now(ZoneInfo(me.timezone)).date()
    if not repo.exists_today(conn, user, day):
        plan_day(conn, user, me, day)
    delegation_plan.plan_delegation(conn, user, me, datetime.now(UTC))


def _view(row: dict, note: str | None = None) -> AgentInquiry:
    evidence = _dict(row["evidence"])
    return AgentInquiry(
        id=row["id"],
        slot=int(row["slot"]),
        kind=row["kind"],
        question=row["question"],
        prompt=row["prompt"],
        options=[str(option) for option in _list(row["options"])],
        planned_at=row["planned_at"],
        status=row["status"],
        answer=row["answer"],
        evidence_note=note if note is not None else str(evidence.get("note", "")),
    )


def _progress_note(rows: list[dict]) -> str | None:
    """下午的进展问法引用用户早上的原话，让追问有真实依据。"""
    morning = next((row for row in rows if row["slot"] == 1 and row["status"] == "answered"), None)
    said = ((morning or {}).get("answer") or {}).get("option") or (
        (morning or {}).get("answer") or {}
    ).get("text")
    return f"早上你说的是「{_shorten(str(said), 30)}」。" if said else None


def _row_view(row: dict, note: str | None) -> AgentInquiry:
    item = _view(row, note) if row["kind"] == "progress" and note else _view(row)
    if row["kind"] == "progress" and not note:
        item = item.model_copy(update={"question": "今天这会儿，事情推进得怎么样？"})
    return item


def initiative(conn, user: UUID) -> Initiative:
    me = identity.profile(conn, user)
    zone = ZoneInfo(me.timezone)
    now = datetime.now(zone)
    day = now.date()
    today = journal.overview(
        conn, user, day, me.timezone, include_health=me.preferences.health_visible
    )
    state = _state(me, now, today)
    # 建议与关心只跟着总开关：关了"每日三问"只是不问，主页该提醒的 ddl 仍然提醒。
    notices = _notices(conn, user, me, now, today) if me.preferences.proactive else []
    if not me.preferences.proactive or not me.preferences.proactive_questions:
        return Initiative(state=state, notices=notices, question=None, plan=[], upcoming=[])
    if not repo.exists_today(conn, user, day):
        plan_day(conn, user, me, day)
    delegation_plan.plan_delegation(conn, user, me, now.astimezone(UTC))
    repo.expire_stale(conn, user, day, datetime.now(UTC) - timedelta(hours=STALE_HOURS))
    rows = repo.fetch_day(conn, user, day)
    note = _progress_note(rows)
    plan = [_row_view(row, note) for row in rows]
    question = None
    if SILENT_START <= now.hour < SILENT_END:
        waiting = [row for row in rows if row["status"] == "pending" and row["planned_at"] <= now]
        # 委派建议不与每日三问抢位：只有当到点的日常问题都答完了，才轮到它出场。
        daily_waiting = [row for row in waiting if row["slot"] != delegation_plan.DELEGATION_SLOT]
        question = _row_view((daily_waiting or waiting)[-1], note) if waiting else None
    # 最后一个问题问过了，就按同一节奏把明天排出来，客户端才能提前挂通知。
    upcoming = []
    if rows and now >= max(row["planned_at"] for row in rows):
        tomorrow = day + timedelta(days=1)
        plan_day(conn, user, me, tomorrow)
        upcoming = [_view(row) for row in repo.fetch_day(conn, user, tomorrow)]
    return Initiative(state=state, notices=notices, question=question, plan=plan, upcoming=upcoming)


def _state(me, now, today) -> ProactiveState:
    """智能体主动交代的一句现状：只用真实聚合，没记录就直说没记录。

    到期与逾期不写在这句里，那是 `notices` 的活——同一件事实只说一遍。
    """
    zone = ZoneInfo(me.timezone)
    parts = []
    if today.day_total:
        parts.append(f"今天已经记下 {today.day_total} 笔")
        if today.day_completed:
            parts.append(f"完成 {today.day_completed} 件")
        if today.timeline:
            parts.append(f"最近一笔在 {today.timeline[0].occurred_at.astimezone(zone):%H:%M}")
    else:
        parts.append("到今天这个点还没有新的记录")
    return ProactiveState(
        text="，".join(parts) + f"。（截至 {now:%H:%M}）",
        as_of=now,
        timezone=me.timezone,
        has_records=bool(today.day_total),
    )


def _validate(row: dict, data: InquiryAnswer) -> dict:
    if row["prompt"] == "choice":
        if data.option not in {str(option) for option in _list(row["options"])}:
            raise HTTPException(422, "请从给出的选项里选一个")
        return {"option": data.option}
    if row["prompt"] == "rating":
        if data.rating is None:
            raise HTTPException(422, "请给一个 1 到 5 的分数")
        return {"rating": data.rating}
    if not data.text or not data.text.strip():
        raise HTTPException(422, "请写一句话，或者选先不用")
    return {"text": data.text.strip()[:500]}


def answer(conn, user: UUID, inquiry_id: UUID, data: InquiryAnswer) -> AgentInquiry:
    row = repo.get_locked(conn, user, inquiry_id)
    if row is None:
        raise HTTPException(404, "这个问题不存在")
    if row["status"] != "pending":
        return _view(row)  # 重复提交返回第一次的结果，不重复写业务记录
    saved = repo.resolve(conn, row, "answered", _validate(row, data))
    me = identity.profile(conn, user)
    answer_value = saved["answer"]
    if saved["kind"] == "energy" and me.preferences.health_nudge:
        health.create_checkin(
            conn, user, health.CheckinCreate(energy_rating=answer_value["rating"])
        )
    elif saved["kind"] in ("evening_note", "gap_note") and me.preferences.health_nudge:
        # 无论点是选项还是自己写的那句，都按原话进自报记录，不猜评分、不做诊断。
        said = answer_value.get("option") or answer_value.get("text")
        health.create_checkin(conn, user, health.CheckinCreate(mood_note=said))
    return _view(saved)


def dismiss(conn, user: UUID, inquiry_id: UUID) -> None:
    row = repo.get_locked(conn, user, inquiry_id)
    if row is None:
        raise HTTPException(404, "这个问题不存在")
    if row["status"] == "pending":
        repo.resolve(conn, row, "dismissed", None)
