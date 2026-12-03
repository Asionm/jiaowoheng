from fastapi import HTTPException
from psycopg.types.json import Jsonb

MESSAGE_COLUMNS = (
    "id,role,content,attachment_id,created_at,sequence,parent_message_id,"
    "request_id,revision_of,context_refs"
)


def list_messages(conn, user, limit=20, before=None):
    """按 sequence 游标分页返回升序消息；before 为更早一页的游标（不传则取最新一页）。"""
    rows = conn.execute(
        f"""SELECT {MESSAGE_COLUMNS} FROM agent.messages
        WHERE user_id=%s AND (%s::bigint IS NULL OR sequence < %s)
        ORDER BY sequence DESC LIMIT %s""",
        (user, before, before, limit),
    ).fetchall()
    return sorted(rows, key=lambda row: row["sequence"])


def upsert_memories(conn, user, contents, source_message_id=None, source_scope=None):
    """写入长期记忆；同内容重复出现视为再次确认，刷新 updated_at（强化）。"""
    saved = []
    for content in contents:
        if not isinstance(content, str) or not content.strip():
            continue
        text = " ".join(content.split())[:400]
        row = conn.execute(
            """INSERT INTO agent.memories(user_id,content,dedup_key,source_message_id,
            source_scope,category,feature_key,evidence)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (user_id, dedup_key)
            DO UPDATE SET updated_at = now(), source_message_id = EXCLUDED.source_message_id,
            source_scope=COALESCE(excluded.source_scope,agent.memories.source_scope),
            category=CASE WHEN excluded.source_scope IS NULL THEN agent.memories.category
                ELSE excluded.category END,
            feature_key=COALESCE(excluded.feature_key,agent.memories.feature_key),
            evidence=excluded.evidence
            WHERE NOT agent.memories.suppressed
            RETURNING id,content,created_at,updated_at""",
            (
                user,
                text,
                text.casefold(),
                source_message_id,
                source_scope,
                "observation" if source_scope else "legacy",
                "model_memory" if source_scope else None,
                Jsonb([{"source_id": str(source_message_id), "scope": source_scope, "text": text}]),
            ),
        ).fetchone()
        if row is not None:
            saved.append(row)
    return saved


def list_memories(conn, user, limit=8):
    """最近被强化或新学的长期记忆，最多 limit 条。"""
    return conn.execute(
        """SELECT id,content,created_at,updated_at,source_scope FROM agent.memories
        WHERE user_id=%s AND category='legacy' AND NOT suppressed
        ORDER BY updated_at DESC LIMIT %s""",
        (user, limit),
    ).fetchall()


_IMAGE_PLACEHOLDER = "（发送了一张图片）"


def _request_content(data) -> str:
    """用户消息落库文本：纯图片消息用占位文本，保持幂等比较一致。"""
    return data.content.strip() or _IMAGE_PLACEHOLDER


def insert_request(conn, user, data):
    content_text = _request_content(data)
    revision = data.revises_message_id
    if revision:
        original = get_message(conn, user, revision)
        if original is None or original["role"] != "user":
            raise HTTPException(404, "原消息不存在")
    row = conn.execute(
        f"""INSERT INTO agent.messages(user_id,role,content,request_id,revision_of,context_refs)
        VALUES (%s,'user',%s,%s,%s,%s)
        ON CONFLICT(user_id,request_id) WHERE request_id IS NOT NULL DO NOTHING
        RETURNING {MESSAGE_COLUMNS}""",
        (
            user,
            content_text,
            data.request_id,
            revision,
            Jsonb([r.model_dump(mode="json") for r in data.context_refs]),
        ),
    ).fetchone()
    if row:
        return row, True
    row = conn.execute(
        f"""SELECT {MESSAGE_COLUMNS} FROM agent.messages
        WHERE user_id=%s AND request_id=%s""",
        (user, data.request_id),
    ).fetchone()
    if (
        row["content"] != content_text
        or row["revision_of"] != revision
        or row["context_refs"] != [r.model_dump(mode="json") for r in data.context_refs]
    ):
        raise HTTPException(409, "重复请求标识对应了不同内容")
    return row, False


def set_attachment(conn, message_id, attachment_id):
    conn.execute(
        "UPDATE agent.messages SET attachment_id=%s WHERE id=%s",
        (attachment_id, message_id),
    )


def get_message(conn, user, message_id):
    return conn.execute(
        f"""SELECT {MESSAGE_COLUMNS} FROM agent.messages
        WHERE user_id=%s AND id=%s""",
        (user, message_id),
    ).fetchone()


def get_reply(conn, parent):
    return conn.execute(
        f"""SELECT {MESSAGE_COLUMNS} FROM agent.messages
        WHERE parent_message_id=%s""",
        (parent,),
    ).fetchone()


def insert_reply(conn, user, parent, content):
    return conn.execute(
        f"""INSERT INTO agent.messages(user_id,role,content,parent_message_id)
        VALUES (%s,'assistant',%s,%s) RETURNING {MESSAGE_COLUMNS}""",
        (user, content, parent),
    ).fetchone()


def delete_with_reply(conn, parent) -> bool:
    """删除一条用户消息及其助手回复（编辑重发场景）。"""
    conn.execute("DELETE FROM agent.messages WHERE parent_message_id=%s", (parent,))
    cur = conn.execute("DELETE FROM agent.messages WHERE id=%s", (parent,))
    return cur.rowcount > 0
