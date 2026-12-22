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
#   ./dev.sh test [backend|contracts|frontend|integration|security|migrations|all]
# Configuration and deployment preparation (never deploys, never prints a secret)
#   ./dev.sh config check              validate the resolved configuration; report names/sources + key presence
#   ./dev.sh deploy check [--build]    validate infra/deploy/compose.yml (and optionally build both images, no push)
#
# Configuration (docs/operations/CONFIGURATION.md): root .env (git-ignored; template .env.example) for provider
# credentials and local overrides; .local/sandbox.env (generated once by `sandbox init`, never printed) for the
# sandbox DB/audit/token secrets; infra/compose/.env (git-ignored) for the local containers.
# Sandbox API state: .local/data/sandbox_state.json. PowerShell: .\dev.ps1 <same arguments> (runs this script).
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
# Backend tests also get a throwaway Temporal (same pinned image as compose.dev.yml), so test workflows never load
# or fill the development Temporal server (its 1 GiB limit was exhausted by repeated test runs, 2026-12-19).
TEMPORAL_IMAGE="temporalio/temporal:1.10.1@sha256:b228dadf9cdb6c7c02a1394b89dd76f827aac9760e458fce42f0899a10141225"
CI_TEMPORAL_NAME="bn-ci-temporal-$$"
CI_TEMPORAL_PORT="${BN_CI_TEMPORAL_PORT:-57233}"
# Non-secret local overrides may come from the root .env (runtime environment wins). Only these names are read
# here; secrets in the root .env are read by the backend's settings layer, never by this shell.
root_env_value() { # NAME -> value from the root .env, or empty
  [ -f "$ROOT/.env" ] || return 0
  sed -n "s/^[[:space:]]*$1=[[:space:]]*//p" "$ROOT/.env" | tail -n 1 | tr -d '\r"'"'"
}
for _k in BN_BACKEND_PORT BN_FRONTEND_PORT BN_WATCHDOG_PORT; do
  [ -n "${!_k:-}" ] || { _v="$(root_env_value "$_k")"; [ -z "$_v" ] || export "$_k=$_v"; }
done
BACKEND_PORT="${BN_BACKEND_PORT:-8000}"
FRONTEND_PORT="${BN_FRONTEND_PORT:-3100}"
WATCHDOG_PORT="${BN_WATCHDOG_PORT:-8090}"
for _p in "$BACKEND_PORT" "$FRONTEND_PORT" "$WATCHDOG_PORT"; do
  case "$_p" in ''|*[!0-9]*) printf 'invalid port setting: %s\n' "$_p" >&2; exit 1 ;; esac
done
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
      BN_SANDBOX_DEMO_TOKEN) export "$k=${line#*=}" ;;  # Batch 9: demo-brand development token (optional)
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
# Batch 9: a third development token pinned to the SYNTHETIC demo brand (never tenant-wide; value never printed).
ensure_demo_token() {
  [ -f "$SANDBOX_ENV" ] || return 0
  grep -q '^BN_SANDBOX_DEMO_TOKEN=' "$SANDBOX_ENV" && return 0
  local p; p="$(py)"
  (umask 077; "$p" -I -c '
import secrets, sys
with open(sys.argv[1], "a", encoding="utf-8", newline="\n") as f:
    f.write("BN_SANDBOX_DEMO_TOKEN=" + secrets.token_urlsafe(32) + "\n")' "$SANDBOX_ENV")
  say "added a demo-brand development token to $SANDBOX_ENV (value not shown)"
}
dev_tokens_json() { # operator token [synthetic approver token] [demo-brand token] -> BN_PROTO_DEV_TOKENS JSON (never printed)
  local p; p="$(py)"
  "$p" -I -c '
import json, sys
t = {sys.argv[1]: {"actor_id": "sandbox-operator", "roles": ["publisher", "sandbox_approver"],
                   "tenant_id": "tenant-synthetic-1", "brand_id": "brand-synthetic-a", "property_id": None}}
if len(sys.argv) > 2 and sys.argv[2]:
    t[sys.argv[2]] = {"actor_id": "sandbox-synthetic-approver", "roles": ["sandbox_approver"], "human": False,
                      "tenant_id": "tenant-synthetic-1", "brand_id": "brand-synthetic-a", "property_id": None}
if len(sys.argv) > 3 and sys.argv[3]:
    t[sys.argv[3]] = {"actor_id": "sandbox-demo-operator", "roles": ["publisher", "brand_editor"],
                      "tenant_id": "tenant-synthetic-1", "brand_id": "brand-demo-synthetic", "property_id": None}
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
# uv discovery (Mission 37 lane A1): `uv` on PATH, then uv.exe in the usual Windows install locations, then the
# `uv` module of a Python interpreter (`python -m uv`, `py -3.12 -m uv`, ...). Sets the UV array; dies if none works.
UV=()
find_uv() {
  [ ${#UV[@]} -eq 0 ] || return 0
  if [ -n "${BN_UV:-}" ] && "$BN_UV" --version >/dev/null 2>&1; then UV=("$BN_UV"); return 0; fi
  if command -v uv >/dev/null 2>&1 && uv --version >/dev/null 2>&1; then UV=(uv); return 0; fi
  local c d; local -a dirs=()
  for d in "${USERPROFILE:-}" "${HOME:-}"; do [ -n "$d" ] && dirs+=("$d/.local/bin" "$d/.cargo/bin"); done
  [ -n "${LOCALAPPDATA:-}" ] && dirs+=("$LOCALAPPDATA/Microsoft/WinGet/Links" "$LOCALAPPDATA/Programs/uv" "$LOCALAPPDATA"/Programs/Python/Python3*/Scripts)
  [ -n "${APPDATA:-}" ] && dirs+=("$APPDATA"/Python/Python3*/Scripts)
  [ -n "${ProgramFiles:-}" ] && dirs+=("$ProgramFiles/uv")
  for d in "${dirs[@]}"; do
    command -v cygpath >/dev/null 2>&1 && d="$(cygpath -u "$d" 2>/dev/null || echo "$d")"
    for c in "$d/uv.exe" "$d/uv"; do
      if [ -f "$c" ] && "$c" --version >/dev/null 2>&1; then UV=("$c"); return 0; fi
    done
  done
  for c in "python3 -m uv" "python -m uv" "py -3.12 -m uv" "py -m uv"; do
    # shellcheck disable=SC2086
    if ${c%% *} --version >/dev/null 2>&1 && $c --version >/dev/null 2>&1; then read -r -a UV <<<"$c"; return 0; fi
  done
  die "uv not found: tried \$BN_UV, uv on PATH, uv.exe in ~/.local/bin, ~/.cargo/bin, WinGet links and Python Scripts folders, and python3/python/py -m uv. Install uv (https://docs.astral.sh/uv/) or set BN_UV=/path/to/uv"
}

cmd_setup() {
  find_uv
  say "backend: uv sync --frozen (uv: ${UV[*]})"
  (cd "$BACKEND" && { "${UV[@]}" sync --frozen --offline 2>/dev/null || "${UV[@]}" sync --frozen --system-certs; })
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

# Local content-addressed media store for the sandbox backend (git-ignored .local; Batch 7). An explicit
# BN_MEDIA_STORE_DIR wins. Tests use their own temporary store; deployment never inherits this default.
MEDIA_STORE_DIR="$ROOT/.local/media"

cmd_backend() {
  port_busy "$BACKEND_PORT" && die "port $BACKEND_PORT is already in use (./dev.sh stop, or stop the other process)"
  sandbox_db require || die "sandbox database not ready (see above)"
  local p; p="$(py)"
  ensure_approver_token  # Batch 5 lane E
  ensure_demo_token  # Batch 9
  load_sandbox_env
  mkdir -p "${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}"
  local tokens; tokens="$(dev_tokens_json "$BN_SANDBOX_TOKEN" "${BN_SANDBOX_APPROVER_TOKEN:-}" "${BN_SANDBOX_DEMO_TOKEN:-}")"  # Batch 5 lane E + Batch 9 demo
  BN_ENV=dev BN_PROTO_APP_PASSWORD="$BN_SANDBOX_APP_PASSWORD" BN_PROTO_AUDIT_HMAC_KEY="$BN_SANDBOX_AUDIT_KEY" \
    BN_PROTO_AUDIT_KEY_ID="$BN_SANDBOX_AUDIT_KEY_ID" BN_PROTO_DEV_TOKENS="$tokens" BN_COMPOSE_ENV_FILE="$(compose_env)" \
    BN_SANDBOX_STATE_FILE="$STATE_FILE" PYTHONPATH="$BACKEND/src" \
    BN_MEDIA_STORE_DIR="${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}" \
    BN_WATCHDOG_STATE="$WATCHDOG_STATE" BN_WATCHDOG_URL="http://127.0.0.1:$WATCHDOG_PORT/" \
    start_bg backend "$BACKEND" "$p" -m uvicorn brain_nexus.app:create_app --factory --host 127.0.0.1 --port "$BACKEND_PORT" \
      --timeout-graceful-shutdown 20
  wait_http "http://127.0.0.1:$BACKEND_PORT/healthz" 60 || die "backend did not become healthy; see .run/backend.log"
  record_listener backend "$BACKEND_PORT"
}

cmd_build() { (cd "$FRONTEND" && BN_NEXT_DIST_DIR=.next npx next build); }

# Batch 9: server-only label -> token map for the console's development principal switch (labels only reach the browser).
frontend_principals_json() {
  [ -n "${BN_SANDBOX_DEMO_TOKEN:-}" ] || { echo ""; return 0; }
  "$(py)" -I -c 'import json,sys; print(json.dumps({"demo-brand": sys.argv[1]}))' "$BN_SANDBOX_DEMO_TOKEN"
}
cmd_frontend() {
  port_busy "$FRONTEND_PORT" && die "port $FRONTEND_PORT is already in use (./dev.sh stop, or stop the other process)"
  load_sandbox_env
  [ -f "$FRONTEND/.next/BUILD_ID" ] || cmd_build
  BN_ENV=dev BN_NEXT_DIST_DIR=.next BN_API_MODE="${BN_API_MODE:-connected-sandbox}" BN_SANDBOX_API_BASE="http://127.0.0.1:$BACKEND_PORT" \
    BN_SANDBOX_API_TOKEN="$BN_SANDBOX_TOKEN" BN_SANDBOX_API_PRINCIPALS="$(frontend_principals_json)" \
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
ci_temporal_start() {
  docker run -d --rm --name "$CI_TEMPORAL_NAME" -p "127.0.0.1:$CI_TEMPORAL_PORT:7233" "$TEMPORAL_IMAGE" \
    server start-dev --ip 0.0.0.0 --namespace brain-nexus-dev --headless >/dev/null
  for _ in $(seq 1 60); do
    docker exec "$CI_TEMPORAL_NAME" temporal operator cluster health --address 127.0.0.1:7233 >/dev/null 2>&1 && return 0
    sleep 1
  done
  die "throwaway Temporal did not become ready"
}
ci_temporal_stop() { docker rm -f "$CI_TEMPORAL_NAME" >/dev/null 2>&1 || true; }

test_backend() {
  # The suite drops/recreates its disposable DB and resets that DB's app password. It runs only against a
  # throwaway container; bootstrap.assert_disposable_cluster refuses any cluster holding bn_sandbox_dev.
  say "backend tests (throwaway Postgres :$CI_PG_PORT and throwaway Temporal :$CI_TEMPORAL_PORT)"
  # Mission 37 lane A1: every run gets its own pytest base temp dir. Pytest's default root (<tmp>/pytest-of-<user>)
  # is shared, and each session prunes the older numbered dirs there, so a concurrent session could delete a running
  # session's tmp_path. A unique --basetemp is never shared and is removed when this run exits.
  CI_BASETEMP="$(mktemp -d "${TMPDIR:-/tmp}/bn-pytest-$$-XXXXXX")"
  local basetemp="$CI_BASETEMP/t"; command -v cygpath >/dev/null 2>&1 && basetemp="$(cygpath -m "$basetemp")"
  trap 'ci_pg_stop; ci_temporal_stop; rm -rf "${CI_BASETEMP:-}"' EXIT
  ci_pg_start; ci_temporal_start
  (cd "$BACKEND" && env -u BN_SANDBOX_STATE_FILE BN_TEST_PG_DISPOSABLE=1 BN_CONFIG_FILES=0 BN_COMPOSE_ENV_FILE="$CI_ENV_FILE" \
    BN_TEMPORAL_TARGET="127.0.0.1:$CI_TEMPORAL_PORT" BN_TEMPORAL_NAMESPACE=brain-nexus-dev \
    "$(py)" -m pytest -q -p no:cacheprovider --basetemp="$basetemp" "$@")
}
test_contracts() {
  say "contract consistency (OpenAPI + JSON Schemas + generated TS types)"
  (cd "$BACKEND" && "$(py)" -I scripts/export_openapi.py --check && "$(py)" -I scripts/export_schemas.py --check)
  (cd "$FRONTEND" && node scripts/gen_api.mjs --check)
}
test_frontend() {
  # Builds into .next-test so the running server's .next is never touched.
  local dist="${BN_NEXT_DIST_DIR:-.next-test}"
  # Worktrees (Mission 37 lane A1): next.config.ts widens the Turbopack root when node_modules is linked from another
  # checkout. A link to another drive has no common root, so that case builds with webpack (BN_NEXT_BUNDLER overrides).
  local bundler="${BN_NEXT_BUNDLER:-}"
  if [ -z "$bundler" ]; then
    bundler="$(cd "$FRONTEND" && node -e 'const fs=require("fs"),p=require("path");try{const a=p.parse(fs.realpathSync(".")).root.toLowerCase(),m=p.parse(fs.realpathSync("node_modules")).root.toLowerCase();console.log(a===m?"turbopack":"webpack")}catch{console.log("turbopack")}')"
  fi
  local build_flags=(); [ "$bundler" = "webpack" ] && build_flags=(--webpack)
  say "frontend typecheck, lint, build ($dist, $bundler), offline Playwright (port ${BN_E2E_PORT:-3102})"
  (cd "$FRONTEND" && npx tsc --noEmit && npx eslint . && BN_NEXT_DIST_DIR="$dist" npx next build ${build_flags[@]+"${build_flags[@]}"} \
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
test_migrations() {
  say "migration validation on a throwaway Postgres :$CI_PG_PORT (single head; upgrade/downgrade/upgrade)"
  ci_pg_start; trap ci_pg_stop EXIT
  local pw; pw="$("$(py)" -I -c 'import secrets; print(secrets.token_urlsafe(24))')"
  (cd "$BACKEND" && env -u BN_SANDBOX_STATE_FILE BN_ENV=test BN_TEST_PG_DISPOSABLE=1 BN_CONFIG_FILES=0 \
    BN_COMPOSE_ENV_FILE="$CI_ENV_FILE" BN_PROTO_APP_PASSWORD="$pw" PYTHONPATH="$BACKEND/src" \
    "$(py)" scripts/validate_migrations.py)
}
test_security() {
  say "secret scan of tracked files, ignore rules, image build context (no network)"
  "$(py)" -I "$ROOT/tools/ci/secret_scan.py" "$ROOT"
}
cmd_test() {
  case "${1:-all}" in
    backend) shift; test_backend "$@" ;; contracts) test_contracts ;; frontend) test_frontend ;; integration) test_integration ;;
    security) test_security ;; migrations) test_migrations ;;
    all) test_security && test_contracts && test_backend && test_frontend ;;
    *) die "usage: ./dev.sh test [backend|contracts|frontend|integration|security|migrations|all]" ;;
  esac
}

# ---- configuration and deployment preparation ---------------------------------------------------
cmd_config() {
  case "${1:-check}" in
    check)
      # The same environment the backend gets from ./dev.sh, so the report matches what `up` would run.
      local p; p="$(py)"
      if [ -f "$SANDBOX_ENV" ]; then with_backend_env "$p" -m brain_nexus.config.check "${@:2}"
      else (cd "$BACKEND" && PYTHONPATH="$BACKEND/src" "$p" -m brain_nexus.config.check "${@:2}"); fi ;;
    *) die "usage: ./dev.sh config check [--require-provider-key]" ;;
  esac
}
cmd_deploy() {
  case "${1:-check}" in
    check)
      say "validating infra/deploy/compose.yml with the committed templates (placeholders; nothing is started)"
      local tmp w; tmp="$(mktemp -d)"; w="$tmp"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$tmp")"
      for f in app migration frontend db-server temporal; do : >"$tmp/$f.env"; done
      sed "s#/etc/brain-nexus/secrets#$w#" "$ROOT/infra/deploy/deploy.env.example" >"$tmp/deploy.env"
      docker compose -f "$ROOT/infra/deploy/compose.yml" --env-file "$tmp/deploy.env" \
        --profile migrate --profile bundled-db --profile bundled-temporal config --quiet \
        && say "deploy compose: valid (all profiles)"; local rc=$?; rm -rf "$tmp"; [ $rc -eq 0 ] || exit $rc
      if [ "${2:-}" = "--build" ]; then
        local sha; sha="$(git -C "$ROOT" rev-parse --short HEAD)"
        say "building images from the repository root (allowlist .dockerignore; no push)"
        docker build -f "$ROOT/apps/backend/Dockerfile" -t "brain-nexus-backend:$sha" "$ROOT"
        docker build -f "$ROOT/apps/frontend/Dockerfile" -t "brain-nexus-frontend:$sha" "$ROOT"
      fi ;;
    *) die "usage: ./dev.sh deploy check [--build]" ;;
  esac
}

backup_sandbox() { # -> prints backup dir
  local ts dir; ts="$(date -u +%Y%m%dT%H%M%SZ)"; dir="$BACKUP_DIR/$ts"
  mkdir -p "$dir"
  local user; user="$(grep '^POSTGRES_USER=' "$(compose_env)" | cut -d= -f2)"
  infra_ready || { rmdir "$dir" 2>/dev/null; die "infra is not running (no backup taken): ./dev.sh infra up"; }
  if ! MSYS_NO_PATHCONV=1 docker exec "$PG_CONTAINER" pg_dump -U "$user" -d "$SANDBOX_DB" -Fc >"$dir/$SANDBOX_DB.dump" \
     || [ ! -s "$dir/$SANDBOX_DB.dump" ]; then
    mv "$dir" "$BACKUP_DIR/INVALID-$ts"; die "pg_dump failed or produced an empty dump; LATEST unchanged ($BACKUP_DIR/INVALID-$ts)"
  fi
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

# ---- Batch 8 lane F: client demonstration (synthetic; never resets, publishes, spends or calls a provider) ----
#   ./dev.sh demo init                  idempotent, additive seed of the SYNTHETIC demo brand (config:
#                                       BN_DEMO_CONFIG | .local/demo/demo_brand.json | apps/backend/config/demo/demo_brand.example.json)
#   ./dev.sh demo run [whatsapp|shorts|longform|static|carousel|all] [--out DIR]
#                                       end-to-end demo through the API; report + media in .local/demo/runs/<UTC ts>
#                                       (BN_DEMO_RUNS_DIR); view them on the frontend page /demo
#   ./dev.sh demo list                  list demo runs
cmd_demo() {
  local p; p="$(py)"
  local runs="${BN_DEMO_RUNS_DIR:-$LOCAL_DIR/demo/runs}"
  case "${1:-help}" in
    init) shift
      sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
      with_backend_env "$p" scripts/demo_init.py --allow-persistent-sandbox "$@" ;;
    run) shift
      local sc="all"; case "${1:-}" in ''|-*) ;; *) sc="$1"; shift ;; esac
      sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
      mkdir -p "$runs"
      BN_DEMO_RUNS_DIR="$runs" with_backend_env "$p" scripts/demo_run.py --allow-persistent-sandbox --scenario "$sc" "$@" ;;
    list) ls -1 "$runs" 2>/dev/null || say "no demo runs yet ($runs)" ;;
    *) sed -n '/^# ---- Batch 8 lane F/,/^cmd_demo()/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//' ;;
  esac
}
# ---- end Batch 8 lane F ----
# ---- Batch 8 lane A: OpenAI staging readiness (never sends a request, never prints a secret) ----------------------
# ./dev.sh openai readiness [--db] [--human]   consolidated readiness of the first controlled evaluation (exit 0/2)
# ./dev.sh openai smoke-plan                   the two-request plan with worst case (never sends)
cmd_openai() {
  local p; p="$(py)"
  case "${1:-readiness}" in
    readiness|smoke-plan) with_backend_env "$p" scripts/staging_eval.py "$@" ;;  # sandbox DB env for --db (integration fix)
    *) die "usage: ./dev.sh openai readiness [--db] [--human] | smoke-plan" ;;
  esac
}
# ---- end Batch 8 lane A --------------------------------------------------------------------------------------------
# ---- Batch 8 lane D: development-only loopback OIDC provider (opt-in; default sandbox behaviour unchanged) ----
#   ./dev.sh idp up|stop|status|env|seed   synthetic users, no passwords, 127.0.0.1 only, refused in staging/production
#   Point the backend at it: copy `./dev.sh idp env` into the root .env, then restart the backend.
#   `./dev.sh idp seed` grants the synthetic users memberships in bn_sandbox_dev (needs migration 0017).
IDP_PORT="${BN_DEV_IDP_PORT:-8189}"
cmd_idp() {
  local p; p="$(py)"
  case "${1:-status}" in
    up)
      port_busy "$IDP_PORT" && die "port $IDP_PORT is already in use"
      start_bg dev-idp "$BACKEND" "$p" -I scripts/dev_oidc_provider.py --host 127.0.0.1 --port "$IDP_PORT" \
        --redirect-uri "http://127.0.0.1:$FRONTEND_PORT/auth/callback" \
        --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/session" --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/admin"
      wait_http "http://127.0.0.1:$IDP_PORT/.well-known/openid-configuration" 20 || die "dev IdP did not start; see .run/dev-idp.log"
      record_listener dev-idp "$IDP_PORT"
      say "backend env for the dev IdP: ./dev.sh idp env (add to the root .env, restart the backend)" ;;
    stop)
      local f="$RUN_DIR/dev-idp.pid" pid winpid
      [ -f "$f" ] || { say "dev IdP is not running"; return 0; }
      read -r pid winpid <"$f" || true
      if [ -n "${winpid:-}" ] && command -v taskkill >/dev/null 2>&1; then taskkill //PID "$winpid" //T //F >/dev/null 2>&1 || true
      else kill "$pid" 2>/dev/null || true; fi
      rm -f "$f"; say "dev IdP stopped" ;;
    status)
      if curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:$IDP_PORT/.well-known/openid-configuration"; then
        say "dev IdP up at http://127.0.0.1:$IDP_PORT (DEVELOPMENT ONLY, synthetic users)"
      else say "dev IdP not running (./dev.sh idp up)"; fi
      curl -s --max-time 5 "http://127.0.0.1:$BACKEND_PORT/auth/v1/readiness" 2>/dev/null | sed 's/^/  backend readiness: /' || true
      echo ;;
    env)
      "$p" -I "$BACKEND/scripts/dev_oidc_provider.py" --host 127.0.0.1 --port "$IDP_PORT" --print-env \
        --redirect-uri "http://127.0.0.1:$FRONTEND_PORT/auth/callback" \
        --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/session" --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/admin" ;;
    seed) with_backend_env "$p" scripts/dev_identity_seed.py --issuer "http://127.0.0.1:$IDP_PORT" "${@:2}" ;;
    *) die "usage: ./dev.sh idp up|stop|status|env|seed" ;;
  esac
}
[ "${1:-}" = idp ] && { shift; cmd_idp "$@"; exit $?; }
# ---- end Batch 8 lane D ----
# ---- Batch 9 lane 1: OpenAI activation (config generation + genuine human records; never sends a request) ----
# ./dev.sh openai prepare-config [--force]   generate .local/providers.json + .local/provider_gateway.json (AI_DOCS_READ)
# ./dev.sh openai owner-verify|authorize|billing-approve|go ...   HUMAN ONLY: interactive terminal + typed phrase
# ./dev.sh openai revoke --what ALL --reason "..."   ./dev.sh openai kill --reason "..."   ./dev.sh openai status
# ./dev.sh openai smoke --live ...           the authorized two-request run (main only, after the human records)
cmd_openai_b91() {
  local p; p="$(py)"
  case "${1:-readiness}" in
    prepare-config) shift; with_backend_env "$p" scripts/prepare_provider_config.py "$@" ;;
    owner-verify|authorize|billing-approve|go|reconcile)
      # Git Bash (mintty) gives Python no console: use winpty only when a human terminal is attached.
      if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then
        with_backend_env winpty "$p" scripts/openai_activation.py "$@"
      else
        with_backend_env "$p" scripts/openai_activation.py "$@"
      fi ;;
    revoke|kill|status) with_backend_env "$p" scripts/openai_activation.py "$@" ;;
    smoke) with_backend_env "$p" scripts/staging_eval.py "$@" ;;
    *) cmd_openai "$@" ;;
  esac
}
[ "${1:-}" = openai ] && { shift; cmd_openai_b91 "$@"; exit $?; }
# ---- end Batch 9 lane 1 ----
# ---- 2026-12-21 office HeyGen lane: HeyGen pilot (P06; ships disabled; never spends from here) ----
# ./dev.sh heygen readiness [--db] | estimate --chars N [--usd-per-minute X] | prepare-config [--force]
# ./dev.sh heygen catalog avatars|voices|wallet [--public] [--no-cache]   HUMAN ONLY: free read-only API calls;
#   validated + cached to .local/heygen_catalog.json (served read-only to Content Studio); catalog-show: offline summary
# ./dev.sh heygen owner-verify|authorize|billing-approve|go|reconcile ...   HUMAN ONLY (same guarded CLI as openai)
# ./dev.sh heygen revoke|kill|status ...
cmd_heygen() {
  local p; p="$(py)"
  case "${1:-readiness}" in
    readiness|estimate|prepare-config|smoke-plan|catalog-show) with_backend_env "$p" scripts/heygen_tool.py "$@" ;;
    catalog|owner-verify|authorize|billing-approve|go|reconcile)
      local script=scripts/openai_activation.py; local pre=(--provider heygen)
      [ "$1" = catalog ] && { script=scripts/heygen_tool.py; pre=(); }
      if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then
        with_backend_env winpty "$p" "$script" "${pre[@]}" "$@"
      else
        with_backend_env "$p" "$script" "${pre[@]}" "$@"
      fi ;;
    revoke|kill|status) with_backend_env "$p" scripts/openai_activation.py --provider heygen "$@" ;;
    *) die "usage: ./dev.sh heygen readiness [--db]|estimate|prepare-config|smoke-plan|catalog|catalog-show|owner-verify|authorize|billing-approve|go|reconcile|revoke|kill|status" ;;
  esac
}
[ "${1:-}" = heygen ] && { shift; cmd_heygen "$@"; exit $?; }
# ---- end HeyGen lane ----

# Final mission fm-7-security: `deploy check` validates the staging AND production templates (and the backend config
# file) via tools/ci/deploy_check.sh; `--build` keeps building both images. Placed before the dispatcher (like the
# Batch 9 block) because nothing after the dispatcher runs.
if [ "${1:-}" = deploy ] && [ "${2:-check}" = check ]; then
  bash "$ROOT/tools/ci/deploy_check.sh" || exit $?
  if [ "${3:-}" = "--build" ]; then
    sha="$(git -C "$ROOT" rev-parse --short HEAD)"
    docker build -f "$ROOT/apps/backend/Dockerfile" -t "brain-nexus-backend:$sha" "$ROOT"
    docker build -f "$ROOT/apps/frontend/Dockerfile" -t "brain-nexus-frontend:$sha" "$ROOT"
  fi
  exit 0
fi
# ---- end Final mission fm-7-security ----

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
  config) shift; cmd_config "$@" ;;
  deploy) shift; cmd_deploy "$@" ;;
  health) cmd_health ;;
  status) cmd_health; sandbox_db status ;;
  sandbox-db) shift; sandbox_db "$@" ;;   # low-level passthrough to apps/backend/scripts/sandbox_db.py
  stop) cmd_stop ;;
  demo) shift; cmd_demo "$@" ;;   # Batch 8 lane F
  help|-h|--help) sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//' ;;
  openai) shift; cmd_openai "$@" ;;   # Batch 8 lane A
  *) die "unknown command: $1 (see ./dev.sh help)" ;;
esac
