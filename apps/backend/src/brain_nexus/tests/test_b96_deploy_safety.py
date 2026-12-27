"""B9-6 (DB-free): backup verification, forward-only/lock-timeout guards, restore-drill helpers, supply-chain pins,
deploy template, and the container-layout import defect (REPO_ROOT IndexError in the image)."""

import ast
import hashlib
import importlib.util
import json
import os
import re
import runpy
import shutil
import time
from pathlib import Path

import pytest
import yaml

from brain_nexus.core import audit
from brain_nexus.infra import deploy_safety as ds

BACKEND = Path(__file__).resolve().parents[3]
REPO = BACKEND.parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, BACKEND / "scripts" / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _backup(tmp_path: Path, body: bytes = b"PGDMP\x01\x0e fake archive", extra: dict | None = None) -> Path:
    d = tmp_path / "20261220T000000Z"
    d.mkdir()
    (d / "bn.dump").write_bytes(body)
    for k, v in (extra or {}).items():
        (d / k).write_bytes(v)
    lines = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  ./{f.name}" for f in sorted(d.iterdir())]
    (d / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return d


def test_verified_backup_accepted_and_reports_checksum(tmp_path):
    d = _backup(tmp_path, extra={"sandbox_state.json": b"{}"})
    b = ds.verify_backup_dir(d, max_age_minutes=180)
    assert b.dump.name == "bn.dump" and b.files == 2
    assert b.dump_sha256 == hashlib.sha256((d / "bn.dump").read_bytes()).hexdigest()


@pytest.mark.parametrize("mutate, code", [
    (lambda d: (d / "SHA256SUMS").unlink(), "BACKUP_MISSING"),
    (lambda d: (d / "bn.dump").write_bytes(b"PGDMP tampered"), "BACKUP_CHECKSUM_MISMATCH"),
    (lambda d: (d / "bn.dump").unlink(), "BACKUP_FILE_MISSING"),
    (lambda d: (d / "SHA256SUMS").write_text("garbage\n", encoding="utf-8"), "BACKUP_CHECKSUM_FORMAT"),
    (lambda d: (d / "SHA256SUMS").write_text("", encoding="utf-8"), "BACKUP_CHECKSUM_FORMAT"),
    (lambda d: (d / "SHA256SUMS").write_text("0" * 64 + "  ../etc/passwd\n", encoding="utf-8"),
     "BACKUP_CHECKSUM_FORMAT"),
])
def test_backup_refusals(tmp_path, mutate, code):
    d = _backup(tmp_path)
    mutate(d)
    with pytest.raises(ds.BackupRefused, match=code):
        ds.verify_backup_dir(d)


def test_backup_must_be_custom_format_and_recent(tmp_path):
    with pytest.raises(ds.BackupRefused, match="BACKUP_NOT_CUSTOM_FORMAT"):
        ds.verify_backup_dir(_backup(tmp_path, body=b"-- plain SQL dump"))
    d = tmp_path / "x"
    d.mkdir()
    good = _backup(d)
    old = time.time() - 5 * 3600
    os.utime(good / "bn.dump", (old, old))
    with pytest.raises(ds.BackupRefused, match="BACKUP_STALE"):
        ds.verify_backup_dir(good, max_age_minutes=180)
    assert ds.verify_backup_dir(good).age_minutes >= 299  # restore drills accept old backups


def test_linkage_only_verification_detects_gaps_and_edits():
    key = b"k" * 32
    rows, prev = [], audit.GENESIS
    for i in range(1, 4):
        ev = {"envelope": {"event_type": "x"}, "detail": {"i": i}}
        h = audit.record_hash(key, tenant_id="t", chain_index=i, prev_hash=prev, event=ev, key_id="k1")
        rows.append({"tenant_id": "t", "chain_index": i, "event": ev, "prev_hash": prev, "record_hash": h,
                     "key_id": "k1"})
        prev = h
    ok, reason = ds.verify_linkage(rows)
    assert ok and "HMAC not checked" in reason
    assert audit.verify_chain_keys(rows, {"k1": key}) == (True, "ok")
    assert ds.verify_linkage([rows[0], rows[2]]) == (False, "gap at 2")
    tampered = [dict(r) for r in rows]
    tampered[1]["record_hash"] = "f" * 64
    assert ds.verify_linkage(tampered) == (False, "prev_hash mismatch at 3")


def test_forward_only_and_lock_timeout():
    ds.forward_only(None, "0018", {"0001", "0018"})
    ds.forward_only("0001", "0018", {"0001", "0018"})
    with pytest.raises(RuntimeError, match="MIGRATION_NOT_FORWARD"):
        ds.forward_only("0019_future", "0018", {"0001", "0018"})
    assert ds.lock_timeout(None, deployed=True) == "5s"
    assert ds.lock_timeout(None, deployed=False) is None
    assert ds.lock_timeout("750ms", deployed=False) == "750ms"
    for bad in ("5", "0s", "5s; DROP TABLE x", "1 hour"):
        with pytest.raises(RuntimeError):
            ds.lock_timeout(bad, deployed=True)


def test_restore_verify_helpers_and_digest_sql_matches_sandbox_status():
    rv = _load("bn_restore_verify_b96", "restore_verify.py")
    sandbox_src = (BACKEND / "scripts" / "sandbox_db.py").read_text(encoding="utf-8")
    assert f'DIGEST_SQL = """{rv.DIGEST_SQL}"""' in sandbox_src
    schema = ('ALTER TABLE public.tasks OWNER TO bn_proto_owner;\nGRANT SELECT,INSERT ON TABLE public.tasks TO '
              'bn_proto_app;\nCREATE POLICY p ON public.auth_sessions FOR SELECT TO bn_proto_owner USING (true);\n'
              'REVOKE ALL ON SCHEMA public FROM PUBLIC;\nGRANT USAGE ON SCHEMA public TO "bn_x";')
    assert rv.referenced_roles(schema) == ["bn_proto_app", "bn_proto_owner", "bn_x"]
    rep = {"revision": "0018", "tables": {"a": {"rows": 1, "digest": "d"}},
           "audit_chains": {"t": {"rows": 2, "head": "h"}}}
    assert rv.compare(rep, rep) == []
    diffs = rv.compare(rep, {"revision": "0017", "tables": {"a": {"rows": 2, "digest": "e"}},
                             "audit_chains": {"t": {"rows": 2, "head": "other"}}})
    assert len(diffs) == 3


def test_what_the_database_says_is_utf8_on_every_computer(monkeypatch):
    """Mission 45: cp1252 (Windows) has no letter for some bytes of Hindi and read others wrongly."""
    import subprocess

    rv = _load("bn_restore_verify_m45", "restore_verify.py")
    said = {"rc": 0, "out": "₹ 500 – हिन्दी, Müller".encode(), "err": "Dämon nicht erreichbar".encode("cp1252")}
    calls = []

    def run(args, **kw):
        assert not {"text", "encoding", "universal_newlines", "errors"} & set(kw)  # never the computer's own encoding
        calls.append(args)
        return subprocess.CompletedProcess(args, said["rc"], said["out"], said["err"])

    monkeypatch.setattr(rv.subprocess, "run", run)
    r = rv._docker("exec", "x")
    assert r.stdout == "₹ 500 – हिन्दी, Müller" and r.stderr.startswith("D")
    assert rv._docker("exec", "x", text=False).stdout == said["out"]
    assert rv._psql("x", "SELECT 1") == r.stdout and "PGCLIENTENCODING=UTF8" in calls[-1]
    said["out"] = b"half a letter: \xe0\xa4"
    with pytest.raises(UnicodeDecodeError):  # data that is not UTF-8 is an error, never a changed text
        rv._docker("exec", "x")
    assert rv._docker("logs", "x", check=False).stdout.startswith("half a letter")
    said["rc"] = 1
    with pytest.raises(subprocess.CalledProcessError):
        rv._docker("exec", "x")


def test_an_expected_status_is_read_in_the_encoding_it_was_written_in(tmp_path, monkeypatch, capsys):
    """``sandbox_db.py status --json > status.json`` writes UTF-16 in Windows PowerShell, UTF-8 everywhere else."""
    rv = _load("bn_restore_verify_m45b", "restore_verify.py")
    chain = {"t-ü": {"rows": 1, "head": "h", "valid": True, "mode": "hmac", "reason": "ok"}}
    state = {"revision": "0001", "tables": {"tenants": {"rows": 1, "digest": "d"}}, "audit_chains": chain}
    monkeypatch.setattr(rv, "restore_and_check", lambda *a, **k: {
        **state, "container": "c", "tables_without_force_rls": [], "tombstone_ids": []})
    d = _backup(tmp_path)
    for encoding in ("utf-8", "utf-8-sig", "utf-16"):
        f = tmp_path / "status.json"
        f.write_text(json.dumps(state, ensure_ascii=False), encoding=encoding)
        assert rv.main(["--backup", str(d), "--expect-status", str(f)]) == 0, encoding
        assert "VERIFIED" in capsys.readouterr().out


def test_the_count_kept_in_the_backup_is_compared_without_being_asked_for(tmp_path, monkeypatch, capsys):
    """Mission 45 (O47): a restored copy that lacks a row fails; a backup without the count says that nothing was compared."""
    rv = _load("bn_restore_verify_m45c", "restore_verify.py")
    state = {"revision": "0001", "tables": {"tenants": {"rows": 2, "digest": "d"}}, "audit_chains": {}}
    monkeypatch.setattr(rv, "restore_and_check", lambda *a, **k: {
        **state, "container": "c", "tables_without_force_rls": [], "tombstone_ids": []})
    (tmp_path / "old").mkdir()
    old = _backup(tmp_path / "old")
    assert rv.main(["--backup", str(old), "--json"]) == 0 and json.loads(capsys.readouterr().out)["compared"] is None
    (old / rv.STATUS_FILE).write_text(json.dumps({**state, "revision": "0002"}), encoding="utf-8")
    assert rv.main(["--backup", str(old), "--json"]) == 0 and json.loads(capsys.readouterr().out)["compared"] is None  # not in SHA256SUMS
    for rows, rc in ((2, 0), (3, 2)):
        d = tmp_path / f"new{rows}"
        d.mkdir()
        want = {**state, "tables": {"tenants": {"rows": rows, "digest": "d"}}}
        d = _backup(d, extra={rv.STATUS_FILE: json.dumps(want).encode()})
        assert rv.main(["--backup", str(d), "--json"]) == rc
        out = json.loads(capsys.readouterr().out)
        assert out["compared"] == {"tables": 1, "rows": rows} and bool(out["problems"]) is bool(rc)


def test_both_backup_scripts_count_in_the_snapshot_of_the_dump():
    lib = (REPO / "infra" / "deploy" / "backup" / "consistent_dump.sh").read_text(encoding="utf-8")
    rv = _load("bn_restore_verify_m45d", "restore_verify.py")
    core = rv.DIGEST_SQL.strip().splitlines()[2:-1]  # the same measure on both sides; the first line names its columns there
    assert "\n".join(core) in lib
    assert "pg_export_snapshot()" in lib and '--snapshot="$snap"' in lib and "row_security = off" in lib
    for script in (REPO / "dev.sh", REPO / "infra" / "deploy" / "backup" / "backup.example.sh"):
        text = script.read_text(encoding="utf-8")
        assert "consistent_dump " in text and rv.STATUS_FILE in text


def test_no_backup_tool_reads_or_writes_in_the_computers_own_encoding():
    files = [BACKEND / "scripts" / n for n in ("restore_verify.py", "sandbox_db.py", "tombstone_ledger.py", "deploy_db.py")]
    files += [REPO / "tools" / "ci" / "restore_drill_local.py"]
    files += [BACKEND / "src" / "brain_nexus" / n for n in
              ("memory/revocation.py", "memory/revocation_offhost.py", "core/guardian/backups.py", "infra/deploy_safety.py")]
    for f in files:
        for call in (n for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)):
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            given = {k.arg: k.value for k in call.keywords}
            modes = [a.value for a in call.args if isinstance(a, ast.Constant) and re.fullmatch(r"[rwax]b?", str(a.value))]
            texts = name in ("read_text", "write_text") or (name == "open" and "b" not in "".join(modes)
                                                            and getattr(getattr(call.func, "value", None), "id", "") != "os")
            ran = name in ("run", "Popen", "check_output") and {"text", "universal_newlines"} & set(given)
            assert "encoding" in given or not (texts or ran), f"{f.name}:{call.lineno}"


def test_repo_root_resolves_in_monorepo_and_container_layouts(tmp_path):
    src = BACKEND / "src" / "brain_nexus" / "config" / "environment.py"
    assert runpy.run_path(str(src))["REPO_ROOT"] == REPO
    image = tmp_path / "app" / "src" / "brain_nexus" / "config"  # apps/backend/Dockerfile layout: /app/src/...
    image.mkdir(parents=True)
    shutil.copy(src, image / "environment.py")
    assert runpy.run_path(str(image / "environment.py"))["REPO_ROOT"] == tmp_path / "app"


def test_ci_actions_and_base_images_are_pinned_by_digest():
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", ci)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in uses), uses
    for img in re.findall(r"image:\s*(\S+)", ci) + re.findall(r"(temporalio/\S+)", ci):
        assert "@sha256:" in img, img
    for df, args in (("apps/backend/Dockerfile", ("PYTHON_IMAGE", "UV_IMAGE")), ("apps/frontend/Dockerfile",
                                                                                ("NODE_IMAGE",))):
        text = (REPO / df).read_text(encoding="utf-8")
        for a in args:
            assert re.search(rf"^ARG {a}=\S+@sha256:[0-9a-f]{{64}}$", text, re.M), (df, a)
        assert re.search(r"^USER (?!root)", text, re.M) and "HEALTHCHECK" in text, df


def test_deploy_migrate_job_requires_backup_and_lock_timeout():
    doc = yaml.safe_load((REPO / "infra" / "deploy" / "compose.yml").read_text(encoding="utf-8"))
    mig = doc["services"]["migrate"]
    assert mig["command"][-2:] == ["--backup-dir", "/var/lib/brainnexus/premigrate-backup"]
    assert any(v.endswith(":/var/lib/brainnexus/premigrate-backup:ro") for v in mig["volumes"])
    env = mig["environment"]
    assert env["BN_PROVIDER_REAL_ENABLED"] == "0" and "BN_PG_HOST" in env and "BN_MIGRATION_LOCK_TIMEOUT" in env
    deploy_db = (BACKEND / "scripts" / "deploy_db.py").read_text(encoding="utf-8")
    assert "BACKUP_REQUIRED" in deploy_db and "verify_backup_dir" in deploy_db and "forward_only" in deploy_db
    env_py = (BACKEND / "migrations" / "env.py").read_text(encoding="utf-8")
    assert "SET lock_timeout" in env_py
