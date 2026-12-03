import random
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.core.config import settings
from app.modules.health import public as health
from app.modules.identity import public as identity
from app.modules.integrations.infrastructure import repository as repo


def require_demo():
    if not settings.demo_mode:
        raise HTTPException(403, "当前服务未启用演示数据功能")


def status(conn, user):
    return repo.connection_status(conn, user) or {
        "provider": "oppo_demo",
        "status": "disconnected",
        "data_origin": "simulated",
        "paused": False,
        "last_synced_at": None,
    }


def sync_demo(conn, user):
    require_demo()
    identity.lock_consents(conn, user)
    if not identity.consent_map(conn, user).get("portrait:external"):
        raise HTTPException(403, "请先授权外部演示数据")
    if status(conn, user)["paused"]:
        raise HTTPException(409, "同步已暂停，请先恢复")
    day = datetime.now(ZoneInfo(identity.profile(conn, user).timezone)).date()
    rng = random.Random(f"oppo:{user}:{day}")
    health.import_device_record(
        conn,
        user,
        {
            "external_id": f"daily:{day}",
            "day": day,
            "steps": rng.randint(2000, 14000),
            "sleep_hours": round(rng.uniform(5.5, 9), 1),
            "exercise_minutes": rng.choice([0, 15, 25, 30, 45]),
        },
    )
    return repo.save_connection(conn, user, synced=True)


def pause(conn, user, paused):
    require_demo()
    return repo.save_connection(conn, user, paused)


def clear(conn, user):
    identity.lock_consents(conn, user)
    health.clear_device_records(conn, user)
    return repo.save_connection(conn, user, True)


def create_signal(conn, user, kind):
    require_demo()
    content = (
        "我想每天晚上留 25 分钟复习英语，也想周末阅读。"
        if kind == "voice"
        else "演示场景：公园。用户主动分享的粗粒度位置样例。"
    )
    return repo.insert_signal(conn, user, kind, content)


def context_signals(conn, user, refs, shared=False):
    signals = []
    for ref in refs:
        signal = repo.get_signal(conn, user, ref.id)
        if signal is None or signal["kind"] != ref.kind:
            raise HTTPException(404, "外部记录不存在")
        signals.append(signal)
        if shared:
            repo.share_signal(conn, user, ref.id)
    return signals


def portrait_signals(conn, user):
    return repo.list_signals(conn, user)
