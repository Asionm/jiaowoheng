from app.modules.integrations.domain.life_planning import extract_actions


def test_only_future_actions_not_completed_or_negated_actions_are_imported():
    rows = extract_actions("昨天已经复习英语，今天不要跑步，明天准备整理笔记。")
    assert [row["title"] for row in rows] == ["整理笔记"]


def test_observation_without_action_does_not_invent_health_advice():
    rows = extract_actions("心跳变快了，现在有点紧张。")
    assert [row["title"] for row in rows] == ["回顾这段生活记录，确定下一步行动"]


def test_sources_markers_are_removed_and_repeated_actions_are_deduplicated():
    rows = extract_actions("【模拟转写】复习英语，再复习英语，然后整理笔记。已核对。")
    assert [row["title"] for row in rows] == ["复习英语", "整理笔记"]
