"""Idempotent opt-in local account bootstrap after SQL migrations."""

import os

import psycopg

from app.core.config import settings
from app.migrate import MIGRATIONS


def bootstrap():
    if settings.app_env != "development" or os.getenv("BOOTSTRAP_LOCAL_ACCOUNT", "false") != "true":
        return
    with psycopg.connect(settings.database_url) as conn:
        conn.execute((MIGRATIONS.parent / "seeds/development.sql").read_text(encoding="utf-8"))


if __name__ == "__main__":
    bootstrap()
