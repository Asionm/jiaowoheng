import base64
import binascii
import io
import wave
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

MAX_AUDIO_BYTES = 3_000_000


class RecordingTaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    clip_id: UUID
    occurred_at: AwareDatetime
    duration_seconds: float = Field(gt=0, le=90)
    baseline_bpm: float = Field(gt=0, le=500)
    peak_bpm: float = Field(gt=0, le=500)
    data_origin: Literal["user", "simulated"] = "user"


class LifeClipInput(RecordingTaskInput):
    audio_base64: str = Field(min_length=60, max_length=4_000_000)
    upload_confirmed: Literal[True]


def same_recording_metadata(stored: dict, data: RecordingTaskInput) -> bool:
    # Compare instants rather than timezone spelling; old rows may use Z or an offset.
    previous = RecordingTaskInput.model_validate(
        {key: stored[key] for key in RecordingTaskInput.model_fields}
    )
    return all(
        getattr(previous, key) == getattr(data, key) for key in RecordingTaskInput.model_fields
    )


class LifePlan(BaseModel):
    list_id: UUID | None
    task_ids: list[UUID]
    title: str
    source_version: int
    created_at: AwareDatetime


class LifePlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class LifeRecord(BaseModel):
    id: UUID
    clip_id: UUID
    occurred_at: AwareDatetime
    duration_seconds: float
    baseline_bpm: float
    peak_bpm: float
    transcript: str
    data_origin: Literal["user", "simulated"]
    review_status: Literal["needs_review", "reviewed"]
    version: int
    created_at: AwareDatetime
    plan: LifePlan | None = None


class LifeRecordUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    transcript: str = Field(min_length=1, max_length=20000, pattern=r"\S")


class RecordingTask(RecordingTaskInput):
    task_id: UUID
    record: LifeRecord | None = None


class CaptureServerStatus(BaseModel):
    transcription_ready: bool
    demo_mode: bool
    processor: str
    retains_audio: bool = False


def decode_audio(value: LifeClipInput) -> bytes:
    try:
        raw = base64.b64decode(value.audio_base64, validate=True)
        if len(raw) > MAX_AUDIO_BYTES:
            raise ValueError("音频过大")
        with wave.open(io.BytesIO(raw), "rb") as stream:
            duration = stream.getnframes() / stream.getframerate()
            if (
                stream.getnchannels() != 1
                or stream.getsampwidth() != 2
                or stream.getframerate() != 16000
                or stream.getcomptype() != "NONE"
                or not 0 < duration <= 90
                or abs(duration - value.duration_seconds) > 1
                or len(stream.readframes(stream.getnframes())) != stream.getnframes() * 2
            ):
                raise ValueError("音频格式或时长不匹配")
        return raw
    except (binascii.Error, wave.Error, EOFError, ZeroDivisionError) as exc:
        raise ValueError("需要有效的 16kHz 单声道 PCM WAV 音频") from exc
