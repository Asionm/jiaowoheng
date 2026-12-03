from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.modules.journal.domain.models import HealthDigest, Overview, RecordRhythm, WeekOverview
from app.modules.journal.infrastructure import repository as repo

WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _health_sentence(digest: HealthDigest) -> str:
    """把真实健康记录写成一句话；没有记录时不编造。"""
    parts = []
    if digest.exercise_minutes:
        times = f"{digest.exercises} 次、" if digest.exercises > 1 else ""
        parts.append(f"{times}运动 {digest.exercise_minutes} 分钟")
    if digest.meals:
        parts.append(
            f"饮食 {digest.meals} 顿"
            + (f"（估算约 {digest.energy_kcal} 千卡）" if digest.energy_kcal else "")
        )
    if digest.checkins:
        parts.append(f"身心打卡 {digest.checkins} 次")
        if digest.sleep_hours is not None:
            parts.append(f"自报平均睡眠 {digest.sleep_hours:g} 小时")
    for source in digest.device_sources:
        label = "OPPO 模拟设备" if source.provider == "oppo_demo" else source.provider
        device = (
            f"{label}记录 {source.days} 天、{source.steps} 步、运动 {source.exercise_minutes} 分钟"
        )
        if source.sleep_hours is not None:
            device += f"、平均睡眠 {source.sleep_hours:g} 小时"
        parts.append(device)
    return "，".join(parts) + "。" if parts else ""


def date_bounds(day: date, timezone: str):
    zone = ZoneInfo(timezone)
    return (
        datetime.combine(day, time.min, zone),
        datetime.combine(day + timedelta(days=1), time.min, zone),
    )


def record_rhythm(conn, user, timezone, window_days=28) -> RecordRhythm:
    """用户自己的记录节奏：过去若干个完整自然日里，一天首次/末次记录时刻的中位数。

    今天不参与，避免"只记了上午"把末次时刻拉早。
    """
    today = datetime.now(ZoneInfo(timezone)).date()
    start, _ = date_bounds(today - timedelta(days=window_days), timezone)
    end, _ = date_bounds(today, timezone)
    row = repo.record_rhythm(conn, user, timezone, start, end)
    return RecordRhythm(
        window_days=window_days,
        days_observed=int(row["days"]),
        first_hour=None if row["first_hour"] is None else round(float(row["first_hour"]), 2),
        last_hour=None if row["last_hour"] is None else round(float(row["last_hour"]), 2),
        span_hours=None if row["span_hours"] is None else round(float(row["span_hours"]), 2),
    )


def overview(conn, user, day, timezone, include_health=True, include_planning=True) -> Overview:
    modules = ["agent"]
    if include_health:
        modules += ["health", "carbon", "integrations"]
    if include_planning:
        modules += ["planning"]
    start_day = day - timedelta(days=6)
    start, _ = date_bounds(start_day, timezone)
    day_start, end = date_bounds(day, timezone)
    rows = repo.event_totals(conn, user, start, end, timezone, modules)
    by_day = {row["date"]: row for row in rows}
    health_days = (
        {
            row["date"]: row
            for row in repo.health_by_day(conn, user, start_day, day, start, end, timezone)
        }
        if include_health
        else {}
    )
    days = []
    for index in range(7):
        current = start_day + timedelta(days=index)
        row = by_day.get(current, {})
        health = health_days.get(current, {})
        days.append(
            {
                "date": current,
                **{k: row.get(k, 0) for k in ("health", "planning", "other")},
                "exercise_minutes": health.get("exercise_minutes", 0),
                "energy_kcal": health.get("energy_kcal", 0),
                "sleep_hours": health.get("sleep_hours"),
            }
        )
    total_health = sum(d["health"] for d in days)
    total_plan = sum(d["planning"] for d in days)
    total = sum(d["health"] + d["planning"] + d["other"] for d in days)
    summary = (
        f"近七天共留下 {total} 条生活事件：健康 {total_health} 条，计划 {total_plan} 条。"
        "计划记录表示安排，完成情况以完成事件为准。"
        if total
        else "这七天还没有生活记录。新建待办后，这里会留下第一条计划；健康记录将在接入后汇总。"
    )
    day_row = by_day.get(day, {})
    day_health = day_row.get("health", 0)
    day_plan = day_row.get("planning", 0)
    day_other = day_row.get("other", 0)
    day_total = day_health + day_plan + day_other
    day_completed = day_row.get("completed", 0)
    digest = (
        HealthDigest(**repo.health_digest(conn, user, day_start, end))
        if include_health
        else HealthDigest()
    )
    health_note = _health_sentence(digest)
    day_summary = (
        f"当天留下 {day_total} 条生活事件：健康 {day_health} 条，"
        f"计划 {day_plan} 条，完成 {day_completed} 条。"
        if day_total
        else "这一天还没有生活记录。健康或计划中的记录会自动出现在这里。"
    )
    if health_note:
        day_summary += f"其中健康记录：{health_note}"
    return Overview(
        date=day,
        timezone=timezone,
        days=days,
        total=total,
        health=total_health,
        planning=total_plan,
        completed=sum(r["completed"] for r in rows),
        day_total=day_total,
        day_health=day_health,
        day_planning=day_plan,
        day_completed=day_completed,
        health_digest=digest,
        timeline=repo.events_for_day(conn, user, day_start, end, modules),
        summary=summary,
        day_summary=day_summary,
    )


def week_overview(
    conn, user, day: date, timezone: str, include_health: bool = True
) -> WeekOverview:
    """自然周（周一至周日）回顾：统计、亮点与逐日分布，规则聚合无模型调用。"""
    week_start = day - timedelta(days=day.weekday())
    week_end = week_start + timedelta(days=6)
    start, _ = date_bounds(week_start, timezone)
    _, end = date_bounds(week_end, timezone)
    modules = ["agent", "planning"]
    if include_health:
        modules += ["health", "carbon", "integrations"]
    rows = repo.event_totals(conn, user, start, end, timezone, modules)
    by_day = {row["date"]: row for row in rows}
    health_days = (
        {
            row["date"]: row
            for row in repo.health_by_day(conn, user, week_start, week_end, start, end, timezone)
        }
        if include_health
        else {}
    )
    days = []
    for index in range(7):
        current = week_start + timedelta(days=index)
        row = by_day.get(current, {})
        health = health_days.get(current, {})
        days.append(
            {
                "date": current,
                **{k: row.get(k, 0) for k in ("health", "planning", "other")},
                "exercise_minutes": health.get("exercise_minutes", 0),
                "energy_kcal": health.get("energy_kcal", 0),
                "sleep_hours": health.get("sleep_hours"),
            }
        )
    total_health = sum(d["health"] for d in days)
    total_plan = sum(d["planning"] for d in days)
    total_other = sum(d["other"] for d in days)
    total = total_health + total_plan + total_other
    completed = sum(r["completed"] for r in rows)
    stats = repo.activity_stats(conn, user, start, end)
    active_days = sum(1 for d in days if d["health"] + d["planning"] + d["other"])
    top = max(days, key=lambda d: d["health"] + d["planning"] + d["other"])
    top_count = top["health"] + top["planning"] + top["other"]
    top_day = (
        f"{top['date'].month}/{top['date'].day}（{WEEKDAY_LABELS[top['date'].weekday()]}，"
        f"{top_count} 条）"
        if top_count
        else ""
    )
    digest = (
        HealthDigest(**repo.health_digest(conn, user, start, end))
        if include_health
        else HealthDigest()
    )
    summary = _week_summary(
        total, total_health, total_plan, completed, stats, active_days, top_day, digest
    )
    return WeekOverview(
        week_start=week_start,
        week_end=week_end,
        timezone=timezone,
        days=days,
        total=total,
        health=total_health,
        planning=total_plan,
        other=total_other,
        completed=completed,
        tasks_completed=stats["tasks_completed"],
        focus_minutes=stats["focus_minutes"],
        active_days=active_days,
        top_day=top_day,
        health_digest=digest,
        timeline=repo.events_for_day(conn, user, start, end, modules, limit=100),
        summary=summary,
    )


def _week_summary(
    total: int,
    health: int,
    plan: int,
    completed: int,
    stats: dict,
    active_days: int,
    top_day: str,
    digest: HealthDigest,
) -> str:
    if not total:
        return "这一周还没有留下生活记录。在健康或计划里记录后，这里会按天串起来。"
    sentence = f"本周共 {total} 条生活记录，健康 {health} 条、计划 {plan} 条"
    if completed:
        sentence += f"，完成 {completed} 项"
    if stats["focus_minutes"]:
        sentence += f"，专注 {stats['focus_minutes']} 分钟"
    sentence += "。"
    if active_days < 7:
        sentence += f"有记录的天数 {active_days}/7。"
    if top_day:
        sentence += f"最活跃的一天是 {top_day}。"
    health_note = _health_sentence(digest)
    if health_note:
        sentence += f"健康方面：{health_note}"
    return sentence


def _build_report(conn, user, day, timezone, kind, include_health=True):
    data = overview(conn, user, day, timezone, include_health)
    if kind == "daily":
        points = [data.days[-1]]
        start = day
        summary = (
            f"当天留下 {sum([points[0].health, points[0].planning, points[0].other])} 条生活事件。"
        )
        health_note = _health_sentence(data.health_digest)
        if health_note:
            summary += f"其中健康记录：{health_note}"
        facts = {"health": data.health_digest.model_dump()}
    elif kind == "natural_week":
        week = week_overview(conn, user, day, timezone, include_health)
        points = week.days
        start = week.week_start
        summary = week.summary
        return (
            start,
            week.week_end,
            {
                "summary": summary,
                "days": [p.model_dump(mode="json") for p in points],
                "facts": {
                    "tasks_completed": week.tasks_completed,
                    "focus_minutes": week.focus_minutes,
                    "active_days": week.active_days,
                    "top_day": week.top_day,
                    "health": week.health_digest.model_dump(),
                },
                "source": "journal.life_events + planning.focus_sessions + health",
                "method": "rule_summary_v2",
                **_report_content(conn, user, kind, start, week.week_end, timezone, include_health),
            },
        )
    else:
        points = data.days
        start = day - timedelta(days=6)
        summary = data.summary
    content = {
        "summary": summary,
        "days": [p.model_dump(mode="json") for p in points],
        "source": "journal.life_events",
        "method": "rule_summary_v1",
    }
    if kind == "daily":
        content["facts"] = facts
        content["source"] = "journal.life_events + health"
    content.update(_report_content(conn, user, kind, start, day, timezone, include_health))
    return start, day, content


def generate_report(conn, user, day, timezone, kind, include_health=True, refresh=False):
    from app.modules.journal.application.reflections import save_reflection

    return save_reflection(conn, user, day, timezone, kind, include_health, refresh)


def list_reports(conn, user, kind, limit=20, day=None):
    from app.modules.journal.application.reflections import visible_reports

    return visible_reports(conn, user, repo.list_reports(conn, user, kind, limit, day))


# ---- 自动每日小结与自然周回顾（docs/09 §7/§8，docs/03 交付顺序第 2 项）----


def _headline(stats: dict, kind: str, digest: HealthDigest) -> str:
    """确定性一句概括：只陈述真实发生的事实；完全无记录不评价（docs/09 §7.3）。"""
    label = "这一周" if kind in ("weekly", "natural_week") else "这一天"
    parts = []
    if stats["tasks_completed"]:
        parts.append(f"完成了 {stats['tasks_completed']} 项待办")
    if stats["focus_minutes"]:
        parts.append(f"留下 {stats['focus_minutes']} 分钟专注记录")
    if digest.exercise_minutes:
        parts.append(f"运动 {digest.exercise_minutes} 分钟")
    if digest.meals:
        parts.append(f"记录 {digest.meals} 顿饮食")
    if stats["health_records"] and not digest.empty:
        parts.append(f"{stats['health_records']} 条健康记录")
    if stats["events"] > stats["health_records"]:
        parts.append(f"{stats['events']} 条生活记录")
    if not parts:
        return f"{label}还没有留下记录。"
    return f"{label}{'，'.join(parts[:2])}。"


def _report_content(
    conn, user, kind, start_day: date, end_day: date, timezone: str, include_health=True
) -> dict:
    """模型叙述与离线汇总共用的事实底稿。"""
    # 覆盖整个报告区间（含首尾两天），周报不能只统计最后一天。
    start, _ = date_bounds(start_day, timezone)
    _, end = date_bounds(end_day, timezone)
    stats = repo.activity_stats(conn, user, start, end)
    digest = (
        HealthDigest(**repo.health_digest(conn, user, start, end))
        if include_health
        else HealthDigest()
    )
    if not include_health:
        stats["events"] -= stats["health_records"]
        stats["health_records"] = 0
    facts = {**stats, "days": (end_day - start_day).days + 1, "health": digest.model_dump()}
    return {
        "headline": _headline(stats, kind, digest),
        "facts": facts,
        "source": "journal.life_events + planning.focus_sessions + health",
        "method": "rule_summary_v2",
        "timezone": timezone,
    }


def ensure_auto_reports(conn, user, timezone: str, daily_on: bool, weekly_on: bool) -> None:
    """惰性补齐自动报告（应用内，无推送；docs/09 §7.1 只在合适访问时生成）。

    - daily：昨天（完整 [00:00, 次日00:00)）。每次访问重算 = 晚到数据并入修订，
      generated_at 即最后更新时间；更早的历史日报定稿不再重算。
    - natural_week：上一个完整自然周（用户时区周一至周日）。rolling weekly
      （近七天回顾）口径不受影响，另行独立存储。
    """
    zone = ZoneInfo(timezone)
    today = datetime.now(zone).date()
    yesterday = today - timedelta(days=1)
    if daily_on:
        generate_report(conn, user, yesterday, timezone, "daily")
    last_monday = today - timedelta(days=today.weekday() + 7)
    last_sunday = last_monday + timedelta(days=6)
    if weekly_on:
        generate_report(conn, user, last_sunday, timezone, "natural_week")
