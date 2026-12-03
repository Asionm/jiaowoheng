import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.auth import current_user_id
from app.core.db import connection
from app.main import app
from app.migrate import MIGRATIONS, migrate
from app.modules.planning.application.service import create_task
from app.modules.planning.domain.models import TaskCreate

DSN = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")


@pytest.fixture
def users():
    ids = [uuid4(), uuid4()]
    with psycopg.connect(DSN) as conn:
        for user in ids:
            conn.execute(
                "INSERT INTO identity.users(id, display_name) VALUES (%s, 'Test')", (user,)
            )
    yield ids
    with psycopg.connect(DSN) as conn:
        for user in ids:
            conn.execute("DELETE FROM journal.life_events WHERE user_id=%s", (user,))
            conn.execute("DELETE FROM planning.tasks WHERE user_id=%s", (user,))
            conn.execute("DELETE FROM identity.users WHERE id=%s", (user,))


def test_create_list_user_isolation_and_atomic_timeline(users):
    def test_connection():
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            yield conn

    app.dependency_overrides[connection] = test_connection
    app.dependency_overrides[current_user_id] = lambda: users[0]
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/planning/tasks", json={"title": "Test task"})
            assert response.status_code == 201, response.text
            assert len(client.get("/api/v1/planning/tasks").json()) == 1
            with psycopg.connect(DSN) as conn:
                assert conn.execute(
                    "SELECT status FROM journal.life_events WHERE source_entity_id=%s",
                    (response.json()["id"],),
                ).fetchone() == ("planned",)
            app.dependency_overrides[current_user_id] = lambda: users[1]
            assert client.get("/api/v1/planning/tasks").json() == []
    finally:
        app.dependency_overrides.clear()


def test_event_failure_rolls_back_task(users, monkeypatch):
    def fail(*args):
        raise RuntimeError("Simulate timeline failure")

    monkeypatch.setattr("app.modules.planning.application.service.append_event", fail)
    with pytest.raises(RuntimeError), psycopg.connect(DSN, row_factory=dict_row) as conn:
        create_task(conn, users[0], TaskCreate(title="must roll back"))
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM planning.tasks WHERE user_id=%s", (users[0],)
            ).fetchone()[0]
            == 0
        )


def test_cross_user_reference_is_rejected(users):
    with pytest.raises(psycopg.errors.ForeignKeyViolation), psycopg.connect(DSN) as conn:
        event_id = conn.execute(
            """INSERT INTO planning.events(user_id,title,start_at,end_at)
            VALUES (%s,'Private',now(),now()+interval '1 hour') RETURNING id""",
            (users[0],),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO planning.tasks(user_id,title,linked_event_id) VALUES (%s,'Other',%s)",
            (users[1], event_id),
        )


def test_migrations_replay_and_checksum(tmp_path: Path):
    migrate(DSN)
    for path in MIGRATIONS.glob("*.sql"):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    first = sorted(tmp_path.glob("*.sql"))[0]
    first.write_text(first.read_text(encoding="utf-8") + "\n-- tampered\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="edited"):
        migrate(DSN, folder=tmp_path)


def test_failed_migration_is_transactional(tmp_path: Path):
    for path in MIGRATIONS.glob("*.sql"):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    name = "20990101000000__platform_atomic_test.sql"
    table = "migration_test_" + uuid4().hex
    (tmp_path / name).write_text(
        f"CREATE TABLE platform.{table}(id integer); SELECT 1 / 0;", encoding="utf-8"
    )
    with pytest.raises(psycopg.errors.DivisionByZero):
        migrate(DSN, folder=tmp_path)
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT to_regclass(%s)", (f"platform.{table}",)).fetchone()[0] is None
        assert (
            conn.execute(
                "SELECT count(*) FROM platform.schema_migrations WHERE name=%s", (name,)
            ).fetchone()[0]
            == 0
        )
