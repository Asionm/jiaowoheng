"""Scheduled model reports; no request or model client is duplicated."""

import logging
import signal
import tempfile
import threading
from pathlib import Path

from psycopg import connect
from psycopg.rows import dict_row

from app.bootstrap_services import configure_services
from app.core.config import settings
from app.modules.agent.public import (
    scheduled_inquiries,
    scheduled_personalization,
    scheduled_reflections,
)
from app.modules.identity.public import service_user_ids


def tick(stop=None):
    configure_services()
    with connect(settings.database_url, row_factory=dict_row) as conn:
        users = service_user_ids(conn)
    for user in users:
        if stop is not None and stop.is_set():
            return
        Path(tempfile.gettempdir(), "jwh-worker-heartbeat").touch()
        try:
            with connect(settings.database_url, row_factory=dict_row) as conn:
                scheduled_personalization(conn, user)
                scheduled_reflections(conn, user)
                scheduled_inquiries(conn, user)
        except Exception:
            logging.warning("scheduled reflection failed; retry next tick", exc_info=True)


def main():
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        Path(tempfile.gettempdir(), "jwh-worker-heartbeat").touch()
        tick(stop)
        stop.wait(60)


if __name__ == "__main__":
    main()
