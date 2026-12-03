from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.identity.public import profile
from app.modules.journal.application.service import (
    generate_report,
    list_reports,
    overview,
    week_overview,
)
from app.modules.journal.domain.models import Overview, SavedReport, WeekOverview

router = APIRouter(prefix="/journal", tags=["journal"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]


@router.get("/overview", response_model=Overview, operation_id="getOverview")
def get_overview(conn: DB, user: User, day: Annotated[date | None, Query()] = None):
    me = profile(conn, user)
    chosen = day or datetime.now(ZoneInfo(me.timezone)).date()
    return overview(conn, user, chosen, me.timezone, me.preferences.health_visible)


@router.get("/week", response_model=WeekOverview, operation_id="getWeekOverview")
def get_week(conn: DB, user: User, day: Annotated[date | None, Query()] = None):
    """自然周回顾（周一至周日）：统计、亮点与逐日分布。"""
    me = profile(conn, user)
    chosen = day or datetime.now(ZoneInfo(me.timezone)).date()
    return week_overview(conn, user, chosen, me.timezone, me.preferences.health_visible)


@router.post("/reports", response_model=SavedReport, operation_id="generateReport")
def create_report(
    conn: DB,
    user: User,
    kind: Literal["daily", "weekly", "natural_week"] = "weekly",
    day: Annotated[date | None, Query()] = None,
    refresh: bool = False,
):
    me = profile(conn, user)
    chosen = day or datetime.now(ZoneInfo(me.timezone)).date()
    return generate_report(
        conn, user, chosen, me.timezone, kind, me.preferences.health_visible, refresh
    )


@router.get("/reports", response_model=list[SavedReport], operation_id="listReports")
def get_reports(
    conn: DB,
    user: User,
    kind: Annotated[Literal["daily", "weekly", "natural_week"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    day: Annotated[date | None, Query()] = None,
):
    """读取历史；自动生成由后台调度负责，GET 不调用模型。"""
    # Reads never trigger model jobs. The worker owns scheduled generation;
    # the explicit POST above owns user-requested generation.
    return list_reports(conn, user, kind, limit, day)
