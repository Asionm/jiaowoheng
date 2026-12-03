import hashlib
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException

from app.modules.agent.domain.personalization import PortraitFact
from app.modules.agent.domain.topics import TOPICS, match_topics
from app.modules.agent.infrastructure import personalization as repo
from app.modules.health import public as health
from app.modules.identity import public as identity
from app.modules.integrations import public as integrations
from app.modules.planning import public as planning


def visible_facts(conn, user):
    grants = identity.consent_map(conn, user)
    return [
        row
        for row in repo.facts(conn, user)
        if not row["suppressed"]
        and (row["manual"] or grants.get(row["source_scope"], False))
        and (
            row["manual"]
            or row["feature_key"] != "model_memory"
            or row["source_message_id"] is not None
        )
    ]


def portrait(conn, user):
    return [PortraitFact.model_validate(row) for row in visible_facts(conn, user)]


def feature_vector(conn, user, public_only=False):
    vector = defaultdict(float)
    for row in visible_facts(conn, user):
        if row["category"] not in ("interest", "goal") or row["feature_key"] not in TOPICS:
            continue
        if public_only and row["source_scope"] not in (None, "portrait:chat", "portrait:planning"):
            continue
        vector[row["feature_key"]] += row["weight"]
    return dict(vector)


def rebuild_portrait(conn, user, force=True):
    identity.lock_consents(conn, user)
    grants = identity.consent_map(conn, user)
    repo.prune_revoked(conn, user, [scope for scope, enabled in grants.items() if enabled])
    signals = []
    if grants["portrait:chat"]:
        signals.extend(
            ("portrait:chat", str(row["id"]), row["content"], row["created_at"])
            for row in repo.source_messages(conn, user)
        )
    if grants["portrait:planning"]:
        for group in planning.list_structures(conn, user):
            for task in group["tasks"]:
                signals.append(
                    ("portrait:planning", str(task["id"]), task["title"], task["created_at"])
                )
    if grants["portrait:external"]:
        signals.extend(
            ("portrait:external", str(row["id"]), row["content"], row["created_at"])
            for row in integrations.portrait_signals(conn, user)
        )
    health_rows = []
    if grants["portrait:health"]:
        health_rows = [
            health.device_records(conn, user),
            [r.model_dump(mode="json") for r in health.list_checkins(conn, user, 30, 0)],
        ]
    fingerprint = hashlib.sha256(
        json.dumps(
            [signals, grants, health_rows, datetime.now(UTC).date().isoformat()],
            default=str,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    if not force and repo.refresh_matches(conn, user, "portrait", fingerprint):
        return portrait(conn, user)
    evidence = defaultdict(list)
    weights = defaultdict(float)
    now = datetime.now(UTC)
    for scope, source_id, text, occurred_at in signals:
        age = max(0, (now - occurred_at).total_seconds() / 86400)
        for topic in match_topics(text):
            key = (scope, topic)
            weights[key] += 0.5 ** (age / 14)
            evidence[key].append(
                {
                    "source_id": source_id,
                    "scope": scope,
                    "text": text[:120],
                    "occurred_at": occurred_at.isoformat(),
                }
            )
    live_keys = []
    for (scope, topic), weight in weights.items():
        key = f"portrait:interest:{scope}:{topic}"
        live_keys.append(key)
        repo.save_fact(
            conn,
            user,
            key,
            "interest",
            TOPICS[topic][0],
            topic,
            scope,
            evidence[(scope, topic)][:5],
            weight,
        )
    for scope, source_id, text, occurred_at in sorted(signals, key=lambda signal: signal[3]):
        if scope not in ("portrait:chat", "portrait:external"):
            continue
        topics = match_topics(text)
        if topics and any(word in text for word in ("我想", "想", "目标", "希望")):
            topic = topics[0]
            key = f"portrait:goal:{topic}"
            live_keys.append(key)
            repo.save_fact(
                conn,
                user,
                key,
                "goal",
                TOPICS[topic][1],
                topic,
                scope,
                [{"source_id": source_id, "scope": scope, "text": text[:120]}],
            )
        duration = re.search(r"(\d{1,3})\s*分钟", text)
        if duration and 5 <= int(duration.group(1)) <= 240:
            key = "portrait:time:availability"
            live_keys.append(key)
            repo.save_fact(
                conn,
                user,
                key,
                "time",
                f"单次可用 {duration.group(1)} 分钟",
                "availability",
                scope,
                [{"source_id": source_id, "scope": scope, "text": text[:120]}],
                attributes={
                    "minutes": int(duration.group(1)),
                    "time_period": next(
                        (
                            key
                            for key, words in (
                                ("morning", ("早上", "早晨", "上午")),
                                ("afternoon", ("下午", "午后")),
                                ("evening", ("晚上", "晚间", "睡前")),
                            )
                            if any(word in text for word in words)
                        ),
                        "flexible",
                    ),
                },
            )
    if grants["portrait:health"]:
        records = health.device_records(conn, user)
        if records:
            record = records[0]
            key = "portrait:observation:device"
            live_keys.append(key)
            repo.save_fact(
                conn,
                user,
                key,
                "observation",
                f"最近设备记录睡眠 {record['sleep_hours']} 小时",
                "device_sleep",
                "portrait:health",
                [
                    {
                        "source_id": str(record["id"]),
                        "scope": "portrait:health",
                        "text": f"{record['day']} · {record['data_origin']}",
                    }
                ],
            )
        checkins = health.list_checkins(conn, user, 30, 0)
        if checkins:
            record = checkins[0].model_dump()
            key = "portrait:observation:self_report"
            live_keys.append(key)
            repo.save_fact(
                conn,
                user,
                key,
                "observation",
                "最近一次身心自报记录",
                "self_report",
                "portrait:health",
                [
                    {
                        "source_id": str(record["id"]),
                        "scope": "portrait:health",
                        "text": (
                            f"睡眠 {record['sleep_hours']} 小时，压力 {record['stress_rating']}"
                        ),
                    }
                ],
            )
    repo.prune_facts(conn, user, live_keys)
    repo.save_refresh(conn, user, "portrait", fingerprint)
    return portrait(conn, user)


def add_fact(conn, user, data):
    feature = data.feature_key
    if feature == "custom":
        feature = next(iter(match_topics(data.content)), "custom")
    return PortraitFact.model_validate(
        repo.save_fact(
            conn,
            user,
            f"manual:{uuid4()}",
            data.category,
            data.content.strip(),
            feature,
            None,
            [{"text": "本人填写"}],
            data.priority * 3,
            {"minutes": data.minutes, "priority": data.priority, "time_period": data.time_period},
            True,
        )
    )


def update_fact(conn, user, fact_id, data):
    if data.feature_key == "custom":
        data = data.model_copy(
            update={"feature_key": next(iter(match_topics(data.content)), "custom")}
        )
    row = repo.change_fact(conn, user, fact_id, data)
    if row is None:
        raise HTTPException(404, "画像条目不存在")
    return PortraitFact.model_validate(row)


def delete_fact(conn, user, fact_id):
    if repo.suppress_fact(conn, user, fact_id) is None:
        raise HTTPException(404, "画像条目不存在")
