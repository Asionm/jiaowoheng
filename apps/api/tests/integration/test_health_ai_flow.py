import base64
import os
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg.rows import dict_row

from tests.integration.test_common import DSN, sign_in  # noqa: F401

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"),
    reason="Set DATABASE_URL to a dedicated migrated test DB",
)

# 1x1 PNG 的最小合法字节，只用于通过 MIME 与大小校验。
_TINY_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
    "AAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture
def offline_llm():
    """识图测试期间把所有模型层置为未配置，验证诚实降级。"""
    from app.core.config import settings

    saved = (settings.llm_api_key, settings.llm_base_url, settings.llm_model)
    for field in ("llm_api_key", "llm_base_url", "llm_model"):
        object.__setattr__(settings, field, "")
    yield
    for field, value in zip(("llm_api_key", "llm_base_url", "llm_model"), saved):
        object.__setattr__(settings, field, value)


@pytest.fixture
def media_dir(tmp_path):
    """把媒体存储指到临时目录，避免测试污染仓库数据目录。"""
    from app.core.config import settings

    saved = settings.media_dir
    object.__setattr__(settings, "media_dir", str(tmp_path))
    yield tmp_path
    object.__setattr__(settings, "media_dir", saved)


def _local_today() -> str:
    return datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()


def test_meal_photo_degrades_honestly_and_confirms_as_ai(
    client,
    account,
    offline_llm,
    media_dir,  # noqa: F811
):
    sign_in(client, account[1])
    suggestion = client.post(
        "/api/v1/health/meals/analyze-image",
        json={"mime_type": "image/png", "data_base64": _TINY_PNG},
    )
    assert suggestion.status_code == 201, suggestion.text
    body = suggestion.json()
    assert body["status"] == "unavailable"
    assert body["items"] == []
    assert "尚未接通" in body["note"]
    image_id = body["image_id"]

    # 照片已作为就绪资产保存，且字节确实落盘。
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT status, size_bytes FROM media.assets WHERE id=%s AND user_id=%s",
            (image_id, account[0]),
        ).fetchone()
    assert row is not None and row["status"] == "ready" and row["size_bytes"] > 0
    assert list(media_dir.rglob("*.png"))

    confirmed = client.post(
        "/api/v1/health/meals/confirm-image",
        json={"image_id": image_id, "items": ["米饭", "青菜"]},
    )
    assert confirmed.status_code == 201, confirmed.text
    meal = confirmed.json()
    assert meal["source"] == "ai"
    assert meal["items"] == ["米饭", "青菜"]

    assert (
        client.post(
            "/api/v1/health/meals/confirm-image",
            json={"image_id": str(uuid4()), "items": ["米饭"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/health/meals/confirm-image",
            json={"image_id": image_id, "items": ["  "]},
        ).status_code
        == 422
    )

    listed = client.get("/api/v1/health/meals").json()
    assert any(m["id"] == meal["id"] and m["source"] == "ai" for m in listed)

    overview = client.get(f"/api/v1/journal/overview?day={_local_today()}").json()
    assert any("拍照识别饮食" in event["title"] for event in overview["timeline"])

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute("DELETE FROM health.meals WHERE user_id=%s", (account[0],))
        conn.execute("DELETE FROM media.assets WHERE user_id=%s", (account[0],))


def test_meal_day_filter_and_daily_counts(client, account):  # noqa: F811
    sign_in(client, account[1])
    today = _local_today()
    past_day = (datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=7)).isoformat()
    past = client.post(
        "/api/v1/health/meals",
        json={"items": ["一周前的饭"], "occurred_at": f"{past_day}T10:00:00+08:00"},
    )
    assert past.status_code == 201, past.text
    today_meal = client.post("/api/v1/health/meals", json={"items": ["今天的饭"]})
    assert today_meal.status_code == 201, today_meal.text
    client.post("/api/v1/health/exercises", json={"activity": "跑步", "duration_minutes": 30})
    client.post("/api/v1/health/checkins", json={"sleep_hours": 7})

    past_rows = client.get("/api/v1/health/meals", params={"day": past_day}).json()
    assert [m["items"] for m in past_rows] == [["一周前的饭"]]
    assert client.get("/api/v1/health/meals", params={"day": "2026-13-01"}).status_code == 422

    daily = client.get("/api/v1/health/daily", params={"date_from": past_day, "date_to": today})
    assert daily.status_code == 200, daily.text
    counts = {row["date"]: row for row in daily.json()}
    assert counts[past_day]["meals"] == 1
    assert counts[past_day]["exercises"] == 0
    today_row = counts[today]
    assert today_row["meals"] == 1 and today_row["exercises"] == 1 and today_row["checkins"] == 1

    too_wide = client.get(
        "/api/v1/health/daily",
        params={"date_from": "2026-01-01", "date_to": "2026-12-31"},
    )
    assert too_wide.status_code == 422

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute("DELETE FROM health.meals WHERE user_id=%s", (account[0],))
        conn.execute("DELETE FROM health.exercises WHERE user_id=%s", (account[0],))
        conn.execute("DELETE FROM health.checkins WHERE user_id=%s", (account[0],))


def test_invalid_image_payload_is_rejected(client, account, offline_llm, media_dir):  # noqa: F811
    sign_in(client, account[1])
    assert (
        client.post(
            "/api/v1/health/meals/analyze-image",
            json={"mime_type": "image/gif", "data_base64": _TINY_PNG},
        ).status_code
        == 422
    )
    accepted = client.post(
        "/api/v1/health/meals/analyze-image",
        json={
            "mime_type": "image/png",
            "data_base64": base64.b64encode(os.urandom(200)).decode(),
        },
    )
    # 存储层只校验类型与大小；内容是否为真图交给识图模型判断。
    assert accepted.status_code == 201
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute("DELETE FROM media.assets WHERE user_id=%s", (account[0],))
