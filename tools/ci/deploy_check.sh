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
    line="${line%$'\r'}"  # Mission 38 lane H: a CRLF template (Windows checkout) renders like an LF one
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
    --profile migrate --profile bundled-db --profile bundled-temporal --profile temporal-setup config --quiet
  echo "deploy compose: valid with $tpl (all profiles)"
  # Negative: without the backend config file (or any other required variable) compose must refuse.
  grep -v '^BN_BACKEND_CONFIG_FILE=' "$env_file" >"$env_file.neg"
  if docker compose -f "$COMPOSE" --env-file "$env_file.neg" config --quiet >/dev/null 2>&1; then
    echo "deploy compose: $tpl without BN_BACKEND_CONFIG_FILE was accepted (expected a refusal)"; exit 1
  fi
  echo "deploy compose: refuses $tpl without a required variable"
  # K-S4 (Mission 38 lane H): only staging|production. dev/development/test/typos are refused by compose itself
  # (include env-guard/${BN_DEPLOY_ENV}.yml), before any container could start with development behaviour.
  # (Case variants such as "Staging" resolve to staging.yml on case-insensitive filesystems; every consumer lowercases
  # BN_ENV, so they mean staging and are not a development bypass.)
  for bad in dev development test prod "staging-x" "" ; do
    sed "s/^BN_DEPLOY_ENV=.*/BN_DEPLOY_ENV=$bad/" "$env_file" >"$env_file.badenv"
    if docker compose -f "$COMPOSE" --env-file "$env_file.badenv" config --quiet >/dev/null 2>&1; then
      echo "deploy compose: accepted BN_DEPLOY_ENV=$bad (expected a refusal, K-S4)"; exit 1
    fi
  done
  echo "deploy compose: refuses BN_DEPLOY_ENV=dev|development|test|prod|staging-x|<empty> (K-S4)"
done

# VPS deployment preparation (docs/operations/VPS_DEPLOYMENT_PLAN.md §8.3): the monitoring overlay template, all
# profiles, with the same placeholder treatment; it must refuse a missing private bind address (never 0.0.0.0).
MON="$ROOT/infra/deploy/monitoring/compose.monitoring.yml"
env_file="$(render "$ROOT/infra/deploy/monitoring/monitoring.env.example")"
docker compose -f "$MON" --env-file "$env_file" --profile server --profile app-local --profile postgres --profile workers --profile metrics-agent config --quiet
echo "monitoring overlay: valid with monitoring.env.example (all profiles)"
grep -v '^BN_MESH_BIND_ADDR=' "$env_file" >"$env_file.neg"
if docker compose -f "$MON" --env-file "$env_file.neg" config --quiet >/dev/null 2>&1; then
  echo "monitoring overlay: accepted without BN_MESH_BIND_ADDR (expected a refusal)"; exit 1
fi
echo "monitoring overlay: refuses monitoring.env.example without BN_MESH_BIND_ADDR"

# Home lane D: role-separated topology (infra/deploy/topology): workers, proxy, DB TLS, SV03 media host, external
# watchdog host, and the Dockerfiles; static invariants only (tools/ci/topology_check.py; nothing starts).
# Mission 38 lane H: a working Python >= 3.11 (on Windows `python3` is often the Microsoft Store alias, which exists
# on PATH but cannot run anything). BN_PYTHON overrides.
PY=()
find_python() { # sets PY (an argv prefix); paths with spaces stay one word
  local c ok='import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'
  for c in "${BN_PYTHON:-}" python3 python; do
    [ -n "$c" ] || continue
    if command -v "$c" >/dev/null 2>&1 && "$c" -c "$ok" >/dev/null 2>&1; then PY=("$c"); return 0; fi
  done
  if command -v py >/dev/null 2>&1 && py -3 -c "$ok" >/dev/null 2>&1; then PY=(py -3); return 0; fi
  echo "deploy check: no working Python >= 3.11 found (set BN_PYTHON)" >&2; exit 2
}
find_python
"${PY[@]}" -I "$ROOT/tools/ci/topology_check.py"

# Mission 37 lane K: application rollback template (infra/deploy/release). Dry-run only (no docker call): the example
# ledger must be accepted; a tag reference, an unknown release, an unapproved release and a production rollback
# without a named approval reference must be refused (exit 2).
RB="$ROOT/infra/deploy/release/rollback.example.sh"
bash -n "$RB"
stg="$(render "$ROOT/infra/deploy/deploy.env.example")"; prd="$(render "$ROOT/infra/deploy/deploy.production.env.example")"
LEDGER_EXAMPLE="$ROOT/infra/deploy/release/releases.tsv.example"
# Mission 38 lane H: the committed example carries placeholders (all-zero digests, PENDING approval) and must itself be
# refused; the acceptance case uses a temporary fixture ledger with distinct fake digests (never a real release).
LEDGER="$tmp/fixture.tsv"
{ grep '^#' "$LEDGER_EXAMPLE"
  printf 'fixture-0001\tbrain-nexus-backend@sha256:%s\tbrain-nexus-frontend@sha256:%s\t0029_platform_directory\tCI-FIXTURE-0001\n' \
    "$(printf 'a%.0s' $(seq 64))" "$(printf 'b%.0s' $(seq 64))"
  printf 'fixture-0002\tbrain-nexus-backend@sha256:%s\tbrain-nexus-frontend@sha256:%s\t0028_x\tCI-FIXTURE-0002\n' \
    "$(printf 'c%.0s' $(seq 64))" "$(printf 'd%.0s' $(seq 64))"; } >"$LEDGER"
BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$stg" "$LEDGER" fixture-0001 >/dev/null
sed 's/$/\r/' "$LEDGER" >"$tmp/crlf.tsv"; BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$stg" "$tmp/crlf.tsv" fixture-0001 >/dev/null
sed 's#brain-nexus-backend@sha256:a*#brain-nexus-backend:latest#' "$LEDGER" >"$tmp/tag.tsv"
sed 's#brain-nexus-frontend@sha256:b*#brain-nexus-frontend:v1#' "$LEDGER" >"$tmp/ftag.tsv"
awk 'BEGIN{OFS=FS="\t"} /^#/ {print; next} {$5=""; print}' "$LEDGER" >"$tmp/unapproved.tsv"
awk 'BEGIN{OFS=FS="\t"} /^#/ {print; next} {$5="PENDING-T50"; print}' "$LEDGER" >"$tmp/pending.tsv"
awk 'BEGIN{OFS=FS="\t"} /^#/ {print; next} {$4="0029;rm"; print}' "$LEDGER" >"$tmp/badschema.tsv"
awk 'BEGIN{OFS=FS="\t"} /^#/ {print; next} {$3=$2; sub("backend","frontend",$3); print}' "$LEDGER" >"$tmp/samedigest.tsv"
{ cat "$LEDGER"; grep '^fixture-0001' "$LEDGER"; } >"$tmp/dup.tsv"
sed 's/^BN_DEPLOY_ENV=.*/BN_DEPLOY_ENV=dev/' "$stg" >"$tmp/devenv.env"
expect_refusal() { # description, command...
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "rollback template: accepted $d (expected a refusal)"; exit 1; fi
}
DRY="env BN_ROLLBACK_DRY_RUN=1"
expect_refusal "the placeholder example ledger" $DRY bash "$RB" "$stg" "$LEDGER_EXAMPLE" example-0001
expect_refusal "a tag reference" $DRY bash "$RB" "$stg" "$tmp/tag.tsv" fixture-0001
expect_refusal "a frontend tag reference" $DRY bash "$RB" "$stg" "$tmp/ftag.tsv" fixture-0001
expect_refusal "an unknown release" $DRY bash "$RB" "$stg" "$LEDGER" no-such-release
expect_refusal "a malformed release id" $DRY bash "$RB" "$stg" "$LEDGER" "../fixture-0001"
expect_refusal "an unapproved release" $DRY bash "$RB" "$stg" "$tmp/unapproved.tsv" fixture-0001
expect_refusal "a PENDING approval reference" $DRY bash "$RB" "$stg" "$tmp/pending.tsv" fixture-0001
expect_refusal "a malformed schema revision" $DRY bash "$RB" "$stg" "$tmp/badschema.tsv" fixture-0001
expect_refusal "identical backend/frontend digests" $DRY bash "$RB" "$stg" "$tmp/samedigest.tsv" fixture-0001
expect_refusal "a duplicated release id" $DRY bash "$RB" "$stg" "$tmp/dup.tsv" fixture-0001
expect_refusal "BN_DEPLOY_ENV=dev" $DRY bash "$RB" "$tmp/devenv.env" "$LEDGER" fixture-0001
expect_refusal "an invalid BN_ROLLBACK_DRY_RUN" env BN_ROLLBACK_DRY_RUN=yes bash "$RB" "$stg" "$LEDGER" fixture-0001
expect_refusal "production without BN_ROLLBACK_APPROVAL_REF" env -u BN_ROLLBACK_APPROVAL_REF BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$prd" "$LEDGER" fixture-0001
expect_refusal "production with a placeholder BN_ROLLBACK_APPROVAL_REF" env BN_ROLLBACK_APPROVAL_REF=PENDING-1 BN_ROLLBACK_DRY_RUN=1 bash "$RB" "$prd" "$LEDGER" fixture-0001
expect_refusal "an unapproved overlay" env BN_ROLLBACK_DRY_RUN=1 BN_ROLLBACK_COMPOSE_OVERLAYS=topology/compose.media-host.yml bash "$RB" "$stg" "$LEDGER" fixture-0001
expect_refusal "live mode without the confirmation phrase" env -u BN_ROLLBACK_CONFIRM BN_ROLLBACK_DRY_RUN=0 bash "$RB" "$stg" "$LEDGER" fixture-0001
expect_refusal "live mode with another release's confirmation phrase" env BN_ROLLBACK_CONFIRM=rollback-staging-fixture-0002 BN_ROLLBACK_DRY_RUN=0 bash "$RB" "$stg" "$LEDGER" fixture-0001
BN_ROLLBACK_DRY_RUN=1 BN_ROLLBACK_APPROVAL_REF=CI-FIXTURE-ROLLBACK-1 bash "$RB" "$prd" "$LEDGER" fixture-0001 >/dev/null
echo "rollback template: dry run valid (staging, production with approval ref, CRLF ledger); refuses 17 cases (placeholder ledger, tag refs, unknown/malformed/duplicate ids, unapproved/PENDING releases, bad schema, identical digests, BN_DEPLOY_ENV=dev, bad dry-run flag, production without or with a placeholder approval ref, unapproved overlays, unconfirmed or mis-confirmed live runs)"

# Mission 38 lane H (K-S6): recovery evidence bound to the release ledger (tools/ci/recovery_evidence.py --ledger);
# offline adversarial self-test of the verifier, no network.
"${PY[@]}" -I "$ROOT/tools/ci/recovery_evidence.py" --self-test

# Mission 38 lane H: backup + restore-drill templates. Dry runs only (no docker, rclone or age call); the env file is
# read literally, so a file that tries to run code, or names a development environment, is refused (exit 2).
BK="$ROOT/infra/deploy/backup"
sh -n "$ROOT/infra/deploy/topology/temporal-setup.sh"
bash -n "$BK/backup.example.sh"; bash -n "$BK/consistent_dump.sh"; bash -n "$BK/restore_drill.example.sh"
tr -d '\r' <"$BK/backup.env.example" >"$tmp/backup.env"
bash "$BK/backup.example.sh" "$tmp/backup.env" >/dev/null
bash "$BK/restore_drill.example.sh" "$tmp/backup.env" >/dev/null
printf 'BN_DEPLOY_ENV=staging\nBN_BACKUP_ROOT=$(touch %s/ran)\n' "$w" >"$tmp/code.env"
printf 'export PATH=/nonexistent\n' >"$tmp/export.env"
sed 's/^BN_DEPLOY_ENV=.*/BN_DEPLOY_ENV=dev/' "$tmp/backup.env" >"$tmp/devbk.env"
sed 's#^BN_BACKUP_ROOT=.*#BN_BACKUP_ROOT=/tmp/bk#' "$tmp/backup.env" >"$tmp/rootbk.env"
for s in backup.example.sh restore_drill.example.sh; do
  expect_refusal "$s: command substitution in the env file" bash "$BK/$s" "$tmp/code.env"
  expect_refusal "$s: a non-BN_ line in the env file" bash "$BK/$s" "$tmp/export.env"
  expect_refusal "$s: BN_DEPLOY_ENV=dev" bash "$BK/$s" "$tmp/devbk.env"
done
expect_refusal "backup.example.sh: a backup root outside /var/backups|/srv/backups" bash "$BK/backup.example.sh" "$tmp/rootbk.env"
expect_refusal "restore_drill.example.sh: a malformed archive name" bash "$BK/restore_drill.example.sh" "$tmp/backup.env" "../x.tar.age"
sed 's/^BN_BACKUP_DRY_RUN=.*/BN_BACKUP_DRY_RUN=0/' "$tmp/backup.env" >"$tmp/realbk.env"
expect_refusal "backup.example.sh: nobody has approved the destination" bash "$BK/backup.example.sh" "$tmp/realbk.env"
[ ! -e "$tmp/ran" ] || { echo "backup templates: an env file executed code"; exit 1; }
echo "backup templates: dry runs valid; env files read literally (code, non-BN_ lines, BN_DEPLOY_ENV=dev, bad backup root, bad archive name refused)"
