from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    arguments: dict = Field(default_factory=dict)
    source_message_id: UUID | None = None


class ActionConfirm(BaseModel):
    version: int = Field(ge=1)


class ActionFeedback(BaseModel):
    action: Literal["dismiss", "later"]


class AgentAction(BaseModel):
    id: UUID
    title: str
    tool: str
    arguments: dict
    evidence: dict
    status: str
    version: int
    expires_at: datetime
    source_message_id: UUID | None = None
    result: dict | None = None


class ToolDescription(BaseModel):
    name: str
    description: str
    input_schema: dict
    requires_confirmation: bool


class AgentBriefing(BaseModel):
    id: UUID
    kind: Literal["task", "report", "recommendation"]
    title: str
    body: str
    page: Literal["planning", "journal"]
    day: date | None = None
    template_id: UUID | None = None
    report_type: Literal["daily", "weekly", "natural_week"] | None = None


class AgentInquiry(BaseModel):
    id: UUID
    slot: int
    kind: str
    question: str
    prompt: Literal["choice", "rating", "text"]
    options: list[str] = Field(default_factory=list)
    planned_at: datetime
    status: Literal["pending", "answered", "dismissed", "expired"]
    answer: dict | None = None
    evidence_note: str = ""


class ProactiveState(BaseModel):
    """智能体主动交代的一句现状：全部来自真实聚合，不含推测。"""

    text: str
    as_of: datetime
    timezone: str
    has_records: bool


class InitiativeNotice(BaseModel):
    """主页上由智能体主动提出的一条提醒或关心：文本已按事实写好，客户端不再判断该说什么。"""

    kind: Literal["deadline", "caring"]
    text: str


class Initiative(BaseModel):
    state: ProactiveState
    notices: list[InitiativeNotice] = Field(default_factory=list)
    question: AgentInquiry | None
    plan: list[AgentInquiry]
    upcoming: list[AgentInquiry] = Field(default_factory=list)


class InquiryAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, min_length=1, max_length=500)
    option: str | None = Field(default=None, min_length=1, max_length=200)
    rating: int | None = Field(default=None, ge=1, le=5)
