from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

Recurrence = Literal["daily", "weekdays", "weekly", "monthly"]


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")
    due_at: AwareDatetime | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=1440)
    list_id: UUID | None = None
    recurrence: Recurrence | None = None


class TaskUpdate(BaseModel):
    """Partial update with optimistic locking. Omitted fields stay unchanged;
    an explicit null `due_at` clears the deadline, an explicit null `list_id`
    removes the task from its list."""

    title: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"\S")
    due_at: AwareDatetime | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=1440)
    status: Literal["pending", "completed", "cancelled"] | None = None
    important: bool | None = None
    list_id: UUID | None = None
    recurrence: Recurrence | None = None
    version: int = Field(ge=1)


class Task(BaseModel):
    id: UUID
    title: str
    due_at: datetime | None
    estimated_minutes: int | None
    status: str
    important: bool
    list_id: UUID | None = None
    recurrence: str | None = None
    version: int
    created_at: datetime
    total_steps: int = 0
    done_steps: int = 0


class TaskListCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")


class TaskListUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")


class TaskList(BaseModel):
    id: UUID
    title: str
    position: int
    created_at: datetime


class StepCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")


class StepUpdate(BaseModel):
    """Partial step update; omitted fields stay unchanged."""

    title: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"\S")
    completed: bool | None = None


class Step(BaseModel):
    id: UUID
    task_id: UUID
    title: str
    completed: bool
    created_at: datetime


class TaskDetail(BaseModel):
    task: Task
    steps: list[Step]


class PlanningSummary(BaseModel):
    """计划页 badge 用的一天计数，口径统一限定 status='pending'。

    open_today 今天到期还没做，overdue 今天之前到期还没做，important_open 标了重要的，
    unscheduled 没定时间的积压。日期边界取用户在 identity 里登记的 IANA 时区，
    与到期建议用的是同一个"今天"。
    """

    date: date
    timezone: str
    open_today: int
    overdue: int
    important_open: int
    unscheduled: int


class FocusCreate(BaseModel):
    """A finished focus session (Pomodoro). The client runs the timer; the
    server only records the outcome. `minutes` is the elapsed time, so a
    cancelled session may be 0."""

    task_id: UUID | None = None
    minutes: int = Field(ge=0, le=240)
    status: Literal["completed", "cancelled"]


class FocusRecord(BaseModel):
    id: UUID
    task_id: UUID | None
    task_title: str | None
    minutes: int
    status: str
    started_at: datetime
    ended_at: datetime


class TaskSuggestion(BaseModel):
    """到期任务建议（第一期场景：到期任务准备）。

    kind=due_today 表示任务今天到期；overdue 表示已过期 days_over 天。
    服务端保证一个用户一次最多返回一条 active 建议（同屏一个主动区域）。
    """

    id: UUID
    kind: Literal["due_today", "overdue"]
    days_over: int = 0
    task: Task


class SuggestionReschedule(BaseModel):
    """接受建议后的改期方案：确认前服务端重验任务状态与乐观锁版本。"""

    new_due_at: AwareDatetime
    version: int = Field(ge=1)
