from datetime import UTC, datetime

from app.core.events import LifeEventInput
from app.modules.health.infrastructure import devices as repo
from app.modules.journal import public as journal


def import_device_record(conn, user, record):
    row = repo.import_record(conn, user, record)
    if row:
        journal.append_event(
            conn,
            LifeEventInput(
                user_id=user,
                source_module="health",
                source_entity_id=row["id"],
                event_type="health.device.recorded.v1",
                occurred_at=datetime.now(UTC),
                status="recorded",
                title=f"OPPO 模拟设备记录 · {row['day']}",
            ),
        )
    return row


def clear_device_records(conn, user):
    ids = repo.clear_records(conn, user)
    journal.remove_source_events(conn, user, "health", ids)


def device_records(conn, user):
    return repo.list_records(conn, user)
