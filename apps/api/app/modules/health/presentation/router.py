from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.health.application import service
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

router = APIRouter(prefix="/health", tags=["health"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]
Day = Annotated[str | None, Query(description="按用户时区过滤的日期，格式 YYYY-MM-DD")]


def _parse_day(day: str | None) -> date | None:
    if day is None:
        return None
    try:
        return date.fromisoformat(day)
    except ValueError as exc:
        raise HTTPException(422, "日期格式需为 YYYY-MM-DD") from exc


@router.post("/meals", response_model=Meal, status_code=201, operation_id="createMeal")
def create_meal(data: MealCreate, conn: DB, user: User):
    return service.create_meal(conn, user, data)


@router.get("/meals", response_model=list[Meal], operation_id="listMeals")
def list_meals(
    conn: DB,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    day: Day = None,
):
    return service.list_meals(conn, user, limit, offset, _parse_day(day))


@router.post(
    "/meals/analyze-image",
    response_model=MealImageSuggestion,
    status_code=201,
    operation_id="analyzeMealImage",
)
def analyze_meal_image(data: MealImageAnalyze, conn: DB, user: User):
    return service.analyze_meal(conn, user, data)


@router.post(
    "/meals/confirm-image",
    response_model=Meal,
    status_code=201,
    operation_id="confirmMealImage",
)
def confirm_meal_image(data: MealImageConfirm, conn: DB, user: User):
    return service.confirm_meal_image(conn, user, data)


@router.get("/daily", response_model=list[DailyActivity], operation_id="listDailyActivity")
def daily_activity(
    conn: DB,
    user: User,
    date_from: Annotated[date, Query()],
    date_to: Annotated[date, Query()],
):
    return service.daily_activity(conn, user, date_from, date_to)


@router.post("/exercises", response_model=Exercise, status_code=201, operation_id="createExercise")
def create_exercise(data: ExerciseCreate, conn: DB, user: User):
    return service.create_exercise(conn, user, data)


@router.get("/exercises", response_model=list[Exercise], operation_id="listExercises")
def list_exercises(
    conn: DB,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    day: Day = None,
):
    return service.list_exercises(conn, user, limit, offset, _parse_day(day))


@router.post("/checkins", response_model=Checkin, status_code=201, operation_id="createCheckin")
def create_checkin(data: CheckinCreate, conn: DB, user: User):
    return service.create_checkin(conn, user, data)


@router.get("/checkins", response_model=list[Checkin], operation_id="listCheckins")
def list_checkins(
    conn: DB,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    day: Day = None,
):
    return service.list_checkins(conn, user, limit, offset, _parse_day(day))
