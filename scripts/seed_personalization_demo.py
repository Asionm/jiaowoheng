"""Create a reproducible synthetic population in a dedicated *_demo database."""

import argparse
import os
import random
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT / "apps/api"))


def initialize(dsn, reset):
    config = conninfo_to_dict(dsn)
    name = config.get("dbname", "")
    if not name.endswith("_demo") or not name.replace("_", "").isalnum():
        raise ValueError("演示数据库名称必须以 _demo 结尾")
    admin = make_conninfo(dsn, dbname="postgres")
    with psycopg.connect(admin, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone()
        if exists and reset:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
            exists = False
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def seed(dsn, count, seed_number, base_day):
    from app.migrate import migrate
    from app.modules.agent.application.profiling import rebuild_portrait
    from app.modules.agent.application.recommendations import (
        adopt,
        ensure_templates,
        get_recommendation,
        rebuild_contributions,
    )
    from app.modules.agent.domain.personalization import AdoptTemplate
    from app.modules.agent.domain.topics import TOPICS, generic_tasks
    from app.modules.health import public as health
    from app.modules.health.public import CheckinCreate, ExerciseCreate, MealCreate
    from app.modules.identity.infrastructure.security import hash_password
    from app.modules.planning import public as planning
    from app.modules.planning.public import TaskUpdate

    migrate(dsn)
    rng = random.Random(seed_number)
    password_hash = hash_password("Demo12345!")
    users = []
    topics = list(TOPICS)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        for index in range(count):
            rng = random.Random(f"population:{seed_number}:{index}")
            user = uuid5(NAMESPACE_URL, f"jiawoheng-demo:{seed_number}:{index}")
            users.append(user)
            if conn.execute("SELECT 1 FROM identity.users WHERE id=%s", (user,)).fetchone():
                continue
            topic = topics[index % len(topics)]
            secondary = rng.choice(topics)
            available = rng.choice([15, 25, 30, 45, 60])
            conn.execute(
                """INSERT INTO identity.users(id,display_name,data_origin,preferences)
                VALUES (%s,%s,'simulated',%s)""",
                (
                    user,
                    f"演示用户 {index + 1:03d}",
                    Jsonb(
                        {
                            "agent_planning_access": True,
                            "agent_health_access": True,
                            "daily_summary": False,
                            "weekly_summary": False,
                        }
                    ),
                ),
            )
            conn.execute(
                "INSERT INTO identity.credentials(user_id,username,password_hash) "
                "VALUES (%s,%s,%s)",
                (user, f"demo_{index + 1:03d}", password_hash),
            )
            for scope in [
                "portrait:chat",
                "portrait:planning",
                "portrait:health",
                "portrait:external",
                "recommendations:personalize",
                "recommendations:contribute",
            ]:
                enabled = index < 6 or rng.random() > 0.1
                conn.execute(
                    """INSERT INTO identity.consents(user_id,scope,granted_at,revoked_at)
                    VALUES (%s,%s,CASE WHEN %s THEN now() END,
                    CASE WHEN %s THEN NULL ELSE now() END)""",
                    (user, scope, enabled, enabled),
                )
            tasks = generic_tasks(topic)
            for task in tasks:
                task["estimated_minutes"] = max(
                    5, task["estimated_minutes"] + rng.choice([-5, 0, 5])
                )
                task["steps"] = rng.sample(task["steps"], rng.randint(1, len(task["steps"])))
            group = planning.import_list(conn, user, TOPICS[topic][0], tasks)
            for task_id in group["task_ids"]:
                if rng.random() < 0.65:
                    planning.update_task(
                        conn, user, task_id, TaskUpdate(status="completed", version=1)
                    )
            for day_index in range(30):
                day = base_day - timedelta(days=day_index)
                moment = datetime.combine(day, time(rng.choice([7, 12, 19, 21])), UTC)
                selected = topic if rng.random() < 0.8 else secondary
                text = f"我喜欢{TOPICS[selected][0]}，想{TOPICS[selected][1]}。"
                if day_index == 0:
                    text += f"我通常晚上有 {available} 分钟。"
                conn.execute(
                    "INSERT INTO agent.messages(user_id,role,content,created_at) "
                    "VALUES (%s,'user',%s,%s)",
                    (user, text, moment),
                )
                if rng.random() > 0.25:
                    health.create_checkin(
                        conn,
                        user,
                        CheckinCreate(
                            sleep_hours=round(rng.uniform(5.5, 9), 1),
                            stress_rating=rng.randint(1, 5),
                            occurred_at=moment,
                        ),
                    )
                if rng.random() > 0.4:
                    health.create_exercise(
                        conn,
                        user,
                        ExerciseCreate(
                            activity="跑步" if selected == "running" else "步行",
                            duration_minutes=rng.randint(10, 50),
                            occurred_at=moment,
                        ),
                    )
                if rng.random() > 0.2:
                    health.create_meal(
                        conn,
                        user,
                        MealCreate(
                            items=rng.sample(["米饭", "蔬菜", "鸡蛋", "豆腐", "牛奶"], 2),
                            occurred_at=moment,
                        ),
                    )
            conn.commit()
            print(f"created demo_{index + 1:03d}", flush=True)
        templates = ensure_templates(conn)
        for index, user in enumerate(users):
            rng = random.Random(f"feedback:{seed_number}:{index}")
            rebuild_portrait(conn, user)
            rebuild_contributions(conn, user)
            for template in rng.sample(templates, 2):
                decision = rng.choice(["helpful", "helpful", "dismissed"])
                conn.execute(
                    """INSERT INTO agent.recommendation_feedback(user_id,template_id,decision)
                    VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (user, template["id"], decision),
                )
            conn.commit()
        for index, user in enumerate(users):
            rng = random.Random(f"adoption:{seed_number}:{index}")
            choices = rng.sample(templates, rng.randint(1, 2))
            for selected in choices:
                if conn.execute(
                    "SELECT 1 FROM agent.template_adoptions WHERE user_id=%s AND template_id=%s",
                    (user, selected["id"]),
                ).fetchone():
                    continue
                template = get_recommendation(conn, user, selected["id"])
                adopt(
                    conn,
                    user,
                    template.id,
                    AdoptTemplate(
                        request_id=uuid5(NAMESPACE_URL, f"demo-adopt:{user}:{template.id}"),
                        version=template.version,
                        title=f"尝试 · {template.title}",
                        tasks=template.tasks,
                    ),
                )
            conn.commit()

    print(f"演示库已就绪，{count} 位随机用户；账号 demo_001 至 demo_{count:03d}，密码 Demo12345!")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--users", type=int, default=120)
    parser.add_argument("--seed", type=int, default=20261118)
    parser.add_argument("--base-day", type=date.fromisoformat, default=date.today())
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    if not args.dsn:
        parser.error("请指定独立演示库的 --dsn 或 DATABASE_URL")
    initialize(args.dsn, args.reset)
    seed(args.dsn, args.users, args.seed, args.base_day)


if __name__ == "__main__":
    main()
