#!/usr/bin/env bash
# BRAIN NEXUS — root development commands (LOCAL SANDBOX ONLY; no paid APIs, no live publishing).
#
#   ./dev.sh help
#   ./dev.sh setup                     install backend (.venv via uv) and frontend (node_modules) from lockfiles
#   ./dev.sh infra up|stop|status|config   local Postgres/Temporal/Garage via docker compose (never deletes volumes)
#   ./dev.sh sandbox --yes             start backend :8000 + frontend :3100 (RESETS + reseeds the synthetic bn_proto_test DB)
#   ./dev.sh backend | frontend        start one app (needs the BN_SANDBOX_* values from a running sandbox session)
#   ./dev.sh watchdog                  T22 watchdog is not implemented yet
#   ./dev.sh test [backend|contracts|frontend|integration|all]
#   ./dev.sh health                    check infra, backend, frontend, Temporal UI
#   ./dev.sh stop                      stop only the processes this script started (PID files in .run/)
#
# Secrets are generated in memory or read from the git-ignored infra/compose/.env. Nothing secret is written here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$ROOT/apps/backend"
FRONTEND="$ROOT/apps/frontend"
RUN_DIR="$ROOT/.run"
COMPOSE_FILE="$ROOT/infra/compose/compose.dev.yml"
LEGACY_ENV="D:/BRAIN NEXUS/infra/compose/.env"
# Pinned to the same digest as infra/compose/compose.dev.yml (postgres service).
PG_IMAGE="pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
CI_PG_NAME="bn-ci-pg-$$"
CI_PG_PORT="${BN_CI_PG_PORT:-55432}"

export NEXT_TELEMETRY_DISABLED=1

say() { printf '\033[1;36m[bn]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[bn]\033[0m %s\n' "$*" >&2; exit 1; }

py() {
  if [ -x "$BACKEND/.venv/Scripts/python.exe" ]; then echo "$BACKEND/.venv/Scripts/python.exe"
  elif [ -x "$BACKEND/.venv/bin/python" ]; then echo "$BACKEND/.venv/bin/python"
  else die "backend .venv missing: run ./dev.sh setup"; fi
}

compose_env() {
  local f="${BN_COMPOSE_ENV_FILE:-$ROOT/infra/compose/.env}"
  if [ ! -f "$f" ] && [ -f "$LEGACY_ENV" ]; then f="$LEGACY_ENV"; fi
  [ -f "$f" ] || die "compose .env not found. Copy infra/compose/.env.example to infra/compose/.env and set local-only values."
  echo "$f"
}

cmd_setup() {
  say "backend: uv sync --frozen"
  (cd "$BACKEND" && { uv sync --frozen --offline 2>/dev/null || uv sync --frozen --system-certs; })
  say "frontend: npm ci"
  (cd "$FRONTEND" && NODE_OPTIONS="${NODE_OPTIONS:---use-system-ca}" npm ci --prefer-offline --no-audit --no-fund)
}

cmd_infra() {
  local env; env="$(compose_env)"
  case "${1:-status}" in
    up) docker compose -f "$COMPOSE_FILE" --env-file "$env" up -d --wait ;;
    stop) docker compose -f "$COMPOSE_FILE" --env-file "$env" stop ;;   # keeps containers and volumes
    status) docker compose -f "$COMPOSE_FILE" --env-file "$env" ps ;;
    config) docker compose -f "$COMPOSE_FILE" --env-file "$env" config --quiet && say "compose config valid" ;;
    *) die "usage: ./dev.sh infra up|stop|status|config" ;;
  esac
}

start_bg() { # name dir cmd...
  local name="$1" dir="$2"; shift 2
  mkdir -p "$RUN_DIR"
  (cd "$dir" && nohup "$@" >"$RUN_DIR/$name.log" 2>&1 & echo $! >"$RUN_DIR/$name.pid")
  say "$name started (PID $(cat "$RUN_DIR/$name.pid")), log: .run/$name.log"
}

cmd_sandbox() {
  [ "${1:-}" = "--yes" ] || die "sandbox RESETS the synthetic database bn_proto_test (drop + migrate + reseed). Re-run with: ./dev.sh sandbox --yes"
  mkdir -p "$RUN_DIR"
  say "starting backend :8000 + frontend :3100 (Ctrl+C stops both)"
  BN_FRONTEND_DIR="$FRONTEND" BN_SANDBOX_LOG_DIR="$RUN_DIR" BN_SANDBOX_PID_DIR="$RUN_DIR" BN_COMPOSE_ENV_FILE="$(compose_env)" \
    bash "$BACKEND/scripts/run_local_sandbox.sh"
}

cmd_backend() {
  : "${BN_SANDBOX_TOKEN:?set BN_SANDBOX_TOKEN (>=24 chars) or use ./dev.sh sandbox --yes}"
  : "${BN_SANDBOX_APP_PASSWORD:?set BN_SANDBOX_APP_PASSWORD (the bn_proto_app password from bootstrap)}"
  : "${BN_SANDBOX_AUDIT_KEY:?set BN_SANDBOX_AUDIT_KEY (64 hex chars)}"
  local p; p="$(py)"
  local tokens; tokens="$("$p" -c 'import json,sys; print(json.dumps({sys.argv[1]: {"actor_id":"sandbox-operator","roles":["publisher","sandbox_approver"],"tenant_id":"tenant-synthetic-1","brand_id":"brand-synthetic-a","property_id":None}}))' "$BN_SANDBOX_TOKEN")"
  BN_ENV=dev BN_PROTO_APP_PASSWORD="$BN_SANDBOX_APP_PASSWORD" BN_PROTO_AUDIT_HMAC_KEY="$BN_SANDBOX_AUDIT_KEY" \
    BN_PROTO_DEV_TOKENS="$tokens" BN_COMPOSE_ENV_FILE="$(compose_env)" PYTHONPATH="$BACKEND/src" \
    start_bg backend "$BACKEND" "$p" -m uvicorn brain_nexus.app:create_app --factory --host 127.0.0.1 --port 8000
}

cmd_frontend() {
  : "${BN_SANDBOX_TOKEN:?set BN_SANDBOX_TOKEN (the backend dev token) or use ./dev.sh sandbox --yes}"
  [ -f "$FRONTEND/.next/BUILD_ID" ] || (cd "$FRONTEND" && npx next build)
  BN_API_MODE="${BN_API_MODE:-connected-sandbox}" BN_SANDBOX_API_BASE="${BN_SANDBOX_API_BASE:-http://127.0.0.1:8000}" \
    BN_SANDBOX_API_TOKEN="$BN_SANDBOX_TOKEN" \
    start_bg frontend "$FRONTEND" node node_modules/next/dist/bin/next start -H 127.0.0.1 -p "${BN_FRONTEND_PORT:-3100}"
}

ci_pg_start() {
  local pw; pw="$("$(py)" -c 'import secrets; print(secrets.token_urlsafe(24))')"
  CI_ENV_FILE="$(mktemp)"
  printf 'POSTGRES_USER=bn_ci_admin\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=bn_ci_admin\nPOSTGRES_PORT=%s\n' "$pw" "$CI_PG_PORT" >"$CI_ENV_FILE"
  docker run -d --rm --name "$CI_PG_NAME" -p "127.0.0.1:$CI_PG_PORT:5432" --env-file "$CI_ENV_FILE" "$PG_IMAGE" >/dev/null
  for _ in $(seq 1 60); do docker exec "$CI_PG_NAME" pg_isready -U bn_ci_admin >/dev/null 2>&1 && return 0; sleep 1; done
  die "throwaway Postgres did not become ready"
}
ci_pg_stop() { docker rm -f "$CI_PG_NAME" >/dev/null 2>&1 || true; rm -f "${CI_ENV_FILE:-}"; }

test_backend() {
  # The suite drops/recreates bn_proto_test and resets the bn_proto_app password. It therefore ALWAYS runs
  # against a throwaway Postgres container, never against the dev stack that the running sandbox uses.
  say "backend tests (throwaway Postgres :$CI_PG_PORT; Temporal :7233 for workflow tests)"
  ci_pg_start; trap ci_pg_stop EXIT
  (cd "$BACKEND" && BN_COMPOSE_ENV_FILE="$CI_ENV_FILE" "$(py)" -m pytest -q -p no:cacheprovider)
}
test_contracts() {
  say "contract consistency (OpenAPI + JSON Schemas + generated TS types)"
  (cd "$BACKEND" && "$(py)" -I scripts/export_openapi.py --check && "$(py)" -I scripts/export_schemas.py --check)
  (cd "$FRONTEND" && node scripts/gen_api.mjs --check)
}
test_frontend() {
  say "frontend typecheck, lint, build, offline Playwright (port ${BN_E2E_PORT:-3102})"
  (cd "$FRONTEND" && npx tsc --noEmit && npx eslint . && BN_NEXT_DIST_DIR="${BN_NEXT_DIST_DIR:-.next-test}" npx next build \
    && BN_NEXT_DIST_DIR="${BN_NEXT_DIST_DIR:-.next-test}" BN_E2E_PORT="${BN_E2E_PORT:-3102}" npx playwright test)
}
test_integration() {
  say "connected integration tests against ${BN_E2E_BASE_URL:-http://127.0.0.1:3100} (creates synthetic content requests)"
  (cd "$FRONTEND" && npx playwright test -c playwright.integration.config.ts)
}
cmd_test() {
  case "${1:-all}" in
    backend) test_backend ;; contracts) test_contracts ;; frontend) test_frontend ;; integration) test_integration ;;
    all) test_contracts && test_backend && test_frontend ;;
    *) die "usage: ./dev.sh test [backend|contracts|frontend|integration|all]" ;;
  esac
}

check() { # label url
  local code; code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$2" || true)"
  if [ "$code" = "200" ]; then printf '  %-28s \033[32mOK\033[0m (%s)\n' "$1" "$2"; else printf '  %-28s \033[31mDOWN\033[0m (%s, HTTP %s)\n' "$1" "$2" "${code:-none}"; fi
}
cmd_health() {
  say "infrastructure containers"
  docker ps --filter "name=brain-nexus-dev" --format '  {{.Names}}  {{.Status}}' || true
  say "services"
  check "Backend /healthz" "http://127.0.0.1:8000/healthz"
  check "Backend system health" "http://127.0.0.1:8000/sandbox/v1/system/health"
  check "Frontend" "http://127.0.0.1:3100/"
  check "Frontend BFF -> backend" "http://127.0.0.1:3100/api/sandbox/system/health"
  check "Temporal UI" "http://127.0.0.1:8233/"
  check "Watchdog (T22, not built)" "http://127.0.0.1:8090/"
  curl -s --max-time 5 http://127.0.0.1:8000/sandbox/v1/system/health 2>/dev/null | sed 's/^/  /' || true
  echo
}

cmd_stop() {
  shopt -s nullglob
  local any=0
  for f in "$RUN_DIR"/*.pid; do
    any=1; local pid; pid="$(cat "$f")"
    if kill "$pid" 2>/dev/null; then say "stopped $(basename "$f" .pid) (PID $pid)"; else say "$(basename "$f" .pid) (PID $pid) was not running"; fi
    rm -f "$f"
  done
  [ "$any" = 1 ] || say "nothing to stop (no PID files in .run/). Infra keeps running; use ./dev.sh infra stop."
}

case "${1:-help}" in
  setup) cmd_setup ;;
  infra) shift; cmd_infra "$@" ;;
  sandbox) shift; cmd_sandbox "$@" ;;
  backend) cmd_backend ;;
  frontend) cmd_frontend ;;
  watchdog) say "Watchdog (T22) is not implemented yet: proto/watchdog has no watchdog code. Nothing to start." ;;
  test) shift; cmd_test "$@" ;;
  health) cmd_health ;;
  stop) cmd_stop ;;
  help|-h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) die "unknown command: $1 (see ./dev.sh help)" ;;
esac
