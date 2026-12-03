"""每日三问的仓储：只写 agent.inquiries，业务事实由各自模块的 public 用例提供。"""

from datetime import datetime
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb


def ensure(conn: Connection, user: UUID, rows: list[dict]) -> None:
    """按 (user, 日期, 槽位) 幂等落库；已存在的槽位保持原状态，不换措辞复活。"""
    for row in rows:
        conn.execute(
            """INSERT INTO agent.inquiries
            (user_id, local_date, slot, kind, question, prompt, options, evidence, planned_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, local_date, slot) DO NOTHING""",
            (
                user,
                row["local_date"],
                row["slot"],
                row["kind"],
                row["question"],
                row["prompt"],
                Jsonb(row["options"]),
                Jsonb(row["evidence"]),
                row["planned_at"],
            ),
        )


def fetch_day(conn: Connection, user: UUID, local_date) -> list[dict]:
    return conn.execute(
        """SELECT id, slot, kind, question, prompt, options, evidence, planned_at,
        status, answer, answered_at, local_date
        FROM agent.inquiries WHERE user_id=%s AND local_date=%s ORDER BY slot""",
        (user, local_date),
    ).fetchall()


def exists_today(conn: Connection, user: UUID, local_date) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM agent.inquiries WHERE user_id=%s AND local_date=%s LIMIT 1",
            (user, local_date),
        ).fetchone()
        is not None
    )


def expire_stale(conn: Connection, user: UUID, local_date, cutoff: datetime) -> None:
    """过点太久没回答的问题直接作废，不留到第二天补发。"""
    conn.execute(
        """UPDATE agent.inquiries SET status='expired', updated_at=now()
        WHERE user_id=%s AND local_date=%s AND status='pending' AND planned_at < %s""",
        (user, local_date, cutoff),
    )


def get_locked(conn: Connection, user: UUID, inquiry_id: UUID) -> dict | None:
    return conn.execute(
        "SELECT * FROM agent.inquiries WHERE user_id=%s AND id=%s FOR UPDATE",
        (user, inquiry_id),
    ).fetchone()


def resolve(conn: Connection, inquiry: dict, status: str, answer: dict | None) -> dict:
    return conn.execute(
        """UPDATE agent.inquiries SET status=%s, answer=%s,
        answered_at=CASE WHEN %s='answered' THEN now() ELSE answered_at END,
        updated_at=now() WHERE id=%s RETURNING *""",
        (status, Jsonb(answer), status, inquiry["id"]),
    ).fetchone()


def quiet_slots(conn: Connection, user: UUID, since, slots: tuple[int, ...]) -> set[int]:
    """最近被连续"先不用"的槽位：同槽位忽略满 3 次就自动安静，不再追问。"""
    rows = conn.execute(
        """SELECT slot, count(*) AS ignored FROM agent.inquiries
        WHERE user_id=%s AND slot=ANY(%s) AND status='dismissed' AND created_at >= %s
        GROUP BY slot HAVING count(*) >= 3""",
        (user, list(slots), since),
    ).fetchall()
    return {int(row["slot"]) for row in rows}


def delegation_history(conn: Connection, user: UUID, since: datetime) -> list[dict]:
    """最近的委派建议记录：用于"本周不再提"降噪（同一待办短期内不再上榜）。"""
    return conn.execute(
        """SELECT evidence, answer, status, created_at FROM agent.inquiries
        WHERE user_id=%s AND kind='delegation' AND created_at >= %s
        ORDER BY created_at DESC""",
        (user, since),
    ).fetchall()
