import hmac
import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from psycopg import Connection
from psycopg.errors import UniqueViolation

from app.core.config import settings
from app.modules.identity.domain.models import Preferences, Profile, RegisterInput
from app.modules.identity.infrastructure import repository as repo
from app.modules.identity.infrastructure.security import (
    DUMMY_HASH,
    digest,
    hash_password,
    verify_password,
)


def profile(conn: Connection, user: UUID) -> Profile:
    row = repo.get_profile(conn, user)
    if not row:
        raise HTTPException(401, "请重新登录")
    # Ignore historical prototype preferences; API writes only the current validated schema.
    row["preferences"] = {
        k: v for k, v in row["preferences"].items() if k in Preferences.model_fields
    }
    return Profile.model_validate(row)


def change_preferences(conn: Connection, user: UUID, changes: dict) -> Profile:
    me = profile(conn, user)
    updated = Preferences.model_validate({**me.preferences.model_dump(), **changes})
    repo.update_preferences(conn, user, updated.model_dump())
    return profile(conn, user)


def change_profile(conn: Connection, user: UUID, name: str, timezone: str) -> Profile:
    repo.update_profile(conn, user, name, timezone)
    return profile(conn, user)


def register(conn: Connection, data: RegisterInput) -> tuple:
    encoded = hash_password(data.password)
    try:
        # Savepoint also rolls back the new user when a concurrent signup wins
        # the unique username; never leave an orphan profile on conflicts.
        with conn.transaction():
            user = repo.create_account(
                conn, data.username, encoded, data.display_name or data.username
            )
            return start_session(conn, user)
    except UniqueViolation as exc:
        if exc.diag.constraint_name != "credentials_username_key":
            raise
        raise HTTPException(409, "该账号已被注册，请换一个账号或直接登录") from exc


def start_session(conn: Connection, user: UUID) -> tuple:
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    repo.create_session(conn, digest(token), digest(csrf), user, settings.session_hours)
    return profile(conn, user), token, csrf


def login(conn: Connection, username: str, password: str) -> tuple | None:
    record = repo.credential(conn, username)
    correct = verify_password(password, record["password_hash"] if record else DUMMY_HASH)
    if record and record["locked_until"] and record["locked_until"] > datetime.now(UTC):
        return None
    if not record or not correct:
        if record:
            repo.record_login(conn, record["user_id"], False)
        return None
    repo.record_login(conn, record["user_id"], True)
    return start_session(conn, record["user_id"])


def authenticate_session(
    conn: Connection, token: str | None, csrf: str | None, write: bool
) -> UUID:
    session = repo.find_session(conn, digest(token)) if token else None
    if not session:
        raise HTTPException(401, "登录已过期，请重新登录")
    if write and (not csrf or not hmac.compare_digest(digest(csrf), session["csrf_hash"])):
        raise HTTPException(403, "安全校验失败，请刷新页面后重试")
    return session["user_id"]
