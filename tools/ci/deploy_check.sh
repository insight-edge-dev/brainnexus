#!/usr/bin/env bash
# Validate infra/deploy/compose.yml against the committed STAGING and PRODUCTION templates (FM-7; nothing starts,
# nothing is pulled, no secret is read). Every *_FILE path in a template is replaced by an empty placeholder file in
# a temporary directory, the backup directory by an empty temp directory; `docker compose config --quiet` then
# resolves every service of every profile. Also proves that a template missing a required variable is refused.
#   tools/ci/deploy_check.sh            (used by CI and `./dev.sh deploy check`)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE="$ROOT/infra/deploy/compose.yml"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
w="$tmp"; command -v cygpath >/dev/null 2>&1 && w="$(cygpath -m "$tmp")"

render() { # template -> rendered env file path (placeholders for every file/dir path)
  local tpl="$1" out="$tmp/$(basename "$1").rendered"
  : >"$out"
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*) continue ;;
      *_FILE=*) local k="${line%%=*}"; : >"$tmp/$k.env"; printf '%s=%s\n' "$k" "$w/$k.env" >>"$out" ;;
      BN_PREMIGRATE_BACKUP_DIR=*) mkdir -p "$tmp/premigrate"; printf 'BN_PREMIGRATE_BACKUP_DIR=%s\n' "$w/premigrate" >>"$out" ;;
      *) printf '%s\n' "$line" >>"$out" ;;
    esac
  done <"$tpl"
  printf '%s' "$out"
}

for tpl in deploy.env.example deploy.production.env.example; do
  env_file="$(render "$ROOT/infra/deploy/$tpl")"
  docker compose -f "$COMPOSE" --env-file "$env_file" \
    --profile migrate --profile bundled-db --profile bundled-temporal config --quiet
  echo "deploy compose: valid with $tpl (all profiles)"
  # Negative: without the backend config file (or any other required variable) compose must refuse.
  grep -v '^BN_BACKEND_CONFIG_FILE=' "$env_file" >"$env_file.neg"
  if docker compose -f "$COMPOSE" --env-file "$env_file.neg" config --quiet >/dev/null 2>&1; then
    echo "deploy compose: $tpl without BN_BACKEND_CONFIG_FILE was accepted (expected a refusal)"; exit 1
  fi
  echo "deploy compose: refuses $tpl without a required variable"
done

# VPS deployment preparation (docs/operations/VPS_DEPLOYMENT_PLAN.md §8.3): the monitoring overlay template, all
# profiles, with the same placeholder treatment; it must refuse a missing private bind address (never 0.0.0.0).
MON="$ROOT/infra/deploy/monitoring/compose.monitoring.yml"
env_file="$(render "$ROOT/infra/deploy/monitoring/monitoring.env.example")"
docker compose -f "$MON" --env-file "$env_file" --profile server --profile app-local --profile postgres --profile workers config --quiet
echo "monitoring overlay: valid with monitoring.env.example (all profiles)"
grep -v '^BN_MESH_BIND_ADDR=' "$env_file" >"$env_file.neg"
if docker compose -f "$MON" --env-file "$env_file.neg" config --quiet >/dev/null 2>&1; then
  echo "monitoring overlay: accepted without BN_MESH_BIND_ADDR (expected a refusal)"; exit 1
fi
echo "monitoring overlay: refuses monitoring.env.example without BN_MESH_BIND_ADDR"

# Home lane D: role-separated topology (infra/deploy/topology): workers, proxy, DB TLS, SV03 media host, external
# watchdog host, and the Dockerfiles; static invariants only (tools/ci/topology_check.py; nothing starts).
PY="$(command -v python3 || command -v python)"
"$PY" -I "$ROOT/tools/ci/topology_check.py"

# Mission 37 lane K: application rollback template (infra/deploy/release). Dry-run only (no docker call): the example
# ledger must be accepted; a tag reference, an unknown release, an unapproved release and a production rollback
# without a named approval reference must be refused (exit 2).
RB="$ROOT/infra/deploy/release/rollback.example.sh"
bash -n "$RB"
stg="$(render "$ROOT/infra/deploy/deploy.env.example")"; prd="$(render "$ROOT/infra/deploy/deploy.production.env.example")"
LEDGER="$ROOT/infra/deploy/release/releases.tsv.example"
BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$stg" "$LEDGER" example-0001 >/dev/null
sed 's#brain-nexus-backend@sha256:0*#brain-nexus-backend:latest#' "$LEDGER" >"$tmp/tag.tsv"
awk 'BEGIN{OFS=FS="\t"} /^#/ {print; next} {$5=""; print}' "$LEDGER" >"$tmp/unapproved.tsv"
expect_refusal() { # description, command...
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "rollback template: accepted $d (expected a refusal)"; exit 1; fi
}
expect_refusal "a tag reference" env BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$stg" "$tmp/tag.tsv" example-0001
expect_refusal "an unknown release" env BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$stg" "$LEDGER" no-such-release
expect_refusal "an unapproved release" env BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$stg" "$tmp/unapproved.tsv" example-0001
expect_refusal "production without BN_ROLLBACK_APPROVAL_REF" env -u BN_ROLLBACK_APPROVAL_REF BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$prd" "$LEDGER" example-0001
expect_refusal "an unapproved overlay" env BN_ROLLBACK_DRY_RUN=1 BN_ROLLBACK_COMPOSE_OVERLAYS=topology/compose.media-host.yml bash "$RB" "$stg" "$LEDGER" example-0001
expect_refusal "live mode without the confirmation phrase" env -u BN_ROLLBACK_CONFIRM BN_ROLLBACK_DRY_RUN=0 bash "$RB" "$stg" "$LEDGER" example-0001
echo "rollback template: dry run valid; refuses tag refs, unknown/unapproved releases, unapproved overlays, unconfirmed live runs and production without an approval reference"
