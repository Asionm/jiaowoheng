"""One typed application tool catalogue, used by openJiuwen and the API.

Tools may read authorized data or persist a proposal. They never approve their
own writes, execute arbitrary shell, or impersonate a client timer.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.events import LifeEventInput
from app.modules.agent.application import recommendations
from app.modules.agent.domain.actions import AgentAction
from app.modules.agent.domain.personalization import AdoptTemplate
from app.modules.agent.infrastructure import actions as repo
from app.modules.bridge import public as bridge
from app.modules.health import public as health
from app.modules.identity import public as identity
from app.modules.journal import public as journal
from app.modules.knowledge import public as knowledge
from app.modules.planning import public as planning


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecommendationId(Empty):
    template_id: UUID


class RecommendationAdoption(AdoptTemplate):
    template_id: UUID


class TaskQuery(Empty):
    status: Literal["pending", "completed", "cancelled"] | None = None
    limit: int = Field(default=30, ge=1, le=100)


class TaskId(Empty):
    task_id: UUID


class ChangeTask(planning.TaskUpdate):
    task_id: UUID


class AddStep(planning.StepCreate):
    task_id: UUID


class ChangeStep(planning.StepUpdate):
    task_id: UUID
    step_id: UUID


class StepId(TaskId):
    step_id: UUID


class ListTitle(Empty):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")


class ListId(Empty):
    list_id: UUID


class RenameList(ListTitle):
    list_id: UUID


class HealthQuery(Empty):
    day: date


class FocusInput(Empty):
    minutes: int = Field(default=25, ge=1, le=240)
    task_id: UUID | None = None


class PageInput(Empty):
    page: Literal["agent", "health", "planning", "journal", "settings"]


class PreferenceInput(Empty):
    changes: dict[str, bool]


class ProfileInput(Empty):
    display_name: str = Field(min_length=1, max_length=100, pattern=r"\S")


class KnowledgeSearch(Empty):
    query: str = Field(min_length=2, max_length=200, pattern=r"\S")
    concepts: tuple[str, ...] = Field(
        default=(),
        description=(
            "本体概念路径，可写一级域或子树（如 sleep-circadian、nutrition-diet/macronutrients）；"
            "问法搜不到时换概念再查一次"
        ),
    )
    predicate: knowledge.Predicate | None = Field(
        default=None,
        description="这句话要的结论类型：reference_range 参考区间、red_flag 红旗信号、"
        "recommend 建议、mechanism 原理……",
    )
    scenes: tuple[str, ...] = Field(
        default=(),
        description="场景 slug，如 exam-week、dorm-night、gym-training；"
        "上下文里提到、但这句话没说时用它",
    )
    audience: dict[str, str] = Field(
        default_factory=dict,
        description=(
            '用户自己说过或档案里写着的身体状态，写成 {"维度": "取值"}；'
            f"可用：{knowledge.AUDIENCE_HINT}。没说过的别猜——猜错就把不适用的数值递回去"
        ),
    )
    limit: int = Field(default=5, ge=1, le=8)


class KnowledgeRead(Empty):
    assertion_id: str = Field(min_length=3, max_length=120, pattern=r"\S")


class DesktopTaskRef(Empty):
    task_id: UUID


class DesktopAssign(Empty):
    device_id: UUID
    agent: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=1, max_length=4000)
    workdir: str = Field(default="", max_length=500)
    permission_mode: Literal["auto", "ask"] = "auto"
    model_role: Literal["strong", "standard", "multimodal"] | None = None
    todo_id: UUID | None = Field(
        default=None, description="关联已有待办的 ID；先查询确认，不凭空新建"
    )


class DesktopDecision(Empty):
    task_id: UUID
    approved: bool
    reason: str | None = Field(default=None, max_length=200)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    model: type[BaseModel]
    title: str
    scope: str | None = None
    query: bool = False


TOOLS = {
    t.name: t
    for t in [
        Tool(
            "get_recommendations",
            "查询后端实际计算的适合用户的清单推荐。",
            Empty,
            "推荐清单",
            query=True,
        ),
        Tool(
            "get_recommendation",
            "查看推荐清单的完整任务和步骤。",
            RecommendationId,
            "查看推荐清单",
            query=True,
        ),
        Tool(
            "adopt_recommended_list",
            "提出采纳清单，用户确认后创建列表和待办。",
            RecommendationAdoption,
            "加入推荐清单",
        ),
        Tool(
            "get_tasks",
            "查询真实待办和版本；修改前先获取 ID 与 version。",
            TaskQuery,
            "查询待办",
            "planning",
            True,
        ),
        Tool("get_task", "查看待办详情及步骤。", TaskId, "查看待办", "planning", True),
        Tool("get_lists", "查看用户待办列表。", Empty, "查看列表", "planning", True),
        Tool(
            "get_focus_records",
            "查看实际已保存专注，不表示启动计时。",
            Empty,
            "查看专注",
            "planning",
            True,
        ),
        Tool(
            "get_health_records",
            "按本地日期查看本人已授权健康记录。",
            HealthQuery,
            "查看健康记录",
            "health",
            True,
        ),
        Tool("get_preferences", "查看偏好和授权，不含凭据。", Empty, "查看设置", None, True),
        Tool(
            "knowledge_search",
            "查健康知识库。回答健康结论前先查；字面搜不到时用 concepts 换一个本体概念再查一次。"
            "返回 gap=true 时如实说明知识库没有依据，不要凭常识补——锚点只改召回，改不了这个判断。"
            "每条的 expired=true 表示已过复核期限：资料待核对，不照念它的数值与电话渠道。"
            "requires_referral 的条目在 referral_targets 里给出转介去向名称："
            "'该找谁'照它念，不自己补科室、机构或号码。"
            "audience 只在用户明说或档案里写着时才传；标了「人群 X」的条目是写给 X 的，"
            "没标的是通用口径，念给孕期等人群时要说明可能需要按专业人员意见收紧。"
            "覆盖哪几类、哪类资料薄以系统提示里的知识库覆盖地图为准。",
            KnowledgeSearch,
            "查健康知识库",
            None,
            True,
        ),
        Tool(
            "knowledge_read",
            "按条目 ID 展开知识条目的完整正文、逐字引文出处与转介去向，用于给出可核对的依据。",
            KnowledgeRead,
            "查看知识条目出处",
            None,
            True,
        ),
        Tool(
            "desktop_status",
            "查看桌面 Agent 全景：设备在线、活跃任务数、最近任务与状态计数、正在等审批的任务。"
            "用户问「桌面/电脑/Agent 在干什么、进度如何、有没有卡住」时先调它；"
            "之后要深入某个任务再调 desktop_task 或 desktop_digest。",
            Empty,
            "查看桌面任务",
            None,
            True,
        ),
        Tool(
            "desktop_task",
            "查看一个桌面任务的执行情况：状态、关键事件采样、Agent 的最后回答与产物清单。"
            "用户想直接看桌面 Agent 的原话回答时，引用 last_agent_message，"
            "回答里注明完整时间线在手机「桌面」页该任务详情里。",
            DesktopTaskRef,
            "查看桌面任务详情",
            None,
            True,
        ),
        Tool(
            "desktop_digest",
            "采样一个桌面任务的事件生成总结素材。拿到素材后按固定三段总结，"
            "全篇不超过 600 字：干了什么（做了哪些事、改了哪些文件）；"
            "结果与产物（终态、退出码、产物清单）；异常与待办（错误、还在等审批、失败原因）。"
            "数值、文件名、报错原文照素材念，素材里没有的不要编；"
            "素材的 messages/source=agent 才是 Agent 的回答，source=user 是用户追加的指令。",
            DesktopTaskRef,
            "总结桌面任务",
            None,
            True,
        ),
        Tool(
            "desktop_devices",
            "查看可指派的桌面设备：设备名、是否在线、可用的 Agent、白名单工作目录。"
            "用户想派活给桌面时先调它选定 device_id、agent 与 workdir。",
            Empty,
            "查看可指派设备",
            None,
            True,
        ),
        Tool(
            "desktop_assign",
            "提出把任务指派给桌面 Agent 执行，用户确认候选卡后才真正下发。"
            "先调 desktop_devices 拿设备、可用 Agent 与白名单目录；"
            "title 一句话，prompt 用用户原话加必要的工程化改写，"
            "workdir 只从该设备白名单里选（没有合适目录就留空）。"
            "设备离线也能指派（确认后排队，设备上线自动执行）；"
            "没有已配对设备时如实说明并给出路，不要编造设备。",
            DesktopAssign,
            "指派桌面任务",
            None,
        ),
        Tool(
            "desktop_overview",
            "监督者视角的桌面全景：每台设备一行（在线/可用 Agent），每个任务一行"
            "（标题/Agent/状态/起止时间），并单独列出异常清单——"
            "等待审批、失败、排队超过租约期。用户说「帮我盯着/全面看一下/当主管汇报」时用它。",
            Empty,
            "桌面全景",
            None,
            True,
        ),
        Tool(
            "desktop_decide",
            "对等待审批的桌面任务提出批准或拒绝，用户确认候选卡后才下发决定。"
            "只对 desktop_status/desktop_overview 里 state=awaiting_approval 的任务使用；"
            "拒绝要说清 reason。决定只是表态，是否真的执行由那台桌面说了算。",
            DesktopDecision,
            "审批桌面任务",
            None,
        ),
        Tool(
            "create_task",
            "提出创建待办，用户确认后才保存；日期须带时区。",
            planning.TaskCreate,
            "添加待办",
        ),
        Tool(
            "update_task",
            "提出编辑、改期、完成/重开/取消、星标待办，必须使用查询得到的最新版本。",
            ChangeTask,
            "调整待办",
            "planning",
        ),
        Tool("create_step", "提出添加待办步骤，确认后保存。", AddStep, "添加待办步骤", "planning"),
        Tool("update_step", "提出编辑/勾选步骤。", ChangeStep, "更新待办步骤", "planning"),
        Tool("delete_step", "提出删除步骤。", StepId, "删除待办步骤", "planning"),
        Tool("create_list", "提出新建待办列表。", ListTitle, "新建列表"),
        Tool("rename_list", "提出重命名列表。", RenameList, "重命名列表", "planning"),
        Tool("delete_list", "提出删除列表，待办会保留。", ListId, "删除列表", "planning"),
        Tool(
            "record_meal",
            "根据用户明确提供的餐食提出记录，不猜份量或热量。",
            health.MealCreate,
            "记录饮食",
        ),
        Tool(
            "record_exercise",
            "根据用户明确陈述的运动及实际时长提出记录。",
            health.ExerciseCreate,
            "记录运动",
        ),
        Tool(
            "record_checkin",
            "用户说心情/压力/精力/睡眠时整理自报候选，mood_note 保留原意；"
            "没有明确数字不可猜评分，确认后保存。",
            health.CheckinCreate,
            "记下身心状态",
        ),
        Tool(
            "start_focus",
            "提出在当前客户端打开番茄钟；确认后才计时，不会伪造完成记录。",
            FocusInput,
            "开始专注",
        ),
        Tool("open_page", "提出打开软件页面或设置，确认后由客户端导航。", PageInput, "打开页面"),
        Tool(
            "update_preferences",
            "提出更改指定偏好开关；changes 只能使用已存在的布尔偏好键。",
            PreferenceInput,
            "调整设置",
        ),
        Tool("update_profile", "提出修改用户称呼。", ProfileInput, "修改称呼"),
    ]
}


def _allowed_params(tool: Tool) -> str:
    return "、".join(tool.model.model_fields) or "（该工具不需要参数）"


def validate(name: str, arguments: dict) -> BaseModel:
    """把模型给的参数收进工具自己的 schema。

    422 必须指名是哪个字段不对、合法字段有哪些：只说"参数不完整"，下一轮
    ReAct 还是猜同样的键，反复失败后就只剩一句口头答应留在屏幕上。
    """
    tool = TOOLS.get(name)
    if tool is None:
        raise HTTPException(400, "不支持的工具")
    unknown = sorted(set(arguments) - set(tool.model.model_fields))
    if unknown:
        raise HTTPException(
            422,
            f"工具 {name} 不接受参数 {'、'.join(unknown)}；"
            f"可用参数：{_allowed_params(tool)}。请去掉多余参数后重试",
        )
    try:
        value = tool.model.model_validate(arguments)
    except ValidationError as exc:
        detail = "；".join(
            f"{'.'.join(str(part) for part in item['loc']) or '参数'} {item['msg']}"
            for item in exc.errors()
        )
        raise HTTPException(
            422,
            f"工具 {name} 参数不符合约束（{detail}）；可用参数：{_allowed_params(tool)}",
        ) from exc
    if name == "update_preferences":
        available = sorted(identity.Preferences.model_fields)
        unknown_keys = sorted(set(value.changes) - set(available))
        if unknown_keys or not value.changes:
            named = f" {'、'.join(unknown_keys)} 不是偏好键" if unknown_keys else "不能为空"
            raise HTTPException(
                422,
                f"changes 只能使用已存在的布尔偏好键（{named}）；可用键：{'、'.join(available)}",
            )
    return value


def _authorize(conn, user, tool, arguments=None):
    me = identity.profile(conn, user)
    scope = tool.scope
    if tool.name == "start_focus" and arguments and arguments.get("task_id"):
        scope = "planning"
    if scope and not getattr(me.preferences, f"agent_{scope}_access"):
        raise HTTPException(
            403, f"请先允许 Agent 读取{('健康' if scope == 'health' else '计划')}数据"
        )
    return me


def _desktop_brief(task_row: dict) -> dict:
    """任务行压成秘书汇报视图：只留进度/结果字段，prompt 全文不进聊天上下文。"""
    return {
        "id": task_row["id"],
        "title": task_row["title"],
        "agent": task_row["agent"],
        "state": task_row["state"],
        "device_id": task_row.get("device_id"),
        "origin": task_row.get("origin"),
        "created_at": task_row.get("created_at"),
        "started_at": task_row.get("started_at"),
        "finished_at": task_row.get("finished_at"),
        "result_summary": (task_row.get("result_summary") or "")[:300] or None,
        "error_code": task_row.get("error_code") or None,
        "exit_code": task_row.get("exit_code"),
    }


def _desktop_status(conn, user):
    overview = bridge.status(conn, user)
    device_rows = bridge.devices(conn, user)
    rows = bridge.tasks(conn, user, limit=20)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return {
        "online_devices": overview["online_devices"],
        "devices_total": overview["devices"],
        "active_tasks": overview["active_tasks"],
        "devices": [
            {
                "name": row["name"],
                "online": row["online"],
                "agents": [
                    agent.get("id")
                    for agent in (row.get("agents") or [])
                    if isinstance(agent, dict)
                ],
                "last_seen_at": row["last_seen_at"],
            }
            for row in device_rows
        ],
        "recent_state_counts": counts,
        "recent_tasks": [_desktop_brief(row) for row in rows[:10]],
        "awaiting_approval": [
            {"id": row["id"], "title": row["title"], "agent": row["agent"]}
            for row in rows
            if row["state"] == "awaiting_approval"
        ],
    }


def _desktop_task(conn, user, task_id):
    sampled = bridge.task_event_sample(conn, user, task_id)
    sample = sampled["sample"]
    last_agent = next(
        (m["text"] for m in reversed(sample["messages"]) if m["source"] == "agent"),
        None,
    )
    return {
        "task": _desktop_brief(sampled["task"]),
        "sample": sample,
        "last_agent_message": last_agent,
    }


def _desktop_digest(conn, user, task_id):
    sampled = bridge.task_event_sample(conn, user, task_id)
    return {
        "task": _desktop_brief(sampled["task"]),
        "material": sampled["sample"],
        "note": "按工具说明的三段式总结；只有这份素材，不要臆测未记录的细节。",
    }


def _desktop_overview(conn, user):
    rows = bridge.tasks(conn, user, limit=50)
    now = datetime.now(UTC)
    # task_view 里的时间是 ISO 字符串；排队/接单超过租约期（24h）视为停滞。
    stalled = []
    for row in rows:
        if row["state"] not in bridge.ACTIVE_STATES[:2] or not row["created_at"]:
            continue
        created = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
        if (now - created).total_seconds() > 24 * 3600:
            stalled.append(_desktop_brief(row))
    return {
        "devices": [
            {
                "name": row["name"],
                "online": row["online"],
                "agents": [
                    agent.get("id")
                    for agent in (row.get("agents") or [])
                    if isinstance(agent, dict)
                ],
            }
            for row in bridge.devices(conn, user)
        ],
        "tasks": [_desktop_brief(row) for row in rows],
        "anomalies": {
            "awaiting_approval": [
                {"id": row["id"], "title": row["title"], "agent": row["agent"]}
                for row in rows
                if row["state"] == "awaiting_approval"
            ],
            "failed": [_desktop_brief(row) for row in rows if row["state"] == "failed"],
            "stalled_over_lease": stalled,
        },
    }


def _desktop_devices(conn, user):
    devices = []
    for row in bridge.devices(conn, user):
        workspaces = (row.get("policy") or {}).get("workspaces") or []
        devices.append(
            {
                "id": row["id"],
                "name": row["name"],
                "online": row.get("online"),
                "agents": [
                    {"id": agent.get("id"), "available": agent.get("available", True)}
                    for agent in (row.get("agents") or [])
                    if isinstance(agent, dict)
                ],
                "workspaces": [w for w in workspaces if isinstance(w, str)][:10],
            }
        )
    return {"devices": devices}


def _assign_checks(conn, user, value) -> dict:
    """指派候选生成前的预检：设备/Agent/白名单的问题在这里就给人话出路，
    而不是等用户确认后才 422 打回。返回写进候选卡证据的摘要。"""
    devices = bridge.devices(conn, user)
    if not devices:
        raise HTTPException(
            409,
            "还没有已配对的桌面设备。请先在桌面电脑上打开交我衡桌面助手并登录完成配对，再回来指派",
        )
    device = next((item for item in devices if item["id"] == str(value.device_id)), None)
    if device is None:
        names = "、".join(item["name"] for item in devices)
        raise HTTPException(
            404, f"设备不存在或已吊销；可选设备：{names}。先调 desktop_devices 核对"
        )
    available = [
        agent.get("id")
        for agent in (device.get("agents") or [])
        if isinstance(agent, dict) and agent.get("available", True)
    ]
    if available and value.agent not in available:
        raise HTTPException(
            422,
            f"设备「{device['name']}」没有可用的 Agent {value.agent}；"
            f"可用：{'、'.join(available)}。改用其中之一",
        )
    workspaces = [
        item
        for item in ((device.get("policy") or {}).get("workspaces") or [])
        if isinstance(item, str)
    ]
    if workspaces and value.workdir:
        roots = [item.replace("\\", "/").rstrip("/") for item in workspaces]
        target = value.workdir.replace("\\", "/").rstrip("/")
        if not any(target == root or target.startswith(root + "/") for root in roots):
            raise HTTPException(
                422,
                f"工作目录不在设备「{device['name']}」的白名单内；可选目录："
                f"{'、'.join(workspaces[:8])}",
            )
    return {
        "device_name": device["name"],
        "agent": value.agent,
        "permission_mode": value.permission_mode,
        "queued_until_online": not device.get("online"),
    }


def _execute(conn, user, name, value, *, proposal_id=None):
    if name == "get_recommendations":
        return recommendations.recommendations(conn, user)[:3]
    if name == "get_recommendation":
        return recommendations.get_recommendation(conn, user, value.template_id)
    if name == "adopt_recommended_list":
        return recommendations.adopt(conn, user, value.template_id, value)
    if name == "get_tasks":
        return planning.list_tasks(conn, user, value.limit, 0, status=value.status)
    if name == "get_task":
        return planning.get_task_detail(conn, user, value.task_id)
    if name == "get_lists":
        return planning.list_lists(conn, user)
    if name == "get_focus_records":
        return planning.list_focus(conn, user, 30)
    if name == "get_health_records":
        return {
            key: fn(conn, user, 100, 0, str(value.day))
            for key, fn in [
                ("meals", health.list_meals),
                ("exercises", health.list_exercises),
                ("checkins", health.list_checkins),
            ]
        }
    if name == "get_preferences":
        return identity.profile(conn, user)
    if name == "knowledge_search":
        payload = jsonable_encoder(
            knowledge.search(
                conn,
                value.query,
                limit=value.limit,
                concepts=value.concepts,
                predicates=() if value.predicate is None else (value.predicate,),
                scenes=value.scenes,
                audience=value.audience,
            ).to_dict()
        )
        # 排序明细是给离线评测用的，塞进上下文只会挤掉模型要用的内容。
        for hit in payload.get("hits", []):
            hit.pop("explain", None)
        return payload
    if name == "knowledge_read":
        return knowledge.read(conn, value.assertion_id)
    if name == "desktop_status":
        return _desktop_status(conn, user)
    if name == "desktop_task":
        return _desktop_task(conn, user, value.task_id)
    if name == "desktop_digest":
        return _desktop_digest(conn, user, value.task_id)
    if name == "desktop_devices":
        return _desktop_devices(conn, user)
    if name == "desktop_overview":
        return _desktop_overview(conn, user)
    if name == "desktop_decide":
        return bridge.decide_task(
            conn,
            user,
            task_id=value.task_id,
            approved=value.approved,
            reason=value.reason,
        )
    if name == "desktop_assign":
        return bridge.create_task(
            conn,
            user,
            device_id=value.device_id,
            agent=value.agent,
            title=value.title,
            prompt=value.prompt,
            workdir=value.workdir,
            permission_mode=value.permission_mode,
            model_role=value.model_role,
            todo_id=value.todo_id,
            origin_ref=proposal_id,
            idempotency_key=f"agent:{proposal_id}" if proposal_id else None,
        )
    if name == "create_task":
        return planning.create_task(conn, user, value)
    if name == "update_task":
        data = planning.TaskUpdate.model_validate(
            value.model_dump(exclude={"task_id"}, exclude_unset=True)
        )
        return planning.update_task(conn, user, value.task_id, data)
    if name == "create_step":
        return planning.create_step(
            conn, user, value.task_id, planning.StepCreate(title=value.title)
        )
    if name == "update_step":
        data = planning.StepUpdate.model_validate(
            value.model_dump(exclude={"task_id", "step_id"}, exclude_unset=True)
        )
        return planning.update_step(conn, user, value.task_id, value.step_id, data)
    if name == "delete_step":
        planning.delete_step(conn, user, value.task_id, value.step_id)
        return {"deleted": True}
    if name == "create_list":
        return planning.create_list(conn, user, value.title)
    if name == "rename_list":
        return planning.rename_list(conn, user, value.list_id, value.title)
    if name == "delete_list":
        planning.delete_list(conn, user, value.list_id)
        return {"deleted": True, "tasks_preserved": True}
    if name == "record_meal":
        return health.create_meal(conn, user, value)
    if name == "record_exercise":
        return health.create_exercise(conn, user, value)
    if name == "record_checkin":
        return health.create_checkin(conn, user, value)
    if name == "update_preferences":
        return identity.change_preferences(conn, user, value.changes)
    if name == "update_profile":
        me = identity.profile(conn, user)
        return identity.change_profile(conn, user, value.display_name, me.timezone)
    if name == "start_focus":
        label = "自由专注"
        if value.task_id:
            label = planning.get_task_detail(conn, user, value.task_id).task.title
        return {
            "client_action": "start_focus",
            "minutes": value.minutes,
            "task_id": str(value.task_id) if value.task_id else None,
            "task_label": label,
        }
    if name == "open_page":
        return {"client_action": "open_page", "page": value.page}
    raise HTTPException(400, "工具未接入")


def action_view(row):
    action = row["proposed_tools"][0]
    return AgentAction(
        id=row["id"],
        title=TOOLS[action["tool"]].title,
        tool=action["tool"],
        arguments=action["arguments"],
        evidence=row["evidence"],
        status=row["status"],
        version=row["version"],
        expires_at=row["expires_at"],
        source_message_id=row["source_message_id"],
        result=row["result"],
    )


def invoke(conn, user, name, arguments, source_message_id=None):
    value = validate(name, arguments)
    tool = TOOLS[name]
    _authorize(conn, user, tool, arguments)
    if tool.query:
        return {"status": "read", "data": jsonable_encoder(_execute(conn, user, name, value))}
    params = value.model_dump(mode="json", exclude_unset=True)
    # A model may refine a client command on a later ReAct iteration. Keep one
    # current card for this turn, with a new version, rather than two timers.
    single = name in ("start_focus", "open_page", "record_checkin", "update_profile")
    key = hashlib.sha256(
        json.dumps(
            [str(source_message_id), name, "single" if single else params], sort_keys=True
        ).encode()
    ).hexdigest()
    # Include the message identity: unrelated later requests may legitimately repeat an action.
    if source_message_id is None:
        raise HTTPException(400, "操作提案必须关联当前用户消息")
    if not repo.owned_source(conn, user, source_message_id):
        raise HTTPException(404, "原消息不存在")
    evidence = {"source": "用户本轮对话", "requires_confirmation": True}
    if name == "desktop_decide":
        # 预检放在通用待办证据之前：桌面任务的 task_id 不是待办，不能走 get_task_detail。
        task = bridge.task(conn, user, value.task_id)
        if task["state"] != "awaiting_approval":
            raise HTTPException(
                409,
                f"任务《{task['title']}》当前是 {task['state']}，不在等待审批，无需表态",
            )
        evidence["target_title"] = task["title"]
        evidence["decision"] = "批准执行" if value.approved else "拒绝执行"
    elif hasattr(value, "task_id") and value.task_id:
        detail = planning.get_task_detail(conn, user, value.task_id)
        evidence["target_title"] = detail.task.title
        if hasattr(value, "step_id"):
            step = next((item for item in detail.steps if item.id == value.step_id), None)
            if step is None:
                raise HTTPException(404, "步骤不存在")
            evidence["step_title"] = step.title
    if hasattr(value, "list_id") and value.list_id and name in ("rename_list", "delete_list"):
        target = next(
            (item for item in planning.list_lists(conn, user) if item["id"] == value.list_id), None
        )
        if target is None:
            raise HTTPException(404, "列表不存在")
        evidence["target_title"] = target["title"]
    if name == "desktop_assign":
        # 预检在候选卡落库前做：设备/Agent/白名单的问题现在就给人话出路。
        evidence.update(_assign_checks(conn, user, value))
        if value.todo_id:
            evidence["todo_title"] = planning.get_task_detail(conn, user, value.todo_id).task.title
    row = repo.propose(conn, user, key, evidence, name, params, source_message_id)
    return {
        "status": "awaiting_confirmation" if row["status"] == "pending" else "handled",
        "proposal": action_view(row).model_dump(mode="json"),
        "message": "操作尚未执行，请用户在候选卡确认"
        if row["status"] == "pending"
        else "本轮提案已处理，不新增或修改已处理操作；如需调整请用户重新提出",
    }


def list_actions(conn, user):
    return [action_view(r) for r in repo.pending(conn, user)]


def confirm(conn, user, action_id, version):
    row = repo.get_locked(conn, user, action_id)
    if row is None:
        raise HTTPException(404, "操作提案不存在")
    if not row["source_message_id"] or not row["proposed_tools"]:
        raise HTTPException(409, "这不是可执行的操作提案")
    action = action_view(row)
    _authorize(conn, user, TOOLS[action.tool], action.arguments)
    if action.status == "executed":
        return action
    if (
        action.status != "pending"
        or action.version != version
        or action.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "操作提案已变化或过期，请重新生成")
    value = validate(action.tool, action.arguments)
    result = jsonable_encoder(
        _execute(conn, user, action.tool, value, proposal_id=action_id)
        if action.tool == "desktop_assign"
        else _execute(conn, user, action.tool, value)
    )
    saved = repo.executed(conn, user, action_id, action.tool, action.arguments, result)
    journal.append_event(
        conn,
        LifeEventInput(
            user_id=user,
            source_module="agent",
            source_entity_id=action_id,
            event_type="agent.action.executed.v1",
            occurred_at=datetime.now(UTC),
            status="recorded",
            title=("已准备客户端操作：" if "client_action" in result else "已执行：")
            + action.title,
        ),
    )
    return action_view(saved)


def feedback(conn, user, action_id, decision):
    if not repo.feedback(conn, user, action_id, decision):
        raise HTTPException(409, "提案已处理，请刷新")
