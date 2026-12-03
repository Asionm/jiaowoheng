"""向本地 jiaowoheng 账号填充一套真实感演示数据。

内容：过去 7 天的饮食/运动/身心打卡、本月分散到期的待办（含完成/取消）、
两条 Agent 对话。所有记录走公开 API 写入，时间线与统计口径与真实使用一致。

用法（数据相对"今天"生成，可重复执行；已有数据时自动跳过）：
    .venv/Scripts/python.exe scripts/seed_demo_data.py
可选环境变量：SEED_BASE_URL（默认 http://127.0.0.1:18000）
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx

BASE = os.environ.get("SEED_BASE_URL", "http://127.0.0.1:18000").rstrip("/")
CST = timezone(timedelta(hours=8))
TODAY = datetime.now(CST).date()


def iso(day_offset: int, hour: int, minute: int = 0) -> str:
    day = TODAY + timedelta(days=day_offset)
    return f"{day.isoformat()}T{hour:02d}:{minute:02d}:00+08:00"


STEPS_BY_TITLE = {
    "复习英语单词": ["完成 Unit 5 词表", "跟读 20 分钟"],
    "准备小组展示": ["写提纲", "做幻灯片"],
}
IMPORTANT_TITLES = {"复习英语单词", "准备小组展示"}


def _enrich(client: httpx.Client, tasks: list[dict]) -> None:
    """幂等补充：星标与清单步骤（Microsoft To Do 式），已有则跳过。"""
    added = 0
    starred = 0
    for task in tasks:
        if task["status"] != "pending":
            continue
        if task["title"] in IMPORTANT_TITLES and not task["important"]:
            client.patch(
                f"/api/v1/planning/tasks/{task['id']}",
                json={"important": True, "version": task["version"]},
            ).raise_for_status()
            starred += 1
        wanted = STEPS_BY_TITLE.get(task["title"])
        if not wanted:
            continue
        detail = client.get(f"/api/v1/planning/tasks/{task['id']}").json()
        existing = {s["title"] for s in detail["steps"]}
        for title in wanted:
            if title not in existing:
                client.post(
                    f"/api/v1/planning/tasks/{task['id']}/steps",
                    json={"title": title},
                ).raise_for_status()
                added += 1
    if starred:
        print(f"星标 {starred} 条")
    print(f"清单步骤补充 {added} 条")


def _enrich_focus(client: httpx.Client) -> None:
    """幂等补充一条今天的专注记录（25 分钟，关联英语复习）。"""
    focus = client.get("/api/v1/planning/focus").json()
    if focus:
        return
    review = next(
        (
            t
            for t in client.get("/api/v1/planning/tasks").json()
            if t["title"] == "复习英语单词" and t["status"] == "pending"
        ),
        None,
    )
    client.post(
        "/api/v1/planning/focus",
        json={
            "minutes": 25,
            "status": "completed",
            "task_id": review["id"] if review else None,
        },
    ).raise_for_status()
    print("专注记录 1 条（今天 · 25 分钟）")


def _enrich_lists(client: httpx.Client) -> None:
    """幂等建立「学习」列表并把两条学习类待办归进去。"""
    lists = client.get("/api/v1/planning/lists").json()
    if lists:
        return
    created = client.post("/api/v1/planning/lists", json={"title": "学习"})
    created.raise_for_status()
    list_id = created.json()["id"]
    moved = 0
    for task in client.get("/api/v1/planning/tasks").json():
        if task["title"] in ("复习英语单词", "准备小组展示") and task["status"] == "pending":
            client.patch(
                f"/api/v1/planning/tasks/{task['id']}",
                json={"list_id": list_id, "version": task["version"]},
            ).raise_for_status()
            moved += 1
    print(f"列表「学习」已创建，归入 {moved} 条待办")


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=30) as client:
        r = client.post(
            "/api/v1/session",
            json={"username": "jiaowoheng", "password": "jiaowoheng"},
        )
        r.raise_for_status()
        csrf = client.cookies.get("jwh_csrf")
        if not csrf:
            raise RuntimeError("登录响应缺少 jwh_csrf cookie")
        client.headers["X-CSRF-Token"] = csrf
        print("已登录 jiaowoheng")

        tasks = client.get("/api/v1/planning/tasks").json()
        seeded = any(t["title"] == "整理健身计划" for t in tasks)
        if not seeded:
            pass  # 走下方的完整种子流程
        else:
            print("基础演示数据已存在，仅补充星标与步骤。")
            _enrich(client, tasks)
            _enrich_focus(client)
            _enrich_lists(client)
            return

        meals = [
            (-6, 8, 10, ["燕麦粥", "水煮蛋", "牛奶"], 420, 520),
            (-6, 12, 20, ["鸡胸肉沙拉", "全麦面包"], 500, 600),
            (-5, 19, 30, ["番茄牛腩饭"], 650, 780),
            (-4, 8, 0, ["豆浆", "菜包"], 350, 430),
            (-4, 18, 45, ["清蒸鲈鱼", "糙米饭"], 560, 680),
            (-3, 12, 0, ["兰州拉面"], 600, 700),
            (-2, 9, 15, ["煎蛋吐司", "黑咖啡"], 400, 480),
            (-1, 19, 10, ["麻婆豆腐", "米饭"], 580, 700),
            (0, 8, 5, ["小米粥", "茶叶蛋"], 380, 450),
            (0, 12, 30, ["青椒肉丝便当", "米饭"], 520, 640),
        ]
        for offset, hour, minute, items, lo, hi in meals:
            r = client.post(
                "/api/v1/health/meals",
                json={
                    "items": items,
                    "energy_min_kcal": lo,
                    "energy_max_kcal": hi,
                    "occurred_at": iso(offset, hour, minute),
                },
            )
            r.raise_for_status()
        print(f"饮食记录 {len(meals)} 条")

        exercises = [
            (-6, 7, 0, "晨跑", 30),
            (-5, 20, 0, "力量训练（上肢）", 45),
            (-4, 19, 30, "晚间散步", 40),
            (-3, 15, 0, "游泳", 50),
            (-1, 7, 0, "晨跑", 35),
            (0, 8, 40, "骑行通勤", 25),
        ]
        for offset, hour, minute, activity, minutes in exercises:
            r = client.post(
                "/api/v1/health/exercises",
                json={
                    "activity": activity,
                    "duration_minutes": minutes,
                    "occurred_at": iso(offset, hour, minute),
                },
            )
            r.raise_for_status()
        print(f"运动记录 {len(exercises)} 条")

        checkins = [
            (-6, 7.5, 2, 4),
            (-5, 6.5, 3, 3),
            (-4, 8.0, 2, 4),
            (-3, 7.0, 4, 2),
            (-2, 8.5, 1, 5),
            (-1, 6.0, 3, 3),
            (0, 7.5, 2, 4),
        ]
        for offset, sleep, stress, energy in checkins:
            r = client.post(
                "/api/v1/health/checkins",
                json={
                    "sleep_hours": sleep,
                    "stress_rating": stress,
                    "energy_rating": energy,
                    "occurred_at": iso(offset, 23, 0),
                },
            )
            r.raise_for_status()
        print(f"身心打卡 {len(checkins)} 条")

        # (标题, 到期偏移, 时, 分, 预计分钟) —— version 从 1 起，完成后自增。
        pending = [
            ("复习英语单词", 1, 9, 0, 45),
            ("交房租", 3, 12, 0, None),
            ("图书馆借书", 5, 14, 0, None),
            ("采购下周食材", 6, 10, 30, 60),
            ("跑步 5 公里", 8, 7, 30, 40),
            ("准备小组展示", 11, 15, 0, 90),
            ("清理房间", 13, 16, 0, None),
        ]
        completed = [
            ("整理健身计划", -3, 10, 0),
            ("预约体检", -1, 11, 0),
            ("写周报", 0, 9, 30),
        ]
        cancelled = [("看牙医", 2, 9, 0)]
        for title, offset, hour, minute, minutes in pending:
            body: dict = {
                "title": title,
                "due_at": iso(offset, hour, minute),
            }
            if minutes is not None:
                body["estimated_minutes"] = minutes
            client.post("/api/v1/planning/tasks", json=body).raise_for_status()
        for title, offset, hour, minute in completed + cancelled:
            r = client.post(
                "/api/v1/planning/tasks",
                json={"title": title, "due_at": iso(offset, hour, minute)},
            )
            r.raise_for_status()
            task_id = r.json()["id"]
            cancelled_titles = {c[0] for c in cancelled}
            status = "cancelled" if title in cancelled_titles else "completed"
            r = client.patch(
                f"/api/v1/planning/tasks/{task_id}",
                json={"status": status, "version": 1},
            )
            r.raise_for_status()
        print(
            f"待办 {len(pending)} 条待完成 + {len(completed)} 条已完成 + {len(cancelled)} 条已取消"
        )

        if not client.get("/api/v1/agent/messages").json():
            for content in ["回顾我最近的生活记录", "接下来一周我可以怎么安排？"]:
                client.post(
                    "/api/v1/agent/messages",
                    json={"content": content, "request_id": str(uuid.uuid4())},
                ).raise_for_status()
            print("Agent 对话 2 组")

        _enrich(client, client.get("/api/v1/planning/tasks").json())
        _enrich_focus(client)
        _enrich_lists(client)

        overview = client.get(
            "/api/v1/journal/overview",
            params={"day": TODAY.isoformat()},
        ).json()
        print(
            f"完成：今天时间线 {len(overview['timeline'])} 条，"
            f"完成事件 {overview['completed']}，计划 {overview['planning']}"
        )
        print("演示数据填充完毕。")


if __name__ == "__main__":
    main()
