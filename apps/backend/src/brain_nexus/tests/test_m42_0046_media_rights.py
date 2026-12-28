"""Migration 0046 and the effective rights of real media (Mission 42; operator OP-11/OP-12, beyond RC4; sandbox).

Throwaway database (``./dev.sh test backend``), no provider: the "real" assets are bytes made here with the provenance a
real answer gets. Covers the round trip and the downgrade guard, append-only and forced RLS, the refusals of the guard
trigger and the API rule (synthetic, wrong hash, own asset, no human, no approver, no evidence), and that a render is
cleared only while every real source is, for the platforms they share (revocation and expiry count at once).
"""

from __future__ import annotations

import itertools
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.media import media_jobs as mj
from brain_nexus.media import rights_records as RR
from brain_nexus.media.lifecycle import MediaAssetRegistry, publish_eligibility
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.conftest import principal
from brain_nexus.tests.media_b6_fixtures import wav_bytes
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, HEAD = "0045_rc4_governance", "0046_media_rights_decisions"
TN, BR, BR2 = "tenant-m42-rights", "brand-m42-rights", "brand-m42-rights2"
_PITCH = itertools.count(200)  # every file of its own pitch: equal bytes would be one asset, with the decisions of the other


def drop_rights_rows(engine, tenants: list[str]) -> None:
    """Test hygiene: the 0046 downgrade refuses while decisions exist (nothing is deleted by design)."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        if c.execute(text("SELECT to_regclass('media_rights_decisions')")).scalar() is not None:
            c.execute(text("DELETE FROM media_rights_decisions WHERE tenant_id = ANY(:t)"), {"t": list(tenants)})


@pytest.fixture(scope="module")
def world(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant M42 rights') ON CONFLICT DO NOTHING"), {"t": TN})
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'M42 r1'), (:b, :t, 'M42 r2') ON CONFLICT DO NOTHING"),
                  {"a": BR, "b": BR2, "t": TN})
    yield
    drop_rights_rows(admin_engine, [TN])


def who(actor: str, *, roles=("sandbox_approver",), human=True, brand=BR):
    return principal(actor=actor, roles=roles, tenant=TN, brand=brand, prop=None, human=human)


@pytest.fixture
def add(db, world, tmp_path):
    store = LocalAssetStore(tmp_path / "store")

    def make(*, derived=(), source="provider_generated", by="m42-maker", **prov) -> str:
        extra = {"provider_id": "openai", "request_id": f"r-{secrets.token_hex(4)}"} \
            if source == "provider_generated" else {}
        rec = store.put(TN, BR, wav_bytes(0.2, freq=next(_PITCH)),
                        Provenance(**{"source": source, "derived_from": tuple(derived), **extra, **prov}), label="m42")
        mj.register_outputs(db, store, TN, BR, [rec.sha256], actor_id=by, actor_human=True)
        return rec.sha256

    return make


def decide(db, sha, actor="m42-approver", **kw):
    base = dict(decision="CLEARED", uses=["youtube", "whatsapp"], evidence_ref="licence:m42-test", licensor="OpenAI",
                expires_at=None, reason="provider terms reviewed")
    who_kw = {k: kw.pop(k) for k in ("roles", "human") if k in kw}
    return RR.decide(db, who(actor, **who_kw), BR, sha, **{**base, **kw})


def eff(db, sha, **kw):
    with db.scoped(TN, BR) as c:
        return RR.effective(c, TN, BR, sha, **kw)


def _raw(conn, **kw):
    row = {"d": uuid.uuid4(), "dec": "CLEARED", "u": ["youtube"], "e": "licence:x", "by": "m42-approver", "h": True,
           "t": TN, "b": BR, **kw}
    conn.execute(text("INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision,"
                      " uses, evidence_ref, reason, decided_by, actor_human) VALUES (:d, :a, :t, :b, :s, :dec, :u, :e,"
                      " 'test row', :by, :h)"), row)
    return row["d"]


def test_round_trip_and_the_downgrade_guard(settings, admin_engine, downgradable, db, add):
    sha = add()
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('media_rights_decisions')")).scalar() is None
        _alembic("upgrade", HEAD)
        with admin_engine.connect() as c:
            assert tuple(c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE"
                                        " oid = 'media_rights_decisions'::regclass")).one()) == (True, True)
        _alembic("upgrade", "head")  # the application code below runs on the tip of the chain
        decide(db, sha)
        with pytest.raises(Exception, match="MEDIA_RIGHTS_ROWS_PRESENT"):
            _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == SCHEMA_REVISION  # one transaction: nothing was undone
        assert eff(db, sha)["status"] == "CLEARED"  # nothing deleted
    finally:
        drop_rights_rows(admin_engine, [TN])
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == SCHEMA_REVISION


def test_decisions_are_append_only_scoped_and_guarded(db, admin_engine, add):
    sha = add()
    aid = MediaAssetRegistry(db).get(TN, BR, sha)["asset_id"]
    decide(db, sha)
    with db.scoped(TN, BR2) as c:  # another brand of the same client sees nothing
        assert c.execute(text("SELECT count(*) FROM media_rights_decisions")).scalar() == 0
    for sql in ("UPDATE media_rights_decisions SET decision = 'REVOKED'", "DELETE FROM media_rights_decisions"):
        with pytest.raises(DBAPIError) as e, db.scoped(TN, BR) as c:
            c.execute(text(sql))
        assert e.value.orig.sqlstate == "42501"
        with pytest.raises(DBAPIError, match="append-only"), admin_engine.begin() as c:
            c.execute(text(sql))
    for kw, why in (({"s": "a" * 64}, "does not match"), ({"by": "m42-maker"}, "cannot decide its rights"),
                    ({"h": False}, "actor_human"), ({"e": None}, "cleared_check"), ({"u": []}, "cleared_check"),
                    ({"u": ["instagram"]}, "uses_check")):  # a disabled platform can never be a cleared use
        with pytest.raises(DBAPIError, match=why), db.scoped(TN, BR) as c:
            _raw(c, **{"a": aid, "s": sha, **kw})


def test_only_an_independent_human_approver_decides_with_evidence(db, add):
    sha = add()
    mock = add(source="synthetic", license_status="SYNTHETIC", synthetic=True)
    render = add(source="sandbox_rendered", derived=[sha])
    cases = [(403, sha, {"actor": "m42-maker"}), (403, sha, {"human": False}), (403, sha, {"roles": ("publisher",)}),
             (422, sha, {"evidence_ref": None}), (422, sha, {"uses": []}), (422, mock, {}), (422, render, {}),
             (422, sha, {"expires_at": datetime.now(timezone.utc) - timedelta(days=1)}), (404, "b" * 64, {})]
    for status, target, kw in cases:
        with pytest.raises(RR.RightsRefused) as e:
            decide(db, target, **kw)
        assert e.value.status == status, (kw, e.value.code)
    assert RR.view(db, TN, BR, sha)["history"] == [] and eff(db, sha)["status"] == "BLOCKED"
    v = decide(db, sha, uses=["youtube"])
    assert v["effective"]["uses"] == ["youtube"] and v["approval_effect"] == "NONE" and len(v["history"]) == 1


def test_a_render_is_cleared_only_while_every_source_is(db, add):
    a, b = add(), add()
    layer = add(source="sandbox_rendered", derived=[a])
    render = add(source="sandbox_rendered", derived=[layer, b, "ref:bf-x"])
    asset = MediaAssetRegistry(db).get(TN, BR, render)
    assert eff(db, render)["status"] == "BLOCKED"
    decide(db, a)
    assert eff(db, render)["status"] == "BLOCKED"  # one of two sources is undecided
    soon = datetime.now(timezone.utc) + timedelta(days=30)
    decide(db, b, uses=["whatsapp"], expires_at=soon)
    now = eff(db, render)
    assert (now["status"], now["uses"]) == ("CLEARED", ["whatsapp"]) and now["expires_at"]  # the shared platform only
    pub = publish_eligibility(asset, rights=now)
    assert (pub["status"], pub["approval_effect"]) == ("NEEDS_HUMAN_APPROVAL", "NONE")
    assert publish_eligibility(asset)["status"] == "BLOCKED"  # the registration snapshot was never rewritten
    late = (soon + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    assert eff(db, render, as_of=late)["status"] == "BLOCKED"  # the licence expired
    decide(db, a, decision="REVOKED", reason="licence withdrawn")
    after = eff(db, render)
    assert after["status"] == "BLOCKED" and publish_eligibility(asset, rights=after)["status"] == "BLOCKED"
    orphan = add(source="sandbox_rendered", derived=["c" * 64])
    assert "not registered" in " ".join(eff(db, orphan)["reasons"])
