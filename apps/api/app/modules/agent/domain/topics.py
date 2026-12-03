"""Generic task vocabulary used to generalize contributed private lists."""

TOPICS = {
    "english": (
        "英语学习",
        "积累词汇与表达",
        ("英语", "单词", "英语听力", "english"),
        [
            ("复习英语单词", 10, ["回忆旧词", "检查易错词"]),
            ("练习英语听力", 15, ["听一遍原文", "整理常用表达"]),
            ("英语口语跟读", 5, ["选一小段", "录下自己的跟读感受"]),
        ],
    ),
    "reading": (
        "日常阅读",
        "建立稳定阅读习惯",
        ("阅读", "读书", "书籍", "读完"),
        [
            ("阅读一小节", 20, ["选择章节", "专心阅读"]),
            ("整理阅读笔记", 10, ["摘出一个观点", "写下自己的理解"]),
        ],
    ),
    "running": (
        "跑步入门",
        "循序安排跑步活动",
        ("跑步", "晨跑", "慢跑", "跑完"),
        [
            ("准备跑步用品", 5, ["检查鞋服", "选择熟悉场地"]),
            ("安排一次轻松跑步", 20, ["按自己的节奏活动", "记录实际感受"]),
            ("整理跑步记录", 5, ["记录时长", "调整下一次安排"]),
        ],
    ),
    "strength": (
        "力量训练准备",
        "有条理地安排训练",
        ("力量", "健身", "训练", "哑铃"),
        [
            ("整理训练安排", 10, ["选择熟悉的动作", "准备器材"]),
            ("安排一段训练时间", 20, ["根据自身情况安排", "记录实际活动"]),
            ("整理训练感受", 5, ["记录完成内容", "安排休息"]),
        ],
    ),
    "hiking": (
        "周末徒步准备",
        "做好出行准备",
        ("徒步", "登山", "远足", "户外"),
        [
            ("了解徒步路线", 15, ["查看公开路线资料", "确认天气与交通"]),
            ("检查徒步用品", 10, ["检查饮水和衣物", "告知同行者安排"]),
        ],
    ),
    "study": (
        "学习与复习",
        "分步骤推进学习目标",
        ("复习", "备考", "论文", "学习", "考试"),
        [
            ("梳理学习重点", 10, ["列出当前问题", "选择一个重点"]),
            ("专注完成一个小目标", 25, ["准备资料", "完成一个小节"]),
            ("回顾学习结果", 5, ["检查掌握情况", "记录下一步"]),
        ],
    ),
}


def match_topics(text):
    lowered = text.casefold()
    return [key for key, (_, _, words, _) in TOPICS.items() if any(w in lowered for w in words)]


def generic_tasks(topic):
    return [
        {"title": title, "estimated_minutes": minutes, "steps": steps}
        for title, minutes, steps in TOPICS[topic][3]
    ]


def generalize_structure(topic, tasks):
    """Share vocabulary identifiers and coarse durations, with no private text."""
    vocabulary = generic_tasks(topic)
    structure = []
    for task in tasks:
        if task["status"] == "cancelled":
            continue
        index = next(
            (i for i, generic in enumerate(vocabulary) if generic["title"] == task["title"]), None
        )
        if index is None:
            continue
        minutes = task["estimated_minutes"] or vocabulary[index]["estimated_minutes"]
        structure.append(
            {
                "index": index,
                "minutes": max(5, min(120, round(minutes / 5) * 5)),
                "step_count": min(20, len(task["steps"])),
            }
        )
    return structure
