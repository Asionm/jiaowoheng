import uuid

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.bootstrap_services import configure_services
from app.core.config import settings
from app.core.errors import ErrorResponse
from app.modules.about.presentation.router import router as about_router
from app.modules.agent.presentation.personalization_router import router as personalization_router
from app.modules.agent.presentation.router import router as agent_router
from app.modules.bridge.presentation.desktop import router as bridge_desktop_router
from app.modules.bridge.presentation.router import router as bridge_router
from app.modules.health.presentation.router import router as health_router
from app.modules.identity.presentation.router import router as identity_router
from app.modules.integrations.presentation.life_capture_router import router as life_capture_router
from app.modules.integrations.presentation.router import router as integrations_router
from app.modules.journal.presentation.router import router as journal_router
from app.modules.planning.presentation.router import router as planning_router


def create_app() -> FastAPI:
    configure_services()
    if settings.app_env != "development" and not settings.cookie_secure:
        raise RuntimeError("Non-development environments require COOKIE_SECURE=true and HTTPS")
    app = FastAPI(
        title="交我衡 API",
        version="0.1.0",
        responses={code: {"model": ErrorResponse} for code in [401, 403, 404, 409, 422, 500, 503]},
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        request.state.request_id = str(uuid.uuid4())
        if request.url.path.startswith("/api/") and request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            origin = request.headers.get("origin")
            if (origin and origin not in settings.allowed_origins) or (
                request.headers.get("sec-fetch-site") == "cross-site"
            ):
                return JSONResponse(
                    status_code=403,
                    headers={"X-Request-ID": request.state.request_id, "Cache-Control": "no-store"},
                    content={
                        "error": {
                            "code": "INVALID_ORIGIN",
                            "message": "请求来源不受信任",
                            "request_id": request.state.request_id,
                            "details": None,
                        }
                    },
                )
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def error(request, status, code, message, details=None):
        return JSONResponse(
            status_code=status,
            headers={
                "X-Request-ID": getattr(request.state, "request_id", "unknown"),
                "Cache-Control": "no-store",
            },
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "details": details,
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(request, exc.status_code, f"HTTP_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Do not echo submitted health data or credentials in error details.
        details = [{"loc": list(e["loc"]), "type": e["type"]} for e in exc.errors()]
        return error(request, 422, "VALIDATION_ERROR", "请求参数不符合接口契约", details)

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        return error(request, 500, "INTERNAL_ERROR", "服务内部错误")

    @app.get("/health/live", operation_id="liveness")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", operation_id="readiness")
    def ready() -> dict[str, str]:
        try:
            with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
                conn.execute("SELECT 1 FROM platform.schema_migrations LIMIT 1")
        except psycopg.Error as exc:
            raise HTTPException(503, "Database is not ready") from exc
        return {"status": "ready"}

    app.include_router(planning_router, prefix="/api/v1")
    app.include_router(about_router, prefix="/api/v1")
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(identity_router, prefix="/api/v1")
    app.include_router(journal_router, prefix="/api/v1")
    app.include_router(agent_router, prefix="/api/v1")
    app.include_router(personalization_router, prefix="/api/v1")
    app.include_router(integrations_router, prefix="/api/v1")
    app.include_router(life_capture_router, prefix="/api/v1")
    app.include_router(bridge_router, prefix="/api/v1")
    app.include_router(bridge_desktop_router, prefix="/api/v1")
    return app


app = create_app()
