"""Mission 41 lane B (DB): the Cloudinary media store governed by the human activation records and registered in
PostgreSQL (authoritative for ownership, identity, lifecycle and usage).

Throwaway database only (``./dev.sh test backend``). Every Cloudinary request goes to the signature-verifying fake
(``tests/cloudinary_fake.py``, ``httpx.MockTransport``): no network, no real account. Credentials are test
placeholders. Tenants and brands are created here (no other module's shutdown or usage rows apply); activation
records are append-only, so every test ends with a REVOKE ALL for its tenants. Assets stored through the fake are
labelled synthetic. The module removes its tenants' media rows when it ends (the 0041 downgrade refuses while
Cloudinary rows exist; see ``test_m41_lb_0041_migration.drop_cloudinary_rows``).
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.connectors import activation_b91 as act
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media import artifacts
from brain_nexus.media import cloudinary_ops as co
from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media import media_jobs as mj
from brain_nexus.media import rights_records
from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetNotFound
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.cloudinary_fake import CLOUD, ENV, KEY, SECRET, FakeCloudinary
from brain_nexus.tests.conftest import TOKEN_TABLE, principal
from brain_nexus.tests.test_m41_lb_0041_migration import drop_cloudinary_rows
from brain_nexus.tests.test_m41_lb_cloudinary_store import png

TN, TN2 = "tenant-m41lb", "tenant-m41lb-two"
B_T2 = "brand-m41lb-t2"
SYN = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True)
EVIDENCE = "decision:m41-lb-test"
HUMAN = "human-m41lb"


@pytest.fixture(scope="module")
def scope_rows(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Tenant M41 LB'), (:b, 'Tenant M41 LB two')"
                       " ON CONFLICT DO NOTHING"), {"a": TN, "b": TN2})
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M41 LB other tenant') ON CONFLICT DO NOTHING"),
                  {"b": B_T2, "t": TN2})
    yield admin_engine
    drop_cloudinary_rows(admin_engine, [TN, TN2])


@pytest.fixture
def brand(scope_rows):
    """A fresh brand of TN per call (usage and listings of one test never mix with another's)."""
    def make(tag: str) -> str:
        b = f"brand-m41lb-{tag}-{secrets.token_hex(3)}"
        with scope_rows.begin() as c:
            c.execute(text("INSERT INTO brands VALUES (:b, :t, :n)"), {"b": b, "t": TN, "n": f"Brand M41 LB {tag}"})
        return b
    return make


def _people(tenant: str):
    owner = principal(actor=f"owner-{tenant}", roles=("account_owner",), tenant=tenant, brand=None, prop=None,
                      human=True)
    billing = principal(actor=f"billing-{tenant}", roles=("billing_approver",), tenant=tenant, brand=None, prop=None,
                        human=True)
    return (owner, act.Human(owner.actor_id, "Olga Owner", "account_owner", "TTY_TYPED_PHRASE"),
            billing, act.Human(billing.actor_id, "Bill Approver", "billing_approver", "TTY_TYPED_PHRASE"))


def _in(**kw) -> datetime:
    return datetime.now(timezone.utc) + timedelta(**kw)


def verify(db, settings, config_sha: str, tenant: str = TN) -> None:
    owner, ho, _, _ = _people(tenant)
    act.owner_verify(db, settings, owner, ho, provider_id=cs.PROVIDER_ID, config_sha256=config_sha,
                     models=[cs.CAPABILITY], expires_at=_in(days=1), evidence_ref=EVIDENCE)


def approve_and_bill(db, settings, tenant: str = TN) -> None:
    owner, ho, billing, hb = _people(tenant)
    act.provider_approve(db, settings, owner, ho, provider_id=cs.PROVIDER_ID, allowed_models=[cs.CAPABILITY],
                         expires_at=_in(days=1), evidence_ref=EVIDENCE)
    act.billing_approve(db, settings, billing, hb, provider_id=cs.PROVIDER_ID, operator_actor_id=f"operator-{tenant}",
                        operator_name="Opal Operator", max_microcredits=1_000, per_request_max_microcredits=1_000,
                        per_run_max_microcredits=1_000, daily_max_microcredits=1_000, expires_at=_in(days=1),
                        evidence_ref=EVIDENCE)


def give_go(db, settings, n: int, tenant: str = TN) -> None:
    owner, ho, _, _ = _people(tenant)
    act.go(db, settings, owner, ho, provider_id=cs.PROVIDER_ID, operator_actor_id=f"operator-{tenant}",
           max_requests=n, max_microcredits=1_000, expires_at=_in(hours=2), evidence_ref=EVIDENCE)


def activate(db, settings, s: cs.StoreSettings, *, go: int | None = 5, tenant: str = TN) -> None:
    verify(db, settings, s.config_sha256(), tenant)
    approve_and_bill(db, settings, tenant)
    if go:
        give_go(db, settings, go, tenant)


@pytest.fixture
def clean(db, settings, scope_rows):
    yield
    for t in (TN, TN2):
        act.revoke(db, settings, _people(t)[0], provider_id=cs.PROVIDER_ID, what="ALL", reason="test teardown")


def store_settings(**kw) -> cs.StoreSettings:
    return cs.StoreSettings.model_validate({"environment": "test", "allowed_tenants": [TN, TN2],
                                            "cost_basis": "OWNER_ATTESTED_FREE_PLAN", "backoff_base_s": 0.0,
                                            "backoff_max_s": 0.0, **kw})


def make_store(db, root: Path, s: cs.StoreSettings, fake: FakeCloudinary, **kw) -> cs.CloudinaryAssetStore:
    return cs.CloudinaryAssetStore(cs.CloudinaryCredentials.from_env(ENV), s, co.DbGovernor(db, s),
                                   index_root=root, transport=fake.transport(), sleep=lambda _s: None, **kw)


def register(db, st, tenant: str, b: str, sha: str, *, actor_human: bool = False) -> dict:
    be, key, obj = co.storage_identity(st, tenant, b, sha)
    return MediaAssetRegistry(db).register(tenant, b, st.head(tenant, b, sha), backend=be, storage_key=key,
                                           actor_id="actor-m41lb", actor_human=actor_human, storage_object=obj)


def ledger(admin_engine, tenant: str, shas: list[str]) -> list[tuple]:
    with admin_engine.connect() as c:
        return [tuple(r) for r in c.execute(text(
            "SELECT kind, model_id, input_units, output_units, cost_microcredits, cost_status, charge_status,"
            " synthetic, billing_scope FROM staging_usage_records WHERE tenant_id=:t AND provider_id='cloudinary'"
            " AND evidence_ref = ANY(:refs) ORDER BY seq"), {"t": tenant, "refs": [f"media-asset:{s}" for s in shas]})]


def usage(db, tenant: str, b: str) -> dict:
    with db.scoped(tenant, b) as conn:
        return co.usage_summary(conn, tenant, b)


def drop_cache(root: Path, tenant: str, b: str) -> None:
    shutil.rmtree(root / tenant / b / "cache", ignore_errors=True)


# ---- emergency switches (Mission 42) -------------------------------------------------------------------------------
@pytest.mark.parametrize("level,key", [("global", "*"), ("tenant", TN), ("provider", "cloudinary")])
def test_kill_switches_stop_cloudinary_reads_and_writes(db, settings, clean, brand, tmp_path, kill_switch, level, key):
    s, fake, b = store_settings(), FakeCloudinary(now=time.time), brand(f"kill-{level}")
    activate(db, settings, s)
    st = make_store(db, tmp_path / "idx", s, fake)
    a = st.put(TN, b, png(f"kill-{level}"), SYN)
    drop_cache(tmp_path / "idx", TN, b)
    n = len(fake.calls)
    with kill_switch(level, key):
        with pytest.raises(cs.CloudinaryNotAuthorized) as e:
            st.put(TN, b, png(f"kill-{level}-2"), SYN)
        assert "KILL_SWITCH" in e.value.codes
        with pytest.raises(cs.CloudinaryNotAuthorized) as e:
            st.get(TN, b, a.sha256)
        assert "KILL_SWITCH" in e.value.codes and len(fake.calls) == n
    assert st.get(TN, b, a.sha256) == png(f"kill-{level}")  # lifted: works again


@pytest.mark.parametrize("flag,bn_env", [(None, "dev"), ("0", "dev"), ("1", "test")])
def test_the_master_switch_stops_the_real_cloudinary_connection(db, settings, clean, brand, tmp_path, monkeypatch,
                                                               flag, bn_env):
    """Every activation record is present, but BN_PROVIDER_REAL_ENABLED is off (or this is a test process)."""
    class Spy(httpx.HTTPTransport):  # the real transport type; it must never be asked to send
        sent = 0

        def handle_request(self, request):
            Spy.sent += 1
            raise AssertionError("a request left the process")

    s = store_settings()
    activate(db, settings, s)
    monkeypatch.setenv("BN_ENV", bn_env)
    monkeypatch.delenv("BN_PROVIDER_REAL_ENABLED", raising=False)
    if flag is not None:
        monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", flag)
    spy = Spy()
    st = cs.CloudinaryAssetStore(cs.CloudinaryCredentials.from_env(ENV), s, co.DbGovernor(db, s),
                                 index_root=tmp_path / "idx", transport=spy)
    for call in (lambda: st.put(TN, brand("master"), png("master"), SYN), lambda: st.list_remote(TN),
                 lambda: st._send("GET", "ping"), lambda: cs.admin_ping(st._creds, transport=spy)):
        with pytest.raises(cs.CloudinaryNotAuthorized) as e:
            call()
        assert e.value.codes == ("REAL_EXECUTION_DISABLED",)
    assert Spy.sent == 0 and st.network_calls == 0


# ---- activation gates ------------------------------------------------------------------------------------------------
def test_store_refuses_until_every_record_exists_and_the_go_bounds_uploads(db, settings, admin_engine, clean,
                                                                          brand, tmp_path):
    s, fake, b = store_settings(), FakeCloudinary(now=time.time), brand("gate")
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        make_store(db, tmp_path / "idx", s, fake)
    assert {"OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING"} <= set(e.value.codes)
    verify(db, settings, "b" * 64)  # the owner verified some other config
    approve_and_bill(db, settings)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        make_store(db, tmp_path / "idx", s, fake)
    assert "OWNER_VERIFICATION_STALE" in e.value.codes
    verify(db, settings, s.config_sha256())
    st = make_store(db, tmp_path / "idx", s, fake)  # reads authorized; no GO yet: no upload
    assert st.auth.readable_tenants == {TN} and not st.auth.writable_tenants and st.synthetic is True
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        st.put(TN, b, png("go-less"), SYN)
    assert e.value.codes == ("HUMAN_GO_MISSING",)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # TN2 has no records at all
        st.put(TN2, B_T2, png("t2"), SYN)
    assert "OWNER_VERIFICATION_PENDING" in e.value.codes
    assert fake.calls == []  # every refusal happened before any request
    give_go(db, settings, 2)
    one, two = (st.put(TN, b, png(f"go-{i}"), SYN) for i in range(2))
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # the GO's two requests are used
        st.put(TN, b, png("go-3"), SYN)
    assert e.value.codes == ("GO_EXHAUSTED",)
    assert fake.uploads_committed == 2 and [c for c in fake.calls if c[1].endswith("/upload")] == \
        [("POST", "image/upload")] * 2
    assert st.put(TN, b, png("go-0"), SYN).duplicate  # content addressing: a known asset needs no request
    assert fake.uploads_committed == 2
    rows = ledger(admin_engine, TN, [one.sha256, two.sha256])
    assert [r[0] for r in rows] == ["RESERVED", "SETTLED", "RESERVED", "SETTLED"]
    for kind, model, _inp, out, cost, cost_status, charge, synthetic, scope in rows:
        assert model == "cloudinary:upload" and cost is None and synthetic is True and scope == "NON_BILLABLE"
        assert (cost_status, charge) == ((None, None) if kind == "RESERVED" else ("UNKNOWN", "NONE"))
    assert rows[1][3] == one.byte_size  # stored bytes as reported by the provider
    drop_cache(tmp_path / "idx", TN, b)  # reads need no GO: a cold read goes to Cloudinary (signed, hash-verified)
    assert st.get(TN, b, one.sha256) == png("go-0") and fake.calls[-1] == ("GET", "image/download")
    act.revoke(db, settings, _people(TN)[0], provider_id=cs.PROVIDER_ID, what="PROVIDER_APPROVE", reason="stop")
    drop_cache(tmp_path / "idx", TN, b)
    n = len(fake.calls)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # revoked: refused at once, before any request
        st.get(TN, b, one.sha256)
    assert "PROVIDER_APPROVAL_MISSING" in e.value.codes and len(fake.calls) == n
    with pytest.raises(cs.CloudinaryNotAuthorized):
        make_store(db, tmp_path / "idx", s, fake)


# ---- registration + forced RLS + usage -------------------------------------------------------------------------------
def test_registered_assets_carry_the_provider_identity_under_forced_rls(db, settings, admin_engine, clean, brand,
                                                                       tmp_path):
    s, fake, b, other = store_settings(), FakeCloudinary(now=time.time), brand("reg"), brand("reg-other")
    activate(db, settings, s)
    st = make_store(db, tmp_path / "idx", s, fake)
    data = png("registered", 3, 2)
    rec = st.put(TN, b, data, SYN, label="hero")
    a = register(db, st, TN, b, rec.sha256)
    pid = f"bn/test/{TN}/{b}/{rec.sha256}"
    assert a["backend"] == "cloudinary" and a["storage_key"] == f"image/authenticated/{pid}" and not a["duplicate"]
    so = a["storage_object"]
    assert so == {"provider": "cloudinary", "public_id": pid, "resource_type": "image", "delivery_type": "authenticated",
                  "version": st.provider_object(TN, b, rec.sha256)["version"], "bytes": len(data),
                  "etag": hashlib.md5(data, usedforsecurity=False).hexdigest(), "format": "png", "synthetic": True}
    again = register(db, st, TN, b, rec.sha256)
    assert again["duplicate"] and again["storage_object"] == so and again["asset_id"] == a["asset_id"]
    reg = MediaAssetRegistry(db)
    assert reg.get(TN, other, rec.sha256) is None and reg.get(TN2, B_T2, rec.sha256) is None
    with db.scoped(TN, other) as conn:  # forced RLS: invisible to another brand of the same tenant
        assert conn.execute(text("SELECT count(*) FROM media_storage_objects WHERE sha256=:s"),
                            {"s": rec.sha256}).scalar_one() == 0
    with db.scoped(TN, b) as conn:  # the identity is public id + version + sha256, never an expiring URL
        row = conn.execute(text("SELECT o.*, a.storage_key FROM media_storage_objects o JOIN media_assets a"
                                " USING (asset_id) WHERE o.sha256=:s"), {"s": rec.sha256}).mappings().one()
    blob = json.dumps({k: str(v) for k, v in row.items()})
    for leak in ("http", "signature", "expires_at", "api_key", CLOUD, KEY, SECRET):
        assert leak not in blob
    u = usage(db, TN, b)
    assert (u["uploads"], u["uploaded_bytes"], u["stored_objects"], u["stored_bytes"]) == (1, len(data), 1, len(data))
    assert (u["deliveries"], u["delivered_bytes"], u["purges"], u["derived_operations"]) == (0, None, 0, None)
    assert u["price"] == "PENDING_OWNER" and u["billing_scope"] == "NON_BILLABLE"
    assert usage(db, TN, other)["uploaded_bytes"] is None  # not reported, never zero


def test_reads_check_db_ownership_and_lifecycle_before_any_cloudinary_request(db, settings, clean, brand, tmp_path):
    s, fake, b = store_settings(), FakeCloudinary(now=time.time), brand("owner")
    activate(db, settings, s)
    root = tmp_path / "idx"

    def owner_check(t: str, br: str, sha: str) -> None:
        artifacts.access_state(db, t, br, sha)

    st = make_store(db, root, s, fake, owner_check=owner_check)
    data = png("owned")
    sha = st.put(TN, b, data, SYN).sha256
    drop_cache(root, TN, b)
    n = len(fake.calls)
    with pytest.raises(artifacts.AccessRefused) as e:  # stored, but PostgreSQL has no record: refused
        st.get(TN, b, sha)
    assert e.value.code == "NOT_FOUND" and len(fake.calls) == n
    register(db, st, TN, b, sha)
    reg = MediaAssetRegistry(db)
    reg.transition(TN, b, sha, "soft_delete", actor_id=HUMAN, actor_human=True, reason="soft delete first")
    with pytest.raises(artifacts.AccessRefused) as e:
        st.get(TN, b, sha)
    assert e.value.code == "ASSET_NOT_ACTIVE" and len(fake.calls) == n
    assert ("image", "authenticated", f"bn/test/{TN}/{b}/{sha}") in fake.resources  # soft delete: DB only
    with pytest.raises(AssetNotFound):  # another tenant's scope has no such object: no request either
        st.get(TN2, B_T2, sha)
    assert len(fake.calls) == n
    reg.transition(TN, b, sha, "restore", actor_id=HUMAN, actor_human=True)
    assert st.get(TN, b, sha) == data and fake.calls[n:] == [("GET", "image/download")]
    u = usage(db, TN, b)
    assert (u["deliveries"], u["delivered_bytes"]) == (1, len(data))


# ---- media worker (no database) + core registration ------------------------------------------------------------------
def test_media_worker_uploads_under_a_db_issued_grant_and_the_core_registers_them(db, settings, admin_engine, clean,
                                                                                 brand, tmp_path, monkeypatch, kill_switch):
    s, fake, b = store_settings(), FakeCloudinary(now=time.time), brand("grant")
    activate(db, settings, s, go=3)
    cfg = tmp_path / "cloudinary_store.json"
    cfg.write_text(json.dumps(s.model_dump(mode="json", by_alias=True)), encoding="utf-8")
    env = {"BN_MEDIA_STORE_BACKEND": "cloudinary", "BN_MEDIA_STORE_DIR": str(tmp_path / "shared"),
           cs.CONFIG_ENV: str(cfg), **ENV}
    index_root = cs.index_root_from(env)
    grant = cs.grant_path_from(env, index_root)
    creds = cs.CloudinaryCredentials.from_env(ENV)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # no grant yet: the worker refuses
        mj.job_store(env.get)
    assert e.value.codes == ("GRANT_MISSING",)
    out = co.issue_grant(db, creds, s, grant, tenants={TN: 2}, hours=1, actor_id=f"operator-{TN}", synthetic=True)
    assert out["tenants"][TN]["write_tickets"] == 2 and out["network_calls"] == 0
    assert SECRET not in grant.read_text(encoding="utf-8") and KEY not in grant.read_text(encoding="utf-8")
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # the GO allowed 3; 2 are reserved by the grant
        co.issue_grant(db, creds, s, tmp_path / "g2.json", tenants={TN: 2}, hours=1, actor_id=f"operator-{TN}")
    assert e.value.codes == ("GO_EXHAUSTED",)
    with pytest.raises(cs.CloudinaryNotAuthorized):  # TN2 has no records: no grant for it
        co.issue_grant(db, creds, s, tmp_path / "g3.json", tenants={TN2: 0}, hours=1, actor_id=f"operator-{TN}")
    monkeypatch.setattr(cs, "_shared_transport", fake.transport)  # the worker's "real" transport is the fake
    worker = mj.job_store(env.get)  # BN_MEDIA_STORE_BACKEND=cloudinary, no db: governed by the grant
    assert isinstance(worker.managed, cs.CloudinaryAssetStore) and worker.gov.source == "GRANT"
    rec = worker.put(TN, b, png("from-worker"), SYN, label="job output")
    assert fake.calls == []  # Mission 43 (D5): storing a job output writes local storage; nothing is uploaded
    worker.promote(TN, b, rec.sha256)  # an explicit upload under the grant's ticket
    assert len(cs.UsageJournal(index_root).lines()) == 1  # usage journaled (the worker has no database)
    # Mission 43: a kill switch stops the worker that already holds the grant, within one confirmation interval
    with kill_switch("provider", "cloudinary"):
        assert co.pulse_grants(db, s, index_root) == {f"{out['grant_id']}/{TN}": ["KILL_SWITCH"]}
        sent, stopped = len(fake.calls), worker.put(TN, b, png("after-the-stop"), SYN, label="job output")
        with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # storing stays local (D5); the upload is what is refused
            worker.promote(TN, b, stopped.sha256)
        assert e.value.codes == ("KILL_SWITCH",) and len(fake.calls) == sent  # and nothing was sent
    assert co.pulse_grants(db, s, index_root) == {f"{out['grant_id']}/{TN}": []}  # the used-up GO is its normal state
    core = mj.job_store(env.get, db=db, index_only=True)  # the core worker: index view, no credentials used
    assert type(core.managed) is cs.CloudinaryIndexView
    with pytest.raises(cs.CloudinaryNotConfigured):
        core.put(TN, b, png("core"), SYN)
    assert mj.register_outputs(db, core, TN, b, [rec.sha256], actor_id="system:media-job") == 1
    a = MediaAssetRegistry(db).get(TN, b, rec.sha256)
    assert a["backend"] == "cloudinary" and a["storage_object"]["public_id"] == f"bn/test/{TN}/{b}/{rec.sha256}"
    assert cs.UsageJournal(index_root).lines() == []  # ingested into the ledger
    assert usage(db, TN, b)["uploads"] == 1
    rel = co.release_grant(db, creds, s, grant, index_root, actor_id=f"operator-{TN}", synthetic=True)
    assert rel["released_tickets"] == 1 and rel["network_calls"] == 0 and not grant.exists()
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # released: the worker is refused again
        mj.job_store(env.get)
    assert e.value.codes == ("GRANT_MISSING",)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # and so is a worker with the grant still in memory
        worker.gov.require(TN, "write")
    assert e.value.codes == ("GRANT_NOT_CONFIRMED",)
    with admin_engine.connect() as c:
        kinds = [r[0] for r in c.execute(text(
            "SELECT kind FROM staging_usage_records WHERE tenant_id=:t AND provider_id='cloudinary' AND request_key"
            " LIKE :k ORDER BY seq"), {"t": TN, "k": f"cld:grant:{out['grant_id']}:%"})]
    assert sorted(kinds) == ["RELEASED", "RESERVED", "RESERVED", "SETTLED"]


# ---- operator purge + reconcile --------------------------------------------------------------------------------------
def test_operator_purge_is_explicit_audited_and_terminal(db, settings, admin_engine, clean, brand, tmp_path):
    s, fake, b = store_settings(), FakeCloudinary(now=time.time), brand("purge")
    activate(db, settings, s)
    st = make_store(db, tmp_path / "idx", s, fake)
    sha = st.put(TN, b, png("to-purge"), SYN).sha256
    register(db, st, TN, b, sha)
    pid = f"bn/test/{TN}/{b}/{sha}"
    kw = dict(actor_id=HUMAN, human_name="Hana Human", reason="operator purge test")
    reg = MediaAssetRegistry(db)
    with pytest.raises(LifecycleError) as e:  # ACTIVE: never purged
        co.purge(db, settings, st, TN, b, sha, **kw)
    assert e.value.code == "ILLEGAL_TRANSITION"
    reg.transition(TN, b, sha, "soft_delete", actor_id=HUMAN, actor_human=True)
    with pytest.raises(LifecycleError):  # soft-deleted is not enough: an explicit purge request comes first
        co.purge(db, settings, st, TN, b, sha, **kw)
    assert ("image", "authenticated", pid) in fake.resources and not any(m == "DELETE" for m, _ in fake.calls)
    reg.transition(TN, b, sha, "request_purge", actor_id=HUMAN, actor_human=True)
    out = co.purge(db, settings, st, TN, b, sha, **kw)
    assert out["result"] == "deleted" and out["state"] == "PURGED" and ("image", "authenticated", pid) not in \
        fake.resources
    assert [h["event"] for h in reg.history(TN, b, sha)] == ["REGISTERED", "SOFT_DELETED", "PURGE_REQUESTED", "PURGED"]
    assert reg.history(TN, b, sha)[-1]["actor_human"] is True
    with admin_engine.connect() as c:
        ev = c.execute(text("SELECT event FROM audit_log WHERE tenant_id=:t AND"
                            " event->'envelope'->>'event_type'='media_asset.purged'"
                            " AND event->'detail'->>'public_id'=:p"), {"t": TN, "p": pid}).scalar_one()
    assert ev["detail"]["result"] == "deleted" and ev["detail"]["human_name"] == "Hana Human"
    with pytest.raises(LifecycleError):  # terminal
        co.purge(db, settings, st, TN, b, sha, **kw)
    with pytest.raises(LifecycleError):
        reg.transition(TN, b, sha, "restore", actor_id=HUMAN, actor_human=True)
    u = usage(db, TN, b)
    assert (u["purges"], u["stored_objects"], u["stored_bytes"]) == (1, 0, None)
    rep = co.reconcile(db, st, TN, b)
    assert rep["purge_incomplete"] == [] and rep["missing"] == [] and rep["orphaned"] == [] and rep["matched"] == 0


def test_reconcile_reports_missing_orphaned_and_mismatched_without_repairing(db, settings, clean, brand, tmp_path):
    s, fake, b = store_settings(), FakeCloudinary(now=time.time), brand("recon")
    activate(db, settings, s)
    st = make_store(db, tmp_path / "idx", s, fake)
    shas = [st.put(TN, b, png(f"recon-{i}"), SYN).sha256 for i in range(3)]
    for sha in shas:
        register(db, st, TN, b, sha)
    gone, ok, changed = shas
    del fake.resources[("image", "authenticated", f"bn/test/{TN}/{b}/{gone}")]
    fake.resources[("image", "authenticated", f"bn/test/{TN}/{b}/{changed}")]["bytes"] += 1
    orphan = f"bn/test/{TN}/{b}/{'e' * 64}"
    fake.put_resource("image", "authenticated", orphan, b"orphan")
    fake.put_resource("image", "authenticated", f"bn/test/{TN}/{B_T2}/{'d' * 64}", b"other brand")  # not listed
    before = dict(fake.resources)
    rep = co.reconcile(db, st, TN, b)
    assert rep["matched"] == 1 and rep["repairs_made"] == 0 and rep["listing_truncated"] is False
    assert [m["sha256"] for m in rep["missing"]] == [gone]
    assert rep["orphaned"] == [{"public_id": orphan, "bytes": 6}]
    assert rep["mismatched"] == [{"public_id": f"bn/test/{TN}/{b}/{changed}", "sha256": changed, "fields": ["bytes"]}]
    assert fake.resources == before and not any(m in ("POST", "DELETE") for m, p in fake.calls if "resources" in p)
    assert {a["state"] for a in MediaAssetRegistry(db).list(TN, b)} == {"ACTIVE"}  # report only: nothing changed


# ---- the API: registration, streaming with Range, refusals by database state ---------------------------------------
ED, OTHER, BOSS = (secrets.token_urlsafe(32) for _ in range(3))
M = "/sandbox/v1/creative"


@pytest.fixture(scope="module")
def api_brand(scope_rows):
    b = "brand-m41lb-api"
    with scope_rows.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M41 LB API') ON CONFLICT DO NOTHING"),
                  {"b": b, "t": TN})
    return b


@pytest.fixture(scope="module")
def client(db, settings, api_brand):
    table = {**TOKEN_TABLE,
             ED: {"actor_id": "actor-m41lb-editor", "roles": ["brand_editor"], "tenant_id": TN, "brand_id": api_brand,
                  "human": True},
             BOSS: {"actor_id": "actor-m41lb-boss", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
             OTHER: {"actor_id": "actor-m41lb-t2", "roles": ["brand_editor"], "tenant_id": TN2, "brand_id": B_T2,
                     "human": True}}
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)))


def test_media_api_registers_streams_and_refuses_by_database_state(client, api_brand, db, settings, clean, tmp_path,
                                                                    monkeypatch):
    s, fake = store_settings(), FakeCloudinary(now=time.time)
    cfg = tmp_path / "cloudinary_store.json"
    cfg.write_text(json.dumps(s.model_dump(mode="json", by_alias=True)), encoding="utf-8")
    monkeypatch.setattr(cs, "_shared_transport", fake.transport)
    for k, v in {"BN_MEDIA_STORE_BACKEND": "cloudinary", STORE_ENV: str(tmp_path / "store"), cs.CONFIG_ENV: str(cfg),
                 **ENV}.items():
        monkeypatch.setenv(k, v)
    h, h_other = {"Authorization": f"Bearer {ED}"}, {"Authorization": f"Bearer {OTHER}"}
    data = png("api", 4, 4)
    r = client.post(f"{M}/assets", headers=h, content=data, params={"label": "api upload"})
    assert r.status_code == 503 and r.json()["error_code"] == "CLOUDINARY_NOT_AUTHORIZED", r.text
    assert "OWNER_VERIFICATION_PENDING" in r.json()["details"]["codes"] and fake.calls == []  # no fallback store
    assert SECRET not in r.text and KEY not in r.text and CLOUD not in r.text
    activate(db, settings, s, go=2)
    r = client.post(f"{M}/assets", headers=h, content=data, params={"label": "api upload"})
    assert r.status_code == 201, r.text
    sha = r.json()["sha256"]
    lc = client.get(f"{M}/assets/{sha}/lifecycle", headers=h).json()  # registered at once: PostgreSQL authoritative
    assert lc["asset"]["backend"] == "local" and lc["asset"]["storage_object"] is None and fake.calls == []
    keep = f"/sandbox/v1/media/library/assets/{sha}/reusable"
    no = client.post(keep, headers=h, json={})  # an uploaded file has no cleared rights: it stays local
    assert no.status_code == 409 and no.json()["error_code"] == "RIGHTS_NOT_CLEARED" and fake.calls == []
    rights_records.decide(db, principal(actor="m41lb-approver", roles=("sandbox_approver",), tenant=TN, brand=api_brand,
                                        prop=None, human=True), api_brand, sha, decision="CLEARED", uses=["youtube"],
                          evidence_ref="licence:m41lb-test", licensor="Test", expires_at=None, reason="own artwork")
    kept = client.post(keep, headers=h, json={})  # a person's decision, with cleared rights
    assert kept.status_code == 200 and kept.json()["tier"] == "MANAGED", kept.text
    assert kept.json()["upload"]["state"] == "STORED" and kept.json()["upload"]["reason"] == "REUSABLE_ASSET"
    (tmp_path / "store" / TN / api_brand / "objects" / sha[:2] / sha).unlink()  # only the managed copy is left
    lc = client.get(f"{M}/assets/{sha}/lifecycle", headers=h).json()
    so = lc["asset"]["storage_object"]
    assert so["provider"] == "media storage" and so["synthetic"] is True  # what it does; the record keeps the service (Mission 45)
    with db.scoped(TN, api_brand) as conn:
        assert conn.execute(text("SELECT provider FROM media_storage_objects WHERE sha256=:s"), {"s": sha}).scalar_one() == "cloudinary"
    assert so["public_id"] == f"bn/test/{TN}/{api_brand}/{sha}" and so["version"] > 0
    lst = client.get(f"{M}/lifecycle", headers=h).json()
    assert lst["store_backend"] == lc["asset"]["backend"] == "managed" and lst["storage_usage"]["uploads"] == 1
    # Mission 46: which storage service it is, no answer about the files tells a person of the client; the platform reads it, the record keeps it
    lib = "/sandbox/v1/media/library"
    state = client.get(f"{lib}/store", headers=h)
    assert state.status_code == 200 and state.json()["backend"] == "managed", state.text
    more = [client.get(f"{lib}{x}", headers=h) for x in ("", f"/assets/{sha}", "/usage")]
    assert [r.status_code for r in more] == [200, 200, 200], [r.text for r in more]
    for said in (lc, lst, state.json(), *(r.json() for r in more)):
        assert "cloudinary" not in json.dumps(said).lower(), said
    ours = client.get(f"{lib}/store", headers={"Authorization": f"Bearer {BOSS}"}, params={"tenant_id": TN}).json()
    assert (ours["backend"], ours["managed_provider"]) == ("cloudinary", "cloudinary")
    with db.scoped(TN, api_brand) as conn:
        assert conn.execute(text("SELECT backend FROM media_assets WHERE sha256=:s"), {"s": sha}).scalar_one() == "cloudinary"
    assert lst["storage_usage"]["price"] == "PENDING_OWNER"
    shutil.rmtree(tmp_path / "store" / "_cloudinary" / TN / api_brand / "cache", ignore_errors=True)
    n = len(fake.calls)
    dl = client.get(f"{M}/assets/{sha}/download", headers={**h, "Range": "bytes=0-7"})
    assert dl.status_code == 206 and dl.content == data[:8] and dl.headers["X-Content-SHA256"] == sha
    assert dl.headers["Cache-Control"] == "private, no-store" and fake.calls[n:] == [("GET", "image/download")]
    assert client.get(f"{M}/assets/{sha}/download", headers=h).content == data  # cached copy, hash verified
    assert client.get(f"{M}/assets/{sha}", headers=h_other).status_code == 404  # another tenant: not found
    assert client.get(f"{M}/assets/{sha}/download", headers=h_other).status_code == 404
    ch = client.post(f"{M}/assets/{sha}/lifecycle", headers=h, json={"action": "soft_delete", "brand_id": api_brand,
                                                                     "reason": "api soft delete"})
    assert ch.status_code == 200 and ch.json()["asset"]["state"] == "SOFT_DELETED"
    n = len(fake.calls)
    for path in ("download", "preview"):
        gone = client.get(f"{M}/assets/{sha}/{path}", headers=h)
        assert gone.status_code == 410 and gone.json()["error_code"] == "ASSET_NOT_ACTIVE"
    assert len(fake.calls) == n  # refused by the database state before any Cloudinary request
    assert lc["physical_purge"] == "OWNER_OPERATION_PENDING"
    for leak in (SECRET, KEY, CLOUD, "signature=", "expires_at="):
        assert leak not in json.dumps(lst) and leak not in json.dumps(lc)
