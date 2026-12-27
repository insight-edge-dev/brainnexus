#!/usr/bin/env bash
# Mission 38 (K-S1): run the built images STANDALONE (plain `docker run`, outside infra/deploy/compose.yml) and prove
# that development authentication cannot be re-enabled by runtime environment overrides.
#   usage: tools/ci/image_auth_check.sh <frontend-image> <backend-image>
# Placeholder values only (no real token exists in this script). No network beyond the loopback-published port.
set -euo pipefail
FE="${1:?frontend image}"; BE="${2:?backend image}"
PORT="${BN_AUTHCHECK_PORT:-3399}"
name="bn-authcheck-$$"
fail() { echo "image auth check: FAIL: $*"; docker rm -f "$name" >/dev/null 2>&1 || true; exit 1; }
placeholder="placeholder-$(printf 'x%.0s' $(seq 1 24))"

# 1) frontend refuses to start with a development mode or development credentials (exit 78, EX_CONFIG)
for args in "-e BN_ENV=dev" "-e BN_ENV=test" "-e BN_ENV=development" "-e BN_ENV=" \
            "-e BN_SANDBOX_API_TOKEN=$placeholder" "-e BN_ENV=dev -e BN_SANDBOX_API_TOKEN=$placeholder" \
            "-e BN_ENV=Production" "-e BN_ENV=prod" "-e BN_SANDBOX_TOKEN=$placeholder" \
            "-e BN_SANDBOX_APPROVER_TOKEN=$placeholder" "-e BN_API_MODE=offline-demo" "-e NEXT_PUBLIC_BN_API_MODE=mock" \
            "-e BN_SANDBOX_API_PRINCIPALS={\"demo\":\"$placeholder\"}" "-e BN_PROTO_DEV_TOKENS={}x"; do
  # shellcheck disable=SC2086
  set +e; out="$(timeout 60 docker run --rm --read-only --tmpfs /app/.next/cache:uid=1000 $args "$FE" 2>&1)"; rc=$?; set -e
  [ "$rc" = 78 ] || fail "frontend started (rc=$rc) with: ${args//$placeholder/<placeholder>}"
  case "$out" in *"$placeholder"*) fail "frontend logged a credential value";; esac
  echo "frontend refused: ${args//$placeholder/<placeholder>}"
done

# 2) the image as built (BN_ENV=production baked in) starts and serves no development principal
docker run -d --name "$name" --read-only --tmpfs /app/.next/cache:uid=1000 -p "127.0.0.1:$PORT:3000" "$FE" >/dev/null
for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:$PORT/" >/dev/null && break; sleep 1; done
curl -sf "http://127.0.0.1:$PORT/" >/dev/null || fail "frontend did not become ready"
code() { curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT$1"; }
[ "$(code /api/dev-principal)" = 404 ] || fail "/api/dev-principal is served"
[ "$(code /api/demo/runs)" = 404 ] || fail "/api/demo is served"
[ "$(code /api/sandbox/context)" = 401 ] || fail "/api/sandbox/context did not require a session"
docker rm -f "$name" >/dev/null
echo "frontend standalone: ready; dev principal, demo files and token fallback absent"

# 3) backend image: a runtime BN_ENV override cannot switch the stamped image into development/test
for e in dev development test "" prod; do
  set +e; out="$(docker run --rm -e "BN_ENV=$e" --entrypoint python "$BE" -I -c \
    'import sys; sys.path.insert(0, "/app/src"); from brain_nexus.config import environment as m; m.bootstrap_environment()' 2>&1)"; rc=$?; set -e
  [ "$rc" != 0 ] || fail "backend image accepted BN_ENV=${e:-<empty>}"
  case "$out" in *"production image"*|*"is not one of"*) ;; *) fail "backend refused BN_ENV=${e:-<empty>} for another reason";; esac
  echo "backend refused BN_ENV=${e:-<empty>}"
done
docker run --rm -e BN_ENV=production --entrypoint python "$BE" -I -c \
  'import sys; sys.path.insert(0, "/app/src"); from brain_nexus.config import environment as m; assert m.image_profile() == "production"; m.bootstrap_environment()' \
  || fail "backend image rejected BN_ENV=production"
# without any BN_ENV at all the image still is a production image
docker run --rm --entrypoint python "$BE" -I -c \
  'import os, sys; os.environ.pop("BN_ENV", None); sys.path.insert(0, "/app/src"); from brain_nexus.config import environment as m; m.bootstrap_environment()' \
  >/dev/null 2>&1 && fail "backend image ran without BN_ENV"
echo "backend refused a missing BN_ENV"
# 4) no development sign-in, no made-up people and no tool that writes them (Mission 45)
cid="$(docker create "$BE")"
found="$(docker export "$cid" | tar -t | grep -E '^app/(scripts/(dev_|demo_|seed_|sandbox_db|bootstrap_db|run_scenarios)|src/brain_nexus/(tests/|scenarios/demo\.py))' || true)"
docker rm "$cid" >/dev/null
[ -z "$found" ] || fail "the backend image holds development files: $(echo "$found" | head -5 | tr '\n' ' ')"
echo "backend image: no demo account, no development sign-in, no test"
echo "image auth check: OK"
