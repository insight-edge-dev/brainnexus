#!/usr/bin/env bash
# One guarded upgrade of the installed Brain Nexus (server with staging rules, images built on the server). Run as root.
#   bn-upgrade.sh look    <new commit>   reads only
#   bn-upgrade.sh prepare <new commit>   fetches, writes the settings files, builds and checks; the website works on
#   bn-upgrade.sh upgrade <new commit>   stop, backup, tables, start, health; the website is away for some minutes
# A fault before the tables change starts the old program again. A fault after that stops here: then only the backup helps (procedure, part 3b).
# It switches nothing on, changes no password, account or form, and deletes no volume.
set -Eeuo pipefail
OLD=5ec74e857974e9eb8d3df44189d27b01bd41fbeb; OLD_T=0135_release_roles; NEW_T=0137_telegram_facebook
R=${BN_UPGRADE_DIR:-/srv/brain-nexus/release}; F=${BN_UPGRADE_FORM:-/root/brain-nexus-setup/server.env}; E=/etc/brain-nexus; DB=brain_nexus_staging
LOG=${BN_UPGRADE_LOG:-/var/log/bn-upgrade.log}; W=/root/brain-nexus-setup/upgrade; step=${1:-}; NEW=${2:-}
say() { echo "upgrade: $*"; }; die() { echo "upgrade: STOPPED: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run as root"
[[ "$step" =~ ^(look|prepare|upgrade)$ && "$NEW" =~ ^[0-9a-f]{40}$ ]] || { sed -n '3,5p' "$0"; exit 2; }
exec 9>/run/bn-upgrade.lock; flock -n 9 || die "it runs already"
touch "$LOG"; chmod 644 "$LOG"; exec > >(tee -a "$LOG") 2>&1; say "== $step $(date -u +%FT%TZ) to ${NEW:0:12}"
install -d -m 700 "$W"; cd "$R"
i() { bash "$R/infra/deploy/host/install.example.sh" "$@"; }
head_() { git log -1 --format=%H; }
ask() { /usr/local/sbin/bn exec -T postgres sh -c 'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$2" -c "$1"' _ "$1" "$DB" </dev/null; }
tables() { ask "SELECT version_num FROM alembic_version"; }
val() { sed -n "s/^$1=//p" "$E/deploy.env" | tail -1; }
files() { i files "$F" | tee "$W/files.out" || return 1; grep -q 'still missing: nothing' "$W/files.out" || { say "the form lacks a value"; return 1; }
  [ -z "${BN_UPGRADE_HOOK:-}" ] || bash "$BN_UPGRADE_HOOK"; }   # only the rehearsal has one
counts() { ask "SELECT c.relname || ' ' || (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM public.%I', c.relname), false, true, '')))[1]::text FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r' AND c.relname<>'alembic_version' ORDER BY 1"; }
no_switch() {  # nothing that reaches the outside may be on
  local x; for x in BN_YOUTUBE_PUBLISH_ENABLED BN_TELEGRAM_PUBLISH_ENABLED BN_FACEBOOK_PUBLISH_ENABLED BN_TELEGRAM_CONNECT_ENABLED BN_FACEBOOK_CONNECT_ENABLED BN_RESEARCH_COLLECTION BN_ALERT_DELIVERY_ENABLED; do
    case "$(val $x)" in ''|0) ;; *) die "$x is on. It must be off for this upgrade";; esac; done; say "ok    publishing, collection and alerts to the outside are off"; }
look() {
  [ -z "$(git status --short)" ] || die "files of the release folder were changed by hand: $(git status --short | head -5)"
  [ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -ge 25 ] || die "less than 25 GB free"
  [ -s "$F" ] || die "no form $F"; [ -s "$E/rclone.conf" ] || die "no place for the backup"
  ! { command -v brain-nexus-release >/dev/null && brain-nexus-release status 2>/dev/null | grep -qi '^ *on\b'; } || die "the update program is on: use the page Releases"
  [ "$(tables)" = "$OLD_T" ] || die "the tables are $(tables), not $OLD_T"; no_switch; say "ok    installed: $(head_), tables $OLD_T"; }

case "$step" in
look)
  [ "$(head_)" = "$OLD" ] || die "installed is $(head_), not $OLD"
  look; i health; say "LOOK done: nothing was changed" ;;

prepare)
  case "$(head_)" in "$OLD"|"$NEW") ;; *) die "installed is $(head_)";; esac; look
  sha256sum "$F" >"$W/form"; git fetch -q origin
  git merge-base --is-ancestor "$OLD" "$NEW" || die "the new commit does not follow the installed one"
  [ -n "${BN_UPGRADE_REHEARSAL:-}" ] || git merge-base --is-ancestor "$NEW" origin/main || die "the new commit is not on main"
  back() { trap - ERR; say "a fault: the files of the old release are written again. The website was not touched"; git checkout -q --detach "$OLD" && files || say "LOOK  the old files could not be written: ask"; exit 1; }
  trap back ERR
  git checkout -q --detach "$NEW"; files || back; i build; i check; (no_switch) || back
  trap - ERR; sha256sum -c --quiet "$W/form" || die "the form was changed"; echo "$NEW" >"$W/prepared"
  say "PREPARE done: the website still runs the old program. Next: upgrade" ;;

upgrade)
  [ "$(cat "$W/prepared" 2>/dev/null)" = "$NEW" ] && [ "$(head_)" = "$NEW" ] || die "first: prepare"
  look; i check
  back() {
    trap - ERR; local now; now="$(tables 2>/dev/null || echo unknown)"
    if [ "$now" = "$OLD_T" ]; then say "a fault before the tables changed: the old program is started again"
      git checkout -q --detach "$OLD" && files && i start && i health && say "BACK on the old release. Nothing was lost" || say "LOOK  the old program did not start: ask at once"; rm -f "$W/prepared"
    else say "A FAULT AFTER THE TABLES CHANGED (tables: $now). Do nothing more here. The backup named above is complete; way back: procedure, part 3b"; fi; exit 1; }
  trap back ERR
  /usr/local/sbin/bn stop; /usr/local/sbin/bn up -d --wait postgres
  counts >"$W/before"; [ "$(wc -l <"$W/before")" -gt 100 ] || { say "the rows could not be counted"; back; }
  i backup; say "backup before the change made at $(date -u +%FT%TZ)"
  i migrate; [ "$(tables)" = "$NEW_T" ] || { say "tables: $(tables)"; back; }
  counts >"$W/after"
  awk 'NR==FNR{a[$1]=$2;next} !($1 in a)||a[$1]<$2{print;bad=1} END{exit bad}' "$W/after" "$W/before" || { say "these tables lost rows"; back; }
  say "ok    $(wc -l <"$W/before") tables of before, $(awk '{n+=$2} END{print n}' "$W/before") rows: none is missing"
  i start; (no_switch) || back; i health | tee "$W/health"
  grep -q 'off   publishing by the application' "$W/health" || { say "publishing is not off"; /usr/local/sbin/bn stop worker-publisher || true; back; }
  trap - ERR; git log -1 --format=%H >>/root/brain-nexus-setup/releases.txt; rm -f "$W/prepared"
  say "UPGRADE done: $(head_), tables $(tables)" ;;
esac
