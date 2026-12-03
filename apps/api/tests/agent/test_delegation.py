"""委派建议（待办 → 桌面 Agent，秘书主动性）的启发式与生成规则。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from app.modules.agent.application import delegation

NOW = datetime(2026, 11, 19, 10, 0, tzinfo=UTC)


def todo_row(title: str, *, status="pending", due_at=None, **extra) -> dict:
    return {
        "id": uuid4(),
        "title": title,
        "status": status,
        "due_at": due_at,
        "created_at": NOW,
        **extra,
    }


def me_with(suggest: bool = True):
    return SimpleNamespace(preferences=SimpleNamespace(agent_delegation_suggest=suggest))


def test_candidates_need_keywords_specific_title_and_no_urgent_due():
    keyword = todo_row("写一份季度报告初稿")
    specific = todo_row("把客户反馈逐条整理进需求清单并排优先级")
    urgent = todo_row("整理明早的会议材料", due_at=NOW + timedelta(hours=2))
    done = todo_row("整理历史数据", status="completed")
    short = todo_row("买菜")

    picked = delegation.delegation_candidates([keyword, specific, urgent, done, short], NOW)
    ids = [str(row["id"]) for row in picked]
    assert str(keyword["id"]) in ids and str(specific["id"]) in ids
    assert str(urgent["id"]) not in ids  # 24 小时内到期不提
    assert str(done["id"]) not in ids and str(short["id"]) not in ids


def test_candidates_rank_by_score_and_cap_at_three():
    rows = [
        todo_row("写脚本整理数据"),  # 关键词 + 具体
        todo_row("生成季度总结报告"),  # 关键词 + 具体
        todo_row("重构登录模块代码"),  # 关键词 + 具体
        todo_row("把所有客户名单批量导入新系统并核对"),  # 关键词 + 具体
        todo_row("随便看看"),  # 不入围
    ]
    picked = delegation.delegation_candidates(rows, NOW)
    assert len(picked) == delegation.MAX_CANDIDATES


def test_muted_task_ids_map_options_to_windows():
    history = [
        {"evidence": {"task_id": "t1"}, "answer": {"option": "本周不再提"}, "status": "answered"},
        {"evidence": {"task_id": "t2"}, "answer": {"option": "这条不派"}, "status": "answered"},
        {"evidence": {"task_id": ""}, "answer": {"option": "派给桌面 Agent"}, "status": "answered"},
    ]
    muted = delegation.muted_task_ids(history)
    assert muted == {"t1": delegation.MUTE_LONG_DAYS, "t2": delegation.MUTE_SHORT_DAYS}


def test_plan_delegation_writes_one_inquiry_with_task_evidence(monkeypatch):
    rows = [todo_row("写一份季度报告初稿")]
    saved = []

    monkeypatch.setattr(delegation.bridge, "status", lambda conn, user: {"online_devices": 1})
    monkeypatch.setattr(delegation.repo, "fetch_day", lambda conn, user, day: [])
    monkeypatch.setattr(delegation.repo, "delegation_history", lambda conn, user, since: [])
    monkeypatch.setattr(delegation.repo, "ensure", lambda conn, user, batch: saved.extend(batch))
    monkeypatch.setattr(delegation.planning, "list_tasks", lambda conn, user, *a, **k: rows)

    delegation.plan_delegation(None, "u", me_with(), NOW)
    assert len(saved) == 1
    row = saved[0]
    assert row["slot"] == delegation.DELEGATION_SLOT and row["kind"] == delegation.DELEGATION_KIND
    assert row["options"] == list(delegation.DELEGATION_OPTIONS)
    assert row["evidence"]["task_id"] == str(rows[0]["id"])
    assert "派给桌面 Agent" in row["question"] or row["question"].startswith("《")


def test_plan_delegation_stays_silent_without_online_device_or_candidates(monkeypatch):
    saved = []
    monkeypatch.setattr(delegation.bridge, "status", lambda conn, user: {"online_devices": 0})
    monkeypatch.setattr(delegation.repo, "fetch_day", lambda conn, user, day: [])
    monkeypatch.setattr(delegation.repo, "delegation_history", lambda conn, user, since: [])
    monkeypatch.setattr(delegation.repo, "ensure", lambda conn, user, batch: saved.extend(batch))

    delegation.plan_delegation(None, "u", me_with(), NOW)
    assert saved == []  # 无在线设备永不提

    monkeypatch.setattr(delegation.bridge, "status", lambda conn, user: {"online_devices": 2})
    monkeypatch.setattr(
        delegation.planning, "list_tasks", lambda conn, user, *a, **k: [todo_row("买菜")]
    )
    delegation.plan_delegation(None, "u", me_with(), NOW)
    assert saved == []  # 没有合适待办不硬提


def test_plan_delegation_respects_preference_existing_slot_and_mutes(monkeypatch):
    saved = []
    rows = [
        todo_row("写一份季度报告初稿"),
        todo_row("整理客户反馈清单"),
    ]
    monkeypatch.setattr(delegation.bridge, "status", lambda conn, user: {"online_devices": 1})
    monkeypatch.setattr(delegation.repo, "ensure", lambda conn, user, batch: saved.extend(batch))
    monkeypatch.setattr(delegation.planning, "list_tasks", lambda conn, user, *a, **k: rows)

    # 偏好关闭：一行不写。
    monkeypatch.setattr(delegation.repo, "fetch_day", lambda conn, user, day: [])
    monkeypatch.setattr(delegation.repo, "delegation_history", lambda conn, user, since: [])
    delegation.plan_delegation(None, "u", me_with(suggest=False), NOW)
    assert saved == []

    # 今天已经有委派建议：不重复。
    monkeypatch.setattr(
        delegation.repo,
        "fetch_day",
        lambda conn, user, day: [{"slot": delegation.DELEGATION_SLOT}],
    )
    delegation.plan_delegation(None, "u", me_with(), NOW)
    assert saved == []

    # 两条候选里第一条本周已被拒：换下一条，不再纠缠同一条。
    monkeypatch.setattr(delegation.repo, "fetch_day", lambda conn, user, day: [])
    monkeypatch.setattr(
        delegation.repo,
        "delegation_history",
        lambda conn, user, since: [
            {
                "evidence": {"task_id": str(rows[0]["id"])},
                "answer": {"option": "本周不再提"},
                "status": "answered",
            }
        ],
    )
    delegation.plan_delegation(None, "u", me_with(), NOW)
    assert len(saved) == 1
    assert saved[0]["evidence"]["task_id"] == str(rows[1]["id"])


def test_plan_delegation_never_re_suggests_within_mute_window(monkeypatch):
    saved = []
    row = todo_row("写一份季度报告初稿")
    monkeypatch.setattr(delegation.bridge, "status", lambda conn, user: {"online_devices": 1})
    monkeypatch.setattr(delegation.repo, "fetch_day", lambda conn, user, day: [])
    monkeypatch.setattr(delegation.repo, "ensure", lambda conn, user, batch: saved.extend(batch))
    monkeypatch.setattr(delegation.planning, "list_tasks", lambda conn, user, *a, **k: [row])
    # 「这条不派」也在降噪窗口内：短期内同一待办不再上榜。
    monkeypatch.setattr(
        delegation.repo,
        "delegation_history",
        lambda conn, user, since: [
            {
                "evidence": {"task_id": str(row["id"])},
                "answer": {"option": "这条不派"},
                "status": "answered",
            }
        ],
    )
    delegation.plan_delegation(None, "u", me_with(), NOW)
    assert saved == []
