"""手机端桌面连通器接口：配对码、设备、任务指派与进度流。

鉴权沿用会话 Cookie + CSRF（core.auth），与桌面端的设备令牌完全隔离。
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.bridge.application import service, workspace
from app.modules.bridge.domain.models import (
    ArtifactImage,
    BridgeAcceptResult,
    BridgeLinkedTodo,
    BridgeStatus,
    BridgeTaskCreate,
    BridgeTaskDetail,
    BridgeTodoLink,
    DeviceInfo,
    DeviceRegister,
    DeviceRename,
    PairCode,
    PairCodeInput,
    PairResponse,
    TaskDecisionRequest,
    TaskEvent,
    TaskEventsPage,
    TaskInputRequest,
    TaskRun,
    TaskStreamRequest,
)

router = APIRouter(prefix="/bridge", tags=["bridge"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]
TaskStateFilter = Literal[
    "active",
    "queued",
    "assigned",
    "awaiting_approval",
    "running",
    "awaiting_input",
    "succeeded",
    "failed",
    "cancelled",
    "expired",
]


@router.get("/status", response_model=BridgeStatus, operation_id="getBridgeStatus")
def status(conn: DB, user: User):
    """设备在线数与进行中任务数，供「我的」页一处聚合展示。"""
    return service.bridge_status(conn, user)


@router.post(
    "/pair-codes", response_model=PairCode, status_code=201, operation_id="createBridgePairCode"
)
def pair_code(data: PairCodeInput, conn: DB, user: User):
    """生成一次性配对码：10 分钟有效、兑换一次即失效，错误 5 次作废。"""
    return service.create_pair_code(conn, user, data.device_name)


@router.get("/devices", response_model=list[DeviceInfo], operation_id="listBridgeDevices")
def devices(conn: DB, user: User):
    return service.list_devices(conn, user)


@router.post(
    "/devices", response_model=PairResponse, status_code=201, operation_id="createBridgeDevice"
)
def create_device(data: DeviceRegister, request: Request, conn: DB, user: User):
    """账号会话直接绑定设备：桌面填账号密码即可，免配对码。令牌只返回这一次。"""
    client = request.client
    return service.create_device(conn, user, data, remote_addr=client.host if client else "")


@router.patch("/devices/{device_id}", response_model=DeviceInfo, operation_id="renameBridgeDevice")
def rename_device(device_id: UUID, data: DeviceRename, conn: DB, user: User):
    row = service.require_device(conn, user, device_id)
    return service.rename_device(conn, user, row["id"], data.name)


@router.delete("/devices/{device_id}", status_code=204, operation_id="revokeBridgeDevice")
def revoke_device(device_id: UUID, conn: DB, user: User):
    """吊销设备：令牌立即失效，未结束任务标过期，在线连接收到 device.revoked。"""
    service.revoke_device(conn, user, device_id)


@router.post("/tasks", response_model=TaskRun, status_code=201, operation_id="createBridgeTask")
def create_task(data: BridgeTaskCreate, conn: DB, user: User):
    """指派一次桌面执行。带 idempotency_key 时重复请求返回同一任务，不会重复下发。"""
    task, _created = service.create_task(conn, user, data)
    return task


@router.get("/tasks", response_model=list[TaskRun], operation_id="listBridgeTasks")
def list_tasks(
    conn: DB,
    user: User,
    state: TaskStateFilter | None = None,
    device_id: UUID | None = None,
    origin: Literal["manual", "todo", "agent"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    todo_id: UUID | None = None,
):
    return service.list_tasks(
        conn,
        user,
        state=state,
        device_id=device_id,
        origin=origin,
        limit=limit,
        offset=offset,
        todo_id=todo_id,
    )


@router.get("/tasks/{task_id}", response_model=BridgeTaskDetail, operation_id="getBridgeTask")
def task_detail(
    task_id: UUID,
    conn: DB,
    user: User,
    cursor: Annotated[int, Query(ge=0)] = 0,
    event_limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    """任务详情 + 事件分页 + 产物。cursor 用上一次返回的 next_cursor。"""
    task = service.require_task(conn, user, task_id)
    return service.task_detail(conn, user, task, cursor=cursor, event_limit=event_limit)


@router.post(
    "/tasks/{task_id}/todo",
    response_model=list[BridgeLinkedTodo],
    operation_id="bindBridgeTaskTodo",
)
def bind_todo(task_id: UUID, data: BridgeTodoLink, conn: DB, user: User):
    return workspace.bind_todo(conn, user, task_id, data.todo_id)


@router.post(
    "/tasks/{task_id}/accept",
    response_model=list[BridgeLinkedTodo],
    operation_id="acceptBridgeTaskResult",
)
def accept_result(task_id: UUID, data: BridgeAcceptResult, conn: DB, user: User):
    return workspace.accept_result(conn, user, task_id, data)


@router.get(
    "/tasks/{task_id}/events", response_model=TaskEventsPage, operation_id="listBridgeTaskEvents"
)
def task_events(
    task_id: UUID,
    conn: DB,
    user: User,
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    task = service.require_task(conn, user, task_id)
    return service.task_events_page(conn, user, task, cursor=cursor, limit=limit)


@router.post("/tasks/{task_id}/stream", operation_id="streamBridgeTask")
def task_stream(data: TaskStreamRequest, task_id: UUID, conn: DB, user: User):
    """NDJSON 进度流（手机端主动订阅）：meta → delta* → done | waiting。

    与 /agent/stream 同一套事件词，客户端复用既有传输层；断开即停止订阅，不影响执行。
    """
    task = service.require_task(conn, user, task_id)
    return StreamingResponse(
        service.stream_task_events(conn, user, task, cursor=data.cursor, wait=data.wait_seconds),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/tasks/{task_id}/artifacts/{artifact_id}/image",
    response_model=ArtifactImage,
    operation_id="getBridgeTaskArtifactImage",
)
def artifact_image(task_id: UUID, artifact_id: UUID, conn: DB, user: User):
    """回读产物图片（JSON base64，与 /agent/images 同一套传输约定），供界面内联显示。"""
    task = service.require_task(conn, user, task_id)
    return service.artifact_image(conn, user, task, artifact_id)


@router.post("/tasks/{task_id}/cancel", response_model=TaskRun, operation_id="cancelBridgeTask")
def cancel_task(task_id: UUID, conn: DB, user: User):
    """取消：未接单直接取消，已接单下行 task.cancel 由桌面终止进程。幂等。"""
    task = service.require_task(conn, user, task_id)
    return service.cancel_task(conn, user, task)


@router.delete("/tasks/{task_id}", status_code=204, operation_id="deleteBridgeTask")
def delete_task(task_id: UUID, conn: DB, user: User):
    """删除一个已结束任务及其全部事件与产物；运行中的任务返回 409，先取消再删。"""
    task = service.require_task(conn, user, task_id)
    service.delete_task(conn, user, task)


@router.post("/tasks/{task_id}/approve", response_model=TaskRun, operation_id="approveBridgeTask")
def approve_task(task_id: UUID, data: TaskDecisionRequest, conn: DB, user: User):
    """远程批准一个等待审批的任务：决定推给桌面，是否真的执行仍由那台机器说了算。"""
    task = service.require_task(conn, user, task_id)
    return service.decide_task(conn, user, task, approved=True, reason=data.reason)


@router.post("/tasks/{task_id}/deny", response_model=TaskRun, operation_id="denyBridgeTask")
def deny_task(task_id: UUID, data: TaskDecisionRequest, conn: DB, user: User):
    """远程拒绝：桌面写 DENIED 信号文件后任务以「桌面已拒绝」结束，不启动任何进程。"""
    task = service.require_task(conn, user, task_id)
    return service.decide_task(conn, user, task, approved=False, reason=data.reason)


@router.post(
    "/tasks/{task_id}/input",
    response_model=TaskEvent,
    status_code=201,
    operation_id="sendBridgeTaskInput",
)
def task_input(task_id: UUID, data: TaskInputRequest, conn: DB, user: User):
    """运行中追加指令。任务已结束时返回 409，应改为重新指派。"""
    task = service.require_task(conn, user, task_id)
    return service.send_task_input(conn, user, task, data.text)
