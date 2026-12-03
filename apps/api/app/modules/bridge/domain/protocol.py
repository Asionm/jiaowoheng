"""桌面连通器协议：版本化帧信封、状态机、事件词表与服务端兜底收敛。

这里只放纯规则，不依赖 Web 与数据库；跨端语义的唯一来源。设计说明见
docs/12-desktop-bridge.md §4，取舍理由见 docs/adr/0003-desktop-bridge.md。
"""

from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = 1

# 上行（桌面 → 云）与下行（云 → 桌面）帧类型。
UPLINK_TYPES = {
    "task.accepted",
    "task.rejected",
    "task.state",
    "task.progress",
    "task.usage",
    "task.artifact",
    "task.done",
    "task.error",
    "ack",
    "pong",
}
DOWNLINK_TYPES = {
    "hello.ok",
    "result",
    "task.new",
    "task.input",
    "task.cancel",
    "task.approve",
    "task.deny",
    "agents.resync",
    "device.revoked",
    "ping",
    "pong",
}

# 设备级控制帧（不绑定某个任务）：WebSocket 上与任务帧共用同一信封。
# 保活帧双向可用：服务端 ping → 桌面 pong，桌面 ping → 服务端 pong。
DEVICE_CONTROL_TYPES = {"hello", "agents.sync", "ping", "pong", "ack"}
WS_SUBPROTOCOL = "bridge-v1"
HELLO_TIMEOUT_SECONDS = 10.0
SESSION_POLL_SECONDS = 3.0

# 事件词表：各家 CLI 的流式输出归一化到这里，未知形态降级为 log。
EVENT_KINDS = {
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
}
TEXT_EVENT_FIELDS = ("text", "summary", "detail", "name", "path")

TERMINAL_STATES = {"succeeded", "failed", "cancelled", "expired"}
STATE_MACHINE = {
    "queued": {
        "assigned",
        "awaiting_approval",
        "running",
        "succeeded",
        "failed",
        "cancelled",
        "expired",
    },
    "assigned": {"awaiting_approval", "running", "succeeded", "failed", "cancelled", "expired"},
    "awaiting_approval": {
        "assigned",
        "running",
        "awaiting_input",
        "succeeded",
        "failed",
        "cancelled",
        "expired",
    },
    "running": {"awaiting_input", "succeeded", "failed", "cancelled", "expired"},
    "awaiting_input": {"running", "succeeded", "failed", "cancelled", "expired"},
}

# 服务端兜底上限：桌面已经做过截断，这里只防跑飞或改装过的客户端。
MAX_EVENT_TEXT = 4000
MAX_FRAME_BYTES = 32768
MAX_EVENTS_PER_TASK = 5000
MAX_FRAMES_PER_BATCH = 200

# 秘书侧事件采样上限（sample_events）：一次任务可达数千条事件，
# 交我衡总结/汇报时只拿紧凑素材，全文留在详情页，不进模型上下文。
SAMPLE_TEXT_CHARS = 400
SAMPLE_MESSAGES = 10
SAMPLE_QUESTIONS = 5
SAMPLE_ERRORS = 10
SAMPLE_DECISIONS = 5
SAMPLE_TOOL_CALLS = 5
SAMPLE_TOOL_OUTPUTS = 10
SAMPLE_LOGS = 5
SAMPLE_REASONING = 2
SAMPLE_PATHS = 20

# 连接与租约。
HEARTBEAT_SECONDS = 30
LEASE_SECONDS = 120
ONLINE_WINDOW_SECONDS = 90
POLL_WAIT_MAX_SECONDS = 45
PAIR_CODE_TTL_SECONDS = 600
PAIR_CODE_MAX_ATTEMPTS = 5
PAIR_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
PAIR_CODE_LENGTH = 8

# 保留期（清理留给后续 worker，见 docs/12 §5.1）。
EVENT_RETENTION_DAYS = 90
TASK_RETENTION_DAYS = 365


def new_frame_id(*parts: object) -> str:
    """下行帧 ID 由任务状态派生，重连重复投递时桌面按 ID 去重。"""
    return ":".join(str(part) for part in parts)


def build_frame(
    frame_type: str,
    *,
    frame_id: str,
    task_id: Any = None,
    seq: int | None = None,
    payload: dict | None = None,
) -> dict:
    return {
        "v": PROTOCOL_VERSION,
        "type": frame_type,
        "id": frame_id,
        "task_id": str(task_id) if task_id else None,
        "seq": seq,
        "payload": payload or {},
    }


def task_new_frame(task: dict) -> dict:
    """下行任务帧：只带执行所需的最小字段。"""
    return build_frame(
        "task.new",
        frame_id=new_frame_id(task["id"], "new", task.get("attempt", 1)),
        task_id=task["id"],
        payload={
            "task_id": str(task["id"]),
            "title": task["title"],
            "prompt": task["prompt"],
            "agent": task["agent"],
            "workdir": task.get("workdir", ""),
            "permission_mode": task.get("permission_mode", "auto"),
            "model_role": task.get("model_role"),
            "origin": task.get("origin", "manual"),
            "lease_seconds": LEASE_SECONDS,
            "attempt": task.get("attempt", 1),
        },
    )


def task_cancel_frame(task_id: Any) -> dict:
    return build_frame("task.cancel", frame_id=new_frame_id(task_id, "cancel"), task_id=task_id)


def task_input_frame(task_id: Any, event_id: Any, text: str) -> dict:
    return build_frame(
        "task.input",
        frame_id=new_frame_id(task_id, "input", event_id),
        task_id=task_id,
        payload={"text": text},
    )


def task_decision_frame(task_id: Any, *, approved: bool, reason: str) -> dict:
    """审批下行：帧 ID 只由任务号与表态种类派生，重连重复推导不会被桌面重复执行。"""
    kind = "approve" if approved else "deny"
    return build_frame(
        f"task.{kind}",
        frame_id=new_frame_id(task_id, kind),
        task_id=task_id,
        payload={"reason": reason[:200]},
    )


def device_revoked_frame(device_id: Any) -> dict:
    return build_frame(
        "device.revoked",
        frame_id=new_frame_id(device_id, "revoked"),
        payload={"reason": "用户已吊销该设备，需要重新配对"},
    )


def hello_ok_frame(device_id: Any, payload: dict) -> dict:
    """WebSocket 上对 hello 的确认；HTTP 绑定直接用 JSON 响应体，语义相同。"""
    return build_frame("hello.ok", frame_id=new_frame_id(device_id, "hello.ok"), payload=payload)


def ping_frame(nonce: Any) -> dict:
    return build_frame("ping", frame_id=new_frame_id("ping", nonce))


def can_transition(current: str, target: str) -> bool:
    if current == target:
        return True
    if current in TERMINAL_STATES:
        return False
    return target in STATE_MACHINE.get(current, set())


def clamp_event(event: dict) -> dict:
    """截断文本、收敛未知 kind，保证入库体积可控；不改写语义字段。"""
    clamped = dict(event)
    kind = clamped.get("kind")
    if kind not in EVENT_KINDS:
        clamped["kind"] = "log"
        clamped["original_kind"] = kind if isinstance(kind, str) else ""
    for field in TEXT_EVENT_FIELDS:
        value = clamped.get(field)
        if isinstance(value, str) and len(value) > MAX_EVENT_TEXT:
            clamped[field] = value[:MAX_EVENT_TEXT]
            clamped["truncated"] = True
    meta = clamped.get("meta")
    if isinstance(meta, dict) and _size(meta) > MAX_FRAME_BYTES // 2:
        clamped["meta"] = {"omitted": True, "keys": sorted(meta)[:20]}
        clamped["truncated"] = True
    return clamped


def _size(value: Any) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return MAX_FRAME_BYTES


def _short(payload: dict, *fields: str) -> str:
    for field in fields or TEXT_EVENT_FIELDS:
        value = payload.get(field)
        if isinstance(value, str) and value:
            return value
    return ""


def sample_events(events: list[dict]) -> dict:
    """把一次任务的事件账本压缩成秘书可读素材：关键事实全保留，流水噪音只留尾部。

    规则（docs/tasks/agent-supervisor.md §3.7）：
    state/question/answer/artifact/error/decision 全保留（每条文本截短）；
    tool_call 只留头尾若干个名字；tool_output/log 只留尾部与计数；
    file_change 只留计数与去重路径；usage 只留最后一条。
    输出体量与事件总数无关，重复投喂也不会撑爆模型上下文。
    """
    counts: dict[str, int] = {}
    states: list[dict] = []
    messages: list[dict] = []
    reasoning: list[str] = []
    questions: list[str] = []
    errors: list[dict] = []
    decisions: list[dict] = []
    artifacts: list[dict] = []
    tool_calls: list[str] = []
    tool_outputs: list[str] = []
    logs: list[str] = []
    file_paths: dict[str, None] = {}
    usage_last: dict | None = None

    for row in events:
        kind = row.get("kind")
        payload = row.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {}
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "state":
            entry = {
                "state": str(payload.get("state", "")),
                "detail": _short(payload, "detail")[:SAMPLE_TEXT_CHARS],
            }
            if not states or states[-1]["state"] != entry["state"]:
                states.append(entry)
        elif kind in {"message", "answer"}:
            messages.append(
                {
                    "source": str(payload.get("source", "agent")),
                    "text": _short(payload, "text", "summary")[:SAMPLE_TEXT_CHARS],
                }
            )
        elif kind == "reasoning_summary":
            text = _short(payload, "text", "summary")
            if text:
                reasoning.append(text[:SAMPLE_TEXT_CHARS])
        elif kind == "question":
            questions.append(_short(payload, "text", "summary", "question")[:SAMPLE_TEXT_CHARS])
        elif kind == "error":
            errors.append(
                {
                    "code": str(payload.get("code", "")),
                    "text": _short(payload, "text", "message")[:SAMPLE_TEXT_CHARS],
                }
            )
        elif kind == "decision":
            decisions.append(
                {
                    "approved": bool(payload.get("approved")),
                    "reason": str(payload.get("reason", ""))[:200],
                }
            )
        elif kind == "artifact":
            artifacts.append(
                {
                    "kind": str(payload.get("kind", "")),
                    "name": str(payload.get("name", ""))[:200],
                }
            )
        elif kind == "tool_call":
            tool_calls.append(_short(payload, "name", "text")[:120])
        elif kind == "tool_output":
            tool_outputs.append(_short(payload, "text", "summary")[:SAMPLE_TEXT_CHARS])
        elif kind == "file_change":
            path = _short(payload, "path", "name")
            if path:
                file_paths[path] = None
        elif kind == "usage":
            usage_last = {
                key: payload.get(key)
                for key in ("input_tokens", "output_tokens", "model", "cost_usd")
            }
        else:
            logs.append(_short(payload)[:SAMPLE_TEXT_CHARS])

    return {
        "event_count": len(events),
        "kinds": counts,
        "states": states,
        "messages": messages[-SAMPLE_MESSAGES:],
        "reasoning_tail": reasoning[-SAMPLE_REASONING:],
        "questions": questions[-SAMPLE_QUESTIONS:],
        "errors": errors[-SAMPLE_ERRORS:],
        "decisions": decisions[-SAMPLE_DECISIONS:],
        "artifacts": artifacts,
        "tool_calls": {
            "count": len(tool_calls),
            "first": tool_calls[:SAMPLE_TOOL_CALLS],
            "last": tool_calls[-SAMPLE_TOOL_CALLS:],
        },
        "tool_outputs": {
            "count": len(tool_outputs),
            "last": tool_outputs[-SAMPLE_TOOL_OUTPUTS:],
        },
        "file_changes": {
            "count": counts.get("file_change", 0),
            "paths": list(file_paths)[:SAMPLE_PATHS],
        },
        "usage_last": usage_last,
        "logs": {"count": counts.get("log", 0), "last": logs[-SAMPLE_LOGS:]},
    }
