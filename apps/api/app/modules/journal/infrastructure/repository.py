from psycopg import Connection
from psycopg.types.json import Jsonb

from app.core.events import LifeEventInput

_source_ports = {}


def remove_source_events(conn, user, module, ids):
    if not ids:
        return
    conn.execute(
        """DELETE FROM journal.reports r WHERE r.user_id=%s AND EXISTS (
        SELECT 1 FROM journal.life_events e WHERE e.user_id=r.user_id
        AND e.source_module=%s AND e.source_entity_id=ANY(%s::uuid[])
        AND (e.occurred_at AT TIME ZONE r.timezone)::date
        BETWEEN r.period_start AND r.period_end)""",
        (user, module, ids),
    )
    conn.execute(
        """DELETE FROM journal.life_events WHERE user_id=%s AND source_module=%s
        AND source_entity_id=ANY(%s::uuid[])""",
        (user, module, ids),
    )


def configure_sources(**ports):
    _source_ports.update(ports)


def append_event(conn: Connection, event: LifeEventInput) -> None:
    conn.execute(
        """INSERT INTO journal.life_events
        (user_id, source_module, source_entity_id, event_type, occurred_at, status, title)
        VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (
            event.user_id,
            event.source_module,
            event.source_entity_id,
            event.event_type,
            event.occurred_at,
            event.status,
            event.title,
        ),
    )


def event_totals(conn, user, start, end, timezone, modules):
    return conn.execute(
        """SELECT (occurred_at AT TIME ZONE %s)::date AS date,
        count(*) FILTER (WHERE source_module IN ('health','carbon')) AS health,
        count(*) FILTER (WHERE source_module='planning') AS planning,
        count(*) FILTER (WHERE source_module NOT IN ('health','carbon','planning')) AS other,
        count(*) FILTER (WHERE status='completed') AS completed
        FROM journal.life_events WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s
        AND source_module=ANY(%s) GROUP BY 1 ORDER BY 1""",
        (timezone, user, start, end, modules),
    ).fetchall()


def record_rhythm(conn, user, timezone, start, end):
    """逐日取首末记录时刻，再对天数取中位数；单日一条记录不参与跨度统计。"""
    return conn.execute(
        """WITH local_events AS (
            SELECT (occurred_at AT TIME ZONE %s)::date AS day,
                occurred_at AT TIME ZONE %s AS local
            FROM journal.life_events WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s
        ), per_day AS (
            SELECT day, count(*) AS records,
                extract(epoch FROM min(local) - date_trunc('day', min(local))) / 3600.0
                    AS first_hour,
                extract(epoch FROM max(local) - date_trunc('day', max(local))) / 3600.0
                    AS last_hour,
                extract(epoch FROM max(local) - min(local)) / 3600.0 AS span
            FROM local_events GROUP BY day
        )
        SELECT count(*) AS days,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY first_hour) AS first_hour,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY last_hour) AS last_hour,
            percentile_cont(0.5)
                WITHIN GROUP (ORDER BY CASE WHEN records > 1 THEN span END) AS span_hours
        FROM per_day""",
        (timezone, timezone, user, start, end),
    ).fetchone()


def events_for_day(conn, user, start, end, modules, limit=50, offset=0):
    return conn.execute(
        """SELECT id,source_module,source_entity_id,event_type,occurred_at,status,title
        FROM journal.life_events WHERE user_id=%s AND occurred_at >= %s AND occurred_at < %s
        AND source_module=ANY(%s) ORDER BY occurred_at DESC,id DESC LIMIT %s OFFSET %s""",
        (user, start, end, modules, limit, offset),
    ).fetchall()


def save_report(conn, user, start, end, kind, timezone, content):
    return conn.execute(
        """INSERT INTO journal.reports(user_id,period_start,period_end,report_type,timezone,content)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(user_id,report_type,period_start,timezone)
        DO UPDATE SET content=excluded.content,period_end=excluded.period_end,generated_at=now()
        RETURNING id,report_type,period_start,period_end,timezone,content,generated_at""",
        (user, start, end, kind, timezone, Jsonb(content)),
    ).fetchone()


def find_report(conn, user, kind, start, timezone):
    return conn.execute(
        """SELECT * FROM journal.reports WHERE user_id=%s AND report_type=%s
        AND period_start=%s AND timezone=%s""",
        (user, kind, start, timezone),
    ).fetchone()


def lock_reflection(conn, key):
    return conn.execute(
        "SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked",
        (key,),
    ).fetchone()["locked"]


def unlock_reflection(conn, key):
    conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (key,))


def activity_stats(conn, user, start, end) -> dict:
    """一个 UTC 区间内的真实聚合：完成任务数、专注分钟、健康记录数、生活事件总数。

    只统计实际发生：完成事件按 planning.task.completed.v1 计数，专注只算
    已保存的 completed 会话（计划中的时长不算实际专注，docs/09 §8.3）。
    """
    row = conn.execute(
        """SELECT
            (SELECT count(*) FROM (
                SELECT DISTINCT ON (source_entity_id) event_type,occurred_at
                FROM journal.life_events WHERE user_id=%s
                AND occurred_at<%s
                AND event_type IN ('planning.task.completed.v1','planning.task.reopened.v1')
                ORDER BY source_entity_id,occurred_at DESC,created_at DESC,id DESC
            ) latest WHERE event_type='planning.task.completed.v1'
                AND occurred_at>=%s AND occurred_at<%s) AS tasks_completed,
            COUNT(*) FILTER (WHERE source_module = 'health') AS health_records,
            COUNT(*) AS events
        FROM journal.life_events
        WHERE user_id = %s AND occurred_at >= %s AND occurred_at < %s""",
        (user, end, start, end, user, start, end),
    ).fetchone()
    focus_minutes = _source_ports["focus_minutes"](conn, user, start, end)
    return {
        "tasks_completed": int(row["tasks_completed"] or 0),
        "health_records": int(row["health_records"] or 0),
        "events": int(row["events"] or 0),
        "focus_minutes": focus_minutes,
    }


def health_digest(conn, user, start, end):
    return _source_ports["health_digest"](conn, user, start, end)


def health_by_day(conn, user, first_day, last_day, start, end, timezone_name):
    return _source_ports["health_by_day"](
        conn, user, first_day, last_day, start, end, timezone_name
    )


def list_reports(conn, user, kind, limit, day=None):
    where = "WHERE user_id=%s"
    params: list[object] = [user]
    if day is not None:
        where += " AND period_start<=%s AND period_end>=%s"
        params += [day, day]
    if kind:
        where += " AND report_type=%s"
        params.append(kind)
    params.append(limit)
    return conn.execute(
        f"""SELECT id,report_type,period_start,period_end,timezone,content,generated_at
        FROM journal.reports {where}
        ORDER BY period_start DESC, generated_at DESC LIMIT %s""",
        params,
    ).fetchall()
