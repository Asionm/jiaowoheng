"""Typed portrait, recommendation and adoption contracts."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PortraitFactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["interest", "goal", "time", "observation"]
    content: str = Field(min_length=1, max_length=200, pattern=r"\S")
    feature_key: str = Field(default="custom", max_length=60)
    minutes: int | None = Field(default=None, ge=5, le=240)
    time_period: Literal["morning", "afternoon", "evening", "flexible"] = "flexible"
    priority: int = Field(default=1, ge=1, le=3)


class PortraitFact(BaseModel):
    id: UUID
    category: str
    content: str
    feature_key: str | None = None
    evidence: list[dict] = []
    attributes: dict = {}
    updated_at: datetime
    manual: bool
    weight: float


class TemplateTask(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")
    estimated_minutes: int = Field(ge=1, le=240)
    steps: list[Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]] = Field(
        default=[], max_length=20
    )


class Recommendation(BaseModel):
    adoption_title: str = ""
    id: UUID
    topic: str
    title: str
    goal: str
    tasks: list[TemplateTask]
    estimated_minutes: int
    reason: str
    score: float
    scores: dict[str, float]
    contributor_count: int
    source: str
    data_origin: str
    version: int


class RecommendationFeedback(BaseModel):
    decision: Literal["helpful", "dismissed", "less"]


class AdoptTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")
    tasks: list[TemplateTask] = Field(min_length=1, max_length=30)


class AdoptionResult(BaseModel):
    list_id: UUID
    task_ids: list[UUID]
    template_id: UUID


class ContextRef(BaseModel):
    id: UUID
    kind: Literal["voice", "location"]
