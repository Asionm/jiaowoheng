"""CI: existing SQL history is immutable against the PR base."""

import os
import subprocess
import sys

base = os.getenv("BASE_SHA")
if not base:
    print("No PR base; migration history comparison skipped")
    sys.exit(0)
result = subprocess.run(
    ["git", "diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", "database/migrations"],
    check=True,
    capture_output=True,
    text=True,
)
invalid = [line for line in result.stdout.splitlines() if not line.startswith("A\t")]
if invalid:
    raise SystemExit("Published migration files are immutable:\n" + "\n".join(invalid))
print("Migration history passed")
