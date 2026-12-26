#!/usr/bin/env bash
# BRAIN NEXUS application rollback TEMPLATE (DEPLOYMENT.md §4 "redeploy the previous image digests"). PREPARED,
# NEVER EXECUTED BY THE PROJECT. Production HOLD (T19 -> T47 -> T50 -> T51). Mission 37 lane K (sandbox, pre-T00).
#
# What it does (live mode only, after every check passed):
#   1. reads the target release from a release LEDGER kept outside the repository (one line per approved release:
#      release_id, backend image digest, frontend image digest, schema revision, non-secret approval reference);
#   2. refuses anything that is not an immutable brain-nexus-{backend,frontend}@sha256:<64 hex> reference;
#   3. refuses when the database schema revision differs from the one recorded for the target release: crossing a
#      schema change is a RESTORE (DEPLOYMENT.md §4/§5, approved by a named human), never an improvised downgrade;
#   4. validates the compose project with the target digests, pulls them by digest, and restarts the long-running
#      services with `up -d --wait` (healthchecks decide). It never runs `down`, never removes a volume (`-v`), never
#      starts the `migrate` profile and never touches the database contents.
# What it never does: migrations or downgrades, DNS/ingress changes, secret changes, provider calls, publishing.
# Production additionally needs a named human approval reference (recorded, not verified here) and the exact
# confirmation phrase. Close ingress first when rolling back the T13 frontend access guards (PRODUCTION_ACCESS.md).
#
#   rollback.example.sh /etc/brain-nexus/deploy.env /etc/brain-nexus/releases.tsv <release_id>
# Safe default: BN_ROLLBACK_DRY_RUN=1 validates the inputs, prints the plan and exits (no docker call).
# Live:  BN_ROLLBACK_DRY_RUN=0 BN_ROLLBACK_CONFIRM="rollback-<env>-<release_id>" \
#        BN_RELEASE_REPO=/srv/brain-nexus/release-<release_id>  [BN_ROLLBACK_COMPOSE_OVERLAYS="topology/compose.workers.yml"] \
#        [BN_ROLLBACK_APPROVAL_REF=<named-human approval record id>  (required for production)]
set -euo pipefail
umask 077

die() { echo "rollback: $*" >&2; exit 2; }

ENV_FILE="${1:-}"; LEDGER="${2:-}"; TARGET="${3:-}"
[ -n "$ENV_FILE" ] && [ -n "$LEDGER" ] && [ -n "$TARGET" ] || die "usage: rollback.example.sh <deploy.env> <releases.tsv> <release_id>"
[ -r "$ENV_FILE" ] || die "env file $ENV_FILE not readable"
[ -r "$LEDGER" ] || die "release ledger $LEDGER not readable"
printf '%s' "$TARGET" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$' || die "release_id must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}"

# Only BN_DEPLOY_ENV is read from the env file (never sourced: it may sit next to secret paths).
DEPLOY_ENV="$(tr -d '\r' <"$ENV_FILE" | sed -n 's/^BN_DEPLOY_ENV=\([a-z]*\)$/\1/p' | tail -n 1)"
case "$DEPLOY_ENV" in staging|production) ;; *) die "BN_DEPLOY_ENV in $ENV_FILE must be staging|production" ;; esac

BN_ROLLBACK_DRY_RUN="${BN_ROLLBACK_DRY_RUN:-1}"
case "$BN_ROLLBACK_DRY_RUN" in 0|1) ;; *) die "BN_ROLLBACK_DRY_RUN must be 0 or 1" ;; esac

# Ledger line: release_id<TAB>backend_ref<TAB>frontend_ref<TAB>schema_revision<TAB>approval_ref ('#' comments).
line="$(tr -d '\r' <"$LEDGER" | awk -F '\t' -v id="$TARGET" '$1 == id && $0 !~ /^#/ { n++; l = $0 } END { if (n == 1) print l; else if (n > 1) print "DUPLICATE" }')"
[ -n "$line" ] || die "release $TARGET not in ledger"
[ "$line" != DUPLICATE ] || die "release $TARGET appears more than once in the ledger (ambiguous)"
IFS=$'\t' read -r _id BACKEND_REF FRONTEND_REF SCHEMA_REV LEDGER_APPROVAL <<<"$line"

DIGEST='@sha256:[0-9a-f]{64}$'
printf '%s' "$BACKEND_REF" | grep -Eq "^([a-z0-9.-]+(:[0-9]+)?/)?([a-z0-9._-]+/)*brain-nexus-backend$DIGEST" \
  || die "backend reference for $TARGET is not an immutable brain-nexus-backend@sha256 digest"
printf '%s' "$FRONTEND_REF" | grep -Eq "^([a-z0-9.-]+(:[0-9]+)?/)?([a-z0-9._-]+/)*brain-nexus-frontend$DIGEST" \
  || die "frontend reference for $TARGET is not an immutable brain-nexus-frontend@sha256 digest"
printf '%s' "$SCHEMA_REV" | grep -Eq '^[0-9a-z_]{1,64}$' || die "schema revision for $TARGET missing or malformed"
[ -n "${LEDGER_APPROVAL:-}" ] || die "release $TARGET has no approval reference in the ledger (only approved releases are rollback targets)"
# Mission 38 lane H: placeholders are never rollback targets (fail closed in dry run too).
APPROVAL_RE='^[A-Za-z0-9][A-Za-z0-9._:/-]{2,127}$'
printf '%s' "$LEDGER_APPROVAL" | grep -Eq "$APPROVAL_RE" || die "approval reference for $TARGET is malformed"
case "$LEDGER_APPROVAL" in PENDING*|HELD*|TBD*|TODO*|EXAMPLE*|SYNTHETIC*)
  die "release $TARGET carries a placeholder approval reference ($LEDGER_APPROVAL): not an approved release" ;; esac
ZERO='@sha256:0000000000000000000000000000000000000000000000000000000000000000'
case "$BACKEND_REF$FRONTEND_REF" in *"$ZERO"*) die "release $TARGET uses an all-zero placeholder digest" ;; esac
[ "$(printf '%s' "$BACKEND_REF" | tail -c 64)" != "$(printf '%s' "$FRONTEND_REF" | tail -c 64)" ] \
  || die "backend and frontend digests of $TARGET are identical (ledger error)"

if [ "$DEPLOY_ENV" = production ]; then
  [ -n "${BN_ROLLBACK_APPROVAL_REF:-}" ] || die "production rollback needs BN_ROLLBACK_APPROVAL_REF (named human approval record)"
fi
if [ -n "${BN_ROLLBACK_APPROVAL_REF:-}" ]; then
  printf '%s' "$BN_ROLLBACK_APPROVAL_REF" | grep -Eq "$APPROVAL_RE" || die "BN_ROLLBACK_APPROVAL_REF is malformed"
  case "$BN_ROLLBACK_APPROVAL_REF" in PENDING*|HELD*|TBD*|TODO*|EXAMPLE*|SYNTHETIC*) die "BN_ROLLBACK_APPROVAL_REF is a placeholder" ;; esac
fi

OVERLAYS="${BN_ROLLBACK_COMPOSE_OVERLAYS:-}"
for o in $OVERLAYS; do
  case "$o" in topology/compose.workers.yml|topology/compose.workers-mtls.yml|topology/compose.proxy.yml|topology/compose.db-tls.yml) ;;
    *) die "overlay $o is not an approved application-host overlay" ;; esac
done

echo "rollback: environment=$DEPLOY_ENV target=$TARGET schema=$SCHEMA_REV"
echo "rollback: backend=$BACKEND_REF"
echo "rollback: frontend=$FRONTEND_REF"
echo "rollback: release approval (ledger)=$LEDGER_APPROVAL rollback approval=${BN_ROLLBACK_APPROVAL_REF:-<not required for staging>}"

if [ "$BN_ROLLBACK_DRY_RUN" = 1 ]; then
  echo "rollback (DRY RUN): would check the DB schema revision equals $SCHEMA_REV (deploy_db.py status), validate"
  echo "  compose.yml${OVERLAYS:+ + $OVERLAYS} with the target digests, pull them by digest and run 'up -d --wait'"
  echo "  (no down, no -v, no migrate profile). Set BN_ROLLBACK_DRY_RUN=0 and the confirmation phrase to run."
  exit 0
fi

[ "${BN_ROLLBACK_CONFIRM:-}" = "rollback-$DEPLOY_ENV-$TARGET" ] || die "set BN_ROLLBACK_CONFIRM=rollback-$DEPLOY_ENV-$TARGET to run"
# Mission 38 lane H: the ledger decides what may run; it must not be writable by anyone but its owner (Linux hosts).
if perm="$(stat -c '%a' "$LEDGER" 2>/dev/null)"; then
  case "$perm" in *[2367]?|*[2367]) die "release ledger $LEDGER is group/world-writable (mode $perm); use 0600" ;; esac
fi
: "${BN_RELEASE_REPO:?path of the checked-out target release commit (its infra/deploy templates)}"
[ -r "$BN_RELEASE_REPO/infra/deploy/compose.yml" ] || die "$BN_RELEASE_REPO/infra/deploy/compose.yml not found"
command -v docker >/dev/null 2>&1 || die "docker not found"

files=(-f "$BN_RELEASE_REPO/infra/deploy/compose.yml")
for o in $OVERLAYS; do files+=(-f "$BN_RELEASE_REPO/infra/deploy/$o"); done
# Shell environment wins over --env-file in compose interpolation: only the two image references change.
export BN_BACKEND_IMAGE="$BACKEND_REF" BN_FRONTEND_IMAGE="$FRONTEND_REF"
dc() { docker compose "${files[@]}" --env-file "$ENV_FILE" "$@"; }

dc config --quiet
status="$(dc --profile migrate run --rm --no-deps migrate python scripts/deploy_db.py status)"
current="$(printf '%s' "$status" | sed -n 's/.*"current": *"\([^"]*\)".*/\1/p')"
[ -n "$current" ] || die "could not read the current schema revision (deploy_db.py status)"
[ "$current" = "$SCHEMA_REV" ] || die "schema is at $current but $TARGET was released at $SCHEMA_REV: this is a restore (DEPLOYMENT.md §4/§5), not a rollback"

start="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
dc pull --quiet
dc up -d --wait
dc ps
echo "rollback: $DEPLOY_ENV -> $TARGET done (started $start, finished $(date -u +%Y-%m-%dT%H:%M:%SZ))."
echo "rollback: now verify /readyz through the proxy, sign-in, role denial, brand isolation, approvals, worker health and"
echo "  disabled publishing (PRODUCTION_ACCESS.md) before reopening ingress; a named human records the outcome."
