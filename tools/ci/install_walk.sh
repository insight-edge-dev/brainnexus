#!/usr/bin/env bash
# The first installation of a server, step by step as on the real one, on a throwaway Ubuntu 24.04 machine of GitHub.
#   sudo tools/ci/install_walk.sh operate|recover      both install first; then daily operation, or backup and restore
# Differs from a real server only in: names in /etc/hosts, certificates of a throwaway authority, images made on the machine
# (therefore staging rules), "another provider" is a folder.
# Writes to /etc/brain-nexus: refused outside CI.
set -euo pipefail
PART="${1:?operate or recover}"
[ "${GITHUB_ACTIONS:-}" = true ] && [ ! -e /etc/brain-nexus/deploy.env ] || { echo "only on a throwaway machine" >&2; exit 2; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; H="$ROOT/infra/deploy/host"
say() { echo "walk: $*"; }; fail() { echo "walk: FAILED: $*" >&2; exit 1; }
trap 'rc=$?; [ $rc = 0 ] || { bn ps -a || true; bn logs --tail 25 2>&1 | tail -120 || true; }' EXIT
apt-get -qq update >/dev/null; apt-get -qq install -y age rclone >/dev/null
echo "127.0.0.1 console.bn.test auth.bn.test" >>/etc/hosts
w=/root/setup; install -d -m 0700 $w; age-keygen -o $w/key.txt 2>/dev/null; F=$w/server.env
sed -e 's/^BN_PUBLIC_HOST=$/&console.bn.test/' -e 's/^BN_AUTH_HOST=$/&auth.bn.test/' -e 's/^BN_ACME_EMAIL=$/&nobody@bn.test/' \
  -e 's/REPLACE_BUCKET/backups/' -e 's/^BN_BACKUP_APPROVED_BY=$/&CI rehearsal/' -e 's/^BN_BACKUP_APPROVED_ON=$/&2026-12-28/' -e 's/^BN_BACKUP_REGION=$/&test-1/' \
  "$ROOT/infra/deploy/server.env.example" >$F
i() { echo "::group::install $1"; bash "$H/install.example.sh" "$@"; echo "::endgroup::"; }
bash "$H/install.example.sh" files $F >$w/out 2>&1 && fail "installed with a missing value"; grep -q 'still missing: BN_BACKUP_AGE_PUBLIC_KEY$' $w/out || { cat $w/out; fail "does not name what is missing"; }
sed -i "s/^BN_BACKUP_AGE_PUBLIC_KEY=$/&$(grep -o 'age1[a-z0-9]*' $w/key.txt)/" $F
# a fresh server: every internal secret is made here; every key of an outside service is filled, one with difficult signs
sed -i "s/^OPENAI_API_KEY=$/&throwaway\$x#y/" $F
# an existing .env of a development computer: its keys come along, its development values do not
printf '%s\n' BN_ENV=development BN_PROVIDER_REAL_ENABLED=1 GOOGLE_REDIRECT_URI=http://127.0.0.1:1/x BN_YOUTUBE_TOKEN_KEY=old OPENAI_API_KEY=other HEYGEN_API_KEY=from-env HEYGEN_WEBHOOK_SECRET= >$w/old.env
bash "$H/install.example.sh" keys $F $w/old.env >$w/out; grep -q '^taken into the form: HEYGEN_API_KEY$' $w/out && grep -q '^HEYGEN_API_KEY=from-env$' $F || { cat $w/out; fail "keys of the existing .env"; }
grep -q 'from-env' $w/out && fail "a key was printed"; grep -qE '^(BN_ENV|BN_PROVIDER_REAL_ENABLED|GOOGLE_REDIRECT_URI|BN_YOUTUBE_TOKEN_KEY)=.' $F && fail "a development value came along"
sed -i -E 's/^((ELEVENLABS|HEYGEN|YOUTUBE|CLOUDINARY)_[A-Z_]+|GOOGLE_[A-Z_]+|BN_ALERT_[A-Z]+)=$/\1=throwaway/' $F   # the switches stay off
files() { i files $F | tee $w/out; grep -q 'still missing: nothing' $w/out || fail "values missing"; grep -qE '[0-9a-f]{64}' $w/out && fail "a secret was printed"
  # the only change of a file: where the certificates come from
  sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' /etc/brain-nexus/proxy/Caddyfile; }
files; sum="$(sha256sum <$w/staging/internal-secrets.env)"; files
[ "$sum" = "$(sha256sum <$w/staging/internal-secrets.env)" ] || fail "secrets were made again"; say "one form, secrets made once, kept, never printed"
[ "$(stat -c %a /etc/brain-nexus/secrets/app.env $w/staging/internal-secrets.env | tr '\n' ' ')" = "600 600 " ] || fail "a secret file is open to others"
sed 's/^BN_DEPLOY_ENV=.*/BN_DEPLOY_ENV=production/' $F >$w/p.env; bash "$H/install.example.sh" files $w/p.env >/dev/null 2>&1 && fail "changed the kind of a server"
mkdir -p /srv/other-provider; printf '[offsite]\ntype = alias\nremote = /srv/other-provider\n' >/etc/brain-nexus/rclone.conf; chmod 0600 /etc/brain-nexus/rclone.conf
bash "$H/install.example.sh" check >/dev/null 2>$w/refused && fail "went on without images"; grep -q 'first install.sh build' $w/refused || { cat $w/refused; fail "does not say what is missing"; }
i build
first_release="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
images() { local n; for n in backend media frontend; do docker tag "brain-nexus-$n:$first_release" "brain-nexus-$n:$(git -C "$ROOT" rev-parse --short=12 HEAD)"; done; }
i check; i database
bash "$H/install.example.sh" migrate >/dev/null 2>$w/refused && fail "migrated without a backup"; say "refused: a migration without a backup"
i temporal; i backup; i migrate
ask() { bn exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d brain_nexus_staging -c "$1"' _ "$1" </dev/null; }
[ -z "$(ask "SELECT tenant_id FROM tenants WHERE tenant_id <> 'platform-operator'")" ] || fail "a fresh database holds clients"
for t in brands content_index media_assets tenant_memberships client_team_members auth_sessions; do [ "$(ask "SELECT count(*) FROM $t")" = 0 ] || fail "a fresh database holds rows in $t"; done
say "a fresh database: no client, no person, no content"
i start
export BN_INSTALL_CURL=-k; i health
bn exec -T worker-media python -m brain_nexus.media.render.selfcheck >$w/media || { tail -c 1500 $w/media; fail "the media worker cannot render"; }; say "the media worker renders"
bn run --rm --no-deps -T migrate python scripts/deploy_db.py audit-verify | grep -q '"audit_chains"' || fail "the audit trail cannot be checked"
ls /srv/other-provider/backups/staging/*.tar.age >/dev/null || fail "no encrypted copy at the other provider"

export BN_DEPLOY_ENV=staging BN_IDP_SHOW_ONE_TIME=1
idp_admin.sh first-admin owner@bn.test --address-checked >$w/admin; sub="$(sed -n 's/^idp: account made. Subject (sub): //p' $w/admin)"
[ -n "$sub" ] || fail "no account for the first Super Admin"
first() { bn run --rm --no-deps -T backend python scripts/deploy_identity.py bootstrap-admin --issuer https://auth.bn.test/realms/brain-nexus --subject "$1" --actor owner --confirm-first-admin; }
first "$sub" | grep -q '"created": true' || fail "first Super Admin"
first another-person >/dev/null 2>&1 && fail "a second first administrator"; say "first Super Admin made once, the second time refused"
idp_admin.sh list | sed 's/^/walk: account /'

if [ "$PART" = operate ]; then
say "a reboot: everything stops and comes back by itself"
systemctl restart docker; for n in $(seq 60); do [ -z "$(bn ps -a --format '{{.Status}}' | grep -v 'healthy)' || true)" ] && break; sleep 5; done; i health
say "an update to a newer release, and the way back"
old="$(git -C "$ROOT" rev-parse HEAD)"; git -C "$ROOT" -c user.name=ci -c user.email=ci@bn.test commit -q --allow-empty -m newer; new="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
images; files; i check; i backup; i migrate; i start; bn ps --format '{{.Image}}' | grep -q "brain-nexus-backend:$new" || fail "the update did not start"
git -C "$ROOT" checkout -q "$old"; files; i start; bn ps --format '{{.Image}}' | grep -q "brain-nexus-backend:${old:0:12}" || fail "the way back did not start"; i health
rev() { printf "update alembic_version set version_num='%s'" "$1" | bn exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" -d brain_nexus_staging'; }
head="$(bn run --rm --no-deps -T migrate python scripts/deploy_db.py status | sed -n 's/.*"current": "\([^"]*\)".*/\1/p')"; rev of_a_newer_release
bash "$H/install.example.sh" start >/dev/null 2>$w/refused && fail "started on tables of another release"; grep -q 'only a restore helps' $w/refused || { cat $w/refused; fail "wrong refusal"; }; rev "$head"
say "update and way back done; tables of another release are refused"
say "new internal certificates, as once a year"
was="$(sha256sum </etc/brain-nexus/pg-tls/server.crt)"; mkdir /etc/brain-nexus/old; mv /etc/brain-nexus/{pg-tls,temporal-tls,internal-ca} /etc/brain-nexus/old/; files
[ "$was" != "$(sha256sum </etc/brain-nexus/pg-tls/server.crt)" ] || fail "the same certificate"; bn up -d --force-recreate --wait --wait-timeout 420; i health
say "installing again changes nothing"; i database; i migrate; i start
fi

if [ "$PART" = recover ]; then
docker volume create brain-nexus-staging-generation-paid >/dev/null; docker run --rm --user 0 -v brain-nexus-staging-generation-paid:/v --entrypoint python "brain-nexus-backend:$first_release" \
  -c 'import os; os.mkdir("/v/paid-media"); open("/v/paid-media/one", "w").write("paid"); [os.chown(p, 10001, 10001) for p in ("/v", "/v/paid-media", "/v/paid-media/one")]'
i backup; tar -tf <(age -d -i $w/key.txt "$(ls -t /srv/other-provider/backups/staging/*.tar.age | head -1)") | grep -c 'volumes/brain-nexus-staging-generation-paid.tar$' >/dev/null || fail "paid files are not in the backup"
install -d -m 0750 /var/backups/brain-nexus-drill
echo "::group::restore"; RCLONE_CONFIG=/etc/brain-nexus/rclone.conf BN_RESTORE_DRILL_DRY_RUN=0 BN_RESTORE_DRILL_AGE_IDENTITY_FILE=$w/key.txt \
  bash "$ROOT/infra/deploy/backup/restore_drill.example.sh" /etc/brain-nexus/backup.env >$w/drill 2>&1 || { tail -40 $w/drill; fail "restore"; }; tail -1 $w/drill; echo "::endgroup::"
say "backup opened and compared with the state at the time of the backup"

say "a bad update: the same server gets this backup back"
move() { echo "::group::move $1"; bash "$H/move_data.example.sh" "$@"; echo "::endgroup::"; }
person() { bn exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d keycloak -c "$1"' _ "SELECT id FROM user_entity WHERE email = 'owner@bn.test'" </dev/null; }
[ "$(person)" = "$sub" ] || fail "the account of the Super Admin"
move unpack "$(ls -t /srv/other-provider/backups/staging/*.tar.age | head -1)" $w/key.txt; d="$(ls -dt /root/brain-nexus-setup/data/2*/ | head -1)"; d="${d%/}"
bash "$H/move_data.example.sh" restore "$d" >/dev/null 2>&1 && fail "restored onto a server that works"
bn stop; move aside "$d" --confirm brain_nexus_staging; i database; i temporal; move check "$d"; move restore "$d"
bash "$H/install.example.sh" start >/dev/null 2>$w/refused && fail "started before the move was finished"; grep -q 'move_data.sh finish' $w/refused || { cat $w/refused; fail "wrong refusal"; }
i backup; i migrate; move finish; i start; i health
[ "$(person)" = "$sub" ] || fail "the Super Admin is another person now"; first "$sub" >/dev/null 2>&1 && fail "a second first administrator after the restore"
docker run --rm -v brain-nexus-staging-generation-paid:/v --entrypoint python "brain-nexus-backend:$first_release" -c 'assert open("/v/paid-media/one").read() == "paid"' || fail "paid files"
say "restored on the same server: healthy, same Super Admin, paid files there"
fi
say "ALL DONE: $PART"
