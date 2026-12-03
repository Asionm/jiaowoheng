"""任务与待办的关联、验收。执行成功只是一条事实，完成待办需要用户确认。"""

from fastapi import HTTPException

from app.modules.bridge.infrastructure import repository
from app.modules.planning import public as planning


def linked_todos(conn, user, task_id):
    result = []
    accepted = repository.accepted_todos(conn, user=user, task_id=task_id)
    for link in repository.task_links(conn, user=user, task_id=task_id):
        if link["kind"] != "todo":
            continue
        try:
            todo = planning.get_task_detail(conn, user, link["ref_id"]).task
        except HTTPException as exc:
            if exc.status_code == 404:
                continue  # 已删除的待办不妨碍查看历史执行报告
            raise
        result.append(
            {
                "id": todo.id,
                "title": todo.title,
                "status": todo.status,
                "version": todo.version,
                "accepted": str(todo.id) in accepted,
            }
        )
    return result


def bind_todo(conn, user, task_id, todo_id):
    planning.get_task_detail(conn, user, todo_id)  # 所有权由 planning 校验
    if repository.lock_task(conn, user, task_id) is None:
        raise HTTPException(404, "任务不存在")
    repository.link_task(conn, task_id=task_id, user=user, kind="todo", ref_id=todo_id)
    return linked_todos(conn, user, task_id)


def accept_result(conn, user, task_id, data):
    task = repository.lock_task(conn, user, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    if task["state"] != "succeeded":
        raise HTTPException(409, "任务尚未执行成功，请先查看执行结果")
    links = repository.task_links(conn, user=user, task_id=task_id)
    if not any(link["kind"] == "todo" and link["ref_id"] == data.todo_id for link in links):
        raise HTTPException(409, "请先将这次执行关联到待办")
    if str(data.todo_id) in repository.accepted_todos(conn, user=user, task_id=task_id):
        return linked_todos(conn, user, task_id)  # 重放不重复完成、不重复写时间线
    todo = planning.get_task_detail(conn, user, data.todo_id).task
    if todo.version != data.version:
        raise HTTPException(409, "待办已变化，请刷新后重新验收")
    if todo.status != "completed":
        planning.update_task(
            conn, user, data.todo_id, planning.TaskUpdate(status="completed", version=data.version)
        )
    repository.append_event(
        conn,
        task_id=task_id,
        user=user,
        seq=None,
        kind="decision",
        payload={
            "action": "accept_result",
            "todo_id": str(data.todo_id),
            "text": "用户已验收执行结果并确认完成关联待办",
        },
    )
    return linked_todos(conn, user, task_id)
