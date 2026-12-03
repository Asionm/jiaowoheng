import base64
import json
import logging
import re
import threading
import urllib.request
from collections.abc import Iterator
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg import Connection, connect
from psycopg.rows import dict_row

from app.core import config
from app.modules.agent.application import profiling, recommendations
from app.modules.agent.domain.models import AgentModelInfo, AgentStatus, ChatProvider
from app.modules.agent.infrastructure import actions as action_repo
from app.modules.agent.infrastructure import repository as repo
from app.modules.agent.infrastructure.provider import (
    FALLBACK_NOTE,
    MAX_REPLY_CHARS,
    GenerationCancelled,
    ImageTurnProvider,
    LocalRulesProvider,
    ModelUnavailable,
    default_provider,
)
from app.modules.identity.public import consent_map, lock_consents, profile
from app.modules.integrations import public as integrations
from app.modules.journal.public import overview
from app.modules.knowledge import public as knowledge
from app.modules.media import public as media_public
from app.modules.media.public import InvalidImage

# ---- 上下文窗口预算：用户不可见，全部在后端组装 ----
MEMORY_COUNT = 8  # 注入的长期记忆条数
GROUNDING_ITEMS = 4  # 每轮预取的知识依据条数
RECENT_MESSAGES = 20  # 近期对话窗口条数
RECENT_WINDOW_CHARS = 6000  # 近期对话字符预算，超预算从最旧开始裁剪
EXTRACT_MAX_FACTS = 3  # 每轮最多沉淀的记忆条数
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def validate_context_refs(conn, user, data, shared=False):
    integrations.context_signals(conn, user, data.context_refs, shared=shared)


def _external_context(conn, user, data):
    signals = integrations.context_signals(conn, user, data.context_refs)
    return {"external_signals": "\n".join(f"模拟{r['kind']}记录：{r['content']}" for r in signals)}


def _recommendation_context(conn, user, text):
    if "清单" in text and any(word in text for word in ("推荐", "加入", "添加", "采纳")):
        items = recommendations.recommendations(conn, user)
        return {
            "recommendation_summary": "\n".join(f"{r.title}：{r.reason}" for r in items[:3]),
            "recommendation_items": [r.model_dump(mode="json") for r in items],
        }
    return {}


def current_status() -> AgentStatus:
    from app.modules.agent.application.tools import TOOLS

    s = config.settings
    chat = s.chat_model
    if chat is None:
        return AgentStatus(
            models=[
                AgentModelInfo(
                    role=tier.role,
                    label=tier.label,
                    model=tier.model if tier.enabled else "",
                    connected=tier.enabled,
                )
                for tier in s.all_models
            ]
        )
    return AgentStatus(
        tool_count=len(TOOLS),
        mode="llm",
        label=f"大模型助手 · {chat.model}",
        model_connected=True,
        capabilities=[
            "消息记录",
            "自然语言问答",
            "授权数据查询",
            "待办/列表/步骤操作提案",
            "健康与心情记录提案",
            "打开页面与番茄钟",
            "设置调整",
            "模型日记与周记",
        ],
        models=[
            AgentModelInfo(
                role=tier.role,
                label=tier.label,
                model=tier.model if tier.enabled else "",
                connected=tier.enabled,
                active=tier.role == chat.role,
            )
            for tier in s.all_models
        ],
    )


def build_context(conn: Connection, user) -> dict:
    """组装分层上下文：人设与规则由 provider 生成，这里提供档案/记忆/数据摘要/近期窗口。"""
    me = profile(conn, user)
    allowed_health = me.preferences.agent_health_access
    allowed_plan = me.preferences.agent_planning_access
    now = datetime.now(ZoneInfo(me.timezone))
    summary = ""
    if allowed_health or allowed_plan:
        summary = overview(
            conn, user, now.date(), me.timezone, allowed_health, allowed_plan
        ).summary

    history = repo.list_messages(conn, user, limit=RECENT_MESSAGES)
    # 字符预算：保留最近的消息，超出预算的从最旧一侧裁掉。
    budget, kept = RECENT_WINDOW_CHARS, []
    for row in reversed(history):
        text = row["content"]
        if len(text) > budget:
            break
        budget -= len(text)
        kept.append(row)
    kept.reverse()

    grants = consent_map(conn, user)
    memories = [
        row["content"]
        for row in repo.list_memories(conn, user, MEMORY_COUNT)
        if row["source_scope"] is None or grants.get(row["source_scope"], False)
    ]
    memories.extend(row["content"] for row in profiling.visible_facts(conn, user)[:8])
    return {
        "user_name": me.display_name,
        "now": f"{now.year}年{now.month}月{now.day}日 {WEEKDAYS[now.weekday()]} "
        f"{now.hour:02d}:{now.minute:02d}（{me.timezone}）",
        "authorized": allowed_health or allowed_plan,
        "summary": summary,
        "memories": memories,
        "history": [
            {"role": row["role"], "content": row["content"]}
            for row in kept
            if row["role"] in ("user", "assistant")
        ],
    }


def _knowledge_context(conn: Connection, question: str) -> dict:
    """为本次提问预取知识依据。

    知识库不可用时如实标成 unavailable，让提示层说明"这次给不出有依据的答案"，
    不能静默退化成无依据生成——那正是用户最容易被误导的场合。

    求助信号另外判：它走词表、不碰数据库，所以库坏了或判缺口时照样说得出"这句话要先给求助路径"。
    少了这一步，危机提问在这两种状态下只会收到"资料里没有依据"，而 §7.1 要的是即时求助指引。
    """
    text = " ".join((question or "").split())
    if len(text) < 2:
        # 纯图片回合或"嗯"这类无文字提问：不检索，也不谎称查过没查到。
        return {}
    # 依据块里有没有渠道不用另外标记：每条都写着 safety_class，模型看得到。
    crisis = knowledge.help_seeking(text)

    def mark(payload: dict) -> dict:
        return {**payload, "crisis_signal": True} if crisis else payload

    try:
        result = knowledge.search(conn, text, limit=GROUNDING_ITEMS)
    except knowledge.KnowledgeError:
        logging.info("knowledge retrieval unavailable; replying without grounding")
        return mark({"knowledge_status": "unavailable", "grounding": ""})
    catalog = knowledge.capability_block(conn)
    if result.gap or not result.hits:
        return mark({"knowledge_status": "gap", "grounding": "", "knowledge_catalog": catalog})
    return mark(
        {
            "knowledge_status": "grounded",
            "grounding": knowledge.grounding_block(result, max_items=GROUNDING_ITEMS),
            "knowledge_catalog": catalog,
        }
    )


def send_message(conn: Connection, user, data, provider: ChatProvider | None = None):
    validate_context_refs(conn, user, data, shared=True)
    message, created = repo.insert_request(conn, user, data)
    if created and data.revises_message_id:
        action_repo.dismiss_source(conn, user, data.revises_message_id)
    if not created:
        existing = repo.get_reply(conn, message["id"])
        if existing:
            return [message, existing]
    image_provider = None
    if data.image is not None:
        # 图片回合：先落媒体资产并挂到用户消息上（同事务，校验失败整体回滚）。
        try:
            raw = base64.b64decode(data.image.data_base64, validate=True)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "图片数据无效") from exc
        if message["attachment_id"] is None:
            try:
                attachment_id = media_public.save_image(conn, user, data.image.mime_type, raw)
            except InvalidImage as exc:
                raise HTTPException(400, str(exc)) from exc
            repo.set_attachment(conn, message["id"], attachment_id)
            message = repo.get_message(conn, user, message["id"])
        else:
            loaded = media_public.load_image(conn, user, message["attachment_id"])
            if loaded is None:
                raise HTTPException(404, "原图片不存在")
            mime, raw = loaded
            data = data.model_copy(
                update={
                    "image": data.image.model_copy(
                        update={
                            "mime_type": mime,
                            "data_base64": base64.b64encode(raw).decode(),
                        }
                    )
                }
            )
        image_provider = ImageTurnProvider(
            config.settings, data.image.mime_type, data.image.data_base64
        )
    context = build_context(conn, user)
    context.update(_external_context(conn, user, data))
    context.update(_recommendation_context(conn, user, data.content))
    from app.modules.agent.infrastructure.tool_runtime import ToolRuntime

    context["tool_runtime"] = ToolRuntime(config.settings.database_url, user, message["id"])
    context.update(_knowledge_context(conn, data.content))
    # Persist the user message before the external call: the model runs outside
    # any transaction, and the reply is saved in a short transaction afterwards.
    conn.commit()
    content = _generate_reply(
        image_provider or provider or default_provider(config.settings),
        data.content.strip(),
        context,
    )
    content = _proposal_receipt(conn, user, message["id"], content)
    reply = repo.insert_reply(conn, user, message["id"], content)
    _extract_memories_async(user, data.content.strip(), content, message["id"])
    return [message, reply]


def _generate_reply(provider: ChatProvider, content: str, context: dict) -> str:
    try:
        return provider.reply(content, context)
    except Exception:
        if isinstance(provider, LocalRulesProvider):
            raise
        logging.exception("agent chat model call failed; degrading to local rules")
        # Honest degradation: the user still gets an answer and can see the mode.
        return LocalRulesProvider().reply(content, context) + FALLBACK_NOTE


def _proposal_receipt(conn, user, message_id, fallback):
    rows = action_repo.pending(conn, user, message_id)
    if not rows:
        return fallback
    if any(r["proposed_tools"][0]["tool"] == "desktop_assign" for r in rows):
        return "桌面任务已整理好，交给电脑后可以继续聊天。"
    return "已整理好，下面可以直接操作。" if len(rows) == 1 else "这几项已整理好，可以逐项处理。"


# ---- 流式生成：NDJSON 事件流（meta/delta/done/stopped/error）+ 可中断 ----

_STREAM_LOCK = threading.Lock()
_ACTIVE_STREAMS: dict[str, threading.Event] = {}


def _register_stream(key: str) -> threading.Event:
    event = threading.Event()
    with _STREAM_LOCK:
        _ACTIVE_STREAMS[key] = event
    return event


def _release_stream(key: str) -> None:
    with _STREAM_LOCK:
        _ACTIVE_STREAMS.pop(key, None)


def request_stop(user, request_id: str) -> bool:
    """中断该用户的一次进行中的生成；返回是否命中了活跃流。"""
    with _STREAM_LOCK:
        event = _ACTIVE_STREAMS.get(f"{user}:{request_id}")
    if event is None:
        return False
    event.set()
    return True


def _jsonable(row) -> dict:
    return jsonable_encoder(dict(row))


def _line(event: str, **payload) -> str:
    return json.dumps({"event": event, **payload}, ensure_ascii=False) + "\n"


def _stream_reply(provider: ChatProvider, content: str, context: dict, cancel: threading.Event):
    """逐段产出回复增量；模型失败时诚实降级为规则模式（追加在同一段流里）。"""
    streamer = getattr(provider, "reply_stream", None)
    if streamer is None:
        yield _generate_reply(provider, content, context)
        return
    saw_output = False
    try:
        for delta in streamer(content, context, cancel):
            saw_output = True
            yield delta
        if not saw_output:
            raise ModelUnavailable("model did not answer")
    except GenerationCancelled:
        raise
    except Exception:
        if isinstance(provider, LocalRulesProvider):
            raise
        logging.exception("agent chat model call failed; degrading to local rules")
        fallback = LocalRulesProvider().reply(content, context) + FALLBACK_NOTE
        yield ("\n\n" + fallback) if saw_output else fallback


def stream_message(
    conn: Connection, user, data, provider: ChatProvider | None = None
) -> Iterator[str]:
    """一次流式聊天回合；在请求线程池里逐行产出 NDJSON 事件。"""
    validate_context_refs(conn, user, data, shared=True)
    message, created = repo.insert_request(conn, user, data)
    if created and data.revises_message_id:
        action_repo.dismiss_source(conn, user, data.revises_message_id)
    cancel = _register_stream(f"{user}:{data.request_id}")
    try:
        # 幂等重放：同 request_id 已有回复，把已有回合整段再发一遍。
        existing = repo.get_reply(conn, message["id"])
        if existing:
            yield _line("meta", user=_jsonable(message))
            yield _line("delta", text=existing["content"])
            yield _line("done", message=_jsonable(existing))
            return
        if data.image is not None:
            # 图片回合复用非流式链路（多模态层），整段下发。
            pair = send_message(conn, user, data, provider)
            yield _line("meta", user=_jsonable(pair[0]))
            yield _line("delta", text=pair[1]["content"])
            yield _line("done", message=_jsonable(pair[1]))
            return
        context = build_context(conn, user)
        context.update(_external_context(conn, user, data))
        context.update(_recommendation_context(conn, user, data.content))
        from app.modules.agent.infrastructure.tool_runtime import ToolRuntime

        context["tool_runtime"] = ToolRuntime(
            config.settings.database_url, user, message["id"], cancel
        )
        context.update(_knowledge_context(conn, data.content))
        # 与 send_message 相同的事务约定：先落用户消息，模型跑在事务外。
        conn.commit()
        content = data.content.strip()
        yield _line("meta", user=_jsonable(message))
        buffer: list[str] = []
        try:
            for delta in _stream_reply(
                provider or default_provider(config.settings), content, context, cancel
            ):
                if cancel.is_set():
                    raise GenerationCancelled()
                buffer.append(delta)
                if not context["tool_runtime"].proposed:
                    yield _line("delta", text=delta)
            if cancel.is_set():
                raise GenerationCancelled()
        except GenerationCancelled:
            action_repo.dismiss_source(conn, user, message["id"])
            conn.commit()
            yield _line("stopped")
            return
        full = "".join(buffer).strip()[:MAX_REPLY_CHARS]
        if context["tool_runtime"].proposed:
            full = _proposal_receipt(conn, user, message["id"], full)
            yield _line("delta", text=full)
        if not full:
            yield _line("error", message="模型没有返回内容，请稍后重试")
            return
        reply = repo.insert_reply(conn, user, message["id"], full)
        conn.commit()
        _extract_memories_async(user, content, full, message["id"])
        yield _line("done", message=_jsonable(reply))
    finally:
        _release_stream(f"{user}:{data.request_id}")


def delete_message(conn: Connection, user, message_id) -> None:
    """删除一条用户消息及其回复（编辑重发场景）。"""
    row = repo.get_message(conn, user, message_id)
    if row is None or row["role"] != "user":
        raise HTTPException(404, "消息不存在")
    action_repo.dismiss_source(conn, user, message_id)
    if not repo.delete_with_reply(conn, message_id):
        raise HTTPException(404, "消息不存在")
    conn.commit()


def message_history(conn: Connection, user, limit=20, before=None):
    from datetime import UTC, datetime

    from app.modules.agent.application.tools import action_view

    rows = repo.list_messages(conn, user, limit=limit, before=before)
    sources = {row["id"] for row in rows if row["role"] == "user"}
    grouped = {source: [] for source in sources}
    now = datetime.now(UTC)
    for row in action_repo.for_sources(conn, user, sources):
        action = action_view(row)
        if action.status == "pending":
            if action.expires_at <= now:
                action = action.model_copy(update={"status": "expired"})
            elif row["available_at"] > now:
                action = action.model_copy(update={"status": "deferred"})
        grouped[row["source_message_id"]].append(action.model_dump(mode="json"))
    return [{**row, "actions": grouped.get(row["id"], [])} for row in rows]


# ---- 长期记忆：后台线程提取，不阻塞聊天回合；用户不可见 ----


def _extract_memories_async(user, user_message: str, assistant_message: str, message_id) -> None:
    """对话回合结束后在后台提取可沉淀的事实；失败不影响回复。"""
    if config.settings.chat_model is None:
        return
    threading.Thread(
        target=_extract_and_store,
        args=(user, user_message, assistant_message, message_id),
        daemon=True,
    ).start()


def _extraction_prompt(user_message: str, assistant_message: str) -> str:
    return (
        "你从一段生活助手的对话中提取值得长期记住的关于用户的事实。\n"
        f"用户说：{user_message[:1000]}\n助手回：{assistant_message[:600]}\n\n"
        "只提取用户明确陈述或确认的稳定信息（称呼偏好、长期目标、口味偏好、"
        "身体状况、固定日程等），不要提取一次性聊天内容、任务清单或日期信息。\n"
        f"输出 JSON 数组，最多 {EXTRACT_MAX_FACTS} 条，每条不超过 80 字；没有就输出 []。"
        "只输出 JSON，不要解释。"
    )


def _extract_and_store(user, user_message: str, assistant_message: str, message_id) -> None:
    """后台线程：调用一般模型层提取事实，用独立连接落库（尽力而为）。"""
    try:
        with connect(config.settings.database_url, row_factory=dict_row) as grant_conn:
            if not consent_map(grant_conn, user)["portrait:chat"]:
                return
        tier = config.settings.chat_model
        if tier is None:
            return
        base = tier.base_url.rstrip("/")
        url = base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")
        body = json.dumps(
            {
                "model": tier.model,
                "messages": [
                    {"role": "user", "content": _extraction_prompt(user_message, assistant_message)}
                ],
                "max_tokens": 300,
                "temperature": 0,
            }
        ).encode()
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Authorization": f"Bearer {tier.api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
        text = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        match = re.search(r"\[.*\]", text, re.S)
        facts = json.loads(match.group(0)) if match else []
        if not isinstance(facts, list):
            return
        facts = [str(f).strip()[:400] for f in facts if isinstance(f, str) and f.strip()]
        if not facts:
            return
        # 后台线程没有请求级连接，用独立短连接写入。
        with (
            connect(config.settings.database_url, row_factory=dict_row) as conn,
            conn.transaction(),
        ):
            lock_consents(conn, user)
            if not consent_map(conn, user)["portrait:chat"]:
                return
            repo.upsert_memories(conn, user, facts, message_id, source_scope="portrait:chat")
    except Exception:
        logging.warning("agent memory extraction skipped on failure", exc_info=True)
        return  # 记忆提取是尽力而为的增强能力，失败静默跳过
