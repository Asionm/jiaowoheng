from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.config import settings
from app.core.db import connection
from app.modules.identity.application.consents import change_consent, consent_states
from app.modules.identity.application.service import login, profile, register
from app.modules.identity.domain.consents import ConsentChange, ConsentState
from app.modules.identity.domain.models import (
    LoginInput,
    LoginResult,
    Preferences,
    Profile,
    ProfileUpdate,
    RegisterInput,
    Success,
)
from app.modules.identity.infrastructure import repository as repo
from app.modules.identity.infrastructure.security import digest

router = APIRouter(tags=["identity"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]


@router.get("/me/consents", response_model=list[ConsentState], operation_id="getConsents")
def get_consents(conn: DB, user: User):
    return consent_states(conn, user)


@router.patch(
    "/me/consents/{scope}", response_model=list[ConsentState], operation_id="changeConsent"
)
def patch_consent(scope: str, data: ConsentChange, conn: DB, user: User):
    return change_consent(conn, user, scope, data)


def session_response(request: Request, response: Response, conn: Connection, result: tuple):
    user, token, csrf = result
    if previous := request.cookies.get("jwh_session"):
        repo.delete_session(conn, digest(previous))
    for name, value, http_only in [("jwh_session", token, True), ("jwh_csrf", csrf, False)]:
        response.set_cookie(
            name,
            value,
            httponly=http_only,
            secure=settings.cookie_secure,
            samesite="lax",
            max_age=settings.session_hours * 3600,
            path="/",
        )
    return LoginResult(user=user)


@router.post("/accounts", response_model=LoginResult, status_code=201, operation_id="register")
def sign_up(data: RegisterInput, request: Request, response: Response, conn: DB):
    return session_response(request, response, conn, register(conn, data))


@router.post("/session", response_model=LoginResult, operation_id="login")
def sign_in(data: LoginInput, request: Request, response: Response, conn: DB):
    result = login(conn, data.username, data.password)
    if result is None:
        # Return normally so failed-attempt counters commit with the request transaction.
        return JSONResponse(
            status_code=401,
            content={
                "error": {
                    "code": "INVALID_CREDENTIALS",
                    "message": "账号或密码错误，连续失败后请稍后再试",
                    "details": None,
                    "request_id": request.state.request_id,
                }
            },
        )
    return session_response(request, response, conn, result)


@router.delete("/session", response_model=Success, operation_id="logout")
def sign_out(request: Request, response: Response, conn: DB, user: User):
    repo.delete_session(conn, digest(request.cookies["jwh_session"]))
    response.delete_cookie("jwh_session", path="/")
    response.delete_cookie("jwh_csrf", path="/")
    return Success()


@router.get("/me", response_model=Profile, operation_id="getMe")
def me(conn: DB, user: User):
    return profile(conn, user)


@router.patch("/me", response_model=Profile, operation_id="updateMe")
def update_me(data: ProfileUpdate, conn: DB, user: User):
    repo.update_profile(conn, user, data.display_name, data.timezone)
    return profile(conn, user)


@router.put("/me/preferences", response_model=Profile, operation_id="updatePreferences")
def update_preferences(data: Preferences, conn: DB, user: User):
    repo.update_preferences(conn, user, data.model_dump())
    return profile(conn, user)
