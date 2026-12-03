#!/bin/sh
# Run with sh stop.sh on Linux/macOS, WSL, or Windows Git Bash.
set -eu

usage() {
    cat <<'EOF'
Usage: sh stop.sh [--help]

Stop all project services, including Flutter Web.
Containers, database volumes, and uploaded files are preserved.
Run sh restart.sh to rebuild and start the same services again.
EOF
}

fail() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

for arg in "$@"; do
    case "$arg" in
        -h|--help) usage; exit 0 ;;
        *) usage >&2; fail "Unknown option: $arg" ;;
    esac
done

project_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cd "$project_dir"

command -v docker >/dev/null 2>&1 || fail 'Docker is not installed or is not on PATH.'
docker compose version >/dev/null 2>&1 || fail 'Docker Compose v2.20+ is required.'
docker info >/dev/null 2>&1 || fail 'Docker is not running. Start Docker Engine / Docker Desktop first.'
[ -f .env ] || fail '.env is missing. Restore your project configuration first.'

compose() {
    docker compose --project-directory "$project_dir" --env-file "$project_dir/.env" \
        -f "$project_dir/compose.yaml" "$@"
}
compose config --quiet
compose stop
compose ps -a
printf 'Services stopped. Containers and data volumes are preserved.\n'
printf 'Start again: sh restart.sh\n'
