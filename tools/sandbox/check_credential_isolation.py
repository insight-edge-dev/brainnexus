"""Credential isolation check for the local sandbox (PROTOTYPE). Prints no secret values.

  apps/backend/.venv/Scripts/python.exe -I tools/sandbox/check_credential_isolation.py

1. Role separation: bn_sandbox_app can log in to bn_sandbox_dev only; it is not superuser, cannot bypass
   RLS, create databases or roles; no other application role may CONNECT to bn_sandbox_dev.
2. App-role RLS: without tenant claims the app role sees zero rows in tenant tables.
3. Secret leakage: no value from .local/sandbox.env or infra/compose/.env appears in git-tracked files,
   run logs, frontend build output (server + static bundles) or test reports.
Exit 0 when every check passes.
"""

import json
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]


def read_env(p: Path) -> dict[str, str]:
    out = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


sandbox = read_env(ROOT / ".local" / "sandbox.env")
compose = read_env(ROOT / "infra" / "compose" / ".env")
port = int(compose.get("POSTGRES_PORT", "5432"))
results: list[tuple[str, bool | None, str]] = []  # ok=None means N/A (not exercised; never counted as PASS)


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))


def app_connect(db: str):
    return psycopg.connect(host="127.0.0.1", port=port, user="bn_sandbox_app",
                           password=sandbox["BN_SANDBOX_APP_PASSWORD"], dbname=db, connect_timeout=5)


def legacy_test_db_exists() -> bool:
    with psycopg.connect(host="127.0.0.1", port=port, user=compose["POSTGRES_USER"],
                         password=compose["POSTGRES_PASSWORD"], dbname="postgres") as c:
        return c.execute("SELECT 1 FROM pg_database WHERE datname='bn_proto_test'").fetchone() is not None


# 1. role separation
with app_connect("bn_sandbox_dev") as c:
    check("bn_sandbox_app logs in to bn_sandbox_dev", c.execute("SELECT current_user").fetchone()[0] == "bn_sandbox_app")
    # 2. RLS without claims
    n = c.execute("SELECT (SELECT count(*) FROM approvals) + (SELECT count(*) FROM audit_log)"
                  " + (SELECT count(*) FROM tenants)").fetchone()[0]
    check("app role without tenant claim sees 0 tenant rows (forced RLS)", n == 0, f"rows={n}")
for other in ("bn_proto_test", "postgres", compose.get("POSTGRES_DB", "brain_nexus_dev")):
    try:
        with app_connect(other):
            check(f"bn_sandbox_app denied on {other}", False, "connected")
    except psycopg.OperationalError as e:
        msg = str(e).splitlines()[0][:90]
        if other == "bn_proto_test" and "does not exist" in str(e) and not legacy_test_db_exists():
            # Legacy desktop-only DB. Absent on a fresh cluster, so there is nothing to deny: N/A, not PASS.
            check(f"bn_sandbox_app denied on {other}", None, "N/A: database absent on this cluster (verified via pg_database)")
        else:
            check(f"bn_sandbox_app denied on {other}", "permission denied" in str(e), msg)
with psycopg.connect(host="127.0.0.1", port=port, user=compose["POSTGRES_USER"], password=compose["POSTGRES_PASSWORD"],
                     dbname="postgres") as c:
    attrs = c.execute("SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolcanlogin FROM pg_roles"
                      " WHERE rolname LIKE 'bn\\_%' ORDER BY 1").fetchall()
    for r in attrs:
        check(f"role {r[0]} has no superuser/bypassrls/createdb/createrole", not any(r[1:5]),
              f"login={r[5]}")
    acl = c.execute("SELECT datacl::text FROM pg_database WHERE datname='bn_sandbox_dev'").fetchone()[0]
    grantees = sorted({e.split("=")[0] for e in acl.strip("{}").split(",") if e})
    check("only admin + bn_sandbox_app may connect to bn_sandbox_dev",
          set(grantees) == {compose["POSTGRES_USER"], "bn_sandbox_app"}, f"grantees={grantees}")
    marker = c.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname='bn_sandbox_dev'").fetchone()[0]
    check("bn_sandbox_dev carries the bn:persistent marker", (marker or "").startswith("bn:persistent"))

# 3. secret leakage
secrets = {f"sandbox:{k}": v for k, v in sandbox.items() if k != "BN_SANDBOX_AUDIT_KEY_ID"}
secrets |= {f"compose:{k}": v for k, v in compose.items()
            if any(s in k for s in ("PASSWORD", "SECRET", "TOKEN")) and len(v) >= 12}
tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True,
                         env={"PATH": __import__("os").environ["PATH"]}).stdout.decode().split("\0")
scan: list[Path] = [ROOT / t for t in tracked if t]
for rel in (".run", "apps/frontend/.next", "apps/frontend/.next-test", "apps/frontend/test-results",
            "apps/frontend/playwright-report"):
    d = ROOT / rel
    if d.is_dir():
        scan += [p for p in d.rglob("*") if p.is_file() and "cache" not in p.parts]
hits: dict[str, list[str]] = {}
needles = {name: v.encode() for name, v in secrets.items()}
for p in scan:
    try:
        data = p.read_bytes()
    except OSError:
        continue
    for name, v in needles.items():
        if v in data:
            hits.setdefault(name, []).append(str(p.relative_to(ROOT)))
check(f"no secret value in {len(scan)} tracked/log/build/report files", not hits,
      json.dumps({k: v[:3] for k, v in hits.items()}) if hits else f"{len(needles)} values checked")

width = max(len(n) for n, _, _ in results)
for name, ok, detail in results:
    print(f"[{'N/A' if ok is None else 'PASS' if ok else 'FAIL'}] {name:<{width}}  {detail}")
failed = [n for n, ok, _ in results if ok is False]
na = [n for n, ok, _ in results if ok is None]
applicable = len(results) - len(na)
print(f"overall={'PASS' if not failed else 'FAIL'} ({applicable - len(failed)}/{applicable} applicable"
      f"{f', {len(na)} N/A' if na else ''})")
sys.exit(1 if failed else 0)
