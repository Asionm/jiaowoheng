"""桌面连通器侧接口：设备令牌鉴权 + WebSocket 主绑定 + HTTP 长轮询回退。

设备令牌与用户会话 Cookie 完全隔离：这里只认 Bearer 令牌（WebSocket 握手放在
Sec-WebSocket-Protocol 的 bearer.<token> 里），身份由令牌反查，不信自报的 device_id，
也读不到用户业务数据。令牌不进 URL——查询串会被反代访问日志记下来。

下行帧一律从库里推导（见 application/service.pending_frames），重复投递由桌面按帧 id
去重，所以服务端不需要维护下行游标；上行帧的逐帧结果在 HTTP 上就是响应体，在 WebSocket
上是 result 帧，桌面据此截断本地 outbox。
"""

import asyncio
import functools
import json
from collections import deque
from typing import Annotated, Any, Callable
from uuid import UUID

import psycopg
from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from psycopg.rows import dict_row
from pydantic import ValidationError

from app.core.config import settings
from app.core.db import connection
from app.modules.bridge.application import service
from app.modules.bridge.domain import protocol
from app.modules.bridge.domain.models import (
    AgentsRequest,
    AgentsResponse,
    ArtifactUpload,
    ArtifactUploadResult,
    FramesRequest,
    FramesResponse,
    HeartbeatRequest,
    HeartbeatResponse,
    HelloRequest,
    HelloResponse,
    PairRequest,
    PairResponse,
    PollResponse,
)

router = APIRouter(prefix="/bridge/desktop", tags=["bridge-desktop"])
DB = Annotated[psycopg.Connection, Depends(connection)]

# WebSocket 关闭码：4401 令牌无效，4400 首帧不是 hello，4009 帧过大，1008 协议滥用。
CLOSE_UNAUTHORIZED = 4401
CLOSE_HANDSHAKE_REQUIRED = 4400
CLOSE_FRAME_TOO_LARGE = 4009
CLOSE_PROTOCOL_ERROR = 1008


def _bearer(authorization: Annotated[str | None, Header()] = None) -> str:
    # 缺头也返回 401：设备端把 422 读成"请求写错了"，会漏掉真正需要重新配对的信号。
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "缺少设备令牌")
    return authorization.partition(" ")[2].strip()


def device_auth(conn: DB, token: Annotated[str, Depends(_bearer)]) -> service.DeviceAuth:
    return service.authenticate_device(conn, token)


Auth = Annotated[service.DeviceAuth, Depends(device_auth)]


def _addr(request: Request) -> str:
    client = request.client
    return client.host if client else ""


# ------------------------------------------------------------------ 配对与握手
@router.post("/pair", response_model=PairResponse, operation_id="pairBridgeDesktop")
def pair(data: PairRequest, request: Request, conn: DB):
    """一次性配对码换设备令牌；这是设备侧唯一不需要令牌的接口。"""
    return service.pair_desktop(conn, data, remote_addr=_addr(request))


@router.post("/hello", response_model=HelloResponse, operation_id="bridgeDesktopHello")
def hello(data: HelloRequest, request: Request, conn: DB, auth: Auth):
    """HTTP 绑定的握手：上报能力与本机策略快照，拿回策略与待补发帧。"""
    return service.desktop_hello(conn, auth, data, remote_addr=_addr(request))


@router.post("/agents", response_model=AgentsResponse, operation_id="syncBridgeDesktopAgents")
def agents(data: AgentsRequest, conn: DB, auth: Auth):
    return service.desktop_agents(conn, auth, data)


@router.get("/poll", response_model=PollResponse, operation_id="pollBridgeDesktop")
def poll(
    conn: DB,
    auth: Auth,
    wait: Annotated[float, Query(ge=0, le=protocol.POLL_WAIT_MAX_SECONDS)] = 25,
):
    """长轮询下行。等待时不持有事务，代理超时按 wait 秒配置。"""
    return service.desktop_poll(conn, auth, wait)


@router.post("/events", response_model=FramesResponse, operation_id="pushBridgeDesktopEvents")
def events(data: FramesRequest, conn: DB, auth: Auth):
    """批量上行帧。返回逐帧结果与 seq 水位，桌面据此截断 outbox。"""
    return service.desktop_frames(conn, auth, data)


@router.post(
    "/tasks/{task_id}/artifacts",
    response_model=ArtifactUploadResult,
    operation_id="uploadBridgeDesktopArtifact",
)
def upload_artifact(task_id: UUID, data: ArtifactUpload, conn: DB, auth: Auth):
    """图片这类二进制产物单独上传：一帧装不下，也不必挤进帧协议里。"""
    return service.desktop_upload_artifact(conn, auth, task_id, data)


@router.post("/heartbeat", response_model=HeartbeatResponse, operation_id="heartbeatBridgeDesktop")
def heartbeat(data: HeartbeatRequest, conn: DB, auth: Auth):
    """回退绑定下的租约续期；顺带捎上待下发帧，省一次往返。"""
    return service.desktop_heartbeat(conn, auth, data)


# ------------------------------------------------------------------ WebSocket 主绑定
@router.websocket("/ws")
async def session(websocket: WebSocket):
    subprotocols = _subprotocol_list(websocket)
    token = _ws_token(subprotocols, websocket.headers.get("authorization"))
    preferred = protocol.WS_SUBPROTOCOL if protocol.WS_SUBPROTOCOL in subprotocols else None
    # 先 accept 再关闭，客户端才能读到自定义关闭码；裸 403 只能告诉排障的人"连不上"。
    await websocket.accept(subprotocol=preferred)
    if not token:
        await _close(websocket, CLOSE_UNAUTHORIZED, "missing device token")
        return
    auth = await run_in_threadpool(_authenticate, token)
    if auth is None:
        await _close(websocket, CLOSE_UNAUTHORIZED, "device token invalid or revoked")
        return
    handshake = await _wait_hello(websocket)
    if handshake is None:
        await _close(websocket, CLOSE_HANDSHAKE_REQUIRED, "first frame must be hello")
        return
    try:
        hello_data = HelloRequest.model_validate(handshake.get("payload") or {})
    except ValidationError:
        await _close(websocket, CLOSE_HANDSHAKE_REQUIRED, "invalid hello payload")
        return

    opened = await run_in_threadpool(
        functools.partial(
            _one_shot,
            service.desktop_open_session,
            auth,
            hello_data,
            transport="websocket",
            remote_addr=_ws_addr(websocket),
        )
    )
    state = _SessionState()
    await _send(websocket, protocol.hello_ok_frame(opened["device_id"], _hello_payload(opened)))
    # 握手时补发的帧也要登记，否则发送循环会在下一次推导时原样重发一遍。
    await _send_many(websocket, state.take(opened["frames"]))

    reader = _DB()
    writer = _DB()
    pumps = {
        asyncio.create_task(_read_frames(websocket, auth, reader, state)),
        asyncio.create_task(_write_frames(websocket, auth, writer, state)),
    }
    try:
        _, pending = await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        await run_in_threadpool(
            functools.partial(
                _one_shot,
                service.desktop_close_session,
                auth,
                opened["connection_id"],
                state.reason,
            )
        )
        await reader.close()
        await writer.close()
        await _close(websocket, 1000, state.reason)


class _SessionState:
    """一次会话内的下行帧去重：同一帧不重复推，重连后的新会话才重新推导补发。"""

    def __init__(self, keep: int = 512) -> None:
        self.reason = "disconnect"
        self._sent: set[str] = set()
        self._order: deque[str] = deque(maxlen=keep)

    def take(self, frames: list[dict]) -> list[dict]:
        fresh = []
        for frame in frames:
            frame_id = str(frame.get("id", ""))
            if not frame_id or frame_id in self._sent:
                continue
            self._remember(frame_id)
            fresh.append(frame)
        return fresh

    def _remember(self, frame_id: str) -> None:
        if len(self._order) == self._order.maxlen:
            self._sent.discard(self._order[0])
        self._order.append(frame_id)
        self._sent.add(frame_id)


async def _read_frames(websocket: WebSocket, auth: service.DeviceAuth, db: "_DB", state) -> None:
    try:
        while True:
            text = await websocket.receive_text()
            if len(text.encode()) > protocol.MAX_FRAME_BYTES:
                state.reason = "frame too large"
                await _close(websocket, CLOSE_FRAME_TOO_LARGE, "frame too large")
                return
            frames = _parse_frames(text)
            if frames is None:
                state.reason = "malformed json"
                await _close(websocket, CLOSE_PROTOCOL_ERROR, "malformed frame")
                return
            for outcome in await _dispatch(auth, db, frames):
                await _send(websocket, outcome)
    except WebSocketDisconnect:
        state.reason = "client closed"
    except RuntimeError:
        state.reason = "connection lost"


async def _dispatch(auth: service.DeviceAuth, db: "_DB", frames: list[dict]) -> list[dict]:
    """设备级控制帧就地应答，任务帧交给摄取用例并把结果回给桌面。"""
    outcomes: list[dict] = []
    task_frames = []
    for frame in frames:
        frame_type = str(frame.get("type", ""))
        if frame_type == "hello":
            # 会话中途重发 hello 无意义：连接已认证，能力变化走 agents.sync。
            outcomes.append(_result_frame(frame, ok=True, error="ignored_hello"))
        elif frame_type == "agents.sync":
            outcomes.append(await _agents_sync(auth, db, frame))
        elif frame_type in {"ping", "pong"}:
            await db.call(service.desktop_presence, auth)
            if frame_type == "ping":
                outcomes.append(
                    protocol.build_frame("pong", frame_id=f"pong:{frame.get('id', '')}")
                )
        elif frame_type in protocol.UPLINK_TYPES:
            task_frames.append(frame)
        else:
            outcomes.append(_result_frame(frame, ok=False, error="unknown_type"))
    if task_frames:
        outcomes.append(await _ingest(auth, db, task_frames))
    return outcomes


async def _agents_sync(auth: service.DeviceAuth, db: "_DB", frame: dict) -> dict:
    try:
        data = AgentsRequest.model_validate(frame.get("payload") or {})
    except ValidationError as exc:
        return _result_frame(frame, ok=False, error=f"invalid_agents: {exc.errors()[:1]}")
    await db.call(service.desktop_agents, auth, data)
    return _result_frame(frame, ok=True)


async def _ingest(auth: service.DeviceAuth, db: "_DB", frames: list[dict]) -> dict:
    try:
        request = FramesRequest.model_validate({"frames": frames})
    except ValidationError:
        # 单帧不合契约只丢掉这一批并说明原因，不让整条连接反复重连。
        return _result_frame(frames[0], ok=False, error="invalid_frames")
    response = await db.call(service.desktop_frames, auth, request)
    return protocol.build_frame(
        "result",
        frame_id=f"result:{response.get('accepted', 0)}:{response.get('duplicates', 0)}",
        payload=response,
    )


async def _write_frames(websocket: WebSocket, auth: service.DeviceAuth, db: "_DB", state) -> None:
    """发送侧：按库推导待下发帧，空闲时按心跳间隔 ping，靠 pong 或断连发现半开会话。"""
    loop = asyncio.get_running_loop()
    next_ping = loop.time() + protocol.HEARTBEAT_SECONDS
    try:
        while True:
            frames = await db.call(
                service.desktop_session_frames, auth, protocol.SESSION_POLL_SECONDS
            )
            for frame in state.take(frames):
                await _send(websocket, frame)
                if frame.get("type") == "device.revoked":
                    state.reason = "device revoked"
                    return
            now = loop.time()
            if now >= next_ping:
                next_ping = now + protocol.HEARTBEAT_SECONDS
                await _send(websocket, protocol.ping_frame(int(now)))
    except (WebSocketDisconnect, RuntimeError):
        state.reason = "connection lost"


# ------------------------------------------------------------------ 握手与连接工具
def _subprotocol_list(websocket: WebSocket) -> list[str]:
    raw = websocket.headers.get("sec-websocket-protocol", "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def _ws_token(subprotocols: list[str], authorization: str | None) -> str:
    for item in subprotocols:
        if item.startswith("bearer."):
            return item[len("bearer.") :].strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.partition(" ")[2].strip()
    return ""


def _ws_addr(websocket: WebSocket) -> str:
    client = websocket.client
    return client.host if client else ""


def _authenticate(token: str) -> service.DeviceAuth | None:
    """认证用一次独立连接：握手失败也要正常收尾，不能把异常挂在长连接上。"""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        try:
            return service.authenticate_device(conn, token)
        except HTTPException:
            return None


async def _wait_hello(websocket: WebSocket) -> dict | None:
    try:
        text = await asyncio.wait_for(
            websocket.receive_text(), timeout=protocol.HELLO_TIMEOUT_SECONDS
        )
    except (TimeoutError, WebSocketDisconnect, asyncio.TimeoutError):
        return None
    frames = _parse_frames(text)
    if not frames:
        return None
    first = frames[0]
    return first if first.get("type") == "hello" else None


def _parse_frames(text: str) -> list[dict] | None:
    """一条消息可以是单帧，也可以是帧数组；解析失败返回 None 由调用方断连。"""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        return value[: protocol.MAX_FRAMES_PER_BATCH]
    return None


def _result_frame(frame: dict, *, ok: bool, error: str = "") -> dict:
    return protocol.build_frame(
        "result",
        frame_id=f"result:{frame.get('id') or frame.get('type') or 'unknown'}",
        task_id=frame.get("task_id"),
        payload={"results": [_frame_result(frame, ok=ok, error=error)], "ok": ok},
    )


def _frame_result(frame: dict, *, ok: bool, error: str) -> dict:
    return {
        "type": str(frame.get("type", "")),
        "task_id": frame.get("task_id"),
        "ok": ok,
        "error": error,
        "state": "",
        "seq": frame.get("seq"),
    }


def _hello_payload(opened: dict) -> dict:
    return {
        "device_id": opened["device_id"],
        "policy": opened["policy"],
        "server_time": opened["server_time"],
        "protocol_version": protocol.PROTOCOL_VERSION,
    }


async def _send(websocket: WebSocket, frame: dict) -> None:
    await websocket.send_text(json.dumps(frame, ensure_ascii=False, default=str))


async def _send_many(websocket: WebSocket, frames: list[dict]) -> None:
    for frame in frames:
        await _send(websocket, frame)


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason[:120])
    except RuntimeError:
        pass  # 客户端已先断开，关闭是幂等的收尾动作


def _one_shot(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """一次性 DB 调用：用完即还，握手与收尾不长期占用连接。"""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        return fn(conn, *args, **kwargs)


class _DB:
    """每个协程一条连接：psycopg 连接不是线程安全的，收发两条路径不能共用同一条。"""

    def __init__(self) -> None:
        self._conn: psycopg.Connection | None = None

    async def call(self, fn: Callable[..., Any], *args: Any) -> Any:
        if self._conn is None:
            open_connection = functools.partial(
                psycopg.connect, settings.database_url, row_factory=dict_row
            )
            self._conn = await run_in_threadpool(open_connection)
        return await run_in_threadpool(functools.partial(fn, self._conn, *args))

    async def close(self) -> None:
        if self._conn is not None:
            await run_in_threadpool(self._conn.close)
            self._conn = None
