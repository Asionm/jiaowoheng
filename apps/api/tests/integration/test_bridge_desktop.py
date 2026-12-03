"""桌面连通器端到端：配对、两种绑定、事件幂等、取消与追加、吊销。

覆盖协议里最容易出错的四条不变量：下行帧可重复推导、上行帧按 (task_id, seq) 幂等、
终态不可回退、设备令牌读不到用户数据。account/client 夹具由 conftest 提供。
"""

import base64
import hashlib
import json
from uuid import uuid4

import psycopg
import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.main import app
from app.modules.bridge.infrastructure import repository
from tests.integration.test_common import DSN, sign_in  # noqa: F401
from tests.integration.test_health_ai_flow import media_dir  # noqa: F401

pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")

WORKDIR = "D:/project/demo"
API = "/api/v1/bridge"


@pytest.fixture(autouse=True)
def bridge_rows(account):
    # 依赖 account 夹具，保证本清理先执行、bridge 行删除后才轮到它删用户。
    yield
    with psycopg.connect(DSN) as conn:
        for table in ("task_events", "task_artifacts", "task_links", "task_runs"):
            conn.execute(f"DELETE FROM bridge.{table} WHERE user_id=%s", (account[0],))
        conn.execute("DELETE FROM bridge.pair_codes WHERE user_id=%s", (account[0],))
        conn.execute("DELETE FROM bridge.devices WHERE user_id=%s", (account[0],))


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def frame(task_id, seq, frame_type, payload=None, frame_id=None):
    return {
        "v": 1,
        "type": frame_type,
        "id": frame_id or f"{task_id}:{seq}",
        "task_id": task_id,
        "seq": seq,
        "payload": payload or {},
    }


def new_pair_code(client):
    response = client.post(f"{API}/pair-codes", json={"device_name": "工作台"})
    assert response.status_code == 201, response.text
    return response.json()["code"]


def pair(client, code, **overrides):
    body = {
        "code": code,
        "device_name": "工作台",
        "platform": "windows",
        "connector_version": "0.1.0",
        "agents": [{"id": "codex", "label": "Codex", "available": True}],
        "policy": {"workspaces": [WORKDIR], "require_approval": True},
        **overrides,
    }
    return client.post(f"{API}/desktop/pair", json=body)


def hello(client, token, **overrides):
    body = {
        "device_name": "工作台",
        "platform": "windows",
        "connector_version": "0.1.0",
        "agents": [{"id": "codex", "available": True}],
        "policy": {"workspaces": [WORKDIR]},
        **overrides,
    }
    return client.post(f"{API}/desktop/hello", json=body, headers=bearer(token))


def poll(client, token, wait=1):
    return client.get(f"{API}/desktop/poll", params={"wait": wait}, headers=bearer(token))


def push(client, token, frames):
    return client.post(f"{API}/desktop/events", json={"frames": frames}, headers=bearer(token))


# 一张合法的 1x1 PNG：图片产物端点只按声明的类型收字节，这里用真图免得测试自证。
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def upload(client, token, task_id, **overrides):
    body = {
        "name": "shot.png",
        "path": "D:/project/demo/shot.png",
        "mime": "image/png",
        "data_base64": base64.b64encode(PNG).decode(),
        **overrides,
    }
    return client.post(
        f"{API}/desktop/tasks/{task_id}/artifacts", json=body, headers=bearer(token)
    )


def dispatch(client, device_id, **overrides):
    body = {
        "device_id": device_id,
        "agent": "codex",
        "title": "拆分公司登录表单",
        "prompt": "把 LoginForm 拆成受控组件并补测试",
        "workdir": WORKDIR,
        "permission_mode": "ask",
        **overrides,
    }
    return client.post(f"{API}/tasks", json=body)


def frames_of(response):
    return response.json()["frames"]


def paired(client, account):
    sign_in(client, account[1])
    paired_response = pair(client, new_pair_code(client))
    assert paired_response.status_code == 200, paired_response.text
    return paired_response.json()


def register(client, **overrides):
    """账号会话直接绑定设备（免配对码）：桌面界面的主路径。"""
    body = {
        "device_name": "工作台",
        "platform": "windows",
        "connector_version": "0.1.0",
        "agents": [{"id": "codex", "label": "Codex", "available": True}],
        "policy": {"workspaces": [WORKDIR], "require_approval": False},
        **overrides,
    }
    return client.post(f"{API}/devices", json=body)


def test_session_can_register_a_device_and_the_token_runs_the_desktop_flow(client, account):
    sign_in(client, account[1])
    granted = register(client)
    assert granted.status_code == 201, granted.text
    token, device_id = granted.json()["token"], granted.json()["device_id"]
    assert token.startswith("bt-")

    # 设备直接进入手机端设备列表，并拥有与配对码设备完全相同的执行能力。
    devices = client.get(f"{API}/devices").json()
    assert [row["id"] for row in devices] == [device_id]
    assert devices[0]["name"] == "工作台"
    assert hello(client, token).status_code == 200

    created = dispatch(client, device_id, title="账号密码绑定也能派活")
    assert created.status_code == 201, created.text
    with psycopg.connect(DSN) as conn:
        conn.execute("DELETE FROM bridge.task_runs WHERE id=%s", (created.json()["id"],))
        conn.commit()


def test_register_requires_a_session(client):
    # 没登录的建设备请求必须被拒：这是与配对码等价的身份门槛。
    assert register(client).status_code == 401
    # 没有会话就建不出任何设备行（用户是新注册的，列表应为空）。
    assert client.get(f"{API}/devices").status_code == 401
    assert client.get(f"{API}/devices", headers=bearer("bt-not-a-token")).status_code == 401


def test_pair_code_is_one_time_and_token_stays_out_of_user_scope(client, account):
    sign_in(client, account[1])
    code = new_pair_code(client)
    assert (
        client.post(
            f"{API}/desktop/pair", json={"code": "NOISE-NOISE", "device_name": "x"}
        ).status_code
        == 401
    )

    wrong = pair(client, "AAAA-AAAA")
    assert wrong.status_code == 401
    granted = pair(client, code)
    assert granted.status_code == 200, granted.text
    token, device_id = granted.json()["token"], granted.json()["device_id"]
    assert token.startswith("bt-")

    # 配对码一次性：同一码不能换出第二台设备。
    assert pair(client, code).status_code == 409
    # 设备令牌不是会话：拿它换不到任何用户数据，也进不了手机端的 bridge 接口。
    with TestClient(app) as bare:
        assert bare.get("/api/v1/me", headers=bearer(token)).status_code == 401
        assert bare.get(f"{API}/devices", headers=bearer(token)).status_code == 401
        assert bare.get(f"{API}/status").status_code == 401
    assert client.post(f"{API}/desktop/hello", json={}).status_code == 401

    devices = client.get(f"{API}/devices").json()
    assert [row["id"] for row in devices] == [device_id]
    assert devices[0]["online"] is True
    assert devices[0]["policy"]["require_approval"] is True
    assert devices[0]["agents"][0]["id"] == "codex"
    assert client.get(f"{API}/status").json()["online_devices"] == 1

    with psycopg.connect(DSN) as conn:
        stored = conn.execute(
            "SELECT token_hash FROM bridge.devices WHERE id=%s", (device_id,)
        ).fetchone()[0]
    assert stored and token not in stored


def test_http_binding_delivers_tasks_and_stores_idempotent_events(client, account):
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    assert frames_of(hello(client, token)) == []

    created = dispatch(client, device_id, idempotency_key="todo-replay")
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["state"] == "queued" and task["seq"] == 0

    replay = dispatch(client, device_id, idempotency_key="todo-replay")
    assert replay.json()["id"] == task["id"]
    assert len(client.get(f"{API}/tasks").json()) == 1

    delivered = frames_of(poll(client, token))
    new_frames = [item for item in delivered if item["type"] == "task.new"]
    assert [item["payload"]["task_id"] for item in new_frames] == [task["id"]]
    assert new_frames[0]["payload"]["permission_mode"] == "ask"
    # 同一批推导出的帧必须同 ID，桌面据此在重连后去重。
    assert new_frames[0]["id"] == f"{task['id']}:new:1"

    task_id = task["id"]
    batch = [
        frame(task_id, 1, "task.accepted", {"reason": "已接单"}),
        frame(task_id, 2, "task.state", {"state": "running", "detail": "开始改写"}),
        frame(
            task_id, 3, "task.progress", {"event": {"kind": "message", "text": "读到 12 个文件"}}
        ),
        frame(task_id, 4, "task.progress", {"event": {"kind": "tool_call", "name": "apply_patch"}}),
        frame(task_id, 5, "task.artifact", {"kind": "diff", "name": "login.tsx", "text": "+x\n"}),
        frame(
            task_id, 6, "task.usage", {"input_tokens": 900, "output_tokens": 210, "model": "gpt"}
        ),
        frame(
            task_id, 7, "task.done", {"summary": "已拆组件", "exit_code": 0, "session_ref": "s-1"}
        ),
    ]
    first = push(client, token, batch)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["accepted"] == 7 and body["duplicates"] == 0
    assert body["watermark"] == {task_id: 7}

    again = push(client, token, batch).json()
    assert again["accepted"] == 0 and again["duplicates"] == 7
    assert all(item["error"] == "duplicate" for item in again["results"])

    detail = client.get(f"{API}/tasks/{task_id}").json()
    assert detail["task"]["state"] == "succeeded"
    assert detail["task"]["result_summary"] == "已拆组件"
    assert detail["task"]["session_ref"] == "s-1"
    assert [event["seq"] for event in detail["events"]] == [1, 2, 3, 4, 5, 6, 7]
    assert [event["kind"] for event in detail["events"]] == [
        "state",
        "state",
        "message",
        "tool_call",
        "artifact",
        "usage",
        "state",
    ]
    assert detail["artifacts"][0]["kind"] == "diff"
    assert detail["links"] == []
    assert detail["next_cursor"] == detail["events"][-1]["id"]

    # 终态之后不再回退：迟到的 running 帧被拒绝，succeeded 保持。
    late = push(client, token, [frame(task_id, 8, "task.state", {"state": "running"})]).json()
    assert late["results"][0]["error"] == "invalid_transition"
    assert client.get(f"{API}/tasks/{task_id}").json()["task"]["state"] == "succeeded"

    stream = client.post(f"{API}/tasks/{task_id}/stream", json={"cursor": 0, "wait_seconds": 1})
    lines = [json.loads(line) for line in stream.text.splitlines() if line.strip()]
    assert lines[0]["event"] == "meta" and lines[-1]["event"] == "done"
    assert lines[-1]["task"]["state"] == "succeeded"

    # 空帧、未知类型与越权任务都必须被挡下，而不是写进库。
    assert push(client, token, [frame(task_id, 9, "task.unknown")]).json()["results"][0][
        "error"
    ] == ("unknown_type")
    assert (
        push(client, token, [frame(str(uuid4()), 1, "task.state", {"state": "running"})]).json()[
            "results"
        ][0]["error"]
        == "task_not_found"
    )


def test_cancel_and_append_input_reach_the_desktop(client, account):
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task = dispatch(client, device_id).json()
    task_id = task["id"]

    accepted = push(
        client,
        token,
        [
            frame(task_id, 1, "task.accepted"),
            frame(task_id, 2, "task.state", {"state": "running"}),
        ],
    )
    assert accepted.json()["accepted"] == 2

    appended = client.post(f"{API}/tasks/{task_id}/input", json={"text": "顺手加一条测试"})
    assert appended.status_code == 201, appended.text
    inputs = [
        item
        for item in frames_of(poll(client, token))
        if item["type"] == "task.input" and item["task_id"] == task_id
    ]
    assert inputs and inputs[0]["payload"]["text"] == "顺手加一条测试"

    cancelled = client.post(f"{API}/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["state"] == "running"
    assert any(item["type"] == "task.cancel" for item in frames_of(poll(client, token)))

    stop = push(client, token, [frame(task_id, 3, "task.state", {"state": "cancelled"})]).json()
    assert stop["results"][0]["state"] == "cancelled"
    assert client.get(f"{API}/tasks/{task_id}").json()["task"]["finished_at"]

    # 已结束的任务不能再追加指令，避免下发到不存在的会话。
    assert client.post(f"{API}/tasks/{task_id}/input", json={"text": "再来"}).status_code == 409
    assert poll(client, token).json()["frames"] == []


def test_running_task_cannot_be_deleted_finished_task_can(client, account):
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task = dispatch(client, device_id).json()
    task_id = task["id"]

    # 接单开跑：没结束的任务不允许删除，先取消再说。
    push(client, token, [frame(task_id, 1, "task.accepted")])
    push(client, token, [frame(task_id, 2, "task.state", {"state": "running"})])
    assert client.delete(f"{API}/tasks/{task_id}").status_code == 409

    # 即使调用方持有旧状态，仓储也不能先删掉仍在运行的任务事件。
    with psycopg.connect(DSN) as conn:
        before = conn.execute(
            "SELECT count(*) FROM bridge.task_events WHERE task_id=%s", (task_id,)
        ).fetchone()[0]
        assert before > 0
        assert not repository.delete_task(conn, account[0], task_id)
        assert not repository.delete_task(conn, uuid4(), task_id)
        after = conn.execute(
            "SELECT count(*) FROM bridge.task_events WHERE task_id=%s", (task_id,)
        ).fetchone()[0]
        assert after == before

    # 跑完：终态任务连同事件一起删除，之后任务就像没发生过。
    stop = push(client, token, [frame(task_id, 3, "task.state", {"state": "succeeded"})]).json()
    assert stop["results"][0]["state"] == "succeeded"

    deleted = client.delete(f"{API}/tasks/{task_id}")
    assert deleted.status_code == 204, deleted.text
    assert client.get(f"{API}/tasks/{task_id}").status_code == 404
    assert client.get(f"{API}/tasks").json() == []
    with psycopg.connect(DSN) as conn:
        (events,) = conn.execute(
            "SELECT count(*) FROM bridge.task_events WHERE task_id=%s", (task_id,)
        ).fetchone()
    assert events == 0
    # 删过的任务再删一次按不存在处理，不谎报成功。
    assert client.delete(f"{API}/tasks/{task_id}").status_code == 404


def test_device_answer_echo_never_becomes_a_new_instruction(client, account):
    """下行帧 ID 只钉在云端那条用户事件上：桌面回显的 answer 不能被再推导成指令。

    追加指令没有消费标记，靠的是同一事件推导出同一个帧 ID、桌面据此去重。
    一旦 max(id) 落到回显上，帧 ID 每次都变，桌面就会把同一条指令反复喂给 Agent。
    """
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task_id = dispatch(client, device_id).json()["id"]
    push(
        client,
        token,
        [
            frame(task_id, 1, "task.accepted"),
            frame(task_id, 2, "task.state", {"state": "running"}),
        ],
    )

    appended = client.post(f"{API}/tasks/{task_id}/input", json={"text": "顺手加一条测试"})
    assert appended.status_code == 201, appended.text

    def inputs():
        return [item for item in frames_of(poll(client, token)) if item["type"] == "task.input"]

    first = inputs()
    assert [item["payload"]["text"] for item in first] == ["顺手加一条测试"]

    push(
        client,
        token,
        [
            frame(
                task_id,
                3,
                "task.progress",
                {"event": {"kind": "answer", "text": "顺手加一条测试"}},
            )
        ],
    )
    assert [item["payload"]["text"] for item in inputs()] == ["顺手加一条测试"]
    assert [item["id"] for item in inputs()] == [item["id"] for item in first]


def test_queued_task_cancels_without_the_device_and_revoke_expires_it(client, account):
    sign_in(client, account[1])
    code = new_pair_code(client)
    device = pair(client, code).json()
    task = dispatch(client, device["device_id"]).json()

    cancelled = client.post(f"{API}/tasks/{task['id']}/cancel").json()
    assert cancelled["state"] == "cancelled" and cancelled["error_code"] == "cancelled_by_user"

    revoked = client.delete(f"{API}/devices/{device['device_id']}")
    assert revoked.status_code == 204
    assert hello(client, device["token"]).status_code == 401
    # 吊销即从列表与统计里消失：手机端不残留点不动的「已吊销」行，设备数同步减一。
    assert client.get(f"{API}/devices").json() == []
    assert client.get(f"{API}/status").json()["devices"] == 0

    pending = dispatch(client, device["device_id"])
    assert pending.status_code == 404


def test_device_gates_reject_unknown_agent_and_foreign_workdir(client, account):
    device = paired(client, account)
    device_id = device["device_id"]

    outside = dispatch(client, device_id, workdir="C:/Users/me/Documents")
    assert outside.status_code == 422
    unreported = dispatch(client, device_id, agent="qoder")
    assert unreported.status_code == 422
    assert dispatch(client, "11111111-1111-1111-1111-111111111111").status_code == 404

    # 设备下线后自报能力变了，云端按最新清单放行，不放宽成"什么都允许"。
    resync = client.post(
        f"{API}/desktop/agents",
        json={
            "agents": [{"id": "qoder", "available": True}, {"id": "codex", "available": True}],
            "policy": {"workspaces": [WORKDIR]},
        },
        headers=bearer(device["token"]),
    )
    assert resync.status_code == 200, resync.text
    assert dispatch(client, device_id, agent="qoder").status_code == 201


def test_phone_approval_is_derived_from_the_ledger(client, account):
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task = dispatch(client, device_id).json()

    push(
        client,
        token,
        [
            frame(task["id"], 1, "task.accepted", {}),
            frame(task["id"], 2, "task.state", {"state": "awaiting_approval"}),
        ],
    )
    detail = client.get(f"{API}/tasks/{task['id']}").json()
    assert detail["task"]["state"] == "awaiting_approval"

    # 还没走到审批这一步的任务不能凭空表态。
    other = dispatch(client, device_id, title="还没排到审批").json()
    assert (
        client.post(f"{API}/tasks/{other['id']}/approve", json={"reason": "先等等"}).status_code
        == 409
    )

    approved = client.post(f"{API}/tasks/{task['id']}/approve", json={"reason": "按你说的改"})
    assert approved.status_code == 200, approved.text
    # 表态不改终态：执行与结果一律由设备上报，云端不替桌面假通过。
    assert approved.json()["state"] == "awaiting_approval"

    delivered = frames_of(poll(client, token))
    decisions = [item for item in delivered if item["type"] == "task.approve"]
    assert [item["task_id"] for item in decisions] == [task["id"]]
    assert decisions[0]["id"] == f"{task['id']}:approve"
    assert decisions[0]["payload"]["reason"] == "按你说的改"
    # 重连反复推导也只指向同一条决定，桌面按帧 ID 去重。
    assert frames_of(poll(client, token)) == delivered

    denied = client.post(f"{API}/tasks/{other['id']}/deny", json={}).status_code
    assert denied == 409, "等待审批之前拒绝无意义"

    # 设备一旦报出 running，补发队列里不该再有这条决定。
    push(client, token, [frame(task["id"], 3, "task.state", {"state": "running"})])
    assert [i for i in frames_of(poll(client, token)) if i["type"] == "task.approve"] == []


def test_awaiting_approval_survives_a_device_that_never_answers(client, account):
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task = dispatch(client, device_id).json()
    push(client, token, [frame(task["id"], 1, "task.accepted", {})])
    push(client, token, [frame(task["id"], 2, "task.state", {"state": "awaiting_approval"})])

    denied = client.post(f"{API}/tasks/{task['id']}/deny", json={"reason": "这个我自己来"})
    assert denied.status_code == 200, denied.text
    frames = frames_of(poll(client, token))
    reject = [item for item in frames if item["type"] == "task.deny"]
    assert [item["id"] for item in reject] == [f"{task['id']}:deny"]
    assert reject[0]["payload"]["reason"] == "这个我自己来"
    # 云端只转达，不替桌面写结局。
    assert client.get(f"{API}/tasks/{task['id']}").json()["task"]["state"] == "awaiting_approval"


def test_workdir_guard_matches_what_the_desktop_reports(client, account):
    """真实连通器上报的是 {path,label,writable}，Windows 反斜杠也要能对上。

    这一段是端到端联调抓出来的：路径被掩码成 ~ 时任何 workdir 都会判越界，
    正经指派全被 422 挡在云端。
    """
    device = paired(client, account)
    token = device["token"]
    resync = client.post(
        f"{API}/desktop/agents",
        json={
            "agents": [{"id": "codex", "available": True}],
            "policy": {
                "workspaces": [
                    {"path": "D:\\project\\demo", "label": "demo", "writable": True},
                    {"path": "E:/repos/other", "label": "other", "writable": False},
                ]
            },
        },
        headers=bearer(token),
    )
    assert resync.status_code == 200, resync.text

    assert dispatch(client, device["device_id"], workdir="D:/project/demo").status_code == 201
    assert dispatch(client, device["device_id"], workdir="D:\\project\\demo").status_code == 201
    # 子目录算在白名单内，同名前缀的兄弟目录不算。
    assert dispatch(client, device["device_id"], workdir="D:/project/demo/apps").status_code == 201
    assert dispatch(client, device["device_id"], workdir="D:/project/demo-app").status_code == 422
    assert dispatch(client, device["device_id"], workdir="D:/project").status_code == 422
    assert dispatch(client, device["device_id"], workdir="E:/repos/other").status_code == 201


def test_dispatch_from_a_todo_links_the_origin(client, account):
    device = paired(client, account)
    todo = client.post("/api/v1/planning/tasks", json={"title": "整理季度报销"})
    task = dispatch(
        client,
        device["device_id"],
        origin="todo",
        origin_ref=todo.json()["id"],
        idempotency_key=f"todo:{todo.json()['id']}",
    ).json()

    detail = client.get(f"{API}/tasks/{task['id']}").json()
    assert detail["links"] == [{"kind": "todo", "ref_id": todo.json()["id"]}]
    assert detail["events"][0]["payload"]["detail"] == "由待办指派"
    assert client.get(f"{API}/tasks", params={"origin": "todo"}).json()[0]["id"] == task["id"]
    assert client.get(f"{API}/tasks", params={"state": "active"}).json() != []


def test_websocket_binding_handshakes_and_reports_frames(client, account):
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task = dispatch(client, device_id, workdir="").json()

    with client.websocket_connect(
        f"{API}/desktop/ws", subprotocols=["bridge-v1", f"bearer.{token}"]
    ) as ws:
        ws.send_json(
            {"v": 1, "type": "hello", "id": "h1", "payload": {"connector_version": "0.1.0"}}
        )
        opened = ws.receive_json()
        assert opened["type"] == "hello.ok"
        assert opened["payload"]["policy"]["lease_seconds"] == 120
        assert opened["payload"]["device_id"] == device_id

        delivered = ws.receive_json()
        assert delivered["type"] == "task.new"
        assert delivered["payload"]["task_id"] == task["id"]

        ws.send_json(
            [
                frame(task["id"], 1, "task.accepted"),
                frame(task["id"], 2, "task.state", {"state": "succeeded"}),
            ]
        )
        result = ws.receive_json()
        assert result["type"] == "result"
        assert result["payload"]["accepted"] == 2

        # 空闲 WebSocket 的心跳也必须落库，不能只靠任务上报或进程内订阅判断在线。
        with psycopg.connect(DSN) as conn:
            conn.execute(
                "UPDATE bridge.devices SET last_seen_at=now()-interval '5 minutes' WHERE id=%s",
                (device_id,),
            )
        ws.send_json({"v": 1, "type": "ping", "id": "p1"})
        assert ws.receive_json()["type"] == "pong"
        with psycopg.connect(DSN) as conn:
            recent = conn.execute(
                "SELECT last_seen_at > now()-interval '30 seconds' FROM bridge.devices WHERE id=%s",
                (device_id,),
            ).fetchone()[0]
        assert recent

        # 在线吊销：不等下一次轮询，服务端按库推导立刻把 device.revoked 推下去。
        assert client.delete(f"{API}/devices/{device_id}").status_code == 204
        revoked = ws.receive_json()
        assert revoked["type"] == "device.revoked"
        assert revoked["payload"]["reason"]

    assert client.get(f"{API}/tasks/{task['id']}").json()["task"]["state"] == "succeeded"
    assert hello(client, token).status_code == 401
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        audit = conn.execute(
            """SELECT transport, close_reason, disconnected_at IS NOT NULL AS closed
            FROM bridge.device_connections WHERE device_id=%s ORDER BY id DESC LIMIT 1""",
            (device_id,),
        ).fetchone()
    # 会话收尾要留下审计行，桌面下次连不上时能从这里看出是被吊销而不是网络故障。
    assert audit["transport"] == "websocket"
    assert audit["closed"] is True
    assert audit["close_reason"] == "device revoked"


def test_websocket_rejects_missing_or_broken_handshake(client, account):
    sign_in(client, account[1])
    code = new_pair_code(client)
    token = pair(client, code).json()["token"]

    # 没有令牌时服务端仍先 accept，再用自定义关闭码告诉桌面"去重新配对"，
    # 只给一个裸 403 会让人以为是不通的网络问题。
    with pytest.raises(WebSocketDisconnect) as denied:
        with client.websocket_connect(f"{API}/desktop/ws", subprotocols=["bridge-v1"]) as ws:
            ws.receive_json()
    assert denied.value.code == 4401

    with pytest.raises(WebSocketDisconnect) as unhello:
        with client.websocket_connect(
            f"{API}/desktop/ws", subprotocols=["bridge-v1", f"bearer.{token}"]
        ) as ws:
            ws.send_json({"v": 1, "type": "task.progress", "id": "x", "payload": {}})
            ws.receive_json()
    assert unhello.value.code == 4400

    assert hello(client, token).status_code == 200


def test_desktop_image_artifact_echoes_into_the_task_detail(client, account, media_dir):  # noqa: F811
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task_id = dispatch(client, device_id).json()["id"]

    accepted = upload(client, token, task_id)
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["ok"] is True and body["artifact_id"] and body["asset_id"]
    assert (media_dir / str(account[0]) / f"{body['asset_id']}.png").is_file()

    detail = client.get(f"{API}/tasks/{task_id}").json()
    image = next(item for item in detail["artifacts"] if item["kind"] == "image")
    assert image["id"] == body["artifact_id"]
    assert image["asset_id"] == body["asset_id"]
    assert image["name"] == "shot.png" and image["size"] == len(PNG)
    assert image["sha256"] == hashlib.sha256(PNG).hexdigest()
    # 产物事件让手机端知道该重取详情，否则图会等到下一次刷新才出现。
    assert any(
        event["kind"] == "artifact" and event["payload"].get("kind") == "image"
        for event in detail["events"]
    )

    read = client.get(f"{API}/tasks/{task_id}/artifacts/{image['id']}/image")
    assert read.status_code == 200, read.text
    assert read.json()["mime_type"] == "image/png"
    assert base64.b64decode(read.json()["data_base64"]) == PNG


def test_image_artifact_upload_stays_inside_the_device_and_type_box(client, account, media_dir):  # noqa: F811
    device = paired(client, account)
    token, device_id = device["token"], device["device_id"]
    task_id = dispatch(client, device_id).json()["id"]

    # 类型不在 media 的白名单里、字节不是合法 base64，都当请求写错处理，不落库。
    assert upload(client, token, task_id, mime="image/gif").status_code == 422
    assert upload(client, token, task_id, data_base64="不是base64").status_code == 422
    assert upload(client, token, str(uuid4())).status_code == 404
    assert client.get(f"{API}/tasks/{task_id}").json()["artifacts"] == []

    # 同一账号的第二台设备也不许往别人的任务上挂产物。
    second = paired(client, account)
    assert upload(client, second["token"], task_id).status_code == 404

    # 文本产物没有图片字节可读。
    assert push(client, token, [frame(task_id, 1, "task.accepted", {})]).status_code == 200
    assert (
        push(
            client,
            token,
            [frame(task_id, 2, "task.artifact", {"kind": "report", "name": "结论", "text": "x"})],
        ).status_code
        == 200
    )
    report = client.get(f"{API}/tasks/{task_id}").json()["artifacts"][0]
    assert report["asset_id"] is None
    assert (
        client.get(f"{API}/tasks/{task_id}/artifacts/{report['id']}/image").status_code == 404
    )
