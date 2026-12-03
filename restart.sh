#!/bin/sh
# Reuse startup validation, builds, migrations, and readiness checks.
set -eu

for arg in "$@"; do
    case "$arg" in
        -h|--help)
            cat <<'EOF'
Usage: sh restart.sh [--api-only | --web | --build-web | --prebuilt] [--help]

Rebuild Web with configured China mirrors and recreate services, applying code and .env.
  --web         Same as the default.
  --build-web   Same as the default; never builds Android APK.
  --prebuilt    Reuse the uploaded Web bundle without building Web.
  --api-only    Recreate backend services only.

Database volumes and uploaded files are preserved.
EOF
            exit 0
            ;;
        --web|--build-web|--prebuilt|--api-only) ;;
        *) printf 'Error: Unknown option: %s\n' "$arg" >&2; exit 1 ;;
    esac
done

project_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec sh "$project_dir/start.sh" --restart "$@"
