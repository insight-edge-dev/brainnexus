#!/usr/bin/env bash
# Start the PROTOTYPE sandbox stack on localhost:
#   backend  http://127.0.0.1:8000  (FastAPI, /sandbox/v1, synthetic data, mock providers)
#   frontend http://127.0.0.1:3100  (Next.js, Connected Sandbox Mode by default)
# Ephemeral dev tokens/keys are generated in memory; nothing is written to the repo.
# Requires: dev stack up (Postgres/Temporal/Garage), backend .venv ready, frontend deps + build.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTEND_DIR="${BN_FRONTEND_DIR:-$(cd "$BACKEND_DIR/../frontend" 2>/dev/null && pwd || true)}"
if [ -z "$FRONTEND_DIR" ] || [ ! -d "$FRONTEND_DIR" ]; then
  echo "Set BN_FRONTEND_DIR to the frontend prototype directory." >&2
  exit 1
fi

PY="$BACKEND_DIR/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="$BACKEND_DIR/.venv/bin/python"
[ -x "$PY" ] || PY="python"

export BN_ENV="dev"
export BN_PROTO_APP_PASSWORD="${BN_SANDBOX_APP_PASSWORD:-$("$PY" -c 'import secrets; print(secrets.token_urlsafe(24))')}"
export BN_PROTO_AUDIT_HMAC_KEY="${BN_SANDBOX_AUDIT_KEY:-$("$PY" -c 'import secrets; print(secrets.token_hex(32))')}"
TOKEN="${BN_SANDBOX_TOKEN:-$("$PY" -c 'import secrets; print(secrets.token_urlsafe(32))')}"
export BN_PROTO_DEV_TOKENS="$("$PY" -c 'import json,sys; print(json.dumps({sys.argv[1]: {"actor_id":"sandbox-operator","roles":["publisher","sandbox_approver"],"tenant_id":"tenant-synthetic-1","brand_id":"brand-synthetic-a","property_id":None}}))' "$TOKEN")"

LOG_DIR="${BN_SANDBOX_LOG_DIR:-/tmp/bn-sandbox-logs}"
mkdir -p "$LOG_DIR"

cd "$BACKEND_DIR"
echo "Bootstrapping bn_proto_test (prototype database only) and seeding synthetic sandbox data..."
"$PY" scripts/bootstrap_db.py
"$PY" scripts/seed_sandbox.py

PYTHONPATH="$BACKEND_DIR/src" "$PY" -m uvicorn brain_nexus.app:create_app --factory \
  --host 127.0.0.1 --port 8000 >"$LOG_DIR/backend.log" 2>&1 &
BACK_PID=$!

if [ ! -f "$FRONTEND_DIR/.next/BUILD_ID" ]; then
  echo "Building frontend (next build)..."
  (cd "$FRONTEND_DIR" && NEXT_TELEMETRY_DISABLED=1 npm run build >"$LOG_DIR/frontend-build.log" 2>&1)
fi

cd "$FRONTEND_DIR"
BN_API_MODE="connected-sandbox" \
BN_SANDBOX_API_BASE="http://127.0.0.1:8000" \
BN_SANDBOX_API_TOKEN="$TOKEN" \
NEXT_TELEMETRY_DISABLED=1 \
npm run start >"$LOG_DIR/frontend.log" 2>&1 &
FRONT_PID=$!
if [ -n "${BN_SANDBOX_PID_DIR:-}" ]; then
  mkdir -p "$BN_SANDBOX_PID_DIR"
  echo "$BACK_PID" >"$BN_SANDBOX_PID_DIR/backend.pid"
  echo "$FRONT_PID" >"$BN_SANDBOX_PID_DIR/frontend.pid"
fi

cleanup() {
  kill "$BACK_PID" "$FRONT_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Backend:  http://127.0.0.1:8000  (docs: http://127.0.0.1:8000/docs)"
echo "Frontend: http://127.0.0.1:3100  (Connected Sandbox Mode)"
echo "Logs:     $LOG_DIR"
echo "Stop with Ctrl+C."

if [ "${BN_RUN_INTEGRATION:-0}" = "1" ]; then
  for _ in $(seq 1 60); do
    if curl -fsS http://127.0.0.1:3100/ >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8000/healthz >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done
  BN_SANDBOX_API_TOKEN="$TOKEN" BN_E2E_BASE_URL="http://127.0.0.1:3100" npm run test:integration
fi

wait
