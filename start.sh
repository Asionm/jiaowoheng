#!/bin/sh
# Run with sh start.sh on Linux/macOS, WSL, or Windows Git Bash.
set -eu

usage() {
    cat <<'EOF'
Usage: sh start.sh [--api-only | --web | --build-web | --prebuilt] [--restart] [--help]

  (no options)  Build Web in Docker with China mirrors, then start all services.
  --web         Same as the default.
  --build-web   Same as the default; builds Web, never Android APK.
  --prebuilt    Serve uploaded apps/client/build/web without building Web.
  --api-only    Start only PostgreSQL, migrations, API, and worker.
  --restart     Recreate services and apply code / .env changes.
  --help        Show this help.

Requires Docker Engine and Compose v2.20+ only.
Copies .env.example to .env only if .env does not exist.
Existing configuration and database volumes are preserved.
EOF
}

fail() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

serve_web=true
build_web=true
restart=false
for arg in "$@"; do
    case "$arg" in
        --web) serve_web=true; build_web=true ;;
        --build-web) serve_web=true; build_web=true ;;
        --prebuilt) serve_web=true; build_web=false ;;
        --api-only) serve_web=false; build_web=false ;;
        --restart) restart=true ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; fail "Unknown option: $arg" ;;
    esac
done

project_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cd "$project_dir"

command -v docker >/dev/null 2>&1 || fail 'Docker is not installed or is not on PATH.'
docker compose version >/dev/null 2>&1 || fail 'Docker Compose v2.20+ is required.'
docker info >/dev/null 2>&1 || fail 'Docker is not running. Start Docker Engine / Docker Desktop first.'

if [ ! -e .env ]; then
    [ -f .env.example ] || fail '.env.example is missing.'
    (umask 077; cp .env.example .env)
    printf 'Created .env from .env.example (local development defaults).\n'
fi

# Let Compose parse .env; never execute it as shell code or print secrets.
compose() {
    docker compose --project-directory "$project_dir" --env-file "$project_dir/.env" \
        -f "$project_dir/compose.yaml" "$@"
}
compose config --quiet

if [ "$build_web" = true ]; then
    printf 'Building Flutter Web in Docker using configured mirrors (no Android APK)...\n'
    compose --profile web-build run --rm --build web-builder
fi

if [ "$serve_web" = true ] && [ ! -f apps/client/build/web/index.html ]; then
    fail 'apps/client/build/web/index.html is missing. Run sh start.sh to build it, or upload a local Flutter Web build before using --prebuilt.'
fi

if [ "$serve_web" = true ]; then
    # Nginx mounts downloads inside a read-only Web mount; create the mount point first.
    mkdir -p apps/client/build/web/downloads downloads
fi

printf 'Building images and waiting for services (up to 180s after startup)...\n'
set --
if [ "$restart" = true ]; then
    set -- --force-recreate
fi
if [ "$serve_web" = true ]; then
    if ! compose up -d --build --wait --wait-timeout 180 "$@"; then
        compose ps -a >&2 || true
        fail 'Startup failed. Inspect docker compose logs --tail=100 api migrate worker db mobile-web.'
    fi
else
    # Explicit services keep API-only development independent of Flutter builds.
    if ! compose up -d --build --wait --wait-timeout 180 "$@" db migrate api worker; then
        compose ps -a >&2 || true
        fail 'Startup failed. Inspect docker compose logs --tail=100 api migrate worker db.'
    fi
fi

compose ps -a
api_address=$(compose port api 8000)
printf '\nAPI docs: http://%s/docs\n' "$api_address"
if [ "$serve_web" = true ]; then
    web_address=$(compose port mobile-web 80)
    web_port=${web_address##*:}
    printf 'Flutter Web: http://localhost:%s\n' "$web_port"
    printf 'Public access: http://<server-ip-or-domain>:%s (PUBLIC_ORIGIN in .env must match).\n' "$web_port"
    printf 'Android APK upload path: downloads/jiawoheng.apk (kept outside Git).\n'
fi
printf 'Stop services: sh stop.sh (keeps containers and data volumes).\n'
printf 'Restart services: sh restart.sh (rebuilds and applies .env changes).\n'
