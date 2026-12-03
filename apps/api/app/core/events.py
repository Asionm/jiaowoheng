from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class LifeEventInput(BaseModel):
    user_id: UUID
    source_module: str
    source_entity_id: UUID
    event_type: str
    occurred_at: datetime
    status: Literal["planned", "recorded", "completed", "estimated"]
    title: str
