"""B9-6 restore drill against the disposable test database: pg_dump it (inside its own throwaway container), then
``scripts/restore_verify.py`` restores into ANOTHER new throwaway container and compares row counts, digests,
revision, FORCE RLS and the HMAC audit chain. Never addresses a persistent database."""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.config.settings import TEST_DB_NAME
from brain_nexus.core import audit

BACKEND = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI required for the restore drill")


def _load():
    spec = importlib.util.spec_from_file_location("bn_restore_verify_b96_db", BACKEND / "scripts" / "restore_verify.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _harness_container(settings) -> str:
    out = subprocess.run(["docker", "ps", "--filter", f"publish={settings.pg_port}", "--format", "{{.Names}}"],
                         capture_output=True, text=True, check=True).stdout.split()
    # Local runs: ./dev.sh test backend names its throwaway container bn-ci-pg-*. GitHub Actions: the job's own
    # Postgres service container (auto-named, destroyed with the runner) under BN_TEST_PG_DISPOSABLE=1.
    ci_service = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("BN_TEST_PG_DISPOSABLE") == "1"
    assert len(out) == 1 and (out[0].startswith("bn-ci-pg-") or ci_service), \
        f"expected the throwaway test container, got {out}"
    return out[0]


def _status(admin_engine, rv, keys: dict | None = None) -> dict:
    with admin_engine.connect() as c:
        tables = {r[0]: {"rows": r[1], "digest": r[2]} for r in c.execute(text(rv.DIGEST_SQL)).all()}
        revision = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        rows = [dict(r._mapping) for r in c.execute(text(
            "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log"
            " ORDER BY tenant_id, chain_index")).all()]
    chains: dict[str, list] = {}
    for r in rows:
        chains.setdefault(r["tenant_id"], []).append(r)
    return {"revision": revision, "tables": tables,
            "audit_chains": {t: {"rows": len(rs), "head": rs[-1]["record_hash"],
                                 "valid": audit.verify_chain_keys(rs, keys or {})[0]} for t, rs in chains.items()}}


@pytest.fixture
def dump_dir(admin_engine, settings, tmp_path):
    key, key_id = settings.audit_hmac_key, settings.audit_key_id  # the suite's ephemeral key (conftest)
    tenant = f"tenant-b96-{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'B96 restore drill')"), {"t": tenant})
        for i in range(3):
            env = audit.audit_envelope(tenant_id=tenant, brand_id=None, property_id=None, actor_id="b96-drill",
                                       event_type="b96.restore_drill",
                                       task_id=f"b96-{i}", correlation_id=str(uuid.uuid4()),
                                       idempotency_key=f"b96-{tenant}-{i}", payload_ref="b96:drill")
            audit.append(c, key, key_id, env, {"i": i, "note": "₹ 500 – हिन्दी"})
        c.execute(text("INSERT INTO provider_requests (tenant_id, provider_id, operation, idempotency_key, correlation_id, state, synthetic)"
                       " VALUES (:t, 'example', 'image', :t, :t, 'SUCCEEDED', false)"), {"t": tenant})  # its file is on no database
    name = _harness_container(settings)
    d = tmp_path / "backup"
    d.mkdir()
    dump = d / f"{TEST_DB_NAME}.dump"
    with dump.open("wb") as f:
        subprocess.run(["docker", "exec", name, "pg_dump", "-U", settings.pg_admin_user, "-d", TEST_DB_NAME, "-Fc"],
                       stdout=f, check=True)
    (d / "SHA256SUMS").write_text(f"{hashlib.sha256(dump.read_bytes()).hexdigest()}  ./{dump.name}\n",
                                  encoding="utf-8")
    return d, tenant




def test_restore_drill_matches_source_and_proves_audit_hmac(admin_engine, settings, dump_dir, tmp_path, monkeypatch,
                                                            capsys):
    d, tenant = dump_dir
    rv = _load()
    keys = {settings.audit_key_id: settings.audit_hmac_key}
    status = _status(admin_engine, rv, keys)
    expect = tmp_path / "status.json"
    expect.write_text(json.dumps(status, default=str), encoding="utf-8")
    monkeypatch.setenv("BN_PROTO_AUDIT_HMAC_KEY", settings.audit_hmac_key.hex())
    monkeypatch.setenv("BN_PROTO_AUDIT_KEY_ID", settings.audit_key_id)
    rc = rv.main(["--backup", str(d), "--expect-status", str(expect), "--json"])
    report = json.loads(capsys.readouterr().out)
    # Other tests in the same session may leave chains signed by their own throwaway keys (or deliberately
    # tampered): the restored copy must judge every chain exactly as the source does, and nothing else may differ.
    src_invalid = {t for t, ch in status["audit_chains"].items() if not ch["valid"]}
    assert {t: c["valid"] for t, c in report["audit_chains"].items()} == \
        {t: c["valid"] for t, c in status["audit_chains"].items()}
    assert all(any(p.startswith(f"audit chain {t}:") for t in src_invalid) for p in report["problems"]), \
        report["problems"]
    assert rc == (2 if src_invalid else 0) and report["tables_without_force_rls"] == []
    assert report["audit_chains"][tenant]["valid"] and report["audit_chains"][tenant]["mode"] == "hmac"
    assert report["audit_chains"][tenant] == {**report["audit_chains"][tenant], "rows": 3, "valid": True,
                                              "mode": "hmac"}
    assert report["tables"]["tenants"]["rows"] >= 3
    assert len(report["not_in_backup"]) == 1 and "paid_media.tar.gz" in report["not_in_backup"][0]  # said, and no reason to refuse it
    # the throwaway container is gone
    assert report["container"] not in subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                                                     capture_output=True, text=True).stdout


def test_restore_drill_detects_divergence_and_wrong_key(admin_engine, settings, dump_dir, tmp_path, monkeypatch, capsys):
    d, tenant = dump_dir
    rv = _load()
    status = _status(admin_engine, rv)
    status["tables"]["tenants"]["rows"] += 1  # the backup does not hold what the source reported
    expect = tmp_path / "status.json"
    expect.write_text(json.dumps(status, default=str), encoding="utf-8")
    (d / "paid_media.tar.gz").write_bytes(b"x")
    with (d / "SHA256SUMS").open("a", encoding="utf-8") as f:
        f.write(f"{hashlib.sha256(b'x').hexdigest()}  ./paid_media.tar.gz\n")
    monkeypatch.setenv("BN_PROTO_AUDIT_HMAC_KEY", "22" * 32)
    monkeypatch.setenv("BN_PROTO_AUDIT_KEY_ID", settings.audit_key_id)
    rc = rv.main(["--backup", str(d), "--expect-status", str(expect), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert rc == 2 and not report["verified"] and report["not_in_backup"] == []
    assert any(p.startswith("table tenants") for p in report["problems"])
    assert any(p.startswith(f"audit chain {tenant}: hmac mismatch") for p in report["problems"])
