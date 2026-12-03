from datetime import date, datetime
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

MAX_IMAGE_DATA_CHARS = 6_000_000  # 约 4.5MB 原始字节，服务端再按 4MB 校验


def _clean_items(value: list[str]) -> list[str]:
    items = [item.strip() for item in value if item.strip()]
    if not items:
        raise ValueError("items 不能为空")
    return items


class MealCreate(BaseModel):
    items: list[str] = Field(min_length=1, max_length=20)
    energy_min_kcal: float | None = Field(default=None, ge=0, le=10000)
    energy_max_kcal: float | None = Field(default=None, ge=0, le=10000)
    occurred_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_items(self):
        self.items = _clean_items(self.items)
        for item in self.items:
            if len(item) > 100:
                raise ValueError("每个食物条目不能超过 100 个字符")
        return self

    @model_validator(mode="after")
    def check_energy_range(self):
        if self.energy_max_kcal is not None and self.energy_min_kcal is None:
            raise ValueError("填写能量上限时必须同时填写能量下限")
        if (
            self.energy_min_kcal is not None
            and self.energy_max_kcal is not None
            and self.energy_max_kcal < self.energy_min_kcal
        ):
            raise ValueError("能量上限不能小于下限")
        return self


class Meal(BaseModel):
    id: UUID
    occurred_at: datetime
    items: list[str]
    energy_min_kcal: float | None
    energy_max_kcal: float | None
    source: str
    created_at: datetime


class ExerciseCreate(BaseModel):
    activity: str = Field(min_length=1, max_length=100, pattern=r"\S")
    duration_minutes: int = Field(ge=1, le=1440)
    occurred_at: AwareDatetime | None = None


class Exercise(BaseModel):
    id: UUID
    occurred_at: datetime
    activity: str
    duration_minutes: int
    source: str
    created_at: datetime


class CheckinCreate(BaseModel):
    mood_note: str | None = Field(default=None, min_length=1, max_length=500, pattern=r"\S")
    sleep_hours: float | None = Field(default=None, ge=0, le=24)
    stress_rating: int | None = Field(default=None, ge=1, le=5)
    energy_rating: int | None = Field(default=None, ge=1, le=5)
    occurred_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def at_least_one(self):
        if (
            self.sleep_hours is None
            and self.stress_rating is None
            and self.energy_rating is None
            and self.mood_note is None
        ):
            raise ValueError("至少记录睡眠、压力或精力中的一项")
        return self


class Checkin(BaseModel):
    mood_note: str | None = None
    id: UUID
    occurred_at: datetime
    sleep_hours: float | None
    stress_rating: int | None
    energy_rating: int | None
    source: str
    created_at: datetime


class DailyActivity(BaseModel):
    """某一天（用户时区）的记录数量，供健康日历打点。"""

    date: date
    meals: int
    exercises: int
    checkins: int


class MealImageAnalyze(BaseModel):
    mime_type: str = Field(min_length=3, max_length=100)
    data_base64: str = Field(min_length=64, max_length=MAX_IMAGE_DATA_CHARS)


class MealImageSuggestion(BaseModel):
    """识图结果：status=ok 时携带候选；unavailable 时 note 说明原因。"""

    image_id: UUID
    status: str
    items: list[str] = []
    energy_min_kcal: float | None = None
    energy_max_kcal: float | None = None
    model_version: str | None = None
    note: str | None = None


class MealImageConfirm(BaseModel):
    """用户确认识图候选后落库：来源 ai，携带图片与估算出处。"""

    image_id: UUID
    items: list[str] = Field(min_length=1, max_length=20)
    energy_min_kcal: float | None = Field(default=None, ge=0, le=10000)
    energy_max_kcal: float | None = Field(default=None, ge=0, le=10000)
    occurred_at: AwareDatetime | None = None
    model_version: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def check_confirm(self):
        self.items = _clean_items(self.items)
        for item in self.items:
            if len(item) > 100:
                raise ValueError("每个食物条目不能超过 100 个字符")
        if self.energy_max_kcal is not None and self.energy_min_kcal is None:
            raise ValueError("填写能量上限时必须同时填写能量下限")
        if (
            self.energy_min_kcal is not None
            and self.energy_max_kcal is not None
            and self.energy_max_kcal < self.energy_min_kcal
        ):
            raise ValueError("能量上限不能小于下限")
        return self
