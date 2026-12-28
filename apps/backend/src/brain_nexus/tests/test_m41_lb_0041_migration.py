"""Migration 0041 (Cloudinary media store) verified on data (Mission 41 lane B).

Throwaway database only (``./dev.sh test backend``). The round trip runs first (before any Cloudinary row exists),
then the downgrade guard is proven with a real Cloudinary row (refused, rolled back whole, FORCE intact), then the
constraints, forced RLS and the PURGED transition. The module sorts after the 0039/0040 round trips (which downgrade
through 0041 and must find no Cloudinary row); ``finally`` always returns the database to head. Each lane B module
removes its own tenants' media rows when it ends (``drop_cloudinary_rows``), so their order does not matter.
"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, HEAD = "0040_intelligence_collection", "0041_cloudinary_media_store"
TIP = SCHEMA_REVISION  # Mission 41 central merge: 0042 (content items) follows 0041; the suite runs at the tip
TN, BR, BR2 = "tenant-m41lb-mig", "brand-m41lb-mig", "brand-m41lb-mig2"


def drop_cloudinary_rows(engine, tenants: list[str]) -> None:
    """Test hygiene for the shared throwaway database. The 0041 downgrade refuses while Cloudinary rows exist (by
    design: nothing is deleted), so a module that creates them removes its own tenants' media rows when it ends
    (children first; superuser, the append-only triggers bypassed for this one transaction) and a later round trip in
    the same run can still downgrade."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        tables = ["media_asset_events", "media_assets"]
        for extra in ("media_storage_objects", "media_rights_decisions", "media_upload_tasks", "media_asset_holds", "media_asset_scopes"):
            if c.execute(text("SELECT to_regclass(:x)"), {"x": extra}).scalar() is not None:
                tables.insert(0, extra)
        for table in tables:
            c.execute(text(f"DELETE FROM {table} WHERE tenant_id = ANY(:t)"), {"t": list(tenants)})


@pytest.fixture(scope="module")
def scope_rows(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant M41 LB migration') ON CONFLICT DO NOTHING"), {"t": TN})
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'Brand M41 LB mig'), (:b, :t, 'Brand M41 LB mig 2') "
                       "ON CONFLICT DO NOTHING"), {"a": BR, "b": BR2, "t": TN})
    yield TN, BR, BR2
    drop_cloudinary_rows(admin_engine, [TN])


def _flags(c) -> dict[str, tuple[bool, bool]]:
    return {r[0]: (r[1], r[2]) for r in c.execute(text(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN "
        "('media_assets', 'media_asset_events', 'media_storage_objects') AND relkind = 'r'"))}


def _checks(c) -> dict[str, str]:
    return dict(c.execute(text(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conname IN ('media_assets_backend_check',"
        " 'media_asset_events_event_check', 'media_asset_events_state_after_check')")).all())


def _asset(c, *, backend: str, brand: str = BR, synthetic: bool = True) -> tuple[str, str]:
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    aid = str(uuid.uuid4())
    c.execute(text(
        "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, source,"
        " license_status, synthetic, provenance, rights_status, retention_days, expires_at, registered_by,"
        " registered_human) VALUES (:a, :t, :b, :s, :be, :k, 10, 'synthetic', :lic, :syn, CAST(:p AS jsonb),"
        " 'BLOCKED', 30, now() + interval '30 days', 'm41-lb-test', false)"),
        {"a": aid, "t": TN, "b": brand, "s": sha, "be": backend, "k": f"image/authenticated/bn/t/{TN}/{brand}/{sha}",
         "lic": "SYNTHETIC" if synthetic else "UNKNOWN", "syn": synthetic, "p": json.dumps({"synthetic": synthetic})})
    c.execute(text("INSERT INTO media_asset_events (event_id, asset_id, tenant_id, brand_id, event, state_after,"
                   " actor_id, actor_human) VALUES (:e, :a, :t, :b, 'REGISTERED', 'ACTIVE', 'm41-lb-test', false)"),
              {"e": uuid.uuid4(), "a": aid, "t": TN, "b": brand})
    return aid, sha


def _object(c, aid: str, sha: str, *, brand: str = BR, pid: str | None = None) -> None:
    c.execute(text(
        "INSERT INTO media_storage_objects (object_id, asset_id, tenant_id, brand_id, sha256, provider, public_id,"
        " resource_type, delivery_type, version, bytes, etag, format, synthetic, recorded_by) VALUES (:o, :a, :t,"
        " :b, :s, 'cloudinary', :pid, 'image', 'authenticated', 1700000001, 10, :e, 'png', true, 'm41-lb-test')"),
        {"o": uuid.uuid4(), "a": aid, "t": TN, "b": brand, "s": sha, "pid": pid or f"bn/test/{TN}/{brand}/{sha}",
         "e": "0" * 32})


def _event(c, aid: str, event: str, state: str, *, human: bool, brand: str = BR) -> None:
    c.execute(text("INSERT INTO media_asset_events (event_id, asset_id, tenant_id, brand_id, event, state_after,"
                   " actor_id, actor_human) VALUES (:e, :a, :t, :b, :ev, :st, 'm41-lb-test', :h)"),
              {"e": uuid.uuid4(), "a": aid, "t": TN, "b": brand, "ev": event, "st": state, "h": human})


def test_round_trip_then_downgrade_refused_while_cloudinary_rows_exist(settings, admin_engine, downgradable, scope_rows):
    assert bootstrap.current_revision(settings) == TIP
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('media_storage_objects')")).scalar() is None
            assert _flags(c) == {"media_assets": (True, True), "media_asset_events": (True, True)}  # restored
        with pytest.raises(DBAPIError, match="media_assets_backend_check"):
            with admin_engine.begin() as c:
                _asset(c, backend="cloudinary")
        with admin_engine.begin() as c:  # the exact 0016 guard is back: it knows no PURGED transition
            aid, _ = _asset(c, backend="local")
            _event(c, aid, "SOFT_DELETED", "SOFT_DELETED", human=True)
            _event(c, aid, "PURGE_REQUESTED", "PURGE_PENDING", human=True)
        with pytest.raises(DBAPIError, match="ILLEGAL_TRANSITION: PURGED from PURGE_PENDING"):
            with admin_engine.begin() as c:  # (the BEFORE trigger fires ahead of the CHECK)
                _event(c, aid, "PURGED", "PURGED", human=True)
        with admin_engine.connect() as c:  # and the 0016 CHECKs (no cloudinary, no PURGED)
            defs = _checks(c)
        assert len(defs) == 3 and not any("PURGED" in d or "cloudinary" in d for d in defs.values())
        _alembic("upgrade", HEAD)
        with admin_engine.connect() as c:
            defs = _checks(c)
        assert "cloudinary" in defs["media_assets_backend_check"] and all(
            "PURGED" in defs[k] for k in ("media_asset_events_event_check", "media_asset_events_state_after_check"))
        with admin_engine.begin() as c:  # a Cloudinary row now exists: the downgrade must refuse, whole
            caid, csha = _asset(c, backend="cloudinary")
            _object(c, caid, csha)
        with pytest.raises(Exception, match="CLOUDINARY_ROWS_PRESENT"):
            _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == HEAD
        with admin_engine.connect() as c:
            assert _flags(c) == {t: (True, True) for t in ("media_assets", "media_asset_events",
                                                            "media_storage_objects")}
            assert c.execute(text("SELECT count(*) FROM media_storage_objects WHERE asset_id = :a"),
                             {"a": caid}).scalar_one() == 1
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP


def test_storage_objects_are_scoped_content_addressed_and_append_only(db, admin_engine, scope_rows):
    with admin_engine.begin() as c:
        aid, sha = _asset(c, backend="cloudinary")
        _object(c, aid, sha)
        fresh, fsha = _asset(c, backend="cloudinary")  # no object yet: the refusals below are the CHECK, not UNIQUE
    for pid in (f"bn/test/{TN}/{BR2}/{fsha}",   # names another brand
                f"bn/test/{TN}/{BR}/{'f' * 64}",  # names other bytes
                f"bn/test/{TN}/{BR}/{fsha}?x=1"):  # outside the public id alphabet
        with pytest.raises(DBAPIError, match="media_storage_objects_(public_id_)?check"):
            with admin_engine.begin() as c:
                _object(c, fresh, fsha, pid=pid)
    with pytest.raises(DBAPIError, match="media_storage_objects_tenant_id_brand_id_provider_sha256_key"):
        with admin_engine.begin() as c:  # one provider object per (scope, bytes)
            _object(c, aid, sha)
    with pytest.raises(DBAPIError, match="foreign key"):  # an object only describes an asset of the same brand
        with admin_engine.begin() as c:
            _object(c, aid, sha, brand=BR2, pid=f"bn/test/{TN}/{BR2}/{sha}")
    for sql in ("UPDATE media_storage_objects SET version = version + 1 WHERE asset_id = :a",
                "DELETE FROM media_storage_objects WHERE asset_id = :a"):
        with pytest.raises(DBAPIError, match="append-only table media_storage_objects"):
            with admin_engine.begin() as c:
                c.execute(text(sql), {"a": aid})
    with db.scoped(TN, BR) as conn:  # forced RLS: visible in its brand only
        assert conn.execute(text("SELECT count(*) FROM media_storage_objects WHERE asset_id = :a"),
                            {"a": aid}).scalar_one() == 1
    with db.scoped(TN, BR2) as conn:
        assert conn.execute(text("SELECT count(*) FROM media_storage_objects WHERE asset_id = :a"),
                            {"a": aid}).scalar_one() == 0
    with pytest.raises(DBAPIError):  # the app role cannot write into another brand's scope
        with db.scoped(TN, BR2) as conn:
            _object(conn, aid, sha)
    with pytest.raises(DBAPIError):
        with db.scoped(TN, BR) as conn:
            conn.execute(text("DELETE FROM media_storage_objects WHERE asset_id = :a"), {"a": aid})


def test_purged_is_terminal_after_purge_pending_and_needs_a_human(admin_engine, scope_rows):
    with admin_engine.begin() as c:
        aid, _ = _asset(c, backend="cloudinary")
    with pytest.raises(DBAPIError, match="ILLEGAL_TRANSITION"):  # not from ACTIVE
        with admin_engine.begin() as c:
            _event(c, aid, "PURGED", "PURGED", human=True)
    with admin_engine.begin() as c:
        _event(c, aid, "SOFT_DELETED", "SOFT_DELETED", human=True)
        _event(c, aid, "PURGE_REQUESTED", "PURGE_PENDING", human=True)
    with pytest.raises(DBAPIError, match="human operator"):  # even a synthetic asset's purge is a human record
        with admin_engine.begin() as c:
            _event(c, aid, "PURGED", "PURGED", human=False)
    with admin_engine.begin() as c:
        _event(c, aid, "PURGED", "PURGED", human=True)
    for ev, st in (("RESTORED", "ACTIVE"), ("PURGE_REQUESTED", "PURGE_PENDING"), ("PURGED", "PURGED")):
        with pytest.raises(DBAPIError, match="ILLEGAL_TRANSITION"):
            with admin_engine.begin() as c:
                _event(c, aid, ev, st, human=True)
