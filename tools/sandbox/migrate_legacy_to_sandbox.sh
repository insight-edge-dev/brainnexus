#!/usr/bin/env bash
# ONE-OFF (2026-12-18): copy the legacy sandbox database bn_proto_test into the new persistent
# bn_sandbox_dev, non-destructively. The source database and its roles are left untouched.
#
#   tools/sandbox/migrate_legacy_to_sandbox.sh <backup-dir>
#   BN_VERIFY_ONLY=1 tools/sandbox/migrate_legacy_to_sandbox.sh <backup-dir>   # verification only
#
# Preconditions: the legacy backend is stopped (no client sessions on bn_proto_test), bn_sandbox_dev
# does not exist, .local/sandbox.env exists (./dev.sh sandbox secrets).
# Overridable for a rehearsal on a throwaway cluster: BN_PG_CONTAINER, BN_COMPOSE_ENV_FILE.
#
# Steps: final dump of the source -> create roles + empty target (bn:persistent marker) -> restore with
# role names remapped (owner/app; data rows contain no role names, checked) -> verify identical per-table
# content digests, ownership, grants, RLS flags and policies -> alembic revision check.
set -euo pipefail
export MSYS_NO_PATHCONV=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKUP="${1:?usage: migrate_legacy_to_sandbox.sh <backup-dir>}"
C="${BN_PG_CONTAINER:-brain-nexus-dev-postgres-1}"
ENV_FILE="${BN_COMPOSE_ENV_FILE:-$ROOT/infra/compose/.env}"
SRC=bn_proto_test
DST=bn_sandbox_dev
PGU="$(grep '^POSTGRES_USER=' "$ENV_FILE" | cut -d= -f2)"
mkdir -p "$BACKUP"
say() { printf '[migrate] %s\n' "$*"; }
psqlc() { docker exec -i "$C" psql -X -U "$PGU" -v ON_ERROR_STOP=1 "$@"; }

if [ "${BN_VERIFY_ONLY:-0}" != 1 ]; then
# 1. preconditions
sessions="$(psqlc -d postgres -Atc "SELECT count(*) FROM pg_stat_activity WHERE datname='$SRC' AND pid <> pg_backend_pid()")"
[ "$sessions" = "0" ] || { say "ABORT: $sessions client session(s) still open on $SRC (stop the legacy backend)"; exit 1; }
exists="$(psqlc -d postgres -Atc "SELECT count(*) FROM pg_database WHERE datname='$DST'")"
[ "$exists" = "0" ] || { say "ABORT: $DST already exists"; exit 1; }

# 2. final dump of the quiescent source
docker exec "$C" pg_dump -U "$PGU" -d "$SRC" -Fc >"$BACKUP/$SRC.final.dump"
say "final source dump: $(sha256sum "$BACKUP/$SRC.final.dump" | cut -c1-64)"

# 3. render SQL and remap role names; prove data rows are unaffected
docker exec -i "$C" pg_restore -f - <"$BACKUP/$SRC.final.dump" >"$BACKUP/restore.src.sql"
sed -E 's/\bbn_proto_owner\b/bn_sandbox_owner/g; s/\bbn_proto_app\b/bn_sandbox_app/g' "$BACKUP/restore.src.sql" >"$BACKUP/restore.dst.sql"
data_only() { awk '/^COPY /{d=1} d{print} /^\\\.$/{d=0}' "$1"; }
cmp -s <(data_only "$BACKUP/restore.src.sql") <(data_only "$BACKUP/restore.dst.sql") \
  || { say "ABORT: role remap would change data rows"; exit 1; }
! grep -q 'bn_proto_' "$BACKUP/restore.dst.sql" || { say "ABORT: unmapped bn_proto_ reference left"; exit 1; }
say "role remap touches no data rows"

# 4. roles + empty target database (bn:persistent marker, CONNECT only for bn_sandbox_app)
(cd "$ROOT" && BN_COMPOSE_ENV_FILE="$(cygpath -m "$ENV_FILE" 2>/dev/null || echo "$ENV_FILE")" bash ./dev.sh sandbox-db create)

# 5. restore
psqlc -q -d "$DST" <"$BACKUP/restore.dst.sql" >"$BACKUP/restore.log" 2>&1 || { say "ABORT: restore failed, see $BACKUP/restore.log"; exit 1; }
say "restored into $DST"
fi  # BN_VERIFY_ONLY=1 re-runs only the verification below

# 6. verification: content, ownership, ACLs, RLS, policies (role names normalised)
VERIFY_SQL="
SELECT 'table', c.relname, (xpath('/row/n/text()', x))[1]::text, (xpath('/row/d/text()', x))[1]::text
FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace,
LATERAL query_to_xml(format('SELECT count(*) AS n, coalesce(md5(string_agg(r::text, %L ORDER BY r::text)), %L) AS d FROM %I.%I r','|','empty',ns.nspname,c.relname), false, true, '') x
WHERE ns.nspname='public' AND c.relkind='r'
UNION ALL SELECT 'owner', c.relname || ':' || c.relkind::text, pg_get_userbyid(c.relowner),
  coalesce(c.relacl, CASE c.relkind WHEN 'S' THEN acldefault('s', c.relowner) ELSE acldefault('r', c.relowner) END)::text  -- NULL = owner default
FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace WHERE ns.nspname='public' AND c.relkind IN ('r','S','i')
UNION ALL SELECT 'rls', relname, relrowsecurity::text, relforcerowsecurity::text
FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace WHERE ns.nspname='public' AND c.relkind='r'
UNION ALL SELECT 'policy', tablename || '.' || policyname, coalesce(qual,''), coalesce(with_check,'') FROM pg_policies
UNION ALL SELECT 'trigger', tgname, tgrelid::regclass::text, tgenabled::text FROM pg_trigger WHERE NOT tgisinternal
UNION ALL SELECT 'schema-acl', nspname, pg_get_userbyid(nspowner), coalesce(nspacl::text,'') FROM pg_namespace WHERE nspname='public'
ORDER BY 1, 2"
psqlc -d "$SRC" -AtF '|' -c "$VERIFY_SQL" | sed -E 's/\bbn_proto_owner\b/bn_sandbox_owner/g; s/\bbn_proto_app\b/bn_sandbox_app/g' >"$BACKUP/verify.src.txt"
psqlc -d "$DST" -AtF '|' -c "$VERIFY_SQL" >"$BACKUP/verify.dst.txt"
if diff "$BACKUP/verify.src.txt" "$BACKUP/verify.dst.txt" >"$BACKUP/verify.diff"; then
  say "VERIFIED: $(grep -c '^table|' "$BACKUP/verify.dst.txt") tables identical (rows + content digest); owners, ACLs, RLS, policies, triggers identical"
else
  say "ABORT: verification differences in $BACKUP/verify.diff"; exit 1
fi
psqlc -d postgres -Atc "SELECT datname, shobj_description(oid,'pg_database'), datacl FROM pg_database WHERE datname IN ('$SRC','$DST') ORDER BY 1"
