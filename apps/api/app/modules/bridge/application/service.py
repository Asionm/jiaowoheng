"""bridge 用例：配对、设备、任务编排、桌面帧摄取与手机端事件流。

事务约定沿用 docs/01：一个请求一个事务；进入等待（长轮询、流式）之前先 commit，避免长时间
持有空闲事务。跨模块只写自己的表，业务回写由用户在手机端确认后走各模块公开用例。
"""

import base64
import binascii
import hashlib
import json
import secrets
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from psycopg import Connection

from app.modules.bridge.application import workspace
from app.modules.bridge.domain import protocol
from app.modules.bridge.domain.models import (
    AgentsRequest,
    ArtifactUpload,
    BridgeTaskCreate,
    FramesRequest,
    HeartbeatRequest,
    HelloRequest,
    PairRequest,
)
from app.modules.bridge.infrastructure import repository
from app.modules.bridge.infrastructure.hub import hub
from app.modules.media import public as media
from app.modules.planning import public as planning

SERVER_POLICY = {
    "protocol_version": protocol.PROTOCOL_VERSION,
    "heartbeat_seconds": protocol.HEARTBEAT_SECONDS,
    "lease_seconds": protocol.LEASE_SECONDS,
    "poll_wait_max_seconds": protocol.POLL_WAIT_MAX_SECONDS,
    "max_frames_per_batch": protocol.MAX_FRAMES_PER_BATCH,
    "max_event_text": protocol.MAX_EVENT_TEXT,
    "max_frame_bytes": protocol.MAX_FRAME_BYTES,
    "max_events_per_task": protocol.MAX_EVENTS_PER_TASK,
    "pair_code_ttl_seconds": protocol.PAIR_CODE_TTL_SECONDS,
    "event_retention_days": protocol.EVENT_RETENTION_DAYS,
    "task_retention_days": protocol.TASK_RETENTION_DAYS,
}

DeviceAuth = tuple[UUID, UUID]  # (user_id, device_id)


# ------------------------------------------------------------------ 视图
def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def device_view(row: dict) -> dict:
    view = {
        key: _jsonable(row.get(key))
        for key in (
            "id",
            "name",
            "platform",
            "connector_version",
            "state",
            "agents",
            "policy",
            "last_seen_at",
        )
    }
    view["paired_at"] = _jsonable(row.get("created_at"))
    view["online"] = bool(row.get("online")) or hub.device_online(row["id"])
    return view


def task_view(row: dict) -> dict:
    return {
        key: _jsonable(row.get(key))
        for key in (
            "id",
            "device_id",
            "agent",
            "title",
            "prompt",
            "state",
            "origin",
            "origin_ref",
            "workdir",
            "permission_mode",
            "model_role",
            "seq",
            "attempt",
            "result_summary",
            "exit_code",
            "error_code",
            "session_ref",
            "created_at",
            "assigned_at",
            "started_at",
            "finished_at",
            "cancel_requested_at",
            "lease_expires_at",
        )
    }


def event_view(row: dict) -> dict:
    return {
        "id": row["id"],
        "seq": row["seq"],
        "kind": row["kind"],
        "payload": row["payload"],
        "created_at": _jsonable(row["created_at"]),
    }


def artifact_view(row: dict) -> dict:
    return {key: _jsonable(row[key]) for key in row if key != "user_id"}


def _line(event: str, **payload) -> str:
    return json.dumps({"event": event, **payload}, ensure_ascii=False, default=str) + "\n"


# ------------------------------------------------------------------ 配对与设备
def create_pair_code(conn: Connection, user: UUID, device_name: str) -> dict:
    """生成一次性配对码：8 位去歧义字母表，10 分钟有效，兑换一次即失效。"""
    repository.drop_expired_pair_codes(conn, user)
    code = "".join(
        secrets.choice(protocol.PAIR_CODE_ALPHABET) for _ in range(protocol.PAIR_CODE_LENGTH)
    )
    row = repository.create_pair_code(conn, user, _digest(code), device_name or "桌面设备")
    conn.commit()
    return {
        "code": f"{code[:4]}-{code[4:]}",
        "expires_at": _jsonable(row["expires_at"]),
        "ttl_seconds": protocol.PAIR_CODE_TTL_SECONDS,
        "transport_hint": "在桌面执行 bridge pair --code 这一段码",
    }


def pair_desktop(conn: Connection, data: PairRequest, remote_addr: str = "") -> dict:
    """桌面兑换配对码，得到设备令牌。令牌只在这里出现一次，云端只存摘要。"""
    code = data.code.replace("-", "").upper()
    code_hash = _digest(code)
    record = repository.find_pair_code(conn, code_hash)
    if record is None:
        conn.commit()
        raise HTTPException(401, "配对码无效")
    if record["used_at"] is not None:
        conn.commit()
        raise HTTPException(409, "配对码已使用")
    if record["expires_at"] < datetime.now(UTC):
        conn.commit()
        raise HTTPException(410, "配对码已过期")
    if record["attempts"] >= protocol.PAIR_CODE_MAX_ATTEMPTS:
        conn.commit()
        raise HTTPException(429, "配对码错误次数过多，请在手机上重新生成")
    token = "bt-" + secrets.token_urlsafe(32)
    device = repository.insert_device(
        conn,
        user=record["user_id"],
        name=data.device_name,
        platform=data.platform,
        connector_version=data.connector_version,
        token_hash=_digest(token),
        agents=[agent.model_dump() for agent in data.agents],
        policy=data.policy,
    )
    connection_id = repository.record_connection(
        conn,
        device_id=device["id"],
        user=record["user_id"],
        transport="pair",
        remote_addr=remote_addr,
        version=data.connector_version,
    )
    repository.close_connection(conn, connection_id, "paired")
    repository.consume_pair_code(conn, code_hash)
    conn.commit()
    return {
        "device_id": _jsonable(device["id"]),
        "token": token,
        "policy": SERVER_POLICY,
        "server_time": _jsonable(datetime.now(UTC)),
    }


def create_device(conn: Connection, user: UUID, data, remote_addr: str = "") -> dict:
    """账号会话直接绑定设备：桌面填账号密码登录后，免配对码拿到设备令牌。

    与 pair_desktop 共用同一套落盘（insert_device + 连接事件 + 一次性令牌），
    不存在第二套设备语义；令牌同样只在这一刻返回，云端只存摘要。
    """
    token = "bt-" + secrets.token_urlsafe(32)
    device = repository.insert_device(
        conn,
        user=user,
        name=data.device_name,
        platform=data.platform,
        connector_version=data.connector_version,
        token_hash=_digest(token),
        agents=[agent.model_dump() for agent in data.agents],
        policy=data.policy,
    )
    connection_id = repository.record_connection(
        conn,
        device_id=device["id"],
        user=user,
        # device_connections.transport 有 CHECK 约束（枚举既有接入方式），
        # 绑定事件与配对码兑换同属 "pair"——本来也是同一条落盘语义。
        transport="pair",
        remote_addr=remote_addr,
        version=data.connector_version,
    )
    repository.close_connection(conn, connection_id, "paired")
    conn.commit()
    return {
        "device_id": _jsonable(device["id"]),
        "token": token,
        "policy": SERVER_POLICY,
        "server_time": _jsonable(datetime.now(UTC)),
    }


def authenticate_device(conn: Connection, token: str | None) -> DeviceAuth:
    """设备令牌 → (user_id, device_id)。无效与已吊销一律 401，不区分原因。"""
    if not token:
        raise HTTPException(401, "缺少设备令牌")
    row = repository.find_device_by_token(conn, _digest(token))
    if row is None:
        conn.commit()
        raise HTTPException(401, "设备令牌无效或已吊销")
    return row["user_id"], row["id"]


def list_devices(conn: Connection, user: UUID) -> list[dict]:
    rows = repository.list_devices(conn, user)
    conn.commit()
    return [device_view(row) for row in rows]


def bridge_status(conn: Connection, user: UUID) -> dict:
    rows = repository.list_devices(conn, user)
    conn.commit()
    return {
        "devices": len(rows),
        "online_devices": sum(1 for row in rows if device_view(row)["online"]),
        "active_tasks": repository.count_active_tasks(conn, user),
        "protocol_version": protocol.PROTOCOL_VERSION,
    }


def require_device(conn: Connection, user: UUID, device_id: UUID) -> dict:
    """手机端按 id 定位设备；不存在与已吊销都视为 404，避免探测他人设备。"""
    row = repository.get_device(conn, user, device_id)
    conn.commit()
    if row is None:
        raise HTTPException(404, "设备不存在")
    return row


def rename_device(conn: Connection, user: UUID, device_id: UUID, name: str) -> dict:
    row = repository.rename_device(conn, user, device_id, name)
    if row is None:
        conn.commit()
        raise HTTPException(404, "设备不存在")
    conn.commit()
    return device_view(row)


def revoke_device(conn: Connection, user: UUID, device_id: UUID) -> None:
    """吊销设备：令牌失效、未结束任务标过期、在线连接收到 device.revoked 后自行清理。"""
    row = repository.revoke_device(conn, user, device_id)
    if row is None:
        conn.commit()
        raise HTTPException(404, "设备不存在")
    for task in repository.expire_device_tasks(conn, device_id, user):
        hub.publish_task(task["id"], {"event": "state"})
    conn.commit()
    hub.push_device(device_id, protocol.device_revoked_frame(device_id))


# ------------------------------------------------------------------ 任务下发（手机端）
def create_task(conn: Connection, user: UUID, data: BridgeTaskCreate) -> tuple[dict, bool]:
    if data.origin == "todo" and data.origin_ref:
        planning.get_task_detail(conn, user, data.origin_ref)
    if data.todo_id:
        planning.get_task_detail(conn, user, data.todo_id)
    device = repository.get_device(conn, user, data.device_id)
    if device is None or device["revoked_at"] is not None:
        conn.commit()
        raise HTTPException(404, "设备不存在或已吊销")
    _require_agent_available(device, data.agent)
    _require_workdir_allowed(device, data.workdir)
    row, created = repository.insert_task(
        conn,
        {
            "user": user,
            "device_id": data.device_id,
            "agent": data.agent,
            "title": data.title,
            "prompt": data.prompt,
            "origin": data.origin,
            "origin_ref": data.origin_ref,
            "workdir": data.workdir,
            "permission_mode": data.permission_mode,
            "model_role": data.model_role,
            "idempotency_key": data.idempotency_key,
        },
    )
    if created and data.origin_ref and data.origin in {"todo", "agent"}:
        kind = "todo" if data.origin == "todo" else "suggestion"
        source = "待办" if kind == "todo" else "Agent 建议"
        repository.link_task(conn, task_id=row["id"], user=user, kind=kind, ref_id=data.origin_ref)
        repository.append_event(
            conn,
            task_id=row["id"],
            user=user,
            seq=None,
            kind="state",
            payload={"state": "queued", "detail": f"由{source}指派"},
        )
    if created and data.todo_id:
        repository.link_task(conn, task_id=row["id"], user=user, kind="todo", ref_id=data.todo_id)
    conn.commit()
    if created:
        hub.push_device(data.device_id, protocol.task_new_frame(row))
    return task_view(row), created


def _require_agent_available(device: dict, agent_id: str) -> None:
    reported = {
        agent.get("id")
        for agent in (device.get("agents") or [])
        if isinstance(agent, dict) and agent.get("available", True)
    }
    if reported and agent_id not in reported:
        raise HTTPException(422, "该设备未上报可用的这个 Agent")


def _require_workdir_allowed(device: dict, workdir: str) -> None:
    """目录白名单以设备自报为准；桌面执行前仍会按本地策略再校验一次。

    这里只拦明显越界的选择，让手机当场拿到错误而不是等任务在桌面被拒；
    分隔符按设备上报的形状归一（Windows 用 /，手机回填也是 /），设备没上报白名单时不猜。
    """
    if not workdir:
        return
    workspaces = (device.get("policy") or {}).get("workspaces") or []
    if not isinstance(workspaces, list):
        return
    roots = set()
    for entry in workspaces:
        path = entry.get("path") if isinstance(entry, dict) else entry
        if isinstance(path, str) and path.strip():
            roots.add(_normalized_path(path))
    if not roots:
        return
    target = _normalized_path(workdir)
    if not any(target == root or target.startswith(root + "/") for root in roots):
        raise HTTPException(422, "工作目录不在该设备允许的范围内")


def _normalized_path(value: str) -> str:
    return value.replace("\\", "/").rstrip("/")


def list_tasks(
    conn: Connection,
    user: UUID,
    *,
    state: str | None = None,
    device_id: UUID | None = None,
    origin: str | None = None,
    limit: int = 50,
    offset: int = 0,
    todo_id: UUID | None = None,
) -> list[dict]:
    rows = repository.list_tasks(
        conn,
        user,
        state=state,
        device_id=device_id,
        origin=origin,
        limit=limit,
        offset=offset,
        todo_id=todo_id,
    )
    conn.commit()
    return [task_view(row) for row in rows]


def require_task(conn: Connection, user: UUID, task_id: UUID) -> dict:
    task = repository.get_task(conn, user, task_id)
    conn.commit()
    if task is None:
        raise HTTPException(404, "任务不存在")
    return task


def task_detail(conn: Connection, user: UUID, task: dict, *, cursor: int, event_limit: int) -> dict:
    events = repository.list_events(
        conn, user=user, task_id=task["id"], after=cursor, limit=event_limit
    )
    artifacts = repository.list_artifacts(conn, user=user, task_id=task["id"])
    links = repository.task_links(conn, user=user, task_id=task["id"])
    todos = workspace.linked_todos(conn, user, task["id"])
    conn.commit()
    return {
        "task": task_view(task),
        "events": [event_view(row) for row in events],
        "artifacts": [artifact_view(row) for row in artifacts],
        "links": [{"kind": row["kind"], "ref_id": _jsonable(row["ref_id"])} for row in links],
        "next_cursor": events[-1]["id"] if events else cursor,
        "todos": todos,
    }


def task_events_page(conn: Connection, user: UUID, task: dict, *, cursor: int, limit: int) -> dict:
    rows = repository.list_events(conn, user=user, task_id=task["id"], after=cursor, limit=limit)
    conn.commit()
    return {
        "events": [event_view(row) for row in rows],
        "next_cursor": rows[-1]["id"] if rows else cursor,
    }


def artifact_image(conn: Connection, user: UUID, task: dict, artifact_id: UUID) -> dict:
    """回读一个图片产物的字节：只认这张任务下、这个用户名下的图片。"""
    row = repository.get_artifact(conn, user=user, task_id=task["id"], artifact_id=artifact_id)
    conn.commit()
    if row is None or row["kind"] != "image" or row["asset_id"] is None:
        raise HTTPException(404, "图片产物不存在")
    loaded = media.load_image(conn, user, row["asset_id"])
    if loaded is None:
        raise HTTPException(404, "图片文件已不在服务器上")
    mime_type, raw = loaded
    return {"mime_type": mime_type, "data_base64": base64.b64encode(raw).decode()}


def cancel_task(conn: Connection, user: UUID, task: dict) -> dict:
    if task["state"] in protocol.TERMINAL_STATES:
        return task_view(task)
    row = repository.cancel_queued_task(conn, user, task["id"])
    if row is None:
        row = repository.request_cancel(conn, user, task["id"])
        repository.append_event(
            conn,
            task_id=task["id"],
            user=user,
            seq=None,
            kind="log",
            payload={"text": "用户已请求取消", "level": "info"},
        )
    conn.commit()
    if row is None:
        return task_view(task)
    if row["state"] not in protocol.TERMINAL_STATES:
        hub.push_device(row["device_id"], protocol.task_cancel_frame(task["id"]))
    hub.publish_task(task["id"], {"event": "state"})
    return task_view(row)


def delete_task(conn: Connection, user: UUID, task: dict) -> None:
    """删除一个已结束任务及其全部过程数据；没结束的先取消，别把正在跑的东西抹掉。"""
    if task["state"] not in protocol.TERMINAL_STATES:
        raise HTTPException(409, "任务还没结束，请先取消再删除")
    deleted = repository.delete_task(conn, user, task["id"])
    conn.commit()
    if deleted:
        hub.publish_task(task["id"], {"event": "state"})
    if not deleted:
        raise HTTPException(404, "任务不存在")


def send_task_input(conn: Connection, user: UUID, task: dict, text: str) -> dict:
    """运行中追加指令：先落事件表（可重放），再作为 task.input 帧下行。"""
    if task["state"] in protocol.TERMINAL_STATES:
        raise HTTPException(409, "任务已结束，请重新指派")
    event = repository.append_event(
        conn,
        task_id=task["id"],
        user=user,
        seq=None,
        kind="answer",
        payload={"text": text[: protocol.MAX_EVENT_TEXT], "source": "user"},
    )
    conn.commit()
    hub.push_device(task["device_id"], protocol.task_input_frame(task["id"], event["id"], text))
    hub.publish_task(task["id"], {"event": "state"})
    return event_view(event)


def decide_task(conn: Connection, user: UUID, task: dict, *, approved: bool, reason: str) -> dict:
    """远程审批：云端记下表态并把决定推给桌面，闸门与执行仍在桌面，终态由设备上行。"""
    if task["state"] != "awaiting_approval":
        raise HTTPException(409, "任务不在等待审批状态")
    note = reason.strip() or ("手机端已批准" if approved else "手机端已拒绝")
    repository.append_event(
        conn,
        task_id=task["id"],
        user=user,
        seq=None,
        kind="decision",
        payload={"approved": approved, "reason": note[: protocol.MAX_EVENT_TEXT]},
    )
    conn.commit()
    hub.push_device(
        task["device_id"], protocol.task_decision_frame(task["id"], approved=approved, reason=note)
    )
    hub.publish_task(task["id"], {"event": "state"})
    return task_view(task)


# ------------------------------------------------------------------ 下行帧推导与收敛
def pending_frames(conn: Connection, device_id: UUID, *, limit: int = 16) -> list[dict]:
    """按库内状态推导设备应收的帧：已吊销、排队任务、待取消、待补发的追加指令与审批表态。

    帧 ID 由任务 id + 用途 + 尝试/事件号派生，重复推导不会让桌面重复执行。
    """
    if repository.device_revoked(conn, device_id):
        return [protocol.device_revoked_frame(device_id)]
    frames = [
        protocol.task_new_frame(task) for task in repository.queued_tasks(conn, device_id, limit)
    ]
    frames += [
        protocol.task_cancel_frame(task["id"])
        for task in repository.pending_cancellations(conn, device_id)
    ]
    for row in repository.latest_answer_events(conn, device_id):
        frames.append(
            protocol.task_input_frame(
                row["task_id"], row["event_id"], row["payload"].get("text", "")
            )
        )
    for row in repository.latest_decision_events(conn, device_id):
        frames.append(
            protocol.task_decision_frame(
                row["task_id"],
                approved=bool(row["payload"].get("approved")),
                reason=row["payload"].get("reason", ""),
            )
        )
    return frames[:limit]


def wait_for_frames(conn: Connection, device_id: UUID, timeout: float) -> list[dict]:
    """等待下行：hub 只作为叫醒信号，帧内容一律从库里重新推导。

    WebSocket 发送侧与 HTTP 长轮询共用这条路径，所以两种绑定拿到的是同一批帧、同一套游标。
    """
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        sweep(conn, device_id)
        frames = pending_frames(conn, device_id)
        if frames or time.monotonic() >= deadline:
            conn.commit()
            return frames
        hub.wait_device(device_id, min(2.0, max(0.0, deadline - time.monotonic())))
        conn.commit()


def sweep(conn: Connection, device_id: UUID) -> list[UUID]:
    """收敛不可信状态：租约过期的执行、排队超时的任务。返回被判过期的任务 id。"""
    expired: list[UUID] = []
    for row in repository.stale_tasks(conn, device_id):
        finished = repository.finish_task(
            conn,
            row["id"],
            state="expired",
            error_code="lease_expired",
            summary="设备超时未上报状态，按过期处理",
        )
        if finished:
            expired.append(row["id"])
            repository.append_event(
                conn,
                task_id=row["id"],
                user=row["user_id"],
                seq=None,
                kind="error",
                payload={"code": "lease_expired", "text": "设备超过租约时间未上报状态"},
            )
        hub.publish_task(row["id"], {"event": "state"})
    for row in repository.expiring_queued_tasks(conn, device_id):
        finished = repository.finish_task(
            conn,
            row["id"],
            state="expired",
            error_code="queue_timeout",
            summary="排队超过 24 小时未被接单",
        )
        if finished:
            expired.append(row["id"])
            hub.publish_task(row["id"], {"event": "state"})
    return expired


# ------------------------------------------------------------------ 桌面侧入口
def _sync_device(conn: Connection, auth: DeviceAuth, data: HelloRequest) -> None:
    _, device_id = auth
    repository.touch_device(
        conn,
        device_id,
        agents=[agent.model_dump() for agent in data.agents] or None,
        policy=data.policy or None,
        connector_version=data.connector_version,
        platform=data.platform,
        name=data.device_name,
    )


def desktop_hello(
    conn: Connection, auth: DeviceAuth, data: HelloRequest, *, remote_addr: str = ""
) -> dict:
    """HTTP 绑定的握手：登记一次握手、续租、收敛、补发帧。"""
    user, device_id = auth
    _sync_device(conn, auth, data)
    connection_id = repository.record_connection(
        conn,
        device_id=device_id,
        user=user,
        transport="http",
        remote_addr=remote_addr,
        version=data.connector_version,
    )
    repository.close_connection(conn, connection_id, "handshake")
    repository.touch_lease(conn, device_id, list(data.active_tasks))
    sweep(conn, device_id)
    frames = pending_frames(conn, device_id)
    conn.commit()
    return {
        "device_id": _jsonable(device_id),
        "policy": SERVER_POLICY,
        "server_time": _jsonable(datetime.now(UTC)),
        "frames": frames,
    }


def desktop_open_session(
    conn: Connection, auth: DeviceAuth, data: HelloRequest, *, transport: str, remote_addr: str
) -> dict:
    """WebSocket 会话开始：与 hello 同一套恢复语义，但连接行留到断开时收尾。"""
    user, device_id = auth
    _sync_device(conn, auth, data)
    connection_id = repository.record_connection(
        conn,
        device_id=device_id,
        user=user,
        transport=transport,
        remote_addr=remote_addr,
        version=data.connector_version,
    )
    repository.touch_lease(conn, device_id, list(data.active_tasks))
    sweep(conn, device_id)
    frames = pending_frames(conn, device_id)
    conn.commit()
    return {
        "connection_id": connection_id,
        "device_id": _jsonable(device_id),
        "policy": SERVER_POLICY,
        "server_time": _jsonable(datetime.now(UTC)),
        "frames": frames,
    }


def desktop_close_session(
    conn: Connection, auth: DeviceAuth, connection_id: int, reason: str
) -> None:
    """会话结束：收尾连接记录并标记离线。在跑的任务不动——租约才是判过期的依据，
    短暂掉线应等设备重连补发，而不是立刻把执行结果判成不可信。
    """
    _, device_id = auth
    repository.close_connection(conn, connection_id, reason)
    repository.set_device_offline(conn, device_id)
    conn.commit()


def desktop_agents(conn: Connection, auth: DeviceAuth, data: AgentsRequest) -> dict:
    _, device_id = auth
    repository.touch_device(
        conn,
        device_id,
        agents=[agent.model_dump() for agent in data.agents],
        policy=data.policy or None,
    )
    conn.commit()
    return {"ok": True, "policy": SERVER_POLICY}


def desktop_poll(conn: Connection, auth: DeviceAuth, wait: float) -> dict:
    """HTTP 长轮询下行。等待期间不持有事务，见 wait_for_frames。"""
    _, device_id = auth
    listener = hub.subscribe_device(device_id)
    try:
        frames = wait_for_frames(
            conn, device_id, min(max(wait, 0.0), protocol.POLL_WAIT_MAX_SECONDS)
        )
        return {"frames": frames, "server_time": _jsonable(datetime.now(UTC))}
    finally:
        hub.unsubscribe_device(device_id, listener)


def desktop_session_frames(conn: Connection, auth: DeviceAuth, timeout: float) -> list[dict]:
    """WebSocket 发送侧：与长轮询同一条推导路径，只是绑定方式不同。"""
    _, device_id = auth
    listener = hub.subscribe_device(device_id)
    try:
        return wait_for_frames(conn, device_id, timeout)
    finally:
        hub.unsubscribe_device(device_id, listener)


def desktop_heartbeat(conn: Connection, auth: DeviceAuth, data: HeartbeatRequest) -> dict:
    _, device_id = auth
    repository.touch_device(conn, device_id)
    repository.touch_lease(conn, device_id, list(data.active_tasks))
    sweep(conn, device_id)
    frames = pending_frames(conn, device_id)
    conn.commit()
    return {"server_time": _jsonable(datetime.now(UTC)), "policy": SERVER_POLICY, "frames": frames}


def desktop_presence(conn: Connection, auth: DeviceAuth) -> None:
    """已认证 WebSocket 的 ping/pong 也更新设备在线时间，不依赖新任务事件。"""
    _, device_id = auth
    repository.touch_device(conn, device_id)
    conn.commit()


def desktop_upload_artifact(
    conn: Connection, auth: DeviceAuth, task_id: UUID, data: ArtifactUpload
) -> dict:
    """收下桌面传来的图片产物：字节进 media.assets，任务里只留引用与摘要。

    图片不进上行帧——单帧 32 KB 装不下一张截图，硬拆成多片只会让两端各加一层重组。
    """
    user, device_id = auth
    task = repository.get_task(conn, user, task_id)
    if task is None or task["device_id"] != device_id:
        raise HTTPException(404, "任务不存在或不属于本设备")
    try:
        raw = base64.b64decode(data.data_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "图片数据不是有效的 base64") from exc
    try:
        asset_id = media.save_image(conn, user, data.mime, raw)
    except media.InvalidImage as exc:
        raise HTTPException(422, str(exc)) from exc
    name = data.name or "图片"
    row = repository.insert_artifact(
        conn,
        task_id=task["id"],
        user=user,
        kind="image",
        name=name,
        path=data.path,
        mime=data.mime.lower().split(";")[0].strip(),
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        text="",
        truncated=False,
        asset_id=asset_id,
    )
    _record_event(
        conn,
        task,
        "artifact",
        {"kind": "image", "name": name, "artifact_id": str(row["id"]) if row else ""},
        None,
    )
    conn.commit()
    if row:
        hub.publish_task(task["id"], {"event": "delta"})
    return {
        "ok": row is not None,
        "artifact_id": row["id"] if row else None,
        "asset_id": asset_id,
    }


def desktop_frames(conn: Connection, auth: DeviceAuth, data: FramesRequest) -> dict:

    """摄取上行帧。每帧一个效果，靠 (task_id, seq) 幂等，重传不会重复执行或重复入库。

    accepted 与 duplicates 互斥：重传的帧只算重复，不算新摄取，桌面据此判断 outbox 可以截断。
    """
    results = []
    accepted = duplicates = 0
    watermark: dict[str, int] = {}
    for frame in [item.model_dump() for item in data.frames][: protocol.MAX_FRAMES_PER_BATCH]:
        result = _apply_frame(conn, auth, frame)
        results.append(result)
        if result["error"] == "duplicate":
            duplicates += 1
        elif result["ok"]:
            accepted += 1
        if result["task_id"] and result["seq"] is not None:
            watermark[str(result["task_id"])] = result["seq"]
    conn.commit()
    return {
        "results": results,
        "accepted": accepted,
        "duplicates": duplicates,
        "watermark": watermark,
    }


def _result(
    frame: dict, *, ok: bool, error: str = "", state: str = "", seq: int | None = None
) -> dict:
    return {
        "type": frame.get("type", ""),
        "task_id": frame.get("task_id"),
        "ok": ok,
        "error": error,
        "state": state,
        "seq": seq,
    }


def _apply_frame(conn: Connection, auth: DeviceAuth, frame: dict) -> dict:
    user, device_id = auth
    frame_type = frame.get("type", "")
    if int(frame.get("v", protocol.PROTOCOL_VERSION) or 0) > protocol.PROTOCOL_VERSION:
        return _result(frame, ok=False, error="protocol_mismatch")
    if frame_type in {"ack", "pong"}:
        # 接单帧与终态帧本身就是确认，云端不另存下行游标。
        return _result(frame, ok=True)
    if frame_type not in protocol.UPLINK_TYPES:
        return _result(frame, ok=False, error="unknown_type")
    task_id = frame.get("task_id")
    if not task_id:
        return _result(frame, ok=False, error="task_id_required")
    try:
        task_uuid = UUID(str(task_id))
    except ValueError:
        return _result(frame, ok=False, error="task_id_invalid")
    task = repository.get_task(conn, user, task_uuid)
    if task is None or task["device_id"] != device_id:
        return _result(frame, ok=False, error="task_not_found")

    seq = frame.get("seq")
    seq = int(seq) if seq is not None else None
    if seq is not None and seq <= int(task["seq"]):
        return _result(frame, ok=True, error="duplicate", state=task["state"], seq=task["seq"])

    payload = frame.get("payload") or {}
    outcome = _FRAME_HANDLERS[frame_type](conn, task, frame_type, payload, seq)
    if seq is not None:
        repository.advance_watermark(conn, task["id"], seq)
    if outcome.get("event"):
        hub.publish_task(task["id"], {"event": "delta"})
    if outcome.get("state_changed"):
        hub.publish_task(task["id"], {"event": "state"})
    return _result(
        frame,
        ok=outcome.get("ok", True),
        error=outcome.get("error", ""),
        state=outcome.get("state", task["state"]),
        seq=seq,
    )


def _record_event(conn, task, kind: str, payload: dict, seq: int | None) -> dict | None:
    return repository.append_event(
        conn, task_id=task["id"], user=task["user_id"], seq=seq, kind=kind, payload=payload
    )


def _on_accepted(conn, task, frame_type, payload, seq):
    row = repository.claim_task(conn, task["device_id"], task["id"])
    detail = str(payload.get("reason", ""))[:400]
    event = _record_event(conn, task, "state", {"state": "assigned", "detail": detail}, seq)
    state = (row or task)["state"]
    return {"ok": True, "state": state, "event": event, "state_changed": row is not None}


def _on_rejected(conn, task, frame_type, payload, seq):
    reason = str(payload.get("reason_code", "rejected"))
    detail = str(payload.get("reason", "设备拒绝接单"))[:400]
    row = repository.reject_task(conn, task["device_id"], task["id"], reason)
    event = _record_event(conn, task, "log", {"text": detail, "level": "warn"}, seq)
    # 拒单的本意是"这台干不了、改派别的设备"。但用户往往只有一台电脑，
    # 若没有别的在线设备可改派，任务就会永远停在"排队中"——直接落 failed，
    # 手机上立刻看到真实原因（目录没授权、本机没这个 Agent 等）。
    others = [
        device
        for device in repository.list_devices(conn, task["user_id"])
        if device["online"] and str(device["id"]) != str(task["device_id"])
    ]
    if others:
        return {"ok": True, "state": (row or task)["state"], "event": event}
    finished = _finish(conn, task, "failed", {"summary": detail, "error_code": reason}, seq)
    return {
        "ok": True,
        "state": finished.get("state", "failed"),
        "event": event,
        "finish": finished,
    }


def _on_state(conn, task, frame_type, payload, seq):
    target = str(payload.get("state", ""))
    if target in protocol.TERMINAL_STATES:
        return _finish(conn, task, target, payload, seq)
    if target not in protocol.STATE_MACHINE or not protocol.can_transition(task["state"], target):
        return {"ok": False, "error": "invalid_transition", "state": task["state"]}
    row = repository.transition_task(conn, task["id"], target)
    event = _record_event(
        conn, task, "state", {"state": target, "detail": str(payload.get("detail", ""))[:400]}, seq
    )
    return {"ok": True, "state": target, "event": event, "state_changed": row is not None}


def _on_progress(conn, task, frame_type, payload, seq):
    event = protocol.clamp_event(payload.get("event") or {})
    if not any(event.get(field) for field in ("text", "name", "path", "meta")):
        event["text"] = str(payload)[: protocol.MAX_EVENT_TEXT]
    row = _record_event(conn, task, event["kind"], event, seq)
    return {
        "ok": True,
        "state": task["state"],
        "event": row,
        "error": "" if row else "duplicate",
    }


def _on_usage(conn, task, frame_type, payload, seq):
    event = _record_event(
        conn,
        task,
        "usage",
        {
            "input_tokens": int(payload.get("input_tokens") or 0),
            "output_tokens": int(payload.get("output_tokens") or 0),
            "model": str(payload.get("model", ""))[:60],
            "cost_usd": payload.get("cost_usd"),
        },
        seq,
    )
    return {"ok": True, "state": task["state"], "event": event}


def _on_artifact(conn, task, frame_type, payload, seq):
    kind = str(payload.get("kind", "file"))
    if kind not in {"diff", "file", "log", "report", "patch"}:
        kind = "file"
    raw = str(payload.get("text", ""))
    text = raw[: 256 * 1024]
    size = int(payload.get("size") or len(raw.encode()))
    row = repository.insert_artifact(
        conn,
        task_id=task["id"],
        user=task["user_id"],
        kind=kind,
        name=str(payload.get("name", "")),
        path=str(payload.get("path", "")),
        mime=str(payload.get("mime", "text/plain")),
        size=size,
        sha256=str(payload.get("sha256", "")),
        text=text,
        truncated=bool(payload.get("truncated")) or len(raw) > len(text),
    )
    event = _record_event(
        conn,
        task,
        "artifact",
        {
            "kind": kind,
            "name": str(payload.get("name", "")),
            "artifact_id": str(row["id"]) if row else "",
            "size": size,
        },
        seq,
    )
    return {"ok": True, "state": task["state"], "event": event}


def _on_done(conn, task, frame_type, payload, seq):
    return _finish(conn, task, "succeeded", payload, seq)


def _on_error(conn, task, frame_type, payload, seq):
    return _finish(
        conn,
        task,
        "failed",
        {"summary": str(payload.get("message", "")), "exit_code": payload.get("exit_code")},
        seq,
        error_code=str(payload.get("code", "agent_error")),
    )


def _finish(conn, task, state, payload, seq, *, error_code: str = ""):
    if not protocol.can_transition(task["state"], state):
        return {"ok": False, "error": "invalid_transition", "state": task["state"]}
    summary = str(payload.get("summary", ""))[:4000]
    row = repository.finish_task(
        conn,
        task["id"],
        state=state,
        summary=summary,
        exit_code=payload.get("exit_code"),
        error_code=error_code or str(payload.get("error_code", "")),
        session_ref=str(payload.get("session_ref", "")),
    )
    kind = "error" if state in {"failed", "expired"} else "state"
    event = _record_event(
        conn,
        task,
        kind,
        {
            "state": state,
            "text": summary[: protocol.MAX_EVENT_TEXT],
            "exit_code": payload.get("exit_code"),
        },
        seq,
    )
    return {
        "ok": True,
        "state": (row or task)["state"],
        "event": event,
        "state_changed": row is not None,
    }


_FRAME_HANDLERS = {
    "task.accepted": _on_accepted,
    "task.rejected": _on_rejected,
    "task.state": _on_state,
    "task.progress": _on_progress,
    "task.usage": _on_usage,
    "task.artifact": _on_artifact,
    "task.done": _on_done,
    "task.error": _on_error,
}


# ------------------------------------------------------------------ 秘书侧（agent 模块）素材
def task_event_sample(conn: Connection, user: UUID, task_id: UUID) -> dict:
    """交我衡总结/汇报用的紧凑素材：全量事件按 kind 采样，产物只留清单不正文。

    事件全文与产物正文留在手机详情页；这里返回的体量与事件总数无关，
    保证"海量事件"不会原样灌进模型上下文（docs/tasks/agent-supervisor.md §3.7）。
    """
    task = require_task(conn, user, task_id)
    rows: list[dict] = []
    cursor = 0
    while len(rows) < protocol.MAX_EVENTS_PER_TASK:
        page = repository.list_events(conn, user=user, task_id=task_id, after=cursor, limit=500)
        if not page:
            break
        rows.extend(page)
        cursor = page[-1]["id"]
    artifacts = repository.list_artifacts(conn, user=user, task_id=task_id)
    conn.commit()
    sample = protocol.sample_events(rows)
    # 产物以产物表为准（比事件里的 artifact 提醒多出 size/truncated，且不含正文）。
    sample["artifacts"] = [
        {
            "kind": row["kind"],
            "name": row["name"],
            "path": row["path"],
            "size": row["size"],
            "truncated": row["truncated"],
        }
        for row in artifacts
    ]
    return {"task": task_view(task), "sample": sample}


# ------------------------------------------------------------------ 手机端事件流
def stream_task_events(conn: Connection, user: UUID, task: dict, *, cursor: int, wait: float):
    """NDJSON：meta → (delta|state|waiting)* → done，与 agent 流同一套词，客户端复用传输层。

    事件只从库里读、按 id 单调推进，hub 仅作叫醒信号，所以重复订阅不丢也不重。
    等待前先 commit，避免把空闲事务挂在流上。
    """
    yield _line("meta", task=task_view(task))
    if task["state"] in protocol.TERMINAL_STATES:
        yield _line("done", task=task_view(task))
        return

    listener = hub.subscribe_task(task["id"])
    deadline = time.monotonic() + min(max(wait, 0.0), 300.0)
    try:
        while True:
            rows = repository.list_events(
                conn, user=user, task_id=task["id"], after=cursor, limit=200
            )
            if rows:
                conn.commit()
                for row in rows:
                    cursor = row["id"]
                    yield _line("delta", data=event_view(row))
                continue
            current = repository.get_task(conn, user, task["id"])
            conn.commit()
            if current is None or current["state"] in protocol.TERMINAL_STATES:
                yield _line("done", task=task_view(current) if current else {})
                return
            if time.monotonic() >= deadline:
                yield _line("waiting", cursor=cursor, state=current["state"])
                return
            hub.wait_task(task["id"], min(2.0, max(0.0, deadline - time.monotonic())))
    finally:
        hub.unsubscribe_task(task["id"], listener)
