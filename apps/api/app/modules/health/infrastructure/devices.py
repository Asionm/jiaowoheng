def list_records(conn, user):
    return conn.execute(
        """SELECT * FROM health.device_records WHERE user_id=%s
        ORDER BY day DESC LIMIT 30""",
        (user,),
    ).fetchall()


def import_record(conn, user, record):
    return conn.execute(
        """INSERT INTO health.device_records
        (user_id,provider,external_id,day,steps,sleep_hours,exercise_minutes,data_origin)
        VALUES (%s,'oppo_demo',%s,%s,%s,%s,%s,'simulated')
        ON CONFLICT(user_id,provider,external_id) DO NOTHING RETURNING *""",
        (
            user,
            record["external_id"],
            record["day"],
            record["steps"],
            record["sleep_hours"],
            record["exercise_minutes"],
        ),
    ).fetchone()


def clear_records(conn, user):
    rows = conn.execute(
        "DELETE FROM health.device_records WHERE user_id=%s AND provider='oppo_demo' RETURNING id",
        (user,),
    ).fetchall()
    return [row["id"] for row in rows]


def summarize_records(conn, user, first_day, end_day):
    """Keep each provider separate and use one daily snapshot per provider."""
    return conn.execute(
        """WITH daily AS (
            SELECT DISTINCT ON (provider,day) * FROM health.device_records
            WHERE user_id=%s AND day >= %s AND day < %s
            ORDER BY provider,day,created_at DESC,id DESC
        ) SELECT provider,data_origin,count(*)::int AS days,
            sum(steps)::int AS steps,round(avg(sleep_hours)::numeric,1)::float AS sleep_hours,
            sum(exercise_minutes)::int AS exercise_minutes
        FROM daily GROUP BY provider,data_origin ORDER BY provider,data_origin""",
        (user, first_day, end_day),
    ).fetchall()
