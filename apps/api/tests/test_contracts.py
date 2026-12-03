from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app


def test_liveness_and_validation_envelope():
    with TestClient(app) as client:
        response = client.get("/health/live")
        assert response.json() == {"status": "ok"}
        assert response.headers["x-request-id"]
        # Validation happens before business execution; avoid connecting DB in this unit test.
        from app.core.auth import current_user_id
        from app.core.db import connection

        app.dependency_overrides[connection] = lambda: None
        app.dependency_overrides[current_user_id] = lambda: UUID(
            "00000000-0000-4000-8000-000000000001"
        )
        try:
            response = client.post("/api/v1/planning/tasks", json={"title": "   "})
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "VALIDATION_ERROR"
            assert "   " not in str(response.json())
        finally:
            app.dependency_overrides.clear()
