"""Fact-grounded diary generation. Model adapter is wired by the composition root."""

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from app.modules.identity.public import profile
from app.modules.journal.infrastructure import repository as repo

_renderer = None


def configure_renderer(renderer):
    global _renderer
    _renderer = renderer


def _snapshot(conn, user, day, timezone, kind, include_health):
    from app.modules.journal.application.service import _build_report, date_bounds

    me = profile(conn, user)
    include_health = include_health and me.preferences.health_visible
    start, end, facts = _build_report(conn, user, day, timezone, kind, include_health)
    first, _ = date_bounds(start, timezone)
    _, last = date_bounds(end, timezone)
    scopes = []
    if me.preferences.agent_planning_access:
        scopes.append("planning")
    if include_health and me.preferences.agent_health_access:
        scopes += ["health", "carbon"]
    events = repo.events_for_day(conn, user, first, last, scopes, limit=201)
    selected = []
    budget = 16000
    for event in events[:200]:
        record = dict(event)
        record["title"] = record["title"][:300]
        cost = len(json.dumps(record, default=str))
        if cost > budget:
            break
        selected.append(record)
        budget -= cost
    model_facts = {
        "kind": kind,
        "period_start": str(start),
        "period_end": str(end),
        "timezone": timezone,
        "events": selected,
        "truncated": len(events) > len(selected),
        "data_scopes": scopes,
    }
    # Send only fields belonging to authorized domains; facts on-screen are separate.
    stats = repo.activity_stats(conn, user, first, last) if "planning" in scopes else {}
    if stats:
        model_facts["planning"] = {k: stats[k] for k in ("tasks_completed", "focus_minutes")}
    if "health" in scopes:
        model_facts["health"] = repo.health_digest(conn, user, first, last)
    revision = hashlib.sha256(
        json.dumps([facts, model_facts], sort_keys=True, default=str).encode()
    ).hexdigest()
    return start, end, facts, model_facts, revision


def save_reflection(conn, user, day, timezone, kind, include_health=True, refresh=False):
    start, end, facts, snapshot, revision = _snapshot(
        conn, user, day, timezone, kind, include_health
    )
    existing = repo.find_report(conn, user, kind, start, timezone)
    if existing and existing["content"].get("source_revision") == revision and not refresh:
        if existing["content"].get("method") == "model_diary_v1" or datetime.now(UTC) - existing[
            "generated_at"
        ] < timedelta(minutes=5):
            return existing
    lock_key = f"reflection:{user}:{kind}:{start}:{timezone}"
    locked = repo.lock_reflection(conn, lock_key)
    conn.commit()
    if not locked:
        raise HTTPException(409, "这份回顾正在生成，请稍后刷新")
    try:
        generated = {
            "method": "facts_only",
            "generation_note": "尚未授权模型读取这段生活记录，当前展示事实小结",
        }
        if snapshot["events"] and _renderer:
            try:
                generated = _renderer(snapshot)
            except Exception:
                logging.warning("diary model generation unavailable")
                generated = {
                    "method": "facts_only",
                    "generation_note": "模型暂时不可用，事实小结已保留，可重试生成日记",
                }
        elif not snapshot["events"] and snapshot["data_scopes"]:
            generated = {
                "method": "facts_only",
                "generation_note": "这段时间没有足够的已授权记录，不编造经历",
            }
        # Read again after the external call. Do not publish a stale/private snapshot.
        _, _, _, current, current_revision = _snapshot(
            conn, user, day, timezone, kind, include_health
        )
        if current_revision != revision:
            raise HTTPException(409, "记录或授权有更新，请重新生成回顾")
        content = {
            **facts,
            **generated,
            "source_revision": revision,
            "data_scopes": current["data_scopes"],
            "truncated": snapshot["truncated"],
        }
        result = repo.save_report(conn, user, start, end, kind, timezone, content)
        conn.commit()
        return result
    finally:
        repo.unlock_reflection(conn, lock_key)
        conn.commit()


def visible_reports(conn, user, reports):
    me = profile(conn, user)
    allowed = set()
    if me.preferences.agent_health_access and me.preferences.health_visible:
        allowed.update(["health", "carbon"])
    if me.preferences.agent_planning_access:
        allowed.add("planning")
    output = []
    for row in reports:
        item = dict(row)
        content = dict(item["content"])
        if not me.preferences.health_visible and (
            "health" in content.get("data_scopes", []) or "data_scopes" not in content
        ):
            # Old mixed summaries can contain sensitive health text, so redact the
            # complete legacy content until regenerated under current visibility.
            content = {"summary": "数据展示范围已更新，可重新生成回顾", "method": "facts_only"}
        elif (
            content.get("method") == "model_diary_v1"
            and not set(content.get("data_scopes", [])) <= allowed
        ):
            content = {"summary": "模型读取授权已变化，可重新生成回顾", "method": "facts_only"}
        item["content"] = content
        output.append(item)
    return output
