"""待办 → 桌面委派建议（秘书主动性，docs/tasks/agent-supervisor.md §4）。

进入待办页或每日主动性窗口时生成：启发式判定哪条 pending 待办适合派给桌面 Agent，
一天至多一条（inquiries slot=4 幂等，不与每日三问抢位）；
没有在线设备永不提；同一待办短期内（"这条不派" 3 天 / "本周不再提" 7 天）不再上榜。
点击「派给桌面 Agent」进入聊天指派/待办指派流程，建议本身不替用户写任何业务记录。
"""

import json
from datetime import datetime, timedelta

from app.modules.agent.infrastructure import inquiries as repo
from app.modules.bridge import public as bridge
from app.modules.planning import public as planning

DELEGATION_SLOT = 4
DELEGATION_KIND = "delegation"
DELEGATION_QUESTION = "这条要不要派给桌面 Agent？"
DELEGATION_OPTIONS = ("派给桌面 Agent", "这条不派", "本周不再提")
# 降噪窗口：「这条不派」3 天，「本周不再提」7 天；任何被问过的待办在窗口内不重复上榜。
MUTE_SHORT_DAYS = 3
MUTE_LONG_DAYS = 7
MAX_CANDIDATES = 3

# 委派关键词：一条待办命中越多，越像"桌面 Agent 能独立完成的活"。
DELEGATION_KEYWORDS = (
    "编码",
    "代码",
    "脚本",
    "生成",
    "整理",
    "批量",
    "重构",
    "迁移",
    "写",
    "改",
    "翻译",
    "总结",
    "报告",
    "文档",
    "分析",
    "测试",
    "汇总",
    "爬",
)
MIN_TITLE_CHARS = 20  # 标题写到这个长度，通常已经把要做什么说清楚了
# 有精确到期约束的活不适合无人在场时派出去：到期在 24 小时内的不提。
URGENT_WITHIN = timedelta(hours=24)


def _shorten(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return {}


def delegation_candidates(rows: list[dict], now: datetime) -> list[dict]:
    """启发式评分（纯函数，可单测）：pending、标题够具体或含委派关键词、没有迫近的到期时间。"""
    picked: list[tuple[int, dict]] = []
    for row in rows:
        if row.get("status") != "pending":
            continue
        title = str(row.get("title") or "")
        due_at = row.get("due_at")
        if due_at is not None and due_at - now < URGENT_WITHIN:
            continue
        keyword_hits = sum(1 for word in DELEGATION_KEYWORDS if word in title)
        specific = len(title) >= MIN_TITLE_CHARS
        if keyword_hits == 0 and not specific:
            continue
        score = keyword_hits * 2 + (2 if specific else 0)
        picked.append((score, row))
    picked.sort(key=lambda item: (-item[0], str(item[1].get("created_at") or "")))
    return [row for _, row in picked[:MAX_CANDIDATES]]


def muted_task_ids(history: list[dict]) -> dict[str, int]:
    """从委派建议历史算降噪名单：task_id → 天数（取最近一次口径）。"""
    muted: dict[str, int] = {}
    for row in history:
        task_id = str(_dict(row.get("evidence")).get("task_id") or "")
        if not task_id:
            continue
        option = (_dict(row.get("answer")) or {}).get("option") or ""
        days = MUTE_LONG_DAYS if option == "本周不再提" else MUTE_SHORT_DAYS
        muted[task_id] = days
    return muted


def plan_delegation(conn, user, me, now: datetime) -> None:
    """幂等生成当天至多一条委派建议；无在线设备、偏好关闭或没有合适待办时一行都不写。"""
    if not getattr(me.preferences, "agent_delegation_suggest", True):
        return
    if not bridge.status(conn, user)["online_devices"]:
        return
    day = now.date()
    if any(row["slot"] == DELEGATION_SLOT for row in repo.fetch_day(conn, user, day)):
        return
    window_start = now - timedelta(days=MUTE_LONG_DAYS)
    muted = muted_task_ids(repo.delegation_history(conn, user, window_start))
    pending = planning.list_tasks(conn, user, 50, 0, status="pending")
    candidates = delegation_candidates(pending, now)
    picked = next((row for row in candidates if str(row["id"]) not in muted), None)
    if picked is None:
        return
    title = _shorten(str(picked.get("title") or ""), 40)
    reasons = []
    if any(word in title for word in DELEGATION_KEYWORDS):
        reasons.append("像桌面 Agent 能独立完成的活")
    if len(str(picked.get("title") or "")) >= MIN_TITLE_CHARS:
        reasons.append("标题已经把要做的事说清楚了")
    repo.ensure(
        conn,
        user,
        [
            {
                "local_date": day,
                "slot": DELEGATION_SLOT,
                "kind": DELEGATION_KIND,
                "question": f"《{title}》{DELEGATION_QUESTION}",
                "prompt": "choice",
                "options": list(DELEGATION_OPTIONS),
                "evidence": {
                    "task_id": str(picked["id"]),
                    "task_title": title,
                    "note": "、".join(reasons) or "看描述适合交给桌面 Agent 试一试",
                    "basis": "heuristic",
                },
                "planned_at": now,
            }
        ],
    )
