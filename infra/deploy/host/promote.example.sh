#!/usr/bin/env bash
# BRAIN NEXUS: an installed STAGING server gets PRODUCTION rules, on the same server, without a new installation. TEMPLATE: run as root,
# from the release folder that runs now.
# ONLY ALLOWED AFTER T19 (staging test), T47 (independent review) and T50 (GO) ARE SIGNED BY PEOPLE. This script cannot see these
# signatures, asks for none and replaces none. It opens no gate, no provider and no publishing: production stays on HOLD for those.
#   promote.sh check FORM                         staging goes on working: is everything there? Fetches the images. Changes no setting
#   bn stop; bn up -d --wait postgres; install.sh backup       from here on nobody can work
#   promote.sh production FORM --confirm production    settings with production rules; the staging containers go, every staging volume stays
#   install.sh check, database, temporal; move_data.sh check DIR, restore DIR; install.sh backup, migrate; move_data.sh finish;
#   install.sh start, health
#   promote.sh back --confirm staging             the way back, before or after the first production start
# FORM = the form of this server (server.env) with BN_DEPLOY_ENV=production, three images by digest and the bucket for the record of deletions.
# Same as before: both addresses, every internal secret (also the key and the key id of the audit trail, and what opens the provider keys
# that were entered on the page Providers), certificates, rclone.conf.
# New and empty beside the old ones: containers, networks, volumes, the database cluster. move_data.sh fills them and compares every row.
# After a production start the way back does not take along what was made in production: staging does not know it.
set -euo pipefail
unset BN_DEPLOY_ENV   # an exported value would win over deploy.env in Docker Compose and reach the other installation
E=/etc/brain-nexus; KEEP=/etc/brain-nexus.staging; STATE=/var/lib/brain-nexus; P=$STATE/promotion; B=/var/backups/brain-nexus
die() { echo "promote: $*" >&2; exit 2; }
say() { echo "promote: $*"; }
[ "$(id -u)" -eq 0 ] || die "run with sudo"
REL="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"; D="$REL/infra/deploy"
val() { sed -n "s/^$1=//p" "${2:-$E/deploy.env}" 2>/dev/null | tail -1 | tr -d "\r\"'"; }
bn() { /usr/local/sbin/bn --progress quiet "$@"; }
of() { docker ps -aq --filter "label=com.docker.compose.project=brain-nexus-$1"; }   # staging|production -> its containers
volumes() { docker volume ls -q | grep "^brain-nexus-$1-" | grep -v -- '-back-' || true; }
place() { docker volume inspect -f '{{.Mountpoint}}' "$1" 2>/dev/null; }
working() { # staging|production -> services other than PostgreSQL that run
  docker ps --filter "label=com.docker.compose.project=brain-nexus-$1" --format '{{.Label "com.docker.compose.service"}}' | grep -vx postgres | sort -u | tr '\n' ' ' || true; }
gone() { bn --profile "*" down --remove-orphans >/dev/null 2>&1 || true; [ -z "$(of "$1")" ] || die "old containers of $1 are still there: repeat this step"
  [ -z "$(docker network ls -q --filter "label=com.docker.compose.project=brain-nexus-$1")" ] || die "a network of $1 is still used by another container: take it off, then repeat this step"; }   # never -v
ledger() { docker run --rm --network none --user 0:0 --entrypoint python -v "$1:/a:ro" -v "$2:/b" "$(val BN_BACKEND_IMAGE)" -c "$LEDGER" "$3"; }
# /a = the record of deletions to take, /b = where it goes. It only ever grows: another content is refused, never overwritten.
LEDGER='
import os, shutil, sys
a, b = "/a/ledger.jsonl", "/b/ledger.jsonl"
old, new = (open(p, "rb").read() if os.path.exists(p) else b"" for p in (b, a))
if not new.startswith(old): sys.exit("the two records of deletions are different: a person has to look at them")
if sys.argv[1] == "copy" and new != old:
    s = os.stat(a); shutil.copyfile(a, b + ".new"); os.chown(b + ".new", s.st_uid, s.st_gid); os.chmod(b + ".new", s.st_mode & 0o777); os.replace(b + ".new", b)
r = os.stat("/a"); os.chown("/b", r.st_uid, r.st_gid); os.chmod("/b", r.st_mode & 0o7777)
print(new.count(b"\n"))
'
# The secrets that run now against the ones of the new files. "take": the running ones become the secrets of the new kind of server.
SECRETS='
import os, sys
how, now, new = sys.argv[1:4]
F = {"app.env": ("BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_PROTO_AUDIT_KEY_ID", "BN_MEDIA_ACCESS_SIGNING_KEY", "BN_METRICS_TOKEN", "BN_IDP_CLIENT_SECRET_VALUE"),
     "db-server.env": ("POSTGRES_PASSWORD",), "temporal.env": ("POSTGRES_PWD",), "idp.env": ("KC_DB_PASSWORD", "KC_BOOTSTRAP_ADMIN_CLIENT_SECRET"),
     "youtube-connect.env": ("BN_YOUTUBE_TOKEN_KEY",), "people.env": ("BN_IDP_PEOPLE_SECRET",),
     "generation.env": ("BN_PROVIDER_KEYBOX_SECRET",), "web.env": ("BN_WEB_KEYBOX_SECRET",), "publisher.env": ("BN_PUBLISHER_KEYBOX_SECRET",)}
def read(p):
    return dict(l.rstrip("\r\n").split("=", 1) for l in open(p, encoding="utf-8") if "=" in l and not l.startswith("#")) if os.path.exists(p) else {}
live = {k: read(os.path.join(now, f)).get(k, "") for f, ks in F.items() for k in ks}
if lost := [k for k, v in live.items() if not v]: sys.exit("not found in the running settings: " + ", ".join(lost))
have = read(new) if how == "take" else {k: read(os.path.join(new, f)).get(k, "") for f, ks in F.items() for k in ks}
if bad := [k for k, v in live.items() if (k in have or how == "same") and have.get(k) != v]: sys.exit("another value than the one that runs now: " + ", ".join(bad))
live_and_name = {**live, "BN_INSTALLED_AS": "staging"}   # not a secret: under this name the keys of the page Providers and the media outside were stored
if how == "take" and any(k not in have for k in live_and_name):
    os.makedirs(os.path.dirname(new), mode=0o700, exist_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w", encoding="utf-8") as h:
        if not have: h.write("# Internal secrets, taken over unchanged from the staging installation of this server. Never in Git, chat or mail.\n")
        for k, v in live_and_name.items():
            if k not in have: h.write(f"{k}={v}\n")
print(len(live))
'

by_itself() { # brain-nexus-release installs releases without a person: never while the rules of the server change
  [ "$(systemctl is-enabled brain-nexus-release.timer 2>/dev/null || true)" != enabled ] || die "releases install themselves on this server. First: brain-nexus-release disable   (afterwards enable it again, with the form of the new rules)"
  case "$(systemctl show -p ActiveState --value brain-nexus-release.service 2>/dev/null || true)" in active|activating|deactivating) die "brain-nexus-release works at this moment: wait for its end" ;; esac; }

look() { # FORM: everything that can be known without stopping staging; writes only next to the form
  FORM="$1"; [ -r "$FORM" ] || die "no form $FORM"; FORM="$(cd "$(dirname "$FORM")" && pwd)/$(basename "$FORM")"
  [ "$(val BN_DEPLOY_ENV)" = staging ] || die "this server is not installed with staging rules"
  [ "$(val BN_DEPLOY_ENV "$FORM")" = production ] || die "BN_DEPLOY_ENV in $FORM must be production"
  local k v n vols
  for k in BN_PUBLIC_HOST BN_AUTH_HOST; do [ "$(val $k "$FORM")" = "$(val $k)" ] || die "$k in the form is not the address of this server. Accounts and links belong to the address: it stays the same"; done
  for k in BN_BACKEND_IMAGE BN_FRONTEND_IMAGE BN_MEDIA_WORKER_IMAGE; do [[ "$(val $k "$FORM")" =~ ^[^@[:space:]]+@sha256:[0-9a-f]{64}$ ]] || die "$k must be an image by digest (GitHub -> Actions -> Release images)"; done
  vols="$(volumes production | tr '\n' ' ')"
  [ -z "$vols" ] && [ -z "$(of production)" ] || die "there are parts of an earlier attempt: $vols. First: promote.sh back --confirm staging"
  NEW="$(dirname "$FORM")/production"
  python3 -I -c "$SECRETS" take "$E/secrets" "$NEW/internal-secrets.env" >/dev/null || die "internal secrets: nothing was changed"
  python3 "$D/host/make_server_files.example.py" "$FORM" || die "fill what is missing in $FORM, then repeat. Nothing was changed"
  n="$(python3 -I -c "$SECRETS" same "$E/secrets" "$NEW/etc-brain-nexus/secrets")" || die "a value in the form would replace a secret that the data depends on. Nothing was changed"
  say "$n internal secrets stay the same, with the key and the key id of the audit trail"
  # files and databases of staging: as the restored copy, then twice in the next backup
  bytes=0; for v in media production-runs generation-paid pgdata; do k="$(place "brain-nexus-staging-$v")" || continue
    [ -d "$k" ] || die "brain-nexus-staging-$v is not on this server's disk"; bytes=$((bytes + $(du -sb "$k" | cut -f1))); done
  free="$(df -B1 --output=avail "$(docker info -f '{{.DockerRootDir}}')" | tail -1)"; need=$((3 * bytes + 2000000000))
  [ "$free" -gt "$need" ] || die "not enough disk: about $((need / 1000000000)) GB are needed, $((free / 1000000000)) GB are free. Nothing was changed"
  for k in BN_BACKEND_IMAGE BN_FRONTEND_IMAGE BN_MEDIA_WORKER_IMAGE; do docker pull -q "$(val $k "$FORM")" >/dev/null || die "the image of $k cannot be fetched"; done
  say "form complete, same addresses, images there, disk is enough"
}
fresh_backup() { # -> RUN: the finished backup that was begun after the last service had stopped
  local on ts at c end; on="$(working staging)"; [ -z "$on" ] || die "still running: $on. First: bn stop; bn up -d --wait postgres; install.sh backup"
  ! systemctl is-active --quiet brain-nexus-backup.service || die "a backup is running: wait for its end"
  ts="$(readlink "$B/premigrate/CURRENT" || true)"; [[ "$ts" =~ ^([0-9]{8})T([0-9]{2})([0-9]{2})([0-9]{2})Z$ ]] || die "there is no finished backup"
  RUN="$B/staging/$ts"; at="$(date -u -d "${BASH_REMATCH[1]} ${BASH_REMATCH[2]}:${BASH_REMATCH[3]}:${BASH_REMATCH[4]}" +%s)"
  [ -d "$RUN/volumes" ] && [ -s "$B/staging/brain-nexus-staging-$ts.tar.age" ] || die "the last finished backup $ts is not on this server any more: make a new one"
  [ $(($(date +%s) - at)) -lt 10800 ] || die "the last finished backup is older than three hours: make a new one"
  c=0; for id in $(of staging); do [ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")" != postgres ] || continue
    end="$(docker inspect -f '{{.State.FinishedAt}}' "$id")"; [[ "$end" != 0001-* ]] || continue; c=$((c + 1))
    [ "$(date -u -d "$end" +%s)" -lt "$at" ] || die "the last backup was begun before everything had stopped: make a new one (install.sh backup)"; done
  [ "$c" -gt 0 ] || die "the stopped staging containers are not there: nobody can say whether the backup holds the last changes"
  for c in "$RUN"/*/SHA256SUMS; do (cd "$(dirname "$c")" && sha256sum -c --quiet --strict SHA256SUMS) || die "the backup $ts is damaged"; done
}

case "${1:-}" in
  check)
    [ $# -eq 2 ] || die "check FORM"; look "$2"
    say "ready. The switch needs a time without visitors: bn stop; bn up -d --wait postgres; install.sh backup; then promote.sh production"; say "check done" ;;
  production)
    [ $# -eq 4 ] && [ "$3 $4" = "--confirm production" ] || die "production FORM --confirm production    (only after T19, T47 and T50 are signed by people)"
    say "this step is only allowed after T19, T47 and T50 are signed by people. It does not check that and signs nothing"
    by_itself; [ ! -e "$STATE/release/current.json" ] || die "an installation that began by itself is not ended: brain-nexus-release status"
    look "$2"; fresh_backup; say "backup ${RUN##*/}: begun after everything had stopped, finished, whole"
    [ ! -e "$KEEP" ] || die "$KEEP exists: an earlier switch was not ended"
    systemctl stop brain-nexus-backup.timer 2>/dev/null || true   # install.sh backup switches it on again
    rm -rf -- "$KEEP.new"; install -d -m 0700 "$KEEP.new"
    (cd "$E" && cp -a deploy.env backend.config.env backup.env backup-recipients.txt proxy secrets "$KEEP.new/"); cp -a /usr/local/sbin/bn "$KEEP.new/bn"
    git -C "$REL" rev-parse HEAD >"$KEEP.new/release"; mv "$KEEP.new" "$KEEP"
    gone staging
    install -d -m 0755 "$STATE"; printf 'from staging %s\n' "$RUN" >"$P"
    rm -f "$E/deploy.env"
    bash "$D/host/install.example.sh" files "$FORM" || die "the production settings were not made. Way back: promote.sh back --confirm staging"
    t=brain-nexus-production-tombstones
    docker volume create --label com.docker.compose.project=brain-nexus-production --label com.docker.compose.volume=tombstones "$t" >/dev/null
    n="$(ledger brain-nexus-staging-tombstones "$t" copy)" || die "the record of deletions was not taken over. Way back: promote.sh back --confirm staging"
    say "record of deletions taken over: $n entries. move_data.sh finish brings it to the bucket outside"
    say "production settings are in place. Every volume of staging is as it was"
    say "next: install.sh check, database, temporal; then move_data.sh check $RUN and restore $RUN; install.sh backup, migrate; move_data.sh finish; install.sh start, health"
    say "when production has proved itself, a person deletes the old installation (then there is no way back any more):"
    echo "  docker volume rm $(volumes staging | tr '\n' ' ')"; echo "  rm -r $KEEP $B/staging $(dirname "$FORM")/staging"
    say "production done" ;;
  back)
    [ $# -eq 3 ] && [ "$2 $3" = "--confirm staging" ] || die "back --confirm staging"
    by_itself
    [ -s "$KEEP/deploy.env" ] && [ "$(val BN_DEPLOY_ENV "$KEEP/deploy.env")" = staging ] || die "there is no kept staging installation"
    [ "$(git -C "$REL" rev-parse HEAD)" = "$(cat "$KEEP/release")" ] || die "first: git checkout $(cat "$KEEP/release")   (the release that staging ran)"
    on="$(working production)"; [ -z "$on" ] || die "still running: $on. First: bn stop"
    started=0; ! grep -qE '^(started|after a start)' "$P" 2>/dev/null || started=1
    if [ -s "$E/deploy.env" ]; then gone production; else [ -z "$(of production)" ] || die "containers of production are still there"; fi
    systemctl stop brain-nexus-backup.timer 2>/dev/null || true
    echo "back begun" >"$P"; [ "$started" = 0 ] || echo "after a start" >>"$P"   # install.sh start refuses until the last line below
    (cd "$KEEP" && cp -a deploy.env backend.config.env backup.env backup-recipients.txt proxy secrets "$E/"); cp -a "$KEEP/bn" /usr/local/sbin/bn
    # a deletion or a withdrawn consent in production stays one
    if docker volume inspect brain-nexus-production-tombstones >/dev/null 2>&1; then
      n="$(ledger brain-nexus-production-tombstones brain-nexus-staging-tombstones copy)" || die "the record of deletions: do not start this server"; say "record of deletions: $n entries, with the ones made in production"; fi
    ts="$(date -u +%Y%m%d%H%M%S)"; kept=""
    for v in $(volumes production); do   # another name each, so that a second switch finds nothing in its way
      at="$(place "$v")"; [ -d "$at" ] || die "$v is not on this server's disk"; docker volume create "$v-back-$ts" >/dev/null; to="$(place "$v-back-$ts")"
      rmdir "$to"; mv -T "$at" "$to"; docker volume rm "$v" >/dev/null; kept+=" $v-back-$ts"; done
    for m in "$STATE/data-move" "$STATE/release/current.json"; do [ ! -e "$m" ] || mv "$m" "$m.back-$ts"; done
    if [ "$started" = 1 ]; then
      bn up -d --wait postgres
      bn run --rm --no-deps -T --env-from-file "$E/secrets/migration.env" backend python scripts/deploy_db.py post-restore --confirm-restored --again >/dev/null \
        || die "the record of deletions could not be applied: do not start this server"
      say "deletions made in production are applied here; every session ended; what could be paid or published twice waits for a person"; fi
    mv "$P" "$P.back-$ts"; mv "$KEEP" "$KEEP.back-$ts"
    say "staging settings are in place, with the data of the moment of the switch"
    [ "$started" = 0 ] || say "WHAT WAS MADE IN PRODUCTION SINCE THEN IS NOT IN STAGING. It is kept, not deleted, in the volumes below"
    say "next: install.sh start, health, backup"; say "a person deletes what is left of production when nobody needs it any more:"
    [ -z "$kept" ] || echo "  docker volume rm$kept"; echo "  rm -r $KEEP.back-$ts"
    say "back done" ;;
  *) sed -n '2,17p' "$0" >&2; exit 2 ;;
esac
