from uuid import UUID

from fastapi import Depends, Request
from psycopg import Connection

from app.core.db import connection
from app.modules.identity.public import authenticate_session


def current_user_id(request: Request, conn: Connection = Depends(connection)) -> UUID:
    return authenticate_session(
        conn,
        request.cookies.get("jwh_session"),
        request.headers.get("X-CSRF-Token"),
        request.method not in {"GET", "HEAD", "OPTIONS"},
    )
