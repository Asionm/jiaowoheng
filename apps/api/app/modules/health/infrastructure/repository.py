from datetime import UTC, datetime

import psycopg
from psycopg.types.json import Jsonb

from app.modules.health.domain.models import CheckinCreate, ExerciseCreate, MealCreate
from app.modules.health.infrastructure.devices import summarize_records


# Manual records may omit the moment; DB columns are NOT NULL without defaults.
def _moment(occurred_at):
    return occurred_at or datetime.now(UTC)


MEAL_COLUMNS = "id,occurred_at,items,energy_min_kcal,energy_max_kcal,source,created_at"
EXERCISE_COLUMNS = "id,occurred_at,activity,duration_minutes,source,created_at"
CHECKIN_COLUMNS = (
    "id,occurred_at,sleep_hours,stress_rating,energy_rating,mood_note,source,created_at"
)


def insert_meal(conn: psycopg.Connection, user_id, data: MealCreate) -> dict:
    return conn.execute(
        """INSERT INTO health.meals
        (user_id,occurred_at,items,energy_min_kcal,energy_max_kcal,source,confirmed_at)
        VALUES (%s,%s,%s,%s,%s,'manual',now())
        RETURNING id,occurred_at,items,energy_min_kcal,energy_max_kcal,source,created_at""",
        (
            user_id,
            _moment(data.occurred_at),
            Jsonb(data.items),
            data.energy_min_kcal,
            data.energy_max_kcal,
        ),
    ).fetchone()


def list_meals(
    conn: psycopg.Connection,
    user_id,
    limit: int,
    offset: int,
    day: str | None = None,
    timezone_name: str = "UTC",
) -> list[dict]:
    if day is None:
        return conn.execute(
            f"""SELECT {MEAL_COLUMNS} FROM health.meals WHERE user_id=%s
            ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
            (user_id, limit, offset),
        ).fetchall()
    return conn.execute(
        f"""SELECT {MEAL_COLUMNS} FROM health.meals
        WHERE user_id=%s AND (occurred_at AT TIME ZONE %s::text)::date = %s::date
        ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
        (user_id, timezone_name, day, limit, offset),
    ).fetchall()


def insert_exercise(conn: psycopg.Connection, user_id, data: ExerciseCreate) -> dict:
    return conn.execute(
        """INSERT INTO health.exercises(user_id,occurred_at,activity,duration_minutes,source)
        VALUES (%s,%s,%s,%s,'manual')
        RETURNING id,occurred_at,activity,duration_minutes,source,created_at""",
        (user_id, _moment(data.occurred_at), data.activity.strip(), data.duration_minutes),
    ).fetchone()


def list_exercises(
    conn: psycopg.Connection,
    user_id,
    limit: int,
    offset: int,
    day: str | None = None,
    timezone_name: str = "UTC",
) -> list[dict]:
    if day is None:
        return conn.execute(
            f"""SELECT {EXERCISE_COLUMNS} FROM health.exercises WHERE user_id=%s
            ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
            (user_id, limit, offset),
        ).fetchall()
    return conn.execute(
        f"""SELECT {EXERCISE_COLUMNS} FROM health.exercises
        WHERE user_id=%s AND (occurred_at AT TIME ZONE %s::text)::date = %s::date
        ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
        (user_id, timezone_name, day, limit, offset),
    ).fetchall()


def insert_checkin(conn: psycopg.Connection, user_id, data: CheckinCreate) -> dict:
    return conn.execute(
        """INSERT INTO health.checkins
        (user_id,occurred_at,sleep_hours,stress_rating,energy_rating,mood_note,source)
        VALUES (%s,%s,%s,%s,%s,%s,'self_report')
        RETURNING id,occurred_at,sleep_hours,stress_rating,energy_rating,
            mood_note,source,created_at""",
        (
            user_id,
            _moment(data.occurred_at),
            data.sleep_hours,
            data.stress_rating,
            data.energy_rating,
            data.mood_note,
        ),
    ).fetchone()


def list_checkins(
    conn: psycopg.Connection,
    user_id,
    limit: int,
    offset: int,
    day: str | None = None,
    timezone_name: str = "UTC",
) -> list[dict]:
    if day is None:
        return conn.execute(
            f"""SELECT {CHECKIN_COLUMNS} FROM health.checkins WHERE user_id=%s
            ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
            (user_id, limit, offset),
        ).fetchall()
    return conn.execute(
        f"""SELECT {CHECKIN_COLUMNS} FROM health.checkins
        WHERE user_id=%s AND (occurred_at AT TIME ZONE %s::text)::date = %s::date
        ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
        (user_id, timezone_name, day, limit, offset),
    ).fetchall()


def insert_meal_from_image(
    conn: psycopg.Connection,
    user_id,
    data: MealCreate,
    image_id,
    model_version: str | None,
) -> dict:
    """确认识图候选后落库：来源 ai，confirmed_at 即确认时刻。"""
    moment = _moment(data.occurred_at)
    estimation = {"mode": "photo", "model": model_version}
    return conn.execute(
        """INSERT INTO health.meals
        (user_id,occurred_at,items,energy_min_kcal,energy_max_kcal,image_id,
         source,model_version,estimation_source,confirmed_at)
        VALUES (%s,%s,%s,%s,%s,%s,'ai',%s,%s,now())
        RETURNING {columns}""".format(columns=MEAL_COLUMNS),
        (
            user_id,
            moment,
            Jsonb(data.items),
            data.energy_min_kcal,
            data.energy_max_kcal,
            image_id,
            model_version,
            Jsonb(estimation),
        ),
    ).fetchone()


def daily_counts(
    conn: psycopg.Connection, user_id, timezone_name: str, first_day, last_day
) -> list[dict]:
    """按用户时区统计起止日期（含两端）内每天的记录数。"""
    return conn.execute(
        """
        WITH days AS (
            SELECT generate_series(%s::date, %s::date, interval '1 day')::date AS day
        ), meal_counts AS (
            SELECT (occurred_at AT TIME ZONE %s::text)::date AS day, count(*) AS meals
            FROM health.meals WHERE user_id=%s GROUP BY 1
        ), exercise_counts AS (
            SELECT (occurred_at AT TIME ZONE %s::text)::date AS day, count(*) AS exercises
            FROM health.exercises WHERE user_id=%s GROUP BY 1
        ), checkin_counts AS (
            SELECT (occurred_at AT TIME ZONE %s::text)::date AS day, count(*) AS checkins
            FROM health.checkins WHERE user_id=%s GROUP BY 1
        )
        SELECT d.day AS date,
               coalesce(m.meals,0) AS meals,
               coalesce(e.exercises,0) AS exercises,
               coalesce(c.checkins,0) AS checkins
        FROM days d
        LEFT JOIN meal_counts m ON m.day=d.day
        LEFT JOIN exercise_counts e ON e.day=d.day
        LEFT JOIN checkin_counts c ON c.day=d.day
        ORDER BY d.day
        """,
        (
            first_day,
            last_day,
            timezone_name,
            user_id,
            timezone_name,
            user_id,
            timezone_name,
            user_id,
        ),
    ).fetchall()


def health_digest(conn, user, start, end) -> dict:
    """一个 UTC 区间内的健康聚合，供日/周回顾展示实质内容而非只有事件条数。

    热量只合计同时填写了上下限的饮食（取区间中值，避免把未估算的一餐算成 0 千卡）；
    睡眠/压力/精力为已填写记录的均值，没有记录时为 None。
    """
    meals = conn.execute(
        """SELECT count(*) AS meals,
        COALESCE(sum((energy_min_kcal + energy_max_kcal) / 2.0)
            FILTER (WHERE energy_min_kcal IS NOT NULL AND energy_max_kcal IS NOT NULL), 0) AS kcal
        FROM health.meals WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s""",
        (user, start, end),
    ).fetchone()
    exercises = conn.execute(
        """SELECT count(*) AS exercises,
        COALESCE(sum(duration_minutes), 0) AS minutes
        FROM health.exercises WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s""",
        (user, start, end),
    ).fetchone()
    checkins = conn.execute(
        """SELECT count(*) AS checkins,
        avg(sleep_hours) AS sleep_hours,
        avg(stress_rating) AS stress_rating,
        avg(energy_rating) AS energy_rating
        FROM health.checkins WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s""",
        (user, start, end),
    ).fetchone()

    def rounded(value):
        return round(float(value), 1) if value is not None else None

    return {
        "meals": int(meals["meals"] or 0),
        "energy_kcal": int(meals["kcal"] or 0),
        "exercises": int(exercises["exercises"] or 0),
        "exercise_minutes": int(exercises["minutes"] or 0),
        "checkins": int(checkins["checkins"] or 0),
        "sleep_hours": rounded(checkins["sleep_hours"]),
        "stress_rating": rounded(checkins["stress_rating"]),
        "energy_rating": rounded(checkins["energy_rating"]),
        "device_sources": summarize_records(conn, user, start.date(), end.date()),
    }


def health_by_day(conn, user, first_day, last_day, start, end, timezone_name) -> list[dict]:
    """按用户时区逐日返回健康数值，供日报/周报的趋势图使用（含没有记录的日期）。"""
    return conn.execute(
        """
        WITH days AS (
            SELECT generate_series(%s::date, %s::date, interval '1 day')::date AS day
        ), meals AS (
            SELECT (occurred_at AT TIME ZONE %s::text)::date AS day,
                COALESCE(sum((energy_min_kcal + energy_max_kcal) / 2.0)
                    FILTER (WHERE energy_min_kcal IS NOT NULL AND energy_max_kcal IS NOT NULL), 0)
                    AS kcal
            FROM health.meals
            WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s GROUP BY 1
        ), exercises AS (
            SELECT (occurred_at AT TIME ZONE %s::text)::date AS day,
                COALESCE(sum(duration_minutes), 0) AS minutes
            FROM health.exercises
            WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s GROUP BY 1
        ), checkins AS (
            SELECT (occurred_at AT TIME ZONE %s::text)::date AS day,
                avg(sleep_hours) AS sleep_hours
            FROM health.checkins
            WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s GROUP BY 1
        )
        SELECT d.day AS date,
               COALESCE(m.kcal, 0)::int AS energy_kcal,
               COALESCE(e.minutes, 0)::int AS exercise_minutes,
               c.sleep_hours
        FROM days d
        LEFT JOIN meals m ON m.day=d.day
        LEFT JOIN exercises e ON e.day=d.day
        LEFT JOIN checkins c ON c.day=d.day
        ORDER BY d.day
        """,
        (
            first_day,
            last_day,
            timezone_name,
            user,
            start,
            end,
            timezone_name,
            user,
            start,
            end,
            timezone_name,
            user,
            start,
            end,
        ),
    ).fetchall()
