"""执行与业务验收分离：关联、所有权、版本冲突、幂等和时间线。"""

from uuid import uuid4

import pytest

from tests.integration.test_agent_actions import propose
from tests.integration.test_bridge_desktop import (
    API,
    bridge_rows,  # noqa: F401
    dispatch,
    frame,
    paired,
    push,
)
from tests.integration.test_common import DSN

pytestmark = pytest.mark.skipif(not DSN, reason="Dedicated migrated test database required")


def completed_run(client, account):
    device = paired(client, account)
    task = dispatch(client, device["device_id"]).json()
    response = push(
        client,
        device["token"],
        [
            frame(task["id"], 1, "task.accepted"),
            frame(task["id"], 2, "task.done", {"summary": "## 交付\n已整理报告。", "exit_code": 0}),
        ],
    )
    assert response.status_code == 200, response.text
    return task


def test_bind_filter_accept_and_replay(client, account):
    task = completed_run(client, account)
    todo = client.post("/api/v1/planning/tasks", json={"title": "交付报告"}).json()
    base = f"{API}/tasks/{task['id']}"
    detail = client.get(base).json()
    assert detail["task"]["state"] == "succeeded" and detail["todos"] == []
    assert client.post(f"{base}/todo", json={"todo_id": todo["id"]}).status_code == 200
    assert client.post(f"{base}/todo", json={"todo_id": todo["id"]}).status_code == 200
    assert len(client.get(base).json()["todos"]) == 1
    assert [
        row["id"] for row in client.get(f"{API}/tasks", params={"todo_id": todo["id"]}).json()
    ] == [task["id"]]
    assert client.get(f"{API}/tasks", params={"todo_id": str(uuid4())}).json() == []
    assert client.get(f"/api/v1/planning/tasks/{todo['id']}").json()["task"]["status"] == "pending"
    payload = {"todo_id": todo["id"], "version": todo["version"]}
    for _ in range(2):
        response = client.post(f"{base}/accept", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()[0]["accepted"] is True
    detail = client.get(base).json()
    assert detail["todos"][0]["status"] == "completed"
    assert len([e for e in detail["events"] if e["payload"].get("action") == "accept_result"]) == 1
    timeline = client.get("/api/v1/journal/overview").json()["timeline"]
    assert (
        len(
            [
                e
                for e in timeline
                if e["source_entity_id"] == todo["id"] and e["status"] == "completed"
            ]
        )
        == 1
    )

    # 删除执行历史不撤销已验收的待办，也不删除它的时间线。
    assert client.delete(base).status_code == 204
    assert client.get(base).status_code == 404
    assert (
        client.get(f"/api/v1/planning/tasks/{todo['id']}").json()["task"]["status"] == "completed"
    )
    timeline_after = client.get("/api/v1/journal/overview").json()["timeline"]
    assert any(e["source_entity_id"] == todo["id"] for e in timeline_after)


def test_accept_requires_success_owned_link_and_current_version(client, account):
    device = paired(client, account)
    task = dispatch(client, device["device_id"]).json()
    todo = client.post("/api/v1/planning/tasks", json={"title": "验收对象"}).json()
    base = f"{API}/tasks/{task['id']}"
    payload = {"todo_id": todo["id"], "version": todo["version"]}
    assert client.post(f"{base}/accept", json=payload).status_code == 409
    assert client.post(f"{base}/todo", json={"todo_id": str(uuid4())}).status_code == 404
    push(
        client,
        device["token"],
        [frame(task["id"], 1, "task.accepted"), frame(task["id"], 2, "task.done")],
    )
    assert client.post(f"{base}/accept", json=payload).status_code == 409
    client.post(f"{base}/todo", json={"todo_id": todo["id"]})
    updated = client.patch(
        f"/api/v1/planning/tasks/{todo['id']}",
        json={"title": "需求已变化", "version": todo["version"]},
    )
    assert updated.status_code == 200
    assert client.post(f"{base}/accept", json=payload).status_code == 409
    assert client.get(f"/api/v1/planning/tasks/{todo['id']}").json()["task"]["status"] == "pending"


def test_agent_dispatch_can_keep_origin_and_link_todo(client, account):
    device = paired(client, account)
    todo = client.post("/api/v1/planning/tasks", json={"title": "从对话发起的工作"}).json()
    task = dispatch(client, device["device_id"], origin="agent", todo_id=todo["id"]).json()
    detail = client.get(f"{API}/tasks/{task['id']}").json()
    assert detail["task"]["origin"] == "agent"
    assert detail["todos"][0]["id"] == todo["id"]
    assert (
        dispatch(client, device["device_id"], origin="todo", origin_ref=str(uuid4())).status_code
        == 404
    )


def test_agent_confirmation_opens_one_execution_and_retains_proposal_link(client, account):
    device = paired(client, account)
    client.put("/api/v1/me/preferences", json={"agent_planning_access": True})
    todo = client.post("/api/v1/planning/tasks", json={"title": "待验收的报告"}).json()
    action = propose(
        client,
        account[0],
        "desktop_assign",
        {
            "device_id": device["device_id"],
            "agent": "codex",
            "title": "整理报告",
            "prompt": "整理报告并说明验证结果。",
            "todo_id": todo["id"],
        },
    )
    assert client.get(f"{API}/tasks").json() == []
    url = f"/api/v1/agent/actions/{action['id']}/confirm"
    first = client.post(url, json={"version": action["version"]})
    assert first.status_code == 200, first.text
    task_id = first.json()["result"]["id"]
    assert client.post(url, json={"version": action["version"]}).json()["result"]["id"] == task_id
    assert len(client.get(f"{API}/tasks").json()) == 1
    detail = client.get(f"{API}/tasks/{task_id}").json()
    assert detail["todos"][0]["id"] == todo["id"]
    assert {"kind": "suggestion", "ref_id": action["id"]} in detail["links"]
