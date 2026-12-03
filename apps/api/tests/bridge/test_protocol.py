"""协议纯规则的单测：状态机、帧 ID 稳定性与事件截断，不碰数据库与 Web。"""

import pytest

from app.modules.bridge.application import service
from app.modules.bridge.domain import protocol


def task(**overrides) -> dict:
    base = {
        "id": "11111111-1111-1111-1111-111111111111",
        "title": "重构登录页",
        "prompt": "把表单拆成组件",
        "agent": "codex",
        "workdir": "D:/project/demo",
        "permission_mode": "ask",
        "model_role": None,
        "origin": "todo",
        "attempt": 1,
    }
    return {**base, **overrides}


def test_terminal_states_never_go_backwards():
    for terminal in protocol.TERMINAL_STATES:
        assert protocol.can_transition(terminal, "running") is False
        assert protocol.can_transition(terminal, terminal) is True
    assert protocol.can_transition("queued", "running") is True
    assert protocol.can_transition("queued", "awaiting_input") is False
    assert protocol.can_transition("running", "awaiting_input") is True
    assert protocol.can_transition("awaiting_input", "running") is True


def test_downlink_frame_ids_are_stable_so_redelivery_is_harmless():
    first = protocol.task_new_frame(task())
    again = protocol.task_new_frame(task())
    assert first["id"] == again["id"]
    # 重试是新一次尝试，帧 ID 必须不同，否则会被桌面的去重窗口吞掉。
    assert protocol.task_new_frame(task(attempt=2))["id"] != first["id"]
    left = protocol.task_input_frame(first["task_id"], 7, "再加一个测试")
    right = protocol.task_input_frame(first["task_id"], 8, "再加一个测试")
    assert left["id"] != right["id"]
    assert left["payload"]["text"] == "再加一个测试"


def test_every_uplink_type_has_a_handler():
    handled = set(service._FRAME_HANDLERS)
    assert handled | {"ack", "pong"} == protocol.UPLINK_TYPES


def test_clamp_event_keeps_semantics_and_bounds_size():
    event = protocol.clamp_event(
        {
            "kind": "shell_chunk",
            "text": "x" * (protocol.MAX_EVENT_TEXT + 500),
            "meta": {f"k{i}": "v" * 200 for i in range(300)},
        }
    )
    assert event["kind"] == "log"
    assert event["original_kind"] == "shell_chunk"
    assert len(event["text"]) == protocol.MAX_EVENT_TEXT
    assert event["meta"]["omitted"] is True
    assert event["truncated"] is True

    kept = protocol.clamp_event({"kind": "tool_call", "name": "apply_patch", "text": "短"})
    assert kept["kind"] == "tool_call"
    assert "truncated" not in kept


@pytest.mark.parametrize("frame_type", sorted(protocol.DOWNLINK_TYPES | protocol.UPLINK_TYPES))
def test_frame_envelope_is_fixed(frame_type):
    frame = protocol.build_frame(frame_type, frame_id="x", task_id=None, seq=3, payload={"a": 1})
    assert set(frame) == {"v", "type", "id", "task_id", "seq", "payload"}
    assert frame["v"] == protocol.PROTOCOL_VERSION
    assert frame["task_id"] is None


def _reject_fixture(monkeypatch, devices):
    """拒单处理的纯逻辑夹具：仓库层与 _finish 全部打桩，只看分支走向。"""
    monkeypatch.setattr(service.repository, "reject_task", lambda *a, **k: None)
    monkeypatch.setattr(service.repository, "list_devices", lambda conn, user: devices)
    monkeypatch.setattr(service, "_record_event", lambda *a, **k: {"seq": 1})
    calls = {}

    def fake_finish(conn, task_row, state, payload, seq, *, error_code=""):
        calls["state"] = state
        calls["error_code"] = payload.get("error_code")
        return {"ok": True, "state": state}

    monkeypatch.setattr(service, "_finish", fake_finish)
    return calls


def test_rejection_finishes_when_no_other_device_can_take_it(monkeypatch):
    calls = _reject_fixture(monkeypatch, [{"id": "dev-1", "online": True}])
    row = task(user_id="u-1", device_id="dev-1", state="queued")
    result = service._on_rejected(
        None,
        row,
        "task.rejected",
        {"reason_code": "workdir_not_allowed", "reason": "D:/x 不在白名单"},
        1,
    )
    # 用户只有这一台电脑：拒单不能让它永远"排队中"，必须立刻落 failed 并带回原因。
    assert result["state"] == "failed"
    assert calls == {"state": "failed", "error_code": "workdir_not_allowed"}


def test_rejection_stays_queued_when_another_device_is_online(monkeypatch):
    calls = _reject_fixture(
        monkeypatch,
        [
            {"id": "dev-1", "online": True},
            {"id": "dev-2", "online": True},
        ],
    )
    row = task(user_id="u-1", device_id="dev-1", state="queued")
    result = service._on_rejected(
        None, row, "task.rejected", {"reason_code": "agent_unavailable"}, 1
    )
    # 还有别的在线设备：保持 queued，交给改派。
    assert result["state"] == "queued"
    assert calls == {}


def event(kind, seq, **payload) -> dict:
    return {"id": seq, "seq": seq, "kind": kind, "payload": payload}


def test_sample_keeps_key_facts_and_collapses_noise():
    rows = [
        event("state", 1, state="queued", detail="由待办指派"),
        event("state", 2, state="queued", detail="重复状态不重复占位"),
        event("state", 3, state="running", detail="桌面已确认"),
        event("tool_call", 4, name="apply_patch", text="x" * 50),
        event("tool_output", 5, text="chunk-1"),
        event("tool_output", 6, text="chunk-2"),
        event("tool_output", 7, text="chunk-3"),
        event("file_change", 8, path="src/a.py"),
        event("file_change", 9, path="src/a.py"),
        event("file_change", 10, path="src/b.py"),
        event("message", 11, text="第一段回答"),
        event("answer", 12, text="用户追加", source="user"),
        event("message", 13, text="最终回答"),
        event("question", 14, text="要不要删掉旧目录？"),
        event("usage", 15, input_tokens=100, output_tokens=50, model="demo"),
        event("state", 16, state="succeeded", detail=""),
    ]
    sample = protocol.sample_events(rows)
    assert sample["event_count"] == 16
    assert sample["kinds"]["tool_output"] == 3
    # 连续相同状态合并，状态迁移全程可读。
    assert [s["state"] for s in sample["states"]] == ["queued", "running", "succeeded"]
    # tool_output 只留尾部与计数：样本不足上限时全保留。
    assert sample["tool_outputs"]["count"] == 3
    assert sample["tool_outputs"]["last"] == ["chunk-1", "chunk-2", "chunk-3"]
    # 文件变更去重路径，计数不丢。
    assert sample["file_changes"]["count"] == 3
    assert sample["file_changes"]["paths"] == ["src/a.py", "src/b.py"]
    # 消息保留来源：Agent 的回答与用户追加的指令能区分。
    assert [(m["source"], m["text"]) for m in sample["messages"]] == [
        ("agent", "第一段回答"),
        ("user", "用户追加"),
        ("agent", "最终回答"),
    ]
    assert sample["questions"] == ["要不要删掉旧目录？"]
    assert sample["usage_last"]["input_tokens"] == 100


def test_sample_never_grows_with_event_count():
    """海量事件的素材体量必须有界：这是「不把 tool_output 灌进上下文」的保证。"""
    rows = [event("tool_output", i, text="x" * 2000) for i in range(3000)]
    rows += [event("tool_call", 3001, name=f"tool-{i}") for i in range(3000)]
    rows += [event("log", 6001, text="y" * 2000) for i in range(3000)]
    sample = protocol.sample_events(rows)
    assert sample["tool_outputs"]["count"] == 3000
    assert len(sample["tool_outputs"]["last"]) == protocol.SAMPLE_TOOL_OUTPUTS
    assert len(sample["tool_calls"]["first"]) == protocol.SAMPLE_TOOL_CALLS
    assert len(sample["tool_calls"]["last"]) == protocol.SAMPLE_TOOL_CALLS
    assert len(sample["logs"]["last"]) == protocol.SAMPLE_LOGS
    total_chars = sum(len(item) for item in sample["tool_outputs"]["last"])
    assert total_chars <= protocol.SAMPLE_TOOL_OUTPUTS * protocol.SAMPLE_TEXT_CHARS


def test_sample_reports_errors_decisions_and_empty_input():
    sample = protocol.sample_events(
        [
            event("error", 1, code="workdir_not_allowed", text="目录没授权"),
            event("decision", 2, approved=True, reason="手机端已批准"),
        ]
    )
    assert sample["errors"][0]["code"] == "workdir_not_allowed"
    assert sample["decisions"][0]["approved"] is True
    empty = protocol.sample_events([])
    assert empty["event_count"] == 0 and empty["states"] == [] and empty["kinds"] == {}


def test_task_event_sample_serves_compact_material_without_artifact_text(monkeypatch):
    """秘书素材：事件按页读完、产物取自产物表且不带正文、任务视图可读。"""

    def fake_list_events(conn, *, user, task_id, after, limit):
        if after >= 1000:
            return []
        return [event("tool_output", after + i, text="x" * 100) for i in range(limit)]

    monkeypatch.setattr(service.repository, "list_events", fake_list_events)
    monkeypatch.setattr(
        service.repository,
        "list_artifacts",
        lambda conn, *, user, task_id, limit=50: [
            {
                "kind": "diff",
                "name": "login.patch",
                "path": "D:/w/login.patch",
                "mime": "text/plain",
                "size": 1024,
                "sha256": "abc",
                "text": "很长很长的 diff 正文",
                "truncated": False,
                "created_at": "2026-11-19T09:00:00",
            }
        ],
    )
    monkeypatch.setattr(
        service,
        "require_task",
        lambda conn, user, task_id: task(id=task_id, state="succeeded"),
    )
    conn = type("_Conn", (), {"commit": lambda self: None})()
    result = service.task_event_sample(conn, "u-1", "t-1")
    assert result["task"]["title"] == "重构登录页"
    artifact = result["sample"]["artifacts"][0]
    # 产物只留清单字段：diff 正文留在详情页，不进模型上下文。
    assert artifact["name"] == "login.patch" and artifact["size"] == 1024
    assert "text" not in artifact and "很长很长的 diff 正文" not in str(result)
    assert result["sample"]["event_count"] > 0
