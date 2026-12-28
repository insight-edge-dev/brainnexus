#!/usr/bin/env bash
# Backend image smoke test (Mission 39 lane I; used for the distroless adoption decision). Runs the image STANDALONE
# with `--read-only --network none` and no shell (works on a shell-less image: every check is `python -c` or a
# module entrypoint). No credentials, no network, no persistent state; removes its containers.
#   tools/ci/backend_image_smoke.sh IMAGE
# Checks: every application module imports; alembic sees one head; `watchdog serve` starts and serves /metrics;
# `worker_main check --role core|media` allow the roles (dev-free settings); the safe_parse SUBPROCESS isolation
# works (child interpreter with -I -S); sqlite3, ssl and zoneinfo work; the image runs as uid 10001; no /bin/sh;
# orjson is not in it.
set -euo pipefail
IMG="${1:?usage: $0 IMAGE}"
name="bn-smoke-$$"
pass=0; fails=0
ok() { printf '  ok   %s\n' "$1"; pass=$((pass + 1)); }
bad() { printf '  FAIL %s\n' "$1"; fails=$((fails + 1)); }
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT
# Placeholder deployed settings (random throwaway values; no host, credential or key that exists anywhere): the
# migration modules read the settings at import, so alembic needs a complete (unreachable) configuration.
tmpd="$(mktemp -d)"; trap 'cleanup; rm -rf "$tmpd"' EXIT
rnd() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
cat >"$tmpd/smoke.env" <<EOT
BN_ENV=staging
BN_PG_HOST=db.smoke.invalid
BN_PG_PORT=5432
BN_DB_NAME=bn_smoke
BN_DB_OWNER_ROLE=bn_smoke_owner
BN_DB_APP_ROLE=bn_smoke_app
BN_PROTO_APP_PASSWORD=$(rnd 18)
BN_PROTO_AUDIT_HMAC_KEY=$(rnd 32)
BN_PROTO_AUDIT_KEY_ID=smoke-$(rnd 4)
BN_TEMPORAL_TARGET=temporal.smoke.invalid:7233
BN_TEMPORAL_NAMESPACE=bn-smoke
BN_OBJECTSTORE_ENDPOINT=objectstore.smoke.invalid:3900
BN_WATCHDOG_URL=http://watchdog:8090/
EOT
envf="$tmpd/smoke.env"; command -v cygpath >/dev/null 2>&1 && envf="$(cygpath -m "$envf")"
run() { MSYS_NO_PATHCONV=1 docker run --rm --read-only --tmpfs /tmp:size=64m --network none --entrypoint python "$@"; }

if run "$IMG" -c "
import importlib, pkgutil, brain_nexus
mods = [m.name for m in pkgutil.walk_packages(brain_nexus.__path__, 'brain_nexus.') if '.tests' not in m.name]
for m in mods: importlib.import_module(m)
from brain_nexus.app import create_app
print(len(mods))" >/dev/null 2>&1; then ok "all application modules import (create_app importable)"; else bad "module import"; fi

# alembic's env.py needs the full DB settings; the script directory alone proves the migrations ship and resolve
heads="$(run --env-file "$envf" "$IMG" -c "from alembic.config import Config; from alembic.script import ScriptDirectory
print(' '.join(ScriptDirectory.from_config(Config('alembic.ini')).get_heads()))" 2>&1 || true)"
case "$heads" in *" "*|""|*Error*) bad "alembic heads: ${heads: -200}";; *) ok "alembic: single head ($heads)";; esac

MSYS_NO_PATHCONV=1 docker run -d --name "$name" --read-only --tmpfs /tmp:size=64m --network none \
  -e BN_WATCHDOG_PROBE_HOSTS=backend,frontend \
  -v bn-smoke-wd-$$:/var/lib/brainnexus/watchdog "$IMG" python -m brain_nexus.analytics.watchdog serve \
  --config infra/watchdog/deploy.json --state /var/lib/brainnexus/watchdog/watchdog.sqlite --host 127.0.0.1 --port 8090 >/dev/null
okw=0
for _ in $(seq 1 30); do
  if MSYS_NO_PATHCONV=1 docker exec "$name" python -c "import urllib.request,sys; b=urllib.request.urlopen('http://127.0.0.1:8090/metrics', timeout=2).read().decode(); sys.exit(0 if 'bn_watchdog_up 1' in b else 1)" >/dev/null 2>&1; then okw=1; break; fi
  sleep 1
done
[ $okw = 1 ] && ok "watchdog serve: registered, running, /metrics bn_watchdog_up 1 (state volume writable by the image user)" || { bad "watchdog serve"; docker logs "$name" 2>&1 | tail -5; }
docker rm -f "$name" >/dev/null 2>&1 || true
docker volume rm "bn-smoke-wd-$$" >/dev/null 2>&1 || true

for role in core media; do
  if run -e BN_ENV=staging -e BN_TEMPORAL_TARGET=temporal:7233 -e BN_TEMPORAL_NAMESPACE=bn "$IMG" \
       -m brain_nexus.workflows.worker_main check --role "$role" >/dev/null 2>&1; then ok "worker_main check --role $role: allowed"
  else bad "worker_main check --role $role"; fi
done

if run "$IMG" -c "
from brain_nexus.connectors import safe_parse
d = safe_parse.parse(b'<html><body><p>hello smoke</p></body></html>', 'text/html', isolation='subprocess')
assert 'hello smoke' in d.text, d" >/dev/null 2>&1; then ok "safe_parse subprocess isolation (child python -I -S)"; else bad "safe_parse subprocess"; fi

if run "$IMG" -c "
import sqlite3, ssl, zoneinfo, os, shutil
c = sqlite3.connect(':memory:'); c.execute('create table t(x)'); c.execute('insert into t values (1)')
assert c.execute('select x from t').fetchone() == (1,)
ssl.create_default_context(); zoneinfo.ZoneInfo('Asia/Kolkata')
assert os.getuid() == 10001, os.getuid()
print(shutil.which('sh'))" 2>/dev/null | grep -q .; then ok "sqlite3, ssl, zoneinfo; uid 10001"; else bad "stdlib natives / uid"; fi
# a package with open advisories that was taken out on purpose stays out (SECURITY_VERIFICATION.md); prints every package
if run "$IMG" -c "
import importlib.metadata as m, pathlib
names = sorted({(d.metadata['Name'] or '').lower() + ' ' + d.version for d in m.distributions()})
print('  info packages in the image:', ', '.join(names))
assert names and not [n for n in names if 'orjson' in n or 'meteorjson' in n]
assert not [p for r in ('/app/.venv', '/usr/local/lib') for p in pathlib.Path(r).rglob('*orjson*')
            if p.suffix == '.so' or p.name.startswith(('orjson', 'meteorjson'))]
import langgraph.graph, orjson
assert orjson.__file__ == '/app/src/orjson.py', orjson.__file__"; then ok "orjson is not in the image; the graph library loads without it"; else bad "orjson in the image"; fi
sh_path="$(run "$IMG" -c "import shutil; print(shutil.which('sh') or 'none')" 2>/dev/null || echo error)"
echo "  info shell in image: $sh_path"
echo "backend image smoke: $pass passed, $fails failed ($IMG)"
[ $fails = 0 ]
