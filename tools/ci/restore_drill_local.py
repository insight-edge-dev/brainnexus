"""Local end-to-end restore drill on THROWAWAY containers only (Mission 38 lane H, sandbox, pre-T00). SYNTHETIC.

  apps/backend/.venv/Scripts/python.exe tools/ci/restore_drill_local.py [--port 55563] [--json OUT]

Mirrors infra/deploy/backup/restore_drill.example.sh without the off-host parts (rclone, age: no remote or key
custody exists, D-6) and without any persistent database:
  1. starts a new pinned pgvector container ``bn-drill-src-<random>`` on 127.0.0.1:<port> (random admin password);
  2. BN_ENV=test + BN_TEST_PG_DISPOSABLE=1: creates the disposable test database, migrates it to head and writes
     synthetic tenants + HMAC audit chains with an ephemeral key (bootstrap.assert_disposable_cluster guards it);
  3. captures the source status (revision, per-table rows + digests, audit chain heads), ``pg_dump -Fc`` inside
     that container, writes SHA256SUMS (backup.example.sh layout);
  4. runs ``apps/backend/scripts/restore_verify.py --backup DIR --expect-status FILE --json`` (restores into ANOTHER
     new ``--network none`` container and compares everything; HMAC checked with the ephemeral key);
  5. tampers with a copy of the backup and proves it is refused (checksum mismatch);
  6. removes the source container and the work directory; prints timings. Exit 0 only if every step passed.
Mission 39 lane I (QA501-Q07-03), off-host tombstone ledger: before the backup, synthetic presenter-consent
tombstones are written (2 per tenant) to the DB, the local HMAC ledger and an off-host copy (directory backend in
the work dir: the same code path as the S3 backend minus the transport); ONE more tombstone is written AFTER the
backup (so the backup lacks it). Step 4 then also runs ``--tombstone-ledger`` + ``--tombstone-offhost`` (expects
exactly that one tombstone to re-apply). Step 7: the dump is restored IN PLACE into the source container (simulated
host loss: the local ledger file is deleted, the off-host copy is restored with ``restore_local``), the post-restore
reconcile is applied from the off-host copy (as ``deploy_db.py post-restore`` does), and every off-host tombstone
must be present under forced RLS. A tampered off-host segment must then be refused.
Never addresses bn_sandbox_dev or the brain-nexus-dev stack. The output is synthetic engineering evidence, never a W27
restore receipt (that is a named human's record from a real drill).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "apps" / "backend"
PG_IMAGE = "pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f"


def _docker(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], env=dict(os.environ, MSYS_NO_PATHCONV="1"), **kw)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=55563)
    ap.add_argument("--json", default=None, help="write the report here")
    a = ap.parse_args(argv)
    if shutil.which("docker") is None:
        print("restore drill: docker CLI required", file=sys.stderr)
        return 2
    t0 = time.monotonic()
    timings: dict[str, float] = {}
    name = f"bn-drill-src-{secrets.token_hex(4)}"
    work = Path(tempfile.mkdtemp(prefix="bn-drill-"))
    admin_pw, app_pw = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    audit_key, key_id = secrets.token_bytes(32), f"drill-{uuid.uuid4().hex[:8]}"
    env_file = work / "compose.env"
    env_file.write_text(f"POSTGRES_USER=bn_drill_admin\nPOSTGRES_PASSWORD={admin_pw}\nPOSTGRES_DB=bn_drill_admin\n"
                        f"POSTGRES_PORT={a.port}\n", encoding="utf-8")
    report: dict = {"synthetic": True, "kind": "local restore drill (throwaway containers)", "source_container": name}
    try:
        _docker("run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{a.port}:5432", "--env-file", str(env_file),
                PG_IMAGE, check=True, capture_output=True)
        for _ in range(90):
            if _docker("exec", name, "pg_isready", "-U", "bn_drill_admin", capture_output=True).returncode == 0:
                break
            time.sleep(1)
        time.sleep(2)  # the entrypoint restarts the server once after initdb
        timings["source_ready_s"] = round(time.monotonic() - t0, 1)

        os.environ.update({"BN_ENV": "test", "BN_TEST_PG_DISPOSABLE": "1", "BN_CONFIG_FILES": "0",
                           "BN_COMPOSE_ENV_FILE": str(env_file), "BN_PROTO_APP_PASSWORD": app_pw,
                           "BN_PROTO_AUDIT_HMAC_KEY": audit_key.hex(), "BN_PROTO_AUDIT_KEY_ID": key_id})
        sys.path.insert(0, str(BACKEND / "src"))
        from sqlalchemy import create_engine, text

        from brain_nexus.config.settings import TEST_DB_NAME, load_settings
        from brain_nexus.core import audit
        from brain_nexus.infra import bootstrap
        from brain_nexus.infra.db import Database
        from brain_nexus.memory import revocation, revocation_offhost

        s = load_settings()
        assert s.env == "test" and s.db.name == TEST_DB_NAME and s.pg_port == a.port
        for _ in range(20):
            try:
                bootstrap.recreate_database(s, app_pw)
                break
            except Exception:  # noqa: BLE001 - server still restarting after initdb
                time.sleep(1)
        else:
            bootstrap.recreate_database(s, app_pw)
        bootstrap.migrate(s)
        timings["migrated_s"] = round(time.monotonic() - t0, 1)

        spec = __import__("importlib.util").util.spec_from_file_location("rv", BACKEND / "scripts" / "restore_verify.py")
        rv = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(rv)
        admin = create_engine(s.admin_dsn(TEST_DB_NAME))
        tenants = [f"tenant-drill-{i}-{uuid.uuid4().hex[:6]}" for i in range(2)]
        with admin.begin() as c:
            for t in tenants:
                c.execute(text("INSERT INTO tenants VALUES (:t, 'synthetic restore drill')"), {"t": t})
                for i in range(5):
                    env = audit.audit_envelope(tenant_id=t, brand_id=None, property_id=None, actor_id="m38h-drill",
                                               event_type="m38h.restore_drill", task_id=f"drill-{i}",
                                               correlation_id=str(uuid.uuid4()), idempotency_key=f"drill-{t}-{i}",
                                               payload_ref="drill:synthetic")
                    audit.append(c, audit_key, key_id, env, {"i": i, "synthetic": True})
            # Mission 39 lane I: synthetic tombstones (admin connection; brand ids are free text)
            entries = [revocation.record(c, tenant_id=t, brand_id="brand-drill", kind="presenter_consent",
                                         subject_id=f"avatar-drill-{i}", content_sha256=None,
                                         source_event="m39i.restore_drill", reason="synthetic drill",
                                         actor_id="m39i-drill") for t in tenants for i in range(2)]
        ledger = revocation.TombstoneLedger(work / "ledger" / "tombstones.jsonl", audit_key, key_id)
        ledger.append(entries)
        offdir = work / "offhost"
        off = revocation_offhost.OffHostLedger(revocation_offhost.DirectoryStore(offdir), audit_key, key_id)
        export_before = off.export(ledger)
        with admin.connect() as c:
            tables = {r[0]: {"rows": r[1], "digest": r[2]} for r in c.execute(text(rv.DIGEST_SQL)).all()}
            revision = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            rows = [dict(r._mapping) for r in c.execute(text(
                "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log"
                " ORDER BY tenant_id, chain_index")).all()]
        admin.dispose()
        chains: dict[str, list] = {}
        for r in rows:
            chains.setdefault(r["tenant_id"], []).append(r)
        status = {"revision": revision, "tables": tables, "audit_chains": {
            t: {"rows": len(rs), "head": rs[-1]["record_hash"],
                "valid": audit.verify_chain_keys(rs, {key_id: audit_key})[0]} for t, rs in chains.items()}}
        (work / "status.json").write_text(json.dumps(status, default=str), encoding="utf-8")

        backup = work / "backup"
        backup.mkdir()
        dump = backup / f"{TEST_DB_NAME}.dump"
        t_dump = time.monotonic()
        with dump.open("wb") as f:
            _docker("exec", name, "pg_dump", "-U", "bn_drill_admin", "-d", TEST_DB_NAME, "-Fc", stdout=f, check=True)
        digest = hashlib.sha256(dump.read_bytes()).hexdigest()
        (backup / "SHA256SUMS").write_text(f"{digest}  ./{dump.name}\n", encoding="utf-8")
        timings["dump_s"] = round(time.monotonic() - t_dump, 1)
        # Mission 39 lane I: one tombstone AFTER the backup (the restored copy lacks it; the ledgers carry it).
        admin = create_engine(s.admin_dsn(TEST_DB_NAME))
        with admin.begin() as c:
            late = revocation.record(c, tenant_id=tenants[0], brand_id="brand-drill", kind="presenter_consent",
                                     subject_id="avatar-drill-late", content_sha256=None,
                                     source_event="m39i.restore_drill", reason="synthetic drill (post-backup)",
                                     actor_id="m39i-drill")
        admin.dispose()
        ledger.append([late])
        export_after = off.export(ledger)
        os.environ.update({"BN_TOMBSTONE_OFFHOST_BACKEND": "dir", "BN_TOMBSTONE_OFFHOST_DIR": str(offdir)})

        t_restore = time.monotonic()
        r = subprocess.run([sys.executable, "-I", str(BACKEND / "scripts" / "restore_verify.py"), "--backup",
                            str(backup), "--expect-status", str(work / "status.json"), "--json",
                            "--tombstone-ledger", str(ledger.path), "--tombstone-offhost"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=900)
        timings["restore_verify_s"] = round(time.monotonic() - t_restore, 1)
        verify = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"raw": r.stdout[-2000:]}

        tampered = work / "tampered"
        shutil.copytree(backup, tampered)
        with (tampered / dump.name).open("ab") as f:
            f.write(b"\x00")
        t = subprocess.run([sys.executable, "-I", str(BACKEND / "scripts" / "restore_verify.py"), "--backup",
                            str(tampered), "--json"], capture_output=True, encoding="utf-8", errors="replace", timeout=300)
        # Mission 39 lane I, step 7: in-place restore + reconcile from the OFF-HOST copy after a simulated host loss.
        t_inplace = time.monotonic()
        with dump.open("rb") as f:
            ip = _docker("exec", "-i", name, "pg_restore", "-U", "bn_drill_admin", "-d", "bn_drill_admin",
                         "--clean", "--create", "--exit-on-error", stdin=f, capture_output=True)
        ledger.path.unlink()  # host loss: the local ledger is gone with the host
        local_path = work / "ledger-restored" / "tombstones.jsonl"
        restored_records = off.restore_local(local_path)
        db = Database(s.app_dsn())
        try:
            with db.scoped(tenants[0], "brand-drill") as conn:
                late_before = conn.execute(text("SELECT count(*) FROM revocation_tombstones WHERE tombstone_id ="
                                                " CAST(:i AS uuid)"), {"i": late["tombstone_id"]}).scalar_one()
            off_rep = off.verify()
            recon = revocation.reconcile_after_restore(db, s, off).as_dict()
            missing = revocation_offhost.missing_after_reconcile(db, off_rep["entries"])
            again = revocation.reconcile_after_restore(db, s, off).as_dict()  # idempotent
            local_ok = revocation.TombstoneLedger(local_path, audit_key, key_id).records() == off.records()
        finally:
            db.dispose()
        seg = sorted(offdir.rglob("*.jsonl"))[0]
        seg.chmod(0o644)
        seg.write_text(seg.read_text(encoding="utf-8").replace("avatar-drill-0", "avatar-drill-X", 1), encoding="utf-8")
        try:
            off.verify()
            tamper_refused, tamper_reason = False, ""
        except revocation.LedgerError as ex:
            tamper_refused, tamper_reason = True, str(ex)[:200]
        timings["inplace_restore_reconcile_s"] = round(time.monotonic() - t_inplace, 1)
        report["tombstones_offhost"] = {
            "tombstones_before_backup": len(entries), "tombstones_after_backup": 1,
            "export_before_backup": {k: export_before.get(k) for k in ("exported", "total", "segment")
                                     if k in export_before},
            "export_after_backup": {k: export_after.get(k) for k in ("exported", "total", "segment")
                                    if k in export_after},
            "restore_verify_section": verify.get("tombstone_offhost"),
            "restore_verify_local_section": verify.get("tombstone_ledger"),
            "inplace_pg_restore_exit": ip.returncode,
            "late_tombstone_present_after_restore": bool(late_before),
            "offhost_records": off_rep["total"], "local_restored_from_offhost": restored_records,
            "local_copy_matches_offhost": local_ok, "reconcile": recon,
            "reconcile_again_tombstones_reapplied": again.get("tombstones_reapplied"),
            "missing_after_reconcile": missing, "tampered_segment_refused": tamper_refused,
            "tampered_reason": tamper_reason,
        }
        to = report["tombstones_offhost"]
        rv_off = verify.get("tombstone_offhost") or {}
        to["ok"] = bool(ip.returncode == 0 and not late_before and recon.get("tombstones_reapplied") == 1
                        and not missing and again.get("tombstones_reapplied") == 0 and local_ok and tamper_refused
                        and rv_off.get("verified") and len(rv_off.get("tombstones_to_reapply") or []) == 1)
        report.update({
            "revision": revision, "dump_bytes": dump.stat().st_size, "dump_sha256": digest,
            "tables_compared": len(tables), "audit_chains_source": len(chains),
            "restore_verify_exit": r.returncode, "verified": bool(verify.get("verified")) and r.returncode == 0,
            "restore_problems": verify.get("problems"), "tables_without_force_rls": verify.get("tables_without_force_rls"),
            "audit_chain_modes": {k: v.get("mode") for k, v in (verify.get("audit_chains") or {}).items()},
            "restore_container_removed": verify.get("container") not in _docker(
                "ps", "-a", "--format", "{{.Names}}", capture_output=True, encoding="utf-8", errors="replace").stdout,
            "tampered_backup_exit": t.returncode, "tampered_refused": t.returncode not in (0,),
            "tampered_reason": (t.stdout + t.stderr).strip().splitlines()[-1][:200] if (t.stdout + t.stderr).strip() else "",
        })
    finally:
        _docker("rm", "-f", "-v", name, capture_output=True)  # -v: also drop the anonymous PGDATA volume
        shutil.rmtree(work, ignore_errors=True)
    timings["total_s"] = round(time.monotonic() - t0, 1)
    report["timings"] = timings
    report["source_container_removed"] = name not in _docker("ps", "-a", "--format", "{{.Names}}",
                                                             capture_output=True, encoding="utf-8", errors="replace").stdout
    out = json.dumps(report, indent=2, default=str)
    print(out)
    if a.json:
        Path(a.json).write_text(out + "\n", encoding="utf-8")
    ok = (report.get("verified") and report.get("tampered_refused") and report.get("source_container_removed")
          and (report.get("tombstones_offhost") or {}).get("ok"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
