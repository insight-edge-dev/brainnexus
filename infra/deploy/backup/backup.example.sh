#!/usr/bin/env bash
# BRAIN NEXUS nightly backup job TEMPLATE (staging/production). PREPARED, NEVER EXECUTED BY THE PROJECT.
# Plan: docs/operations/VPS_DEPLOYMENT_PLAN.md §8.2 (T24 / R21-05 / R11-04; Part 19 "Offsite encrypted object
# storage/backups, restore drill"). Production HOLD.
#
# One run:
#   1. pg_dump -Fc of the application DB and of each Temporal DB, each into its OWN directory with SHA256SUMS, i.e. the
#      exact layout that `scripts/deploy_db.py migrate --backup-dir DIR` and `scripts/restore_verify.py --backup DIR`
#      verify (exactly one *.dump + SHA256SUMS per directory), with expected_status.json: the rows and digests of the same
#      moment, which the restore drill compares (consistent_dump.sh, installed beside this script);
#   2. verify the checksums locally; copy the volumes of BN_BACKUP_VOLUMES (media, production runs);
#   3. tar + encrypt the run with `age` to the owner-held PUBLIC recipient(s) (the private key stays offline);
#   4. copy the encrypted archive off-host with `rclone` (remote configured on the host, credentials outside Git) and
#      verify it (rclone check --one-way);
#   5. mirror the primary object-store bucket to the off-host backup bucket, keeping deleted/changed objects;
#   6. write the freshness metric brain_nexus_backup_last_success_timestamp_seconds for node-exporter (alert: 26 h);
#   7. copy the application dump to <root>/premigrate/CURRENT, readable by the migration job only;
#   8. prune LOCAL run directories older than BN_BACKUP_LOCAL_KEEP_DAYS (only inside BN_BACKUP_ROOT).
# Off-host retention is enforced by the bucket's lifecycle policy (owner decision D-6), not by this script.
#
# Safe defaults: BN_BACKUP_DRY_RUN=1 prints the plan and exits. Nothing here is destructive to any database.
# Continuous WAL archiving (RPO <= 15 min) is configured separately with the PITR tool chosen under D-7.
set -euo pipefail
umask 077

ENV_FILE="${1:-/etc/brain-nexus/backup.env}"
[ -r "$ENV_FILE" ] || { echo "backup: env file $ENV_FILE not readable (template: infra/deploy/backup/backup.env.example)" >&2; exit 2; }
# Mission 38 lane H: the env file is read LITERALLY (never `source`d: it sits next to secret paths and must not be
# able to run code). Lines: BN_NAME=value, optional matching outer quotes; command substitution and backticks are
# refused. Values from the file win over the environment, as before.
while IFS= read -r _line || [ -n "$_line" ]; do
  _line="${_line%$'\r'}"
  case "$_line" in ''|'#'*) continue ;; esac
  _k="${_line%%=*}"; _v="${_line#*=}"
  [[ "$_line" == *=* && "$_k" =~ ^BN_[A-Z0-9_]+$ ]] || { echo "backup: $ENV_FILE: expected BN_NAME=value lines" >&2; exit 2; }
  case "$_v" in \"*\") _v="${_v#\"}"; _v="${_v%\"}" ;; \'*\') _v="${_v#\'}"; _v="${_v%\'}" ;; esac
  case "$_v" in *'$('*|*'`'*) echo "backup: $ENV_FILE: $_k: command substitution is not allowed" >&2; exit 2 ;; esac
  export "$_k=$_v"
done <"$ENV_FILE"
unset _line _k _v

: "${BN_DEPLOY_ENV:?staging|production}"
: "${BN_BACKUP_ROOT:?local staging directory, e.g. /var/backups/brain-nexus}"
: "${BN_BACKUP_PG_MODE:?bundled|remote}"
: "${BN_BACKUP_DATABASES:?space-separated DB names, app DB first}"
: "${BN_BACKUP_AGE_RECIPIENTS_FILE:?file with age PUBLIC recipients}"
: "${BN_BACKUP_RCLONE_REMOTE:?rclone remote:path for encrypted archives (off-host, provider P2)}"
: "${BN_NODE_TEXTFILE_DIR:?node-exporter textfile directory}"
BN_BACKUP_DRY_RUN="${BN_BACKUP_DRY_RUN:-1}"
BN_BACKUP_LOCAL_KEEP_DAYS="${BN_BACKUP_LOCAL_KEEP_DAYS:-3}"

case "$BN_DEPLOY_ENV" in staging|production) ;; *) echo "backup: BN_DEPLOY_ENV must be staging|production" >&2; exit 2 ;; esac
case "$BN_BACKUP_ROOT" in /var/backups/*|/srv/backups/*) ;; *) echo "backup: BN_BACKUP_ROOT must live under /var/backups or /srv/backups" >&2; exit 2 ;; esac

ts="$(date -u +%Y%m%dT%H%M%SZ)"
run="$BN_BACKUP_ROOT/$BN_DEPLOY_ENV/$ts"

if [ "$BN_BACKUP_DRY_RUN" != "0" ]; then
  echo "backup (DRY RUN): would dump [$BN_BACKUP_DATABASES] and volumes [${BN_BACKUP_VOLUMES:-none}] via $BN_BACKUP_PG_MODE into $run/<db>/{<db>.dump,SHA256SUMS},"
  echo "  encrypt to $(wc -l 2>/dev/null <"$BN_BACKUP_AGE_RECIPIENTS_FILE" || echo '?') age recipient(s), copy to $BN_BACKUP_RCLONE_REMOTE,"
  echo "  mirror ${BN_BACKUP_OBJECTSTORE_SOURCE:-<no object store configured>} -> ${BN_BACKUP_OBJECTSTORE_TARGET:-<none>}."
  echo "  Set BN_BACKUP_DRY_RUN=0 in $ENV_FILE only after the owner approved the backup storage (D-6)."
  exit 0
fi

# Mission 45: nothing leaves this server without the name of the person who approved the destination, the day and the region.
for v in BN_BACKUP_APPROVED_BY BN_BACKUP_APPROVED_ON BN_BACKUP_REGION BN_BACKUP_KEEP_DAYS; do
  case "${!v:-}" in ""|REPLACE*) echo "backup: $v is empty: no person has approved the destination $BN_BACKUP_RCLONE_REMOTE. Nothing was dumped or sent." >&2; exit 2 ;; esac
done
if grep -qi 'AGE-SECRET-KEY-' "$BN_BACKUP_AGE_RECIPIENTS_FILE"; then
  echo "backup: $BN_BACKUP_AGE_RECIPIENTS_FILE holds a PRIVATE key; only public recipients (age1...) belong there. Nothing was dumped or sent." >&2; exit 2
fi

command -v age >/dev/null && command -v rclone >/dev/null && command -v sha256sum >/dev/null \
  || { echo "backup: age, rclone and sha256sum are required (pinned versions; T01)" >&2; exit 2; }

LIB="${BN_BACKUP_LIB:-$(dirname "${BASH_SOURCE[0]}")/consistent_dump.sh}"
[ -r "$LIB" ] || { echo "backup: $LIB is missing (infra/deploy/backup/consistent_dump.sh, beside this script)" >&2; exit 2; }
# shellcheck source=consistent_dump.sh
. "$LIB"
pg_tool() { # psql|pg_dump args
  local tool="$1"; shift
  case "$BN_BACKUP_PG_MODE" in
    bundled)
      # The bundled-db container of infra/deploy/compose.yml; credentials come from its own environment.
      docker exec -i "${BN_BACKUP_PG_CONTAINER:?bundled postgres container name}" \
        sh -c 'tool="$1"; shift; exec "$tool" -U "$POSTGRES_USER" "$@"' _ "$tool" "$@" ;;
    remote)
      # Managed/remote PostgreSQL: a dedicated backup role; libpq settings from an env file outside the repo
      # (PGHOST, PGPORT, PGUSER, PGPASSWORD or PGPASSFILE, PGSSLMODE=verify-full). Client image digest-pinned (T01).
      docker run --rm -i --network "${BN_BACKUP_PG_NETWORK:-host}" \
        --env-file "${BN_BACKUP_PG_ENV_FILE:?libpq env file for the backup role}" \
        "${BN_BACKUP_PG_CLIENT_IMAGE:?digest-pinned postgres:16 client image}" \
        "$tool" "$@" ;;
    *) echo "backup: BN_BACKUP_PG_MODE must be bundled|remote" >&2; return 2 ;;
  esac
}

mkdir -p "$run"
for db in $BN_BACKUP_DATABASES; do
  case "$db" in *[!A-Za-z0-9_]*|"") echo "backup: invalid DB name $db" >&2; exit 2 ;; esac
  d="$run/$db"; mkdir -p "$d"
  consistent_dump "$db" "$d/$db.dump" "$d/expected_status.json" || { echo "backup: no dump, or no count of its rows, for $db" >&2; exit 1; }
  (cd "$d" && sha256sum "$db.dump" expected_status.json >SHA256SUMS && sha256sum -c --quiet SHA256SUMS)
done

# Volumes (media, production runs): read only, by a throwaway container without a network. The databases
# were dumped first, so every file a dump names is in the copy or newer.
# What a provider was paid for and answered with cannot be made again for free: its volume always goes along once it exists.
paid="brain-nexus-$BN_DEPLOY_ENV-generation-paid"
case " ${BN_BACKUP_VOLUMES:-} " in "  "|*" $paid "*) ;; *) ! docker volume inspect "$paid" >/dev/null 2>&1 || BN_BACKUP_VOLUMES="$BN_BACKUP_VOLUMES $paid" ;; esac
for v in ${BN_BACKUP_VOLUMES:-}; do
  case "$v" in brain-nexus-"$BN_DEPLOY_ENV"-*[!A-Za-z0-9_-]*|"") echo "backup: invalid volume name $v" >&2; exit 2 ;;
    brain-nexus-"$BN_DEPLOY_ENV"-*) ;; *) echo "backup: volume $v is not of $BN_DEPLOY_ENV" >&2; exit 2 ;; esac
  docker volume inspect "$v" >/dev/null
  mkdir -p "$run/volumes"
  docker run --rm --network none --read-only --user 0:0 -v "$v:/v:ro" --entrypoint tar \
    "$(docker inspect -f '{{.Config.Image}}' "${BN_BACKUP_PG_CONTAINER:?an image with tar: the bundled postgres container}")" \
    -C /v -cf - . >"$run/volumes/$v.tar"
done
# Media that is also at Cloudinary: this backup holds the copies of this server's disk. It never reads Cloudinary, so it says how many files
# are noted there and how many of those have no copy on the disk (those are NOT in this backup).
case " ${BN_BACKUP_VOLUMES:-} " in *" brain-nexus-$BN_DEPLOY_ENV-media "*)
  tar -tf "$run/volumes/brain-nexus-$BN_DEPLOY_ENV-media.tar" | awk -F/ '
    $2=="_cloudinary" && $5=="objects" && sub(/\.json$/, "", $6) { there[$3"/"$4"/"$6]=1 }
    $2!="_cloudinary" && $4=="objects" && $6!="" { here[$2"/"$3"/"$6]=1 }
    END { for (k in there) { n++; if (!(k in here)) m++ }
      if (n) printf "backup: %d media files are also at Cloudinary (not read by this backup); %d of them have no copy on this server and are NOT in this backup\n", n, m }' ;;
esac

archive="$BN_BACKUP_ROOT/$BN_DEPLOY_ENV/brain-nexus-$BN_DEPLOY_ENV-$ts.tar.age"
tar -C "$BN_BACKUP_ROOT/$BN_DEPLOY_ENV" -cf - "$ts" | age -R "$BN_BACKUP_AGE_RECIPIENTS_FILE" -o "$archive"
(cd "$(dirname "$archive")" && sha256sum "$(basename "$archive")" >"$(basename "$archive").sha256")

rclone copy "$archive" "$BN_BACKUP_RCLONE_REMOTE/$BN_DEPLOY_ENV/" --immutable
rclone copy "$archive.sha256" "$BN_BACKUP_RCLONE_REMOTE/$BN_DEPLOY_ENV/" --immutable
rclone check "$(dirname "$archive")" "$BN_BACKUP_RCLONE_REMOTE/$BN_DEPLOY_ENV/" --one-way \
  --include "$(basename "$archive")" --include "$(basename "$archive").sha256"

if [ -n "${BN_BACKUP_OBJECTSTORE_SOURCE:-}" ]; then
  : "${BN_BACKUP_OBJECTSTORE_TARGET:?off-host mirror remote:path}"
  # Changed/deleted objects are moved aside (never lost) into a dated directory on the target.
  rclone sync "$BN_BACKUP_OBJECTSTORE_SOURCE" "$BN_BACKUP_OBJECTSTORE_TARGET/current" \
    --backup-dir "$BN_BACKUP_OBJECTSTORE_TARGET/changed/$ts"
fi

# Freshness metric for node-exporter (atomic write).
metric="$BN_NODE_TEXTFILE_DIR/brain_nexus_backup.prom"
printf '# HELP brain_nexus_backup_last_success_timestamp_seconds Last verified off-host backup (UTC epoch).\n# TYPE brain_nexus_backup_last_success_timestamp_seconds gauge\nbrain_nexus_backup_last_success_timestamp_seconds{deploy_env="%s"} %s\n' \
  "$BN_DEPLOY_ENV" "$(date -u +%s)" >"$metric.tmp"
mv "$metric.tmp" "$metric"

# Copy of the application dump (first DB) for the migration job, which runs as uid 10001 and cannot read the root-only run
# directories. Only that user can read it, nothing can write it, and the directories above stay closed; compose mounts it
# read-only (BN_PREMIGRATE_BACKUP_DIR=<root>/premigrate/CURRENT; deploy_db.py checks the checksum and age <= 180 min).
app_db="${BN_BACKUP_DATABASES%% *}"
pm="$BN_BACKUP_ROOT/premigrate"; mkdir -p "$pm"
install -d -o 10001 -g 10001 -m 0500 "$pm/$ts"
install -p -o 10001 -g 10001 -m 0400 "$run/$app_db/$app_db.dump" "$run/$app_db/expected_status.json" "$run/$app_db/SHA256SUMS" "$pm/$ts/"
(cd "$pm/$ts" && sha256sum -c --quiet SHA256SUMS)
ln -sfn "$ts" "$pm/CURRENT.new" && mv -T "$pm/CURRENT.new" "$pm/CURRENT"

# Local pruning: only run directories / archives inside $BN_BACKUP_ROOT/$BN_DEPLOY_ENV, by name pattern and age.
find "$BN_BACKUP_ROOT/$BN_DEPLOY_ENV" -mindepth 1 -maxdepth 1 -type d -name '20[0-9][0-9][01][0-9][0-3][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z' \
  -mtime "+$BN_BACKUP_LOCAL_KEEP_DAYS" -exec rm -rf -- {} +
find "$pm" -mindepth 1 -maxdepth 1 -type d -name '20[0-9][0-9][01][0-9][0-3][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z' \
  ! -name "$ts" -mtime "+$BN_BACKUP_LOCAL_KEEP_DAYS" -exec rm -rf -- {} +
find "$BN_BACKUP_ROOT/$BN_DEPLOY_ENV" -mindepth 1 -maxdepth 1 -type f -name "brain-nexus-$BN_DEPLOY_ENV-*.tar.age*" \
  -mtime "+$BN_BACKUP_LOCAL_KEEP_DAYS" -delete

echo "backup: OK $ts -> $BN_BACKUP_RCLONE_REMOTE/$BN_DEPLOY_ENV/ (restore drill: scripts/restore_verify.py --backup <decrypted>/$ts/<app-db>)"
