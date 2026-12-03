# 复用 test_common 的公共夹具，使全部集成测试可通过 conftest 发现。
import os

import psycopg

from tests.integration.test_common import account, client, sign_in  # noqa: F401

DSN = os.getenv("DATABASE_URL")

# 每个指向 identity.users 的外键都要在这里出现：少一张表就删不掉用户，
# 脏数据留到下一次运行，报错点和真正的成因隔了一个用例。
USER_TABLES = (
    "integrations.recording_tasks",
    "integrations.life_record_plans",
    "integrations.life_records",
    "agent.action_logs",
    "agent.template_adoptions",
    "agent.recommendation_feedback",
    "agent.template_contributions",
    "agent.personalization_refresh",
    "agent.inquiries",
    "agent.memories",
    "agent.messages",
    "agent.suggestions",
    "agent.tool_calls",
    "bridge.devices",
    "bridge.pair_codes",
    "bridge.task_runs",
    "carbon.activities",
    "health.checkins",
    "health.device_records",
    "health.exercises",
    "health.meals",
    "identity.consents",
    "identity.credentials",
    "identity.sessions",
    "integrations.connections",
    "integrations.signals",
    "journal.life_events",
    "journal.reports",
    "media.assets",
    "planning.events",
    "planning.focus_sessions",
    "planning.reminders",
    "planning.suggestions",
    "planning.task_lists",
    "planning.tasks",
)


def purge_user(user) -> None:
    """删掉一个测试账号产生的全部行，最后删用户本身。

    自带夹具的测试文件（建议流、自动小结）都只列了自己想到的那几张表，别处写进去的行就留了下来；
    统一走这里，加一个功能不必再回头补每个文件的清理清单。
    autocommit 也是必需的：这些表没有 ON DELETE CASCADE，一条失败会把同事务里后面的删除一起回滚。
    """
    with psycopg.connect(DSN, autocommit=True) as conn:
        # task_steps 上没有 user_id，只能顺着自己的任务删。
        conn.execute(
            "DELETE FROM planning.task_steps WHERE task_id IN "
            "(SELECT id FROM planning.tasks WHERE user_id=%s)",
            (user,),
        )
        for table in USER_TABLES:
            # Table names are fixed test constants, never user input.
            if conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] is not None:
                conn.execute(f"DELETE FROM {table} WHERE user_id=%s", (user,))
        conn.execute("DELETE FROM identity.users WHERE id=%s", (user,))
