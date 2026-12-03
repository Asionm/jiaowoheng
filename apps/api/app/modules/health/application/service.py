import base64
import binascii
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from psycopg import Connection

from app.core.config import settings
from app.core.events import LifeEventInput
from app.modules.health.domain.models import (
    Checkin,
    CheckinCreate,
    DailyActivity,
    Exercise,
    ExerciseCreate,
    Meal,
    MealCreate,
    MealImageAnalyze,
    MealImageConfirm,
    MealImageSuggestion,
)
from app.modules.health.infrastructure import repository
from app.modules.health.infrastructure.vision import VisionUnavailable, analyze_meal_image
from app.modules.identity.public import profile
from app.modules.journal.public import append_event
from app.modules.media import public as media

TITLE_LIMIT = 200
DAILY_RANGE_DAYS = 62
_UNAVAILABLE_NOTE = (
    "多模态识图模型尚未接通或本次识别失败，照片已保存；"
    "你可以在下方手动填写这餐，或稍后重试拍照识别。"
)


def _recorded_event(user_id: UUID, entity_id, event_type: str, occurred_at, title: str):
    return LifeEventInput(
        user_id=user_id,
        source_module="health",
        source_entity_id=entity_id,
        event_type=event_type,
        occurred_at=occurred_at or datetime.now(UTC),
        status="recorded",
        title=title[:TITLE_LIMIT],
    )


def create_meal(conn: Connection, user_id: UUID, data: MealCreate) -> Meal:
    meal = repository.insert_meal(conn, user_id, data)
    title = "记录饮食：" + "、".join(meal["items"][:3])
    if len(meal["items"]) > 3:
        title += "等"
    append_event(
        conn,
        _recorded_event(user_id, meal["id"], "health.meal.recorded.v1", meal["occurred_at"], title),
    )
    return Meal.model_validate(meal)


def create_exercise(conn: Connection, user_id: UUID, data: ExerciseCreate) -> Exercise:
    exercise = repository.insert_exercise(conn, user_id, data)
    title = f"运动：{exercise['activity']} {exercise['duration_minutes']} 分钟"
    append_event(
        conn,
        _recorded_event(
            user_id,
            exercise["id"],
            "health.exercise.recorded.v1",
            exercise["occurred_at"],
            title,
        ),
    )
    return Exercise.model_validate(exercise)


def create_checkin(conn: Connection, user_id: UUID, data: CheckinCreate) -> Checkin:
    checkin = repository.insert_checkin(conn, user_id, data)
    parts = []
    if checkin.get("mood_note"):
        parts.append(f"心情：{checkin['mood_note']}")
    if checkin["sleep_hours"] is not None:
        parts.append(f"睡眠 {checkin['sleep_hours']:g} 小时")
    if checkin["stress_rating"] is not None:
        parts.append(f"压力 {checkin['stress_rating']}/5")
    if checkin["energy_rating"] is not None:
        parts.append(f"精力 {checkin['energy_rating']}/5")
    title = "、".join(parts)[:200] if parts else "身心打卡"
    append_event(
        conn,
        _recorded_event(
            user_id,
            checkin["id"],
            "health.checkin.recorded.v1",
            checkin["occurred_at"],
            title,
        ),
    )
    return Checkin.model_validate(checkin)


def list_meals(
    conn: Connection, user_id: UUID, limit: int, offset: int, day: str | None = None
) -> list[Meal]:
    timezone_name = profile(conn, user_id).timezone if day else "UTC"
    return [
        Meal.model_validate(row)
        for row in repository.list_meals(conn, user_id, limit, offset, day, timezone_name)
    ]


def list_exercises(
    conn: Connection, user_id: UUID, limit: int, offset: int, day: str | None = None
) -> list[Exercise]:
    timezone_name = profile(conn, user_id).timezone if day else "UTC"
    return [
        Exercise.model_validate(row)
        for row in repository.list_exercises(conn, user_id, limit, offset, day, timezone_name)
    ]


def list_checkins(
    conn: Connection, user_id: UUID, limit: int, offset: int, day: str | None = None
) -> list[Checkin]:
    timezone_name = profile(conn, user_id).timezone if day else "UTC"
    return [
        Checkin.model_validate(row)
        for row in repository.list_checkins(conn, user_id, limit, offset, day, timezone_name)
    ]


def daily_activity(
    conn: Connection, user_id: UUID, first_day: date, last_day: date
) -> list[DailyActivity]:
    """起止日期（含两端）内每天的记录数量，供健康日历打点。"""
    if last_day < first_day or (last_day - first_day).days + 1 > DAILY_RANGE_DAYS:
        raise HTTPException(422, "日期范围需在 62 天以内且终点不早于起点")
    timezone_name = profile(conn, user_id).timezone
    rows = repository.daily_counts(conn, user_id, timezone_name, first_day, last_day)
    return [DailyActivity.model_validate(row) for row in rows]


def analyze_meal(conn: Connection, user_id: UUID, data: MealImageAnalyze) -> MealImageSuggestion:
    """保存照片并调用多模态模型生成餐食候选；失败时如实降级，不编造。"""
    try:
        raw = base64.b64decode(data.data_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "图片数据不是有效的 base64") from exc
    try:
        image_id = media.save_image(conn, user_id, data.mime_type, raw)
    except media.InvalidImage as exc:
        raise HTTPException(422, str(exc)) from exc

    tier = None
    for candidate in (settings.multimodal_model, settings.strong_model, settings.standard_model):
        if candidate.enabled:
            tier = candidate
            break
    if tier is None:
        return MealImageSuggestion(image_id=image_id, status="unavailable", note=_UNAVAILABLE_NOTE)
    try:
        result = analyze_meal_image(tier, data.mime_type, data.data_base64)
    except VisionUnavailable:
        return MealImageSuggestion(image_id=image_id, status="unavailable", note=_UNAVAILABLE_NOTE)
    return MealImageSuggestion(
        image_id=image_id,
        status="ok",
        items=result["items"],
        energy_min_kcal=result["energy_min_kcal"],
        energy_max_kcal=result["energy_max_kcal"],
        model_version=result["model"],
        note=None,
    )


def confirm_meal_image(conn: Connection, user_id: UUID, data: MealImageConfirm) -> Meal:
    """用户确认候选后按 ai 来源落库，并写入时间线。"""
    if not media.asset_exists(conn, user_id, data.image_id):
        raise HTTPException(404, "图片不存在或不属于当前用户")
    create = MealCreate(
        items=data.items,
        energy_min_kcal=data.energy_min_kcal,
        energy_max_kcal=data.energy_max_kcal,
        occurred_at=data.occurred_at,
    )
    meal = repository.insert_meal_from_image(
        conn, user_id, create, data.image_id, data.model_version
    )
    title = "拍照识别饮食：" + "、".join(meal["items"][:3])
    if len(meal["items"]) > 3:
        title += "等"
    append_event(
        conn,
        _recorded_event(user_id, meal["id"], "health.meal.recorded.v1", meal["occurred_at"], title),
    )
    return Meal.model_validate(meal)
