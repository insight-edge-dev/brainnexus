"""Mission 39 lane I: off-host revocation tombstone ledger (QA501-Q07-03), hardening checks (config.check).

Sandbox, pre-T00. Backends: a local directory and a fake S3 (``httpx.MockTransport``, an in-memory bucket); no test
reaches a real object store. DB-backed tests (restore simulation + reconcile + post-restore) run via
``./dev.sh test backend`` on the throwaway Postgres."""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import importlib.util
import json
import secrets
import uuid
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from sqlalchemy import text

from brain_nexus.memory import revocation as rv
from brain_nexus.memory import revocation_offhost as off
from brain_nexus.tests.conftest import T1, principal

KEY, KID = secrets.token_bytes(32), "m39i-test-key"
BRAND = "brand-a6-offhost"
ED = principal(actor="offhost-editor", roles=("brand_editor",), brand=BRAND, prop=None, human=True)


def entry(i: int) -> dict:
    return {"type": "tombstone", "tombstone_id": str(uuid.uuid4()), "tenant_id": T1, "brand_id": BRAND,
            "subject_kind": "presenter_consent", "subject_id": f"avatar-{i}", "content_sha256": None,
            "generation": 1, "source_event": "presenter.consent_revoked", "reason_sha256": "0" * 64,
            "actor_id": "offhost-editor", "revoked_by_ref": None, "created_at": "2026-12-22T00:00:00.000Z"}


@pytest.fixture
def local(tmp_path):
    return rv.TombstoneLedger(tmp_path / "local" / "tombstones.jsonl", KEY, KID)


@pytest.fixture
def dstore(tmp_path):
    return off.DirectoryStore(tmp_path / "offhost")


class FakeS3:
    """In-memory S3 bucket (HEAD/GET/PUT with If-None-Match/ListObjectsV2). Checks every request is SigV4-signed."""

    def __init__(self, bucket: str = "bn-ledger", honour_if_none_match: bool = True):
        self.bucket, self.objects, self.honour = bucket, {}, honour_if_none_match
        self.requests: list[tuple[str, str]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=")
        u = urlsplit(str(req.url))
        path = unquote(u.path).lstrip("/")
        bucket, _, key = path.partition("/")
        assert bucket == self.bucket
        self.requests.append((req.method, key))
        if req.method == "GET" and not key:
            prefix = parse_qs(u.query).get("prefix", [""])[0]
            items = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in sorted(self.objects) if k.startswith(prefix))
            body = ('<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                    f"{items}<IsTruncated>false</IsTruncated></ListBucketResult>")
            return httpx.Response(200, content=body.encode())
        if req.method == "HEAD":
            return httpx.Response(200 if key in self.objects else 404)
        if req.method == "GET":
            return httpx.Response(200, content=self.objects[key]) if key in self.objects else httpx.Response(404)
        if req.method == "PUT":
            assert req.headers["x-amz-content-sha256"] == hashlib.sha256(req.content).hexdigest()
            if self.honour and req.headers.get("if-none-match") == "*" and key in self.objects:
                return httpx.Response(412)
            self.objects[key] = req.content
            return httpx.Response(200, headers={"etag": f'"{hashlib.md5(req.content).hexdigest()}"'})
        return httpx.Response(405)


def s3_env(**over) -> dict[str, str]:
    return {"BN_TOMBSTONE_OFFHOST_BACKEND": "s3", "BN_TOMBSTONE_S3_ENDPOINT": "http://127.0.0.1:3900",
            "BN_TOMBSTONE_S3_BUCKET": "bn-ledger", "BN_TOMBSTONE_S3_ACCESS_KEY_ID": "GKtest",
            "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY": "s3-secret-" + "x" * 30, **over}


@pytest.fixture(params=["dir", "s3"])
def ledger_pair(request, local, dstore):
    if request.param == "dir":
        return local, off.OffHostLedger(dstore, KEY, KID), dstore
    fake = FakeS3()
    store = off.S3Store.from_env(s3_env(), transport=httpx.MockTransport(fake))
    return local, off.OffHostLedger(store, KEY, KID), fake


def _objs(store) -> dict[str, bytes]:
    if isinstance(store, FakeS3):
        return store.objects
    return {k: store.get(k) for k in store.list("")}


def _set(store, key: str, data: bytes | None) -> None:
    if isinstance(store, FakeS3):
        if data is None:
            store.objects.pop(key)
        else:
            store.objects[key] = data
        return
    p = store.root / key
    if p.exists():
        p.chmod(0o600)
        p.unlink()
    if data is not None:
        p.write_bytes(data)


# ---- pure ledger behaviour (directory + fake S3) ---------------------------------------------------------------
def test_export_verify_roundtrip_is_idempotent_and_append_only(ledger_pair):
    loc, o, store = ledger_pair
    assert o.verify()["total"] == 0 and o.export(loc)["exported"] == 0
    loc.append([entry(1), entry(2)])
    r1 = o.export(loc)
    assert r1["exported"] == 2 and r1["total"] == 2
    assert o.export(loc)["exported"] == 0  # idempotent
    loc.append([entry(3)])
    assert o.export(loc)["exported"] == 1
    rep = o.verify(min_seq=3)
    assert rep["total"] == 3 and rep["segments"] == 2 and rep["heads"] == 2 and rep["unsealed"] == 0
    assert [e["subject_id"] for e in o.entries()] == ["avatar-1", "avatar-2", "avatar-3"]
    keys = sorted(_objs(store))
    assert keys == [f"tombstones/{KID}/heads/000000000002.json", f"tombstones/{KID}/heads/000000000003.json",
                    f"tombstones/{KID}/segments/000000000001-000000000002.jsonl",
                    f"tombstones/{KID}/segments/000000000003-000000000003.jsonl"]
    # segments are byte-identical to the local ledger's lines (no content beyond ids/hashes/digests)
    joined = b"".join(_objs(store)[k] for k in keys if "/segments/" in k).decode()
    assert joined == loc.path.read_text(encoding="utf-8")
    with pytest.raises(off.ObjectExists):  # never overwritten
        o.store.put_new(keys[0], b"{}")


def test_tamper_reorder_forgery_and_truncation_are_detected(ledger_pair):
    loc, o, store = ledger_pair
    loc.append([entry(1), entry(2)])
    o.export(loc)
    loc.append([entry(3)])
    o.export(loc)
    objs = dict(_objs(store))
    seg1 = f"tombstones/{KID}/segments/000000000001-000000000002.jsonl"
    seg2 = f"tombstones/{KID}/segments/000000000003-000000000003.jsonl"
    head2, head3 = f"tombstones/{KID}/heads/000000000002.json", f"tombstones/{KID}/heads/000000000003.json"

    def expect(match: str):
        with pytest.raises(rv.LedgerError, match=match):
            o.verify()

    _set(store, seg1, objs[seg1].replace(b"avatar-1", b"avatar-X"))  # edited content
    expect("signature invalid")
    _set(store, seg1, objs[seg1])
    lines = objs[seg1].decode().splitlines()
    _set(store, seg1, ("\n".join(reversed(lines)) + "\n").encode())  # reordered
    expect("chain broken")
    _set(store, seg1, objs[seg1])
    _set(store, seg2, None)  # newest segment deleted, its head kept: truncation
    expect("truncated")
    _set(store, seg2, objs[seg2])
    forged = json.loads(objs[head3])
    forged["head_mac"] = "0" * 64
    _set(store, head3, json.dumps(forged).encode())  # forged head
    expect("signature invalid")
    _set(store, head3, objs[head3])
    other = rv.TombstoneLedger(loc.path.parent / "other.jsonl", secrets.token_bytes(32), KID)
    other.append([entry(9)])
    _set(store, seg2, ("".join(other.path.read_text(encoding="utf-8"))).encode())  # re-signed with another key
    expect("chain broken|signature invalid")
    _set(store, seg2, objs[seg2])
    _set(store, f"tombstones/{KID}/segments/junk.txt", b"x")  # foreign object in the ledger prefix
    expect("unexpected object")
    _set(store, f"tombstones/{KID}/segments/junk.txt", None)
    assert o.verify()["total"] == 3
    # newest segment AND head deleted together: only an independent count (or bucket object lock) reveals it
    _set(store, seg2, None)
    _set(store, head3, None)
    assert o.verify()["total"] == 2
    with pytest.raises(rv.LedgerError, match="at least 3 are expected"):
        o.verify(min_seq=3)
    _ = head2


def test_divergence_ahead_and_interrupted_export(ledger_pair, tmp_path):
    loc, o, store = ledger_pair
    loc.append([entry(1)])
    o.export(loc)
    fork = rv.TombstoneLedger(tmp_path / "fork.jsonl", KEY, KID)
    fork.append([entry(7)])  # same key, different history
    with pytest.raises(rv.LedgerError, match="diverge"):
        o.export(fork)
    empty = rv.TombstoneLedger(tmp_path / "lost.jsonl", KEY, KID)
    with pytest.raises(rv.LedgerError, match="ahead of the local"):  # never overwrite: restore the local file
        o.export(empty)
    assert o.restore_local(empty.path) == 1 and empty.records()[0]["mac"] == loc.records()[0]["mac"]
    with pytest.raises(rv.LedgerError, match="overwrite"):
        o.restore_local(empty.path)
    # interrupted export: segment written, head missing -> strict verify refuses, the next export seals it
    loc.append([entry(2)])
    recs = loc.records()
    o.store.put_new(f"tombstones/{KID}/segments/000000000002-000000000002.jsonl",
                    (json.dumps(recs[1], sort_keys=True) + "\n").encode())
    with pytest.raises(rv.LedgerError, match="not covered by a signed head"):
        o.verify()
    assert o.verify(strict=False)["unsealed"] == 1
    assert o.export(loc)["exported"] == 0 and o.verify()["total"] == 2


def test_s3_backend_settings_conditional_write_and_no_secret_in_repr():
    with pytest.raises(rv.LedgerError, match="missing"):
        off.store_from_env({"BN_TOMBSTONE_OFFHOST_BACKEND": "s3"})
    with pytest.raises(rv.LedgerError, match="invalid"):
        off.store_from_env(s3_env(BN_TOMBSTONE_S3_ENDPOINT="http://objects.example.com"))  # non-loopback http
    with pytest.raises(rv.LedgerError, match="dir, s3 or off"):
        off.store_from_env({"BN_TOMBSTONE_OFFHOST_BACKEND": "ftp"})
    assert off.store_from_env({}) is None
    fake = FakeS3(honour_if_none_match=True)
    s = off.S3Store.from_env(s3_env(), transport=httpx.MockTransport(fake))
    assert "s3-secret" not in repr(s) and "GKtest" not in repr(s)
    s.put_new("tombstones/k/segments/000000000001-000000000001.jsonl", b"a")
    # a racing writer that passed the HEAD check: the conditional PUT (If-None-Match: *) is refused with 412
    fake.objects["tombstones/k/heads/000000000001.json"] = b"x"
    real_head = s._req

    def head_says_missing(method, key="", **kw):
        r = real_head(method, key, **kw)
        return httpx.Response(404) if method == "HEAD" else r

    s._req = head_says_missing  # type: ignore[method-assign]
    with pytest.raises(off.ObjectExists):
        s.put_new("tombstones/k/heads/000000000001.json", b"y")
    assert fake.objects["tombstones/k/heads/000000000001.json"] == b"x"


def test_directory_store_refuses_traversal_and_makes_objects_read_only(dstore):
    for bad in ("../x", "a/../../x", "/abs", "a//b", "a\\b"):
        with pytest.raises(rv.LedgerError):
            dstore.put_new(bad, b"x")
    dstore.put_new("tombstones/k/heads/000000000001.json", b"{}")
    p = dstore.root / "tombstones/k/heads/000000000001.json"
    import os
    import stat

    assert not (p.stat().st_mode & stat.S_IWUSR) or os.name == "nt" and not os.access(p, os.W_OK)


def test_restore_verify_offhost_check(local, dstore, tmp_path):
    path = Path(__file__).resolve().parents[3] / "scripts" / "restore_verify.py"
    spec = importlib.util.spec_from_file_location("bn_restore_verify_m39i", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    e1, e2 = entry(1), entry(2)
    local.append([e1, e2])
    off.OffHostLedger(dstore, KEY, KID).export(local)
    env = {"BN_PROTO_AUDIT_HMAC_KEY": KEY.hex(), "BN_PROTO_AUDIT_KEY_ID": KID,
           "BN_TOMBSTONE_OFFHOST_BACKEND": "dir", "BN_TOMBSTONE_OFFHOST_DIR": str(dstore.root)}
    sec, problems = mod.offhost_check([e1["tombstone_id"]], env)
    assert problems == [] and sec["records"] == 2
    assert [g["tombstone_id"] for g in sec["tombstones_to_reapply"]] == [e2["tombstone_id"]]
    assert mod.offhost_check([], {**env, "BN_PROTO_AUDIT_HMAC_KEY": "11" * 32})[1]  # wrong key: fails
    assert mod.offhost_check([], {k: v for k, v in env.items() if "OFFHOST" not in k})[1]  # not configured: fails
    assert mod.offhost_check([], env, min_seq=5)[1]  # independent count not covered: fails


# ---- hardening checks (config.check) ----------------------------------------------------------------------------
def test_hardening_refuses_insecure_production_combinations(tmp_path):
    from brain_nexus.config import hardening

    dev = hardening.check({"BN_ENV": "development"})
    assert dev["ok"] and dev["provider_enablement"]["elevenlabs"]["real_execution"] == "disabled"
    prod = hardening.check({"BN_ENV": "production"})
    joined = " | ".join(prod["refusals"])
    assert not prod["ok"]
    for needle in ("production requires Temporal mTLS", "BN_TOMBSTONE_LEDGER_PATH", "off-host tombstone ledger"):
        assert needle in joined, needle
    prod_metrics = hardening.check({"BN_ENV": "production", "BN_METRICS_ENABLED": "1"})
    assert any("BN_METRICS_TOKEN" in x for x in prod_metrics["refusals"])
    s3_http = hardening.check({"BN_ENV": "staging", **s3_env()})  # loopback http in staging: refused
    assert any("plain-http" in x for x in s3_http["refusals"])
    s3_missing = hardening.check({"BN_ENV": "development", "BN_TOMBSTONE_OFFHOST_BACKEND": "s3"})
    assert any("missing" in x for x in s3_missing["refusals"])
    real = hardening.check({"BN_ENV": "development", "BN_PROVIDER_REAL_ENABLED": "1", "OPENAI_API_KEY": "sk-x"})
    assert real["provider_enablement"]["openai"]["real_execution"] == "enabled"
    assert any("provider heygen" in x for x in real["refusals"])  # enabled without its credential
    partial = hardening.check({"BN_ENV": "development", "BN_TEMPORAL_TLS_CA_FILE": "/x"})
    assert any("incompletely" in x for x in partial["refusals"])
    assert "sk-x" not in json.dumps(real)


def test_config_check_report_includes_hardening_and_fails_on_refusal(monkeypatch):
    from brain_nexus.config import check

    monkeypatch.setenv("BN_TEMPORAL_TLS_CA_FILE", "/run/x/ca.crt")  # partial mTLS
    result, code = check.report()
    assert code == 1 and result["valid"] is False and not result["hardening"]["ok"]
    monkeypatch.delenv("BN_TEMPORAL_TLS_CA_FILE")
    result, code = check.report()
    assert result["hardening"]["ok"] and "BN_TEMPORAL_TLS_CA_FILE" in result["variables"]


# ---- DB-backed: revocation -> export on write -> simulated restore -> reconcile from the off-host copy ----------
@pytest.fixture(scope="module", autouse=True)
def brand(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand A6 (off-host ledger tests)') ON CONFLICT DO NOTHING"),
                  {"b": BRAND, "t": T1})


def _simulate_restore_without(admin_engine, tombstone_id: str) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM derived_artifact_holds WHERE tombstone_id=:i"), {"i": tombstone_id})
        c.execute(text("DELETE FROM revocation_tombstones WHERE tombstone_id=:i"), {"i": tombstone_id})


def test_revocation_exports_on_write_and_reconcile_restores_every_offhost_tombstone(
        db, settings, admin_engine, tmp_path, monkeypatch):
    monkeypatch.setenv(rv.LEDGER_ENV, str(tmp_path / "local.jsonl"))
    monkeypatch.setenv("BN_TOMBSTONE_OFFHOST_BACKEND", "dir")
    monkeypatch.setenv("BN_TOMBSTONE_OFFHOST_DIR", str(tmp_path / "offhost"))
    led = rv.TombstoneLedger.from_settings(settings)
    avatar = f"avatar-{uuid.uuid4().hex[:8]}"
    e = rv.revoke_presenter_consent(db, settings, ED, BRAND, avatar, "consent withdrawn (test)", led)
    o = off.OffHostLedger.from_env(settings.audit_hmac_key, settings.audit_key_id)
    assert e["tombstone_id"] in {x["tombstone_id"] for x in o.entries()}  # exported right after the write
    assert rv.presenter_consent_revoked(db, T1, BRAND, avatar)
    # host loss: the database comes back from a backup that predates the revocation AND the local ledger is gone
    _simulate_restore_without(admin_engine, e["tombstone_id"])
    led.path.unlink()
    assert not rv.presenter_consent_revoked(db, T1, BRAND, avatar)
    assert {x["tombstone_id"] for x in off.missing_after_reconcile(db, o.entries())} >= {e["tombstone_id"]}
    rep = rv.reconcile_after_restore(db, settings, o)
    assert rep.tombstones_reapplied >= 1
    assert off.missing_after_reconcile(db, o.entries()) == []
    assert rv.presenter_consent_revoked(db, T1, BRAND, avatar)


def test_export_failure_never_breaks_the_revocation(db, settings, tmp_path, monkeypatch):
    monkeypatch.setenv(rv.LEDGER_ENV, str(tmp_path / "local.jsonl"))
    monkeypatch.setenv("BN_TOMBSTONE_OFFHOST_BACKEND", "s3")  # incomplete s3 settings: export fails, logged
    led = rv.TombstoneLedger.from_settings(settings)
    avatar = f"avatar-{uuid.uuid4().hex[:8]}"
    rv.revoke_presenter_consent(db, settings, ED, BRAND, avatar, "consent withdrawn (test)", led)
    assert rv.presenter_consent_revoked(db, T1, BRAND, avatar) and len(led.records()) == 1


def test_deploy_db_post_restore_verifies_the_offhost_copy_and_fails_closed(
        db, settings, admin_engine, tmp_path, monkeypatch, capsys):
    path = Path(__file__).resolve().parents[3] / "scripts" / "deploy_db.py"
    spec = importlib.util.spec_from_file_location("bn_deploy_db_m39i", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    staged = dataclasses.replace(settings, env="staging")
    monkeypatch.setattr(mod, "load_settings", lambda: staged)

    @contextlib.contextmanager
    def _admin(_s, _db):
        class _Conn:
            def cursor(self):
                return contextlib.nullcontext(object())

            def transaction(self):
                return contextlib.nullcontext()

        yield _Conn()

    monkeypatch.setattr(mod.bootstrap, "_admin_conn", _admin)
    monkeypatch.setattr(mod.deploy_safety, "revoke_restored_sessions", lambda cur: {})
    monkeypatch.setattr(mod.after_restore, "hold", lambda cur, again: {"status": "HELD"})  # test_m45_after_restore
    monkeypatch.setenv(rv.LEDGER_ENV, str(tmp_path / "local.jsonl"))
    monkeypatch.setenv("BN_TOMBSTONE_OFFHOST_BACKEND", "dir")
    monkeypatch.setenv("BN_TOMBSTONE_OFFHOST_DIR", str(tmp_path / "offhost"))
    led = rv.TombstoneLedger.from_settings(settings)
    avatar = f"avatar-{uuid.uuid4().hex[:8]}"
    e = rv.revoke_presenter_consent(db, settings, ED, BRAND, avatar, "consent withdrawn (test)", led)
    _simulate_restore_without(admin_engine, e["tombstone_id"])
    led.path.unlink()  # local ledger lost with the host: only the off-host copy remains
    monkeypatch.delenv(rv.LEDGER_ENV)
    assert mod.main(["deploy_db.py", "post-restore", "--confirm-restored"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["tombstones"]["status"] == "NOT_CONFIGURED"
    assert out["tombstones_offhost"]["status"] == "VERIFIED" and out["tombstones_offhost"]["missing"] == []
    assert out["tombstones_offhost"]["tombstones_reapplied"] >= 1
    assert rv.presenter_consent_revoked(db, T1, BRAND, avatar)
    seg = next((tmp_path / "offhost").rglob("*.jsonl"))
    seg.chmod(0o600)
    seg.write_text(seg.read_text(encoding="utf-8").replace(avatar, "avatar-forged"), encoding="utf-8")
    assert mod.main(["deploy_db.py", "post-restore", "--confirm-restored"]) == 2
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["tombstones_offhost"]["status"] == "OFFHOST_INVALID"
