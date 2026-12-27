#!/usr/bin/env bash
# Sourced by backup.example.sh and ./dev.sh: one database dump together with what the database held at that very moment.
#   consistent_dump DB DUMP_FILE STATUS_FILE
# The caller defines  pg_tool TOOL ARGS...  (runs psql or pg_dump, already signed in to the server; stdin passed on).
# Both read the same exported snapshot, so a database that is in use while the backup runs is no false alarm later:
# scripts/restore_verify.py compares the restored copy with STATUS_FILE table by table. No content leaves the database for it,
# only names of tables, numbers of rows, digests and the last hash of every audit chain.
status_sql() {
  cat <<'SQL'
SET LOCAL row_security = off;
SET LOCAL TimeZone = 'UTC';
SET LOCAL DateStyle = 'ISO, MDY';
SET LOCAL IntervalStyle = 'postgres';
SELECT to_regclass('public.audit_log') IS NOT NULL AND to_regclass('public.alembic_version') IS NOT NULL AS bn_app \gset
SELECT coalesce(json_object_agg(relname, json_build_object('rows', n, 'digest', d)), '{}')::text AS bn_tables FROM (
SELECT c.relname, (xpath('/row/n/text()', x))[1]::text::int AS n, (xpath('/row/d/text()', x))[1]::text AS d
FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace,
LATERAL query_to_xml(format(
  'SELECT count(*) AS n, coalesce(md5(string_agg(r::text, %L ORDER BY r::text COLLATE "C")), %L) AS d FROM %I.%I r',
  '|', 'empty', ns.nspname, c.relname), false, true, '') AS x
WHERE ns.nspname = 'public' AND c.relkind = 'r'
) t \gset
\if :bn_app
SELECT json_build_object('revision', (SELECT version_num FROM alembic_version), 'tables', :'bn_tables'::json, 'audit_chains',
  (SELECT coalesce(json_object_agg(tenant_id, json_build_object('rows', n, 'head', head)), '{}') FROM (SELECT tenant_id,
    count(*) AS n, (array_agg(record_hash ORDER BY chain_index DESC))[1] AS head FROM audit_log GROUP BY tenant_id) a))::jsonb::text;
\else
SELECT json_build_object('revision', NULL, 'tables', :'bn_tables'::json, 'audit_chains', '{}'::json)::jsonb::text;
\endif
SQL
}

consistent_dump() ( # db dump_file status_file; in a shell of its own, so that a psql that ends early is an answer and no signal
  trap '' PIPE
  local db="$1" dump="$2" status="$3" snap="" line="" in out pid rc=0
  # shellcheck disable=SC2034  # BN_SNAP_PID is read below
  coproc BN_SNAP { pg_tool psql -X -q -At -v ON_ERROR_STOP=1 -d "$db"; }
  out="${BN_SNAP[0]:-}"; in="${BN_SNAP[1]:-}"; pid="${BN_SNAP_PID:-}"
  [ -n "$out" ] && [ -n "$in" ] || exit 1
  printf 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\nSELECT pg_export_snapshot();\n' >&"$in" 2>/dev/null || rc=1
  IFS= read -r -t 120 -u "$out" snap || rc=1; snap="${snap%$'\r'}"
  [[ "$snap" =~ ^[0-9A-Fa-f-]+$ ]] || rc=1
  if [ "$rc" = 0 ]; then
    status_sql >&"$in" || rc=1
    IFS= read -r -t "${BN_BACKUP_STATUS_TIMEOUT:-1800}" -u "$out" line || rc=1; line="${line%$'\r'}"
    case "$line" in '{'*'}') printf '%s\n' "$line" >"$status" ;; *) rc=1 ;; esac
  fi
  # psql keeps the snapshot open until pg_dump is finished
  [ "$rc" != 0 ] || pg_tool pg_dump -d "$db" -Fc --snapshot="$snap" </dev/null >"$dump" || rc=1
  [ "$rc" != 0 ] || [ -s "$dump" ] || rc=1
  printf 'ROLLBACK;\n\\q\n' >&"$in" 2>/dev/null || true
  eval "exec $in>&-" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  [ "$rc" = 0 ] || rm -f "$status"
  exit "$rc"
)
