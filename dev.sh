#!/usr/bin/env bash
# BRAIN NEXUS — root development commands (LOCAL SANDBOX ONLY; no paid APIs, no live publishing).
#
# Everyday
#   ./dev.sh up                        infra (if needed) + migrate + watchdog :8090 + workers :8091/:8092 + backend :8000 + frontend :3100.
#                                      NEVER resets data. BN_UP_WORKERS=0 leaves the workers out (then no checks, imports or schedules run)
#   ./dev.sh stop                      stop the watchdog/backend/frontend this script started (infra keeps running)
#   ./dev.sh health                    infra containers, backend, frontend, BFF, Temporal UI
#   ./dev.sh status                    health + sandbox database status (revision, counts, audit chain)
# Pieces
#   ./dev.sh infra up|stop|status|config   Postgres/Temporal/Garage (compose project brain-nexus-dev; volumes never deleted)
#   ./dev.sh backend | frontend        start one app in the background (logs in .run/)
#   ./dev.sh build                     production build of the frontend into apps/frontend/.next
#   ./dev.sh watchdog [start|status|challenge|ack ID --actor NAME --eta ETA|reset ID --actor NAME --reason TEXT]
#                                      T22 watchdog foundation (separate process, own state in .local/watchdog;
#                                      monitoring only, mock notification sink, never restarts anything)
#   ./dev.sh workers [start|stop|status|check] [core|media|all]   local Temporal workers (clean env; health :8091/:8092)
#   ./dev.sh workers start publisher       sandbox publishing worker (off by default: BN_PUBLISHER_WORKER_ENABLED=1; :8093)
#   ./dev.sh workers start generation      real provider orders, development only (off by default: BN_GENERATION_WORKER_ENABLED=1; :8094)
#   ./dev.sh workers start research        the one worker that reads websites (off by default: BN_RESEARCH_COLLECTION=1; :8095)
#                                      opt-in distributed dev mode: BN_TEMPORAL_DISPATCH=queue ./dev.sh up
#   ./dev.sh idp up|stop|status|env [--export|--check]|seed   dev-only loopback OIDC provider (.run/idp.env auto-loaded)
#   ./dev.sh setup [backend|frontend]  install backend (.venv via uv) and frontend (node_modules) from lockfiles
#   ./dev.sh worktree setup [MAIN]     lane worktree: backend .venv + frontend node_modules junction to the main checkout
#   ./dev.sh selftest                  offline self-test of dev.sh helpers (IdP env parser, worker env, dispatch mode)
# Persistent sandbox database (bn_sandbox_dev)
#   ./dev.sh sandbox init              first-time setup: local secrets, roles, DB, migrations, idempotent seed
#   ./dev.sh sandbox migrate|status|backup|guard-check
#   ./dev.sh sandbox restore-check     restores the newest backup into a throwaway container, checks it, keeps the result
#   ./dev.sh sandbox away status       encrypted copies away from this computer: key|destination|stop (a person), make|send|look
#   ./dev.sh sandbox restore-check --encrypted FILE --identity KEYFILE   the same check with an encrypted copy
#   ./dev.sh sandbox restore TS --confirm bn_sandbox_dev   puts a backup back; the present database is KEPT under another name
#   ./dev.sh sandbox reset             DESTRUCTIVE: interactive confirmation, backup first, backend must be stopped
# Tests (never touch bn_sandbox_dev; backend tests use a throwaway Postgres container)
#   ./dev.sh test [backend|contracts|frontend|integration|security|confidential|migrations|all]
# Configuration and deployment preparation (never deploys, never prints a secret)
#   ./dev.sh config check              validate the resolved configuration; report names/sources + key presence
#   ./dev.sh deploy check [--build]    validate infra/deploy/compose.yml (and optionally build both images, no push)
#   ./dev.sh sbom [IMAGE ...]          CycloneDX SBOMs + licence policy (uv.lock, package-lock.json; images via Trivy)
#                                      -> .local/sbom/<sha>/ and docs/operations/SBOM_SUMMARY.md (Mission 39 lane I)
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
SANDBOX_ENV="${BN_SANDBOX_ENV_FILE:-$LOCAL_DIR/sandbox.env}"  # override: verification against throwaway clusters only
STATE_FILE="${BN_SANDBOX_STATE_FILE:-$LOCAL_DIR/data/sandbox_state.json}"
BACKUP_DIR="$LOCAL_DIR/backups"
# Artifacts of production runs (media, manifests, reports). The application's own default is the OS temp folder, where a
# disk cleanup deletes them and no backup or migration sees them (workstation migration, 2026-12-24).
PRODUCTION_RUNS_DIR="${BN_PRODUCTION_RUNS_DIR:-$LOCAL_DIR/production-runs}"
SANDBOX_DB="bn_sandbox_dev"
COMPOSE_FILE="$ROOT/infra/compose/compose.dev.yml"
PG_CONTAINER="${BN_PG_CONTAINER:-brain-nexus-dev-postgres-1}"  # override: verification against throwaway clusters only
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
# Mission 38 lane H: also the worker health ports and the (non-secret) dispatch mode.
for _k in BN_BACKEND_PORT BN_FRONTEND_PORT BN_WATCHDOG_PORT BN_WORKER_CORE_PORT BN_WORKER_MEDIA_PORT BN_WORKER_PUBLISHER_PORT BN_WORKER_GENERATION_PORT BN_WORKER_RESEARCH_PORT BN_TEMPORAL_DISPATCH; do
  [ -n "${!_k:-}" ] || { _v="$(root_env_value "$_k")"; [ -z "$_v" ] || export "$_k=$_v"; }
done
BACKEND_PORT="${BN_BACKEND_PORT:-8000}"
FRONTEND_PORT="${BN_FRONTEND_PORT:-3100}"
WATCHDOG_PORT="${BN_WATCHDOG_PORT:-8090}"
WORKER_CORE_PORT="${BN_WORKER_CORE_PORT:-8091}"
WORKER_MEDIA_PORT="${BN_WORKER_MEDIA_PORT:-8092}"
WORKER_PUBLISHER_PORT="${BN_WORKER_PUBLISHER_PORT:-8093}"
WORKER_GENERATION_PORT="${BN_WORKER_GENERATION_PORT:-8094}"
WORKER_RESEARCH_PORT="${BN_WORKER_RESEARCH_PORT:-8095}"
for _p in "$BACKEND_PORT" "$FRONTEND_PORT" "$WATCHDOG_PORT" "$WORKER_CORE_PORT" "$WORKER_MEDIA_PORT" "$WORKER_PUBLISHER_PORT" "$WORKER_GENERATION_PORT" "$WORKER_RESEARCH_PORT"; do
  case "$_p" in ''|*[!0-9]*) printf 'invalid port setting: %s\n' "$_p" >&2; exit 1 ;; esac
  [ "$_p" -ge 1 ] && [ "$_p" -le 65535 ] || { printf 'port out of range: %s\n' "$_p" >&2; exit 1; }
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

# Mission 38 lane H: a port counts as busy when anything accepts a TCP connection on it (HTTP or not: a Postgres or
# Temporal listener made the old curl-only check report "free"). Falls back to curl where /dev/tcp is unavailable.
port_busy() {
  if command -v timeout >/dev/null 2>&1; then
    timeout 3 bash -c 'exec 3<>"/dev/tcp/127.0.0.1/$1"' _ "$1" 2>/dev/null && return 0
  fi
  curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$1/"
}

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

# Git Bash translates a path in the environment (/c/Users/...) only for a Windows program it starts itself. `winpty`, which
# gives a person's questions their terminal, passes it on untranslated: Windows Python then does not find the file. Mission
# 44, D-55: the compose file was "missing", port 5432 was used instead of the configured one, and the connection timed out.
# So every path is a Windows path before anything starts. No-op outside Git Bash.
native_env_paths() {
  command -v cygpath >/dev/null 2>&1 || return 0
  local k
  for k in PYTHONPATH $(compgen -e | grep '^BN_'); do
    case "${!k:-}" in *$'\n'*) ;; /[A-Za-z]/*|/tmp/*) export "$k=$(cygpath -m "${!k}")" ;; esac
  done
}
# Runs a backend python command with the persistent-sandbox configuration (in a subshell).
with_backend_env() {
  ( load_sandbox_env
    export BN_ENV=dev BN_PROTO_APP_PASSWORD="$BN_SANDBOX_APP_PASSWORD" BN_PROTO_AUDIT_HMAC_KEY="$BN_SANDBOX_AUDIT_KEY" \
      BN_PROTO_AUDIT_KEY_ID="$BN_SANDBOX_AUDIT_KEY_ID" BN_COMPOSE_ENV_FILE="$(compose_env)" \
      BN_SANDBOX_STATE_FILE="$STATE_FILE" BN_PRODUCTION_RUNS_DIR="$PRODUCTION_RUNS_DIR" PYTHONPATH="$BACKEND/src" \
      BN_BACKUP_DIR="${BN_BACKUP_DIR:-$BACKUP_DIR}"
    unset BN_TEST_PG_DISPOSABLE
    native_env_paths
    cd "$BACKEND" && "$@" )
}
# The same for a program that asks a person: Git Bash (mintty) gives Python no console, so winpty does, when a terminal is there.
with_terminal() {
  if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then with_backend_env winpty "$(py)" "$@"
  else with_backend_env "$(py)" "$@"; fi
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

cmd_setup() { # [backend|frontend|all]
  case "${1:-all}" in backend|frontend|all) ;; *) die "usage: ./dev.sh setup [backend|frontend]" ;; esac
  if [ "${1:-all}" != frontend ]; then
    find_uv
    say "backend: uv sync --frozen (uv: ${UV[*]})"
    (cd "$BACKEND" && { "${UV[@]}" sync --frozen --offline 2>/dev/null || "${UV[@]}" sync --frozen --system-certs; })
  fi
  [ "${1:-all}" != backend ] || return 0
  say "frontend: npm ci"
  (cd "$FRONTEND" && NODE_OPTIONS="${NODE_OPTIONS:---use-system-ca}" npm ci --prefer-offline --no-audit --no-fund)
}

# Mission 45: after an update the installed packages may be older than the code. Names what is missing before anything starts.
backend_packages() {
  local p out; p="$(py)" || exit 1  # no Python: say so, never "everything fits"
  out="$("$p" -I -c '
import sys, tomllib
from importlib.metadata import PackageNotFoundError, version
bad = []
for d in tomllib.load(open(sys.argv[1], "rb"))["project"]["dependencies"]:
    name, _, want = d.split(";")[0].strip().partition("==")
    try:
        have = version(name.split("[")[0])
    except PackageNotFoundError:
        have = "missing"
    if want and have != want.strip():
        bad.append(name + " (" + have + ")")
print(", ".join(bad))' "$BACKEND/pyproject.toml" | tr -d '\r')" || die "the installed Python packages could not be checked"
  [ -z "$out" ] || die "Python packages do not fit this version: $out. Run ./dev.sh setup backend"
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
  require_dev "./dev.sh backend"
  port_busy "$BACKEND_PORT" && die "port $BACKEND_PORT is already in use (./dev.sh stop, or stop the other process)"
  sandbox_db require || die "sandbox database not ready (see above)"
  local p; p="$(py)"
  ensure_approver_token  # Batch 5 lane E
  ensure_demo_token  # Batch 9
  load_sandbox_env
  mkdir -p "${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}" "$PRODUCTION_RUNS_DIR"
  local tokens; tokens="$(dev_tokens_json "$BN_SANDBOX_TOKEN" "${BN_SANDBOX_APPROVER_TOKEN:-}" "${BN_SANDBOX_DEMO_TOKEN:-}")"  # Batch 5 lane E + Batch 9 demo
  autoload_idp_env  # Mission 38 lane H: dev IdP settings from .run/idp.env (literal; only while the IdP is up)
  if [ "$(dispatch_mode)" = queue ]; then
    export BN_TEMPORAL_DISPATCH=queue
    workers_ready || warn "BN_TEMPORAL_DISPATCH=queue but the dev workers are not ready: workflow requests return 503 until './dev.sh workers start'"
  fi
  BN_ENV=dev BN_PROTO_APP_PASSWORD="$BN_SANDBOX_APP_PASSWORD" BN_PROTO_AUDIT_HMAC_KEY="$BN_SANDBOX_AUDIT_KEY" \
    BN_PROTO_AUDIT_KEY_ID="$BN_SANDBOX_AUDIT_KEY_ID" BN_PROTO_DEV_TOKENS="$tokens" BN_COMPOSE_ENV_FILE="$(compose_env)" \
    BN_SANDBOX_STATE_FILE="$STATE_FILE" PYTHONPATH="$BACKEND/src" \
    BN_MEDIA_STORE_DIR="${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}" BN_PRODUCTION_RUNS_DIR="$PRODUCTION_RUNS_DIR" \
    BN_WATCHDOG_STATE="$WATCHDOG_STATE" BN_WATCHDOG_URL="http://127.0.0.1:$WATCHDOG_PORT/" \
    BN_BACKUP_DIR="${BN_BACKUP_DIR:-$BACKUP_DIR}" \
    start_bg backend "$BACKEND" "$p" -m uvicorn brain_nexus.app:create_app --factory --host 127.0.0.1 --port "$BACKEND_PORT" \
      --timeout-graceful-shutdown 20
  wait_http "http://127.0.0.1:$BACKEND_PORT/healthz" 180 || die "backend did not become healthy; see .run/backend.log"
  record_listener backend "$BACKEND_PORT"
}

# Mission 38 closure: the production build served by `up` is tied to the frontend sources it was built from. Before,
# `up` built only when .next/BUILD_ID was missing, so a checkout that moved on kept serving an old build (and connected
# integration tests ran against it). The revision = committed tree of apps/frontend + packages, plus a digest of any
# uncommitted change there (tracked diff and untracked file names, ignored files such as node_modules/.next excluded).
frontend_source_rev() {
  local tree dirty
  tree="$(git -C "$ROOT" rev-parse HEAD:apps/frontend HEAD:packages 2>/dev/null | tr '\n' ' ')" || return 1
  dirty="$( { git -C "$ROOT" diff HEAD -- apps/frontend packages; git -C "$ROOT" ls-files --others --exclude-standard -- apps/frontend packages; } \
    2>/dev/null | sha256sum | cut -c1-16)"
  printf '%s%s\n' "$tree" "$dirty"
}
FRONTEND_REV_FILE=".next/BN_SOURCE_REV"
frontend_build_current() { # 0 when .next was built from the current sources
  [ -f "$FRONTEND/.next/BUILD_ID" ] && [ -f "$FRONTEND/$FRONTEND_REV_FILE" ] || return 1
  [ "$(cat "$FRONTEND/$FRONTEND_REV_FILE")" = "$(frontend_source_rev)" ]
}
cmd_build() {
  local rev; rev="$(frontend_source_rev)"
  (cd "$FRONTEND" && BN_NEXT_DIST_DIR=.next npx next build) || return 1
  printf '%s\n' "$rev" >"$FRONTEND/$FRONTEND_REV_FILE"
}

# Batch 9: server-only label -> token map for the console's development principal switch (labels only reach the browser).
frontend_principals_json() {
  [ -n "${BN_SANDBOX_DEMO_TOKEN:-}" ] || { echo ""; return 0; }
  "$(py)" -I -c 'import json,sys; print(json.dumps({"demo-brand": sys.argv[1]}))' "$BN_SANDBOX_DEMO_TOKEN"
}
cmd_frontend() {
  require_dev "./dev.sh frontend"
  port_busy "$FRONTEND_PORT" && die "port $FRONTEND_PORT is already in use (./dev.sh stop, or stop the other process)"
  load_sandbox_env
  if ! frontend_build_current; then
    say "frontend build missing or older than the sources: building (.next)"
    cmd_build || die "frontend build failed; see the output above"
  fi
  BN_ENV=dev BN_NEXT_DIST_DIR=.next BN_API_MODE="${BN_API_MODE:-connected-sandbox}" BN_SANDBOX_API_BASE="http://127.0.0.1:$BACKEND_PORT" \
    BN_SANDBOX_API_TOKEN="$BN_SANDBOX_TOKEN" BN_SANDBOX_API_PRINCIPALS="$(frontend_principals_json)" \
    start_bg frontend "$FRONTEND" node node_modules/next/dist/bin/next start -H 127.0.0.1 -p "$FRONTEND_PORT"
  wait_http "http://127.0.0.1:$FRONTEND_PORT/" 120 || die "frontend did not come up; see .run/frontend.log"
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
      wait_http "http://127.0.0.1:$WATCHDOG_PORT/" 60 || die "watchdog did not come up; see .run/watchdog.log"
      record_listener watchdog "$WATCHDOG_PORT" ;;
    status) watchdog_py status --state "$WATCHDOG_STATE" ;;
    challenge) watchdog_py challenge --config "$WATCHDOG_CONFIG" --state "$WATCHDOG_STATE" ;;
    ack|reset) watchdog_py "$sub" "$@" --state "$WATCHDOG_STATE" ;;
    *) die "usage: ./dev.sh watchdog [start|status|challenge|ack ID --actor NAME --eta ETA|reset ID --actor NAME --reason TEXT]" ;;
  esac
}

cmd_up() {
  require_dev "./dev.sh up"
  if infra_ready; then say "infra already running (not recreated)"; else say "starting infra"; cmd_infra up; fi
  [ -f "$SANDBOX_ENV" ] || die "first run: ./dev.sh sandbox init (creates local secrets and the persistent DB)"
  backend_packages
  sandbox_db migrate
  cmd_watchdog start
  # Mission 45: schedules, the checks of the Guardian and imports of knowledge run in the core worker, media jobs in the media
  # worker, in both dispatch modes. Without them the pages can only say that nothing is measured.
  if [ "${BN_UP_WORKERS:-1}" != 0 ] || [ "$(dispatch_mode)" = queue ]; then cmd_workers start all; fi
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
ci_pg_stop() { docker rm -f -v "$CI_PG_NAME" >/dev/null 2>&1 || true; rm -f "${CI_ENV_FILE:-}"; }
ci_temporal_start() {
  docker run -d --rm --name "$CI_TEMPORAL_NAME" -p "127.0.0.1:$CI_TEMPORAL_PORT:7233" "$TEMPORAL_IMAGE" \
    server start-dev --ip 0.0.0.0 --namespace brain-nexus-dev --headless >/dev/null
  for _ in $(seq 1 60); do
    docker exec "$CI_TEMPORAL_NAME" temporal operator cluster health --address 127.0.0.1:7233 >/dev/null 2>&1 && return 0
    sleep 1
  done
  die "throwaway Temporal did not become ready"
}
ci_temporal_stop() { docker rm -f -v "$CI_TEMPORAL_NAME" >/dev/null 2>&1 || true; }

test_backend() {
  # The suite drops/recreates its disposable DB and resets that DB's app password. It runs only against a
  # throwaway container; bootstrap.assert_disposable_cluster refuses any cluster holding bn_sandbox_dev.
  say "backend tests (throwaway Postgres :$CI_PG_PORT and throwaway Temporal :$CI_TEMPORAL_PORT)"
  # Mission 37 lane A1: every run gets its own pytest base temp dir. Pytest's default root (<tmp>/pytest-of-<user>)
  # is shared, and each session prunes the older numbered dirs there, so a concurrent session could delete a running
  # session's tmp_path. A unique --basetemp is never shared and is removed when this run exits.
  # Windows without long-path support (LongPathsEnabled=0) refuses paths of 260 or more characters, and the media stores
  # nest deeply: there the folder sits directly in the user profile, not below AppData/Local/Temp.
  local tmproot="${BN_TEST_TMP_ROOT:-${TMPDIR:-/tmp}}"
  if [ -z "${BN_TEST_TMP_ROOT:-}" ] && command -v cygpath >/dev/null 2>&1 && [ -n "${USERPROFILE:-}" ]; then
    tmproot="$(cygpath -u "$USERPROFILE")/.bnt"
  fi
  mkdir -p "$tmproot"; CI_BASETEMP="$(mktemp -d "$tmproot/XXXXXX")"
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
  test_confidential --allow-unavailable  # without the reference it says NOT CHECKED
}
test_confidential() {
  # Reads every tracked file and compares it with the reference of this computer (never in Git). Prints counts and paths only.
  say "passages of the confidential reference in tracked files"
  "$(py)" -I "$ROOT/tools/ci/confidential_scan.py" "$ROOT" "$@"
}
cmd_test() {
  case "${1:-all}" in
    backend) shift; test_backend "$@" ;; contracts) test_contracts ;; frontend) test_frontend ;; integration) test_integration ;;
    security) test_security ;; confidential) shift; test_confidential "$@" ;; migrations) test_migrations ;;
    all) test_security && test_contracts && test_backend && test_frontend ;;
    *) die "usage: ./dev.sh test [backend|contracts|frontend|integration|security|confidential|migrations|all]" ;;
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

# The media the database refers to: archives <target dir>/<name>.tar.gz of a folder (nothing when it has no file). tar exit
# 1 = "a file changed while it was read" (a run in progress): kept, with a warning. Anything worse fails the backup.
archive_media() { # folder target_dir name
  [ -d "$1" ] && [ -n "$(find "$1" -type f -print -quit)" ] || return 0
  local rc=0; tar -C "$1" -czf "$2/$3.tar.gz" . || rc=$?
  [ "$rc" -le 1 ] || return 1
  [ "$rc" = 0 ] || warn "$3: a file changed while it was archived (a run in progress?); back up again when idle"
  tar -tzf "$2/$3.tar.gz" >/dev/null
}

backup_sandbox() { # -> prints backup dir
  local ts dir; ts="$(date -u +%Y%m%dT%H%M%SZ)"; dir="$BACKUP_DIR/$ts"
  mkdir -p "$dir"
  local user; user="$(grep '^POSTGRES_USER=' "$(compose_env)" | cut -d= -f2 | tr -d '\r')"
  infra_ready || { rmdir "$dir" 2>/dev/null; die "infra is not running (no backup taken): ./dev.sh infra up"; }
  # Mission 45: what the database held at the moment of the dump goes into the backup; the restore check compares with it
  . "$ROOT/infra/deploy/backup/consistent_dump.sh"
  pg_tool() { local tool="$1"; shift; MSYS_NO_PATHCONV=1 docker exec -i "$PG_CONTAINER" "$tool" -U "$user" "$@"; }
  if ! consistent_dump "$SANDBOX_DB" "$dir/$SANDBOX_DB.dump" "$dir/expected_status.json"; then
    mv "$dir" "$BACKUP_DIR/INVALID-$ts"; die "the dump or its count of rows failed; LATEST unchanged ($BACKUP_DIR/INVALID-$ts)"
  fi
  [ -f "$STATE_FILE" ] && cp -p "$STATE_FILE" "$dir/sandbox_state.json"
  if ! archive_media "${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}" "$dir" media_store \
     || ! archive_media "$PRODUCTION_RUNS_DIR" "$dir" production_runs \
     || ! archive_media "$LOCAL_DIR/paid-media" "$dir" paid_media; then
    mv "$dir" "$BACKUP_DIR/INVALID-$ts"; die "media archive failed; LATEST unchanged ($BACKUP_DIR/INVALID-$ts)"
  fi
  (cd "$dir" && sha256sum ./* >SHA256SUMS)
  (cd "$dir" && sha256sum -c --quiet SHA256SUMS) && printf '%s\n' "$ts" >"$BACKUP_DIR/LATEST"  # pointer to the newest verified backup
  echo "$dir"
}

# Mission 45: puts a backup back WITHOUT deleting anything: the present database keeps its data under another name, the state file is
# kept next to it, and the media folders are not touched (files are only ever added there).
restore_sandbox() { # TS --confirm bn_sandbox_dev
  local ts="${1:-}" dir aside user keep f p
  [ "${2:-}" = --confirm ] && [ "${3:-}" = "$SANDBOX_DB" ] || die "usage: ./dev.sh sandbox restore TS --confirm $SANDBOX_DB (TS: a folder in .local/backups, newest: $(cat "$BACKUP_DIR/LATEST" 2>/dev/null))"
  case "$ts" in ''|*[!0-9TZ]*) die "not the name of a backup: $ts" ;; esac
  dir="$BACKUP_DIR/$ts"; [ -s "$dir/$SANDBOX_DB.dump" ] || die "no backup in $dir"
  (cd "$dir" && sha256sum -c --quiet SHA256SUMS) || die "the backup is damaged; nothing changed"
  for p in "$BACKEND_PORT" "$WORKER_CORE_PORT" "$WORKER_PUBLISHER_PORT" "$WORKER_GENERATION_PORT" "$WORKER_RESEARCH_PORT"; do
    port_busy "$p" && die "something still runs on :$p; nothing changed (./dev.sh stop)"; done
  aside="$(sandbox_db set-aside | tail -n 1 | tr -d '\r')" || die "the present database was not set aside; nothing changed"
  case "$aside" in "${SANDBOX_DB}"_kept_*) ;; *) die "the present database was not set aside; nothing changed" ;; esac
  say "the present database is kept as $aside"
  user="$(grep '^POSTGRES_USER=' "$(compose_env)" | cut -d= -f2 | tr -d '\r')"
  if ! sandbox_db create >/dev/null || ! MSYS_NO_PATHCONV=1 docker exec -i "$PG_CONTAINER" pg_restore -U "$user" -d "$SANDBOX_DB" --exit-on-error <"$dir/$SANDBOX_DB.dump"; then
    sandbox_db put-back "$aside" && die "the backup could not be put back; the database is what it was before"
    die "the backup could not be put back; the data is safe in $aside: ./dev.sh sandbox-db put-back $aside"
  fi
  # T081: what went out after this backup is not in it; everything that waits is held until a person compared it (an older backup is migrated first)
  sandbox_db hold-restored || die "the backup is back, but what may have gone out since is NOT held: do not start anything. Once more: ./dev.sh sandbox-db hold-restored. Back again: ./dev.sh sandbox-db put-back $aside"
  if [ -f "$dir/sandbox_state.json" ]; then
    keep="${STATE_FILE%.json}.${aside#"${SANDBOX_DB}"_}.json"
    [ ! -f "$STATE_FILE" ] || cp -p "$STATE_FILE" "$keep"
    cp -p "$dir/sandbox_state.json" "$STATE_FILE"
  fi
  say "backup $ts is back in $SANDBOX_DB; nothing was deleted (back again: ./dev.sh sandbox-db put-back $aside)"
}

cmd_sandbox() {
  require_dev "./dev.sh sandbox"
  case "${1:-}" in
    init)
      infra_ready || die "infra is not running: ./dev.sh infra up"
      create_sandbox_env
      sandbox_db init ;;
    secrets) create_sandbox_env ;;
    migrate) sandbox_db migrate ;;
    status) sandbox_db status ;;
    guard-check) sandbox_db guard-check ;;
    restore-check)  # Mission 45 (T24): the page Backups reads the kept result
      [ -f "$BACKUP_DIR/LATEST" ] || [ "${2:-}" = --encrypted ] || die "no backup yet: ./dev.sh sandbox backup"
      case "${2:-}" in --encrypted) with_terminal scripts/restore_verify.py "${@:2}" --record ;;  # an encrypted copy, with the key its owner brings
        *) with_backend_env "$(py)" scripts/restore_verify.py --latest --record ;; esac ;;
    away) shift; with_terminal scripts/backup_away.py "$@" ;;  # Mission 45: docs/operations/BACKUP_AWAY.md
    backup) local d; d="$(backup_sandbox)"; say "backup written to ${d#"$ROOT"/}" ;;
    restore) shift; restore_sandbox "$@" ;;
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
    *) die "usage: ./dev.sh sandbox init|migrate|status|backup|restore-check|restore|away|guard-check|reset" ;;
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
  # Mission 38 lane H: local workers, when started by ./dev.sh workers (readyz = polling its task queue)
  [ -f "$RUN_DIR/worker-core.pid" ] && check "Worker core (proto-core)" "http://127.0.0.1:$WORKER_CORE_PORT/readyz"
  [ -f "$RUN_DIR/worker-media.pid" ] && check "Worker media (proto-media)" "http://127.0.0.1:$WORKER_MEDIA_PORT/readyz"
  [ -f "$RUN_DIR/worker-publisher.pid" ] && check "Worker publisher (proto-publisher)" "http://127.0.0.1:$WORKER_PUBLISHER_PORT/readyz"
  [ -f "$RUN_DIR/worker-generation.pid" ] && check "Worker generation (proto-generation)" "http://127.0.0.1:$WORKER_GENERATION_PORT/readyz"
  [ -f "$RUN_DIR/worker-research.pid" ] && check "Worker research (proto-research)" "http://127.0.0.1:$WORKER_RESEARCH_PORT/readyz"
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
#   ./dev.sh demo clients [--first-run-in MIN] [--paused] [--list]
#                                       three synthetic client organizations with people, knowledge and approved
#                                       automations (Mission 43; needs ./dev.sh idp up, up and workers start all)
cmd_demo() {
  local p; p="$(py)"
  local runs="${BN_DEMO_RUNS_DIR:-$LOCAL_DIR/demo/runs}"
  case "${1:-help}" in
    init) shift; require_dev "./dev.sh demo init"
      sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
      with_backend_env "$p" scripts/demo_init.py --allow-persistent-sandbox "$@" ;;
    run) shift; require_dev "./dev.sh demo run"
      local sc="all"; case "${1:-}" in ''|-*) ;; *) sc="$1"; shift ;; esac
      sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
      mkdir -p "$runs"
      BN_DEMO_RUNS_DIR="$runs" with_backend_env "$p" scripts/demo_run.py --allow-persistent-sandbox --scenario "$sc" "$@" ;;
    list) ls -1 "$runs" 2>/dev/null || say "no demo runs yet ($runs)" ;;
    clients) shift; require_dev "./dev.sh demo clients"  # Mission 43: needs the backend and the dev IdP (idp up)
      with_backend_env "$p" scripts/demo_clients.py --api "http://127.0.0.1:$BACKEND_PORT" \
        --issuer "http://127.0.0.1:$IDP_PORT" --origin "http://127.0.0.1:$FRONTEND_PORT" "$@" ;;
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
# ---- Mission 38 lane H: dev IdP environment, local workers, worktree setup, self-test (development only) --------
# Dev IdP settings: `./dev.sh idp up` writes .run/idp.env (the backend settings for the loopback provider, one literal
# NAME=value per line; JSON values are NOT shell-quoted, so the file must never be `source`d or eval'ed).
# `./dev.sh backend` / `up` load it automatically while the IdP answers on its issuer (BN_DEV_IDP_AUTOLOAD=0 turns that
# off); a runtime variable that is already set always wins. `./dev.sh idp env --export` prints shell-quoted lines.
IDP_ENV_FILE="${BN_DEV_IDP_ENV_FILE:-$RUN_DIR/idp.env}"
IDP_ENV_KEYS=" BN_OIDC_ISSUER BN_OIDC_CLIENT_ID BN_OIDC_DISCOVERY BN_OIDC_REDIRECT_ALLOWLIST BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST BN_OIDC_ROLE_CLAIM BN_OIDC_ROLE_MAP BN_OIDC_CLIENT_ROLE_MAP "

# Development-only helpers refuse unless the shell (or the root .env) says development. dev.sh itself only ever runs
# local processes with BN_ENV=dev; this stops an operator shell with BN_ENV=staging|production from using them.
require_dev() { # what
  local e="${BN_ENV:-}"; [ -n "$e" ] || e="$(root_env_value BN_ENV)"
  e="$(printf '%s' "$e" | tr '[:upper:]' '[:lower:]')"
  case "$e" in ''|dev|development) ;; *) die "$1 is development-only; refused with BN_ENV=$e" ;; esac
}

# Parses a dev IdP env file literally (no eval, no expansion, no quote processing): prints "NAME<TAB>VALUE" lines.
# Refuses unknown names, duplicates, malformed lines, control characters and a non-loopback issuer. Exit 2 on refusal.
parse_idp_env() { # file
  local f="$1" line k v n=0 seen=" "
  [ -f "$f" ] || { printf 'idp env: %s not found\n' "$f" >&2; return 2; }
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1)); line="${line%$'\r'}"
    case "$line" in ''|'#'*) continue ;; esac
    case "$line" in *=*) ;; *) printf 'idp env: line %d: expected NAME=value\n' "$n" >&2; return 2 ;; esac
    k="${line%%=*}"; v="${line#*=}"
    case "$IDP_ENV_KEYS" in *" $k "*) ;; *) printf 'idp env: line %d: name not allowed (only BN_OIDC_* dev IdP settings)\n' "$n" >&2; return 2 ;; esac
    case "$seen" in *" $k "*) printf 'idp env: line %d: duplicate %s\n' "$n" "$k" >&2; return 2 ;; esac
    seen="$seen$k "
    if printf '%s' "$v" | LC_ALL=C grep -q '[[:cntrl:]]'; then printf 'idp env: line %d: control character in %s\n' "$n" "$k" >&2; return 2; fi
    if [ "$k" = BN_OIDC_ISSUER ]; then
      printf '%s' "$v" | grep -Eq '^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}$' \
        || { printf 'idp env: BN_OIDC_ISSUER must be a loopback http://127.0.0.1:PORT issuer (dev IdP only)\n' >&2; return 2; }
    fi
    printf '%s\t%s\n' "$k" "$v"
  done <"$f"
  case "$seen" in *" BN_OIDC_ISSUER "*) ;; *) printf 'idp env: BN_OIDC_ISSUER missing\n' >&2; return 2 ;; esac
}

# Exports the parsed values into this shell; names already set in the environment are kept (runtime wins).
load_idp_env() { # file
  require_dev "loading the dev IdP environment"
  local parsed k v
  parsed="$(parse_idp_env "$1")" || die "refusing $1 (see above)"
  while IFS=$'\t' read -r k v; do
    [ -n "$k" ] || continue
    [ -n "${!k:-}" ] || export "$k=$v"
  done <<<"$parsed"
}

shell_quote() { local s="$1"; printf "'%s'" "${s//\'/\'\\\'\'}"; }

autoload_idp_env() {
  [ "${BN_DEV_IDP_AUTOLOAD:-1}" != 0 ] || return 0
  [ -f "$IDP_ENV_FILE" ] || return 0
  local issuer; issuer="$(parse_idp_env "$IDP_ENV_FILE" 2>/dev/null | awk -F '\t' '$1=="BN_OIDC_ISSUER"{print $2}')"
  if [ -z "$issuer" ]; then warn "ignoring $IDP_ENV_FILE: not a valid dev IdP env file (./dev.sh idp env --check)"; return 0; fi
  if ! curl -fs -o /dev/null --max-time 2 "$issuer/.well-known/openid-configuration"; then
    warn "dev IdP env file present but the IdP is not answering at $issuer: not loaded (./dev.sh idp up)"; return 0
  fi
  load_idp_env "$IDP_ENV_FILE"
  say "dev IdP settings loaded from ${IDP_ENV_FILE#"$ROOT"/} (issuer $issuer; DEVELOPMENT ONLY)"
}

write_idp_env() { # print-env output -> .run/idp.env (atomic, 0600)
  mkdir -p "$(dirname "$IDP_ENV_FILE")"
  local tmp="$IDP_ENV_FILE.tmp.$$"
  (umask 077; "$@" >"$tmp") || { rm -f "$tmp"; die "could not generate the dev IdP env"; }
  parse_idp_env "$tmp" >/dev/null || { rm -f "$tmp"; die "generated dev IdP env failed validation"; }
  mv -f "$tmp" "$IDP_ENV_FILE"
}

# ---- local Temporal workers (worker_main roles; docs/sandbox/M37_A2_DISTRIBUTED_WORKERS.md) ----
#   ./dev.sh workers start [core|media|all]   ./dev.sh workers stop [core|media|all]   ./dev.sh workers status
#   ./dev.sh workers check [core|media|all]   role/environment guard only (no network)
# Each worker gets a CLEAN environment (env -i + an allowlist): never the root .env (BN_CONFIG_FILES=0), never a
# provider/publish credential (the role guard would refuse with exit 3 anyway). core: sandbox DB app role + audit key
# (from .local/sandbox.env); media: no DB, no audit key, no credentials. Temporal: BN_TEMPORAL_TARGET (default the
# dev stack 127.0.0.1:7233) and BN_TEMPORAL_NAMESPACE (default brain-nexus-dev). Health :8091 (core) / :8092 (media).
# publisher (Mission 44): sandbox publications only, never part of `all`. It is the one worker that gets the token vault
# key, only from this shell (BN_YOUTUBE_TOKEN_KEY: the existing key, never a new one) and only with
# BN_PUBLISHER_WORKER_ENABLED=1, which the API needs as well to start a publication in queue mode. Health :8093.
# generation (Mission 44, PROPOSED ADR-0073): real provider orders of a run that a person started, development only, never part
# of `all`. The one worker with provider keys, only with BN_GENERATION_WORKER_ENABLED=1. This shell never reads a key: the
# worker takes the three provider keys from the shell environment or, itself, from the root .env. Every order still needs the
# owner's development authorization (./dev.sh activate-benchmark). Give the API the same switch, so that it queues real runs
# while the worker is away. Health :8094.
# research (Mission 48, PROPOSED ADR-0089): reads the websites people approved, never part of `all`. It holds no key of any kind. One
# switch, BN_RESEARCH_COLLECTION=1, for this worker, the core worker and the API (give it to ./dev.sh backend as well). Health :8095.
# Opt-in distributed dev mode: BN_TEMPORAL_DISPATCH=queue ./dev.sh up   (starts both workers before the backend;
# `up` starts both workers in the default `inprocess` mode too: schedules, checks and imports run there; BN_UP_WORKERS=0 leaves them out).
dispatch_mode() {
  local m; m="$(printf '%s' "${BN_TEMPORAL_DISPATCH:-inprocess}" | tr '[:upper:]' '[:lower:]')"
  case "$m" in inprocess|queue) printf '%s' "$m" ;; *) die "BN_TEMPORAL_DISPATCH must be inprocess or queue (got '$m')" ;; esac
}
worker_port() { case "$1" in core) echo "$WORKER_CORE_PORT" ;; publisher) echo "$WORKER_PUBLISHER_PORT" ;; generation) echo "$WORKER_GENERATION_PORT" ;; research) echo "$WORKER_RESEARCH_PORT" ;; *) echo "$WORKER_MEDIA_PORT" ;; esac; }
worker_roles() { case "${1:-all}" in all) echo "core media" ;; core|media|publisher|generation|research) echo "$1" ;; *) die "role must be core, media, publisher, generation, research or all (core and media)" ;; esac; }
workers_ready() { local r; for r in core media; do curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:$(worker_port "$r")/readyz" || return 1; done; }

# Mission 41 central (item 11): the media store backend the API uses (non-secret: the shell, else the root .env).
media_store_backend() { local b="${BN_MEDIA_STORE_BACKEND:-$(root_env_value BN_MEDIA_STORE_BACKEND)}"; b="${b//[[:space:]]/}"; printf '%s' "${b,,}"; }
# the names of brain_nexus/core/human_session.py (AGENT_MARKERS); a test keeps both lists the same
AGENT_MARKS="CLAUDECODE CLAUDE_CODE_ENTRYPOINT CLAUDE_AGENT_SDK CODEX_SANDBOX CODEX_SANDBOX_NETWORK_DISABLED CURSOR_AGENT AIDER_MODEL GITHUB_ACTIONS CI"
# Prints NAME=value lines (one per line) for the role's environment. Values may be secrets: never printed by callers.
worker_env_lines() { # role
  local role="$1" v k
  for k in PATH SYSTEMROOT SystemRoot WINDIR COMSPEC PATHEXT TEMP TMP TMPDIR HOME USERPROFILE LOCALAPPDATA APPDATA LANG LC_ALL; do
    [ -n "${!k:-}" ] && printf '%s=%s\n' "$k" "${!k}"
  done
  printf 'BN_ENV=dev\nBN_CONFIG_FILES=0\nPYTHONPATH=%s\nPYTHONUNBUFFERED=1\n' "$BACKEND/src"
  printf 'BN_TEMPORAL_TARGET=%s\nBN_TEMPORAL_NAMESPACE=%s\n' "${BN_TEMPORAL_TARGET:-127.0.0.1:7233}" "${BN_TEMPORAL_NAMESPACE:-brain-nexus-dev}"
  v=0; [ "$role" = generation ] && [ "${BN_GENERATION_WORKER_ENABLED:-0}" = 1 ] && v=1
  printf 'BN_PROVIDER_REAL_ENABLED=%s\nBN_WORKER_STATUS_FILE=%s\n' "$v" "$RUN_DIR/worker-$role.status.json"
  # Non-secret worker tuning / media tool settings pass through when the developer set them.
  for k in BN_TEMPORAL_CORE_QUEUE BN_TEMPORAL_MEDIA_QUEUE BN_TEMPORAL_PUBLISHER_QUEUE BN_TEMPORAL_GENERATION_QUEUE BN_RESEARCH_QUEUE BN_WORKER_MAX_ACTIVITIES BN_WORKER_MAX_WORKFLOW_TASKS \
           BN_WORKER_GRACEFUL_SHUTDOWN_S BN_WORKER_HEARTBEAT_S BN_WORKER_HEARTBEAT_TIMEOUT_S BN_FFMPEG_PATH \
           BN_MEDIA_RENDERER BN_MEDIA_VIDEO_CODEC BN_MEDIA_FFMPEG_LICENSE_POLICY BN_MEDIA_SCRATCH_DIR BN_BRAND_FONTS_DIR \
           BN_BRAND_TEMPLATES_FILE; do
    [ -n "${!k:-}" ] && printf '%s=%s\n' "$k" "${!k}"
  done
  # Mission 41 central fix: the media worker shares the API's local media volume (docs/sandbox/M38_MEDIA_WORKERS.md
  # section 8). Without it every media job failed MEDIA_STORE_NOT_CONFIGURED in queue mode. A path, never a credential.
  if [ "$role" = media ]; then printf 'BN_MEDIA_STORE_DIR=%s\n' "${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}"; fi
  # Mission 41 central (item 11): the Cloudinary media store in queue mode (opt-in; docs/sandbox/M38_MEDIA_WORKERS.md
  # section 8). The selection and the paths are non-secret (the shell, else the root .env). The Cloudinary key pair goes
  # ONLY to the media worker, ONLY from the developer's shell environment (this shell never reads a secret from the
  # root .env) and ONLY with BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts (the worker guard's exception). It authorizes
  # nothing: the media worker also needs the database-issued grant (./dev.sh cloudinary grant) after the live human
  # activation and refuses without it; the core worker registers outputs from the credential-free index view.
  if [ "$role" != research ] && [ "$(media_store_backend)" = cloudinary ]; then
    printf 'BN_MEDIA_STORE_BACKEND=cloudinary\n'
    for k in BN_MEDIA_ARTIFACT_STORE_SCOPE BN_MEDIA_CLOUDINARY_CONFIG BN_MEDIA_CLOUDINARY_INDEX_DIR; do
      v="${!k:-$(root_env_value "$k")}"; [ -z "$v" ] || printf '%s=%s\n' "$k" "$v"
    done
    if [ "$role" = media ]; then
      v="${BN_MEDIA_CLOUDINARY_GRANT_FILE:-$(root_env_value BN_MEDIA_CLOUDINARY_GRANT_FILE)}"
      [ -z "$v" ] || printf 'BN_MEDIA_CLOUDINARY_GRANT_FILE=%s\n' "$v"
      if [ "${BN_MEDIA_ARTIFACT_STORE_SCOPE:-$(root_env_value BN_MEDIA_ARTIFACT_STORE_SCOPE)}" = media-artifacts ]; then
        for k in CLOUDINARY_CLOUD_NAME CLOUDINARY_API_KEY CLOUDINARY_API_SECRET; do
          [ -z "${!k:-}" ] || printf '%s=%s\n' "$k" "${!k}"
        done
      fi
    fi
  fi
  if [ "$role" = publisher ]; then
    printf 'BN_PUBLISHER_WORKER_ENABLED=%s\nBN_YOUTUBE_REAL_TRANSPORT=0\n' "${BN_PUBLISHER_WORKER_ENABLED:-0}"
    for k in GOOGLE_CLIENT_ID GOOGLE_PROJECT_ID GOOGLE_REDIRECT_URI; do
      v="${!k:-$(root_env_value "$k")}"; [ -z "$v" ] || printf '%s=%s\n' "$k" "$v"
    done
    if [ "${BN_PUBLISHER_WORKER_ENABLED:-0}" = 1 ]; then
      for k in BN_YOUTUBE_TOKEN_KEY BN_YOUTUBE_TOKEN_KEY_ID GOOGLE_CLIENT_SECRET; do
        [ -z "${!k:-}" ] || printf '%s=%s\n' "$k" "${!k}"
      done
    fi
  fi
  if [ "$role" = generation ]; then
    printf 'BN_GENERATION_WORKER_ENABLED=%s\n' "${BN_GENERATION_WORKER_ENABLED:-0}"
    if [ "${BN_GENERATION_WORKER_ENABLED:-0}" = 1 ]; then
      for k in OPENAI_API_KEY ELEVENLABS_API_KEY HEYGEN_API_KEY; do
        [ -z "${!k:-}" ] || printf '%s=%s\n' "$k" "${!k}"
      done
    fi
  fi
  # Mission 48: one switch hands every collection from the API and the core worker to the research worker.
  if [ "$role" = core ] || [ "$role" = research ]; then
    v=0; [ "${BN_RESEARCH_COLLECTION:-0}" = 1 ] && v=1
    printf 'BN_RESEARCH_COLLECTION=%s\n' "$v"
    if [ "$role" = research ]; then
      printf 'BN_RESEARCH_WORKER_ENABLED=%s\nBN_CONNECTOR_EGRESS_ENABLED=%s\n' "$v" "$v"
      [ -z "${BN_CONNECTOR_EGRESS_CONFIG:-}" ] || printf 'BN_CONNECTOR_EGRESS_CONFIG=%s\n' "$BN_CONNECTOR_EGRESS_CONFIG"
    fi
  fi
  # Mission 45: the core worker runs the Guardian checks. Outside addresses are asked only with the two switches; the names
  # BN_ALERT_* are the settings of the alert receivers (chat, sender), taken from this shell only.
  if [ "$role" = core ]; then
    printf 'BN_BACKUP_DIR=%s\nBN_WATCHDOG_STATE=%s\n' "${BN_BACKUP_DIR:-$BACKUP_DIR}" "$WATCHDOG_STATE"
    for k in BN_BACKUP_METRICS_DIR BN_BACKUP_AWAY_SEND BN_GUARDIAN_CHECK_MINUTES BN_DESTINATION_CHECKS_ENABLED BN_PUBLIC_ORIGIN BN_MAX_RUNNING_RUNS \
             BN_RESERVED_URGENT_RUNS BN_HOLD_LOW_PRIORITY_MEMORY_PERCENT $(compgen -e BN_ALERT_ || true); do
      [ -z "${!k:-}" ] || printf '%s=%s\n' "$k" "${!k}"
    done
  fi
  # Mission 45 (PROPOSED ADR-0076): the core worker asks what a scheduled piece may cost, the generation worker orders it. The
  # marks an AI or CI session leaves in its programs go along, so that a worker it started can never spend money.
  if [ "$role" = core ] || [ "$role" = generation ]; then
    printf 'BN_CLIENT_SPENDING_ENABLED=%s\n' "${BN_CLIENT_SPENDING_ENABLED:-0}"
    [ "$role" = core ] && printf 'BN_GENERATION_WORKER_ENABLED=%s\n' "${BN_GENERATION_WORKER_ENABLED:-0}"
    for k in $AGENT_MARKS; do [ -z "${!k:-}" ] || printf '%s=1\n' "$k"; done
  fi
  if [ "$role" = core ] || [ "$role" = publisher ] || [ "$role" = generation ] || [ "$role" = research ]; then
    load_sandbox_env
    printf 'BN_PROTO_APP_PASSWORD=%s\nBN_PROTO_AUDIT_HMAC_KEY=%s\nBN_PROTO_AUDIT_KEY_ID=%s\n' \
      "$BN_SANDBOX_APP_PASSWORD" "$BN_SANDBOX_AUDIT_KEY" "$BN_SANDBOX_AUDIT_KEY_ID"
    # POSTGRES_PORT/host come from the compose file layer (read, never exported, so the guard sees no admin value).
    printf 'BN_COMPOSE_ENV_FILE=%s\nBN_SANDBOX_STATE_FILE=%s\nBN_MEDIA_STORE_DIR=%s\n' "$(compose_env)" "$STATE_FILE" \
      "${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}"
    [ "$role" = publisher ] || [ "$role" = research ] || printf 'BN_PRODUCTION_RUNS_DIR=%s\n' "$PRODUCTION_RUNS_DIR"  # the API reads the run artifacts the worker writes
  fi
}
# Runs a command in the role's clean environment.
with_worker_env() { # role cmd...
  local role="$1"; shift
  local -a envs=(); local l
  while IFS= read -r l; do [ -n "$l" ] && envs+=("$l"); done < <(worker_env_lines "$role")
  env -i "${envs[@]}" "$@"
}
cmd_workers() {
  require_dev "./dev.sh workers"
  local sub="${1:-status}" r p; [ $# -gt 0 ] && shift
  case "$sub" in
    check)
      p="$(py)"; local rc=0
      for r in $(worker_roles "${1:-all}"); do
        say "worker $r: role/environment guard (no network)"
        (cd "$BACKEND" && with_worker_env "$r" "$p" -m brain_nexus.workflows.worker_main check --role "$r") || rc=$?
      done; return $rc ;;
    start)
      p="$(py)"
      for r in $(worker_roles "${1:-all}"); do
        local port; port="$(worker_port "$r")"
        if curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:$port/livez"; then say "worker $r already serving on :$port (not restarted)"; continue; fi
        port_busy "$port" && die "port $port (worker $r health) is in use by another process (set BN_WORKER_${r^^}_PORT)"
        (cd "$BACKEND" && with_worker_env "$r" "$p" -m brain_nexus.workflows.worker_main check --role "$r" >/dev/null) \
          || die "worker $r refused by its role guard: ./dev.sh workers check $r (names only, never values)"
        if [ "$r" = media ] && [ "$(media_store_backend)" = cloudinary ]; then  # Mission 41 central (item 11); names only
          case " $(worker_env_lines media | cut -d= -f1 | tr '\n' ' ') " in
            *" CLOUDINARY_API_SECRET "*) say "worker media: Cloudinary store selected; scoped key pair from this shell (real calls still need the live activation and a database-issued grant)" ;;
            *) warn "worker media: BN_MEDIA_STORE_BACKEND=cloudinary without the scoped key pair in this shell (export BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts and CLOUDINARY_CLOUD_NAME/API_KEY/API_SECRET): Cloudinary media jobs will be refused (fail closed)" ;;
          esac
        fi
        mkdir -p "$RUN_DIR"
        ( cd "$BACKEND" && with_worker_env "$r" nohup "$p" -m brain_nexus.workflows.worker_main run --role "$r" \
            --health-port "$port" --status-file "$RUN_DIR/worker-$r.status.json" >"$RUN_DIR/worker-$r.log" 2>&1 </dev/null &
          echo $! >"$RUN_DIR/worker-$r.pid" )
        say "worker $r starting (log: .run/worker-$r.log)"
        wait_http "http://127.0.0.1:$port/readyz" 180 || die "worker $r did not become ready (Temporal reachable? see .run/worker-$r.log)"
        record_listener "worker-$r" "$port"
      done ;;
    stop)
      for r in $(worker_roles "${1:-all}") $([ "${1:-all}" = all ] && for r in publisher generation research; do [ -f "$RUN_DIR/worker-$r.pid" ] && echo "$r"; done); do stop_pidfile "worker-$r"; done ;;
    status)
      for r in core media publisher generation research; do
        local port body; port="$(worker_port "$r")"
        body="$(curl -s --max-time 3 "http://127.0.0.1:$port/status" 2>/dev/null || true)"
        if [ -n "$body" ]; then printf '  worker %-5s :%s  %s\n' "$r" "$port" "$body"
        else printf '  worker %-5s :%s  not running\n' "$r" "$port"; fi
      done
      say "API dispatch mode for ./dev.sh backend: $(dispatch_mode)" ;;
    *) die "usage: ./dev.sh workers start|stop|status|check [core|media|publisher|generation|research|all]" ;;
  esac
}
stop_pidfile() { # name -> stops the process recorded in .run/<name>.pid (listener tree on Windows)
  local f="$RUN_DIR/$1.pid" pid winpid
  [ -f "$f" ] || { say "$1 is not running (no .run/$1.pid)"; return 0; }
  read -r pid winpid <"$f" || true
  if [ -n "${winpid:-}" ] && command -v taskkill >/dev/null 2>&1; then
    taskkill //PID "$winpid" //T //F >/dev/null 2>&1 && say "stopped $1 (listener PID $winpid)" || say "$1 was not running"
  elif kill "$pid" 2>/dev/null; then say "stopped $1 (PID $pid; SIGTERM: in-flight activities drain)"
  else say "$1 (PID $pid) was not running"; fi
  rm -f "$f"
}

# ---- worktree setup (one lane per worktree; CLAUDE.md) ----
#   ./dev.sh worktree setup [MAIN_CHECKOUT]   backend .venv via uv (from the lockfile), frontend node_modules linked
#                                             from the main checkout (junction on Windows, symlink elsewhere)
main_checkout() { # -> path of the main checkout (parent of the shared .git directory)
  local common; common="$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || return 1
  dirname "$common"
}
cmd_worktree() {
  case "${1:-setup}" in
    setup)
      local main="${2:-}"; [ -n "$main" ] || main="$(main_checkout)" || die "not a git checkout"
      [ -d "$main/apps/frontend" ] || die "main checkout not found at $main"
      find_uv
      if [ -x "$BACKEND/.venv/Scripts/python.exe" ] || [ -x "$BACKEND/.venv/bin/python" ]; then say "backend .venv present"
      else say "backend: uv sync --frozen (uv: ${UV[*]})"; (cd "$BACKEND" && "${UV[@]}" sync --frozen); fi
      if [ -e "$FRONTEND/node_modules" ]; then say "frontend node_modules present"
      elif [ "$(cd "$main" && pwd)" = "$ROOT" ]; then die "this is the main checkout: run ./dev.sh setup"
      else
        [ -d "$main/apps/frontend/node_modules" ] || die "$main/apps/frontend/node_modules missing: run ./dev.sh setup in the main checkout first"
        if command -v cygpath >/dev/null 2>&1; then
          # cmd's mklink mis-parses quoted paths with spaces from Git Bash; PowerShell takes them as literals.
          local q="'" lp tp; lp="$(cygpath -w "$FRONTEND/node_modules")"; tp="$(cygpath -w "$main/apps/frontend/node_modules")"
          lp="${lp//$q/$q$q}"; tp="${tp//$q/$q$q}"  # PowerShell single-quoted literal: ' -> ''
          powershell.exe -NoProfile -NonInteractive -Command "New-Item -ItemType Junction -Path '$lp' -Target '$tp' | Out-Null" \
            || die "could not create the node_modules junction"
        else ln -s "$main/apps/frontend/node_modules" "$FRONTEND/node_modules"; fi
        say "frontend node_modules linked from $main (do not run npm install in this worktree: it would write through the link)"
      fi
      say "run tests on lane-specific ports, e.g. BN_CI_PG_PORT=55561 BN_CI_TEMPORAL_PORT=57561 ./dev.sh test backend;"
      say "BN_E2E_PORT=3221 BN_E2E_CONNECTED_PORT=3271 ./dev.sh test frontend" ;;
    *) die "usage: ./dev.sh worktree setup [MAIN_CHECKOUT]" ;;
  esac
}

# ---- self-test of the dev.sh helpers (no network, no docker, temp files only) ----
cmd_selftest() {
  local t fails=0 out miss_env="" n; t="$(mktemp -d)"; trap 'rm -rf "$t"' RETURN
  ok() { printf '  ok   %s\n' "$1"; }; bad() { printf '  FAIL %s\n' "$1"; fails=$((fails + 1)); }
  # 1. the real print-env shape (JSON values, not shell-quoted), CRLF line endings, comment
  printf '%s\r\n' '# dev IdP' 'BN_OIDC_ISSUER=http://127.0.0.1:8189' 'BN_OIDC_CLIENT_ID=bn-dev-console' \
    'BN_OIDC_REDIRECT_ALLOWLIST=["http://127.0.0.1:3100/auth/callback"]' \
    'BN_OIDC_ROLE_MAP={"bn-admin": ["admin"], "it'"'"'s": ["$(touch '"$t"'/pwned)"]}' >"$t/good.env"
  if out="$(parse_idp_env "$t/good.env" 2>&1)"; then ok "parses the literal print-env format (CRLF tolerated)"; else bad "good file refused: $out"; fi
  ( unset BN_OIDC_ROLE_MAP BN_OIDC_ISSUER BN_OIDC_CLIENT_ID BN_OIDC_REDIRECT_ALLOWLIST; BN_ENV=dev
    load_idp_env "$t/good.env" >/dev/null
    [ "$BN_OIDC_ROLE_MAP" = '{"bn-admin": ["admin"], "it'"'"'s": ["$(touch '"$t"'/pwned)"]}' ] \
      && [ "$BN_OIDC_REDIRECT_ALLOWLIST" = '["http://127.0.0.1:3100/auth/callback"]' ] ) \
    && ok "values exported byte-for-byte (quotes, \$( ), brackets kept literal)" || bad "values altered on load"
  [ ! -e "$t/pwned" ] && ok "no command substitution executed" || bad "command substitution executed"
  ( export BN_OIDC_CLIENT_ID=runtime-wins; BN_ENV=dev; load_idp_env "$t/good.env" >/dev/null; [ "$BN_OIDC_CLIENT_ID" = runtime-wins ] ) \
    && ok "runtime environment wins over the file" || bad "file overrode the runtime environment"
  ( BN_ENV=production; load_idp_env "$t/good.env" ) >/dev/null 2>&1 && bad "loaded with BN_ENV=production" || ok "refused with BN_ENV=production"
  ( BN_ENV=staging; load_idp_env "$t/good.env" ) >/dev/null 2>&1 && bad "loaded with BN_ENV=staging" || ok "refused with BN_ENV=staging"
  # Mission 45: nothing that starts or fills the local system runs in a shell that is set for a server, or is misspelt
  local word
  for n in Production staging prod; do
    for word in "cmd_up" "cmd_backend" "cmd_frontend" "cmd_sandbox init" "cmd_sandbox migrate" "cmd_demo init" "cmd_demo run" "cmd_demo clients" "cmd_workers start" "cmd_idp up" "cmd_idp seed"; do
      # nothing real is behind the names here, so that a guard that is gone is a failed check and not a started system
      out="$( ( BN_ENV="$n"; py() { echo false; }; for i in start_bg sandbox_db infra_ready compose create_sandbox_env with_backend_env cmd_infra port_busy; do eval "$i() { return 1; }"; done; $word ) 2>&1 || true)"
      case "$out" in *"development-only; refused with BN_ENV="*) ;; *) bad "$word ran with BN_ENV=$n"; miss_env=1 ;; esac
    done
  done
  [ -n "${miss_env:-}" ] || ok "up, backend, frontend, sandbox, demo, workers and idp are refused in a server's shell"
  local -a cases=(
    "unknown name|BN_OIDC_ISSUER=http://127.0.0.1:8189|BN_PROTO_DEV_TOKENS={}"
    "provider key name|BN_OIDC_ISSUER=http://127.0.0.1:8189|OPENAI_API_KEY=x"
    "duplicate name|BN_OIDC_ISSUER=http://127.0.0.1:8189|BN_OIDC_ISSUER=http://127.0.0.1:8190"
    "non-loopback issuer|BN_OIDC_ISSUER=https://idp.example.com"
    "missing issuer|BN_OIDC_CLIENT_ID=x"
    "line without =|BN_OIDC_ISSUER=http://127.0.0.1:8189|garbage"
    "export prefix (not the literal format)|export BN_OIDC_ISSUER=http://127.0.0.1:8189")
  local c desc i
  for c in "${cases[@]}"; do
    IFS='|' read -r -a parts <<<"$c"; desc="${parts[0]}"; : >"$t/bad.env"
    for ((i = 1; i < ${#parts[@]}; i++)); do printf '%s\n' "${parts[$i]}" >>"$t/bad.env"; done
    parse_idp_env "$t/bad.env" >/dev/null 2>&1 && bad "accepted: $desc" || ok "refuses $desc"
  done
  printf 'BN_OIDC_ISSUER=http://127.0.0.1:8189\nBN_OIDC_CLIENT_ID=a\001b\n' >"$t/ctl.env"
  parse_idp_env "$t/ctl.env" >/dev/null 2>&1 && bad "accepted a control character" || ok "refuses control characters"
  # 2. --export output round-trips through a shell
  local q; q="$(shell_quote 'a'"'"'b $(x) "c" [1]')"
  [ "$(bash -c "printf '%s' $q")" = 'a'"'"'b $(x) "c" [1]' ] && ok "shell_quote round-trips" || bad "shell_quote"
  # 3. dispatch mode parsing
  [ "$(BN_TEMPORAL_DISPATCH= dispatch_mode)" = inprocess ] && ok "default dispatch mode is inprocess" || bad "default dispatch mode"
  [ "$(BN_TEMPORAL_DISPATCH=QUEUE dispatch_mode)" = queue ] && ok "BN_TEMPORAL_DISPATCH=queue opt-in" || bad "queue opt-in"
  ( BN_TEMPORAL_DISPATCH=bogus dispatch_mode ) >/dev/null 2>&1 && bad "accepted a bogus dispatch mode" || ok "refuses a bogus dispatch mode"
  # 4. worker environments carry no credential and media gets no DB/audit setting
  printf 'BN_SANDBOX_APP_PASSWORD=p\nBN_SANDBOX_AUDIT_KEY=%s\nBN_SANDBOX_AUDIT_KEY_ID=sandbox-dev-x\nBN_SANDBOX_TOKEN=t\n' \
    "$(printf '0%.0s' $(seq 1 64))" >"$t/sandbox.env"
  printf 'POSTGRES_USER=u\nPOSTGRES_PASSWORD=p\n' >"$t/compose.env"
  local media core pub
  # Mission 44: the vault key reaches the publisher worker only, only from the shell and only when it is switched on
  pub="$(BN_PUBLISHER_WORKER_ENABLED=1 BN_YOUTUBE_TOKEN_KEY=k OPENAI_API_KEY=x SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines publisher | cut -d= -f1 | tr '\n' ' ')"
  case " $pub " in *" OPENAI_API_KEY "*|*" POSTGRES_"*|*" BN_PRODUCTION_RUNS_DIR "*) bad "publisher env holds something it must not" ;; *" BN_YOUTUBE_TOKEN_KEY "*) ok "publisher env: vault key from the shell, no provider or admin credential" ;; *) bad "publisher env lacks the vault key" ;; esac
  pub="$(BN_PUBLISHER_WORKER_ENABLED= BN_YOUTUBE_TOKEN_KEY=k SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines publisher)$(BN_PUBLISHER_WORKER_ENABLED=1 BN_YOUTUBE_TOKEN_KEY=k SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines core)$(BN_PUBLISHER_WORKER_ENABLED=1 BN_YOUTUBE_TOKEN_KEY=k SANDBOX_ENV="$t/sandbox.env" worker_env_lines media)"
  case "$pub" in *BN_YOUTUBE_TOKEN_KEY*) bad "the vault key reached a worker that must not have it" ;; *) ok "no vault key for core, media or a publisher that is off" ;; esac
  [ "$(worker_roles all)" = "core media" ] && ok "the publisher is never started by 'all'" || bad "'all' starts the publisher"
  # Mission 44: provider keys reach the generation worker only, and only when it is switched on
  pub="$(BN_GENERATION_WORKER_ENABLED=1 OPENAI_API_KEY=x BN_YOUTUBE_TOKEN_KEY=k SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines generation | tr '\n' ' ')"
  case " $pub " in *" BN_YOUTUBE_TOKEN_KEY="*|*" POSTGRES_"*|*" BN_PROVIDER_REAL_ENABLED=0 "*) bad "generation env holds something it must not" ;; *" OPENAI_API_KEY="*) ok "generation env: provider keys, no vault or admin credential" ;; *) bad "generation env lacks the provider key" ;; esac
  pub="$(BN_GENERATION_WORKER_ENABLED= OPENAI_API_KEY=x SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines generation; for r in core media publisher; do BN_GENERATION_WORKER_ENABLED=1 OPENAI_API_KEY=x SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines "$r"; done)"
  case "$pub" in *OPENAI_API_KEY*|*BN_PROVIDER_REAL_ENABLED=1*) bad "a provider key reached a worker that must not have it" ;; *) ok "no provider key for core, media, publisher or a generation worker that is off" ;; esac
  # Mission 48: the research worker has the way out and no key; core only learns that the collection is handed over
  pub="$(BN_RESEARCH_COLLECTION=1 BN_MEDIA_STORE_BACKEND=cloudinary BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts CLOUDINARY_API_SECRET=c OPENAI_API_KEY=x BN_YOUTUBE_TOKEN_KEY=k SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines research | tr '\n' ' ')"
  case " $pub " in *_API_KEY=*|*" BN_YOUTUBE_TOKEN_KEY="*|*" POSTGRES_"*|*CLOUDINARY*|*" BN_PROVIDER_REAL_ENABLED=1 "*) bad "research env holds something it must not" ;; *" BN_RESEARCH_WORKER_ENABLED=1 BN_CONNECTOR_EGRESS_ENABLED=1 "*) ok "research env: the way out, no key" ;; *) bad "research env lacks its switches" ;; esac
  pub="$(BN_RESEARCH_COLLECTION= SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines research; for r in core media publisher generation; do BN_RESEARCH_COLLECTION=1 SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines "$r"; done)"
  case "$pub" in *BN_CONNECTOR_EGRESS_ENABLED=1*|*BN_RESEARCH_WORKER_ENABLED=1*) bad "a worker other than research got the way out" ;; *) ok "no way out for core, media, publisher, generation or a research worker that is off" ;; esac
  media="$(OPENAI_API_KEY=x HEYGEN_API_KEY=y BN_PROTO_DEV_TOKENS=z SANDBOX_ENV="$t/sandbox.env" worker_env_lines media | cut -d= -f1 | tr '\n' ' ')"
  core="$(OPENAI_API_KEY=x SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines core | cut -d= -f1 | tr '\n' ' ')"
  case " $media $core " in *" OPENAI_API_KEY "*|*" HEYGEN_API_KEY "*|*" BN_PROTO_DEV_TOKENS "*|*" POSTGRES_"*) bad "credential leaked into a worker env" ;; *) ok "no provider/dev/admin credential reaches a worker env" ;; esac
  case " $media " in *" BN_PROTO_APP_PASSWORD "*|*" BN_PROTO_AUDIT_HMAC_KEY "*|*" BN_COMPOSE_ENV_FILE "*) bad "media env holds DB/audit settings" ;; *) ok "media env holds no DB or audit setting" ;; esac
  case " $core " in *" BN_PROTO_APP_PASSWORD "*) ok "core env gets the sandbox app role" ;; *) bad "core env lacks the app role" ;; esac
  case " $media " in *" BN_CONFIG_FILES "*) ok "workers never read the root .env (BN_CONFIG_FILES=0)" ;; *) bad "BN_CONFIG_FILES missing" ;; esac
  case " $media " in *" BN_MEDIA_STORE_DIR "*) ok "media env gets the shared media volume (BN_MEDIA_STORE_DIR)" ;; *) bad "media env lacks BN_MEDIA_STORE_DIR" ;; esac
  # production-run artifacts: durable folder for the core worker (never the OS temp folder), not needed by media; backed up
  case " $core " in *" BN_PRODUCTION_RUNS_DIR "*) ok "core env gets the durable production-runs folder" ;; *) bad "core env lacks BN_PRODUCTION_RUNS_DIR" ;; esac
  case " $media " in *" BN_PRODUCTION_RUNS_DIR "*) bad "media env holds the production-runs folder" ;; *) ok "media env does not hold the production-runs folder" ;; esac
  mkdir -p "$t/runs/r1" "$t/none" "$t/bk"; printf x >"$t/runs/r1/a.txt"
  archive_media "$t/runs" "$t/bk" production_runs && [ "$(tar -xzOf "$t/bk/production_runs.tar.gz" ./r1/a.txt)" = x ] \
    && ok "backup archives the production runs" || bad "backup did not archive the production runs"
  archive_media "$t/none" "$t/bk" empty && [ ! -e "$t/bk/empty.tar.gz" ] && ok "backup skips an empty media folder" || bad "empty media folder"
  # Mission 41 central (item 11): the Cloudinary key pair is opt-in, scoped, media-only and never read from the root .env
  local cm cc n miss=0
  cm="$(CLOUDINARY_CLOUD_NAME=c CLOUDINARY_API_KEY=k CLOUDINARY_API_SECRET=s BN_MEDIA_STORE_BACKEND=local SANDBOX_ENV="$t/sandbox.env" worker_env_lines media | cut -d= -f1 | tr '\n' ' ')"
  case " $cm " in *" CLOUDINARY_"*|*" BN_MEDIA_STORE_BACKEND "*) bad "Cloudinary settings reached the media env without the Cloudinary backend" ;; *) ok "no Cloudinary setting reaches a worker unless the Cloudinary backend is selected" ;; esac
  cm="$(CLOUDINARY_CLOUD_NAME=c CLOUDINARY_API_KEY=k CLOUDINARY_API_SECRET=s BN_MEDIA_STORE_BACKEND=cloudinary BN_MEDIA_ARTIFACT_STORE_SCOPE=none SANDBOX_ENV="$t/sandbox.env" worker_env_lines media | cut -d= -f1 | tr '\n' ' ')"
  case " $cm " in *" CLOUDINARY_"*) bad "Cloudinary key pair reached the media env without the media-artifacts scope" ;; *" BN_MEDIA_STORE_BACKEND "*) ok "Cloudinary backend without the media-artifacts scope: selection passed, key pair withheld" ;; *) bad "Cloudinary selection not passed to the media worker" ;; esac
  cm="$(CLOUDINARY_CLOUD_NAME=c CLOUDINARY_API_KEY=k CLOUDINARY_API_SECRET=s BN_MEDIA_STORE_BACKEND=cloudinary BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts SANDBOX_ENV="$t/sandbox.env" worker_env_lines media | cut -d= -f1 | tr '\n' ' ')"
  for n in CLOUDINARY_CLOUD_NAME CLOUDINARY_API_KEY CLOUDINARY_API_SECRET; do case " $cm " in *" $n "*) ;; *) miss=1 ;; esac; done
  [ "$miss" = 0 ] && ok "scoped Cloudinary backend: the media worker gets the key pair from the shell" || bad "scoped Cloudinary backend: media env lacks the key pair"
  cc="$(CLOUDINARY_CLOUD_NAME=c CLOUDINARY_API_KEY=k CLOUDINARY_API_SECRET=s BN_MEDIA_STORE_BACKEND=cloudinary BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" worker_env_lines core | cut -d= -f1 | tr '\n' ' ')"
  case " $cc " in *" CLOUDINARY_"*) bad "Cloudinary key pair reached the core worker" ;; *" BN_MEDIA_STORE_BACKEND "*) ok "core worker: Cloudinary selection only (credential-free index view), never the key pair" ;; *) bad "core worker lacks the Cloudinary selection" ;; esac
  cm="$(CLOUDINARY_CLOUD_NAME= CLOUDINARY_API_KEY= CLOUDINARY_API_SECRET= BN_MEDIA_STORE_BACKEND=cloudinary BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts SANDBOX_ENV="$t/sandbox.env" worker_env_lines media | cut -d= -f1 | tr '\n' ' ')"
  case " $cm " in *" CLOUDINARY_"*) bad "Cloudinary key pair taken from outside the shell environment" ;; *) ok "the Cloudinary key pair is never read from the root .env (shell environment only)" ;; esac
  # Mission 44 (D-55): what a program started through winpty really receives. env.exe of Git Bash translates nothing either.
  if command -v cygpath >/dev/null 2>&1; then
    out="$(SANDBOX_ENV="$t/sandbox.env" BN_COMPOSE_ENV_FILE="$t/compose.env" BN_MEDIA_STORE_DIR="$t" with_backend_env env | grep -E '^(PYTHONPATH|BN_[A-Z_]+)=/' | cut -d= -f1 | tr '\n' ' ' || true)"
    [ -z "$out" ] && ok "interactive commands get Windows paths (settings file, media, runs)" || bad "untranslated paths reach an interactive command: $out"
  fi
  # Mission 45: packages older than the code are named; `up` checks them before it migrates and starts the workers in every mode
  # Tried with a package that really is installed, on the Python of the backend or, where none is set up (CI), on any other.
  local bp="" have; have="$(py 2>/dev/null)" || have=""
  for n in "$have" python3 python; do [ -n "$n" ] && "$n" -I -c 'import tomllib' >/dev/null 2>&1 && { bp="$n"; break; }; done
  cm="$([ -z "$bp" ] || "$bp" -I -c 'from importlib.metadata import distributions as d; print(*next((x.metadata["Name"], x.version) for x in d() if x.metadata["Name"]))' | tr -d '\r' || true)"
  if [ -z "$cm" ]; then bad "no Python 3.11+ with an installed package: the package check could not be tried"; else
    mkdir -p "$t/be"; printf '[project]\ndependencies = ["%s[extra]==0.0.0.1", "bn-not-there==1.0", "loose>=1"]\n' "${cm% *}" >"$t/be/pyproject.toml"
    out="$( ( BACKEND="$t/be"; py() { echo "$bp"; }; backend_packages ) 2>&1 || true)"
    case "$out" in *"${cm% *}[extra] (${cm#* })"*"bn-not-there (missing)"*"setup backend"*) ok "packages that do not fit the code are named" ;; *) bad "packages that do not fit were not named: $out" ;; esac
    printf '[project]\ndependencies = ["%s==%s"]\n' "${cm% *}" "${cm#* }" >"$t/be/pyproject.toml"
    ( BACKEND="$t/be"; py() { echo "$bp"; }; backend_packages ) >/dev/null 2>&1 && ok "a package that fits is accepted" || bad "a package that fits was refused"
  fi
  ( BACKEND="$t/none"; backend_packages ) >/dev/null 2>&1 && bad "a backend that is not installed counts as fitting" || ok "a backend that is not installed is refused"
  if [ -n "$have" ]; then ( backend_packages ) >/dev/null 2>&1 && ok "the installed packages fit the code" || bad "the installed packages do not fit the code: ./dev.sh setup backend"
  else printf '  --   %s\n' "the backend is not installed here: its own packages were not compared"; fi
  out="$(declare -f cmd_up | tr '\n' ' ')"
  case "$out" in *backend_packages*"sandbox_db migrate"*"cmd_workers start all"*cmd_backend*) ok "up: packages, migration, workers, then the server" ;; *) bad "up does not start in the right order" ;; esac
  # a backup goes back only with the name of the database and a real backup; both refusals come before anything is touched
  ( restore_sandbox 20260101T000000Z ) >/dev/null 2>&1 && bad "restore without the confirmation" || ok "restore asks for the name of the database"
  ( BACKUP_DIR="$t/none"; restore_sandbox 20260101T000000Z --confirm "$SANDBOX_DB" ) >/dev/null 2>&1 && bad "restore from a backup that is not there" || ok "restore refuses a backup that is not there"
  # 5. port check sees non-HTTP listeners as busy only when something listens: a closed high port is free
  port_busy 1 && bad "port 1 reported busy" || ok "closed port reported free"
  [ "$fails" -eq 0 ] || die "selftest: $fails failure(s)"
  say "selftest: all checks passed"
}
# ---- end Mission 38 lane H ----
# ---- Batch 8 lane D: development-only loopback OIDC provider (opt-in; default sandbox behaviour unchanged) ----
#   ./dev.sh idp up|stop|status|env|seed   synthetic users, no passwords, 127.0.0.1 only, refused in staging/production
#   `idp up` also writes .run/idp.env; `./dev.sh backend`/`up` load it while the IdP is up (Mission 38 lane H).
#   `./dev.sh idp env` prints the literal lines (root .env format); `--export` prints shell-quoted `export` lines
#   (eval "$(./dev.sh idp env --export)"); `--check` validates .run/idp.env. Development only.
#   `./dev.sh idp seed` grants the synthetic users memberships in bn_sandbox_dev (needs migration 0017).
IDP_PORT="${BN_DEV_IDP_PORT:-8189}"
cmd_idp() {
  local p; p="$(py)"
  case "${1:-status}" in up|env|seed) require_dev "./dev.sh idp $1" ;; esac
  local idp_args=(-I "$BACKEND/scripts/dev_oidc_provider.py" --host 127.0.0.1 --port "$IDP_PORT"
    --redirect-uri "http://127.0.0.1:$FRONTEND_PORT/auth/callback"
    --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/session" --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/admin")
  case "${1:-status}" in
    up)
      port_busy "$IDP_PORT" && die "port $IDP_PORT is already in use"
      start_bg dev-idp "$BACKEND" "$p" -I scripts/dev_oidc_provider.py --host 127.0.0.1 --port "$IDP_PORT" \
        --redirect-uri "http://127.0.0.1:$FRONTEND_PORT/auth/callback" \
        --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/session" --post-logout-uri "http://127.0.0.1:$FRONTEND_PORT/admin"
      wait_http "http://127.0.0.1:$IDP_PORT/.well-known/openid-configuration" 60 || die "dev IdP did not start; see .run/dev-idp.log"
      record_listener dev-idp "$IDP_PORT"
      write_idp_env "$p" "${idp_args[@]}" --print-env
      say "dev IdP backend settings written to ${IDP_ENV_FILE#"$ROOT"/}; ./dev.sh backend loads them while the IdP is up"
      say "(restart a running backend: ./dev.sh stop && ./dev.sh up; or eval \"\$(./dev.sh idp env --export)\")" ;;
    stop)
      local f="$RUN_DIR/dev-idp.pid" pid winpid
      [ -f "$f" ] || { say "dev IdP is not running"; return 0; }
      read -r pid winpid <"$f" || true
      if [ -n "${winpid:-}" ] && command -v taskkill >/dev/null 2>&1; then taskkill //PID "$winpid" //T //F >/dev/null 2>&1 || true
      else kill "$pid" 2>/dev/null || true; fi
      rm -f "$f" "$IDP_ENV_FILE"; say "dev IdP stopped (${IDP_ENV_FILE#"$ROOT"/} removed)" ;;
    status)
      if curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:$IDP_PORT/.well-known/openid-configuration"; then
        say "dev IdP up at http://127.0.0.1:$IDP_PORT (DEVELOPMENT ONLY, synthetic users)"
      else say "dev IdP not running (./dev.sh idp up)"; fi
      curl -s --max-time 5 "http://127.0.0.1:$BACKEND_PORT/auth/v1/readiness" 2>/dev/null | sed 's/^/  backend readiness: /' || true
      echo ;;
    env)
      case "${2:-}" in
        '') "$p" "${idp_args[@]}" --print-env ;;
        --export)
          local tmp k v; tmp="$(mktemp)"; "$p" "${idp_args[@]}" --print-env >"$tmp"
          parse_idp_env "$tmp" | while IFS=$'\t' read -r k v; do printf 'export %s=%s\n' "$k" "$(shell_quote "$v")"; done
          rm -f "$tmp" ;;
        --check) parse_idp_env "$IDP_ENV_FILE" >/dev/null && say "${IDP_ENV_FILE#"$ROOT"/}: valid dev IdP env (names: $(cut -d= -f1 "$IDP_ENV_FILE" | tr -d '\r' | grep -v '^#' | tr '\n' ' '))" ;;
        *) die "usage: ./dev.sh idp env [--export|--check]" ;;
      esac ;;
    seed) with_backend_env "$p" scripts/dev_identity_seed.py --issuer "http://127.0.0.1:$IDP_PORT" "${@:2}" ;;
    *) die "usage: ./dev.sh idp up|stop|status|env|seed" ;;
  esac
}
[ "${1:-}" = idp ] && { shift; cmd_idp "$@"; exit $?; }
# ---- end Batch 8 lane D ----

# ---- Mission 40 recovery: the EXPERIMENTAL WhatsApp gateway (apps/whatsapp-gateway), FAKE engines only ----------
#   ./dev.sh wa up       start it on 127.0.0.1:$BN_WA_GATEWAY_PORT (default 47811), fake mode, detached (nohup)
#   ./dev.sh wa status   signed GET /v1/health (every gateway route is HMAC-signed, health included)
#   ./dev.sh wa stop
# Secrets: .local/wa-gateway.env (git-ignored, generated once, 0600, never printed). Real mode is never started here:
# the child environment forces BN_WA_ENGINE_MODE=fake and drops BN_WHATSAPP_GATEWAY_ENABLED / BN_PROVIDER_REAL_ENABLED,
# and the sandbox backend keeps its mock transport (it only talks to a gateway when both of those flags are 1).
WA_PORT="${BN_WA_GATEWAY_PORT:-47811}"
WA_ENV_FILE="$LOCAL_DIR/wa-gateway.env"
WA_DIR="$ROOT/apps/whatsapp-gateway"
ensure_wa_env() {
  [ -f "$WA_ENV_FILE" ] && return 0
  mkdir -p "$LOCAL_DIR"
  local p; p="$(py)"
  (umask 077; "$p" -I -c '
import secrets, sys
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as f:
    f.write("BN_WA_GATEWAY_SECRET=" + secrets.token_urlsafe(48) + "\n")
    f.write("BN_WA_SESSION_KEY=" + secrets.token_hex(32) + "\n")' "$WA_ENV_FILE")
  say "generated ${WA_ENV_FILE#"$ROOT"/} (values not shown)"
}
wa_env_value() { grep -E "^$1=" "$WA_ENV_FILE" | head -1 | cut -d= -f2- | tr -d '\r'; }
wa_health() { # prints the gateway health JSON (no secret), exit 1 when it does not answer
  local p; p="$(py)"
  "$p" -I -c '
import json, sys, urllib.request
sys.path.insert(0, sys.argv[1])
from brain_nexus.publishing.whatsapp.signing import signed_headers
secret = ""
for line in open(sys.argv[2], encoding="utf-8"):
    if line.startswith("BN_WA_GATEWAY_SECRET="):
        secret = line.split("=", 1)[1].strip()
req = urllib.request.Request("http://127.0.0.1:" + sys.argv[3] + "/v1/health", method="GET",
                             headers=signed_headers(secret.encode("utf-8"), "GET", "/v1/health", b""))
try:
    with urllib.request.urlopen(req, timeout=5) as r:
        print(json.dumps(json.loads(r.read()), sort_keys=True))
except Exception as e:
    print("gateway health unavailable: " + type(e).__name__, file=sys.stderr)
    sys.exit(1)' "$BACKEND/src" "$WA_ENV_FILE" "$WA_PORT"
}
cmd_wa() {
  case "${1:-status}" in
    up)
      require_dev "./dev.sh wa up"
      port_busy "$WA_PORT" && die "port $WA_PORT is already in use"
      [ -d "$WA_DIR/node_modules" ] || die "apps/whatsapp-gateway has no node_modules (PUPPETEER_SKIP_DOWNLOAD=1 npm ci there)"
      ensure_wa_env
      mkdir -p "$LOCAL_DIR/whatsapp-gateway"
      ( unset BN_WHATSAPP_GATEWAY_ENABLED BN_PROVIDER_REAL_ENABLED
        export BN_ENV=dev BN_WA_ENGINE_MODE=fake BN_WA_GATEWAY_PORT="$WA_PORT" BN_WA_DATA_DIR="$LOCAL_DIR/whatsapp-gateway"
        export BN_WA_GATEWAY_SECRET; BN_WA_GATEWAY_SECRET="$(wa_env_value BN_WA_GATEWAY_SECRET)"
        export BN_WA_SESSION_KEY; BN_WA_SESSION_KEY="$(wa_env_value BN_WA_SESSION_KEY)"
        start_bg wa-gateway "$WA_DIR" node src/main.ts )
      local i; for i in $(seq 1 20); do wa_health >/dev/null 2>&1 && break; sleep 1; done
      wa_health >/dev/null 2>&1 || die "WhatsApp gateway did not answer a signed health check; see .run/wa-gateway.log"
      record_listener wa-gateway "$WA_PORT"
      say "WhatsApp gateway (EXPERIMENTAL, FAKE engines, loopback only) up on 127.0.0.1:$WA_PORT" ;;
    status)
      [ -f "$WA_ENV_FILE" ] || { say "WhatsApp gateway never started here (./dev.sh wa up)"; return 0; }
      if out="$(wa_health 2>/dev/null)"; then say "WhatsApp gateway up on 127.0.0.1:$WA_PORT: $out"
      else say "WhatsApp gateway not running on 127.0.0.1:$WA_PORT (./dev.sh wa up)"; fi ;;
    stop)
      local f="$RUN_DIR/wa-gateway.pid" pid winpid
      [ -f "$f" ] || { say "WhatsApp gateway is not running"; return 0; }
      read -r pid winpid <"$f" || true
      if [ -n "${winpid:-}" ] && command -v taskkill >/dev/null 2>&1; then taskkill //PID "$winpid" //T //F >/dev/null 2>&1 || true
      else kill "$pid" 2>/dev/null || true; fi
      rm -f "$f"; say "WhatsApp gateway stopped" ;;
    *) die "usage: ./dev.sh wa up|status|stop" ;;
  esac
}
[ "${1:-}" = wa ] && { shift; cmd_wa "$@"; exit $?; }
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
# ---- Mission 39 lane E: ElevenLabs narration (P07; ships disabled; never spends from here) ----
# ./dev.sh elevenlabs readiness [--db] | estimate --chars N [--language en|hi] [--usd-per-1k X] | prepare-config [--force]
# ./dev.sh elevenlabs voice-check [--language en|hi]   HUMAN ONLY: free read-only voice/model API reads
# ./dev.sh elevenlabs owner-verify|authorize|billing-approve|go|reconcile ...   HUMAN ONLY (same guarded CLI as openai)
# ./dev.sh elevenlabs revoke|kill|status ...
cmd_elevenlabs() {
  local p; p="$(py)"
  case "${1:-readiness}" in
    readiness|estimate|prepare-config) with_backend_env "$p" scripts/elevenlabs_tool.py "$@" ;;
    voice-check|owner-verify|authorize|billing-approve|go|reconcile)
      local script=scripts/openai_activation.py; local pre=(--provider elevenlabs)
      [ "$1" = voice-check ] && { script=scripts/elevenlabs_tool.py; pre=(); }
      if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then
        with_backend_env winpty "$p" "$script" "${pre[@]}" "$@"
      else
        with_backend_env "$p" "$script" "${pre[@]}" "$@"
      fi ;;
    revoke|kill|status) with_backend_env "$p" scripts/openai_activation.py --provider elevenlabs "$@" ;;
    *) die "usage: ./dev.sh elevenlabs readiness [--db]|estimate|prepare-config|voice-check|owner-verify|authorize|billing-approve|go|reconcile|revoke|kill|status" ;;
  esac
}
[ "${1:-}" = elevenlabs ] && { shift; cmd_elevenlabs "$@"; exit $?; }
# ---- end ElevenLabs lane ----
# ---- Mission 41 lane B: Cloudinary media store (OP-12; ships disabled; nothing here uploads) ----
# ./dev.sh cloudinary readiness [--db] | prepare-config --tenant T [--force] | plan --tenant T --brand B
# ./dev.sh cloudinary owner-verify|authorize|billing-approve|go --tenant T ...   HUMAN ONLY (guarded activation CLI)
# ./dev.sh cloudinary revoke|kill|status [--tenant T] ...
# ./dev.sh cloudinary grant --tenant T [--write-tickets N] | release-grant | usage-sync   (database only, no request)
# ./dev.sh cloudinary check | reconcile --tenant T | purge ...   HUMAN ONLY (Admin API, interactive terminal)
cmd_cloudinary() {
  local p; p="$(py)"
  local sub="${1:-readiness}"; [ $# -gt 0 ] && shift
  case "$sub" in
    readiness|prepare-config|plan|grant|release-grant|usage-sync) with_backend_env "$p" scripts/cloudinary_tool.py "$sub" "$@" ;;
    check|reconcile|purge)
      if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then
        with_backend_env winpty "$p" scripts/cloudinary_tool.py "$sub" "$@"
      else
        with_backend_env "$p" scripts/cloudinary_tool.py "$sub" "$@"
      fi ;;
    owner-verify|authorize|billing-approve|go|revoke|kill|status)
      # the activation CLI takes --tenant before the subcommand
      local -a rest=() tenant=()
      while [ $# -gt 0 ]; do
        if [ "$1" = --tenant ] && [ $# -gt 1 ]; then tenant=(--tenant "$2"); shift 2; else rest+=("$1"); shift; fi
      done
      local -a cmd=("$p" scripts/openai_activation.py --provider cloudinary ${tenant[@]+"${tenant[@]}"} "$sub" ${rest[@]+"${rest[@]}"})
      if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then
        with_backend_env winpty "${cmd[@]}"
      else
        with_backend_env "${cmd[@]}"
      fi ;;
    *) die "usage: ./dev.sh cloudinary readiness [--db]|prepare-config|plan|grant|release-grant|usage-sync|check|reconcile|purge|owner-verify|authorize|billing-approve|go|revoke|kill|status" ;;
  esac
}
[ "${1:-}" = cloudinary ] && { shift; cmd_cloudinary "$@"; exit $?; }
# ---- end Cloudinary lane ----
# ---- Mission 41 Lane E (operator-approved beyond RC4): real-provider benchmark (OP-11, OP-13, OP-16) ----
# ./dev.sh benchmark plan [--stage smoke|full] [--mode live|mock]   max cost per operation (offline: no DB, no network)
# ./dev.sh benchmark readiness [--check]   provider readiness matrix -> docs/sandbox/M41_PROVIDER_READINESS.json
# ./dev.sh benchmark run --tenant T --brand B [--stage smoke|full] [--seed-synthetic-brand] [--out FILE]
#                                          mock providers by default (every output synthetic: true)
# ./dev.sh benchmark run --mode live ...   HUMAN ONLY: interactive terminal; every activation record, approved cap
#                                          and remaining budget is checked before anything is submitted
# ./dev.sh benchmark status --tenant T --brand B [--run-id ID] [--evidence]
# ./dev.sh benchmark clip ...              HUMAN ONLY: one missing presenter clip for a finished film (activate-benchmark
#                                          --missing-clip prints the whole line)
cmd_benchmark() {
  local p; p="$(py)"
  local sub="${1:-plan}"; [ $# -gt 0 ] && shift
  case "$sub" in
    # offline (no database, no network): no sandbox environment needed
    plan) ( cd "$BACKEND" && PYTHONPATH="$BACKEND/src" "$p" scripts/benchmark_m41.py plan "$@" ) ;;
    readiness) ( cd "$BACKEND" && PYTHONPATH="$BACKEND/src" "$p" scripts/m41_provider_readiness.py "$@" ) ;;
    run|status|clip)
      sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
      # the store the API reads, so that the finished files are seen in the dashboards
      export BN_MEDIA_STORE_DIR="${BN_MEDIA_STORE_DIR:-$MEDIA_STORE_DIR}"; mkdir -p "$BN_MEDIA_STORE_DIR" "$PRODUCTION_RUNS_DIR"
      if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then
        with_backend_env winpty "$p" scripts/benchmark_m41.py "$sub" --allow-persistent-sandbox "$@"
      else
        with_backend_env "$p" scripts/benchmark_m41.py "$sub" --allow-persistent-sandbox "$@"
      fi ;;
    *) die "usage: ./dev.sh benchmark plan|readiness|run|status|clip ... (see the Lane E comment block in dev.sh)" ;;
  esac
}
[ "${1:-}" = benchmark ] && { shift; cmd_benchmark "$@"; exit $?; }
# ---- Mission 45 (TR20-03): one launch run on a named state, kept as one bundle of evidence. No provider, no GO, ends held ----
cmd_launch_run() {
  local p; p="$(py)"
  sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
  with_backend_env "$p" scripts/launch_run.py --allow-persistent-sandbox "$@"
}
[ "${1:-}" = launch-run ] && { shift; cmd_launch_run "$@"; exit $?; }
# ---- end Mission 41 Lane E ----
# ---- Mission 44 (operator-approved beyond RC4): one guided command for the real benchmark (OP-11) ----
# ./dev.sh activate-benchmark --new             the empty approval file -> .local/benchmark_approval.json
# ./dev.sh activate-benchmark --read-accounts   HUMAN ONLY, free reads: plans, voices, stock avatars, HeyGen's prices
# ./dev.sh activate-benchmark --presenters      offline: the three recommended presenters from the last reading
# ./dev.sh activate-benchmark --previews        offline: a local page with the pictures, to choose a presenter
#   --root PATH  with one of these three, from a worktree: the .env and .local of the main project are used, not copied
# ./dev.sh activate-benchmark --check           offline, read-only: everything that is missing, and the highest cost
# ./dev.sh activate-benchmark --again D01,D06   HUMAN ONLY: make finished pieces anew (paid again); without it they are used again
# ./dev.sh activate-benchmark --missing-clip FILM --scene u02 --show            reads only: scene, seconds, prices, wallet
# ./dev.sh activate-benchmark --missing-clip FILM --scene u02 --most-usd 0.90   HUMAN ONLY: one typed sentence for this one clip
# ./dev.sh activate-benchmark --stop            anyone, at any time: stop all paid orders of the client now
# ./dev.sh activate-benchmark [--stage smoke|full]   HUMAN ONLY: one typed sentence of the owner (mode development), or
#                                               every decision of the three people (mode staging)
person_python() {  # Git Bash hides the terminal from Windows Python: winpty gives it back
  if [ -t 0 ] && [ -t 1 ] && [ -n "${MSYSTEM:-}" ] && command -v winpty >/dev/null 2>&1; then winpty "$@"; else "$@"; fi
}
cmd_activate_benchmark() {
  local p; p="$(py)"
  case " $* " in
    # no database needed
    *" --check "*|*" --new "*|*" --presenters "*|*" --previews "*|*" --help "*|*" -h "*)
      ( cd "$BACKEND" && PYTHONPATH="$BACKEND/src" "$p" scripts/activate_benchmark.py "$@" ); return ;;
    *" --read-accounts "*)  # a real terminal: a person runs it; with the database the lists go into the studio at once
      case " $* " in *" --root "*) ;; *) if sandbox_db require >/dev/null 2>&1; then
        with_backend_env person_python "$p" scripts/activate_benchmark.py "$@"; return; fi ;; esac
      ( export PYTHONPATH="$BACKEND/src"; native_env_paths; cd "$BACKEND" && person_python "$p" scripts/activate_benchmark.py "$@" ); return ;;
    *) sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)" ;;
  esac
  with_backend_env person_python "$p" scripts/activate_benchmark.py "$@"
}
[ "${1:-}" = activate-benchmark ] && { shift; cmd_activate_benchmark "$@"; exit $?; }
# ---- end Mission 44 ----

# ---- Mission 45 (PROPOSED ADR-0076): the code with which a person allows or starts paid work on the pages. HUMAN ONLY; it
# spends nothing. ./dev.sh paid-starts code --client <id> --person <id> --name "First Last" (the page shows the whole line)
if [ "${1:-}" = paid-starts ]; then
  shift; p="$(py)"
  sandbox_db require || die "sandbox database not ready (./dev.sh sandbox init, or ./dev.sh up)"
  with_backend_env person_python "$p" scripts/paid_starts.py "$@"; exit $?
fi
# ---- end Mission 45 ----

# Mission 39 lane I: supply-chain inventory. Offline lockfile SBOMs + licence policy (exit 1 on a flagged runtime
# licence), then optional image SBOMs through the digest-pinned Trivy (tools/ci/image_sbom.sh). Never deploys/pushes.
if [ "${1:-}" = sbom ]; then
  shift
  sha="$(git -C "$ROOT" rev-parse --short HEAD)"; src=0
  "$(py)" -I "$ROOT/tools/ci/sbom.py" --out "$ROOT/.local/sbom/$sha" --summary "$ROOT/docs/operations/SBOM_SUMMARY.md" || src=$?
  if [ $# -gt 0 ]; then BN_SBOM_OUT="$ROOT/.local/sbom/$sha/images" bash "$ROOT/tools/ci/image_sbom.sh" "$@" || src=1; fi
  exit $src
fi
# ---- end Mission 39 lane I ----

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
  setup) shift; cmd_setup "$@" ;;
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
  sandbox-db) shift; sandbox_db "$@" ;;
  workers) shift; cmd_workers "$@" ;;     # Mission 38 lane H
  worktree) shift; cmd_worktree "$@" ;;   # Mission 38 lane H
  selftest) cmd_selftest ;;               # Mission 38 lane H   # low-level passthrough to apps/backend/scripts/sandbox_db.py
  stop) cmd_stop ;;
  demo) shift; cmd_demo "$@" ;;   # Batch 8 lane F
  help|-h|--help) sed -n '2,/^set -euo pipefail/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//' ;;
  openai) shift; cmd_openai "$@" ;;   # Batch 8 lane A
  *) die "unknown command: $1 (see ./dev.sh help)" ;;
esac
