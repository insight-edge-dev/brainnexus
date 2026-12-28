#!/usr/bin/env bash
# BRAIN NEXUS: puts existing data onto a NEW, empty server. TEMPLATE: run as root on the server, from the release folder. Two sources:
#   A  the owner's computer: the file made there by pack_data.example.sh (*.tar.gpg)
#   B  this installation's own encrypted backup (brain-nexus-<staging|production>-<time>.tar.age), for a repaired or replaced server
# Order between the steps of install.example.sh:
#   move_data.sh unpack FILE FORM   A: asks for the password of the file; the old keys go into the form (server.env)
#   move_data.sh unpack FILE KEY    B: KEY = the private age key, brought for this only. Beside the form: the SAME internal-secrets.env as before
#   install.sh files, build (or images by digest), check, database, temporal
#   move_data.sh check DIR     changes nothing: is it whole, does it fit this release, is this server still empty?
#   move_data.sh restore DIR   database (all or nothing), files, with B also the accounts of the sign-in provider; then compares everything
#   install.sh backup, migrate
#   move_data.sh finish        ends the old sessions, holds everything that could be paid or published twice, checks the audit trail
#   install.sh start, health
#   move_data.sh undo DIR      before the first start only: this server is empty again. The databases are set aside, not deleted
# B on the SAME server, which has worked (an update went wrong): first `bn stop`, unpack, the earlier release and its `files`; then
#   move_data.sh aside DIR --confirm DATABASE   deletes nothing: databases and files get other names, the containers are removed; the server is
#                              as after `install.sh files`. The record of deletions stays, so a client deleted since the backup stays deleted
# It refuses a server that holds data already. It switches nothing on: no provider, no publishing. It prints names and numbers only.
# Not restored, on purpose: the databases of Temporal. It starts empty: what it had open could repeat or skip steps that the application's
# database knows differently. Schedules are made again from the application's database; an unfinished run waits there for a person.
# With A also not: accounts and passwords, provider keys, the .local folder. DIR holds everything about every client: delete it afterwards.
set -euo pipefail
unset BN_DEPLOY_ENV   # an exported value would win over deploy.env in Docker Compose and reach the other installation
E="${BN_MOVE_ETC:-/etc/brain-nexus}"; BN="${BN_MOVE_BN:-/usr/local/sbin/bn}"; MARK="${BN_MOVE_MARK:-/var/lib/brain-nexus/data-move}"; PROMOTION="$(dirname "$MARK")/promotion"
die() { echo "move-data: $*" >&2; exit 2; }
say() { echo "move-data: $*"; }
[ "$(id -u)" -eq 0 ] || die "run with sudo"
step="${1:-}"; case "$step" in unpack) [ $# -eq 3 ] || die "unpack needs the file and the form (*.gpg) or the private key (*.age)" ;; aside) [ $# -eq 4 ] && [ "$3" = --confirm ] || die "aside DIR --confirm DATABASE (BN_DB_NAME of this server)" ;; check|restore|undo) [ $# -eq 2 ] || die "$step needs the folder of the backup" ;; finish) [ $# -eq 1 ] || die "finish takes nothing else" ;; *) sed -n '2,19p' "$0" >&2; exit 2 ;; esac
if [ "$step" = unpack ]; then
  F="$2"; K="$3"; to="${BN_MOVE_DATA:-/root/brain-nexus-setup/data}"; [ -s "$F" ] || die "no file $F"; [ -r "$K" ] || die "no file $K"
  [ ! -s "$F.sha256" ] || (cd "$(dirname "$F")" && sha256sum -c --quiet "$(basename "$F").sha256") || die "the file is damaged: copy it again"
  umask 077; install -d -m 0700 "$to"; tmp="$(mktemp -d "$to/.unpack.XXXXXX")"; trap 'rm -rf -- "$tmp"' EXIT; mkdir "$tmp/gpg" "$tmp/d"
  case "$F" in
    *.gpg) ask=(); [ -z "${BN_MOVE_PASSWORD_FILE:-}" ] || ask=(--batch --passphrase-file "$BN_MOVE_PASSWORD_FILE")
      gpg --homedir "$tmp/gpg" --quiet --no-symkey-cache --pinentry-mode loopback "${ask[@]}" -d "$F" | tar -x --no-same-owner -C "$tmp/d" || die "not opened: wrong password, or not the whole file. Nothing was changed" ;;
    *.age) age -d -i "$K" "$F" | tar -x --no-same-owner -C "$tmp/d" || die "not opened: another key, or not the whole file. Nothing was changed" ;;
    *) die "the file must end with .tar.gpg or .tar.age" ;; esac
  d="$(find "$tmp/d" -mindepth 1 -maxdepth 1 -type d)"; [ -d "$d" ] || die "unexpected content"
  [ ! -e "$to/${d##*/}" ] || die "$to/${d##*/} exists already"
  if [ -f "$tmp/d/old-keys.env" ]; then python3 -I - "$tmp/d/old-keys.env" "$K" <<'P' || die "the form was not changed"
import os, sys
old = dict(x.split("=", 1) for x in open(sys.argv[1], encoding="utf-8").read().splitlines() if x)
form = open(sys.argv[2], encoding="utf-8").read().splitlines(); put = []
if not any(x.startswith("BN_DEPLOY_ENV=") for x in form): sys.exit("this is not the form (server.env)")
for k, v in old.items():
    at = [i for i, x in enumerate(form) if x.startswith(k + "=")]; now = form[at[-1]].split("=", 1)[1].strip().strip("\"'") if at else ""
    if now not in ("", v): sys.exit(f"{k} in the form is another one than in the old installation: empty it, then repeat")
    if now: continue
    if at: form[at[-1]] = f"{k}={v}"
    else: form.append(f"{k}={v}")
    put.append(k)
tmp = sys.argv[2] + ".new"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f: f.write("\n".join(form) + "\n")
os.replace(tmp, sys.argv[2]); print("move-data: put into the form:", ", ".join(put) or "nothing, all there already")
P
  fi
  mv "$d" "$to/"; say "unpacked: $to/${d##*/}"; say "unpack done"; exit 0
fi
[ -r "$E/deploy.env" ] && [ -x "$BN" ] || die "first: install.sh files, check, database, temporal"
REL="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
val() { sed -n "s/^$1=//p" "$E/${2:-deploy.env}" | tail -1; }
DB="$(val BN_DB_NAME)"; OWNER="$(val BN_DB_OWNER_ROLE)"; APP="$(val BN_DB_APP_ROLE)"
for x in "$DB" "$OWNER" "$APP"; do [[ "$x" =~ ^[a-z_][a-z0-9_]{0,50}$ ]] || die "BN_DB_NAME, BN_DB_OWNER_ROLE and BN_DB_APP_ROLE in $E/deploy.env must be plain names"; done
bn() { "$BN" --progress quiet "$@"; }
pg() { bn exec -T postgres sh -c 't="$1"; shift; exec "$t" -U "$POSTGRES_USER" "$@"' _ "$@"; }
sql() { pg psql -X -q -At -v ON_ERROR_STOP=1 -d "${2:-$DB}" -c "$1" </dev/null; }
# the API's container with the administrator of the database for this one command: it reaches the storage and the ledger of deletions
admin_run() { bn run --rm --no-deps -T --env-from-file "$E/secrets/migration.env" backend "$@"; }
tables() { sql "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r','p')" "${1:-$DB}"; }
running() { local s c; for s in idp backend frontend worker-core worker-media; do c="$(bn ps -aq "$s" 2>/dev/null | head -1)"; [ -z "$c" ] || docker inspect -f '{{.State.StartedAt}}' "$c" | grep -q '^0001-' || { echo "$s"; return 0; }; done; return 1; }
volume() { bn config --format json | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["volumes"][sys.argv[1]]["name"])' "$1"; }
paid_volume() { local v; v="$(volume media)" && echo "${v%media}generation-paid"; }
in_paid() { docker run --rm -i --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 \
  -v "$(paid_volume):/var/lib/brainnexus/generation" "$(val BN_BACKEND_IMAGE)" "$@"; }
in_store() { bn run --rm --no-deps -T backend "$@"; }
MEDIA=/var/lib/brainnexus/media; RUNS=/var/lib/brainnexus/production-runs; PAID=/var/lib/brainnexus/generation/paid-media

# Unpacks a .tar.gz from standard input as the user of the containers. Beside the target first, so an interrupted copy never counts.
UNPACK='
import os, shutil, sys, tarfile
to = sys.argv[1]; tmp = os.path.join(to, ".moving"); os.makedirs(to, mode=0o700, exist_ok=True)
shutil.rmtree(tmp, ignore_errors=True)
if os.listdir(to): sys.exit("not empty: " + to)
os.mkdir(tmp, 0o700); n = b = 0
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|*") as t:
    for m in t:
        t.extract(m, tmp, filter="data")
        if not m.isdir(): n += 1; b += m.size
for x in os.listdir(tmp): os.rename(os.path.join(tmp, x), os.path.join(to, x))
os.rmdir(tmp); print(n, "files,", b // 1000000, "MB")
'
# Empties the target again, but only when it holds exactly the files of the archive (names and sizes), nothing newer. "look": only asks.
EMPTY='
import os, shutil, sys, tarfile
to = sys.argv[1]; have = {}; was = {}
for d, _, fs in os.walk(to):
    for f in fs: p = os.path.join(d, f); have[os.path.relpath(p, to)] = os.path.getsize(p)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|*") as t:
    for m in t:
        if not m.isdir(): was[os.path.normpath(m.name)] = was[os.path.normpath(m.linkname)] if m.islnk() else m.size
have = {k: v for k, v in have.items() if not k.startswith(".moving" + os.sep)}
if have and have != was: sys.exit("holds files that are not from this package; nothing was deleted: " + to)
if sys.argv[2] == "look": sys.exit(0)
for x in os.listdir(to) if os.path.isdir(to) else []: p = os.path.join(to, x); shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
'
# As the application itself sees it: one client never sees another, and every file that the database names is there and unchanged.
LOOK='
import hashlib, json, os, sys
from pathlib import Path
from sqlalchemy import text
from brain_nexus.config.settings import load_settings
from brain_nexus.infra.db import Database
s = load_settings(); db = Database(s.app_dsn()); bad = []; seen = ok = files = 0; gone = {}
media, runs = Path(sys.argv[1]), Path(sys.argv[2]); clients = sys.argv[3:]; done = {}
# Rows of no client are for all. Rows of the operator are read by clients where the operator keeps something for them (0055 and later):
# those five tables; in any other table it is said, not hidden. Rows of ANOTHER CLIENT are never right.
OPERATOR = os.environ.get("BN_PLATFORM_OPERATOR_TENANT", "platform-operator"); more = {}
CATALOGUE = {"provider_people", "provider_speech_models", "taxonomy_nodes", "studio_collections", "studio_collection_items"}
ASK = ("SELECT count(*) FILTER (WHERE tenant_id = :t), count(*) FILTER (WHERE tenant_id IS NOT NULL AND tenant_id NOT IN (:t, :o)),"
       " count(*) FILTER (WHERE tenant_id = :o AND tenant_id <> :t) FROM ")
def look(c, t, one):
    mine, others, operator = c.execute(text(ASK + chr(34) + t + chr(34)), {"t": one, "o": OPERATOR}).one()
    if others: bad.append(f"{t}: {others} rows of another client" if one else f"{t}: {others} rows of clients without any scope")
    if operator and t not in CATALOGUE: more[t] = operator
    return mine
def same(p, sha):
    if p not in done:
        h = hashlib.sha256()
        try:
            with open(p, "rb") as f:
                for part in iter(lambda: f.read(1 << 20), b""): h.update(part)
            done[p] = h.hexdigest()
        except FileNotFoundError: done[p] = None
    return done[p] == sha if done[p] else None
with db.engine.begin() as c:
    who = c.execute(text("SELECT current_user, (SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user)")).one()
    if who[0] != s.db.app_role or who[1]: bad.append("the application role can see too much")
    own = [r[0] for r in c.execute(text("SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = :n AND NOT a.attisdropped"
        " WHERE c.relnamespace = CAST(:p AS regnamespace) AND c.relkind = :k AND c.relforcerowsecurity AND has_table_privilege(c.oid, :s) ORDER BY 1"),
        {"n": "tenant_id", "p": "public", "k": "r", "s": "SELECT"})]
    for t in own: look(c, t, "")
for one in clients:
    with db.scoped(one) as c:
        for t in own: seen += look(c, t, one)
        brands = [r[0] for r in c.execute(text("SELECT brand_id FROM brands ORDER BY 1"))]
    for brand in brands:
        with db.scoped(one, brand) as c:
            want = [(media / k, sha) for k, sha in c.execute(text("SELECT storage_key, sha256 FROM media_assets WHERE backend = :l"), {"l": "local"}) if k]
            want += [(runs / str(e) / p / "artifacts" / "media" / f, sha) for e, p, f, sha in c.execute(text(
                "SELECT DISTINCT e.execution_id, e.objective->>:p, x->>:f, x->>:h FROM brain_executions e CROSS JOIN LATERAL"
                " jsonb_path_query(e.result, CAST(:j AS jsonpath)) x WHERE e.objective->>:k = :v"),
                {"p": "pipeline", "f": "file", "h": "asset_sha256", "j": "$.stages[*].media[*]", "k": "kind", "v": "production_run_b9c"}) if p and f and sha]
        for path, sha in want:
            files += 1; r = same(path, sha)
            if r: ok += 1
            elif r is None: gone[str(path)] = 1
            else: bad.append(f"changed: {path.name[:16]}")
print(json.dumps({"tables_asked": len(own), "rows_seen_by_their_client": seen, "files_named": files, "files_right": ok, "not_there": sorted(gone), "operator_rows": more, "bad": bad[:20]}))
sys.exit(2 if bad else 0)
'

whole() { # folder with one dump, its counts and checksums -> FOUND
  [ -s "$1/SHA256SUMS" ] && [ -s "$1/expected_status.json" ] || die "$1 is no backup of this application (SHA256SUMS and expected_status.json)"
  (cd "$1" && sha256sum -c --quiet --strict SHA256SUMS) || die "the package is damaged or not complete: copy it again"
  local f n=0; for f in "$1"/*; do [ "${f##*/}" = SHA256SUMS ] || grep -qE "^[0-9a-f]{64} [ *](\./)?$(printf '%s' "${f##*/}" | sed 's/\./\\./g')\$" "$1/SHA256SUMS" || die "${f##*/} is not in the list of checksums"
    case "$f" in *.dump) FOUND="$f"; n=$((n + 1)) ;; esac; done
  [ "$n" = 1 ] || die "exactly one .dump belongs into $1, found $n"
}
look_at_package() { # DIR -> DIR, DUMP, REV and the archives; changes nothing
  DIR="$(cd "$1" 2>/dev/null && pwd)" || die "no folder $1"
  OWN=0; APPDIR="$DIR"; MEDIA_TAR="$DIR/media_store.tar.gz"; RUNS_TAR="$DIR/production_runs.tar.gz"; PAID_TAR="$DIR/paid_media.tar.gz"; IDP=""
  if [ -d "$DIR/volumes" ] || [ -d "$DIR/keycloak" ]; then OWN=1; APPDIR="$DIR/$DB"; IDP="$DIR/keycloak"; local v; v="$(volume media)"; v="${v%media}"
    # one exception: promote.sh recorded exactly this backup of this server's own staging installation, and production was never started
    if [ ! -d "$APPDIR" ] && [ "$(val BN_DEPLOY_ENV)" = production ] && [ -s "$PROMOTION" ] && grep -qxF "from staging $DIR" "$PROMOTION" && ! grep -q '^started' "$PROMOTION"; then
      APPDIR="$DIR/brain_nexus_staging"; v="${v/-production-/-staging-}"; say "a backup of the staging installation of this server"; fi
    [ -d "$APPDIR" ] || die "this backup holds no database $DB: it is of another kind of server"
    MEDIA_TAR="$DIR/volumes/${v}media.tar"; RUNS_TAR="$DIR/volumes/${v}production-runs.tar"; PAID_TAR="$DIR/volumes/${v}generation-paid.tar"; PAID="${PAID%/paid-media}"; whole "$IDP"; fi
  whole "$APPDIR"; DUMP="$FOUND"; [ "$OWN" = 0 ] || IDP_DUMP="$IDP/keycloak.dump"
  REV="$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["revision"])' "$APPDIR/expected_status.json")"
  grep -rqE "^revision(: str)? = [\"']$REV[\"']" "$REL/apps/backend/migrations/versions/" || die "the data is of $REV, which this release does not know: take a release that is at least as new as the old installation"
}
empty_server() {
  local s; if s="$(running)"; then die "$s was started already: data moves only onto a server that has not worked yet"; fi
  bn up -d --wait postgres >/dev/null 2>&1 || die "PostgreSQL does not start"
  [ "$(sql "SELECT 1 FROM pg_database WHERE datname = '$DB'" postgres)" = 1 ] || die "first: install.sh database"
  [ "$(tables)" = 0 ] || die "the database $DB holds tables already. Nothing was changed"
  [ "$OWN" = 0 ] || [ "$(tables keycloak)" = 0 ] || die "the database keycloak holds tables already. Nothing was changed"
}
store_empty() { in_store python -c 'import os, sys; sys.exit([p for p in sys.argv[1:] if [x for x in os.listdir(p) if x != ".moving"]] and 1 or 0)' "$MEDIA" "$RUNS" || die "the storage for media or production runs holds files already. Nothing was changed"
  local v; v="$(paid_volume)"; ! docker volume inspect "$v" >/dev/null 2>&1 || in_paid python -c 'import os, sys; sys.exit(any(f for _, _, f in os.walk(sys.argv[1])))' "${PAID%/paid-media}" || die "$v holds files already. Nothing was changed"; }
new_idp_db() { sql 'CREATE DATABASE keycloak OWNER keycloak' postgres; sql 'REVOKE ALL ON DATABASE keycloak FROM PUBLIC' postgres; }
is_db() { [ "$(sql "SELECT 1 FROM pg_database WHERE datname = '$1'" postgres)" = 1 ]; }
same_rows() { # database, expected_status.json: every table row for row
  # shellcheck source=../backup/consistent_dump.sh
  . "$REL/infra/deploy/backup/consistent_dump.sh"
  { echo 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;'; status_sql; echo 'COMMIT;'; } | pg psql -X -q -At -v ON_ERROR_STOP=1 -d "$1" >"$now" || return 1
  python3 -I - "$2" "$now" "$1" <<'P'
import json, sys
a, b = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
bad = [t for t in sorted(set(a["tables"]) | set(b["tables"])) if a["tables"].get(t) != b["tables"].get(t)]
bad += [k for k in ("revision", "audit_chains") if a[k] != b[k]]
print(f"move-data: database {sys.argv[3]}: {len(b['tables'])} tables, {sum(t['rows'] for t in b['tables'].values())} rows, " + ("each the same as in the old installation" if not bad else "DIFFERENT: " + ", ".join(bad[:20])))
sys.exit(bool(bad))
P
}
schema() { # section, with the names of the roles of this server; the content of the tables is never touched
  pg pg_restore --section="$1" -f - <"$DUMP" | sed -E "s/\\bbn_sandbox_owner\\b/$OWNER/g; s/\\bbn_sandbox_app\\b/$APP/g"; }

case "$step" in
  check)
    look_at_package "$2"; empty_server; store_empty
    k="$(val BN_PROTO_AUDIT_KEY_ID secrets/app.env)"; [ -n "$k" ] || die "BN_PROTO_AUDIT_KEY_ID is empty"
    say "the package is whole: ${DUMP##*/}, state $REV"; say "this server is empty; audit key id here: $k (must be the one of the old installation)"
    for a in "$MEDIA_TAR" "$RUNS_TAR" "$PAID_TAR" ${IDP_DUMP:+"$IDP_DUMP"}; do [ -s "$a" ] && say "there: ${a##*/}" || say "NOT IN THE PACKAGE: ${a##*/}"; done ;;
  restore)
    look_at_package "$2"; empty_server; store_empty; install -d -m 0755 "$(dirname "$MARK")"
    say "database: one transaction, a few minutes"
    # COMMIT is sent only when all three parts were read to their end; otherwise nothing remains
    { echo 'BEGIN;'; schema pre-data && pg pg_restore --section=data -f - <"$DUMP" && schema post-data && echo 'COMMIT;'; } \
      | pg psql -X -q -v ON_ERROR_STOP=1 -d "$DB" >/dev/null || die "the database was not restored; it is still empty"
    [ "$(tables)" != 0 ] || die "the database was not restored; it is still empty"
    echo "restored ${DIR##*/} $(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$MARK"
    fail() { die "$*. Do not start this server. Empty it again with: move_data.sh undo $DIR"; }
    sql 'ANALYZE' >/dev/null
    now="$(mktemp)"; trap 'rm -f "$now"' EXIT
    same_rows "$DB" "$APPDIR/expected_status.json" || fail "the database is not the one of the package"
    if [ "$OWN" = 1 ]; then
      { echo 'BEGIN;'; pg pg_restore -f - <"$IDP_DUMP" && echo 'COMMIT;'; } | pg psql -X -q -v ON_ERROR_STOP=1 -d keycloak >/dev/null || fail "the database of the sign-in provider"
      same_rows keycloak "$IDP/expected_status.json" || fail "the accounts are not the ones of the package"
      [ "$(sql "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r','S') AND relowner <> 'keycloak'::regrole" keycloak)" = 0 ] || fail "wrong owner in the database keycloak"
      say "accounts of the sign-in provider: $(sql "SELECT count(*) FROM user_entity u JOIN realm r ON r.id = u.realm_id WHERE r.name = 'brain-nexus' AND u.service_account_client_link IS NULL" keycloak), with the same identities as before"; fi
    wrong="$(sql "WITH mine AS (SELECT oid FROM pg_roles WHERE rolname = '$OWNER'), ext AS (SELECT objid FROM pg_depend WHERE deptype = 'e')
      SELECT string_agg(x, ', ') FROM (SELECT c.relname AS x FROM pg_class c WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r','p','S','v','m') AND relowner <> (TABLE mine) AND oid NOT IN (TABLE ext)
      UNION ALL SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND oid NOT IN (TABLE ext) AND (proowner <> (TABLE mine) OR prosrc ~ 'bn_sandbox_(owner|app)')
      UNION ALL SELECT polname FROM pg_policy p, unnest(polroles) r WHERE r <> 0 AND r NOT IN (SELECT oid FROM pg_roles WHERE rolname IN ('$OWNER', '$APP'))) w")"
    [ -z "$wrong" ] || fail "wrong owner or role: ${wrong:0:300}"
    a="$(pg pg_restore --schema-only -f - <"$DUMP" | grep -c 'FORCE ROW LEVEL SECURITY;' || true)"; b="$(sql "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relforcerowsecurity AND relrowsecurity")"
    [ "$a" = "$b" ] && [ "$b" -gt 0 ] || fail "row security: $b tables instead of $a"; say "owner and roles of this server everywhere; row security forced on $b tables"
    if [ -s "$MEDIA_TAR" ]; then n="$(in_store python -c "$UNPACK" "$MEDIA" <"$MEDIA_TAR")" || fail "media"; say "media: $n"; fi
    if [ -s "$RUNS_TAR" ]; then n="$(in_store python -c "$UNPACK" "$RUNS" <"$RUNS_TAR")" || fail "production runs"; say "production runs: $n"; fi
    if [ -s "$PAID_TAR" ]; then
      v="$(paid_volume)"; docker volume inspect "$v" >/dev/null 2>&1 || docker volume create --label "com.docker.compose.project=$(bn config --format json | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["name"])')" \
        --label com.docker.compose.volume=generation-paid "$v" >/dev/null
      n="$(in_paid python -c "$UNPACK" "$PAID" <"$PAID_TAR")" || fail "files of paid orders"; say "files of paid orders, in $v: $n"; fi
    mapfile -t clients < <(sql "SELECT tenant_id FROM tenants ORDER BY 1")
    seen="$(in_store python -c "$LOOK" "$MEDIA" "$RUNS" "${clients[@]}")" || { echo "$seen" >&2; fail "separation of the clients or stored files"; }
    { tar -tf "$MEDIA_TAR" 2>/dev/null | sed "s#^\./#$MEDIA/#"; tar -tf "$RUNS_TAR" 2>/dev/null | sed "s#^\./#$RUNS/#"; } >"$now"
    python3 -I - "$seen" "$now" <<'P' || fail "files of the package are missing"
import json, sys
s = json.loads(sys.argv[1]); had = set(open(sys.argv[2], encoding="utf-8").read().splitlines()); lost = [x for x in s["not_there"] if x in had]
print(f"move-data: every client sees its own rows and the shared catalogue only ({s['tables_asked']} tables asked, for each client and without one)")
if s["operator_rows"]: print("move-data: LOOK AT THIS: clients can also read rows of the operator in", ", ".join(s["operator_rows"]))
print(f"move-data: files named by the database: {s['files_named']}, right: {s['files_right']}, already missing in the old installation: {len(s['not_there']) - len(lost)}" + (f", LOST: {len(lost)}" if lost else ""))
sys.exit(bool(lost))
P
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py audit-verify >"$now" || fail "the audit trail does not fit the key: BN_PROTO_AUDIT_HMAC_KEY and BN_PROTO_AUDIT_KEY_ID must be the ones of the old installation"
    say "audit trail: $(python3 -I -c 'import json, sys; c = json.load(open(sys.argv[1]))["audit_chains"]; print(sum(x["rows"] for x in c.values()), "entries of", len(c), "clients, every signature valid")' "$now")"
    say "next: install.sh backup, install.sh migrate, then move_data.sh finish" ;;
  finish)
    [ -s "$MARK" ] || die "nothing was restored here"
    if s="$(running)"; then die "$s was started already: stop it first (bn stop)"; fi
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py status | grep -q '"up_to_date": true' || die "first: install.sh backup, install.sh migrate"
    out="$(admin_run python scripts/deploy_db.py post-restore --confirm-restored)" || { echo "$out" >&2; die "do not start this server: the ledger of deletions or the hold is not right"; }
    python3 -I -c 'import json, sys; d = json.loads(sys.argv[1]); print("move-data: sessions of the old installation ended:", d["sessions_revoked"]); print("move-data: held until a person has compared it:", json.dumps(d["held"])); print("move-data: ledger of deletions:", d["tombstones"]["status"], "/ outside:", d["tombstones_offhost"]["status"])' "$out"
    # what the record outside does not have yet goes there now; then it must cover every entry of this server
    if more="$(python3 -I -c 'import json, sys; o = json.loads(sys.argv[1])["tombstones_offhost"]; print(o["local_records"] if o.get("behind_local") else "")' "$out")" && [ -n "$more" ]; then
      admin_run python scripts/tombstone_ledger.py export >/dev/null && admin_run python scripts/tombstone_ledger.py verify --min-records "$more" >/dev/null || die "the record of deletions did not reach the bucket outside: do not start this server"
      say "record of deletions outside: all $more entries"; fi
    [ "$(sql 'SELECT restore_state()')" = known ] || die "the mark of the move is missing: do not start this server"
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py audit-verify >/dev/null || die "the audit trail is not valid"
    echo "finished $(date -u +%Y-%m-%dT%H:%M:%SZ)" | tee -a "$MARK" >/dev/null; [ ! -s "$PROMOTION" ] || tail -1 "$MARK" >>"$PROMOTION"; say "ready: install.sh start" ;;
  undo)
    look_at_package "$2"; [ -s "$MARK" ] && grep -q "^restored ${DIR##*/} " "$MARK" || die "this package was not restored here"
    if s="$(running)"; then die "$s has worked with the data already. Nothing was changed; use a backup of this server"; fi
    for how in look go; do
      [ ! -s "$MEDIA_TAR" ] || in_store python -c "$EMPTY" "$MEDIA" $how <"$MEDIA_TAR"; [ ! -s "$RUNS_TAR" ] || in_store python -c "$EMPTY" "$RUNS" $how <"$RUNS_TAR"
      [ ! -s "$PAID_TAR" ] || ! docker volume inspect "$(paid_volume)" >/dev/null 2>&1 || in_paid python -c "$EMPTY" "$PAID" $how <"$PAID_TAR"; done
    ts="$(date -u +%Y%m%d%H%M%S)"; sql "ALTER DATABASE \"$DB\" RENAME TO \"${DB}_undone_$ts\"" postgres
    [ "$OWN" = 0 ] || { sql "ALTER DATABASE keycloak RENAME TO \"keycloak_undone_$ts\"" postgres; new_idp_db; }
    bn run --rm --no-deps -T migrate python scripts/deploy_db.py provision; mv "$MARK" "$MARK.undone"; [ ! -s "$PROMOTION" ] || sed -i '/^finished /d' "$PROMOTION"
    say "empty again. Set aside, for a person to delete later: databases named *_undone_$ts" ;;
  aside)
    [ "$4" = "$DB" ] || die "the database of this server is $DB: write --confirm $DB"
    look_at_package "$2"; [ "$OWN" = 1 ] || die "aside is for a backup of this server itself"
    ! systemctl is-active --quiet brain-nexus-backup.service 2>/dev/null || die "a backup is running: wait for its end"
    on="$(bn ps --services --status running --status restarting | grep -vxE 'postgres|' | tr '\n' ' ' || true)"; [ -z "$on" ] || die "still running: $on. First: bn stop"
    # files: the folder of a volume becomes the folder of a new volume, one rename each. Not a hidden folder in the same volume: the nightly
    # backup would copy it again every night, and the application could still reach the files of a client who is deleted later
    vols=(); bytes=0; for v in "$(volume media)" "$(volume production-runs)" "$(paid_volume)"; do
      at="$(docker volume inspect -f '{{.Mountpoint}}' "$v" 2>/dev/null)" || continue
      [ "$(docker volume inspect -f '{{.Driver}}' "$v")" = local ] && [ -d "$at" ] || die "the files of $v are not on this server's disk. Nothing was changed"
      [ -n "$(find "$at" -mindepth 1 -print -quit)" ] || continue
      vols+=("$v"); bytes=$((bytes + $(du -sb "$at" | cut -f1))); done
    bn up -d --wait postgres >/dev/null 2>&1 || die "PostgreSQL does not start. Nothing was changed"
    dbs=(); for d in "$DB" keycloak temporal temporal_visibility; do ! is_db "$d" || [ "$(tables "$d")" = 0 ] || { dbs+=("$d"); bytes=$((bytes + $(sql "SELECT pg_database_size('$d')" postgres))); }; done
    [ $((${#vols[@]} + ${#dbs[@]})) -gt 0 ] || die "there is nothing to set aside: go on with install.sh database"
    # the restored copy, then the next backup: once as files and once encrypted
    free="$(df -B1 --output=avail "$(docker info -f '{{.DockerRootDir}}')" | tail -1)"; need=$((3 * bytes + 1000000000))
    [ "$free" -gt "$need" ] || die "not enough disk: about $((need / 1000000000)) GB are needed, $((free / 1000000000)) GB are free. Nothing was changed"
    systemctl stop brain-nexus-backup.timer 2>/dev/null || true   # install.sh backup switches it on again
    ts="$(date -u +%Y%m%d%H%M%S)"; drop=""
    for d in ${dbs[@]+"${dbs[@]}"}; do sql "ALTER DATABASE \"$d\" RENAME TO \"${d}_aside_$ts\"" postgres; drop+="DROP DATABASE \"${d}_aside_$ts\"; "; [ "$d" != keycloak ] || new_idp_db; done
    bn --profile "*" rm -s -f >/dev/null 2>&1; [ -z "$(bn --profile "*" ps -aq)" ] || die "old containers are still there: repeat this step"
    for v in ${vols[@]+"${vols[@]}"}; do
      at="$(docker volume inspect -f '{{.Mountpoint}}' "$v")"; docker volume create "${v}-aside-$ts" >/dev/null; to="$(docker volume inspect -f '{{.Mountpoint}}' "${v}-aside-$ts")"
      own="$(stat -c '%u:%g' "$at")"; mode="$(stat -c %a "$at")"; rmdir "$to"; mv -T "$at" "$to"; install -d -o "${own%:*}" -g "${own#*:}" -m "$mode" "$at"; done
    [ ! -e "$MARK" ] || mv "$MARK" "$MARK.aside-$ts"
    say "set aside: ${dbs[*]-} ${vols[*]-}. The record of deletions stayed where it is"
    say "a person deletes it when the restored server has proved itself, soon, because it holds everything about every client:"
    [ -z "$drop" ] || echo "  echo '$drop' | bn exec -T postgres sh -c 'psql -U \"\$POSTGRES_USER\" -d postgres'"
    [ "${#vols[@]}" = 0 ] || echo "  docker volume rm$(printf " %s-aside-$ts" "${vols[@]}")"
    say "next: install.sh database, temporal, then move_data.sh check $DIR" ;;
esac
say "$step done"
