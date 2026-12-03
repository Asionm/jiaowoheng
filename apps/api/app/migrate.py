"""Append-only PostgreSQL SQL migrations with checksums and a session advisory lock."""

import hashlib
import os
import re
import sys
from pathlib import Path

import psycopg

DEFAULT_FOLDER = next(
    (
        p / "database/migrations"
        for p in Path(__file__).resolve().parents
        if (p / "database/migrations").is_dir()
    ),
    Path("database/migrations"),
)
MIGRATIONS = Path(os.getenv("MIGRATIONS_DIR", str(DEFAULT_FOLDER)))
LOCK_ID = 745092013


def migrate(dsn: str, action: str = "up", folder: Path = MIGRATIONS) -> None:
    if action not in {"up", "status"}:
        raise ValueError("Expected up or status")
    files = sorted(folder.glob("*.sql"))
    if not files or any(not re.fullmatch(r"[0-9]{14}__[a-z0-9_]+\.sql", f.name) for f in files):
        raise ValueError("Migration filenames must be YYYYMMDDHHMMSS__module_description.sql")
    if len({f.name[:14] for f in files}) != len(files):
        raise ValueError("Duplicate migration timestamps; rename the unmerged migration")
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            conn.execute("CREATE SCHEMA IF NOT EXISTS platform")
            conn.execute("""CREATE TABLE IF NOT EXISTS platform.schema_migrations (
                name text PRIMARY KEY, checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now())""")
            applied = dict(conn.execute("SELECT name, checksum FROM platform.schema_migrations"))
            names = {f.name for f in files}
            if applied.keys() - names:
                raise RuntimeError("Applied migration is missing from checkout; update your branch")
            # Validate ALL applied files before applying any pending file.
            for file in files:
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                if file.name in applied and applied[file.name] != digest:
                    raise RuntimeError(f"Applied migration was edited: {file.name}")
            for file in files:
                if file.name in applied:
                    print(f"applied {file.name}")
                    continue
                print(f"pending {file.name}")
                if action == "up":
                    with conn.transaction():
                        conn.execute(file.read_text(encoding="utf-8"))
                        conn.execute(
                            "INSERT INTO platform.schema_migrations(name, checksum) "
                            "VALUES (%s, %s)",
                            (file.name, hashlib.sha256(file.read_bytes()).hexdigest()),
                        )
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))


if __name__ == "__main__":
    from app.core.config import settings

    migrate(settings.database_url, sys.argv[1] if len(sys.argv) > 1 else "up")
