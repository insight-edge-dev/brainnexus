#!/usr/bin/env bash
# Part "release" of tools/ci/install_walk.sh, read by it (never on its own): releases that install themselves on a throwaway machine of GitHub, with the
# real program, the real timer, the real backup and restore. Real releases are signed by GitHub; here an authority of this machine signs, and the
# "acceptance" and the "opinions of the agents" are rows that only this machine's database has. Everything says REHEARSAL.
R="$ROOT/tools/ci/release_rehearsal"; REG=localhost:5000; UP=/usr/local/sbin/brain-nexus-release; ST=/var/lib/brain-nexus/release
g() { git -C "$ROOT" -c user.name="$1" -c user.email="$1@bn.test" "${@:2}"; }
has() { grep "$@" >/dev/null; }   # reads to the end, so that the command before it can finish (pipefail)
py3() { "$ROOT/apps/backend/.venv/bin/python" "$@"; }

release_before() { # before the first installation: the code of this machine is a commit of its own
  python3 -m venv $w/uv && $w/uv/bin/pip -q install uv==0.13.17
  (cd "$ROOT/apps/backend" && $w/uv/bin/uv sync -q --frozen --no-dev)
  docker run -d --restart always --name registry -p 127.0.0.1:5000:5000 registry:3.0.0@sha256:6c5666b861f3505b116bb9aa9b25175e71210414bd010d92035ff64018f9457e >/dev/null
  chown -R root:root "$ROOT"; g ci checkout -q --detach
  sed -i 's/^\tadmin localhost:2019/&\n\tlocal_certs\n\tskip_install_trust/' "$ROOT/infra/deploy/proxy/Caddyfile.example"
  near "$ROOT/infra/deploy/topology/topology.env.example"
  for n in amendments release_reviews; do cat "$R/$n.py" >>"$ROOT/apps/backend/src/brain_nexus/core/$n.py"; done
  py3 "$R/publish.py" trust "$ROOT" $w/authority $REG
  g ci commit -q -am "REHEARSAL: the first release of this machine"
  g ci branch -f rehearsal-main; git clone -q --bare "$ROOT" /srv/origin.git; git -C /srv/origin.git branch -f main "$(g ci rev-parse HEAD)"
  git -C "$ROOT" config --unset-all http.https://github.com/.extraheader || true; git -C "$ROOT" remote set-url origin /srv/origin.git
}
publish() { # [how]: the newest commit as a release; the server stays where it is
  echo "::group::publish"; py3 "$R/publish.py" release "$ROOT" $w/authority $REG "${BASE[@]}" "$@"; echo "::endgroup::"; }
make() { # name, how; standard input changes the files. NEXT = the commit
  local at; at="$(g ci rev-parse HEAD)"; bash -s; g maker add -A apps infra; g maker commit -q -m "REHEARSAL: $1"; NEXT="$(g ci rev-parse HEAD)"
  g ci push -q --force origin HEAD:main; publish ${2:+"$2"}; g ci checkout -q --detach "$at"; }
routine() { make "$1" "${2:-}" <<<"echo '# $1' >>'$ROOT/apps/backend/src/brain_nexus/core/priorities.py'"; }
as() { # Python as a signed-in person, on the page's own functions
  bn exec -T backend python -c '
import sys
from brain_nexus.config.settings import load_settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.release_center import ReleaseCenter
from brain_nexus.infra.db import Database
s = load_settings(); page = ReleaseCenter(Database(s.app_dsn()), s)
owner = Principal(actor_id="owner@bn.test", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=True)
view = page.view(owner); newest = (view["releases"] or [None])[0]
def held(): return {x["id"] for x in newest["conditions"] if x["state"] != "ok"}
'"$1"; }
sql() { printf '%s\n' "$1" | bn exec -T postgres sh -c 'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d brain_nexus_staging'; }
tick() { "$UP" run | tee $w/tick; }
runs() { g ci rev-parse HEAD; }
row() { ask "SELECT string_agg(words, ',' ORDER BY seq) FROM rehearsal_rows"; }
state() { ask "SELECT string_agg(e.event, ' ' ORDER BY e.number) FROM release_run_events e JOIN release_runs r USING (tenant_id, run_id) WHERE r.commit_sha = '$1'"; }
agents() { sql "DELETE FROM rehearsal_reviews; INSERT INTO rehearsal_reviews SELECT '$1', r, CASE WHEN r = 'security' THEN '$2' ELSE 'pass' END FROM unnest(ARRAY['reviewer', 'verifier', 'security']) r"; }
back_ok() { # commit, what: the release before runs with its data
  [ "$(runs)" = "$A" ] && i health || fail "$2: the release before does not run"; [ "$(row)" = "$3" ] || fail "$2: the data is not the same: $(row)"
  [ "$(programs)" = "$PROG" ] || { programs; fail "$2: other programs than before"; }
  as 'assert view["stopped"]["by"] == "The server itself" and view["may_reopen"], view["stopped"]; page.reopen(owner, reason="looked at it")'; }

programs() { bn ps -q | xargs docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}} {{.Config.Image}} {{.Image}}' | sort; }
BAD=""
try() { # name, function: every part says what is wrong with it, the next one runs all the same
  local rc; A="$(runs)"; PROG="$(programs)"; say "== $1"; set +e; (set -e; "$2"); rc=$?; set -e; [ $rc != 0 ] || return 0
  BAD+=" [$1]"; echo "::group::$1 failed"
  { tail -n 12 $ST/journal.jsonl | cut -c1-400; cat $ST/current.json; ls -t $ST/logs/* | head -n 1 | xargs tail -n 60 | cut -c1-400; bn ps -a; "$UP" status; } || true; echo "::endgroup::"
  systemctl stop brain-nexus-release.timer || true
  as 'if view["may_reopen"]: page.reopen(owner, reason="the next part of the rehearsal")' || true; }

BREAK="sed -i 's/respond 404/respond 200/' '$ROOT/infra/deploy/proxy/auth.caddy.example'"   # the administration of the sign-in answers from outside
idle() { [ "$(systemctl show -p ActiveState --value brain-nexus-release.service)" = inactive ]; }
release_overlay() { # images that were given: the files of this machine on top, as in every release it makes
  # The image carries bytecode that is never compared with its source (Dockerfile: unchecked-hash). Files put on top of it count only once it is compiled again (no shell in this image: the program itself is named).
  printf 'FROM %s\nUSER 0\nCOPY apps/backend/src /app/src\nRUN ["python", "-m", "compileall", "-q", "-f", "--invalidation-mode", "unchecked-hash", "/app/src"]\nUSER 10001:10001\n' "$1" >$w/overlay
  docker build -q -f $w/overlay -t "$1" "$ROOT" >/dev/null
  docker run --rm --network none --entrypoint python "$1" -c 'from brain_nexus.core import amendments as a; assert any("rehearsal_acceptance" in str(c) for c in a.accepted.__code__.co_consts)' \
    || fail "the image does not run the files of this rehearsal"; }

release_part() {
A="$(runs)"; export BN_INSTALL_CURL=-k
sql "CREATE TABLE rehearsal_rows (seq bigserial PRIMARY KEY, words text); CREATE TABLE rehearsal_acceptance (part integer); CREATE TABLE rehearsal_reviews (commit_sha text, role text, verdict text, at timestamptz DEFAULT now());
DO \$\$ DECLARE t text; BEGIN FOREACH t IN ARRAY ARRAY['rehearsal_rows', 'rehearsal_acceptance', 'rehearsal_reviews'] LOOP
  EXECUTE format('ALTER TABLE %I OWNER TO %I; ALTER TABLE %I ENABLE ROW LEVEL SECURITY; ALTER TABLE %I FORCE ROW LEVEL SECURITY; CREATE POLICY all_of_it ON %I USING (true); GRANT SELECT ON %I TO %I',
    t, '$(sed -n 's/^BN_DB_OWNER_ROLE=//p' /etc/brain-nexus/deploy.env)', t, t, t, t, '$(sed -n 's/^BN_DB_APP_ROLE=//p' /etc/brain-nexus/deploy.env)'); END LOOP; END \$\$;
INSERT INTO rehearsal_rows (words) VALUES ('first')"
say "off until a person switches it on"
[ ! -e "$UP" ] && ! systemctl is-enabled -q brain-nexus-release.timer 2>/dev/null || fail "the installer switched it on"
publish >/dev/null   # the proof of the release that runs
python3 "$H/release_updater.example.py" enable --form $F --confirm another.host >$w/out && fail "switched on for another server"; grep -q 'this server is console.bn.test' $w/out || fail "wrong refusal"
install -d /etc/systemd/system/brain-nexus-release.service.d; printf '[Service]\nEnvironment=BN_INSTALL_CURL=-k\n' >/etc/systemd/system/brain-nexus-release.service.d/rehearsal.conf
python3 "$H/release_updater.example.py" enable --form $F --confirm console.bn.test; systemctl is-enabled -q brain-nexus-release.timer || fail "not switched on"
systemctl stop brain-nexus-release.timer; until idle; do sleep 2; done
python3 - <<'P'
import json, pathlib
f = pathlib.Path("/etc/brain-nexus/release/config.json"); d = json.loads(f.read_text()); d["trial_seconds"] = 40; f.write_text(json.dumps(d))
P
lsattr $ST/journal.jsonl | cut -d' ' -f1 | has a && say "the record of the server only grows"
tick; as '
from brain_nexus.core.release_evidence import release_evidence
with page.db.scoped(operator_tenant()) as c: found = release_evidence(c, "'"$A"'")
assert len(found) == 15 and all(e.simulated and e.result == "success" for e in found), found
assert not view["releases"] and view["state"] == "people"'; say "the proof of the release that runs is there, read from its signed record"

for x in "nobody accepted anything, so a release waits for a person: nobody" "accepted on this machine, but evidence is missing, agents disagree or a person stopped it: held" "a good release: good" "a broken release: broken" "a broken release that changed the tables: tables" "the power goes: power" "a person orders new tables: ordered" "the record of the server: record"; do try "${x%: *}" "part_${x##*: }"; done
$UP disable; systemctl is-enabled -q brain-nexus-release.timer 2>/dev/null && fail "still on"; say "switched off again"
[ -z "$BAD" ] || fail "these parts:$BAD"
}

part_nobody() {
routine good; echo "$NEXT" >$w/waiting; tick; [ "$(runs)" = "$A" ] || fail "installed without anybody"
as 'assert held() == {"order"} and newest["may_install"] and not view["may_grant"], held()
try: page.grant(owner, kinds=["routine"], first_production=False, timezone_name="UTC", weekdays=[1], from_minute=0, to_minute=0, per_week=5, trial_minutes=5, days=None, accept=True)
except Exception as e: assert e.code == "RELEASE_NEEDS_PEOPLE", e
else: raise AssertionError("an authorization without the amendment")'
}

part_held() {
B="$(cat $w/waiting)"
sql "INSERT INTO rehearsal_acceptance VALUES (1), (2)"
as 'page.grant(owner, kinds=["routine", "security", "database"], first_production=False, timezone_name="UTC", weekdays=[1,2,3,4,5,6,7], from_minute=0, to_minute=0, per_week=50, trial_minutes=5, days=None, accept=True)'
tick; as 'assert held() == {"review_reviewer", "review_verifier", "review_security"}, held()'
agents "$B" hold; tick; as 'assert held() == {"review_security", "review_agree"}, held()'
agents "$B" pass; as 'page.stop(owner)'; tick; as 'assert held() == {"policy_stopped"}, held(); page.reopen(owner)'
[ "$(runs)" = "$A" ] || fail "installed while something was missing"
for how in failed-check wrong-signature; do routine "$how" $how; agents "$NEXT" pass; tick; [ "$(runs)" = "$A" ] || fail "$how was installed"; done
grep -q 'the proof of this release is not right' $w/tick || fail "wrong refusal"; as 'assert "tests" in held() and not newest["may_install"], held()'
say "held: a failed check, and a proof of somebody else"
routine wrong-digest wrong-digest; agents "$NEXT" pass; tick; [ "$(state "$NEXT")" = stopped ] || fail "wrong digest: $(state "$NEXT")"; back_ok "$A" "wrong digest" first
}

part_good() {
routine good-too; B="$NEXT"; agents "$B" pass; systemctl start brain-nexus-release.timer
for n in $(seq 90); do [ "$(runs)" = "$B" ] && idle && break; sleep 10; done
systemctl stop brain-nexus-release.timer; journalctl -u brain-nexus-release.service -n 30 --no-pager -o cat
[ "$(state "$B")" = "images backup switching installed healthy trial finished" ] || fail "the good release: $(state "$B")"; i health
for n in backend frontend media; do docker ps --no-trunc --format '{{.Image}}' | has "^$REG/brain-nexus-$n@sha256:" || fail "$n does not run by its digest"; done
as 'r = view["runs"][0]; assert r["state"] == "installed" and not r["ordered"] and not r["real"] and "REHEARSAL" in r["trust"], r'
[ "$(row)" = first ] || fail "data"; say "installed by itself, by digest, recorded as a rehearsal"
}

part_broken() {
sql "INSERT INTO rehearsal_rows (words) VALUES ('second')"
make broken <<<"$BREAK"; agents "$NEXT" pass; tick
as 'assert held() == {"notice"}, held()'; say "a change of the access rules: the owner is told four hours before"
sql "SET session_replication_role = replica; UPDATE release_candidate_events SET at = at - interval '4 hours' WHERE event = 'announced'"
tick; [ "$(state "$NEXT")" = "images backup switching installed going_back went_back" ] || fail "the broken release: $(state "$NEXT")"; back_ok "$A" broken first,second
tick; [ "$(runs)" = "$A" ] || fail "tried again"; say "back by itself, the data untouched, never tried again"
}

db() { cat <<P
cat >'$ROOT/apps/backend/migrations/versions/9000_rehearsal_$1.py' <<'M'
"""REHEARSAL: one view, nothing is taken away."""
from alembic import op

revision = "9000_rehearsal_$1"
down_revision = "$2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE VIEW rehearsal_$1 AS SELECT 1 AS one")


def downgrade() -> None:
    op.execute("DROP VIEW rehearsal_$1")
M
sed -i 's/^SCHEMA_REVISION = .*/SCHEMA_REVISION = "9000_rehearsal_$1"/' '$ROOT/apps/backend/src/brain_nexus/core/content_items.py'   # as every real change of the tables (test_b8e_revision_read.py); without it the program refuses its tables
P
}
revision() { ask "SELECT version_num FROM alembic_version"; }
part_tables() {
local head; head="$(revision)"
make tables <<<"$(db one "$head")"$'\n'"$BREAK"; agents "$NEXT" pass; tick
sql "SET session_replication_role = replica; UPDATE release_candidate_events SET at = at - interval '4 hours' WHERE event = 'announced'"
tick; [ "$(state "$NEXT")" = "images stopping backup switching installed going_back went_back" ] || fail "the broken release with tables: $(state "$NEXT")"; back_ok "$A" "broken with tables" first,second
[ "$(revision)" = "$head" ] || fail "the tables are not the ones of before"; systemctl is-active -q brain-nexus-backup.timer || fail "the nightly backup is off"
say "back with the tables and the data of before, sign-in and nightly backup work"
}

part_power() {
local head P; head="$(revision)"
make power <<<"$(db two "$head")"; P="$NEXT"; tick; as 'page.decide(owner, newest["candidate_id"], decision="go", accept=True)'
systemctl start --no-block brain-nexus-release.service; for n in $(seq 600); do grep -q '"migrating": true' $ST/current.json 2>/dev/null && break; sleep 1; done
sleep 5; systemctl kill -s KILL brain-nexus-release.service; systemctl kill -s KILL docker.service; sleep 5; systemctl reset-failed docker brain-nexus-release || true; systemctl restart docker
for n in $(seq 60); do curl -sf -o /dev/null http://localhost:5000/v2/ && break; sleep 1; done; [ "$n" -lt 60 ] || fail "the registry of this rehearsal is not back"
tick; case "$(state "$P")" in "images stopping backup switching"*"going_back went_back") ;; *) fail "after the power cut: $(state "$P")" ;; esac
back_ok "$A" "power cut" first,second; [ "$(revision)" = "$head" ] || fail "tables after the power cut"
say "after the power cut: the release before, with its data"
}

part_ordered() {
local head; head="$(revision)"
make last <<<"$(db three "$head")"; tick; as 'page.decide(owner, newest["candidate_id"], decision="go", accept=True)'; tick
[ "$(state "$NEXT")" = "images stopping backup switching installed healthy trial finished" ] || fail "the last release: $(state "$NEXT")"
[ "$(runs)" = "$NEXT" ] && [ "$(row)" = first,second ] && [ "$(revision)" = 9000_rehearsal_three ] || fail "the last release"; i health
say "installed after one confirmation, with its new tables and the data of before"
}

part_record() {
python3 - $ST/journal.jsonl <<'P'
import hashlib, json, sys
before = ""
for n, line in enumerate(open(sys.argv[1], encoding="utf-8")):
    d = json.loads(line); sha = d.pop("sha256")
    assert d["before"] == before and hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest() == sha, n
    before = sha
print("walk: the record of the server:", n + 1, "lines, each fits the one before")
P
}
