from psycopg.types.json import Jsonb


def facts(conn, user):
    return conn.execute(
        """SELECT * FROM agent.memories WHERE user_id=%s AND category <> 'legacy'
        ORDER BY manual DESC,weight DESC,updated_at DESC,id""",
        (user,),
    ).fetchall()


def save_fact(
    conn,
    user,
    key,
    category,
    content,
    feature,
    scope,
    evidence,
    weight=1,
    attributes=None,
    manual=False,
):
    return conn.execute(
        """INSERT INTO agent.memories
        (user_id,dedup_key,category,content,feature_key,source_scope,evidence,weight,attributes,manual)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(user_id,dedup_key) DO UPDATE SET
        content=CASE WHEN agent.memories.manual THEN agent.memories.content
        ELSE excluded.content END,
        evidence=excluded.evidence, attributes=CASE WHEN agent.memories.manual
        THEN agent.memories.attributes ELSE excluded.attributes END,
        weight=CASE WHEN agent.memories.manual THEN agent.memories.weight ELSE excluded.weight END,
        updated_at=now()
        WHERE NOT agent.memories.suppressed
        RETURNING *""",
        (
            user,
            key,
            category,
            content,
            feature,
            scope,
            Jsonb(evidence),
            weight,
            Jsonb(attributes or {}),
            manual,
        ),
    ).fetchone()


def prune_facts(conn, user, live_keys):
    conn.execute(
        """DELETE FROM agent.memories WHERE user_id=%s AND category<>'legacy'
        AND dedup_key LIKE 'portrait:%%'
        AND NOT manual AND NOT suppressed AND NOT (dedup_key=ANY(%s::text[]))""",
        (user, live_keys),
    )


def prune_revoked(conn, user, scopes):
    conn.execute(
        """DELETE FROM agent.memories WHERE user_id=%s AND NOT manual
        AND NOT suppressed AND source_scope IS NOT NULL AND NOT(source_scope=ANY(%s::text[]))""",
        (user, scopes),
    )


def change_fact(conn, user, fact_id, data):
    return conn.execute(
        """UPDATE agent.memories SET content=%s,category=%s,feature_key=%s,
        attributes=%s,manual=true,suppressed=false,weight=%s,updated_at=now()
        WHERE id=%s AND user_id=%s AND category<>'legacy' RETURNING *""",
        (
            data.content.strip(),
            data.category,
            data.feature_key,
            Jsonb(
                {
                    "minutes": data.minutes,
                    "priority": data.priority,
                    "time_period": data.time_period,
                }
            ),
            data.priority * 3,
            fact_id,
            user,
        ),
    ).fetchone()


def suppress_fact(conn, user, fact_id):
    return conn.execute(
        """UPDATE agent.memories SET suppressed=true,content='已删除',evidence='[]',attributes='{}',
        updated_at=now() WHERE id=%s AND user_id=%s AND category<>'legacy' RETURNING id""",
        (fact_id, user),
    ).fetchone()


def ensure_template(conn, topic, title, goal, tasks):
    conn.execute(
        """INSERT INTO agent.list_templates(topic,title,goal,tasks) VALUES (%s,%s,%s,%s)
        ON CONFLICT(topic) DO NOTHING""",
        (topic, title, goal, Jsonb(tasks)),
    )
    return conn.execute("SELECT * FROM agent.list_templates WHERE topic=%s", (topic,)).fetchone()


def replace_contributions(conn, user, rows):
    conn.execute("DELETE FROM agent.template_contributions WHERE user_id=%s", (user,))
    for row in rows:
        conn.execute(
            """INSERT INTO agent.template_contributions
            (user_id,template_id,source_list_id,completed,consent_version,structure)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(user_id,template_id) DO NOTHING""",
            (
                user,
                row["template_id"],
                row["source_list_id"],
                row["completed"],
                row["version"],
                Jsonb(row["structure"]),
            ),
        )


def contributions(conn):
    return conn.execute("SELECT * FROM agent.template_contributions").fetchall()


def feedback_rows(conn):
    return conn.execute("SELECT * FROM agent.recommendation_feedback").fetchall()


def adoption_rows(conn, user=None):
    return conn.execute(
        "SELECT * FROM agent.template_adoptions WHERE (%s::uuid IS NULL OR user_id=%s)",
        (user, user),
    ).fetchall()


def save_feedback(conn, user, template, decision):
    conn.execute(
        """INSERT INTO agent.recommendation_feedback(user_id,template_id,decision)
        VALUES (%s,%s,%s) ON CONFLICT(user_id,template_id) DO UPDATE
        SET decision=excluded.decision,updated_at=now()""",
        (user, template, decision),
    )


def lock_adoption(conn, user):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"adopt:{user}",))


def save_adoption(conn, user, template, request_id, fingerprint, result):
    conn.execute(
        """INSERT INTO agent.template_adoptions
        (user_id,template_id,request_id,payload_hash,result) VALUES (%s,%s,%s,%s,%s)""",
        (user, template, request_id, fingerprint, Jsonb(result)),
    )


def source_messages(conn, user):
    return conn.execute(
        """SELECT id,content,created_at FROM agent.messages WHERE user_id=%s AND role='user'
        AND created_at >= now()-interval '30 days' ORDER BY sequence DESC LIMIT 500""",
        (user,),
    ).fetchall()


def refresh_matches(conn, user, kind, fingerprint):
    row = conn.execute(
        "SELECT fingerprint FROM agent.personalization_refresh WHERE user_id=%s AND kind=%s",
        (user, kind),
    ).fetchone()
    return row is not None and row["fingerprint"] == fingerprint


def save_refresh(conn, user, kind, fingerprint):
    conn.execute(
        """INSERT INTO agent.personalization_refresh(user_id,kind,fingerprint) VALUES (%s,%s,%s)
        ON CONFLICT(user_id,kind) DO UPDATE SET
        fingerprint=excluded.fingerprint,updated_at=now()""",
        (user, kind, fingerprint),
    )
