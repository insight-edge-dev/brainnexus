"""Migration 0039 (``competitor_sources`` tenant isolation) verified on data (Mission 40 recovery, defect C).

Throwaway database only (``./dev.sh test backend``). Covers what the empty-schema round trip in
``scripts/validate_migrations.py`` cannot: backfill of existing links, the fail-closed guard on a pre-existing
cross-brand link, downgrade with data, forced RLS for the application role, the composite same-scope foreign keys,
and API authorization for cross-tenant *and* same-tenant cross-brand associations.

The data test moves the shared test database to 0038 and back; ``finally`` always returns it to head, and every row
it creates is its own (unique names), so the rest of the suite is unaffected.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import B1, B2, B3, T1, T2

I = "/sandbox/v1/intelligence"
PREV, HEAD = "0038_intelligence_hub", "0039_competitor_sources_rls"
TIP = SCHEMA_REVISION  # the chain continues past 0039; the suite runs at the tip (Mission 41: 0044)
TOK = {k: f"m40r-0039-{k}-{uuid.uuid4().hex}" for k in ("a1", "a2", "b3", "tenant")}
TABLE = {
    TOK["a1"]: {"actor_id": "m40r-a1", "roles": ["publisher"], "tenant_id": T1, "brand_id": B1},
    TOK["a2"]: {"actor_id": "m40r-a2", "roles": ["publisher"], "tenant_id": T1, "brand_id": B2},
    TOK["b3"]: {"actor_id": "m40r-b3", "roles": ["publisher"], "tenant_id": T2, "brand_id": B3},
    TOK["tenant"]: {"actor_id": "m40r-tenant", "roles": ["publisher"], "tenant_id": T1, "brand_id": None},
}


def H(k: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[k]}"}


@pytest.fixture(scope="module")
def client(db, settings):
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _alembic(direction: str, rev: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    getattr(command, direction)(cfg, rev)


def _ins(conn, sql: str, **kw):
    return conn.execute(text(sql), kw).scalar_one()


def _competitor(conn, t: str, b: str, tag: str) -> str:
    return str(_ins(conn, "INSERT INTO competitors (tenant_id, brand_id, name) VALUES (:t, :b, :n) "
                          "RETURNING competitor_id", t=t, b=b, n=f"m40r-0039-{tag}-{uuid.uuid4().hex[:8]}"))


def _source(conn, t: str, b: str, tag: str) -> str:
    return str(_ins(conn, "INSERT INTO research_sources (tenant_id, brand_id, source_type, name) "
                          "VALUES (:t, :b, 'manual_entry', :n) RETURNING source_id",
                    t=t, b=b, n=f"m40r-0039-{tag}-{uuid.uuid4().hex[:8]}"))


SCOPED = ("competitors", "research_sources", "competitor_sources")


def _rls_flags(conn) -> dict[str, tuple[bool, bool]]:
    """(relrowsecurity, relforcerowsecurity) per scoped table: the migration lifts FORCE on the two referenced tables
    for its data steps and must leave it restored whether the upgrade succeeds or fails."""
    return {r[0]: (r[1], r[2]) for r in conn.execute(text(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE relname IN ('competitors', 'research_sources', 'competitor_sources') AND relkind = 'r'"))}


# ---- data migration: backfill, fail-closed guard, downgrade with data ------------------------------------------------
def test_backfill_guard_and_downgrade_with_real_rows(settings, admin_engine, downgradable):
    assert bootstrap.current_revision(settings) == TIP
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.begin() as c:  # 0038 shape: the join table has no scope columns
            cols = {r[0] for r in c.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'competitor_sources'"))}
            assert "tenant_id" not in cols and "brand_id" not in cols
            ca, sa = _competitor(c, T1, B1, "a"), _source(c, T1, B1, "a")
            cb, sb = _competitor(c, T2, B3, "b"), _source(c, T2, B3, "b")
            c.execute(text("INSERT INTO competitor_sources (competitor_id, source_id) VALUES (:c, :s), (:c2, :s2)"),
                      {"c": ca, "s": sa, "c2": cb, "s2": sb})
        _alembic("upgrade", HEAD)  # backfill from competitors
        with admin_engine.connect() as c:
            got = {(str(r[0]), r[1], r[2]) for r in c.execute(text(
                "SELECT competitor_id, tenant_id, brand_id FROM competitor_sources WHERE competitor_id IN (:a, :b)"),
                {"a": ca, "b": cb})}
            flags = _rls_flags(c)
        assert got == {(ca, T1, B1), (cb, T2, B3)}
        assert flags == {t: (True, True) for t in SCOPED}

        # a cross-brand link that already exists at 0038 makes the upgrade fail closed (nothing applied)
        _alembic("downgrade", PREV)
        with admin_engine.begin() as c:
            bad_c, bad_s = _competitor(c, T1, B1, "x"), _source(c, T1, B2, "x")
            c.execute(text("INSERT INTO competitor_sources (competitor_id, source_id) VALUES (:c, :s)"),
                      {"c": bad_c, "s": bad_s})
        with pytest.raises(Exception, match="cross-brand link"):
            _alembic("upgrade", HEAD)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.begin() as c:  # the failed upgrade rolled back whole: FORCE was never left lifted
            assert _rls_flags(c) == {"competitors": (True, True), "research_sources": (True, True),
                                     "competitor_sources": (False, False)}
            c.execute(text("DELETE FROM competitor_sources WHERE competitor_id = :c"), {"c": bad_c})
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.connect() as c:  # forced RLS and both composite keys are back after the round trip
        rls = _rls_flags(c)
        fks = {r[0] for r in c.execute(text(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'competitor_sources'::regclass AND contype = 'f'"))}
        nulls = c.execute(text("SELECT count(*) FROM competitor_sources WHERE tenant_id IS NULL OR brand_id IS NULL"))
    assert rls == {t: (True, True) for t in SCOPED}
    assert {"competitor_sources_competitor_scope_fkey", "competitor_sources_source_scope_fkey"} <= fks
    assert nulls.scalar_one() == 0


# ---- forced RLS for the application role -----------------------------------------------------------------------------
def test_app_role_sees_and_writes_only_its_own_brand_links(db, admin_engine):
    with admin_engine.begin() as c:
        cid, sid = _competitor(c, T1, B1, "rls"), _source(c, T1, B1, "rls")
        c.execute(text("INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) "
                       "VALUES (:c, :s, :t, :b)"), {"c": cid, "s": sid, "t": T1, "b": B1})
    q = text("SELECT count(*) FROM competitor_sources WHERE competitor_id = :c")
    with db.scoped(T1, B1) as conn:
        assert conn.execute(q, {"c": cid}).scalar_one() == 1
    with db.scoped(T1, B2) as conn:  # same tenant, other brand
        assert conn.execute(q, {"c": cid}).scalar_one() == 0
    with db.scoped(T2, B3) as conn:  # other tenant
        assert conn.execute(q, {"c": cid}).scalar_one() == 0
    with db.scoped(T1, None) as conn:  # tenant-wide session without a brand: brand policy shows nothing
        assert conn.execute(q, {"c": cid}).scalar_one() == 0
    with pytest.raises(DBAPIError):  # WITH CHECK: a B2 session cannot write a B1 link
        with db.scoped(T1, B2) as conn:
            sid2 = conn.execute(text("INSERT INTO research_sources (tenant_id, brand_id, source_type, name) "
                                     "VALUES (:t, :b, 'manual_entry', :n) RETURNING source_id"),
                                {"t": T1, "b": B2, "n": f"m40r-0039-wc-{uuid.uuid4().hex[:8]}"}).scalar_one()
            conn.execute(text("INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) "
                              "VALUES (:c, :s, :t, :b)"), {"c": cid, "s": sid2, "t": T1, "b": B1})


def test_composite_keys_refuse_mixed_scope_even_for_the_owner(admin_engine):
    with admin_engine.begin() as c:
        cid, sid = _competitor(c, T1, B1, "fk"), _source(c, T1, B2, "fk")
    for scope in ((T1, B1), (T1, B2)):  # neither the competitor's nor the source's scope can label a mixed link
        with pytest.raises(IntegrityError):
            with admin_engine.begin() as c:
                c.execute(text("INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) "
                               "VALUES (:c, :s, :t, :b)"), {"c": cid, "s": sid, "t": scope[0], "b": scope[1]})


# ---- API authorization -----------------------------------------------------------------------------------------------
def _api_competitor(client, k: str, brand: str) -> str:
    r = client.post(f"{I}/competitors", headers=H(k), params={"brand_id": brand},
                    json={"name": f"m40r-0039-api-{uuid.uuid4().hex[:8]}"})
    assert r.status_code == 201, r.text
    return str(r.json()["competitor_id"])


@pytest.mark.parametrize("k,brand", [("a2", B2), ("b3", B3)], ids=["same-tenant-other-brand", "other-tenant"])
def test_api_refuses_linking_a_competitor_outside_the_callers_brand(client, admin_engine, k, brand):
    cid = _api_competitor(client, "a1", B1)
    name = f"m40r-0039-cross-{uuid.uuid4().hex[:8]}"
    r = client.post(f"{I}/sources", headers=H(k), params={"brand_id": brand},
                    json={"source_type": "manual_entry", "name": name, "competitor_ids": [cid]})
    assert r.status_code == 404, r.text
    assert client.get(f"{I}/competitors/{cid}", headers=H(k), params={"brand_id": brand}).status_code == 404
    with admin_engine.connect() as c:  # nothing written: neither the source nor a link
        assert c.execute(text("SELECT count(*) FROM research_sources WHERE name = :n"), {"n": name}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM competitor_sources WHERE competitor_id = :c"),
                         {"c": cid}).scalar_one() == 0


def test_api_refuses_a_brand_claim_outside_the_principal(client):
    # a B1 principal claiming B2 (or another tenant's brand) in the query is refused, never re-scoped
    for brand in (B2, B3):
        r = client.get(f"{I}/competitors", headers=H("a1"), params={"brand_id": brand})
        assert r.status_code in (403, 404), (brand, r.status_code, r.text)
