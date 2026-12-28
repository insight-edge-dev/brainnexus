"""Persistent sandbox database tool (PROTOTYPE, local dev only). Normally called by ./dev.sh.

  sandbox_db.py init               create missing roles/DB (never drops), migrate to head, idempotent seed
  sandbox_db.py migrate            alembic upgrade head (idempotent)
  sandbox_db.py harden             revoke default CONNECT-for-PUBLIC on shared DBs (also part of init)
  sandbox_db.py require            exit 3 unless the sandbox DB exists and is at the head revision
  sandbox_db.py status [--json]    revision, per-table counts + content digests, audit chain verification
  sandbox_db.py guard-check        prove destructive test setup is refused on this cluster (exit 0 = refused)
  sandbox_db.py reset --confirm bn_sandbox_dev     DESTRUCTIVE; ./dev.sh sandbox reset asks first and backs up
  sandbox_db.py set-aside          rename the sandbox DB (keeps every row) so that a backup can be put back; prints the new name
  sandbox_db.py hold-restored [--again]   after a backup was put back: hold what may have gone out since, end every sign-in
  sandbox_db.py put-back NAME      undo: the DB of that name is the sandbox DB again; the one in its place is kept as well
  sandbox_db.py rotate-audit-key --tenant T --expect-head H --attestation FILE
                                   one-off: pin rows signed by a retired audit key (see core/audit.py)
  sandbox_db.py import-state --export FILE --tenant T
                                   one-off: build the sandbox state file from an API export

Secrets come from the environment (./dev.sh loads .local/sandbox.env) and the git-ignored compose
.env. BN_ENV must be dev: this tool only ever addresses the persistent sandbox target.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # seed_sandbox

import psycopg  # noqa: E402

from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.core import audit  # noqa: E402
from brain_nexus.infra import bootstrap  # noqa: E402

DIGEST_SQL = """
SELECT c.relname, (xpath('/row/n/text()', x))[1]::text::int, (xpath('/row/d/text()', x))[1]::text
FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace,
LATERAL query_to_xml(format(
  'SELECT count(*) AS n, coalesce(md5(string_agg(r::text, %L ORDER BY r::text COLLATE "C")), %L) AS d FROM %I.%I r',
  '|', 'empty', ns.nspname, c.relname), false, true, '') AS x
WHERE ns.nspname = 'public' AND c.relkind = 'r'
ORDER BY 1
"""


def _settings():
    s = load_settings()
    if s.env != "development" or not s.db.persistent:
        raise SystemExit("sandbox_db.py only addresses the persistent sandbox (BN_ENV=dev)")
    return s


def _conn(s, db=None):
    return psycopg.connect(host=s.pg_host, port=s.pg_port, user=s.pg_admin_user, password=s.pg_admin_password,
                           dbname=db or s.db.name, autocommit=True)


def _head_revision() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def _chains(s) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    with _conn(s) as c, c.cursor() as cur:
        cur.execute("SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log"
                    " ORDER BY tenant_id, chain_index")
        for t, i, e, p, h, k in cur.fetchall():
            out.setdefault(t, []).append({"tenant_id": t, "chain_index": i, "event": e, "prev_hash": p,
                                          "record_hash": h, "key_id": k})
    return out


def cmd_init(_a) -> int:
    s = _settings()
    created = bootstrap.init_database(s, os.environ.get("BN_PROTO_APP_PASSWORD"))
    bootstrap.migrate(s)
    import seed_sandbox  # same directory

    seed_sandbox.main()
    print(json.dumps({"database": s.db.name, "created": created, "revision": bootstrap.current_revision(s)}))
    return 0


def cmd_create(_a) -> int:
    """Roles + empty database only (no migrations, no seed): the target for a data restore."""
    s = _settings()
    if bootstrap.database_exists(s):
        raise SystemExit(f"{s.db.name} already exists; refusing (restore targets must be new)")
    created = bootstrap.init_database(s, os.environ.get("BN_PROTO_APP_PASSWORD"))
    print(json.dumps({"database": s.db.name, "created": created}))
    return 0


def _rename(s, old: str, new: str) -> None:
    """Refused by PostgreSQL itself while anybody is connected to ``old``; nothing is ever disconnected or dropped here."""
    from psycopg import sql

    with _conn(s, s.pg_admin_db or "postgres") as c, c.cursor() as cur:
        cur.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(old), sql.Identifier(new)))


def _kept_name(s) -> str:
    from datetime import datetime, timezone

    return f"{s.db.name}_kept_{datetime.now(timezone.utc):%Y%m%dt%H%M%S}"


def cmd_set_aside(_a) -> int:
    s = _settings()
    name = _kept_name(s)
    _rename(s, s.db.name, name)
    print(name)
    return 0


def _hold(s, *, again: bool) -> None:
    """The same as ``deploy_db.py post-restore`` for this local database, in one transaction (Mission 45, T081)."""
    from brain_nexus.core import after_restore
    from brain_nexus.infra import deploy_safety

    with _conn(s) as c, c.cursor() as cur:
        cur.execute("SELECT to_regclass('restore_holds') IS NULL")
        if cur.fetchone()[0]:  # an older backup: the migration would mark the copy as new, so both belong into one command
            print(f"this backup is older than the code; it is migrated first (revision {bootstrap.current_revision(s)})")
            bootstrap.migrate(s)
        try:
            with c.transaction():
                ended = deploy_safety.revoke_restored_sessions(cur)
                held = after_restore.hold(cur, again=again)
        except after_restore.NotReady as e:
            raise SystemExit(f"{e}. Do not start anything on this database.") from None
    print(json.dumps({"database": s.db.name, "sessions_ended": sum(ended.values()), "held": held}))


def cmd_hold_restored(a) -> int:
    _hold(_settings(), again=a.again)
    return 0


def _was_restored(s) -> bool:
    """A backup was put back into this database and people may have worked with it since."""
    with _conn(s) as c, c.cursor() as cur:
        cur.execute("SELECT to_regclass('restore_marks') IS NOT NULL")
        if not cur.fetchone()[0]:
            return False
        cur.execute("SELECT EXISTS (SELECT 1 FROM restore_marks WHERE kind = 'restored')")
        return cur.fetchone()[0]


def cmd_put_back(a) -> int:
    s = _settings()
    if not a.name.startswith(f"{s.db.name}_kept_"):
        raise SystemExit("only a database that set-aside named can be put back")
    with _conn(s, s.pg_admin_db or "postgres") as c, c.cursor() as cur:  # first: nothing moves for a name nobody has
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (a.name,))
        if cur.fetchone() is None:
            raise SystemExit(f"there is no database {a.name}; nothing changed")
    worked = False
    if bootstrap.database_exists(s):
        worked = _was_restored(s)
        other = _kept_name(s)
        _rename(s, s.db.name, other)
        print(f"the database in its place is kept as {other}")
    _rename(s, a.name, s.db.name)
    print(f"{s.db.name} is {a.name} again")
    if worked:  # now this one is the older of the two
        _hold(s, again=True)
    return 0


def cmd_harden(_a) -> int:
    s = _settings()
    print(json.dumps({"revoked_public_connect_on": bootstrap.harden_cluster(s)}))
    return 0


def cmd_migrate(_a) -> int:
    s = _settings()
    if not bootstrap.database_exists(s):
        raise SystemExit(f"{s.db.name} does not exist: run ./dev.sh sandbox init")
    bootstrap.migrate(s)
    print(f"{s.db.name} at revision {bootstrap.current_revision(s)}")
    return 0


def cmd_require(_a) -> int:
    s = _settings()
    if not bootstrap.database_exists(s):
        print(f"{s.db.name} does not exist: run ./dev.sh sandbox init", file=sys.stderr)
        return 3
    rev, head = bootstrap.current_revision(s), _head_revision()
    if rev != head:
        print(f"{s.db.name} is at {rev}, head is {head}: run ./dev.sh sandbox migrate", file=sys.stderr)
        return 3
    return 0


def cmd_status(a) -> int:
    s = _settings()
    with _conn(s) as c, c.cursor() as cur:
        cur.execute("SET TIME ZONE 'UTC'; SET DateStyle = 'ISO, MDY'; SET IntervalStyle = 'postgres'")  # as in the restored copy
        cur.execute(DIGEST_SQL)
        tables = {name: {"rows": n, "digest": d} for name, n, d in cur.fetchall()}
        cur.execute("SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname=%s", (s.db.name,))
        marker = cur.fetchone()[0]
    keys = {s.audit_key_id: s.audit_hmac_key} if s.audit_hmac_key else {}
    chains = {}
    for tenant, rows in _chains(s).items():
        ok, reason = audit.verify_chain_keys(rows, keys)
        chains[tenant] = {"rows": len(rows), "valid": ok, "reason": reason, "head": rows[-1]["record_hash"]}
    state_file = s.sandbox_state_file
    state = None
    if state_file and Path(state_file).is_file():
        d = json.loads(Path(state_file).read_text(encoding="utf-8"))
        state = {k: len(d[k]) for k in ("requests", "assets", "receipts", "workflows", "idempotency")}
    out = {"database": s.db.name, "marker": marker, "revision": bootstrap.current_revision(s),
           "head": _head_revision(), "tables": tables, "audit_chains": chains, "state_file": state}
    if a.json:
        print(json.dumps(out, indent=2, sort_keys=True))
    else:
        print(f"database {out['database']}  revision {out['revision']} (head {out['head']})  marker: {marker}")
        for name, t in tables.items():
            print(f"  {name:<20} {t['rows']:>6}  {t['digest']}")
        for tenant, ch in chains.items():
            print(f"  audit {tenant}: {ch['rows']} rows, valid={ch['valid']} ({ch['reason']})")
        print(f"  state file: {state}")
    return 0 if all(ch["valid"] for ch in chains.values()) else 2


def cmd_guard_check(_a) -> int:
    """Simulate the test suite's destructive setup against THIS cluster; it must be refused."""
    from dataclasses import replace

    from brain_nexus.config.settings import TEST_DB

    s = replace(_settings(), env="test", db=TEST_DB)
    results = {}
    for label, env in (("without BN_TEST_PG_DISPOSABLE", None), ("with BN_TEST_PG_DISPOSABLE=1", "1")):
        old = os.environ.pop("BN_TEST_PG_DISPOSABLE", None)
        if env:
            os.environ["BN_TEST_PG_DISPOSABLE"] = env
        try:
            bootstrap.assert_disposable_cluster(s)
            results[label] = "ALLOWED"
        except bootstrap.DestructiveOperationRefused as e:
            results[label] = f"REFUSED: {e}"
        finally:
            os.environ.pop("BN_TEST_PG_DISPOSABLE", None)
            if old is not None:
                os.environ["BN_TEST_PG_DISPOSABLE"] = old
    try:
        bootstrap.reset_database(_settings(), "wrong-name")
        results["reset without confirmation"] = "ALLOWED"
    except bootstrap.DestructiveOperationRefused as e:
        results["reset without confirmation"] = f"REFUSED: {e}"
    print(json.dumps(results, indent=2))
    return 0 if all(v.startswith("REFUSED") for v in results.values()) else 1


def cmd_reset(a) -> int:
    s = _settings()
    bootstrap.reset_database(s, a.confirm)
    bootstrap.migrate(s)
    import seed_sandbox

    seed_sandbox.main()
    print(f"{s.db.name} reset, migrated and seeded")
    return 0


def cmd_rotate(a) -> int:
    s = _settings()
    if not s.audit_hmac_key:
        raise SystemExit("BN_PROTO_AUDIT_HMAC_KEY not set")
    attestation = json.loads(Path(a.attestation).read_text(encoding="utf-8"))
    rows = _chains(s).get(a.tenant, [])
    if not rows:
        raise SystemExit(f"no audit rows for tenant {a.tenant}")
    if rows[-1]["record_hash"] != a.expect_head:
        raise SystemExit(f"chain head {rows[-1]['record_hash']} != expected {a.expect_head}; refusing")
    retired = [r for r in rows if r["key_id"] != s.audit_key_id]
    if retired != rows:
        raise SystemExit("chain already contains rows under the current key; rotation is only for a retired tail")
    detail = audit.rotation_detail(rows, attestation)
    env = audit.audit_envelope(
        tenant_id=a.tenant, brand_id=None, property_id=None, actor_id="sandbox-migration",
        event_type=audit.ROTATION_EVENT, task_id="audit-key-rotation", correlation_id=str(uuid.uuid4()),
        idempotency_key=f"audit-key-rotation:{detail['retired_key_id']}:{detail['retired_through_index']}",
        payload_ref="audit:key-rotation",
    )
    from sqlalchemy import create_engine

    eng = create_engine(s.admin_dsn(s.db.name))
    with eng.begin() as conn:
        idx = audit.append(conn, s.audit_hmac_key, s.audit_key_id, env, detail)
    eng.dispose()
    ok, reason = audit.verify_chain_keys(_chains(s)[a.tenant], {s.audit_key_id: s.audit_hmac_key})
    print(json.dumps({"rotation_record_index": idx, "valid": ok, "reason": reason}))
    return 0 if ok else 2


def cmd_import_state(a) -> int:
    s = _settings()
    target = s.sandbox_state_file
    if not target:
        raise SystemExit("BN_SANDBOX_STATE_FILE not set")
    if Path(target).exists():
        raise SystemExit(f"{target} exists; refusing to overwrite")
    ex = json.loads(Path(a.export).read_text(encoding="utf-8"))
    from datetime import datetime

    def ms(ts: str) -> datetime:  # receipts keep created_at as a datetime (format_utc on output)
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))

    requests = {r["request_id"]: {**r, "tenant_id": a.tenant} for r in ex["content_requests"]}
    by_asset = {aid: r for r in ex["content_requests"] for aid in r.get("assets") or []}
    assets = {}
    for aid, m in ex["assets"].items():
        r = by_asset[aid]
        assets[aid] = {"asset_id": aid, "sha256": m["sha256"], "bytes": m["bytes"], "mime": m["mime"],
                       "tenant_id": a.tenant, "brand_id": r["brand_id"], "property_id": r["property_id"],
                       "storage_key": m["storage_key"], "synthetic": True, "content": m["content"]}
    wf_brand = {r["workflow_id"]: r["brand_id"] for r in ex["content_requests"]}
    workflows = [{**w, "tenant_id": a.tenant, "brand_id": wf_brand.get(w["id"], ex["context"]["scopes"][0]["brand_id"])}
                 for w in ex["workflows"]]
    receipts = {}
    for rc in ex["receipts"]:
        receipts[rc["receipt_id"]] = {**rc, "created_at": ms(rc["created_at"]), "_tenant_id": a.tenant,
                                      "_property_id": None}
    from brain_nexus.sandbox.service import SandboxState

    st = SandboxState(target)
    st.requests, st.assets, st.receipts, st.workflows = requests, assets, receipts, workflows
    st.save()
    print(json.dumps({"state_file": target, "requests": len(requests), "assets": len(assets),
                      "receipts": len(receipts), "workflows": len(workflows), "idempotency": 0}))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(fn=cmd_init)
    sub.add_parser("create").set_defaults(fn=cmd_create)
    sub.add_parser("set-aside").set_defaults(fn=cmd_set_aside)
    hr = sub.add_parser("hold-restored")
    hr.add_argument("--again", action="store_true")
    hr.set_defaults(fn=cmd_hold_restored)
    pb = sub.add_parser("put-back")
    pb.add_argument("name")
    pb.set_defaults(fn=cmd_put_back)
    sub.add_parser("harden").set_defaults(fn=cmd_harden)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    sub.add_parser("require").set_defaults(fn=cmd_require)
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    st.set_defaults(fn=cmd_status)
    sub.add_parser("guard-check").set_defaults(fn=cmd_guard_check)
    r = sub.add_parser("reset")
    r.add_argument("--confirm", required=True)
    r.set_defaults(fn=cmd_reset)
    ro = sub.add_parser("rotate-audit-key")
    ro.add_argument("--tenant", required=True)
    ro.add_argument("--expect-head", required=True)
    ro.add_argument("--attestation", required=True)
    ro.set_defaults(fn=cmd_rotate)
    im = sub.add_parser("import-state")
    im.add_argument("--export", required=True)
    im.add_argument("--tenant", required=True)
    im.set_defaults(fn=cmd_import_state)
    a = p.parse_args()
    sys.stdout.reconfigure(errors="backslashreplace")  # a name the console cannot show must not end the command
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
