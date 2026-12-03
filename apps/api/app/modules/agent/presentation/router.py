import base64
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from psycopg import Connection

from app.core import config
from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.agent.application import tools as app_tools
from app.modules.agent.application.initiative import answer as answer_inquiry
from app.modules.agent.application.initiative import dismiss as dismiss_inquiry
from app.modules.agent.application.initiative import initiative
from app.modules.agent.application.proactive import briefing, dismiss_briefing
from app.modules.agent.application.service import (
    current_status,
    delete_message,
    message_history,
    request_stop,
    send_message,
    stream_message,
    validate_context_refs,
)
from app.modules.agent.domain.actions import (
    ActionConfirm,
    ActionFeedback,
    ActionInput,
    AgentAction,
    AgentBriefing,
    AgentInquiry,
    Initiative,
    InquiryAnswer,
    ToolDescription,
)
from app.modules.agent.domain.models import (
    AgentImage,
    AgentStatus,
    ChatProvider,
    Message,
    MessageInput,
    StopInput,
)
from app.modules.agent.infrastructure.provider import default_provider, provider_for_tier
from app.modules.media import public as media_public

router = APIRouter(prefix="/agent", tags=["agent"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]


@router.get("/briefing", response_model=AgentBriefing | None, operation_id="getAgentBriefing")
def current_briefing(conn: DB, user: User):
    return briefing(conn, user)


@router.post("/briefing/{kind}/{item_id}/dismiss", operation_id="dismissAgentBriefing")
def dismiss_current_briefing(
    kind: Literal["task", "report", "recommendation"], item_id: UUID, conn: DB, user: User
):
    dismiss_briefing(conn, user, kind, item_id)
    return {"ok": True}


@router.get("/initiative", response_model=Initiative, operation_id="getAgentInitiative")
def current_initiative(conn: DB, user: User):
    """主页主动交互：智能体自陈状态 + 今日三问（含明日预告，供客户端排通知）。"""
    return initiative(conn, user)


@router.post(
    "/inquiries/{inquiry_id}/answer", response_model=AgentInquiry, operation_id="answerInquiry"
)
def answer_current_inquiry(inquiry_id: UUID, data: InquiryAnswer, conn: DB, user: User):
    return answer_inquiry(conn, user, inquiry_id, data)


@router.post("/inquiries/{inquiry_id}/dismiss", operation_id="dismissInquiry")
def dismiss_current_inquiry(inquiry_id: UUID, conn: DB, user: User):
    """先不用：本槽位不再追问；同槽位连续忽略三次后自动安静一周。"""
    dismiss_inquiry(conn, user, inquiry_id)
    return {"ok": True}


@router.get("/tools", response_model=list[ToolDescription], operation_id="getAgentTools")
def tool_catalogue(user: User):
    return [
        ToolDescription(
            name=t.name,
            description=t.description,
            input_schema=t.model.model_json_schema(),
            requires_confirmation=not t.query,
        )
        for t in app_tools.TOOLS.values()
    ]


@router.get("/actions", response_model=list[AgentAction], operation_id="getAgentActions")
def actions(conn: DB, user: User):
    return app_tools.list_actions(conn, user)


@router.post("/actions", operation_id="invokeAgentTool")
def invoke_tool(data: ActionInput, conn: DB, user: User):
    return app_tools.invoke(conn, user, data.tool, data.arguments, data.source_message_id)


@router.post(
    "/actions/{action_id}/confirm", response_model=AgentAction, operation_id="confirmAgentAction"
)
def confirm_action(action_id: UUID, data: ActionConfirm, conn: DB, user: User):
    return app_tools.confirm(conn, user, action_id, data.version)


@router.post("/actions/{action_id}/feedback", operation_id="feedbackAgentAction")
def feedback_action(action_id: UUID, data: ActionFeedback, conn: DB, user: User):
    app_tools.feedback(conn, user, action_id, data.action)
    return {"ok": True}


def get_provider() -> ChatProvider:
    return default_provider(config.settings)


@router.get("/status", response_model=AgentStatus, operation_id="getAgentStatus")
def status(user: User):
    return current_status()


@router.get("/messages", response_model=list[Message], operation_id="getMessages")
def messages(
    conn: DB,
    user: User,
    before: int | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    """单会话动态分页：不传 before 取最新一页，传最旧一条的 sequence 取更早一页。"""
    return message_history(conn, user, limit=limit, before=before)


@router.post("/messages", response_model=list[Message], status_code=201, operation_id="sendMessage")
def send(
    data: MessageInput,
    conn: DB,
    user: User,
    provider: ChatProvider = Depends(get_provider),
):
    """按请求选择分层模型：data.model_role 为空用默认对话层（自动路由）；带图片走多模态层。"""
    if data.model_role is not None:
        tier = config.settings.model_tier(data.model_role)
        if tier is None or not tier.enabled:
            raise HTTPException(status_code=400, detail="所选模型未接入，请选择已接入的模型")
        provider = provider_for_tier(config.settings, tier)
    return send_message(conn, user, data, provider)


@router.get("/images/{image_id}", response_model=AgentImage, operation_id="getAgentImage")
def image(image_id: UUID, conn: DB, user: User):
    """回读本人消息里的图片（JSON base64，与上传同一套传输约定）。"""
    loaded = media_public.load_image(conn, user, image_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    mime_type, data = loaded
    return AgentImage(mime_type=mime_type, data_base64=base64.b64encode(data).decode())


@router.post("/stream", operation_id="streamMessage")
def stream(
    data: MessageInput,
    conn: DB,
    user: User,
    provider: ChatProvider = Depends(get_provider),
):
    """流式聊天回合（NDJSON）：meta → delta* → done | stopped | error。

    带图片的回合复用非流式多模态链路，整段下发；客户端断开连接会中断生成。
    """
    if data.model_role is not None:
        tier = config.settings.model_tier(data.model_role)
        if tier is None or not tier.enabled:
            raise HTTPException(status_code=400, detail="所选模型未接入，请选择已接入的模型")
        provider = provider_for_tier(config.settings, tier)
    validate_context_refs(conn, user, data)
    return StreamingResponse(
        stream_message(conn, user, data, provider),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/stop", operation_id="stopGeneration")
def stop(data: StopInput, user: User):
    """中断一次进行中的流式生成；未命中活跃流时静默成功（幂等）。"""
    request_stop(user, str(data.request_id))
    return {"stopped": True}


@router.delete("/messages/{message_id}", status_code=204, operation_id="deleteMessage")
def remove_message(message_id: UUID, conn: DB, user: User):
    """删除一条用户消息及其回复（编辑重发场景）。"""
    delete_message(conn, user, message_id)
