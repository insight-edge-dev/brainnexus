"""Migration 0040 (Intelligence Hub collection pipeline) verified on data (Mission 40 recovery PA).

Throwaway database only (``./dev.sh test backend``). Covers what the empty-schema round trip of
``scripts/validate_migrations.py`` cannot: constraints on real rows (permission basis, dedup, composite same-scope
keys, raw evidence immutability for the application role), forced RLS on ``research_raw_evidence``, and a downgrade
with rows that use 0040-only values (mapped onto 0038 values, originals kept in ``metadata``, FORCE restored).
Every row belongs to a brand created for this module; ``finally`` always returns the database to head.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import B1, T1, T2

PREV, HEAD = "0039_competitor_sources_rls", "0040_intelligence_collection"
TIP = SCHEMA_REVISION  # Mission 41: the chain continues past 0040; the suite runs at the tip
BR, BR_OTHER = "m40r-0040-brand", "m40r-0040-other"


def _alembic(direction: str, rev: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    getattr(command, direction)(cfg, rev)


@pytest.fixture(scope="module")
def brands(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t1, 'Brand M40R 0040 (migration tests)'), "
                       "(:b, :t2, 'Brand M40R 0040 other tenant (migration tests)') ON CONFLICT DO NOTHING"),
                  {"a": BR, "b": BR_OTHER, "t1": T1, "t2": T2})
    return BR, BR_OTHER


def _one(conn, sql: str, /, **kw):
    return conn.execute(text(sql), kw).scalar_one()


def _rows(c, tag: str) -> dict[str, str]:
    """A YouTube and a WhatsApp source (fixture), a website (manual), one run, one raw payload and one video item."""
    yt = str(_one(c, "INSERT INTO research_sources (tenant_id, brand_id, source_type, name, collector, "
                     "permission_basis) VALUES (:t, :b, 'youtube_channel', :n, 'fixture', 'public_api_terms') "
                     "RETURNING source_id", t=T1, b=BR, n=f"0040-yt-{tag}"))
    wa = str(_one(c, "INSERT INTO research_sources (tenant_id, brand_id, source_type, name, collector, "
                     "permission_basis) VALUES (:t, :b, 'whatsapp_channel', :n, 'fixture', 'client_supplied') "
                     "RETURNING source_id", t=T1, b=BR, n=f"0040-wa-{tag}"))
    web = str(_one(c, "INSERT INTO research_sources (tenant_id, brand_id, source_type, name) "
                      "VALUES (:t, :b, 'website', :n) RETURNING source_id", t=T1, b=BR, n=f"0040-web-{tag}"))
    run = str(_one(c, "INSERT INTO research_collections (tenant_id, brand_id, source_id, status, mode, trigger, "
                      "collector, new_count, idempotency_key) VALUES (:t, :b, :s, 'completed', 'backfill', 'api', "
                      "'fixture', 1, :k) RETURNING collection_id", t=T1, b=BR, s=yt, k=f"0040-{tag}"))
    payload = '{"kind": "youtube#video", "id": "fixture0040"}'
    raw = str(_one(c, "INSERT INTO research_raw_evidence (tenant_id, brand_id, source_id, collection_id, collector, "
                      "content_type, payload, payload_sha256, external_ref) VALUES (:t, :b, :s, :c, 'fixture', "
                      "'application/json', :p, :h, 'youtube:video:fixture0040') RETURNING raw_evidence_id",
                   t=T1, b=BR, s=yt, c=run, p=payload, h=hashlib.sha256(payload.encode()).hexdigest()))
    item = str(_one(c, "INSERT INTO research_items (tenant_id, brand_id, collection_id, source_id, item_type, title, "
                       "content_hash, raw_evidence_id, collected_at) VALUES (:t, :b, :c, :s, 'video', :ti, :h, :r, "
                       "now()) RETURNING item_id", t=T1, b=BR, c=run, s=yt, ti=f"0040 video {tag}", h="a" * 64, r=raw))
    return {"yt": yt, "wa": wa, "web": web, "run": run, "raw": raw, "item": item}


def test_constraints_hold_on_real_rows(admin_engine, brands):
    with admin_engine.begin() as c:
        r = _rows(c, uuid.uuid4().hex[:8])
    refused = [
        # a collected source needs a permission basis; an unknown collector or basis is refused
        ("INSERT INTO research_sources (tenant_id, brand_id, source_type, name, collector) "
         "VALUES (:t, :b, 'rss_feed', 'x', 'fixture')", {}),
        ("INSERT INTO research_sources (tenant_id, brand_id, source_type, name, collector, permission_basis) "
         "VALUES (:t, :b, 'rss_feed', 'x', 'scraper', 'licensed')", {}),
        ("INSERT INTO research_sources (tenant_id, brand_id, source_type, name, permission_basis) "
         "VALUES (:t, :b, 'rss_feed', 'x', 'because')", {}),
        ("INSERT INTO research_sources (tenant_id, brand_id, source_type, name, backfill_days) "
         "VALUES (:t, :b, 'rss_feed', 'x', 91)", {}),
        # the same content twice for one source (dedup key)
        ("INSERT INTO research_items (tenant_id, brand_id, source_id, item_type, title, content_hash) "
         "VALUES (:t, :b, :s, 'video', 'again', :h)", {"s": r["yt"], "h": "a" * 64}),
        # raw evidence and items may only reference rows of their own tenant and brand (composite keys)
        ("INSERT INTO research_raw_evidence (tenant_id, brand_id, source_id, collection_id, collector, content_type, "
         "payload, payload_sha256) VALUES (:t2, :b2, :s, :c, 'fixture', 'text/plain', 'x', :h)",
         {"s": r["yt"], "c": r["run"], "h": "b" * 64}),
        ("INSERT INTO research_items (tenant_id, brand_id, source_id, item_type, title) "
         "VALUES (:t, :b1, :s, 'article', 'cross-brand')", {"s": r["yt"]}),
        ("INSERT INTO research_items (tenant_id, brand_id, collection_id, item_type, title) "
         "VALUES (:t2, :b2, :c, 'article', 'cross-tenant')", {"c": r["run"]}),
        # a payload hash must be a sha256 hex digest
        ("INSERT INTO research_raw_evidence (tenant_id, brand_id, source_id, collection_id, collector, content_type, "
         "payload, payload_sha256) VALUES (:t, :b, :s, :c, 'fixture', 'text/plain', 'x', 'nothex')",
         {"s": r["yt"], "c": r["run"]}),
    ]
    for sql, kw in refused:
        with pytest.raises(IntegrityError):
            with admin_engine.begin() as c:
                c.execute(text(sql), {"t": T1, "b": BR, "t2": T2, "b2": BR_OTHER, "b1": B1, **kw})
    # deleting the raw payload (retention) keeps the item and clears only its evidence link
    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM research_raw_evidence WHERE raw_evidence_id = :r"), {"r": r["raw"]})
        left = c.execute(text("SELECT tenant_id, brand_id, raw_evidence_id FROM research_items WHERE item_id = :i"),
                         {"i": r["item"]}).one()
    assert tuple(left) == (T1, BR, None)


def test_raw_evidence_has_forced_rls_and_is_immutable_for_the_app_role(db, admin_engine, brands):
    with admin_engine.begin() as c:
        r = _rows(c, uuid.uuid4().hex[:8])
        flags = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                               "WHERE relname = 'research_raw_evidence' AND relkind = 'r'")).one()
    assert tuple(flags) == (True, True)
    q = text("SELECT count(*) FROM research_raw_evidence WHERE raw_evidence_id = :r")
    with db.scoped(T1, BR) as conn:
        assert conn.execute(q, {"r": r["raw"]}).scalar_one() == 1
    for scope in ((T1, B1), (T2, BR_OTHER), (T1, None)):
        with db.scoped(*scope) as conn:
            assert conn.execute(q, {"r": r["raw"]}).scalar_one() == 0
    with pytest.raises(DBAPIError):  # never updated: the payload stays exactly as received
        with db.scoped(T1, BR) as conn:
            conn.execute(text("UPDATE research_raw_evidence SET payload = 'changed' WHERE raw_evidence_id = :r"),
                         {"r": r["raw"]})
    with pytest.raises(DBAPIError):  # WITH CHECK: another brand's session cannot write this brand's evidence
        with db.scoped(T1, B1) as conn:
            conn.execute(text("INSERT INTO research_raw_evidence (tenant_id, brand_id, source_id, collection_id, "
                              "collector, content_type, payload, payload_sha256) VALUES (:t, :b, :s, :c, 'fixture', "
                              "'text/plain', 'x', :h)"), {"t": T1, "b": BR, "s": r["yt"], "c": r["run"], "h": "c" * 64})
    with db.scoped(T1, BR) as conn:  # retention may delete it
        assert conn.execute(text("DELETE FROM research_raw_evidence WHERE raw_evidence_id = :r"),
                            {"r": r["raw"]}).rowcount == 1


def test_downgrade_maps_new_values_with_real_rows_and_upgrade_restores(settings, admin_engine, downgradable, brands):
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.begin() as c:
        r = _rows(c, uuid.uuid4().hex[:8])
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('research_raw_evidence')")).scalar() is None
            src = {str(x[0]): (x[1], x[2]) for x in c.execute(text(
                "SELECT source_id, source_type, metadata->>'source_type_0040' FROM research_sources "
                "WHERE source_id IN (:a, :b, :w)"), {"a": r["yt"], "b": r["wa"], "w": r["web"]})}
            item = c.execute(text("SELECT item_type, metadata->>'item_type_0040' FROM research_items WHERE item_id=:i"),
                             {"i": r["item"]}).one()
            cols = {x[0] for x in c.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name IN ('research_sources', "
                "'research_items', 'research_collections')"))}
            flags = {x[0]: (x[1], x[2]) for x in c.execute(text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN "
                "('research_sources', 'research_items') AND relkind = 'r'"))}
        assert src == {r["yt"]: ("social_account", "youtube_channel"), r["wa"]: ("social_account", "whatsapp_channel"),
                       r["web"]: ("web_page", "website")}
        assert tuple(item) == ("social_post", "video")
        assert not cols & {"collector", "permission_basis", "content_hash", "raw_evidence_id", "new_count", "cursor"}
        assert flags == {"research_sources": (True, True), "research_items": (True, True)}  # FORCE restored
        _alembic("upgrade", HEAD)
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.connect() as c:
        back = c.execute(text("SELECT collector, permission_basis, cursor FROM research_sources WHERE source_id=:s"),
                         {"s": r["yt"]}).one()
        flags = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                               "WHERE relname = 'research_raw_evidence' AND relkind = 'r'")).one()
        pol = c.execute(text("SELECT count(*) FROM pg_policies WHERE tablename = 'research_raw_evidence' AND permissive = 'PERMISSIVE' AND policyname NOT LIKE 'privacy_erase_%'")).scalar_one()
    assert tuple(back) == ("manual", None, {})  # an existing row never gets an invented permission basis
    assert tuple(flags) == (True, True) and pol == 1
