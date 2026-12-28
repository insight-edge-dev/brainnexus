#!/usr/bin/env bash
# BRAIN NEXUS restore drill TEMPLATE (T24 / R21-05 weekly sample restore; monthly full isolated restore). PREPARED,
# NEVER EXECUTED BY THE PROJECT. Production HOLD. Companion of backup.example.sh (same env file, same layout).
#
# Run on a DRILL host (never on a production database host; it only ever creates a throwaway container):
#   1. pick the newest (or a named) encrypted archive on the off-host remote and verify its .sha256 sidecar;
#   2. decrypt it with the age IDENTITY file brought to the drill host for the drill only (owner custody, D-6),
#      into a fresh 0700 work directory;
#   3. for every database directory: `scripts/restore_verify.py --backup DIR --json` -> SHA256SUMS, one pg_dump -Fc,
#      restore into a NEW network-isolated container (`--network none`), FORCE RLS check, audit-chain linkage
#      (HMAC only when the operator supplies the key), row counts/digests; any failure fails the drill;
#   4. time the whole run (RTO evidence input: proposed RTO 2 h is a target only after a measured drill, A10);
#   5. write brain_nexus_restore_drill_last_success_timestamp_seconds + duration for node-exporter
#      (alert rule BrainNexusRestoreDrillStale);
#   6. remove the decrypted work directory (the encrypted archive stays on the remote).
# The output is engineering input for a W27 restore receipt, which a named human records; this script writes none.
# After a REAL restore (not a drill) run `deploy_db.py post-restore --confirm-restored` (DEPLOYMENT.md §5).
#
#   restore_drill.example.sh /etc/brain-nexus/backup.env [ARCHIVE_NAME]
# Safe default: BN_RESTORE_DRILL_DRY_RUN=1 prints the plan and exits.
set -euo pipefail
umask 077

ENV_FILE="${1:-/etc/brain-nexus/backup.env}"
ARCHIVE="${2:-}"
[ -r "$ENV_FILE" ] || { echo "restore-drill: env file $ENV_FILE not readable" >&2; exit 2; }
# Mission 38 lane H: the env file is read LITERALLY (never `source`d: it sits next to secret paths and must not be
# able to run code). Lines: BN_NAME=value, optional matching outer quotes; command substitution and backticks are
# refused. Values from the file win over the environment, as before.
while IFS= read -r _line || [ -n "$_line" ]; do
  _line="${_line%$'\r'}"
  case "$_line" in ''|'#'*) continue ;; esac
  _k="${_line%%=*}"; _v="${_line#*=}"
  [[ "$_line" == *=* && "$_k" =~ ^BN_[A-Z0-9_]+$ ]] || { echo "restore-drill: $ENV_FILE: expected BN_NAME=value lines" >&2; exit 2; }
  case "$_v" in \"*\") _v="${_v#\"}"; _v="${_v%\"}" ;; \'*\') _v="${_v#\'}"; _v="${_v%\'}" ;; esac
  case "$_v" in *'$('*|*'`'*) echo "restore-drill: $ENV_FILE: $_k: command substitution is not allowed" >&2; exit 2 ;; esac
  export "$_k=$_v"
done <"$ENV_FILE"
unset _line _k _v

: "${BN_DEPLOY_ENV:?staging|production}"
: "${BN_BACKUP_RCLONE_REMOTE:?rclone remote:path of the encrypted archives}"
: "${BN_NODE_TEXTFILE_DIR:?node-exporter textfile directory}"
: "${BN_RESTORE_DRILL_ROOT:?work directory root on the drill host, e.g. /var/backups/brain-nexus-drill}"
: "${BN_RESTORE_DRILL_REPO:?path of the checked-out release commit (scripts/restore_verify.py)}"
BN_RESTORE_DRILL_DRY_RUN="${BN_RESTORE_DRILL_DRY_RUN:-1}"

case "$BN_DEPLOY_ENV" in staging|production) ;; *) echo "restore-drill: BN_DEPLOY_ENV must be staging|production" >&2; exit 2 ;; esac
case "$BN_RESTORE_DRILL_ROOT" in /var/backups/*|/srv/backups/*) ;; *) echo "restore-drill: BN_RESTORE_DRILL_ROOT must live under /var/backups or /srv/backups" >&2; exit 2 ;; esac
case "$ARCHIVE" in ""|brain-nexus-"$BN_DEPLOY_ENV"-*.tar.age) ;; *) echo "restore-drill: archive name must be brain-nexus-$BN_DEPLOY_ENV-<UTC>.tar.age" >&2; exit 2 ;; esac

if [ "$BN_RESTORE_DRILL_DRY_RUN" != "0" ]; then
  echo "restore-drill (DRY RUN): would fetch ${ARCHIVE:-<newest>} from $BN_BACKUP_RCLONE_REMOTE/$BN_DEPLOY_ENV/, verify its"
  echo "  .sha256, decrypt with \$BN_RESTORE_DRILL_AGE_IDENTITY_FILE into $BN_RESTORE_DRILL_ROOT/<run>, run"
  echo "  restore_verify.py --backup <run>/<db> for [${BN_BACKUP_DATABASES:-?}] (throwaway --network none containers),"
  echo "  write the drill freshness metric and remove the decrypted copy."
  exit 0
fi

: "${BN_RESTORE_DRILL_AGE_IDENTITY_FILE:?age identity (private key) file brought to the drill host for this drill}"
: "${BN_BACKUP_DATABASES:?space-separated DB names}"
command -v age >/dev/null && command -v rclone >/dev/null && command -v sha256sum >/dev/null && command -v python3 >/dev/null \
  || { echo "restore-drill: age, rclone, sha256sum and python3 are required" >&2; exit 2; }

start="$(date -u +%s)"
work="$(mktemp -d "$BN_RESTORE_DRILL_ROOT/drill.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
remote="$BN_BACKUP_RCLONE_REMOTE/$BN_DEPLOY_ENV"
if [ -z "$ARCHIVE" ]; then
  ARCHIVE="$(rclone lsf "$remote/" --include "brain-nexus-$BN_DEPLOY_ENV-*.tar.age" | sort | tail -n 1)"
  [ -n "$ARCHIVE" ] || { echo "restore-drill: no archive found on $remote" >&2; exit 1; }
fi
rclone copy "$remote/$ARCHIVE" "$work/" && rclone copy "$remote/$ARCHIVE.sha256" "$work/"
(cd "$work" && sha256sum -c --quiet "$ARCHIVE.sha256")
age -d -i "$BN_RESTORE_DRILL_AGE_IDENTITY_FILE" -o "$work/run.tar" "$work/$ARCHIVE"
mkdir "$work/run" && tar -C "$work/run" -xf "$work/run.tar" && rm -f "$work/run.tar" "$work/$ARCHIVE"
ts_dir="$(find "$work/run" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
[ -n "$ts_dir" ] || { echo "restore-drill: archive contained no run directory" >&2; exit 1; }

rc=0; rows=""
for db in $BN_BACKUP_DATABASES; do
  case "$db" in *[!A-Za-z0-9_]*|"") echo "restore-drill: invalid DB name $db" >&2; exit 2 ;; esac
  echo "== restore-drill: $db"
  kind=(); [ "$db" = "${BN_BACKUP_DATABASES%% *}" ] || kind=(--counts-only)  # the first is the application database
  python3 -I "$BN_RESTORE_DRILL_REPO/apps/backend/scripts/restore_verify.py" --backup "$ts_dir/$db" "${kind[@]}" --json \
    >"$work/$db.verify.json" || rc=$?
  cat "$work/$db.verify.json"
  [ "$rc" -eq 0 ] || { echo "restore-drill: $db FAILED (exit $rc)" >&2; break; }
  [ "${#kind[@]}" -ne 0 ] || rows="$(python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1], "rb")).get("compared") or {}).get("rows", ""))' "$work/$db.verify.json")"
done
[ "$rc" -eq 0 ] || exit "$rc"

dur=$(( $(date -u +%s) - start ))
metric="$BN_NODE_TEXTFILE_DIR/brain_nexus_restore_drill.prom"
{
  printf '# HELP brain_nexus_restore_drill_last_success_timestamp_seconds Last verified restore drill (UTC epoch).\n'
  printf '# TYPE brain_nexus_restore_drill_last_success_timestamp_seconds gauge\n'
  printf 'brain_nexus_restore_drill_last_success_timestamp_seconds{deploy_env="%s"} %s\n' "$BN_DEPLOY_ENV" "$(date -u +%s)"
  printf '# HELP brain_nexus_restore_drill_duration_seconds Wall time of the last verified restore drill.\n'
  printf '# TYPE brain_nexus_restore_drill_duration_seconds gauge\n'
  printf 'brain_nexus_restore_drill_duration_seconds{deploy_env="%s"} %s\n' "$BN_DEPLOY_ENV" "$dur"
  if [ -n "$rows" ]; then
    printf '# HELP brain_nexus_restore_drill_compared_rows Rows of the application database, all as they were at the backup.\n'
    printf '# TYPE brain_nexus_restore_drill_compared_rows gauge\nbrain_nexus_restore_drill_compared_rows{deploy_env="%s"} %s\n' "$BN_DEPLOY_ENV" "$rows"
  fi
} >"$metric.tmp"
mv "$metric.tmp" "$metric"
echo "restore-drill: OK $ARCHIVE in ${dur}s (record a W27 restore receipt by a named human; RTO target only after review)"
