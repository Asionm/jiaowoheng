"""Persistence shared by tool proposals, conversation receipts and briefings."""

from psycopg.types.json import Jsonb


def owned_source(conn, user, message_id):
    return conn.execute(
        "SELECT id FROM agent.messages WHERE id=%s AND user_id=%s AND role='user'",
        (message_id, user),
    ).fetchone()


def propose(conn, user, key, evidence, tool, params, message_id):
    return conn.execute(
        """INSERT INTO agent.suggestions AS existing
        (user_id,trigger_key,evidence,proposed_tools,expires_at,source_message_id)
        VALUES (%s,%s,%s,%s,now()+interval '24 hours',%s)
        ON CONFLICT(user_id,trigger_key) WHERE source_message_id IS NOT NULL
        DO UPDATE SET
        evidence=CASE WHEN existing.status='pending' THEN excluded.evidence
            ELSE existing.evidence END,
        proposed_tools=CASE WHEN existing.status='pending' THEN excluded.proposed_tools
            ELSE existing.proposed_tools END,
        version=existing.version + CASE WHEN existing.status='pending'
            AND existing.proposed_tools IS DISTINCT FROM excluded.proposed_tools THEN 1 ELSE 0 END
        RETURNING *""",
        (user, key, Jsonb(evidence), Jsonb([{"tool": tool, "arguments": params}]), message_id),
    ).fetchone()


def pending(conn, user, message_id=None):
    return conn.execute(
        """SELECT * FROM agent.suggestions WHERE user_id=%s
        AND source_message_id IS NOT NULL AND status='pending'
        AND (%s::uuid IS NULL OR source_message_id=%s)
        AND expires_at>now() AND available_at<=now()
        ORDER BY created_at DESC LIMIT 20""",
        (user, message_id, message_id),
    ).fetchall()


def get_locked(conn, user, action_id):
    return conn.execute(
        "SELECT * FROM agent.suggestions WHERE user_id=%s AND id=%s FOR UPDATE",
        (user, action_id),
    ).fetchone()


def for_sources(conn, user, source_ids):
    if not source_ids:
        return []
    return conn.execute(
        """SELECT * FROM agent.suggestions WHERE user_id=%s
        AND source_message_id=ANY(%s::uuid[]) ORDER BY created_at,id""",
        (user, list(source_ids)),
    ).fetchall()


def executed(conn, user, action_id, tool, arguments, result):
    conn.execute(
        """INSERT INTO agent.action_logs
        (suggestion_id,user_id,tool,params,idempotency_key,approved_at,executed_at,result)
        VALUES (%s,%s,%s,%s,%s,now(),now(),%s)""",
        (action_id, user, tool, Jsonb(arguments), str(action_id), Jsonb(result)),
    )
    return conn.execute(
        """UPDATE agent.suggestions SET status='executed',result=%s,version=version+1
        WHERE id=%s AND user_id=%s RETURNING *""",
        (Jsonb(result), action_id, user),
    ).fetchone()


def dismiss_source(conn, user, message_id):
    conn.execute(
        """UPDATE agent.suggestions SET status='dismissed'
        WHERE user_id=%s AND source_message_id=%s AND status='pending'""",
        (user, message_id),
    )


def feedback(conn, user, action_id, decision):
    changes = (
        "available_at=now()+interval '2 hours'" if decision == "later" else "status='dismissed'"
    )
    return conn.execute(
        f"""UPDATE agent.suggestions SET {changes},version=version+1
        WHERE user_id=%s AND id=%s AND source_message_id IS NOT NULL
        AND status='pending' RETURNING id""",
        (user, action_id),
    ).fetchone()


def briefing_state(conn, user, key, local_midnight):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"briefing:{user}",))
    previous = conn.execute(
        """SELECT * FROM agent.suggestions WHERE user_id=%s AND trigger_key=%s
        ORDER BY created_at DESC LIMIT 1""",
        (user, key),
    ).fetchone()
    stats = conn.execute(
        """SELECT count(*) AS count, max(shown_at) AS latest FROM agent.suggestions
        WHERE user_id=%s AND source_message_id IS NULL AND shown_at >= %s""",
        (user, local_midnight),
    ).fetchone()
    return previous, stats


def show_briefing(conn, user, key, candidate):
    conn.execute(
        """INSERT INTO agent.suggestions
        (user_id,trigger_key,evidence,proposed_tools,expires_at,shown_at)
        VALUES (%s,%s,%s,'[]'::jsonb,now()+interval '24 hours',now())
        ON CONFLICT(user_id,trigger_key)
        WHERE status IN ('pending','approved','executing') DO NOTHING""",
        (user, key, Jsonb(candidate)),
    )


def dismiss_briefing(conn, user, key):
    conn.execute(
        """UPDATE agent.suggestions SET status='dismissed'
        WHERE user_id=%s AND trigger_key=%s AND status='pending'""",
        (user, key),
    )
