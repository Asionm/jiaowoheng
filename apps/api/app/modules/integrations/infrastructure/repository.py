def connection_status(conn, user):
    return conn.execute(
        "SELECT * FROM integrations.connections WHERE user_id=%s AND provider='oppo_demo'",
        (user,),
    ).fetchone()


def save_connection(conn, user, paused=False, synced=False):
    return conn.execute(
        """INSERT INTO integrations.connections
        (user_id,provider,status,data_origin,paused,last_synced_at)
        VALUES (%s,'oppo_demo','connected','simulated',%s,CASE WHEN %s THEN now() END)
        ON CONFLICT(user_id,provider) DO UPDATE SET status='connected',paused=excluded.paused,
        last_synced_at=COALESCE(excluded.last_synced_at,integrations.connections.last_synced_at)
        RETURNING *""",
        (user, paused, synced),
    ).fetchone()


def insert_signal(conn, user, kind, content):
    return conn.execute(
        "INSERT INTO integrations.signals(user_id,kind,content) VALUES (%s,%s,%s) RETURNING *",
        (user, kind, content),
    ).fetchone()


def get_signal(conn, user, signal_id):
    return conn.execute(
        "SELECT * FROM integrations.signals WHERE user_id=%s AND id=%s", (user, signal_id)
    ).fetchone()


def list_signals(conn, user):
    return conn.execute(
        """SELECT * FROM integrations.signals WHERE user_id=%s AND shared_at IS NOT NULL
        ORDER BY created_at DESC LIMIT 50""",
        (user,),
    ).fetchall()


def share_signal(conn, user, signal_id):
    conn.execute(
        "UPDATE integrations.signals SET shared_at=now() WHERE user_id=%s AND id=%s",
        (user, signal_id),
    )
