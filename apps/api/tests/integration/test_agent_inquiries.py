import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg.rows import dict_row

from tests.integration.test_common import sign_in

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Dedicated migrated test database required")
TZ = ZoneInfo("Asia/Shanghai")


def db():
    """测试直接读库时按列名取值，必须显式用 dict_row。"""
    return psycopg.connect(DSN, row_factory=dict_row)


def clock(hour: int, minute: int = 0):
    """把 initiative 模块里的"现在"钉到本地某个钟点，其余时间语义保持真实。"""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            pinned = datetime.now(TZ).replace(hour=hour, minute=minute, second=0, microsecond=0)
            return pinned.astimezone(tz) if tz else pinned

    return Clock


def seed_rhythm(user, days: int, hours: tuple[float, ...]) -> None:
    """按本地时刻补写历史生活事件，构造"这个人通常几点留下记录"。"""
    with db() as conn:
        for offset in range(1, days + 1):
            day = datetime.now(TZ).date() - timedelta(days=offset)
            for hour in hours:
                moment = datetime.fromordinal(day.toordinal()).replace(
                    hour=int(hour), minute=int(round((hour % 1) * 60)), tzinfo=TZ
                )
                conn.execute(
                    """INSERT INTO journal.life_events
                    (user_id,source_module,source_entity_id,event_type,occurred_at,status,title)
                    VALUES (%s,'health',%s,'health.meal.recorded.v1',%s,'recorded','seed meal')""",
                    (user, uuid4(), moment.astimezone(UTC)),
                )


def reset_plan(user) -> None:
    """只删当天的问询，让引擎重新排；历史的忽略记录要留着才能验证安静规则。"""
    with db() as conn:
        conn.execute(
            "DELETE FROM agent.inquiries WHERE user_id=%s AND local_date=%s",
            (user, datetime.now(TZ).date()),
        )


def local_hour(value) -> float:
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    moment = moment.astimezone(TZ) if moment.tzinfo else moment
    return moment.hour + moment.minute / 60


def seed_gap(user, silent_days: int) -> None:
    """造出"平时一直有记录、最近 silent_days 天断了"的样子。"""
    with db() as conn:
        for offset in range(silent_days + 1, silent_days + 5):
            day = datetime.now(TZ).date() - timedelta(days=offset)
            conn.execute(
                """INSERT INTO journal.life_events
                (user_id,source_module,source_entity_id,event_type,occurred_at,status,title)
                VALUES (%s,'health',%s,'health.meal.recorded.v1',%s,'recorded','seed meal')""",
                (
                    user,
                    uuid4(),
                    datetime.fromordinal(day.toordinal()).replace(tzinfo=TZ).astimezone(UTC),
                ),
            )


def notice_texts(data) -> list[str]:
    return [item["text"] for item in data["notices"]]


def test_inquiry_plan_follows_record_rhythm_and_states_facts(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    seed_rhythm(account[0], 6, (7.5, 21.25))
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        data = client.get("/api/v1/agent/initiative").json()
    assert [item["slot"] for item in data["plan"]] == [1, 2, 3]
    hours = [local_hour(item["planned_at"]) for item in data["plan"]]
    # 7:30 落在静默时段之前，最早只能 8:00；21:15 的收尾习惯被保留；中间取两点中值。
    assert abs(hours[0] - 8.0) < 0.01 and abs(hours[2] - 21.25) < 0.01
    assert hours[0] < hours[1] < hours[2]
    assert data["state"]["has_records"] is False
    assert "还没有新的记录" in data["state"]["text"]
    with db() as conn:
        basis = conn.execute(
            "SELECT evidence->>'basis' AS basis FROM agent.inquiries WHERE user_id=%s AND slot=1",
            (account[0],),
        ).fetchone()["basis"]
    assert basis == "history"


def test_inquiry_without_history_uses_default_anchors(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        plan = client.get("/api/v1/agent/initiative").json()["plan"]
    assert [round(local_hour(item["planned_at"]), 1) for item in plan] == [9.0, 14.0, 20.5]
    assert plan[0]["kind"] == "day_intent"  # 未授权读取计划，不引用任何任务


def test_inquiry_options_only_use_authorised_planning_facts(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    today = datetime.now(TZ)
    client.post(
        "/api/v1/planning/tasks",
        json={"title": "读完第三章", "due_at": today.replace(hour=18).isoformat()},
    )
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        plan = client.get("/api/v1/agent/initiative").json()["plan"]
    assert plan[0]["kind"] == "day_intent" and plan[0]["options"] == []

    client.put("/api/v1/me/preferences", json={"agent_planning_access": True})
    reset_plan(account[0])
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        data = client.get("/api/v1/agent/initiative").json()
    morning = data["plan"][0]
    assert morning["kind"] == "task_intent" and morning["prompt"] == "choice"
    assert "读完第三章" in morning["options"][0]
    assert "今天到期 1 件" in morning["evidence_note"]
    # 到期这件事由 notices 说，不再混进现状那句里。
    assert "读完第三章" in " ".join(item["text"] for item in data["notices"])
    assert "读完第三章" not in data["state"]["text"]


def test_home_notices_remind_deadlines_before_they_are_due(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    client.put("/api/v1/me/preferences", json={"agent_planning_access": True})
    moment = datetime.now(TZ)
    for title, delta in (
        ("补交报销", -timedelta(days=2)),
        ("实验报告", timedelta(days=2)),
        ("下个月的事", timedelta(days=20)),
    ):
        created = client.post(
            "/api/v1/planning/tasks",
            json={"title": title, "due_at": (moment + delta).isoformat()},
        )
        assert created.status_code in (200, 201), created.text
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        data = client.get("/api/v1/agent/initiative").json()
    texts = notice_texts(data)
    assert any("补交报销" in t and "已过截止 2 天" in t for t in texts)
    assert any("实验报告" in t and "2 天后到期" in t for t in texts)
    assert not any("下个月的事" in t for t in texts)  # 提前 3 天以外不打扰
    assert {item["kind"] for item in data["notices"]} == {"deadline"}

    # 只关"每日三问"：不再问，但该提醒的 ddl 照旧提醒。
    client.put("/api/v1/me/preferences", json={"proactive_questions": False})
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        quiet = client.get("/api/v1/agent/initiative").json()
    assert quiet["plan"] == [] and quiet["question"] is None
    assert [item["kind"] for item in quiet["notices"]] == ["deadline"] * len(quiet["notices"])


def test_home_notices_need_both_planning_consent_and_proactivity(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    client.post(
        "/api/v1/planning/tasks",
        json={"title": "读完第三章", "due_at": datetime.now(TZ).isoformat()},
    )
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        assert client.get("/api/v1/agent/initiative").json()["notices"] == []

    client.put("/api/v1/me/preferences", json={"agent_planning_access": True, "proactive": False})
    with patch("app.modules.agent.application.initiative.datetime", clock(23, 30)):
        data = client.get("/api/v1/agent/initiative").json()
    assert data["notices"] == []
    assert data["plan"] == [] and data["question"] is None
    assert data["state"]["text"]  # 关掉主动性也仍然交代那句现状


def test_late_night_and_record_gap_are_the_only_care_lines(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(23, 30)):
        notices = client.get("/api/v1/agent/initiative").json()["notices"]
    assert [item["kind"] for item in notices] == ["caring"]
    assert "夜已经很深了" in notices[0]["text"]

    seed_gap(account[0], 3)
    with patch("app.modules.agent.application.initiative.datetime", clock(15)):
        notices = client.get("/api/v1/agent/initiative").json()["notices"]
    assert [item["kind"] for item in notices] == ["caring"]
    assert "已经有 3 天没留下记录" in notices[0]["text"]

    # 今天已经记过东西，就不再说"断了几天"这种话。
    client.post("/api/v1/planning/tasks", json={"title": "记一件小事"})
    with patch("app.modules.agent.application.initiative.datetime", clock(15)):
        assert client.get("/api/v1/agent/initiative").json()["notices"] == []


def test_inquiry_answer_writes_one_self_report_and_replays(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(14)):
        question = client.get("/api/v1/agent/initiative").json()["question"]
    assert question["kind"] == "energy" and question["prompt"] == "rating"
    out_of_range = client.post(
        f"/api/v1/agent/inquiries/{question['id']}/answer", json={"rating": 9}
    )
    assert out_of_range.status_code == 422
    wrong_shape = client.post(
        f"/api/v1/agent/inquiries/{question['id']}/answer", json={"text": "还行"}
    )
    assert wrong_shape.status_code == 422
    first = client.post(f"/api/v1/agent/inquiries/{question['id']}/answer", json={"rating": 3})
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "answered"
    replay = client.post(f"/api/v1/agent/inquiries/{question['id']}/answer", json={"rating": 5})
    assert replay.json()["answer"] == {"rating": 3}
    records = client.get("/api/v1/health/checkins").json()
    assert len(records) == 1
    assert records[0]["energy_rating"] == 3
    assert records[0]["stress_rating"] is None and records[0]["mood_note"] is None


def test_evening_question_is_answered_by_tapping(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(21)):
        plan = client.get("/api/v1/agent/initiative").json()["plan"]
    evening = next(item for item in plan if item["slot"] == 3)
    assert evening["kind"] in ("evening_note", "gap_note")
    # 选项优先：这一问不该要求用户打字。
    assert evening["prompt"] == "choice" and evening["options"]
    typed = client.post(
        f"/api/v1/agent/inquiries/{evening['id']}/answer", json={"text": "随便写一句"}
    )
    assert typed.status_code == 422
    saved = client.post(
        f"/api/v1/agent/inquiries/{evening['id']}/answer",
        json={"option": evening["options"][0]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["answer"] == {"option": evening["options"][0]}
    records = client.get("/api/v1/health/checkins").json()
    assert len(records) == 1  # 选的那句就是用户说的原话，按自报记下
    assert records[0]["mood_note"] == evening["options"][0]


def test_evening_answer_stops_writing_health_after_consent_off(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(21)):
        plan = client.get("/api/v1/agent/initiative").json()["plan"]
    evening = next(item for item in plan if item["slot"] == 3)
    client.put("/api/v1/me/preferences", json={"health_nudge": False})
    saved = client.post(
        f"/api/v1/agent/inquiries/{evening['id']}/answer",
        json={"option": evening["options"][0]},
    )
    assert saved.status_code == 200, saved.text
    assert client.get("/api/v1/health/checkins").json() == []  # 关怀关掉后不再写健康


def test_evening_options_use_today_events_when_planning_is_authorized(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    client.put("/api/v1/me/preferences", json={"agent_planning_access": True})
    with db() as conn:
        conn.execute(
            """INSERT INTO journal.life_events
            (user_id,source_module,source_entity_id,event_type,occurred_at,status,title)
            VALUES (%s,'planning',%s,'planned.task.completed.v1',now(),'completed',%s)""",
            (account[0], uuid4(), "整理实验数据"),
        )
    with patch("app.modules.agent.application.initiative.datetime", clock(21)):
        plan = client.get("/api/v1/agent/initiative").json()["plan"]
    evening = next(item for item in plan if item["slot"] == 3)
    assert "整理实验数据" in evening["options"]


def test_stale_question_expires_instead_of_piling_up(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(9, 30)):
        client.get("/api/v1/agent/initiative")  # 先生成当天计划
        with db() as conn:
            conn.execute(
                "UPDATE agent.inquiries SET planned_at = %s WHERE user_id=%s AND slot=1",
                (clock(9, 30).now(UTC) - timedelta(hours=8), account[0]),
            )
        data = client.get("/api/v1/agent/initiative").json()
    morning = next(item for item in data["plan"] if item["slot"] == 1)
    assert morning["status"] == "expired"


def test_repeated_dismissal_quiets_that_slot_for_a_week(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with db() as conn:
        for offset in range(1, 4):
            conn.execute(
                """INSERT INTO agent.inquiries
                (user_id,local_date,slot,kind,question,prompt,planned_at,status)
                VALUES (%s,%s,3,'gap_note','旧问题','text',now(),'dismissed')""",
                (account[0], datetime.now(TZ).date() - timedelta(days=offset)),
            )
    reset_plan(account[0])
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        slots = [item["slot"] for item in client.get("/api/v1/agent/initiative").json()["plan"]]
    assert slots == [1, 2]  # 第 3 槽位被连续忽略三次，今天不再问


def test_silent_hours_show_plan_without_asking(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(23)):
        data = client.get("/api/v1/agent/initiative").json()
    assert data["question"] is None and len(data["plan"]) == 3
    assert data["state"]["text"]


def test_preference_switch_silences_questions_but_keeps_state(client, account):
    sign_in(client, account[1])
    client.put("/api/v1/me/preferences", json={"proactive_questions": False})
    data = client.get("/api/v1/agent/initiative").json()
    assert data["plan"] == [] and data["question"] is None
    assert data["state"]["text"]
    with db() as conn:
        rows = conn.execute(
            "SELECT count(*) AS n FROM agent.inquiries WHERE user_id=%s", (account[0],)
        ).fetchone()["n"]
    assert rows == 0


def test_tomorrow_is_planned_once_today_is_finished(client, account):
    from unittest.mock import patch

    sign_in(client, account[1])
    with patch("app.modules.agent.application.initiative.datetime", clock(10)):
        assert client.get("/api/v1/agent/initiative").json()["upcoming"] == []
    with patch("app.modules.agent.application.initiative.datetime", clock(22)):
        upcoming = client.get("/api/v1/agent/initiative").json()["upcoming"]
    assert [item["slot"] for item in upcoming] == [1, 2, 3]
    moments = [datetime.fromisoformat(item["planned_at"]) for item in upcoming]
    assert all(moment > datetime.now(UTC) for moment in moments)
