#!/usr/bin/env bash
# Bring the LOCAL topology validation project up, verify it at runtime, tear it down (home lane D; developer machine).
#   tools/ci/topology_up_check.sh BACKEND_IMAGE        e.g. brain-nexus-backend:<git-sha> built with `./dev.sh deploy check --build`
# Uses a unique throwaway compose project name (bn-topo-validate-<random>), publishes no host port, creates no named
# volume, and removes only that project's containers and networks at exit. It refuses to run under the dev project
# name and never addresses brain-nexus-dev or its volumes. No external network access (internal networks only;
# images must already be present locally or are pulled from their public registries).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMG="${1:?usage: $0 BACKEND_IMAGE}"
PG_IMAGE="pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
TEMPORAL_IMAGE="temporalio/temporal:1.10.1@sha256:b228dadf9cdb6c7c02a1394b89dd76f827aac9760e458fce42f0899a10141225"
PROJECT="bn-topo-validate-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
case "$PROJECT" in brain-nexus-dev*|brain-nexus-staging*|brain-nexus-production*) echo "refused project name" >&2; exit 2 ;; esac
F="$ROOT/infra/deploy/topology/compose.local-validate.yml"
tmp="$(mktemp -d)"; w="$tmp"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$tmp")"
# Mission 38 lane H: first interpreter that actually runs (Windows `python3` may be the Microsoft Store alias).
PY=""; for _c in "${BN_PYTHON:-}" python3 python; do
  [ -n "$_c" ] && command -v "$_c" >/dev/null 2>&1 && "$_c" -c 'import sys' >/dev/null 2>&1 && { PY="$_c"; break; }
done; [ -n "$PY" ] || { echo "no working python (set BN_PYTHON)" >&2; exit 2; }
pw="$("$PY" -I -c 'import secrets; print(secrets.token_urlsafe(24))')"
printf 'POSTGRES_USER=bn_validate\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=bn_validate\n' "$pw" >"$tmp/pg.env"
export BN_VALIDATE_BACKEND_IMAGE="$IMG" BN_VALIDATE_PG_IMAGE="$PG_IMAGE" BN_VALIDATE_TEMPORAL_IMAGE="$TEMPORAL_IMAGE" \
  BN_VALIDATE_PG_ENV_FILE="$w/pg.env"
dc() { docker compose -p "$PROJECT" -f "$F" "$@"; }
cleanup() { dc --profile probe down -v --remove-orphans >/dev/null 2>&1 || true; rm -rf "$tmp"; }
trap cleanup EXIT

echo "topology-up: project $PROJECT (image $IMG)"
dc up -d --wait --wait-timeout 180 temporal postgres worker-media
cid="$(dc ps -q worker-media)"
user="$(docker exec "$cid" python -c 'import os; print(os.getuid())')"; ro="$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$cid")"
caps="$(docker inspect -f '{{.HostConfig.CapDrop}}' "$cid")"; health="$(docker inspect -f '{{.State.Health.Status}}' "$cid")"
nets="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$cid")"
ports="$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$cid")"
echo "topology-up: worker-media uid=$user read_only=$ro cap_drop=$caps health=$health networks=[$nets] ports=$ports"
[ "$user" != "0" ] && [ "$ro" = "true" ] && [ "$health" = "healthy" ] || { echo "topology-up: worker-media hardening FAILED" >&2; exit 1; }
for n in $nets; do
  [ "$(docker network inspect -f '{{.Internal}}' "$n")" = "true" ] || { echo "topology-up: $n is not internal" >&2; exit 1; }
done
docker exec "$cid" python -m brain_nexus.workflows.worker_main check --role media >/dev/null \
  || { echo "topology-up: role guard refused inside the container" >&2; exit 1; }
dc --profile probe run --rm --no-deps probe
echo "topology-up: OK (removing project $PROJECT)"
