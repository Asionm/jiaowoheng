"""Conservative action extraction. Heart-rate values never produce plan content."""

import re

ACTION = re.compile(
    r"复习|整理|阅读|学习|练习|写|完成|联系|安排|购买|买|处理|跑步|散步|准备|检查|预约|提交|记录|做|讨论|开会|去"
)
PAST = re.compile(r"已经|已完成|做完|昨天|刚才|不想|不要|不用|不需要|没必要")


def extract_actions(transcript: str) -> list[dict]:
    text = re.sub(r"【[^】]*】", "", transcript)
    parts = re.split(
        r"[，。；;\n!?！？]|然后|之后|接着|再(?=整理|复习|阅读|练习|写|完成|联系|处理)", text
    )
    titles = []
    for part in parts:
        part = part.strip(" ：:、 ")
        if not part or PAST.search(part) or not ACTION.search(part):
            continue
        part = re.sub(
            r"^(?:我|今天|明天|打算|计划|想要|需要|想|要|先|再|接下来|准备|完成)+", "", part
        ).strip()
        if part and part not in titles:
            titles.append(part[:200])
    if not titles:
        titles = ["回顾这段生活记录，确定下一步行动"]
    return [{"title": title, "estimated_minutes": None, "steps": []} for title in titles[:8]]
