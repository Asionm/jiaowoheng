import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

if len(sys.argv) != 3 or any(not re.fullmatch(r"[a-z][a-z0-9_]*", v) for v in sys.argv[1:]):
    raise SystemExit("Usage: python scripts/new_migration.py planning add_task_priority")
folder = Path(__file__).resolve().parents[1] / "database/migrations"
stamp = datetime.now(UTC)
while list(folder.glob(stamp.strftime("%Y%m%d%H%M%S") + "__*.sql")):
    stamp += timedelta(seconds=1)
target = folder / f"{stamp:%Y%m%d%H%M%S}__{sys.argv[1]}_{sys.argv[2]}.sql"
with target.open("x", encoding="utf-8", newline="\n") as file:
    file.write(f"-- {sys.argv[1]}: {sys.argv[2]}; append-only migration\n")
print(target)
