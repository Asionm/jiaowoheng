from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel


class DeviceRecord(BaseModel):
    id: UUID
    day: date
    steps: int
    sleep_hours: float
    exercise_minutes: int
    data_origin: str
    provider: str
    created_at: datetime
