from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class ConnectionStatus(BaseModel):
    provider: str = "oppo_demo"
    status: str = "disconnected"
    data_origin: str = "simulated"
    paused: bool = False
    last_synced_at: datetime | None = None


class PauseConnection(BaseModel):
    paused: bool


class SignalInput(BaseModel):
    kind: Literal["voice", "location"]


class ExternalSignal(BaseModel):
    id: UUID
    kind: str
    content: str
    data_origin: str
    created_at: datetime
