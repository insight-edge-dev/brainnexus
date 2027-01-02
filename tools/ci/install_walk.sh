#!/usr/bin/env bash
# The first installation of a server, step by step as on the real one, on a throwaway Ubuntu 24.04 machine of GitHub.
#   sudo tools/ci/install_walk.sh operate|recover|live|release   all install first; then daily operation, backup and restore (with media also at a stand-in Cloudinary), or opening real AI
#                          content with two invented people and throwaway provider keys: nothing is ordered, no provider is reached
#   sudo tools/ci/install_walk.sh promote              installs, then the switch from staging to production rules and both ways back
#                          release: releases that install themselves and go back by themselves (release_walk.sh)
# BN_WALK_IMAGES="backend media frontend": exactly these images, already on the machine, instead of building them (release-images.yml).
# Differs from a real server only in: names in /etc/hosts, certificates of a throwaway authority, images made on the machine
# (therefore staging rules), "another provider" is a folder. The website listens on 127.0.0.1 only: a program of GitHub ("outbound-proxy") holds
# 127.0.0.2:443 on some of these machines, and then nobody gets port 443 of every address.
# Writes to /etc/brain-nexus: refused outside CI.
set -euo pipefail
PART="${1:?operate, recover, live, promote or release}"
[ "${GITHUB_ACTIONS:-}" = true ] && [ ! -e /etc/brain-nexus/deploy.env ] || { echo "only on a throwaway machine" >&2; exit 2; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; H="$ROOT/infra/deploy/host"
say() { echo "walk: $*"; }; fail() { echo "walk: FAILED: $*" >&2; exit 1; }
trap 'rc=$?; [ $rc = 0 ] || { bn ps -a || true; ss -Htlnp || true; bn logs --tail 25 2>&1 | tail -120 || true; }' EXIT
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
near() { sed -i 's/^BN_INGRESS_BIND_ADDR=.*/BN_INGRESS_BIND_ADDR=127.0.0.1/' "$1"; grep -qx 'BN_INGRESS_BIND_ADDR=127.0.0.1' "$1" || fail "the address of the website"; }
files() { i files $F | tee $w/out; near /etc/brain-nexus/deploy.env; grep -q 'still missing: nothing' $w/out || fail "values missing"; grep -qE '[0-9a-f]{64}' $w/out && fail "a secret was printed"
  # the only change of a file: where the certificates come from
  grep -q local_certs /etc/brain-nexus/proxy/Caddyfile || sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' /etc/brain-nexus/proxy/Caddyfile; }
[ "$PART" != release ] || { . "$ROOT/tools/ci/release_walk.sh"; release_before; }
files; sum="$(sha256sum <$w/staging/internal-secrets.env)"; files
[ "$sum" = "$(sha256sum <$w/staging/internal-secrets.env)" ] || fail "secrets were made again"; say "one form, secrets made once, kept, never printed"
[ "$(stat -c %a /etc/brain-nexus/secrets/app.env $w/staging/internal-secrets.env | tr '\n' ' ')" = "600 600 " ] || fail "a secret file is open to others"
sed 's/^BN_DEPLOY_ENV=.*/BN_DEPLOY_ENV=production/' $F >$w/p.env; bash "$H/install.example.sh" files $w/p.env >/dev/null 2>&1 && fail "changed the kind of a server"
mkdir -p /srv/other-provider; printf '[offsite]\ntype = alias\nremote = /srv/other-provider\n' >/etc/brain-nexus/rclone.conf; chmod 0600 /etc/brain-nexus/rclone.conf
bash "$H/install.example.sh" check >/dev/null 2>$w/refused && fail "went on without images"; grep -q 'first install.sh build' $w/refused || { cat $w/refused; fail "does not say what is missing"; }
first_release="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
if [ -z "${BN_WALK_IMAGES:-}" ]; then i build; else read -ra given <<<"$BN_WALK_IMAGES"; for n in 0 1 2; do names=(backend media frontend); docker tag "${given[n]}" "brain-nexus-${names[n]}:$first_release"; done
  [ "$PART" != release ] || release_overlay "brain-nexus-backend:$first_release"; fi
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
# with the installer's own files (the certificate here is a throwaway one, so only this call does not check it)
bn exec -T backend python - <<'PY' || fail "the application cannot manage the accounts of people"
import os, httpx
from brain_nexus.config.environment import resolve_sources
from brain_nexus.core.oidc import InMemoryMembershipStore, build_authenticator
from brain_nexus.core.sign_in_accounts import AccountsConfig, Provider
src = resolve_sources()
cfg = AccountsConfig.from_sources(src, build_authenticator(src, memberships=InMemoryMembershipStore(), environ=os.environ))
p = Provider(cfg, httpx.HTTPTransport(verify=False))
assert p.find("owner@bn.test").groups == {"bn-platform-admins"} and all(p.group_id(g) for g in cfg.groups.values())
PY
say "the application reaches the accounts of people with its own account"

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

say "automatic collection (B-16) and alerts to people (B-21): one value in the form and one command, on and off"
# the command itself; what this machine needs differently (the address of the website, a throwaway authority) goes into the two templates for a moment
tpl=(infra/deploy/topology/topology.env.example infra/deploy/proxy/Caddyfile.example)
near "$ROOT/${tpl[0]}"; sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' "$ROOT/${tpl[1]}"
form() { sed -i "/^$1=/d" $F; [ -z "$2" ] || echo "$1=$2" >>$F; }
flip() { i switch $F | tee $w/out; grep -q "$1" $w/out || fail "health does not say: $1"; }
# a server from before: no line in its form, no certificate for this worker, and the authority taken away as the installer asks
form BN_RESEARCH_COLLECTION ""; form BN_ALERT_DELIVERY_ENABLED ""; rm -r /etc/brain-nexus/temporal-tls/worker-research; mv /etc/brain-nexus/internal-ca/ca.key $w/ca.key
flip 'off   automatic collection'; [ ! -e /usr/local/sbin/brain-nexus-egress-firewall ] || fail "a rule for nobody"
form BN_RESEARCH_COLLECTION 1; bash "$H/install.example.sh" switch $F >/dev/null 2>$w/refused && fail "a worker without a certificate"
grep -q 'Bring /etc/brain-nexus/internal-ca/ca.key back' $w/refused || { cat $w/refused; fail "wrong refusal"; }; grep -qx BN_RESEARCH_COLLECTION=0 /etc/brain-nexus/deploy.env || fail "changed before the refusal"
mv $w/ca.key /etc/brain-nexus/internal-ca/ca.key
# a public address, one inside address and the server itself, all on this machine
ip netns add far; ip link add bn-far type veth peer name eth0 netns far; ip addr add 100.127.255.1/30 dev bn-far; ip link set bn-far up; ip netns exec far ip addr add 100.127.255.2/30 dev eth0
ip netns exec far ip link set eth0 up; ip netns exec far ip link set lo up; ip netns exec far ip route add default via 100.127.255.1
for a in 1.2.3.4 10.99.99.99; do ip netns exec far ip addr add $a/32 dev lo; ip route add $a/32 via 100.127.255.2; done
listen='import socket, sys, threading
def f(p):
    s = socket.create_server(("0.0.0.0", p))
    while True: s.accept()[0].close()
[threading.Thread(target=f, args=(int(p),)).start() for p in sys.argv[1:]]'
ip netns exec far python3 -c "$listen" 443 80 >/dev/null 2>&1 & python3 -c "$listen" 18443 >/dev/null 2>&1 &
flip 'ok    worker research takes work'; grep -q 'ok    research and alerts reach public addresses' $w/out || fail "health does not look at the rule"
reach() { bn exec -T "$1" python -c 'import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 4).close()' "$2" "$3" >/dev/null 2>&1 </dev/null; }
gate="$(docker network inspect -f '{{(index .IPAM.Config 0).Gateway}}' brain-nexus-staging-research-egress)"
reach worker-research 1.2.3.4 443 || fail "collection does not reach a public address"
for x in "1.2.3.4 80" "10.99.99.99 443" "169.254.169.254 80" "$gate 18443"; do reach worker-research $x && fail "collection reaches $x"; done
for s in worker-core worker-media; do reach $s 1.2.3.4 443 && fail "$s has a way out"; done
bn exec -T worker-research python - <<'PY' || fail "the worker for collection"
import os
e = os.environ
assert e["BN_CONNECTOR_EGRESS_ENABLED"] == e["BN_RESEARCH_WORKER_ENABLED"] == "1" and e["BN_LIVE_PUBLISHING"] == "0"
never = ("OPENAI", "ELEVENLABS", "HEYGEN", "GOOGLE_CLIENT_SECRET", "YOUTUBE", "CLOUDINARY", "BN_YOUTUBE_TOKEN_KEY", "BN_PROVIDER_KEYBOX", "BN_WEB_KEYBOX_SECRET",
         "BN_PUBLISHER_KEYBOX_SECRET", "BN_MEDIA_ACCESS_SIGNING_KEY", "BN_ALERT_", "BN_TOMBSTONE_S3_SECRET", "BN_IDP_CLIENT_SECRET_VALUE", "KC_", "POSTGRES_PASSWORD")
held = [k for k in e if k.startswith(never) and e[k] and not k.endswith(("_PUBLIC", "_ID", "_ID_EN", "_ID_HI"))]
assert not held, held
PY
for s in backend worker-core worker-media; do bn exec -T $s python -c 'import os; assert os.environ.get("BN_CONNECTOR_EGRESS_ENABLED", "0") == "0"' </dev/null || fail "$s may read websites"; done
say "collection is on: public addresses on 443 only; no other program may read websites"
systemctl restart docker; for n in $(seq 60); do [ -z "$(bn ps -a --format '{{.Status}}' | grep -v 'healthy)' || true)" ] && break; sleep 5; done; i health
reach worker-research 10.99.99.99 443 && fail "after a restart the rule is gone"; reach worker-research 1.2.3.4 443 || fail "after a restart collection does not work"
form BN_ALERT_DELIVERY_ENABLED 1; flip 'on    alerts to people'
reach worker-core 1.2.3.4 443 || fail "alerts have no way out"; reach worker-core 10.99.99.99 443 && fail "alerts reach an inside address"
form BN_ALERT_DELIVERY_ENABLED 0; form BN_RESEARCH_COLLECTION 0; flip 'off   automatic collection'; grep -q 'off   alerts outside' $w/out || fail "alerts are still on"
[ -z "$(docker ps -aq --filter label=com.docker.compose.service=worker-research)" ] || fail "the worker is still there"; reach worker-core 1.2.3.4 443 && fail "the core worker still has a way out"
flip 'off   automatic collection'; [ ! -e /usr/local/sbin/brain-nexus-egress-firewall ] || fail "the rule stays though nobody needs it"
git -C "$ROOT" checkout -q -- "${tpl[@]}"; say "off again the same way: worker, way out and rule are gone"
fi

if [ "$PART" = recover ]; then
say "finished media also at Cloudinary: a stand-in on this machine under the real names, and no container reaches anybody outside"
out="$(ip route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -1)"; iptables -I DOCKER-USER -o "$out" -j REJECT
c=$w/cloudinary; mkdir $c; cp "$ROOT/tools/ci/cloudinary_stand_in.py" "$ROOT/apps/backend/src/brain_nexus/tests/cloudinary_fake.py" $c/
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=walk-ca -keyout $c/ca.key -out $c/ca.crt 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj /CN=api.cloudinary.com -keyout $c/server.key -out $c/server.csr 2>/dev/null
openssl x509 -req -in $c/server.csr -CA $c/ca.crt -CAkey $c/ca.key -CAcreateserial -days 2 -extfile <(echo 'subjectAltName=DNS:api.cloudinary.com,DNS:res.cloudinary.com') -out $c/server.crt 2>/dev/null
docker run -d --name walk-cloudinary --user 0 --network brain-nexus-staging-edge --network-alias api.cloudinary.com --network-alias res.cloudinary.com -v $c:/stand-in:ro \
  --entrypoint python "brain-nexus-backend:$first_release" /stand-in/cloudinary_stand_in.py >/dev/null
there() { docker logs walk-cloudinary 2>&1 | grep -q '^REFUSED' && { docker logs walk-cloudinary 2>&1 | tail -20; fail "the stand-in refused a request"; }; docker logs walk-cloudinary 2>&1 | sed -n 's/^POST .* files: //p' | tail -1; }
media() { bn exec -T backend python - "$@" <"$ROOT/tools/ci/walk_media.py" || fail "media: $*"; }
# the only change of a file: who signed the certificate of the stand-in
files_c() { files; install -m 0644 $c/ca.crt /var/lib/node_exporter/textfile/walk-ca.crt; echo 'SSL_CERT_FILE=/var/lib/brainnexus/backup-metrics/walk-ca.crt' >>/etc/brain-nexus/backend.config.env; }
no_c() { local want="$1"; shift; bash "$H/install.example.sh" "$@" >$w/refused 2>&1 </dev/null && { cat $w/refused; fail "accepted: $*"; }; grep -q -- "$want" $w/refused || { cat $w/refused; fail "wrong refusal: $*"; }; }
state() { bash "$H/install.example.sh" cloudinary-status >$w/state 2>&1 </dev/null || true; grep -q -- "$1" $w/state || { cat $w/state; fail "cloudinary-status does not say $1"; }; }
health() { i health | tee $w/health; grep -q -- "$1" $w/health || fail "health does not say: $1"; }
no_c 'BN_CLOUDINARY_ENABLED is 0 in the form' cloudinary
sed -i 's/^BN_CLOUDINARY_ENABLED=.*/BN_CLOUDINARY_ENABLED=1/' $F; files_c; i check; i start; health 'LOOK  nothing goes to Cloudinary'
for s in worker-core worker-media; do bn exec -T $s python -c 'import os; assert not [k for k in os.environ if k.startswith("CLOUDINARY_") and os.environ[k]]' || fail "$s holds a key of Cloudinary"; done
media make; media file before; media refused STORE_NOT_ACTIVATED; state STORE_NOT_ACTIVATED; [ -z "$(there)" ] || fail "something was sent before a person opened it"
# the command is for a person at a terminal, and nobody plays one here; the invented Super Admin uses what stands behind the page Media storage
no_c INTERACTIVE_TERMINAL_REQUIRED cloudinary --name "Olga Owner"; state STORE_NOT_ACTIVATED
media connect; state '"ready": true'; health 'ok    finished media also goes to Cloudinary'
media again before; [ "$(there)" = 1 ] || fail "the file is not there"; media look 1 0 before; media file one   # still open when the update begins
say "opened by the Super Admin only; the file is here and there, read back and compared"
git -C "$ROOT" -c user.name=ci -c user.email=ci@bn.test commit -q --allow-empty -m newer; images; files_c; i check; i backup; i migrate; i start; health 'ok    finished media also goes to Cloudinary'
media file two; media wait 3; media look 3 0 before one two; say "a newer release: still open, nobody confirmed again; the API sent both waiting files by itself"
docker volume create brain-nexus-staging-generation-paid >/dev/null; docker run --rm --user 0 -v brain-nexus-staging-generation-paid:/v --entrypoint python "brain-nexus-backend:$first_release" \
  -c 'import os; os.mkdir("/v/paid-media"); open("/v/paid-media/one", "w").write("paid"); [os.chown(p, 10001, 10001) for p in ("/v", "/v/paid-media", "/v/paid-media/one")]'
i backup; tar -tf <(age -d -i $w/key.txt "$(ls -t /srv/other-provider/backups/staging/*.tar.age | head -1)") | grep -c 'volumes/brain-nexus-staging-generation-paid.tar$' >/dev/null || fail "paid files are not in the backup"
journalctl -u brain-nexus-backup.service -o cat --no-pager | grep 'media files are also at Cloudinary' | tail -1 | tee $w/out; grep -q '3 media files are also at Cloudinary (not read by this backup); 0 of them have no copy' $w/out || fail "the backup does not say what of the media it holds"
media file late; media now   # after the backup: the restored server cannot know of it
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
state '"ready": true'; media look 3 1 before one two; media file late; media now; media look 4 0 before one two late; [ "$(there)" = 4 ] || fail "a file was stored twice"
say "restored with Cloudinary: still open, every file here and there; a file sent after the backup was found there and not stored twice"
no_c INTERACTIVE_TERMINAL_REQUIRED cloudinary-stop --name "Olga Owner"; state '"ready": true'; media disconnect; state STORE_STOPPED; health 'LOOK  nothing goes to Cloudinary'
media file after; media refused STORE_STOPPED; media look 4 0 before one two late after; [ "$(there)" = 4 ] || fail "something was sent after the stop"
sed -i 's/^BN_CLOUDINARY_ENABLED=.*/BN_CLOUDINARY_ENABLED=0/' $F; files; i start; health 'off   media at Cloudinary'; media look 4 0 before one two late after
bn exec -T backend python -c 'import os; assert not [k for k in os.environ if k.startswith("CLOUDINARY_") and os.environ[k]]' || fail "the API still holds a key of Cloudinary"
say "stopped, then switched off in the form: nothing more is sent, every file is still on this server"
fi
if [ "$PART" = live ]; then
a=$w/activation; install -d -m 0700 $a
switch() { sed -i "s/^BN_REAL_CONTENT_ENABLED=.*/BN_REAL_CONTENT_ENABLED=$1/; s/^BN_CLIENT_SPENDING_ENABLED=.*/BN_CLIENT_SPENDING_ENABLED=$1/" $F; }
switch 1; bash "$H/install.example.sh" files $F >/dev/null 2>$w/refused && fail "real content without any file"
grep -q 'providers.json, provider_gateway.json' $w/refused || { cat $w/refused; fail "does not say which files are missing"; }
# two files, once: a price list with one invented confirmed price, and which providers are used
python3 - "$ROOT/apps/backend/config/providers.example.json" $a <<'LIST'
import json, pathlib, sys
d, a = json.loads(pathlib.Path(sys.argv[1]).read_text()), pathlib.Path(sys.argv[2])
d["rates"].append({"provider_id": "openai", "model_id": "rehearsal", "version": "1", "unit": "1k_tokens", "input_microcredits_per_unit": 1000,
                   "output_microcredits_per_unit": 2000, "source": "OWNER_VERIFIED"})
(a / "providers.json").write_text(json.dumps(d))
(a / "provider_gateway.json").write_text(json.dumps({"registry_decision_overrides": {p: "APPROVED" for p in ("openai", "elevenlabs", "heygen")}}))
LIST
# from here on no container reaches anybody outside: the worker will want to read the provider accounts, and there are none
out="$(ip route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -1)"; iptables -I DOCKER-USER -o "$out" -j REJECT
files; i check; i start; i health
one() { bn exec -T "$1" python -c "$2"; }
for s in backend worker-core worker-media; do one $s '
import os
assert (os.environ.get("BN_PROVIDER_REAL_ENABLED") or "0") == "0"
assert not [k for k in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY", "BN_PROVIDER_KEYBOX_SECRET", "BN_PUBLISHER_KEYBOX_SECRET") if os.environ.get(k)]' || fail "$s holds a key or the real switch"; done
one worker-generation '
import os
e = os.environ
assert e["BN_PROVIDER_REAL_ENABLED"] == "1" and all(e[k] for k in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY"))
assert e["BN_LIVE_PUBLISHING"] == "0" and e.get("BN_MANUAL_RELEASE_ENABLED") != "1"' || fail "the worker for real content"
# a key entered on the page: the backend closes the box, only this worker opens it (an invented text, nothing is stored or sent)
box='import os
from brain_nexus.config.settings import load_settings
from brain_nexus.connectors import keybox as K
a = dict(where=K.installation(load_settings()), receiver="generation", provider="openai", version=1)
'
shut=$(one backend "$box"'print(K.seal(K.public_half(os.environ, "generation"), {"api_key": "invented"}, **a).hex())' | tail -1)
one worker-generation "$box"'assert K.unseal(K.secret_half(os.environ, "generation"), bytes.fromhex("'"$shut"'"), **a) == {"api_key": "invented"}' || fail "the box for provider keys"
# the page Providers for what the backend reads itself: an invented Super Admin enters an app at Google and an account at Cloudinary. Connecting and
# storing there are switched off, so nobody is asked; each program then opens what is sealed for it, and nothing else
for s in worker-core worker-media worker-generation; do one $s 'import os; assert not os.environ.get("BN_WEB_KEYBOX_SECRET")' || fail "$s holds the box of the backend"; done
entered='
import os
from types import SimpleNamespace
from brain_nexus.config.settings import load_settings
from brain_nexus.connectors import app_secrets as A
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.provider_keys import ProviderKeys
from brain_nexus.infra.db import Database
from brain_nexus.media.cloudinary_store import CloudinaryCredentials
from brain_nexus.publishing.youtube.config import load_youtube_config
s = load_settings(); db = Database(s.app_dsn()); page = ProviderKeys(SimpleNamespace(db=db, settings=s))
owner = Principal(actor_id="owner@bn.test", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=True)
word = "invented-" * 3
google = dict(GOOGLE_PROJECT_ID="walk-project", GOOGLE_CLIENT_ID="123456789012-inventedclient.apps.googleusercontent.com", GOOGLE_CLIENT_SECRET=word + "g")
cloud = dict(CLOUDINARY_CLOUD_NAME="walk-cloud", CLOUDINARY_API_KEY="0" * 15, CLOUDINARY_API_SECRET=word + "c")
def media(): return CloudinaryCredentials.given({**os.environ, "BN_CLOUDINARY_ENABLED": "1"})
def app(): c = load_youtube_config(); return dict(GOOGLE_PROJECT_ID=c.project_id, GOOGLE_CLIENT_ID=c.secret("GOOGLE_CLIENT_ID"), GOOGLE_CLIENT_SECRET=c.secret("GOOGLE_CLIENT_SECRET"))
def reads(who): r = A.AppSecrets(db, s, who, os.environ); A.install(r); return r
'
one backend "$entered"'
for name, values in (("google", google), ("cloudinary", cloud)):
    v = page.put(owner, name, values)
    i = next(x for x in v["items"] if x["provider_id"] == name)
    assert v["can_store"] and (i["source"], i["state"], i["can_ask"]) == ("page", "not_checked", False) and word not in str(v), name' || fail "an app and an account entered on the page"
opened() { one backend "$entered"'reads("web"); assert app() == google and media() == cloud' || fail "the backend does not open what was entered ($1)"
  one worker-generation "$entered"'r = reads("generation"); assert media() == cloud and r.current("google") == {}' || fail "the generation worker: the account, not the app ($1)"; }
opened "new process, no restart"
[ "$(ask "SELECT count(*) FROM provider_credentials WHERE sealed::text LIKE '%invented%'")" = 0 ] || fail "stored in clear text"
say "an app and an account entered on the page: opened by the programs they are sealed for, stored sealed, nobody was asked"
# what the page "Spending approvals" does, as two invented people of this machine
desk='
import sys
from types import SimpleNamespace
from brain_nexus.config.settings import load_settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.generation_activation import CHECKS, GenerationActivation
from brain_nexus.infra.db import Database
s = load_settings(); page = GenerationActivation(SimpleNamespace(db=Database(s.app_dsn()), settings=s))
def who(actor, role): return Principal(actor_id=actor, roles=frozenset({role}), scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=True)
owner, reviewer = who("owner@bn.test", "platform_admin"), who("reviewer@bn.test", "financial_reviewer")
def refused(code, fn, *a, **k):
    try: fn(*a, **k)
    except ClientError as e: assert e.code == code, e.code
    else: raise AssertionError("not refused: " + code)
def missing(): return {m["code"] for m in page.view(owner)["missing"]}
def confirm(p, seq, name): return page.confirm(p, approval_seq=seq, checks=[c for c, _t in CHECKS], full_name=name, accept=True)
'
# asks each program the question that stands before every order, and that every provider of the list is allowed
asked() { for s in backend worker-core worker-generation; do one $s '
import os, sys
from brain_nexus.config.generation_worker import this_is_the_worker
from brain_nexus.config.settings import load_settings
from brain_nexus.connectors import client_spend, provider_setup
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra.db import Database
if os.environ["BN_PROVIDER_REAL_ENABLED"] == "1": this_is_the_worker()
s = load_settings(); db = Database(s.app_dsn()); gw = provider_setup.configure_gateway(ProviderGateway(db, s))
with db.scoped(operator_tenant()) as conn: shut = client_spend.closed(None, s, conn, gw.provider_config_sha256)
assert str(shut) == "'"$1"'", shut
assert not [p for p in client_spend.PROVIDERS if gw._decision(gw.registry.get(p)) != "APPROVED"]' || fail "$s: expected $1"; done; }
asked ACTIVATION_MISSING; say "the worker runs, both switches are on, and nothing may be ordered: nobody opened it"
one backend "$desk"'
v = page.view(owner)
page.approve(owner, openai_microcredits=20_000_000, elevenlabs_microcredits=20_000_000, heygen_microcredits=30_000_000, total_microcredits=60_000_000, days=30,
             config_sha256=v["config_sha256"], full_name="Olga Owner", accept=True)
assert missing() == {"ACTIVATION_NOT_CONFIRMED"}, missing()
seq = page.view(owner)["waiting"]["seq"]
refused("ACTIVATION_REVIEWER_REQUIRED", confirm, owner, seq, "Olga Owner")
refused("ACTIVATION_SAME_PERSON", confirm, who("owner@bn.test", "financial_reviewer"), seq, "Rita Reviewer")
refused("ACTIVATION_SAME_PERSON", confirm, reviewer, seq, "Olga  OWNER")' || fail "the owner's half"
asked ACTIVATION_NOT_CONFIRMED; say "refused: the owner alone, also under another role or name"
one backend "$desk"'
v = confirm(reviewer, page.view(reviewer)["waiting"]["seq"], "Rita Reviewer")
assert v["open"] and v["in_force"]["total_microcredits"] == 60_000_000 and not v["missing"], v["missing"]' || fail "the reviewer's half"
asked None; say "both people: open in the API and in both workers. What is left: a budget that a person approves"
git -C "$ROOT" -c user.name=ci -c user.email=ci@bn.test commit -q --allow-empty -m newer; images; files; i check; i backup; i migrate; i start; i health
asked None; say "a newer release: still open, nobody signed again"
opened "after an update"
one backend "$entered"'
page.revoke(owner, "google", "the rehearsal is over"); page.revoke(owner, "cloudinary", "the rehearsal is over"); reads("web")
assert not any(media().values()) and not any(app().values()), "the file must not take its place"
page.use_file(owner, "cloudinary", "the rehearsal is over"); assert media()["CLOUDINARY_CLOUD_NAME"] == (os.environ.get("CLOUDINARY_CLOUD_NAME") or "")' || fail "withdrawing on the page"
[ "$(ask "SELECT count(*) FROM provider_credentials WHERE sealed <> '{}'")" = 0 ] || fail "what was withdrawn is still stored"
say "opened after the update too; withdrawn: gone in every program, destroyed in the database"
for n in $(seq 40); do [ -s /etc/brain-nexus/generation/accounts/provider_accounts.json ] && break; sleep 5; done
python3 - <<'READ' || { bn logs --tail 40 worker-generation; fail "the worker did not try to read the accounts"; }
import json
f = json.load(open("/etc/brain-nexus/generation/accounts/provider_accounts.json"))
assert f["read_at"] and f["not_read"] and not f.get("elevenlabs") and not f.get("heygen"), f
READ
one backend 'from brain_nexus.media import provider_accounts as pa; assert pa.problems(pa.load(), ["elevenlabs", "heygen"])' || fail "an empty reading counts"
say "the worker read the accounts by itself; with no provider in reach it says so, and that holds every voice and presenter"
one worker-generation '
import os
p = "/var/lib/brainnexus/generation/paid-media"; os.makedirs(p, exist_ok=True)
open(p + "/x", "w").close(); os.remove(p + "/x")' || fail "the worker cannot keep what is paid for"
bash "$H/install.example.sh" read-accounts >$w/refused 2>&1 </dev/null && fail "read the accounts by hand without a person"; grep -q INTERACTIVE_TERMINAL_REQUIRED $w/refused || { cat $w/refused; fail "wrong refusal"; }
one backend "$desk"'
page.end(reviewer, reason="the rehearsal is over")
assert missing() == {"ACTIVATION_ENDED"}, missing()' || fail "the end"
asked ACTIVATION_ENDED; say "ended by one of the two: shut in every program at once"
[ "$(ask "SELECT (SELECT count(*) FROM client_spend_approvals) + (SELECT count(*) FROM client_paid_runs) + (SELECT count(*) FROM provider_requests)")" = 0 ] || fail "something was approved or ordered"
[ "$(ask "SELECT string_agg(kind, ' ' ORDER BY seq) FROM generation_activations")" = "OWNER_APPROVE REVIEW_CONFIRM END" ] || fail "the record of the two people"
say "nothing was ordered, the record of both people stays"
switch 0; files; i start; i health; [ -z "$(docker ps -aq --filter label=com.docker.compose.service=worker-generation)" ] || fail "the worker is still there"
docker volume inspect brain-nexus-staging-generation-paid >/dev/null || fail "paid files are gone"
one backend 'import os; assert (os.environ.get("BN_CLIENT_SPENDING_ENABLED") or "0") == "0"' || fail "still switched on"
say "switched off again in the form: worker gone, paid files kept"
fi
if [ "$PART" = release ]; then BASE=("brain-nexus-backend:$first_release" "brain-nexus-media:$first_release" "brain-nexus-frontend:$first_release"); release_part; fi
if [ "$PART" = promote ]; then
rows() { bn run --rm --no-deps -T backend python - "$@" <"$ROOT/tools/ci/walk_rows.py" | tail -1; }
person() { bn exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d keycloak -c "$1"' _ "SELECT id FROM user_entity WHERE email = 'owner@bn.test'" </dev/null; }
move() { echo "::group::move $1"; bash "$H/move_data.example.sh" "$@"; echo "::endgroup::"; }
pr() { echo "::group::promote $1"; bash "$H/promote.example.sh" "$@"; echo "::endgroup::"; }
no() { local want="$1"; shift; bash "$H/$@" >$w/refused 2>&1 && { cat $w/refused; fail "accepted: $*"; }; grep -q -- "$want" $w/refused || { cat $w/refused; fail "wrong refusal: $*"; }; say "refused: $want"; }
print() { (cd "$(docker info -f '{{.DockerRootDir}}')/volumes" && find brain-nexus-staging-*/_data -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum); }   # every file of every staging volume
rows make >$w/rows; cat $w/rows; grep -q 'withdrawn: presenter-before record: 1' $w/rows || fail "no rows"
docker volume create brain-nexus-staging-generation-paid >/dev/null; docker run --rm --user 0 -v brain-nexus-staging-generation-paid:/v --entrypoint python "brain-nexus-backend:$first_release" \
  -c 'import os; os.mkdir("/v/paid-media"); open("/v/paid-media/one", "w").write("paid"); [os.chown(p, 10001, 10001) for p in ("/v", "/v/paid-media", "/v/paid-media/one")]'

# a provider key as the page Providers stores it: closed on the staging server, to be opened after the switch by the same three programs
box() { bn exec -T backend python -c '
import os, sys
from types import SimpleNamespace as N
from brain_nexus.connectors import keybox as K
where = K.installation(N(env=os.environ["BN_ENV"], db=N(name=os.environ["BN_DB_NAME"])))
what = dict(where=where, receiver="web", provider="google", version=1)
if sys.argv[1] == "close": print(K.seal(K.public_half(os.environ, "web"), {"client_secret": "invented"}, **what).hex())
else: print(K.unseal(K.secret_half(os.environ, "web"), bytes.fromhex(sys.argv[1]), **what)["client_secret"])' "$1" </dev/null | tail -1; }
halves() { sed -n 's/^\(BN_[A-Z]*_KEYBOX_PUBLIC\)=/\1=/p' /etc/brain-nexus/backend.config.env | sort; }
closed="$(box close)"; halves >$w/halves; [ "$(wc -l <$w/halves)" = 3 ] || fail "not three boxes for provider keys"; [ "$(box "$closed")" = invented ] || fail "the key is not readable on staging"

say "production rules want images by digest and a bucket outside: a registry and an S3 server of this machine"
docker run -d --name walk-registry -p 127.0.0.1:5000:5000 registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373 >/dev/null
digest() { docker tag "brain-nexus-$1:$first_release" "localhost:5000/brain-nexus-$1:walk"; docker push -q "localhost:5000/brain-nexus-$1:walk" >/dev/null
  docker inspect -f '{{join .RepoDigests "\n"}}' "localhost:5000/brain-nexus-$1:walk" | grep '^localhost:5000/' | head -1; }
s=$w/s3; mkdir $s; key="GK$(openssl rand -hex 12)"; sec="$(openssl rand -hex 32)"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=walk-ca -keyout $s/ca.key -out $s/ca.crt 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj /CN=s3.bn.test -keyout $s/s3.key -out $s/s3.csr 2>/dev/null
openssl x509 -req -in $s/s3.csr -CA $s/ca.crt -CAkey $s/ca.key -CAcreateserial -days 2 -extfile <(echo 'subjectAltName=DNS:s3.bn.test') -out $s/s3.crt 2>/dev/null
printf 'metadata_dir = "/tmp/meta"\ndata_dir = "/tmp/data"\ndb_engine = "sqlite"\nreplication_factor = 1\nrpc_bind_addr = "[::]:3901"\nrpc_secret = "%s"\n[s3_api]\ns3_region = "test-1"\napi_bind_addr = "[::]:3900"\n' "$(openssl rand -hex 32)" >$s/garage.toml
printf '{\n\tauto_https off\n\tadmin off\n}\nhttps://s3.bn.test {\n\ttls /s3/s3.crt /s3/s3.key\n\treverse_proxy walk-garage:3900\n}\n' >$s/Caddyfile
docker network create walk-s3 >/dev/null
docker run -d --name walk-garage --network walk-s3 --tmpfs /tmp -v $s/garage.toml:/etc/garage.toml:ro dxflrs/garage:v2.5.0@sha256:677e5b758e4425a325b811c425c026bf35a4bf42f7ddbaa773de3f4fd779a5a5 >/dev/null
docker run -d --name walk-s3 --network walk-s3 -v $s:/s3:ro "$(sed -n 's/^BN_CADDY_IMAGE=//p' /etc/brain-nexus/deploy.env)" caddy run --config /s3/Caddyfile --adapter caddyfile >/dev/null; sleep 5
g() { docker exec walk-garage /garage "$@" 2>/dev/null; }
g layout assign -z walk -c 1G "$(g node id -q | cut -d@ -f1)" >/dev/null; g layout apply --version 1 >/dev/null; g bucket create ledger >/dev/null; g key import --yes "$key" "$sec" >/dev/null; g bucket allow --read --write ledger --key "$key" >/dev/null
sed -e 's/^BN_DEPLOY_ENV=.*/BN_DEPLOY_ENV=production/' -e "s#^BN_BACKEND_IMAGE=.*#BN_BACKEND_IMAGE=$(digest backend)#" -e "s#^BN_FRONTEND_IMAGE=.*#BN_FRONTEND_IMAGE=$(digest frontend)#" -e "s#^BN_MEDIA_WORKER_IMAGE=.*#BN_MEDIA_WORKER_IMAGE=$(digest media)#" \
  -e 's#^BN_TOMBSTONE_S3_ENDPOINT=.*#BN_TOMBSTONE_S3_ENDPOINT=https://s3.bn.test#' -e 's/^BN_TOMBSTONE_S3_BUCKET=.*/BN_TOMBSTONE_S3_BUCKET=ledger/' -e 's/^BN_TOMBSTONE_S3_REGION=.*/BN_TOMBSTONE_S3_REGION=test-1/' \
  -e "s/^BN_TOMBSTONE_S3_ACCESS_KEY_ID=.*/BN_TOMBSTONE_S3_ACCESS_KEY_ID=$key/" -e "s/^BN_TOMBSTONE_S3_SECRET_ACCESS_KEY=.*/BN_TOMBSTONE_S3_SECRET_ACCESS_KEY=$sec/" $F >$w/p.env; chmod 0600 $w/p.env
# the only changes of files: who signed the certificates of the website and of the bucket
rehearse() { near /etc/brain-nexus/deploy.env; sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' /etc/brain-nexus/proxy/Caddyfile
  install -m 0644 $s/ca.crt /var/lib/node_exporter/textfile/walk-ca.crt; echo 'SSL_CERT_FILE=/var/lib/brainnexus/backup-metrics/walk-ca.crt' >>/etc/brain-nexus/backend.config.env; }

say "the switch is refused as long as anything is missing"
no 'needs a server of its own' install.example.sh files $w/p.env
no 'only after T19, T47 and T50' promote.example.sh production $w/p.env
sed 's/^BN_TOMBSTONE_S3_BUCKET=.*/BN_TOMBSTONE_S3_BUCKET=/' $w/p.env >$w/p1.env; no 'still missing: BN_TOMBSTONE_S3_BUCKET' promote.example.sh check $w/p1.env
sed 's/^BN_AUTH_HOST=.*/BN_AUTH_HOST=other.bn.test/' $w/p.env >$w/p1.env; no 'it stays the same' promote.example.sh check $w/p1.env
sed 's/^BN_FRONTEND_IMAGE=.*/BN_FRONTEND_IMAGE=brain-nexus-frontend:walk/' $w/p.env >$w/p1.env; no 'must be an image by digest' promote.example.sh check $w/p1.env
sed -e "s/^BN_PROTO_AUDIT_HMAC_KEY=.*/BN_PROTO_AUDIT_HMAC_KEY=$(openssl rand -hex 32)/" -e 's/^BN_PROTO_AUDIT_KEY_ID=.*/BN_PROTO_AUDIT_KEY_ID=another/' $w/p.env >$w/p1.env
no 'another value than the one that runs now: BN_PROTO_AUDIT_HMAC_KEY, BN_PROTO_AUDIT_KEY_ID$' promote.example.sh check $w/p1.env
auto() { python3 "$H/release_updater.example.py" enable --form "$1" --confirm console.bn.test || return   # releases that install themselves: off during every switch
  systemctl stop brain-nexus-release.timer; while [ "$(systemctl show -p ActiveState --value brain-nexus-release.service)" = activating ]; do sleep 2; done
  sed -i -E 's#("source": ")[^"]*#\1localhost:5000/nothing#' /etc/brain-nexus/release/config.json; }   # a release that is published meanwhile changes nothing here
auto $F; no 'First: brain-nexus-release disable' promote.example.sh production $w/p.env --confirm production; brain-nexus-release disable
pr check $w/p.env | tee $w/out; grep -qE "[0-9a-f]{64}" <(grep -v sha256: $w/out) && fail "a secret was printed"; i health
no 'still running' promote.example.sh production $w/p.env --confirm production
bn stop; no 'begun before everything had stopped' promote.example.sh production $w/p.env --confirm production
bn start >/dev/null; for n in $(seq 60); do [ -z "$(bn ps -a --format '{{.Status}}' | grep -v 'healthy)' || true)" ] && break; sleep 5; done; i health; say "none of this changed anything: staging works"

switch() { bn stop; bn up -d --wait postgres; i backup; pr production $w/p.env --confirm production | tee $w/out; run="$(sed -n 's/^from staging //p' /var/lib/brain-nexus/promotion)"; rehearse
  [ -z "$(docker ps -aq --filter label=com.docker.compose.project=brain-nexus-staging)" ] || fail "staging containers are left"; before="$(print)"; i check; i database; i temporal; }
say "the way back before production was ever started"
switch; i backup; i migrate; no 'the switch of this server is not ended' install.example.sh start
[ "$before" = "$(print)" ] || fail "a staging volume was changed"; no 'still running' promote.example.sh back --confirm staging
bn stop; pr back --confirm staging; i start; i health; rows show | cmp - $w/rows || fail "rows after the way back"; [ "$(person)" = "$sub" ] || fail "Super Admin after the way back"

say "the switch"
switch; move check "$run"; move restore "$run"; i backup; i migrate
docker network connect --alias s3.bn.test brain-nexus-production-edge walk-s3
move finish | tee $w/out; grep -q 'record of deletions outside: all 1 entries' $w/out || fail "the record of deletions did not leave the server"
i start; i health; export BN_DEPLOY_ENV=production
[ "$(bn exec -T backend python -c 'import os; print(os.environ["BN_ENV"])' </dev/null)" = production ] || fail "not production"; bn ps --format '{{.Image}}' | grep -c '^localhost:5000/brain-nexus-.*@sha256:' | grep -qx 5 || { bn ps --format '{{.Service}} {{.Image}}'; fail "images by digest"; }
halves | cmp - $w/halves || fail "other boxes for provider keys"; [ "$(box "$closed")" = invented ] || fail "a provider key of the page is not readable after the switch"
rows show | cmp - $w/rows || fail "rows in production"; [ "$(person)" = "$sub" ] || fail "the Super Admin is another person"
first "$sub" >$w/refused 2>&1 && fail "a second first administrator"; grep -q 'already had its first platform administrator' $w/refused || { cat $w/refused; fail "wrong refusal"; }
bn run --rm --no-deps -T migrate python scripts/deploy_db.py audit-verify >$w/out || fail "the audit trail"; grep -q walk-client $w/out || fail "no audit trail of the client"
docker run --rm -v brain-nexus-production-generation-paid:/v --entrypoint python "brain-nexus-backend:$first_release" -c 'assert open("/v/paid-media/one").read() == "paid"' || fail "paid files"
ls /srv/other-provider/backups/production/*.tar.age >/dev/null || fail "no backup of production"; no 'of another kind of server' move_data.example.sh restore "$run"
[ "$before" = "$(print)" ] || fail "a staging volume was changed"; say "production: healthy, same Super Admin, same rows, audit trail valid, files there; every staging volume untouched"

auto $F >$w/refused && fail "switched on with the form of staging"; grep -q 'not of the same kind' $w/refused || { cat $w/refused; fail "wrong refusal"; }
auto $w/p.env; brain-nexus-release run | tee $w/out; grep -q 'There is no release for this server' $w/out || fail "releases on production"
no 'First: brain-nexus-release disable' promote.example.sh back --confirm staging; brain-nexus-release disable; say "releases that install themselves: off for the switch, on again only with the form of production"

say "the way back after a start"
rows consent presenter-in-production >$w/rows2; cat $w/rows2; bn run --rm --no-deps -T backend python scripts/tombstone_ledger.py verify --min-records 2 || fail "the new entry is not outside"
no 'still running' promote.example.sh back --confirm staging; bn stop; docker network disconnect brain-nexus-production-edge walk-s3
pr back --confirm staging | tee $w/out; grep -q 'WHAT WAS MADE IN PRODUCTION SINCE THEN IS NOT IN STAGING' $w/out || fail "does not say what is lost"
i start; i health; i backup; [ "$(bn exec -T backend python -c 'import os; print(os.environ["BN_ENV"])' </dev/null)" = staging ] || fail "not staging"
rows show | tee $w/out; cmp $w/out $w/rows2 || fail "a consent withdrawn in production is valid again"; [ "$(person)" = "$sub" ] || fail "Super Admin after the second way back"
docker volume ls -q | grep -q '^brain-nexus-production-pgdata-back-' || fail "the data of production was not kept"; say "staging works again; what was withdrawn in production stays withdrawn"
fi
say "ALL DONE: $PART"
