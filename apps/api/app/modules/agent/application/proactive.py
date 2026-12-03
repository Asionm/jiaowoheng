from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.agent.application import recommendations
from app.modules.agent.infrastructure import actions as repo
from app.modules.identity import public as identity
from app.modules.journal import public as journal
from app.modules.planning import public as planning


def briefing(conn, user):
    me = identity.profile(conn, user)
    now = datetime.now(ZoneInfo(me.timezone))
    if not me.preferences.proactive or not 8 <= now.hour < 22:
        return None
    due = planning.list_suggestions(conn, user) if me.preferences.agent_planning_access else []
    candidate = None
    if due:
        item = due[0]
        candidate = {
            "id": str(item.id),
            "kind": "task",
            "title": "给这件事留一点安排",
            "body": f"「{item.task.title}」"
            + (
                "今天到期。"
                if item.kind == "due_today"
                else "还没标记完成，可以重新安排或拆小一步。"
            ),
            "page": "planning",
        }
    else:
        for report in journal.list_reports(conn, user, None, 5):
            if datetime.now(UTC) - report["generated_at"] > timedelta(hours=48):
                continue
            if report["content"].get("method") == "model_diary_v1":
                candidate = {
                    "id": str(report["id"]),
                    "kind": "report",
                    "title": report["content"].get("headline", "回顾已准备好"),
                    "body": report["content"]["diary"][:90],
                    "page": "journal",
                    "day": str(report["period_end"]),
                    "report_type": report["report_type"],
                }
                break
    if candidate is None and identity.consent_map(conn, user)["recommendations:personalize"]:
        items = recommendations.recommendations(conn, user)
        if items:
            item = items[0]
            candidate = {
                "id": str(item.id),
                "kind": "recommendation",
                "title": item.title,
                "body": item.reason,
                "page": "planning",
                "template_id": str(item.id),
            }
    if candidate is None:
        return None
    key = f"briefing:{candidate['kind']}:{candidate['id']}"
    previous, stats = repo.briefing_state(
        conn, user, key, now.replace(hour=0, minute=0, second=0, microsecond=0)
    )
    if previous:
        return (
            candidate
            if previous["status"] == "pending" and previous["expires_at"] > datetime.now(UTC)
            else None
        )
    if (
        stats["count"] >= 3
        or stats["latest"]
        and datetime.now(UTC) - stats["latest"] < timedelta(hours=2)
    ):
        return None
    repo.show_briefing(conn, user, key, candidate)
    return candidate


def dismiss_briefing(conn, user, kind, item_id):
    if kind == "recommendation":
        recommendations.feedback(conn, user, item_id, "dismissed")
    if kind == "task":
        planning.dismiss_suggestion(conn, user, item_id)
    repo.dismiss_briefing(conn, user, f"briefing:{kind}:{item_id}")


def scheduled_reflections(conn, user):
    me = identity.profile(conn, user)
    now = datetime.now(ZoneInfo(me.timezone))
    if now.hour < 7:
        return
    if me.preferences.daily_summary:
        journal.generate_report(
            conn,
            user,
            now.date() - timedelta(days=1),
            me.timezone,
            "daily",
            me.preferences.health_visible,
        )
    if me.preferences.weekly_summary:
        last_sunday = now.date() - timedelta(days=now.weekday() + 1)
        journal.generate_report(
            conn, user, last_sunday, me.timezone, "natural_week", me.preferences.health_visible
        )
