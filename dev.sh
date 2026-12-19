#!/usr/bin/env bash
# BRAIN NEXUS — root development commands (LOCAL SANDBOX ONLY; no paid APIs, no live publishing).
#
# Everyday
#   ./dev.sh up                        infra (if needed) + migrate + watchdog :8090 + backend :8000 + frontend :3100. NEVER resets data
#   ./dev.sh stop                      stop the watchdog/backend/frontend this script started (infra keeps running)
#   ./dev.sh health                    infra containers, backend, frontend, BFF, Temporal UI
#   ./dev.sh status                    health + sandbox database status (revision, counts, audit chain)
# Pieces
#   ./dev.sh infra up|stop|status|config   Postgres/Temporal/Garage (compose project brain-nexus-dev; volumes never deleted)
#   ./dev.sh backend | frontend        start one app in the background (logs in .run/)
#   ./dev.sh build                     production build of the frontend into apps/frontend/.next
#   ./dev.sh watchdog [start|status|ack ID --actor NAME --eta ETA|reset ID --actor NAME --reason TEXT]
#                                      T22 watchdog foundation (separate process, own state in .local/watchdog;
#                                      monitoring only, mock notification sink, never restarts anything)
#   ./dev.sh setup                     install backend (.venv via uv) and frontend (node_modules) from lockfiles
# Persistent sandbox database (bn_sandbox_dev)
#   ./dev.sh sandbox init              first-time setup: local secrets, roles, DB, migrations, idempotent seed
#   ./dev.sh sandbox migrate|status|backup|guard-check
#   ./dev.sh sandbox reset             DESTRUCTIVE: interactive confirmation, backup first, backend must be stopped
# Tests (never touch bn_sandbox_dev; backend tests use a throwaway Postgres container)
#   ./dev.sh test [backend|contracts|frontend|integration|all]
#
# Secrets: .local/sandbox.env (generated once by `sandbox init`, git-ignored, never printed) and
# infra/compose/.env (git-ignored). Sandbox API state: .local/data/sandbox_state.json.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$ROOT/apps/backend"
FRONTEND="$ROOT/apps/frontend"
RUN_DIR="$ROOT/.run"
LOCAL_DIR="$ROOT/.local"
SANDBOX_ENV="$LOCAL_DIR/sandbox.env"
STATE_FILE="${BN_SANDBOX_STATE_FILE:-$LOCAL_DIR/data/sandbox_state.json}"
BACKUP_DIR="$LOCAL_DIR/backups"
SANDBOX_DB="bn_sandbox_dev"
COMPOSE_FILE="$ROOT/infra/compose/compose.dev.yml"
PG_CONTAINER="brain-nexus-dev-postgres-1"
# Pinned to the same digest as infra/compose/compose.dev.yml (postgres service).
PG_IMAGE="pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
CI_PG_NAME="bn-ci-pg-$$"
CI_PG_PORT="${BN_CI_PG_PORT:-55432}"
BACKEND_PORT=8000
FRONTEND_PORT="${BN_FRONTEND_PORT:-3100}"
WATCHDOG_PORT=8090
WATCHDOG_CONFIG="$ROOT/infra/watchdog/dev.json"
WATCHDOG_STATE="$LOCAL_DIR/watchdog/watchdog.sqlite"

export NEXT_TELEMETRY_DISABLED=1

say() { printf '\033[1;36m[bn]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[bn]\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m[bn]\033[0m %s\n' "$*" >&2; exit 1; }

py() {
  if [ -x "$BACKEND/.venv/Scripts/python.exe" ]; then echo "$BACKEND/.venv/Scripts/python.exe"
  elif [ -x "$BACKEND/.venv/bin/python" ]; then echo "$BACKEND/.venv/bin/python"
  else die "backend .venv missing: run ./dev.sh setup"; fi
}

compose_env() {
  local f="${BN_COMPOSE_ENV_FILE:-$ROOT/infra/compose/.env}"
  [ -f "$f" ] || die "compose .env not found. Copy infra/compose/.env.example to infra/compose/.env and set local-only values."
  echo "$f"
}

port_busy() { curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$1/" ; }

# ---- local secrets ------------------------------------------------------------------------------
load_sandbox_env() {
  [ -f "$SANDBOX_ENV" ] || die "missing $SANDBOX_ENV: run ./dev.sh sandbox init"
  local line k
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|'#'*) continue ;; esac
    k="${line%%=*}"
    case "$k" in BN_SANDBOX_APP_PASSWORD|BN_SANDBOX_AUDIT_KEY|BN_SANDBOX_AUDIT_KEY_ID|BN_SANDBOX_TOKEN) export "$k=${line#*=}" ;;
      BN_SANDBOX_APPROVER_TOKEN) export "$k=${line#*=}" ;;  # Batch 5 lane E: synthetic approver (optional)
      *) die "unexpected key '$k' in $SANDBOX_ENV" ;; esac
  done <"$SANDBOX_ENV"
  : "${BN_SANDBOX_APP_PASSWORD:?missing in .local/sandbox.env}" "${BN_SANDBOX_AUDIT_KEY:?missing in .local/sandbox.env}"
  : "${BN_SANDBOX_AUDIT_KEY_ID:?missing in .local/sandbox.env}" "${BN_SANDBOX_TOKEN:?missing in .local/sandbox.env}"
}

create_sandbox_env() {
  [ -f "$SANDBOX_ENV" ] && { say "keeping existing $SANDBOX_ENV"; return 0; }
  mkdir -p "$LOCAL_DIR"
  local p; p="$(py)"
  (umask 077; "$p" -I -c '
import datetime, secrets, sys
lines = ["# BRAIN NEXUS local sandbox secrets. Generated once; git-ignored; never commit or share.",
         "BN_SANDBOX_APP_PASSWORD=" + secrets.token_urlsafe(24),
         "BN_SANDBOX_AUDIT_KEY=" + secrets.token_hex(32),
         "BN_SANDBOX_AUDIT_KEY_ID=sandbox-dev-" + datetime.date.today().strftime("%Y%m%d"),
         "BN_SANDBOX_TOKEN=" + secrets.token_urlsafe(32)]
with open(sys.argv[1], "x", encoding="utf-8", newline="\n") as f:
    f.write("\n".join(lines) + "\n")' "$SANDBOX_ENV")
  say "created $SANDBOX_ENV (values not shown)"
}

# Batch 5 lane E: a second, SYNTHETIC sandbox approver principal (actor sandbox-synthetic-approver, role
# sandbox_approver only, human false). Its token is appended to .local/sandbox.env only if missing; never printed.
# Its decisions are recorded approver_kind SANDBOX_SYNTHETIC / approver_human false and can never satisfy a gate.
ensure_approver_token() {
  [ -f "$SANDBOX_ENV" ] || return 0
  grep -q '^BN_SANDBOX_APPROVER_TOKEN=' "$SANDBOX_ENV" && return 0
  local p; p="$(py)"
  (umask 077; "$p" -I -c '
import secrets, sys
with open(sys.argv[1], "a", encoding="utf-8", newline="\n") as f:
    f.write("BN_SANDBOX_APPROVER_TOKEN=" + secrets.token_urlsafe(32) + "\n")' "$SANDBOX_ENV")
  say "added a synthetic approver token to $SANDBOX_ENV (value not shown)"
}
dev_tokens_json() { # operator token [synthetic approver token] -> BN_PROTO_DEV_TOKENS JSON (never printed)
  local p; p="$(py)"
  "$p" -I -c '
import json, sys
t = {sys.argv[1]: {"actor_id": "sandbox-operator", "roles": ["publisher", "sandbox_approver"],
                   "tenant_id": "tenant-synthetic-1", "brand_id": "brand-synthetic-a", "property_id": None}}
if len(sys.argv) > 2 and sys.argv[2]:
    t[sys.argv[2]] = {"actor_id": "sandbox-synthetic-approver", "roles": ["sandbox_approver"], "human": False,
                      "tenant_id": "tenant-synthetic-1", "brand_id": "brand-synthetic-a", "property_id": None}
print(json.dumps(t))' "$@"
}

# Runs a backend python command with the persistent-sandbox configuration (in a subshell).
with_backend_env() {
  ( load_sandbox_env
    export BN_ENV=dev BN_PROTO_APP_PASSWORD="$BN_SANDBOX_APP_PASSWORD" BN_PROTO_AUDIT_HMAC_KEY="$BN_SANDBOX_AUDIT_KEY" \
      BN_PROTO_AUDIT_KEY_ID="$BN_SANDBOX_AUDIT_KEY_ID" BN_COMPOSE_ENV_FILE="$(compose_env)" \
      BN_SANDBOX_STATE_FILE="$STATE_FILE" PYTHONPATH="$BACKEND/src"
    unset BN_TEST_PG_DISPOSABLE
    cd "$BACKEND" && "$@" )
}
sandbox_db() { local p; p="$(py)"; with_backend_env "$p" scripts/sandbox_db.py "$@"; }

# ---- commands -----------------------------------------------------------------------------------
cmd_setup() {
  say "backend: uv sync --frozen"
  (cd "$BACKEND" && { uv sync --frozen --offline 2>/dev/null || uv sync --frozen --system-certs; })
  say "frontend: npm ci"
  (cd "$FRONTEND" && NODE_OPTIONS="${NODE_OPTIONS:---use-system-ca}" npm ci --prefer-offline --no-audit --no-fund)
}

compose() { docker compose -f "$COMPOSE_FILE" --env-file "$(compose_env)" "$@"; }

cmd_infra() {
  case "${1:-status}" in
    up) compose up -d --wait --no-recreate ;;   # starts stopped containers; never recreates or deletes volumes
    stop) compose stop ;;                        # keeps containers and volumes
    status) compose ps ;;
    config) compose config --quiet && say "compose config valid" ;;
    *) die "usage: ./dev.sh infra up|stop|status|config" ;;
  esac
}

infra_ready() { docker exec "$PG_CONTAINER" pg_isready -q >/dev/null 2>&1; }

# start_bg name dir cmd... -> writes "<shell pid>" to .run/<name>.pid (record_listener adds the server PID)
start_bg() {
  local name="$1" dir="$2"; shift 2
  mkdir -p "$RUN_DIR"
  ( cd "$dir" && nohup "$@" >"$RUN_DIR/$name.log" 2>&1 </dev/null & echo $! >"$RUN_DIR/$name.pid" )
  say "$name starting (log: .run/$name.log)"
}

# On Windows the shell PID of a native program is not the server process (venv launcher -> interpreter,
# node). Record the PID that actually listens on the port; `stop` kills that process tree.
listener_pid() { command -v netstat >/dev/null 2>&1 || return 0
  netstat -ano 2>/dev/null | awk -v a="127.0.0.1:$1" '$1=="TCP" && $2==a && $4=="LISTENING" {print $5; exit}'; }
record_listener() { # name port
  local pid lp; pid="$(cut -d' ' -f1 "$RUN_DIR/$1.pid")"; lp="$(listener_pid "$2")"
  echo "$pid ${lp:-}" >"$RUN_DIR/$1.pid"
  say "$1 up on :$2 (listener PID ${lp:-unknown}, source $(cd "$( [ "$1" = frontend ] && echo "$FRONTEND" || echo "$BACKEND")" && pwd -W 2>/dev/null || pwd))"
}

wait_http() { # url seconds
  local i; for i in $(seq 1 "$2"); do curl -fs -o /dev/null --max-time 2 "$1" && return 0; sleep 1; done; return 1
}

cmd_backend() {
  port_busy "$BACKEND_PORT" && die "port $BACKEND_PORT is already in use (./dev.sh stop, or stop the other process)"
  sandbox_db require || die "sandbox database not ready (see above)"
  local p; p="$(py)"
  ensure_approver_token  # Batch 5 lane E
  load_sandbox_env
  local tokens; tokens="$(dev_tokens_json "$BN_SANDBOX_TOKEN" "${BN_SANDBOX_APPROVER_TOKEN:-}")"  # Batch 5 lane E
  BN_ENV=dev BN_PROTO_APP_PASSWORD="$BN_SANDBOX_APP_PASSWORD" BN_PROTO_AUDIT_HMAC_KEY="$BN_SANDBOX_AUDIT_KEY" \
    BN_PROTO_AUDIT_KEY_ID="$BN_SANDBOX_AUDIT_KEY_ID" BN_PROTO_DEV_TOKENS="$tokens" BN_COMPOSE_ENV_FILE="$(compose_env)" \
    BN_SANDBOX_STATE_FILE="$STATE_FILE" PYTHONPATH="$BACKEND/src" \
    BN_WATCHDOG_STATE="$WATCHDOG_STATE" \
    start_bg backend "$BACKEND" "$p" -m uvicorn brain_nexus.app:create_app --factory --host 127.0.0.1 --port "$BACKEND_PORT"
  wait_http "http://127.0.0.1:$BACKEND_PORT/healthz" 60 || die "backend did not become healthy; see .run/backend.log"
  record_listener backend "$BACKEND_PORT"
}

cmd_build() { (cd "$FRONTEND" && BN_NEXT_DIST_DIR=.next npx next build); }

cmd_frontend() {
  port_busy "$FRONTEND_PORT" && die "port $FRONTEND_PORT is already in use (./dev.sh stop, or stop the other process)"
  load_sandbox_env
  [ -f "$FRONTEND/.next/BUILD_ID" ] || cmd_build
  BN_NEXT_DIST_DIR=.next BN_API_MODE="${BN_API_MODE:-connected-sandbox}" BN_SANDBOX_API_BASE="http://127.0.0.1:$BACKEND_PORT" \
    BN_SANDBOX_API_TOKEN="$BN_SANDBOX_TOKEN" \
    start_bg frontend "$FRONTEND" node node_modules/next/dist/bin/next start -H 127.0.0.1 -p "$FRONTEND_PORT"
  wait_http "http://127.0.0.1:$FRONTEND_PORT/" 60 || die "frontend did not come up; see .run/frontend.log"
  record_listener frontend "$FRONTEND_PORT"
}

watchdog_py() { local p; p="$(py)"; PYTHONPATH="$BACKEND/src" "$p" -m brain_nexus.analytics.watchdog "$@"; }

cmd_watchdog() {
  local sub="${1:-start}"; [ $# -gt 0 ] && shift
  case "$sub" in
    start)
      if port_busy "$WATCHDOG_PORT"; then say "watchdog already listening on :$WATCHDOG_PORT (not restarted)"; return 0; fi
      mkdir -p "$(dirname "$WATCHDOG_STATE")"
      # Register expected services before they start (T22), then run as its own process.
      watchdog_py register --config "$WATCHDOG_CONFIG" --state "$WATCHDOG_STATE" >/dev/null
      local p; p="$(py)"
      PYTHONPATH="$BACKEND/src" start_bg watchdog "$BACKEND" "$p" -m brain_nexus.analytics.watchdog run \
        --config "$WATCHDOG_CONFIG" --state "$WATCHDOG_STATE" --port "$WATCHDOG_PORT"
      wait_http "http://127.0.0.1:$WATCHDOG_PORT/" 30 || die "watchdog did not come up; see .run/watchdog.log"
      record_listener watchdog "$WATCHDOG_PORT" ;;
    status) watchdog_py status --state "$WATCHDOG_STATE" ;;
    ack|reset) watchdog_py "$sub" "$@" --state "$WATCHDOG_STATE" ;;
    *) die "usage: ./dev.sh watchdog [start|status|ack ID --actor NAME --eta ETA|reset ID --actor NAME --reason TEXT]" ;;
  esac
}

cmd_up() {
  if infra_ready; then say "infra already running (not recreated)"; else say "starting infra"; cmd_infra up; fi
  [ -f "$SANDBOX_ENV" ] || die "first run: ./dev.sh sandbox init (creates local secrets and the persistent DB)"
  sandbox_db migrate
  cmd_watchdog start
  cmd_backend
  cmd_frontend
  cmd_health
}

ci_pg_start() {
  local pw; pw="$("$(py)" -I -c 'import secrets; print(secrets.token_urlsafe(24))')"
  CI_ENV_FILE="$(mktemp)"
  printf 'POSTGRES_USER=bn_ci_admin\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=bn_ci_admin\nPOSTGRES_PORT=%s\n' "$pw" "$CI_PG_PORT" >"$CI_ENV_FILE"
  docker run -d --rm --name "$CI_PG_NAME" -p "127.0.0.1:$CI_PG_PORT:5432" --env-file "$CI_ENV_FILE" "$PG_IMAGE" >/dev/null
  for _ in $(seq 1 60); do docker exec "$CI_PG_NAME" pg_isready -U bn_ci_admin >/dev/null 2>&1 && return 0; sleep 1; done
  die "throwaway Postgres did not become ready"
}
ci_pg_stop() { docker rm -f "$CI_PG_NAME" >/dev/null 2>&1 || true; rm -f "${CI_ENV_FILE:-}"; }

test_backend() {
  # The suite drops/recreates its disposable DB and resets that DB's app password. It runs only against a
  # throwaway container; bootstrap.assert_disposable_cluster refuses any cluster holding bn_sandbox_dev.
  say "backend tests (throwaway Postgres :$CI_PG_PORT; Temporal :7233 for workflow tests)"
  ci_pg_start; trap ci_pg_stop EXIT
  (cd "$BACKEND" && env -u BN_SANDBOX_STATE_FILE BN_TEST_PG_DISPOSABLE=1 BN_COMPOSE_ENV_FILE="$CI_ENV_FILE" \
    "$(py)" -m pytest -q -p no:cacheprovider "$@")
}
test_contracts() {
  say "contract consistency (OpenAPI + JSON Schemas + generated TS types)"
  (cd "$BACKEND" && "$(py)" -I scripts/export_openapi.py --check && "$(py)" -I scripts/export_schemas.py --check)
  (cd "$FRONTEND" && node scripts/gen_api.mjs --check)
}
test_frontend() {
  # Builds into .next-test so the running server's .next is never touched.
  local dist="${BN_NEXT_DIST_DIR:-.next-test}"
  say "frontend typecheck, lint, build ($dist), offline Playwright (port ${BN_E2E_PORT:-3102})"
  (cd "$FRONTEND" && npx tsc --noEmit && npx eslint . && BN_NEXT_DIST_DIR="$dist" npx next build \
    && BN_NEXT_DIST_DIR="$dist" BN_E2E_PORT="${BN_E2E_PORT:-3102}" npx playwright test)
}
test_integration() {
  # Token goes only into the test process environment (resolves the token-exposure test); never printed.
  say "connected integration tests against http://127.0.0.1:$FRONTEND_PORT (adds synthetic Studio requests)"
  ensure_approver_token  # Batch 5 lane E
  load_sandbox_env
  (cd "$FRONTEND" && BN_SANDBOX_API_TOKEN="$BN_SANDBOX_TOKEN" BN_E2E_BASE_URL="http://127.0.0.1:$FRONTEND_PORT" \
    BN_SANDBOX_APPROVER_TOKEN="${BN_SANDBOX_APPROVER_TOKEN:-}" \
    npx playwright test -c playwright.integration.config.ts)
}
cmd_test() {
  case "${1:-all}" in
    backend) shift; test_backend "$@" ;; contracts) test_contracts ;; frontend) test_frontend ;; integration) test_integration ;;
    all) test_contracts && test_backend && test_frontend ;;
    *) die "usage: ./dev.sh test [backend|contracts|frontend|integration|all]" ;;
  esac
}

backup_sandbox() { # -> prints backup dir
  local ts dir; ts="$(date -u +%Y%m%dT%H%M%SZ)"; dir="$BACKUP_DIR/$ts"
  mkdir -p "$dir"
  local user; user="$(grep '^POSTGRES_USER=' "$(compose_env)" | cut -d= -f2)"
  MSYS_NO_PATHCONV=1 docker exec "$PG_CONTAINER" pg_dump -U "$user" -d "$SANDBOX_DB" -Fc >"$dir/$SANDBOX_DB.dump"
  [ -f "$STATE_FILE" ] && cp -p "$STATE_FILE" "$dir/sandbox_state.json"
  (cd "$dir" && sha256sum ./* >SHA256SUMS)
  (cd "$dir" && sha256sum -c --quiet SHA256SUMS) && printf '%s\n' "$ts" >"$BACKUP_DIR/LATEST"  # pointer to the newest verified backup
  echo "$dir"
}

cmd_sandbox() {
  case "${1:-}" in
    init)
      infra_ready || die "infra is not running: ./dev.sh infra up"
      create_sandbox_env
      sandbox_db init ;;
    secrets) create_sandbox_env ;;
    migrate) sandbox_db migrate ;;
    status) sandbox_db status ;;
    guard-check) sandbox_db guard-check ;;
    backup) local d; d="$(backup_sandbox)"; say "backup written to ${d#"$ROOT"/}" ;;
    reset)
      [ -t 0 ] || die "reset needs an interactive terminal (explicit confirmation)"
      port_busy "$BACKEND_PORT" && die "stop the backend first (./dev.sh stop)"
      warn "This DROPS $SANDBOX_DB (all sandbox data) and reseeds it. A backup is taken first."
      local ans; read -r -p "Type the database name ($SANDBOX_DB) to confirm: " ans
      [ "$ans" = "$SANDBOX_DB" ] || die "not confirmed; nothing changed"
      local d; d="$(backup_sandbox)"; say "backup written to ${d#"$ROOT"/}"
      [ -f "$STATE_FILE" ] && mv "$STATE_FILE" "$d/sandbox_state.reset-moved.json"
      BN_SANDBOX_RESET_CONFIRMED="$ans" sandbox_db reset --confirm "$ans" ;;
    --yes) die "'sandbox --yes' was removed: it reset data. Use ./dev.sh up (keeps data) or ./dev.sh sandbox reset." ;;
    *) die "usage: ./dev.sh sandbox init|migrate|status|backup|guard-check|reset" ;;
  esac
}

check() { # label url
  local code; code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$2" || true)"
  if [ "$code" = "200" ]; then printf '  %-28s \033[32mOK\033[0m (%s)\n' "$1" "$2"; else printf '  %-28s \033[31mDOWN\033[0m (%s, HTTP %s)\n' "$1" "$2" "${code:-none}"; fi
}
cmd_health() {
  say "infrastructure containers (compose project brain-nexus-dev)"
  docker ps --filter "label=com.docker.compose.project=brain-nexus-dev" --format '  {{.Names}}  {{.Status}}' || true
  say "services"
  check "Backend /healthz" "http://127.0.0.1:$BACKEND_PORT/healthz"
  check "Backend system health" "http://127.0.0.1:$BACKEND_PORT/sandbox/v1/system/health"
  check "Frontend" "http://127.0.0.1:$FRONTEND_PORT/"
  check "Frontend BFF -> backend" "http://127.0.0.1:$FRONTEND_PORT/api/sandbox/context"
  check "Temporal UI" "http://127.0.0.1:8233/"
  check "Watchdog (T22 foundation)" "http://127.0.0.1:$WATCHDOG_PORT/"
  curl -s --max-time 5 "http://127.0.0.1:$BACKEND_PORT/sandbox/v1/system/health" 2>/dev/null | sed 's/^/  /' || true
  echo
}

cmd_stop() {
  shopt -s nullglob
  local any=0 f pid winpid
  for f in "$RUN_DIR"/*.pid; do
    any=1; read -r pid winpid <"$f" || true
    if [ -n "${winpid:-}" ] && command -v taskkill >/dev/null 2>&1; then
      # the listener's parent (venv launcher) exits on its own once the interpreter is gone
      if taskkill //PID "$winpid" //T //F >/dev/null 2>&1; then say "stopped $(basename "$f" .pid) (listener PID $winpid)"
      else say "$(basename "$f" .pid) (listener PID $winpid) was not running"; fi
    elif kill "$pid" 2>/dev/null; then say "stopped $(basename "$f" .pid) (PID $pid)"
    else say "$(basename "$f" .pid) (PID $pid) was not running"; fi
    rm -f "$f"
  done
  [ "$any" = 1 ] || say "nothing to stop (no PID files in .run/). Infra keeps running; use ./dev.sh infra stop."
}

case "${1:-help}" in
  up) cmd_up ;;
  setup) cmd_setup ;;
  infra) shift; cmd_infra "$@" ;;
  sandbox) shift; cmd_sandbox "$@" ;;
  backend) cmd_backend ;;
  frontend) cmd_frontend ;;
  build) cmd_build ;;
  watchdog) shift; cmd_watchdog "$@" ;;
  test) shift; cmd_test "$@" ;;
  health) cmd_health ;;
  status) cmd_health; sandbox_db status ;;
  sandbox-db) shift; sandbox_db "$@" ;;   # low-level passthrough to apps/backend/scripts/sandbox_db.py
  stop) cmd_stop ;;
  help|-h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) die "unknown command: $1 (see ./dev.sh help)" ;;
esac
