"""桌面连通器公开接口。跨模块调用只能从这里导入。

Agent 工具与待办指派在云端调用 bridge 时，必须经本文件暴露的用例，不直接引用
application/infrastructure；手机端与桌面端一律走 REST/WS，不在服务端跨模块共享任务状态。

这里暴露只读查询与状态素材（交我衡作为秘书查看设备/任务/事件采样），
以及经用户确认后的写入口 `create_task`（origin=agent，指派）与
`decide_task`（远程批准/拒绝等待审批的任务）；取消等其余写操作仍不经本文件暴露
（桌面模块/手机端直接走 REST）。
"""

from typing import Literal
from uuid import UUID

from psycopg import Connection

from app.modules.bridge.application import service as _service
from app.modules.bridge.domain import models as _models
from app.modules.bridge.domain import protocol as _protocol

# 秘书侧需要按状态分组任务：终态/活跃态常量随查询一起暴露，避免 agent 反向引 domain。
TERMINAL_STATES = _protocol.TERMINAL_STATES
ACTIVE_STATES = ("queued", "assigned", "awaiting_approval", "running", "awaiting_input")


def status(conn: Connection, user: UUID) -> dict:
    return _service.bridge_status(conn, user)


def devices(conn: Connection, user: UUID) -> list[dict]:
    return _service.list_devices(conn, user)


def tasks(
    conn: Connection,
    user: UUID,
    *,
    state: str | None = None,
    device_id: UUID | None = None,
    limit: int = 20,
) -> list[dict]:
    return _service.list_tasks(conn, user, state=state, device_id=device_id, limit=limit)


def task(conn: Connection, user: UUID, task_id: UUID) -> dict:
    """单个任务视图；不存在时 404 由用例抛出，工具层转成可读结果。"""
    return _service.task_view(_service.require_task(conn, user, task_id))


def task_event_sample(conn: Connection, user: UUID, task_id: UUID) -> dict:
    """任务视图 + 按 kind 采样的事件素材（不含事件与产物正文）。"""
    return _service.task_event_sample(conn, user, task_id)


def create_task(
    conn: Connection,
    user: UUID,
    *,
    device_id: UUID,
    agent: str,
    title: str,
    prompt: str,
    workdir: str = "",
    permission_mode: Literal["auto", "ask"] = "auto",
    model_role: Literal["strong", "standard", "multimodal"] | None = None,
    origin: Literal["manual", "todo", "agent"] = "agent",
    origin_ref: UUID | None = None,
    todo_id: UUID | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """指派一次桌面执行（秘书/聊天入口固定 origin=agent）。

    设备、Agent 可用性与目录白名单由用例校验（422/404 带人话）；
    写操作本身必须先在 agent 侧形成候选并经用户确认后才调用这里（ADR 0001）。
    """
    task, _created = _service.create_task(
        conn,
        user,
        _models.BridgeTaskCreate(
            device_id=device_id,
            agent=agent,
            title=title,
            prompt=prompt,
            workdir=workdir,
            permission_mode=permission_mode,
            origin=origin,
            origin_ref=origin_ref,
            model_role=model_role,
            todo_id=todo_id,
            idempotency_key=idempotency_key,
        ),
    )
    return task


def decide_task(
    conn: Connection, user: UUID, *, task_id: UUID, approved: bool, reason: str | None = None
) -> dict:
    """远程批准/拒绝一个等待审批的任务（秘书异常上报卡的执行入口）。

    只是把表态推给桌面，闸门与执行仍由那台机器决定；非等待审批状态由用例层 409。
    """
    task = _service.require_task(conn, user, task_id)
    return _service.decide_task(conn, user, task, approved=approved, reason=(reason or "").strip())
