"""Public bulk-list operations shared by direct adoption and Agent tools."""

from app.modules.planning.application import service
from app.modules.planning.domain.models import StepCreate, TaskCreate
from app.modules.planning.infrastructure import repository


def list_structures(conn, user):
    tasks = repository.list_tasks(conn, user, 1000, 0)
    groups = {row["id"]: {**row, "tasks": []} for row in service.list_lists(conn, user)}
    for task in tasks:
        if task["list_id"] in groups:
            groups[task["list_id"]]["tasks"].append(
                {**task, "steps": repository.list_steps(conn, task["id"])}
            )
    return list(groups.values())


def import_list(conn, user, title, tasks):
    created = service.create_list(conn, user, title)
    ids = []
    for item in tasks:
        task = service.create_task(
            conn,
            user,
            TaskCreate(
                title=item["title"],
                list_id=created["id"],
                estimated_minutes=item["estimated_minutes"],
            ),
        )
        ids.append(task["id"])
        for step in item["steps"]:
            service.create_step(conn, user, task["id"], StepCreate(title=step))
    return {"list_id": created["id"], "task_ids": ids}


def available_list_title(conn, user, base):
    names = {row["title"] for row in service.list_lists(conn, user)}
    if base not in names:
        return base
    number = 1
    while f"{base} · 推荐 {number}" in names:
        number += 1
    return f"{base} · 推荐 {number}"
