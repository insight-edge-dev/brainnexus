"""Restore drill: restore a verified backup into a THROWAWAY PostgreSQL container and check it (B9-6).

  python scripts/restore_verify.py --backup DIR [--expect-status FILE] [--image IMAGE] [--json]
  python scripts/restore_verify.py --latest [...]       # DIR = <repo>/.local/backups/<LATEST> (dev backups)

What it does, in order (nothing else is touched: no host port is published, no existing database is addressed):
 1. verifies the backup directory (SHA256SUMS, exactly one pg_dump -Fc archive) - deploy_safety.verify_backup_dir;
 2. starts a new container ``bn-restore-verify-<random>`` (pinned pgvector image, random password, removed at exit);
 3. creates the roles the dump references as NOLOGIN/NOSUPERUSER/NOBYPASSRLS, then ``pg_restore --exit-on-error``
    into a fresh database ``bn_restore_verify``;
 4. reports per-table row counts + content digests (same SQL as ``sandbox_db.py status``), the alembic revision,
    tables without FORCE RLS, and every tenant audit chain: linkage always; HMAC only when the operator's
    environment provides BN_PROTO_AUDIT_HMAC_KEY (+ BN_PROTO_AUDIT_KEY_ID); the key is never printed;
 5. with ``expected_status.json`` in the backup (written in the same snapshot as the dump), or ``--expect-status FILE`` (``sandbox_db.py status --json`` captured when the backup was taken), compares
    revision, per-table rows and digests, and audit chain heads; any difference fails;
 6. with ``--tombstone-ledger FILE`` (M38 lane I, QA501-Q07-03): verifies the out-of-database tombstone ledger's HMAC
    chain (needs BN_PROTO_AUDIT_HMAC_KEY + BN_PROTO_AUDIT_KEY_ID; an invalid or unverifiable ledger fails) and lists
    the ledger tombstones the restored copy lacks (``tombstones_to_reapply``: expected when the backup predates a
    revocation; ``deploy_db.py post-restore`` re-applies them before traffic, so they are reported, not failed);
 7. with ``--tombstone-offhost`` (Mission 39 lane I): the same for the OFF-HOST ledger copy (BN_TOMBSTONE_OFFHOST_*),
    strictly verified (segments, signed heads, no truncation below the local ledger's record count).
 9. with ``--record`` (Mission 45, T24; only with ``--latest``): writes the result, good or bad, and the time it took to
    ``<backups>/restore_checks/<UTC>.json``, which the application shows and warns about.
 10. with ``--encrypted FILE --identity KEYFILE`` (Mission 45): opens an encrypted copy (infra/backup_away.py) into a folder that is
    removed at the end, then does all of the above with it, and with ``--record`` notes the result beside the records of the copies.
 8. ``--counts-only``: for the Temporal databases, steps 1 to 3 and the row counts of step 4 only.
Exit 0 = restore verified; 2 = restored but a check failed; 1/other = refused or restore failed.
A W27 restore receipt is a human record made from this output; this tool does not write one.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.infra import deploy_safety  # noqa: E402

PG_IMAGE = "pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"
RESTORE_DB = "bn_restore_verify"
SUPERUSER = "bn_restore_admin"
STATUS_FILE = "expected_status.json"  # infra/deploy/backup/consistent_dump.sh
PAID_ARCHIVE = "paid_media.tar.gz"  # ./dev.sh sandbox backup
# Same digest SQL as scripts/sandbox_db.py (kept textually identical; test_b96_restore_verify asserts it).
DIGEST_SQL = """
SELECT c.relname, (xpath('/row/n/text()', x))[1]::text::int, (xpath('/row/d/text()', x))[1]::text
FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace,
LATERAL query_to_xml(format(
  'SELECT count(*) AS n, coalesce(md5(string_agg(r::text, %L ORDER BY r::text COLLATE "C")), %L) AS d FROM %I.%I r',
  '|', 'empty', ns.nspname, c.relname), false, true, '') AS x
WHERE ns.nspname = 'public' AND c.relkind = 'r'
ORDER BY 1
"""
RLS_EXEMPT = {"alembic_version", "kill_switches", "restore_marks"}  # mirrors test_b96_rls_catalog.RLS_EXEMPT
_ROLE_RE = re.compile(r'(?:OWNER TO|GRANT [^;]*? TO|REVOKE [^;]*? FROM|CREATE POLICY [^;]*? TO|SET ROLE)\s+"?([a-z_][a-z0-9_]*)"?')
_RESERVED_ROLES = {"public", "current_user", "session_user", "current_role", SUPERUSER}


def _docker(*args: str, stdin=None, check=True, text=True) -> subprocess.CompletedProcess:
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    r = subprocess.run(["docker", *args], stdin=stdin, capture_output=True, env=env)
    if text:
        # The database speaks UTF-8. The computer's own encoding (cp1252 on Windows) would make a sound audit chain look
        # changed, so data is read strictly as UTF-8. A message may be in any encoding: it never stops the check.
        r.stdout, r.stderr = r.stdout.decode("utf-8", "strict" if check and r.returncode == 0 else "replace"), \
            r.stderr.decode("utf-8", "replace")
    if check:
        r.check_returncode()
    return r


def _psql(name: str, sql: str, db: str = RESTORE_DB) -> str:
    r = _docker("exec", "-i", "-e", "PGCLIENTENCODING=UTF8", "-e", "PGTZ=UTC", name, "psql", "-v",
                "ON_ERROR_STOP=1", "-X", "-q", "-At", "-U", SUPERUSER, "-d", db, "-c", sql)
    return r.stdout


def referenced_roles(schema_sql: str) -> list[str]:
    return sorted({m.group(1) for m in _ROLE_RE.finditer(schema_sql)} - _RESERVED_ROLES)


def compare(report: dict, expected: dict) -> list[str]:
    diffs = []
    if expected.get("revision") != report["revision"]:
        diffs.append(f"revision {report['revision']!r} != expected {expected.get('revision')!r}")
    exp_tables = expected.get("tables", {})
    for t in sorted(set(exp_tables) | set(report["tables"])):
        a, e = report["tables"].get(t), exp_tables.get(t)
        if a != e:
            diffs.append(f"table {t}: restored {a} != expected {e}")
    for t, ch in expected.get("audit_chains", {}).items():
        got = report["audit_chains"].get(t)
        if not got or got.get("head") != ch.get("head") or got.get("rows") != ch.get("rows"):
            diffs.append(f"audit chain {t}: restored head/rows differ from expected")
    return diffs


def restore_and_check(backup: deploy_safety.VerifiedBackup, image: str, *, counts_only: bool = False) -> dict:
    name = f"bn-restore-verify-{secrets.token_hex(4)}"
    with tempfile.TemporaryDirectory() as td:
        envf = Path(td) / "pg.env"
        envf.write_text(f"POSTGRES_USER={SUPERUSER}\nPOSTGRES_PASSWORD={secrets.token_urlsafe(24)}\n"
                        f"POSTGRES_DB={SUPERUSER}\n", encoding="utf-8")
        _docker("run", "-d", "--rm", "--name", name, "--network", "none", "--env-file", str(envf), image)
    try:
        # The image runs a temporary socket-only server for initdb, then restarts: wait for the final server.
        for _ in range(120):
            logs = _docker("logs", name, check=False)
            if ("init process complete" in (logs.stdout + logs.stderr)
                    and _docker("exec", name, "pg_isready", "-h", "127.0.0.1", "-U", SUPERUSER,
                                check=False).returncode == 0):
                break
            time.sleep(1)
        else:
            raise RuntimeError("throwaway Postgres did not become ready")
        with backup.dump.open("rb") as f:
            schema = _docker("exec", "-i", name, "pg_restore", "--schema-only", "-f", "-", stdin=f, text=False)
        roles = referenced_roles(schema.stdout.decode("utf-8", "replace"))
        for r in roles:
            _psql(name, f'CREATE ROLE "{r}" NOLOGIN NOSUPERUSER NOBYPASSRLS', db=SUPERUSER)
        _psql(name, f"CREATE DATABASE {RESTORE_DB}", db=SUPERUSER)
        with backup.dump.open("rb") as f:
            r = _docker("exec", "-i", name, "pg_restore", "--exit-on-error", "-U", SUPERUSER, "-d", RESTORE_DB,
                        stdin=f, check=False, text=False)
        if r.returncode != 0:
            raise RuntimeError("pg_restore failed: " + r.stderr.decode("utf-8", "replace")[-800:])
        tables = {}
        for line in _psql(name, DIGEST_SQL).splitlines():
            t, n, d = line.split("|")
            tables[t] = {"rows": int(n), "digest": d}
        if counts_only:  # not the application's database (Temporal): no revision, row security or audit trail in it
            return {"container": name, "removed": True, "counts_only": True, "roles_created": roles, "tables": tables,
                    "revision": None, "tables_without_force_rls": [], "audit_chains": {}, "tombstone_ids": []}
        revision = _psql(name, "SELECT version_num FROM alembic_version").strip() or None
        no_force = [ln for ln in _psql(name, "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid ="
                                       " c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p') AND NOT"
                                       " (c.relrowsecurity AND c.relforcerowsecurity) ORDER BY 1").splitlines()
                    if ln and ln not in RLS_EXEMPT]
        raw = _psql(name, "SELECT coalesce(json_agg(json_build_object('tenant_id', tenant_id, 'chain_index',"
                          " chain_index, 'event', event, 'prev_hash', prev_hash, 'record_hash', record_hash,"
                          " 'key_id', key_id) ORDER BY tenant_id, chain_index), '[]'::json) FROM audit_log")
        rows = json.loads(raw.strip() or "[]")
        tomb_ids: list[str] = []
        if _psql(name, "SELECT to_regclass('public.revocation_tombstones') IS NOT NULL").strip() == "t":
            tomb_ids = json.loads(_psql(name, "SELECT coalesce(json_agg(tombstone_id::text), '[]'::json)"
                                              " FROM revocation_tombstones").strip() or "[]")
        paid = 0
        if _psql(name, "SELECT to_regclass('public.provider_requests') IS NOT NULL").strip() == "t":
            paid = int(_psql(name, "SELECT count(*) FROM provider_requests WHERE NOT synthetic AND state IN ('SUCCEEDED', 'RECONCILED') AND"
                                   " operation IN ('image', 'speech', 'video', 'video_agent')").strip() or 0)
    finally:
        _docker("rm", "-f", "-v", name, check=False)  # -v: also drop the anonymous PGDATA volume
    chains: dict[str, list[dict]] = {}
    for r in rows:
        chains.setdefault(r["tenant_id"], []).append(r)
    key_hex, key_id = os.environ.get("BN_PROTO_AUDIT_HMAC_KEY"), os.environ.get("BN_PROTO_AUDIT_KEY_ID")
    keys = {key_id: bytes.fromhex(key_hex)} if key_hex and key_id else {}
    audit_out = {}
    for t, rs in chains.items():
        if keys:
            from brain_nexus.core import audit  # needs the application's packages; everything else here does not

            ok, reason = audit.verify_chain_keys(rs, keys)
            mode = "hmac"
        else:
            ok, reason = deploy_safety.verify_linkage(rs)
            mode = "linkage-only"
        audit_out[t] = {"rows": len(rs), "valid": ok, "mode": mode, "reason": reason, "head": rs[-1]["record_hash"]}
    return {"container": name, "removed": True, "roles_created": roles, "revision": revision, "tables": tables,
            "tables_without_force_rls": no_force, "audit_chains": audit_out, "tombstone_ids": tomb_ids, "paid_orders": paid}


def tombstone_check(ledger_path: str, present_ids: list[str], env: dict | None = None) -> tuple[dict, list[str]]:
    """(report section, problems) for ``--tombstone-ledger``. Pure apart from reading the ledger file."""
    from brain_nexus.memory import revocation

    e = os.environ if env is None else env
    key_hex, key_id = e.get("BN_PROTO_AUDIT_HMAC_KEY"), e.get("BN_PROTO_AUDIT_KEY_ID")
    if not key_hex or not key_id:
        return {"verified": False}, ["tombstone ledger: HMAC key unavailable (cannot verify the ledger)"]
    try:
        entries = revocation.TombstoneLedger(Path(ledger_path), bytes.fromhex(key_hex), key_id).entries()
    except (revocation.LedgerError, ValueError) as ex:
        return {"verified": False}, [f"tombstone ledger: {ex}"]
    gaps = revocation.ledger_gaps(entries, present_ids)
    return {"verified": True, "entries": len(entries), "present_in_restore": len(present_ids),
            "tombstones_to_reapply": gaps}, []


def offhost_check(present_ids: list[str], env: dict | None = None, *, min_seq: int = 0) -> tuple[dict, list[str]]:
    """(report section, problems) for ``--tombstone-offhost`` (Mission 39 lane I): verifies the off-host ledger copy
    configured by BN_TOMBSTONE_OFFHOST_* (strict: every record under a signed head) and lists the tombstones the
    restored copy lacks. An unconfigured, unreachable, tampered or truncated copy is a problem (fail closed)."""
    from brain_nexus.memory import revocation, revocation_offhost

    e = dict(os.environ if env is None else env)
    key_hex, key_id = e.get("BN_PROTO_AUDIT_HMAC_KEY"), e.get("BN_PROTO_AUDIT_KEY_ID")
    if not key_hex or not key_id:
        return {"verified": False}, ["off-host tombstone ledger: HMAC key unavailable (cannot verify)"]
    try:
        off = revocation_offhost.OffHostLedger.from_env(bytes.fromhex(key_hex), key_id, e)
        if off is None:
            return {"verified": False}, ["off-host tombstone ledger: not configured (BN_TOMBSTONE_OFFHOST_BACKEND)"]
        rep = off.verify(min_seq=min_seq)
    except (revocation.LedgerError, ValueError) as ex:
        return {"verified": False}, [f"off-host tombstone ledger: {ex}"]
    gaps = revocation.ledger_gaps(rep["entries"], present_ids)
    return {"verified": True, "records": rep["total"], "segments": rep["segments"], "heads": rep["heads"],
            "present_in_restore": len(present_ids), "tombstones_to_reapply": gaps}, []


def write_record(root: Path, backup: str, started: float, *, verified: bool, problems: list[str],
                 compared: dict | None = None, missing: list[str] | None = None) -> Path:
    """What this check found, for ``core.guardian.backups``. Written whole or not at all."""
    d = root / "restore_checks"
    d.mkdir(exist_ok=True)
    out = d / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps({"backup": backup, "verified": verified, "seconds": round(time.monotonic() - started, 1),
                               "problems": problems, "compared": compared, "not_in_backup": missing or []}, indent=2), encoding="utf-8")
    tmp.replace(out)
    return out


def encrypted_check(a: argparse.Namespace, argv: list[str]) -> int:
    """The same check for an encrypted copy. What was opened lies in a private folder and is removed, whatever happens."""
    from brain_nexus.infra import backup_away as away

    copy = Path(a.encrypted).resolve()
    rec = away.Records(os.environ.get(away.DIR_ENV) or Path(__file__).resolve().parents[3] / ".local" / "backups")
    try:
        known = next((c for c in rec.copies() if f"{c['name']}.tar.age" == copy.name), None) if a.record else None
        if known is not None and (not copy.is_file() or away.sha256(copy) != known["sha256"]):
            raise away.Refused("COPY_CHANGED", "This file is not the copy that the records of this computer name. It was not opened.")
        if a.record and known is None:  # the records can be lost together with the computer
            print("The records of this computer do not know this copy: it is checked, and the result is not kept.", file=sys.stderr)
        with tempfile.TemporaryDirectory(prefix="bn-opened-") as t:
            opened = away.unpack(copy, Path(a.identity), Path(t))
            left_out = {"--record", "--encrypted", "--identity", a.encrypted, a.identity}
            rest = [x for x in argv if x not in left_out and not x.startswith(("--encrypted=", "--identity="))]
            code = main(["--backup", str(opened), *rest])
        if known is not None:
            rec.add("returned", name=known["name"], ok=code == 0)
        return code
    except away.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")  # a name the console cannot show must not end the check
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--backup", help="backup directory (SHA256SUMS + one *.dump)")
    src.add_argument("--latest", action="store_true", help="the newest verified dev backup (.local/backups/LATEST)")
    src.add_argument("--encrypted", help="an encrypted copy, <time>.tar.age (needs --identity)")
    ap.add_argument("--identity", help="file with the private key of the copy; its owner brings it for this one command")
    ap.add_argument("--counts-only", action="store_true",
                    help="a database that is not the application's (Temporal): checksum, restore and row counts only")
    ap.add_argument("--expect-status", help="JSON from `sandbox_db.py status --json` taken with the backup")
    ap.add_argument("--tombstone-ledger", help="out-of-database tombstone ledger (BN_TOMBSTONE_LEDGER_PATH)")
    ap.add_argument("--tombstone-offhost", action="store_true",
                    help="also verify the off-host ledger copy (BN_TOMBSTONE_OFFHOST_*; Mission 39)")
    ap.add_argument("--image", default=PG_IMAGE)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--record", action="store_true", help="keep the result beside the dev backups (only with --latest)")
    a = ap.parse_args(argv)
    if a.record and (not (a.latest or a.encrypted) or a.counts_only):
        ap.error("--record needs --latest or --encrypted, and a full check")
    if bool(a.encrypted) != bool(a.identity):
        ap.error("--encrypted and --identity belong together")
    if a.encrypted:
        return encrypted_check(a, argv if argv is not None else sys.argv[1:])
    started, root = time.monotonic(), None
    if a.latest:
        root = Path(__file__).resolve().parents[3] / ".local" / "backups"
        directory = root / (root / "LATEST").read_text(encoding="utf-8").strip()
    else:
        directory = Path(a.backup)
    try:
        backup = deploy_safety.verify_backup_dir(directory)
    except deploy_safety.BackupRefused as e:
        print(f"refused: {e}", file=sys.stderr)
        if a.record:
            write_record(root, directory.name, started, verified=False, problems=[f"The backup is not complete: {e}"])
        return 1
    try:
        restored = restore_and_check(backup, a.image, counts_only=a.counts_only)
    except Exception as e:  # noqa: BLE001 - kept as a failed check, then raised as before
        if a.record:
            write_record(root, directory.name, started, verified=False, problems=[f"The restore stopped: {type(e).__name__}"])
        raise
    report = {"backup": {"dump": backup.dump.name, "sha256": backup.dump_sha256, "files": backup.files}, **restored}
    problems = [] if report["tables"] else ["the restored database has no tables"]
    if report["tables_without_force_rls"]:
        problems.append(f"tables without FORCE RLS after restore: {report['tables_without_force_rls']}")
    problems += [f"audit chain {t}: {c['reason']}" for t, c in report["audit_chains"].items() if not c["valid"]]
    kept = directory / STATUS_FILE
    expected = Path(a.expect_status) if a.expect_status else kept if STATUS_FILE in backup.listed else None
    compared = None
    if expected is not None:
        want = json.loads(expected.read_bytes())
        problems += compare(report, want)
        compared = {"tables": len(want.get("tables", {})), "rows": sum(t["rows"] for t in want.get("tables", {}).values())}
    report["compared"] = compared
    paid = report.pop("paid_orders", 0)  # an older backup stays usable; what it does not hold is said
    report["not_in_backup"] = [f"the files that suppliers were paid for ({paid} orders): {PAID_ARCHIVE}"] if paid and PAID_ARCHIVE not in backup.listed else []
    present = report.pop("tombstone_ids", [])
    if a.tombstone_ledger:
        report["tombstone_ledger"], tprob = tombstone_check(a.tombstone_ledger, present)
        problems += tprob
    if a.tombstone_offhost:
        report["tombstone_offhost"], oprob = offhost_check(
            present, min_seq=int(os.environ.get("BN_TOMBSTONE_OFFHOST_MIN_RECORDS") or 0))
        problems += oprob
        local_n = (report.get("tombstone_ledger") or {}).get("entries")
        if local_n is not None and report["tombstone_offhost"].get("verified"):
            report["tombstone_offhost"]["behind_local"] = max(0, local_n - report["tombstone_offhost"]["records"])
    report["problems"] = problems
    report["verified"] = not problems
    if a.record:
        write_record(root, directory.name, started, verified=not problems, problems=problems, compared=compared, missing=report["not_in_backup"])
    if a.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"restored {backup.dump.name} into throwaway {report['container']} (removed); revision "
              f"{report['revision']}; {len(report['tables'])} tables, "
              f"{sum(t['rows'] for t in report['tables'].values())} rows")
        for t, c in report["audit_chains"].items():
            print(f"  audit {t}: {c['rows']} rows, valid={c['valid']} ({c['mode']}: {c['reason']})")
        for m in report["not_in_backup"]:
            print(f"  NOT IN THIS BACKUP: {m}")
        print("  not compared: the backup holds no count of its rows" if compared is None else
              f"  compared with the database at the moment of the backup: {compared['tables']} tables, {compared['rows']} rows")
        print("VERIFIED" if not problems else "FAILED:\n  " + "\n  ".join(problems))
    return 0 if not problems else 2


if __name__ == "__main__":
    sys.exit(main())
