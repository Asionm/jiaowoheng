from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.integrations.application import life_capture as service
from app.modules.integrations.domain.life_capture import (
    CaptureServerStatus,
    LifeClipInput,
    LifePlan,
    LifePlanInput,
    LifeRecord,
    LifeRecordUpdate,
    RecordingTask,
    RecordingTaskInput,
)
from app.modules.integrations.infrastructure.transcription import transcribe

router = APIRouter(prefix="/integrations/life-capture", tags=["life-capture"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]


def get_transcriber():
    return transcribe


@router.get("/status", response_model=CaptureServerStatus, operation_id="getLifeCaptureStatus")
def status(user: User):
    return service.status()


@router.get("/tasks", response_model=list[RecordingTask], operation_id="listRecordingTasks")
def recording_tasks(conn: DB, user: User):
    return service.list_recording_tasks(conn, user)


@router.post("/tasks", response_model=RecordingTask, operation_id="registerRecordingTask")
def register_recording_task(data: RecordingTaskInput, conn: DB, user: User):
    return service.register_recording_task(conn, user, data)


@router.get("/records", response_model=list[LifeRecord], operation_id="listLifeRecords")
def records(conn: DB, user: User):
    return service.list_records(conn, user)


@router.post("/transcribe", response_model=LifeRecord, operation_id="transcribeLifeClip")
def transcribe_clip(
    data: LifeClipInput, conn: DB, user: User, transcriber=Depends(get_transcriber)
):
    return service.transcribe_clip(conn, user, data, transcriber)


@router.patch("/records/{record_id}", response_model=LifeRecord, operation_id="reviewLifeRecord")
def review(record_id: UUID, data: LifeRecordUpdate, conn: DB, user: User):
    return service.update(conn, user, record_id, data)


@router.post("/records/{record_id}/plan", response_model=LifePlan, operation_id="generateLifePlan")
def generate_plan(record_id: UUID, data: LifePlanInput, conn: DB, user: User):
    return service.generate_plan(conn, user, record_id, data)


@router.delete("/records/{record_id}", status_code=204, operation_id="deleteLifeRecord")
def delete(record_id: UUID, conn: DB, user: User):
    service.delete(conn, user, record_id)
    return Response(status_code=204)
