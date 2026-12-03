from datetime import UTC, datetime, timedelta
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb


def create_account(conn: Connection, username: str, password_hash: str, name: str) -> UUID:
    user = conn.execute(
        "INSERT INTO identity.users(display_name) VALUES (%s) RETURNING id", (name,)
    ).fetchone()["id"]
    conn.execute(
        "INSERT INTO identity.credentials(user_id,username,password_hash) VALUES (%s,%s,%s)",
        (user, username, password_hash),
    )
    return user


def get_profile(conn: Connection, user_id: UUID) -> dict | None:
    return conn.execute(
        """SELECT u.id, c.username, u.display_name, u.timezone, u.preferences,u.data_origin
        FROM identity.users u LEFT JOIN identity.credentials c ON c.user_id=u.id
        WHERE u.id=%s""",
        (user_id,),
    ).fetchone()


def credential(conn: Connection, username: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM identity.credentials WHERE username=%s FOR UPDATE", (username.lower(),)
    ).fetchone()


def record_login(conn: Connection, user_id: UUID, success: bool):
    if success:
        conn.execute(
            "UPDATE identity.credentials SET failed_attempts=0, locked_until=NULL WHERE user_id=%s",
            (user_id,),
        )
    else:
        conn.execute(
            """UPDATE identity.credentials SET
            failed_attempts=CASE WHEN locked_until <= now() THEN 1 ELSE failed_attempts+1 END,
            locked_until=CASE WHEN failed_attempts >= 9 AND
                (locked_until IS NULL OR locked_until > now())
                THEN now()+interval '15 minutes' ELSE NULL END WHERE user_id=%s""",
            (user_id,),
        )


def create_session(conn: Connection, token_hash: str, csrf_hash: str, user: UUID, hours: int):
    conn.execute("DELETE FROM identity.sessions WHERE expires_at <= now()")
    conn.execute(
        """INSERT INTO identity.sessions(token_hash,csrf_hash,user_id,expires_at)
        VALUES (%s,%s,%s,%s)""",
        (token_hash, csrf_hash, user, datetime.now(UTC) + timedelta(hours=hours)),
    )


def find_session(conn: Connection, token_hash: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM identity.sessions WHERE token_hash=%s AND expires_at > now()",
        (token_hash,),
    ).fetchone()


def delete_session(conn: Connection, token_hash: str):
    conn.execute("DELETE FROM identity.sessions WHERE token_hash=%s", (token_hash,))


def update_profile(conn: Connection, user: UUID, name: str, timezone: str):
    conn.execute(
        "UPDATE identity.users SET display_name=%s, timezone=%s, updated_at=now() WHERE id=%s",
        (name.strip(), timezone, user),
    )


def update_preferences(conn: Connection, user: UUID, preferences: dict):
    conn.execute(
        "UPDATE identity.users SET preferences=%s, updated_at=now() WHERE id=%s",
        (Jsonb(preferences), user),
    )
    for scope, enabled in [
        ("agent:health:read", preferences["agent_health_access"]),
        ("agent:planning:read", preferences["agent_planning_access"]),
    ]:
        conn.execute(
            """INSERT INTO identity.consents(user_id,scope,granted_at,revoked_at)
            VALUES (%s,%s,CASE WHEN %s THEN now() ELSE NULL END,
                CASE WHEN %s THEN NULL ELSE now() END)
            ON CONFLICT(user_id,scope) DO UPDATE SET
            granted_at=excluded.granted_at, revoked_at=excluded.revoked_at,
            version=identity.consents.version+1""",
            (user, scope, enabled, enabled),
        )


def service_user_ids(conn):
    return [
        row["id"] for row in conn.execute("SELECT id FROM identity.users ORDER BY id").fetchall()
    ]


def lock_consents(conn, user):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"consents:{user}",))


def consent_rows(conn, user):
    return conn.execute(
        """SELECT scope,version,(granted_at IS NOT NULL AND revoked_at IS NULL) AS enabled
        FROM identity.consents WHERE user_id=%s""",
        (user,),
    ).fetchall()


def save_consent(conn, user, scope, enabled):
    conn.execute(
        """INSERT INTO identity.consents(user_id,scope,granted_at,revoked_at)
        VALUES (%s,%s,CASE WHEN %s THEN now() END,CASE WHEN %s THEN NULL ELSE now() END)
        ON CONFLICT(user_id,scope) DO UPDATE SET granted_at=excluded.granted_at,
        revoked_at=excluded.revoked_at,version=identity.consents.version+1""",
        (user, scope, enabled, enabled),
    )


def data_origin(conn, user):
    return conn.execute("SELECT data_origin FROM identity.users WHERE id=%s", (user,)).fetchone()[
        "data_origin"
    ]
