"""桌面连通器的接口模型（契约源，导出到 packages/contracts）。"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

EventKind = Literal[
    "state",
    "message",
    "reasoning_summary",
    "tool_call",
    "tool_output",
    "file_change",
    "usage",
    "artifact",
    "question",
    "answer",
    "error",
    "log",
    "decision",
]
TaskState = Literal[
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
DeviceState = Literal["paired", "online", "offline", "revoked"]
AgentId = Literal["codex", "claude", "qoder", "codebuddy", "shell", "mock"]


class DeviceAgent(BaseModel):
    """设备自报的一个 Agent 能力；id 是协议标识，label 给人看。"""

    id: str = Field(min_length=1, max_length=40)
    label: str = Field(default="", max_length=60)
    available: bool = True
    version: str = Field(default="", max_length=40)
    capabilities: list[str] = Field(default_factory=list, max_length=20)
    models: list[str] = Field(default_factory=list, max_length=20)
    default_workdir: str = Field(default="", max_length=500)


class DeviceInfo(BaseModel):
    id: UUID
    name: str
    platform: str
    connector_version: str
    state: DeviceState
    online: bool
    agents: list[DeviceAgent] = Field(default_factory=list)
    policy: dict[str, Any] = Field(default_factory=dict)
    last_seen_at: datetime | None = None
    paired_at: datetime


class PairCodeInput(BaseModel):
    """手机为将要配对的设备起个名字。"""

    device_name: str = Field(default="", max_length=60)


class PairCode(BaseModel):
    code: str
    expires_at: datetime
    ttl_seconds: int
    transport_hint: str = ""


class DeviceRename(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class BridgeTaskCreate(BaseModel):
    """指派一次桌面执行。前缀 bridge 避免与 planning 的 TaskCreate 在契约里撞名。"""

    device_id: UUID
    agent: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=1, max_length=8000)
    workdir: str = Field(default="", max_length=500)
    permission_mode: Literal["auto", "ask"] = "auto"
    origin: Literal["manual", "todo", "agent"] = "manual"
    origin_ref: UUID | None = None
    model_role: Literal["strong", "standard", "multimodal"] | None = None
    idempotency_key: str | None = Field(default=None, max_length=80)
    todo_id: UUID | None = None


class TaskRun(BaseModel):
    id: UUID
    device_id: UUID
    agent: str
    title: str
    prompt: str
    state: TaskState
    origin: Literal["manual", "todo", "agent"]
    origin_ref: UUID | None = None
    workdir: str
    permission_mode: Literal["auto", "ask"]
    model_role: str | None = None
    seq: int
    attempt: int
    result_summary: str
    exit_code: int | None = None
    error_code: str
    session_ref: str
    created_at: datetime
    assigned_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancel_requested_at: datetime | None = None
    lease_expires_at: datetime | None = None


class TaskEvent(BaseModel):
    """进度事件。id 是手机端游标（云端单调），seq 是桌面端游标。"""

    id: int
    seq: int | None = None
    kind: EventKind
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


ArtifactKind = Literal["diff", "file", "log", "report", "patch", "image"]


class TaskArtifact(BaseModel):
    id: UUID
    kind: ArtifactKind
    name: str
    path: str
    mime: str
    size: int
    sha256: str
    text: str
    truncated: bool
    # 图片这类二进制产物走 media.assets，这里只带引用；文本产物为 None。
    asset_id: UUID | None = None
    created_at: datetime


class ArtifactUpload(BaseModel):
    """桌面把一次生成的图片原样传上来：字节走 base64，与 /agent/images 同一套传输约定。"""

    name: str = Field(default="", max_length=200)
    path: str = Field(default="", max_length=500)
    mime: str = Field(default="image/png", max_length=80)
    data_base64: str = Field(min_length=1)


class ArtifactUploadResult(BaseModel):
    ok: bool
    artifact_id: UUID | None = None
    asset_id: UUID | None = None


class ArtifactImage(BaseModel):
    """手机端回读产物图片的字节。"""

    mime_type: str
    data_base64: str


class TaskLink(BaseModel):
    kind: Literal["todo", "event", "suggestion"]
    ref_id: UUID


class BridgeTodoLink(BaseModel):
    todo_id: UUID


class BridgeAcceptResult(BaseModel):
    todo_id: UUID
    version: int = Field(ge=1)


class BridgeLinkedTodo(BaseModel):
    id: UUID
    title: str
    status: str
    version: int
    accepted: bool = False


class BridgeTaskDetail(BaseModel):
    task: TaskRun
    events: list[TaskEvent] = Field(default_factory=list)
    artifacts: list[TaskArtifact] = Field(default_factory=list)
    links: list[TaskLink] = Field(default_factory=list)
    next_cursor: int
    todos: list[BridgeLinkedTodo] = Field(default_factory=list)


class TaskEventsPage(BaseModel):
    events: list[TaskEvent] = Field(default_factory=list)
    next_cursor: int


class TaskStreamRequest(BaseModel):
    """手机端订阅任务进度：先补齐 cursor 之后的事件，再等待新事件。"""

    cursor: int = Field(default=0, ge=0)
    wait_seconds: float = Field(default=60.0, ge=1, le=300)


class TaskInputRequest(BaseModel):
    """运行中追加指令；任务已结束时应改为重新指派。"""

    text: str = Field(min_length=1, max_length=4000)


class TaskDecisionRequest(BaseModel):
    """远程审批的一句话理由；不填则由服务端写明是手机端表的态。"""

    reason: str = Field(default="", max_length=200)


class BridgeStatus(BaseModel):
    """手机端一处聚合状态：设备在线数与进行中任务数。"""

    devices: int
    online_devices: int
    active_tasks: int
    protocol_version: int


class Frame(BaseModel):
    """跨端帧信封。字段固定，语义由 type 决定（见 domain/protocol.py）。"""

    v: int = 1
    type: str
    id: str = Field(default="", max_length=80)
    ts: datetime | None = None
    task_id: UUID | None = None
    seq: int | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class PairRequest(BaseModel):
    """桌面用配对码换取设备令牌（令牌只出现这一次）。"""

    code: str = Field(min_length=4, max_length=16)
    device_name: str = Field(min_length=1, max_length=60)
    platform: str = Field(default="", max_length=60)
    connector_version: str = Field(default="", max_length=40)
    agents: list[DeviceAgent] = Field(default_factory=list, max_length=20)
    policy: dict[str, Any] = Field(default_factory=dict)


class DeviceRegister(BaseModel):
    """桌面用账号会话直接绑定设备：免配对码，令牌同样只出现这一次。

    与配对码殊途同归——最终都是 insert_device + 一次性令牌；区别只是身份证明
    是「用户会话」而不是「手机出示的一次性码」。
    """

    device_name: str = Field(min_length=1, max_length=60)
    platform: str = Field(default="", max_length=60)
    connector_version: str = Field(default="", max_length=40)
    agents: list[DeviceAgent] = Field(default_factory=list, max_length=20)
    policy: dict[str, Any] = Field(default_factory=dict)


class PairResponse(BaseModel):
    device_id: UUID
    token: str
    policy: dict[str, Any]
    server_time: datetime


class HelloRequest(BaseModel):
    device_name: str = Field(default="", max_length=60)
    platform: str = Field(default="", max_length=60)
    connector_version: str = Field(default="", max_length=40)
    agents: list[DeviceAgent] = Field(default_factory=list, max_length=20)
    policy: dict[str, Any] = Field(default_factory=dict)
    active_tasks: list[UUID] = Field(default_factory=list, max_length=64)


class HelloResponse(BaseModel):
    device_id: UUID
    policy: dict[str, Any]
    server_time: datetime
    frames: list[Frame] = Field(default_factory=list)


class AgentsRequest(BaseModel):
    agents: list[DeviceAgent] = Field(min_length=1, max_length=20)
    policy: dict[str, Any] = Field(default_factory=dict)


class AgentsResponse(BaseModel):
    ok: bool
    policy: dict[str, Any] = Field(default_factory=dict)


class PollResponse(BaseModel):
    frames: list[Frame] = Field(default_factory=list)
    server_time: datetime


class FramesRequest(BaseModel):
    frames: list[Frame] = Field(min_length=1, max_length=200)


class FrameResult(BaseModel):
    type: str
    task_id: UUID | None = None
    ok: bool
    state: str = ""
    error: str = ""
    seq: int | None = None


class FramesResponse(BaseModel):
    results: list[FrameResult] = Field(default_factory=list)
    accepted: int
    duplicates: int
    watermark: dict[str, int] = Field(default_factory=dict)


class HeartbeatRequest(BaseModel):
    active_tasks: list[UUID] = Field(default_factory=list, max_length=64)


class HeartbeatResponse(BaseModel):
    server_time: datetime
    policy: dict[str, Any]
    frames: list[Frame] = Field(default_factory=list)
