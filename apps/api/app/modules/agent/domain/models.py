from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.modules.agent.domain.actions import AgentAction
from app.modules.agent.domain.personalization import ContextRef


class MessageImage(BaseModel):
    """随消息上传的图片（base64，同健康识图的传输方式）。"""

    mime_type: str
    data_base64: str


class MessageInput(BaseModel):
    context_refs: list[ContextRef] = Field(default=[], max_length=5)
    content: str = Field(default="", max_length=4000)
    request_id: UUID
    # 可选：本次对话指定分层模型（strong / standard / multimodal）；缺省自动路由。
    model_role: Literal["strong", "standard", "multimodal"] | None = None
    # 可选：随消息发送的图片；携带图片时走多模态层应答。
    image: MessageImage | None = None
    revises_message_id: UUID | None = None

    @model_validator(mode="after")
    def _require_content_or_image(self):
        if not self.content.strip() and self.image is None and not self.context_refs:
            raise ValueError("消息内容与图片至少提供一项")
        return self


class StopInput(BaseModel):
    """中断一次正在进行的流式生成。"""

    request_id: UUID


class Message(BaseModel):
    context_refs: list[ContextRef] = []
    id: UUID
    role: Literal["user", "assistant", "tool"]
    content: str
    created_at: datetime
    sequence: int
    attachment_id: UUID | None = None
    parent_message_id: UUID | None = None
    request_id: UUID | None = None
    revision_of: UUID | None = None
    actions: list[AgentAction] = []


class AgentModelInfo(BaseModel):
    """一层分层模型的接入状态（strong / standard / multimodal）。"""

    role: Literal["strong", "standard", "multimodal"]
    label: str
    model: str = ""
    connected: bool = False
    active: bool = False


class AgentImage(BaseModel):
    """消息图片的回读载荷（JSON base64）。"""

    mime_type: str
    data_base64: str


class AgentStatus(BaseModel):
    tool_count: int = 0
    mode: str = "local_rules"
    label: str = "基础助手 · 规则模式"
    model_connected: bool = False
    capabilities: list[str] = ["消息记录", "授权数据回顾", "功能指引"]
    models: list[AgentModelInfo] = []


class ChatProvider(Protocol):
    def reply(self, content: str, context: dict) -> str: ...
