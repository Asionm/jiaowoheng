import json
import re
from dataclasses import replace

from app.core import config
from app.modules.agent.infrastructure.provider import OpenJiuwenProvider, build_react_agent


def render_reflection(snapshot: dict) -> dict:
    # Diary writing is a narrative task; use the connected everyday model rather
    # than forcing a slow reasoning tier for every daily report.
    settings = replace(
        config.settings, llm_timeout_seconds=max(60, config.settings.llm_timeout_seconds)
    )
    tier = settings.chat_model
    if tier is None:
        return {"method": "facts_only", "generation_note": "模型未接入，当前仅展示事实小结"}
    provider = OpenJiuwenProvider(
        settings, agent_factory=lambda s, ctx: build_react_agent(s, ctx, tier)
    )
    text = provider.reply(
        "请根据已授权的素材写这份生活日记或周记。",
        {
            "reflection": json.dumps(snapshot, ensure_ascii=False, default=str),
        },
    )
    match = re.search(r"\{[\s\S]*\}", text)
    data = json.loads(match.group(0)) if match else {}
    if not isinstance(data.get("body"), str) or not data["body"].strip():
        raise ValueError("model returned no diary body")
    if re.search(r"也许|应该是|时间间隔|没有.*记录|日子过得|习惯|似乎|看起来|好像", data["body"]):
        # Actual model smoke tests exposed speculative filler on sparse days.
        # Re-use the same provider to edit against the supplied evidence only.
        reviewed = provider.reply(
            "请审校草稿。删掉根据缺记录、登记时间推测生活状态的内容，不扩写。"
            "只保留已完成事项和用户明确说出的感受，短至一句话也可以。"
            "删除‘除此之外没有其他记录’这一类对记录缺失的描述。"
            "只返回相同JSON格式，不用猜测、评价或安慰凑篇幅。",
            {
                "reflection": json.dumps(
                    {"evidence": snapshot, "draft": data}, ensure_ascii=False, default=str
                )
            },
        )
        match = re.search(r"\{[\s\S]*\}", reviewed)
        checked = json.loads(match.group(0)) if match else {}
        if not isinstance(checked.get("body"), str) or not checked["body"].strip():
            raise ValueError("model returned no grounded diary body")
        data = checked
    # Sparse-day models sometimes retain a missing-record sentence even after
    # editing. Omit that filler; never replace it with invented experiences.
    body = re.sub(
        r"[^。！？\n]*(?:没有留下其他|没有其他.{0,6}记录|没有.{0,6}记录到|缺少.{0,6}记录)"
        r"[^。！？\n]*[。！？]?",
        "",
        data["body"],
    ).strip()
    if not body:
        raise ValueError("model returned only missing-record filler")
    return {
        "method": "model_diary_v1",
        "model": tier.model,
        "headline": str(data.get("title") or "生活回顾")[:100],
        "diary": body[:3500],
        "next_step": str(data.get("next_step") or "")[:300],
    }
