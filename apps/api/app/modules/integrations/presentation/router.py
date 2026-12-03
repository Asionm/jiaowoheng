from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.health import public as health
from app.modules.health.public import DeviceRecord
from app.modules.integrations.application import service
from app.modules.integrations.domain.models import (
    ConnectionStatus,
    ExternalSignal,
    PauseConnection,
    SignalInput,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]


@router.get("/connections", response_model=ConnectionStatus, operation_id="getConnections")
def connections(conn: DB, user: User):
    return service.status(conn, user)


@router.post("/demo/sync", response_model=ConnectionStatus, operation_id="syncDemoDevice")
def sync(conn: DB, user: User):
    return service.sync_demo(conn, user)


@router.patch(
    "/connections/oppo_demo", response_model=ConnectionStatus, operation_id="pauseDemoDevice"
)
def pause(data: PauseConnection, conn: DB, user: User):
    return service.pause(conn, user, data.paused)


@router.delete(
    "/connections/oppo_demo/records",
    response_model=ConnectionStatus,
    operation_id="clearDeviceRecords",
)
def clear(conn: DB, user: User):
    return service.clear(conn, user)


@router.get("/device-records", response_model=list[DeviceRecord], operation_id="getDeviceRecords")
def records(conn: DB, user: User):
    return health.device_records(conn, user)


@router.post("/demo/signals", response_model=ExternalSignal, operation_id="createDemoSignal")
def signal(data: SignalInput, conn: DB, user: User):
    return service.create_signal(conn, user, data.kind)
