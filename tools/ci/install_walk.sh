#!/usr/bin/env bash
# The first installation of a server, step by step as on the real one, on a throwaway Ubuntu 24.04 machine of GitHub.
#   sudo tools/ci/install_walk.sh operate|recover|live|release   all install first; then daily operation, backup and restore, or opening real AI
#                          content with two invented people and throwaway provider keys: nothing is ordered, no provider is reached
#                          release: releases that install themselves and go back by themselves (release_walk.sh)
# BN_WALK_IMAGES="backend media frontend": exactly these images, already on the machine, instead of building them (release-images.yml).
# Differs from a real server only in: names in /etc/hosts, certificates of a throwaway authority, images made on the machine
# (therefore staging rules), "another provider" is a folder.
# Writes to /etc/brain-nexus: refused outside CI.
set -euo pipefail
PART="${1:?operate, recover, live or release}"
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
files() { i files $F | tee $w/out; grep -q 'still missing: nothing' $w/out || fail "values missing"; grep -qE '[0-9a-f]{64}' $w/out && fail "a secret was printed"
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
assert not [k for k in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY") if os.environ.get(k)]' || fail "$s holds a key or the real switch"; done
one worker-generation '
import os
e = os.environ
assert e["BN_PROVIDER_REAL_ENABLED"] == "1" and all(e[k] for k in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY"))
assert e["BN_LIVE_PUBLISHING"] == "0" and e.get("BN_MANUAL_RELEASE_ENABLED") != "1"' || fail "the worker for real content"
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
say "ALL DONE: $PART"
