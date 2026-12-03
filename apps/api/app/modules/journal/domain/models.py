from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class TimelineEvent(BaseModel):
    id: UUID
    source_module: str
    source_entity_id: UUID
    event_type: str
    occurred_at: datetime
    status: Literal["planned", "recorded", "completed", "estimated"]
    title: str


class DayPoint(BaseModel):
    date: date
    health: int
    planning: int
    other: int
    # 当日健康数值（按用户时区），供日报/周报趋势图使用。
    exercise_minutes: int = 0
    energy_kcal: int = 0
    sleep_hours: float | None = None


class DeviceHealthDigest(BaseModel):
    provider: str
    data_origin: str
    days: int
    steps: int
    sleep_hours: float | None = None
    exercise_minutes: int


class HealthDigest(BaseModel):
    """时段内的健康聚合：饮食热量取估算区间中值，评分/睡眠为已填记录均值。"""

    meals: int = 0
    energy_kcal: int = 0
    exercises: int = 0
    exercise_minutes: int = 0
    checkins: int = 0
    sleep_hours: float | None = None
    stress_rating: float | None = None
    energy_rating: float | None = None
    device_sources: list[DeviceHealthDigest] = []

    @property
    def empty(self) -> bool:
        return not (self.meals or self.exercises or self.checkins or self.device_sources)


class WeekOverview(BaseModel):
    """自然周（用户时区周一至周日）回顾：统计、亮点与逐日分布。"""

    week_start: date
    week_end: date
    timezone: str
    days: list[DayPoint]
    total: int
    health: int
    planning: int
    other: int = 0
    completed: int
    tasks_completed: int = 0
    focus_minutes: int = 0
    active_days: int = 0
    top_day: str = ""
    health_digest: HealthDigest = HealthDigest()
    timeline: list[TimelineEvent]
    summary: str


class Overview(BaseModel):
    date: date
    timezone: str
    days: list[DayPoint]
    total: int
    health: int
    planning: int
    completed: int
    day_total: int = 0
    day_health: int = 0
    day_planning: int = 0
    day_completed: int = 0
    health_digest: HealthDigest = HealthDigest()
    timeline: list[TimelineEvent]
    summary: str
    day_summary: str = ""


class RecordRhythm(BaseModel):
    """近若干个完整自然日的记录时刻分布：只说明"通常几点留下记录"，不含任何推断。"""

    window_days: int
    days_observed: int = 0
    first_hour: float | None = None
    last_hour: float | None = None
    span_hours: float | None = None

    @property
    def usable(self) -> bool:
        # 与 docs/09 §8.3 同口径：少于 4 个不同日不足以当成习惯。
        return self.days_observed >= 4 and self.first_hour is not None


class SavedReport(BaseModel):
    id: UUID
    report_type: str
    period_start: date
    period_end: date
    timezone: str
    content: dict
    generated_at: datetime
