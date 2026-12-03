from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from psycopg import Connection
from pydantic import AwareDatetime

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.identity.public import Success
from app.modules.planning.application import service
from app.modules.planning.domain.models import (
    FocusCreate,
    FocusRecord,
    PlanningSummary,
    Step,
    StepCreate,
    StepUpdate,
    SuggestionReschedule,
    Task,
    TaskCreate,
    TaskDetail,
    TaskList,
    TaskListCreate,
    TaskListUpdate,
    TaskSuggestion,
    TaskUpdate,
)

router = APIRouter(prefix="/planning", tags=["planning"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]
StatusFilter = Annotated[Literal["pending", "completed", "cancelled"] | None, Query()]


@router.post("/tasks", response_model=Task, status_code=201, operation_id="createTask")
def create_task(data: TaskCreate, conn: DB, user: User):
    return service.create_task(conn, user, data)


@router.patch("/tasks/{task_id}", response_model=Task, operation_id="updateTask")
def update_task(task_id: UUID, data: TaskUpdate, conn: DB, user: User):
    return service.update_task(conn, user, task_id, data)


@router.get("/summary", response_model=PlanningSummary, operation_id="getPlanningSummary")
def get_summary(conn: DB, user: User):
    """今天还剩多少、逾期多少、重要的多少、没定时间的多少：一次算清，给 badge 用。"""
    return service.summary(conn, user)


@router.get("/tasks/{task_id}", response_model=TaskDetail, operation_id="getTask")
def get_task(task_id: UUID, conn: DB, user: User):
    """Task detail with its checklist steps."""
    return service.get_task_detail(conn, user, task_id)


@router.get("/tasks", response_model=list[Task], operation_id="listTasks")
def list_tasks(
    conn: DB,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    due_from: AwareDatetime | None = None,
    due_to: AwareDatetime | None = None,
    status: StatusFilter = None,
):
    """List tasks newest-first, or by due time inside [due_from, due_to) for calendars."""
    return service.list_tasks(
        conn, user, limit, offset, due_from=due_from, due_to=due_to, status=status
    )


@router.post(
    "/tasks/{task_id}/steps",
    response_model=Step,
    status_code=201,
    operation_id="createStep",
)
def create_step(task_id: UUID, data: StepCreate, conn: DB, user: User):
    return service.create_step(conn, user, task_id, data)


@router.patch("/tasks/{task_id}/steps/{step_id}", response_model=Step, operation_id="updateStep")
def update_step(task_id: UUID, step_id: UUID, data: StepUpdate, conn: DB, user: User):
    return service.update_step(conn, user, task_id, step_id, data)


@router.delete(
    "/tasks/{task_id}/steps/{step_id}",
    response_model=Success,
    operation_id="deleteStep",
)
def delete_step(task_id: UUID, step_id: UUID, conn: DB, user: User):
    service.delete_step(conn, user, task_id, step_id)
    return Success()


@router.post("/lists", response_model=TaskList, status_code=201, operation_id="createList")
def create_list(data: TaskListCreate, conn: DB, user: User):
    """Create a custom to-do list (Microsoft To Do style grouping)."""
    return service.create_list(conn, user, data.title)


@router.get("/lists", response_model=list[TaskList], operation_id="listLists")
def list_lists(conn: DB, user: User):
    """Custom to-do lists in manual order."""
    return service.list_lists(conn, user)


@router.patch("/lists/{list_id}", response_model=TaskList, operation_id="renameList")
def rename_list(list_id: UUID, data: TaskListUpdate, conn: DB, user: User):
    return service.rename_list(conn, user, list_id, data.title)


@router.delete("/lists/{list_id}", response_model=Success, operation_id="deleteList")
def delete_list(list_id: UUID, conn: DB, user: User):
    """Delete a list; its tasks become ungrouped, not deleted."""
    service.delete_list(conn, user, list_id)
    return Success()


@router.post("/focus", response_model=FocusRecord, status_code=201, operation_id="createFocus")
def create_focus(data: FocusCreate, conn: DB, user: User):
    """Record a finished Pomodoro/focus session; completed ones join the timeline."""
    return service.create_focus(conn, user, data)


@router.get("/focus", response_model=list[FocusRecord], operation_id="listFocus")
def list_focus(
    conn: DB,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Recent focus sessions, newest first."""
    return service.list_focus(conn, user, limit)


@router.get("/suggestions", response_model=list[TaskSuggestion], operation_id="listSuggestions")
def list_suggestions(conn: DB, user: User):
    """到期任务建议（同屏最多一条）；proactive 关闭或无可核实事实时为空。"""
    return service.list_suggestions(conn, user)


@router.post(
    "/suggestions/{suggestion_id}/dismiss",
    response_model=Success,
    operation_id="dismissSuggestion",
)
def dismiss_suggestion(suggestion_id: UUID, conn: DB, user: User):
    """先不用：该事实不再主动展示，不换措辞复活。"""
    service.dismiss_suggestion(conn, user, suggestion_id)
    return Success()


@router.post(
    "/suggestions/{suggestion_id}/postpone",
    response_model=Success,
    operation_id="postponeSuggestion",
)
def postpone_suggestion(suggestion_id: UUID, conn: DB, user: User):
    """稍后：次日 08:00 恢复候选（届时仍有效才展示）。"""
    service.postpone_suggestion(conn, user, suggestion_id)
    return Success()


@router.post(
    "/suggestions/{suggestion_id}/reschedule",
    response_model=Task,
    operation_id="rescheduleTaskFromSuggestion",
)
def reschedule_suggestion(suggestion_id: UUID, data: SuggestionReschedule, conn: DB, user: User):
    """确认行动：按方案改期；确认前重验状态与乐观锁，重复确认不重复执行。"""
    return service.reschedule_suggestion(conn, user, suggestion_id, data)
