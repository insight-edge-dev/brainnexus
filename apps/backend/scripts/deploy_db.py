"""Deployed database operations (staging / production). NON-DESTRUCTIVE only. PREPARED; production is on HOLD.

  python scripts/deploy_db.py status      # current revision vs head (read-only)
  python scripts/deploy_db.py provision   # create missing roles / database / extension / grants (keeps existing)
  python scripts/deploy_db.py migrate --backup-dir DIR
                                          # alembic upgrade head (forward-only; never drops data). REFUSED unless
                                          # DIR is a verified pre-migration backup (SHA256SUMS + one pg_dump -Fc,
                                          # younger than BN_PREMIGRATE_BACKUP_MAX_AGE_MINUTES, default 180)
  python scripts/deploy_db.py audit-verify  # every tenant's HMAC audit chain (read-only; exit 2 if invalid)
  python scripts/deploy_db.py post-restore --confirm-restored
                                          # after a restore: hold every publication, account and order that may have gone
                                          # out since the backup, revoke sessions, re-apply tombstones from the local and
                                          # (Mission 39) the off-host ledger; exit 2 if any ledger is invalid or an
                                          # off-host tombstone is still missing

Refuses BN_ENV=development|test (use ./dev.sh sandbox ... and the test harness). Needs the migration-only admin
credentials (POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB) in its own environment; the API never gets them.
Backup-before-migrate is ENFORCED (B9-6); BN_PREMIGRATE_BACKUP_DIR may stand in for --backup-dir. Migrations are
forward-only (an unknown/newer database revision is refused) and run with lock_timeout (BN_MIGRATION_LOCK_TIMEOUT,
default 5s in staging/production). Prints names, revisions and checksums only.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.config.environment import DEPLOYED  # noqa: E402
from brain_nexus.config.settings import load_settings  # noqa: E402
from brain_nexus.core import after_restore, audit  # noqa: E402
from brain_nexus.infra import bootstrap, deploy_safety  # noqa: E402
from brain_nexus.infra.db import Database  # noqa: E402
from brain_nexus.memory import revocation, revocation_offhost  # noqa: E402


def _script():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    return ScriptDirectory.from_config(cfg)


def head_revision() -> str:
    heads = _script().get_heads()
    if len(heads) != 1:
        raise SystemExit(f"refusing: migrations have {len(heads)} heads")
    return heads[0]


def ancestors_of_head() -> set[str]:
    return {r.revision for r in _script().walk_revisions("base", "heads")}


def _arg(argv: list[str], flag: str) -> str | None:
    return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else None


def audit_verify(s) -> dict:
    keys = {s.audit_key_id: s.audit_hmac_key} if s.audit_hmac_key else {}
    if not keys:
        raise SystemExit("audit-verify needs BN_PROTO_AUDIT_HMAC_KEY / BN_PROTO_AUDIT_KEY_ID (app secrets file)")
    chains: dict[str, list[dict]] = {}
    with bootstrap._admin_conn(s, s.db.name) as conn, conn.cursor() as cur:
        cur.execute("SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log"
                    " ORDER BY tenant_id, chain_index")
        for t, i, e, p, h, k in cur.fetchall():
            chains.setdefault(t, []).append({"tenant_id": t, "chain_index": i, "event": e, "prev_hash": p,
                                             "record_hash": h, "key_id": k})
    out = {}
    for t, rows in chains.items():
        ok, reason = audit.verify_chain_keys(rows, keys)
        out[t] = {"rows": len(rows), "valid": ok, "reason": reason}
    return out


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    s = load_settings()
    if s.env not in DEPLOYED:
        raise SystemExit(f"deploy_db.py is for staging/production only (BN_ENV={s.env}); "
                         "development uses ./dev.sh sandbox, tests use the disposable harness")
    if cmd == "status":
        cur = bootstrap.current_revision(s) if bootstrap.database_exists(s) else None
        print(json.dumps({"environment": s.env, "database": s.db.name, "current": cur, "head": head_revision(),
                          "up_to_date": cur == head_revision()}))
        return 0
    if cmd == "provision":
        created = bootstrap.init_database(s, s.app_role_password)
        print(json.dumps({"environment": s.env, "database": s.db.name, "created": created}))
        return 0
    if cmd == "migrate":
        head = head_revision()
        before = bootstrap.current_revision(s)
        try:
            deploy_safety.forward_only(before, head, ancestors_of_head())
        except RuntimeError as e:
            raise SystemExit(str(e)) from None
        if before == head:
            print(json.dumps({"environment": s.env, "database": s.db.name, "current": before, "migrated": False}))
            return 0
        backup_dir = _arg(argv, "--backup-dir") or os.environ.get("BN_PREMIGRATE_BACKUP_DIR")
        if not backup_dir:
            raise SystemExit("BACKUP_REQUIRED: migrate needs --backup-dir DIR (or BN_PREMIGRATE_BACKUP_DIR) holding a "
                             "verified pre-migration pg_dump; see docs/operations/DEPLOYMENT.md")
        max_age = float(os.environ.get("BN_PREMIGRATE_BACKUP_MAX_AGE_MINUTES")
                        or deploy_safety.DEFAULT_PREMIGRATE_MAX_AGE_MINUTES)
        try:
            b = deploy_safety.verify_backup_dir(backup_dir, max_age_minutes=max_age)
        except deploy_safety.BackupRefused as e:
            raise SystemExit(f"refusing to migrate: {e}") from None
        bootstrap.migrate(s)
        print(json.dumps({"environment": s.env, "database": s.db.name, "from": before,
                          "current": bootstrap.current_revision(s), "migrated": True,
                          "backup": {"dump": b.dump.name, "sha256": b.dump_sha256, "age_minutes": b.age_minutes}}))
        return 0
    if cmd == "audit-verify":
        chains = audit_verify(s)
        print(json.dumps({"environment": s.env, "database": s.db.name, "audit_chains": chains}))
        return 0 if all(c["valid"] for c in chains.values()) else 2
    if cmd == "post-restore":
        # FM-7: run once after restoring a backup into this database, before traffic is routed to it.
        if "--confirm-restored" not in argv:
            raise SystemExit("post-restore revokes every active session (all users sign in again); "
                             "re-run with --confirm-restored after a restore")
        # One transaction: the restored sessions end and everything that may have gone out since the backup is held (Mission 45, T081).
        try:
            with bootstrap._admin_conn(s, s.db.name) as conn, conn.transaction(), conn.cursor() as cur:
                revoked = deploy_safety.revoke_restored_sessions(cur)
                held = after_restore.hold(cur, again="--again" in argv)
        except after_restore.NotReady as e:
            raise SystemExit(f"{e}. Do not route traffic to this copy.") from None
        # M38 lane I (QA501-Q07-03): re-apply revocation tombstones the restored copy lacks, from the ledger kept
        # outside the backup set; an invalid ledger fails closed (exit 2: do not route traffic).
        tomb: dict = {"status": "NOT_CONFIGURED"}
        ledger = revocation.TombstoneLedger.from_settings(s)
        rc = 0
        if ledger is not None:
            db = Database(s.app_dsn())
            try:
                tomb = {"status": "RECONCILED", **revocation.reconcile_after_restore(db, s, ledger).as_dict()}
            except revocation.LedgerError as e:
                tomb, rc = {"status": "LEDGER_INVALID", "reason": str(e)}, 2
            finally:
                db.dispose()
        # Mission 39 lane I (QA501-Q07-03): the OFF-HOST ledger copy (survives a host loss). Verified strictly,
        # cross-checked against the local ledger, re-applied, then EVERY off-host tombstone must be present in the
        # restored database (per client/brand under forced RLS); anything else exits 2 (do not route traffic).
        offhost: dict = {"status": "NOT_CONFIGURED"}
        try:
            off = revocation_offhost.OffHostLedger.from_env(s.audit_hmac_key, s.audit_key_id)
        except revocation.LedgerError as e:
            off, offhost, rc = None, {"status": "OFFHOST_INVALID", "reason": str(e)}, 2
        if off is not None and rc == 0:
            db = Database(s.app_dsn())
            try:
                local_n = len(ledger.records()) if ledger is not None else 0
                rep = off.verify(min_seq=int(os.environ.get("BN_TOMBSTONE_OFFHOST_MIN_RECORDS") or 0))
                if ledger is not None:
                    loc = ledger.records()
                    if any(a["mac"] != b["mac"] for a, b in zip(loc, rep["records"])):
                        raise revocation.LedgerError("local and off-host ledgers diverge")
                recon = revocation.reconcile_after_restore(db, s, off).as_dict()
                missing = revocation_offhost.missing_after_reconcile(db, rep["entries"])
                offhost = {"status": "VERIFIED" if not missing else "TOMBSTONES_MISSING", "records": rep["total"],
                           "segments": rep["segments"], "local_records": local_n,
                           # export lag (or truncation): the local ledger's extra records were re-applied above
                           "behind_local": max(0, local_n - rep["total"]), "missing": missing, **recon}
                rc = 2 if missing else rc
            except revocation.LedgerError as e:
                offhost, rc = {"status": "OFFHOST_INVALID", "reason": str(e)}, 2
            finally:
                db.dispose()
        print(json.dumps({"environment": s.env, "database": s.db.name, "sessions_revoked": sum(revoked.values()),
                          "tenants": sorted(revoked), "held": held, "tombstones": tomb, "tombstones_offhost": offhost}))
        return rc
    raise SystemExit("usage: deploy_db.py status|provision|migrate --backup-dir DIR|audit-verify|"
                     "post-restore --confirm-restored [--again]")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
