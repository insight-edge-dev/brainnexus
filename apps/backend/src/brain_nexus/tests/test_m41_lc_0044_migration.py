"""Migration 0044 (creative production records; drafted as 0043, renumbered at the central merge) verified on data (Mission 41 lane C, operator-approved beyond RC4).

Throwaway database only (``./dev.sh test backend``). The round trip runs first (before any creative row exists), then
the downgrade guard is proven with a real brief row (refused, rolled back whole, FORCE intact), then the constraints,
forced RLS and the append-only history. ``finally`` always returns the database to head, and the module removes its
own tenant's creative rows when it ends (``drop_creative_rows``) so a later round trip in the same run can downgrade.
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

PREV, HEAD = "0043_category_intelligence", "0044_creative_production"
TIP = SCHEMA_REVISION  # the suite starts and ends at the tip of the chain
TN, BR, BR2 = "tenant-m41lc-mig", "brand-m41lc-mig", "brand-m41lc-mig2"
TABLES = ("creative_briefs", "creative_dna_profiles", "creative_qc_reports")


def drop_creative_rows(engine, tenants: list[str]) -> None:
    """Test hygiene for the shared throwaway database: the 0044 downgrade refuses while creative rows exist (nothing
    is deleted by design), so a module that creates them removes its own tenants' rows when it ends (children first;
    superuser, the append-only triggers bypassed for this one transaction)."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        if c.execute(text("SELECT to_regclass('creative_qc_reports')")).scalar() is not None:
            for table in ("creative_qc_reports", "creative_dna_profiles", "creative_briefs"):
                c.execute(text(f"DELETE FROM {table} WHERE tenant_id = ANY(:t)"), {"t": list(tenants)})
        c.execute(text("DELETE FROM media_jobs WHERE tenant_id = ANY(:t) AND job_type = 'creative_render'"),
                  {"t": list(tenants)})


@pytest.fixture(scope="module")
def scope_rows(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant M41 LC migration') ON CONFLICT DO NOTHING"), {"t": TN})
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'Brand M41 LC mig'), (:b, :t, 'Brand M41 LC mig 2') "
                       "ON CONFLICT DO NOTHING"), {"a": BR, "b": BR2, "t": TN})
    yield TN, BR, BR2
    drop_creative_rows(admin_engine, [TN])


def _flags(c) -> dict[str, tuple[bool, bool]]:
    return {r[0]: (r[1], r[2]) for r in c.execute(text(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN "
        "('media_jobs', 'creative_briefs', 'creative_dna_profiles', 'creative_qc_reports') AND relkind = 'r'"))}


def _job_check(c) -> str:
    return c.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                          "WHERE conname = 'media_jobs_job_type_check'")).scalar_one()


def _brief(c, *, brand: str = BR, status: str = "BRIEF_READY_PENDING_HUMAN_REVIEW", effect: str = "NONE") -> str:
    bid = "bf-" + uuid.uuid4().hex[:16]
    body = {"schema_id": "bn.creative_brief.v2", "brief_id": bid, "synthetic": True}
    c.execute(text(
        "INSERT INTO creative_briefs (brief_id, tenant_id, brand_id, batch_id, slot, format_key, platform, topic_key,"
        " layout_family, brief, brief_sha256, status, approval_effect, synthetic, created_by) VALUES (:id, :t, :b,"
        " :bt, 0, 'social_static', 'whatsapp', 'sip_compounding', 'data_hero', CAST(:j AS jsonb), :sha, :st, :ef,"
        " true, 'm41-lc-test')"),
        {"id": bid, "t": TN, "b": brand, "bt": "bt-" + "0" * 16, "j": json.dumps(body),
         "sha": hashlib.sha256(json.dumps(body).encode()).hexdigest(), "st": status, "ef": effect})
    return bid


def _qc(c, bid: str, *, brand: str = BR, verdict: str = "HELD", acceptance: str = "NOT_ACCEPTED") -> str:
    rid = "qc-" + uuid.uuid4().hex[:16]
    c.execute(text(
        "INSERT INTO creative_qc_reports (report_id, tenant_id, brand_id, brief_id, verdict, score, attempts, report,"
        " report_sha256, human_acceptance, synthetic, created_by) VALUES (:id, :t, :b, :bid, :v, 50, 1,"
        " CAST('{}' AS jsonb), :sha, :acc, true, 'm41-lc-test')"),
        {"id": rid, "t": TN, "b": brand, "bid": bid, "v": verdict, "sha": "a" * 64, "acc": acceptance})
    return rid


def _source(c, brand: str = BR) -> str:
    sid = str(uuid.uuid4())
    c.execute(text("INSERT INTO research_sources (source_id, tenant_id, brand_id, source_type, name, collector,"
                   " permission_basis) VALUES (:s, :t, :b, 'manual_entry', 'M41 LC reference', 'manual',"
                   " 'client_supplied')"), {"s": sid, "t": TN, "b": brand})
    return sid


def _dna(c, sid: str, *, brand: str = BR) -> str:
    pid = "dna-" + uuid.uuid4().hex[:16]
    c.execute(text(
        "INSERT INTO creative_dna_profiles (profile_id, tenant_id, brand_id, source_id, reference_id,"
        " permission_basis, analyzer, insights, provenance, analysis_sha256, synthetic, created_by) VALUES (:p, :t,"
        " :b, :s, :r, 'client_supplied', 'bn.creative_dna.v1', CAST('{}' AS jsonb), CAST('{}' AS jsonb), :sha,"
        " true, 'm41-lc-test')"),
        {"p": pid, "t": TN, "b": brand, "s": sid, "r": f"research:{uuid.uuid4()}", "sha": uuid.uuid4().hex * 2})
    return pid


def test_round_trip_then_downgrade_refused_while_creative_rows_exist(settings, admin_engine, downgradable, scope_rows):
    assert bootstrap.current_revision(settings) == TIP
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert all(c.execute(text(f"SELECT to_regclass('{t}')")).scalar() is None for t in TABLES)
            assert _flags(c) == {"media_jobs": (True, True)}  # FORCE restored after the guard
            assert "creative_render" not in _job_check(c) and "delivery_transcode" in _job_check(c)
        _alembic("upgrade", HEAD)
        with admin_engine.connect() as c:
            assert _flags(c) == {t: (True, True) for t in ("media_jobs", *TABLES)}
            assert "creative_render" in _job_check(c) and "production_render" in _job_check(c)
            pols = {r[0] for r in c.execute(text("SELECT policyname FROM pg_policies WHERE tablename = ANY(:t)"),
                                            {"t": list(TABLES)})}
            assert pols == {f"{t}_brand" for t in TABLES}
        with admin_engine.begin() as c:  # a creative row now exists: the downgrade must refuse, whole
            bid = _brief(c)
        with pytest.raises(Exception, match="CREATIVE_ROWS_PRESENT"):
            _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == HEAD
        with admin_engine.connect() as c:
            assert _flags(c) == {t: (True, True) for t in ("media_jobs", *TABLES)}
            assert c.execute(text("SELECT count(*) FROM creative_briefs WHERE brief_id = :b"),
                             {"b": bid}).scalar_one() == 1
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP


def test_checks_keep_briefs_and_qc_from_approving_anything(admin_engine, scope_rows):
    for kw in ({"status": "APPROVED"}, {"effect": "APPROVES_PUBLICATION"}):
        with pytest.raises(DBAPIError, match="creative_briefs_(status|approval_effect)_check"):
            with admin_engine.begin() as c:
                _brief(c, **kw)
    with admin_engine.begin() as c:
        bid = _brief(c)
    with pytest.raises(DBAPIError, match="creative_qc_reports_human_acceptance_check"):
        with admin_engine.begin() as c:  # commercial acceptance is never recorded here
            _qc(c, bid, acceptance="ACCEPTED")
    with pytest.raises(DBAPIError, match="creative_qc_reports_verdict_check"):
        with admin_engine.begin() as c:
            _qc(c, bid, verdict="COMMERCIALLY_ACCEPTED")
    with pytest.raises(DBAPIError, match="foreign key"):  # a report cites a brief of its own brand only
        with admin_engine.begin() as c:
            _qc(c, bid, brand=BR2)
    with admin_engine.begin() as c:
        _qc(c, bid, verdict="QC_PASSED_PENDING_HUMAN_REVIEW")


def test_dna_profiles_cite_a_source_of_the_same_brand_and_history_is_append_only(db, admin_engine, scope_rows):
    with admin_engine.begin() as c:
        sid = _source(c)
        other = _source(c, BR2)
        pid = _dna(c, sid)
    with pytest.raises(DBAPIError, match="foreign key"):
        with admin_engine.begin() as c:  # the other brand's source cannot be cited
            _dna(c, other, brand=BR)
    for sql in ("UPDATE creative_dna_profiles SET analyzer = 'x' WHERE profile_id = :p",
                "DELETE FROM creative_dna_profiles WHERE profile_id = :p"):
        with pytest.raises(DBAPIError, match="append-only table creative_dna_profiles"):
            with admin_engine.begin() as c:
                c.execute(text(sql), {"p": pid})
    with db.scoped(TN, BR) as conn:  # forced RLS: visible in its brand only
        assert conn.execute(text("SELECT count(*) FROM creative_dna_profiles WHERE profile_id = :p"),
                            {"p": pid}).scalar_one() == 1
    with db.scoped(TN, BR2) as conn:
        assert conn.execute(text("SELECT count(*) FROM creative_dna_profiles WHERE profile_id = :p"),
                            {"p": pid}).scalar_one() == 0
    with pytest.raises(DBAPIError):  # the app role cannot write into another brand's scope
        with db.scoped(TN, BR2) as conn:
            _brief(conn, brand=BR)
    with pytest.raises(DBAPIError):
        with db.scoped(TN, BR) as conn:
            conn.execute(text("DELETE FROM creative_dna_profiles WHERE profile_id = :p"), {"p": pid})
    with db.scoped(TN, BR) as conn:  # the app role can insert in its own scope
        bid = _brief(conn)
    with db.scoped(TN, BR) as conn:
        assert conn.execute(text("SELECT count(*) FROM creative_briefs WHERE brief_id = :b"),
                            {"b": bid}).scalar_one() == 1
