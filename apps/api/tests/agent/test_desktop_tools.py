"""桌面管家查询工具（M1）：注册、参数校验与素材组装。

不碰数据库：bridge 公开查询全部打桩，验证 agent 侧只吃采样素材、
prompt 全文与产物正文不出现在工具结果里（docs/tasks/agent-supervisor.md §3.4/3.5）。
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.agent.application import tools
from app.modules.bridge.domain import protocol


def validation_error(name, arguments):
    with pytest.raises(HTTPException) as raised:
        tools.validate(name, arguments)
    assert raised.value.status_code == 422
    return raised.value.detail


def make_bridge(monkeypatch, *, rows=None, sample=None):
    """给 tools.bridge 换上桩：status/devices/tasks/task_event_sample 全部可控。"""
    rows = rows if rows is not None else []
    sample = sample or {"event_count": 0, "kinds": {}, "messages": []}
    monkeypatch.setattr(
        tools.bridge,
        "status",
        lambda conn, user: {"devices": 1, "online_devices": 1, "active_tasks": len(rows)},
    )
    monkeypatch.setattr(
        tools.bridge,
        "devices",
        lambda conn, user: [
            {
                "name": "工作电脑",
                "online": True,
                "agents": [{"id": "codebuddy", "available": True}],
                "last_seen_at": "2026-11-19T09:00:00",
            }
        ],
    )
    monkeypatch.setattr(tools.bridge, "tasks", lambda conn, user, **kwargs: rows)
    monkeypatch.setattr(
        tools.bridge,
        "task_event_sample",
        lambda conn, user, task_id: {
            "task": {
                "id": str(task_id),
                "title": "重构登录页",
                "agent": "codebuddy",
                "state": "succeeded",
                "prompt": "很长的 prompt 全文不应出现在结果里",
                "result_summary": "改了三个组件",
            },
            "sample": sample,
        },
    )


def task_row(state="succeeded", **overrides):
    base = {
        "id": "22222222-2222-2222-2222-222222222222",
        "title": "重构登录页",
        "agent": "codebuddy",
        "state": state,
        "device_id": "dev-1",
        "origin": "todo",
        "prompt": "不要把 prompt 带回聊天",
        "result_summary": "改了三个组件",
        "error_code": None,
        "exit_code": 0,
        "created_at": "2026-11-19T09:00:00",
        "started_at": "2026-11-19T09:00:01",
        "finished_at": "2026-11-19T09:03:00",
    }
    return {**base, **overrides}


def test_desktop_tools_are_registered_as_reads():
    for name in ("desktop_status", "desktop_task", "desktop_digest"):
        spec = tools.TOOLS[name]
        assert spec.query is True and spec.scope is None
    assert tools.TOOLS["desktop_status"].model.model_fields == {}
    assert set(tools.TOOLS["desktop_task"].model.model_fields) == {"task_id"}


def test_desktop_task_requires_a_valid_id():
    value = tools.validate("desktop_task", {"task_id": "22222222-2222-2222-2222-222222222222"})
    assert str(value.task_id) == "22222222-2222-2222-2222-222222222222"
    with pytest.raises(HTTPException) as raised:
        tools.validate("desktop_task", {})
    assert raised.value.status_code == 422


def test_desktop_status_reports_devices_states_and_waiting_tasks(monkeypatch):
    make_bridge(
        monkeypatch,
        rows=[
            task_row(state="awaiting_approval"),
            task_row(state="running"),
        ],
    )
    data = tools._execute(None, "user", "desktop_status", tools.Empty())
    assert data["online_devices"] == 1 and data["devices_total"] == 1
    assert data["devices"][0]["agents"] == ["codebuddy"]
    assert data["recent_state_counts"] == {"awaiting_approval": 1, "running": 1}
    assert data["awaiting_approval"][0]["title"] == "重构登录页"
    # prompt 全文不进上下文，候选卡与详情页才见得到它。
    assert "prompt" not in data["recent_tasks"][0]
    assert "不要把 prompt 带回聊天" not in str(data)


def test_desktop_task_exposes_last_agent_answer_but_not_prompt(monkeypatch):
    make_bridge(
        monkeypatch,
        sample={
            "event_count": 5,
            "kinds": {"message": 2},
            "messages": [
                {"source": "agent", "text": "我先看了表单结构"},
                {"source": "user", "text": "把按钮改成主色"},
                {"source": "agent", "text": "已改完并附 diff"},
            ],
        },
    )
    data = tools._execute(
        None,
        "user",
        "desktop_task",
        tools.DesktopTaskRef(task_id="22222222-2222-2222-2222-222222222222"),
    )
    assert data["last_agent_message"] == "已改完并附 diff"
    assert data["task"]["result_summary"] == "改了三个组件"
    assert "很长的 prompt 全文" not in str(data)


def test_desktop_digest_returns_material_and_keeps_it_bounded(monkeypatch):
    tail = [{"source": "agent", "text": f"chunk-{i}"} for i in range(protocol.SAMPLE_MESSAGES)]
    make_bridge(
        monkeypatch,
        sample={
            "event_count": 900,
            "kinds": {"message": 50},
            "messages": tail,
            "tool_outputs": {"count": 800, "last": ["尾" * 10] * protocol.SAMPLE_TOOL_OUTPUTS},
        },
    )
    data = tools._execute(
        None,
        "user",
        "desktop_digest",
        tools.DesktopTaskRef(task_id="22222222-2222-2222-2222-222222222222"),
    )
    # 素材是有界采样：900 条事件里 message 只回尾部上限（体量控制属 bridge 采样，已单测）。
    assert len(data["material"]["messages"]) == protocol.SAMPLE_MESSAGES
    assert data["material"]["tool_outputs"]["count"] == 800
    assert data["task"]["state"] == "succeeded"
    assert "三段式" in data["note"]


# ---------------------------------------------------------------- M2 聊天指派
DEVICE_ID = "11111111-1111-1111-1111-111111111111"
ASSIGN_ARGS = {
    "device_id": DEVICE_ID,
    "agent": "codebuddy",
    "title": "跑一遍冒烟测试",
    "prompt": "在 D:/project/demo 运行 pytest tests -q 并汇报结果",
}


def device_row(**overrides) -> dict:
    base = {
        "id": DEVICE_ID,
        "name": "工作电脑",
        "online": True,
        "agents": [{"id": "codebuddy", "available": True}],
        "policy": {"workspaces": ["D:/project/demo", "D:/project/交我衡"]},
    }
    return {**base, **overrides}


def stub_devices(monkeypatch, devices):
    monkeypatch.setattr(tools.bridge, "devices", lambda conn, user: devices)


def test_desktop_assign_schema_defaults_and_bad_mode():
    value = tools.validate("desktop_assign", ASSIGN_ARGS)
    assert value.permission_mode == "auto" and value.workdir == "" and value.model_role is None
    with pytest.raises(HTTPException) as raised:
        tools.validate("desktop_assign", {**ASSIGN_ARGS, "permission_mode": "yolo"})
    assert raised.value.status_code == 422 and "permission_mode" in raised.value.detail
    assert "prompt" in validation_error("desktop_assign", {"device_id": DEVICE_ID})


def test_assign_checks_give_a_way_out_when_no_device_is_paired(monkeypatch):
    stub_devices(monkeypatch, [])
    value = tools.validate("desktop_assign", ASSIGN_ARGS)
    with pytest.raises(HTTPException) as raised:
        tools._assign_checks(None, "u", value)
    assert raised.value.status_code == 409
    assert "配对" in raised.value.detail and "桌面助手" in raised.value.detail


def test_assign_checks_name_the_unknown_device_and_available_agents(monkeypatch):
    stub_devices(monkeypatch, [device_row()])
    value = tools.validate(
        "desktop_assign", {**ASSIGN_ARGS, "device_id": "99999999-9999-9999-9999-999999999999"}
    )
    with pytest.raises(HTTPException) as raised:
        tools._assign_checks(None, "u", value)
    assert raised.value.status_code == 404 and "工作电脑" in raised.value.detail

    value = tools.validate("desktop_assign", {**ASSIGN_ARGS, "agent": "cursor"})
    with pytest.raises(HTTPException) as raised:
        tools._assign_checks(None, "u", value)
    assert raised.value.status_code == 422
    assert "codebuddy" in raised.value.detail and "cursor" in raised.value.detail


def test_assign_checks_reject_a_workdir_outside_the_allowlist(monkeypatch):
    stub_devices(monkeypatch, [device_row()])
    value = tools.validate("desktop_assign", {**ASSIGN_ARGS, "workdir": "C:/Windows"})
    with pytest.raises(HTTPException) as raised:
        tools._assign_checks(None, "u", value)
    assert raised.value.status_code == 422
    assert "白名单" in raised.value.detail and "D:/project/demo" in raised.value.detail
    # 白名单内的目录（含反斜杠形状）放行。
    value = tools.validate("desktop_assign", {**ASSIGN_ARGS, "workdir": "D:\\project\\demo\\sub"})
    evidence = tools._assign_checks(None, "u", value)
    assert evidence["device_name"] == "工作电脑" and evidence["queued_until_online"] is False


def test_assign_checks_queue_offline_devices_instead_of_blocking(monkeypatch):
    stub_devices(monkeypatch, [device_row(online=False)])
    value = tools.validate("desktop_assign", ASSIGN_ARGS)
    evidence = tools._assign_checks(None, "u", value)
    assert evidence["queued_until_online"] is True
    assert evidence["agent"] == "codebuddy" and evidence["permission_mode"] == "auto"


def test_desktop_devices_lists_agents_and_workspaces(monkeypatch):
    stub_devices(monkeypatch, [device_row()])
    data = tools._execute(None, "u", "desktop_devices", tools.Empty())
    device = data["devices"][0]
    assert device["name"] == "工作电脑" and device["online"] is True
    assert device["agents"] == [{"id": "codebuddy", "available": True}]
    assert device["workspaces"] == ["D:/project/demo", "D:/project/交我衡"]


def test_desktop_assign_executes_after_confirmation(monkeypatch):
    """确认卡执行 = 走 bridge create_task（origin=agent），参数原样下传。"""
    calls = {}

    def fake_create(conn, user, **kwargs):
        calls.update(kwargs)
        return {"id": "task-1", "state": "queued"}

    monkeypatch.setattr(tools.bridge, "create_task", fake_create)
    value = tools.validate("desktop_assign", ASSIGN_ARGS)
    data = tools._execute(None, "u", "desktop_assign", value)
    assert data["id"] == "task-1"
    assert str(calls["device_id"]) == DEVICE_ID
    assert calls["agent"] == "codebuddy" and calls["title"] == "跑一遍冒烟测试"
    assert calls["permission_mode"] == "auto"


# ------------------------------------------------------------ M3 监督者
def _task_row(**overrides) -> dict:
    base = {
        "id": "33333333-3333-3333-3333-333333333333",
        "title": "重构登录页",
        "agent": "codebuddy",
        "state": "running",
        "device_id": DEVICE_ID,
        "origin": "agent",
        "created_at": "2026-11-19T09:00:00+00:00",
        "started_at": "2026-11-19T09:01:00+00:00",
        "finished_at": None,
        "result_summary": "",
        "error_code": None,
        "exit_code": None,
    }
    return {**base, **overrides}


def test_desktop_overview_lists_devices_tasks_and_anomalies(monkeypatch):
    rows = [
        _task_row(),
        _task_row(
            id="44444444-4444-4444-4444-444444444444",
            title="批量导入",
            state="awaiting_approval",
        ),
        _task_row(
            id="55555555-5555-5555-5555-555555555555",
            title="跑迁移脚本",
            state="queued",
            created_at="2026-11-15T09:00:00+00:00",
        ),
    ]
    monkeypatch.setattr(tools.bridge, "tasks", lambda conn, user, limit=20: rows)
    stub_devices(monkeypatch, [device_row()])
    data = tools._execute(None, "u", "desktop_overview", tools.Empty())
    assert [d["name"] for d in data["devices"]] == ["工作电脑"]
    assert len(data["tasks"]) == 3
    anomalies = data["anomalies"]
    assert anomalies["awaiting_approval"][0]["title"] == "批量导入"
    # 排队超过租约期（24h）的任务进停滞清单；刚创建的不算。
    assert [t["title"] for t in anomalies["stalled_over_lease"]] == ["跑迁移脚本"]
    assert anomalies["failed"] == []


def test_desktop_decide_schema_and_execution(monkeypatch):
    with pytest.raises(HTTPException) as raised:
        tools.validate("desktop_decide", {"task_id": DEVICE_ID, "approved": "maybe"})
    assert raised.value.status_code == 422

    calls = {}

    def fake_decide(conn, user, **kwargs):
        calls.update(kwargs)
        return {"id": kwargs["task_id"], "state": "running"}

    monkeypatch.setattr(tools.bridge, "decide_task", fake_decide)
    value = tools.validate(
        "desktop_decide",
        {"task_id": DEVICE_ID, "approved": True, "reason": "风险可控，执行吧"},
    )
    data = tools._execute(None, "u", "desktop_decide", value)
    assert data["state"] == "running"
    assert calls["approved"] is True and calls["reason"] == "风险可控，执行吧"

    value = tools.validate("desktop_decide", {"task_id": DEVICE_ID, "approved": False})
    tools._execute(None, "u", "desktop_decide", value)
    assert calls["approved"] is False and calls["reason"] is None


def test_desktop_decide_only_proposes_for_awaiting_approval(monkeypatch):
    """invoke 预检：任务不在等待审批时直接 409，不出卡让用户白确认。"""
    monkeypatch.setattr(
        tools.bridge,
        "task",
        lambda conn, user, task_id: _task_row(state="succeeded"),
    )
    monkeypatch.setattr(tools.repo, "owned_source", lambda conn, user, message_id: True)
    monkeypatch.setattr(
        tools.identity,
        "profile",
        lambda conn, user: SimpleNamespace(
            preferences=SimpleNamespace(agent_planning_access=True, agent_health_access=True)
        ),
    )
    with pytest.raises(HTTPException) as raised:
        tools.invoke(
            None,
            "u",
            "desktop_decide",
            {"task_id": DEVICE_ID, "approved": True},
            "m-1",
        )
    assert raised.value.status_code == 409
    assert "succeeded" in raised.value.detail
