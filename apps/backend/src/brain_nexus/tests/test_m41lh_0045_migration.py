"""Migration 0045 (RC4 governance records) verified on data (Mission 41 lane H; RC4 QA501-Q03-03 owner toggles, T15;
QA501-Q07-05 challenge/replay and QA501-Q09-02 self-heal isolation, T18; sandbox, pre-T00).

Throwaway database only (``./dev.sh test backend``). The round trip runs first (before any governance row of this
module exists), then the downgrade guard is proven with real rows (refused, rolled back whole, FORCE intact on both
tables), then the toggle table (append-only, forced RLS, checks, grants) and the learning-proposal guard rules (HELD
is final, a hold is written only by the move to HELD, a recheck only and always by the approval, the new identity
columns are immutable, a self-heal proposal has a ``system:`` proposer and no human identity, a ``system:`` actor
never approves, the verifier is never the proposer). ``finally`` always returns the database to head, and the module
removes its own tenants' rows when it ends (``drop_governance_rows``) so a later round trip in the same run can
downgrade.
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, HEAD = "0044_creative_production", "0045_rc4_governance"
TIP = SCHEMA_REVISION  # the suite starts and ends at the tip of the chain
TN, TN2 = "tenant-m41lh-mig", "tenant-m41lh-mig2"
BR, BR2 = "brand-m41lh-mig", "brand-m41lh-mig2"  # BR2 is a brand of TN2
NEW_COLS = ("base_proposal_id", "corrects_proposal_id", "origin", "lineage", "hold", "held_by", "held_at", "recheck")
CHECKS = ("learning_proposals_held_check", "learning_proposals_self_heal_check",
          "learning_proposals_no_system_approver_check", "learning_proposals_recheck_verifier_check")
HOLD = json.dumps({"stage": "replay", "reasons": [{"code": "STALE_BASE"}], "lineage": []})


def drop_governance_rows(engine, tenants: list[str]) -> None:
    """Test hygiene for the shared throwaway database: the 0045 downgrade refuses while toggle events, HELD or
    self-heal proposals or corrections exist (nothing is deleted by design), so a module that creates them removes
    its own tenants' rows when it ends (superuser, the append-only and guard triggers bypassed for this one
    transaction)."""
    with engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        if a.execute(text("SELECT to_regclass('owner_toggle_events')")).scalar() is not None:
            a.execute(text("DELETE FROM owner_toggle_events WHERE tenant_id = ANY(:t)"), {"t": list(tenants)})
        a.execute(text("DELETE FROM learning_proposals WHERE tenant_id = ANY(:t)"), {"t": list(tenants)})


@pytest.fixture(scope="module")
def scope_rows(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:a, 'Tenant M41 LH migration'), (:b, 'Tenant M41 LH migration 2')"
                       " ON CONFLICT DO NOTHING"), {"a": TN, "b": TN2})
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'Brand M41 LH mig'), (:b, :t2, 'Brand M41 LH mig 2')"
                       " ON CONFLICT DO NOTHING"), {"a": BR, "b": BR2, "t": TN, "t2": TN2})
    yield
    drop_governance_rows(admin_engine, [TN, TN2])


def _flags(c) -> dict[str, tuple[bool, bool]]:
    return {r[0]: (r[1], r[2]) for r in c.execute(text(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN"
        " ('owner_toggle_events', 'learning_proposals') AND relkind = 'r'"))}


def _cols(c) -> set[str]:
    return {r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns"
                                         " WHERE table_name = 'learning_proposals'"))}


def _status_check(c) -> str:
    return c.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                          " WHERE conname = 'learning_proposals_status_check'")).scalar_one()


def _event(c, *, tenant: str = TN, brand: str | None = None, kind: str = "all", key: str = "*",
           human: bool = True, idem: str | None = None) -> str:
    eid = str(uuid.uuid4())
    c.execute(text(
        "INSERT INTO owner_toggle_events (event_id, tenant_id, brand_id, scope_kind, scope_key, requested, reason,"
        " actor_id, actor_human, idempotency_key, request_sha256) VALUES (:e, :t, :b, :k, :sk, 'OFF',"
        " 'migration test toggle', 'm41lh-mig-admin', :h, :i, :sha)"),
        {"e": eid, "t": tenant, "b": brand, "k": kind, "sk": key, "h": human,
         "i": idem or f"m41lh-mig-{uuid.uuid4()}", "sha": "a" * 64})
    return eid


def _proposal(c, *, origin: str = "human", by: str = "m41lh-mig-editor", user: str | None = None,
              status: str = "PROPOSED", evaluated: bool = False) -> str:
    return str(c.execute(text(
        "INSERT INTO learning_proposals (tenant_id, scope_level, brand_id, kind, target_key, version, payload,"
        " payload_sha256, rationale, status, proposed_by, proposed_by_user, origin, evaluation, evaluated_at)"
        " VALUES (:t, 'brand', :b, 'strategy', :tk, 1, '{}'::jsonb, :h, 'migration test', :st, :by, :u, :o,"
        " CASE WHEN :ev THEN '{\"replay_sha256\": \"x\"}'::jsonb END, CASE WHEN :ev THEN now() END)"
        " RETURNING proposal_id"),
        {"t": TN, "b": BR, "tk": f"strategy:m41lh{uuid.uuid4().hex[:12]}", "h": "b" * 64, "st": status, "by": by,
         "u": user, "o": origin, "ev": evaluated}).scalar_one())


def _refused(admin_engine, sql: str, match: str, **kw) -> None:
    with pytest.raises(DBAPIError, match=match):
        with admin_engine.begin() as c:
            c.execute(text(sql), kw)


# ---- 1. round trip first, then the downgrade guard --------------------------------------------------------------
def test_round_trip_then_downgrade_refused_while_governance_rows_exist(settings, admin_engine, downgradable, scope_rows):
    assert bootstrap.current_revision(settings) == TIP
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('owner_toggle_events')")).scalar() is None
            assert not set(NEW_COLS) & _cols(c) and "HELD" not in _status_check(c)
            assert _flags(c) == {"learning_proposals": (True, True)}  # FORCE restored after the guard query
            assert c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = ANY(:n)"),
                             {"n": list(CHECKS)}).scalar_one() == 0
            assert "HELD" not in c.execute(text("SELECT prosrc FROM pg_proc WHERE proname ="
                                                " 'learning_proposals_guard'")).scalar_one()  # the 0043 guard
        _alembic("upgrade", HEAD)
        with admin_engine.connect() as c:
            assert _flags(c) == {"owner_toggle_events": (True, True), "learning_proposals": (True, True)}
            assert set(NEW_COLS) <= _cols(c) and "'HELD'" in _status_check(c)
            assert {r[0] for r in c.execute(text("SELECT policyname FROM pg_policies WHERE tablename ="
                                                 " 'owner_toggle_events'"))} == {"owner_toggle_events_tenant"}
            assert c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = ANY(:n)"),
                             {"n": list(CHECKS)}).scalar_one() == len(CHECKS)
            assert {r[0] for r in c.execute(text(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = 'owner_toggle_events'::regclass AND NOT tgisinternal"
            ))} == {"owner_toggle_events_append_only", "owner_toggle_events_no_truncate",
                    "owner_toggle_events_brand_of_tenant"}
            role = settings.db.app_role
            privs = {p: c.execute(text("SELECT has_table_privilege(:r, 'owner_toggle_events', :p)"),
                                  {"r": role, "p": p}).scalar_one()
                     for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")}
            assert privs == {"SELECT": True, "INSERT": True, "UPDATE": False, "DELETE": False, "TRUNCATE": False}
        with admin_engine.begin() as c:  # a toggle event now exists: the downgrade must refuse, whole
            eid = _event(c)
        with pytest.raises(Exception, match="RC4_GOVERNANCE_ROWS_PRESENT"):
            _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == HEAD
        with admin_engine.connect() as c:
            assert _flags(c) == {"owner_toggle_events": (True, True), "learning_proposals": (True, True)}
            assert c.execute(text("SELECT count(*) FROM owner_toggle_events WHERE event_id = :e"),
                             {"e": eid}).scalar_one() == 1  # nothing deleted
        drop_governance_rows(admin_engine, [TN])
        with admin_engine.begin() as c:  # a self-heal proposal alone also blocks the downgrade
            pid = _proposal(c, origin="self_heal", by="system:self-heal")
        with pytest.raises(Exception, match="RC4_GOVERNANCE_ROWS_PRESENT"):
            _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == HEAD
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT origin FROM learning_proposals WHERE proposal_id = :p"),
                             {"p": pid}).scalar_one() == "self_heal"
    finally:
        drop_governance_rows(admin_engine, [TN, TN2])
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP


# ---- 2. owner toggle events: append-only, forced RLS, checks ------------------------------------------------------
def test_toggle_events_are_append_only_tenant_scoped_and_checked(db, admin_engine, scope_rows):
    with db.scoped(TN) as conn:  # the app role inserts in its own tenant
        eid = _event(conn, brand=BR, kind="provider", key="openai")
    with db.scoped(TN) as conn:
        assert conn.execute(text("SELECT count(*) FROM owner_toggle_events WHERE event_id = :e"),
                            {"e": eid}).scalar_one() == 1
    with db.scoped(TN2) as conn:  # another tenant never sees it
        assert conn.execute(text("SELECT count(*) FROM owner_toggle_events WHERE event_id = :e"),
                            {"e": eid}).scalar_one() == 0
    with pytest.raises(DBAPIError) as e:  # WITH CHECK: never into another tenant
        with db.scoped(TN) as conn:
            _event(conn, tenant=TN2)
    assert e.value.orig.sqlstate == "42501"
    for sql in ("UPDATE owner_toggle_events SET requested = 'ON' WHERE event_id = :e",
                "DELETE FROM owner_toggle_events WHERE event_id = :e"):
        with pytest.raises(DBAPIError) as e:  # the app role has no UPDATE / DELETE at all
            with db.scoped(TN) as conn:
                conn.execute(text(sql), {"e": eid})
        assert e.value.orig.sqlstate == "42501", sql
        _refused(admin_engine, sql, "append-only table owner_toggle_events", e=eid)  # not even the owner
    _refused(admin_engine, "TRUNCATE owner_toggle_events", "append-only table owner_toggle_events")
    bad = ({"human": False}, {"kind": "all", "key": "openai"}, {"kind": "provider", "key": "Bad Key"},
           {"kind": "everything"})
    for kw in bad:
        with pytest.raises(DBAPIError) as e:
            with admin_engine.begin() as c:
                _event(c, **kw)
        assert e.value.orig.sqlstate == "23514", kw
    with pytest.raises(DBAPIError) as e:  # a brand of another tenant is never attached
        with admin_engine.begin() as c:
            _event(c, brand=BR2)
    assert e.value.orig.sqlstate == "23503"
    idem = f"m41lh-mig-{uuid.uuid4()}"
    with admin_engine.begin() as c:
        _event(c, idem=idem)
    with pytest.raises(DBAPIError) as e:  # one event per (client, Idempotency-Key)
        with admin_engine.begin() as c:
            _event(c, idem=idem)
    assert e.value.orig.sqlstate == "23505"


# ---- 3. change control on learning proposals: the guard and the checks --------------------------------------------
def test_held_is_final_and_hold_and_recheck_are_written_only_by_their_transition(admin_engine, scope_rows):
    with admin_engine.begin() as c:
        pid = _proposal(c, status="EVALUATED", evaluated=True)
    upd = "UPDATE learning_proposals SET {} WHERE proposal_id = :p"
    imm = "a learning proposal version is immutable"
    for sets in ("base_proposal_id = proposal_id", "corrects_proposal_id = proposal_id", "origin = 'memory'",
                 "lineage = '[{\"kind\": \"memory_item\"}]'::jsonb"):
        _refused(admin_engine, upd.format(sets), imm, p=pid)
    _refused(admin_engine, upd.format("hold = CAST(:h AS jsonb)"), "a hold is recorded only by the transition to HELD",
             p=pid, h=HOLD)  # EVALUATED -> EVALUATED cannot write a hold
    _refused(admin_engine, upd.format("recheck = '{\"verifier\": \"x\"}'::jsonb"),
             "a recheck is recorded only by the approval", p=pid)
    _refused(admin_engine, upd.format("status = 'HELD'"), "learning_proposals_held_check", p=pid)  # needs a hold
    _refused(admin_engine, upd.format("status = 'APPROVED', approved_by = 'm41lh-mig-approver', approved_at = now()"),
             "an approval needs its independent recheck record", p=pid)
    _refused(admin_engine, upd.format("status = 'APPROVED', approved_by = 'm41lh-mig-approver', approved_at = now(),"
                                      " recheck = '{\"verifier\": \"m41lh-mig-editor\"}'::jsonb"),
             "learning_proposals_recheck_verifier_check", p=pid)  # the verifier is never the proposer
    _refused(admin_engine, upd.format("status = 'APPROVED', approved_by = 'system:self-heal', approved_at = now(),"
                                      " recheck = '{\"verifier\": \"system:self-heal\"}'::jsonb"),
             "learning_proposals_no_system_approver_check", p=pid)  # a system actor never approves
    with admin_engine.begin() as c:  # a valid hold
        c.execute(text(upd.format("status = 'HELD', hold = CAST(:h AS jsonb), held_by = 'm41lh-mig-approver',"
                                  " held_at = now()")), {"p": pid, "h": HOLD})
    for sets in ("status = 'EVALUATED'", "status = 'REJECTED', rejected_by = 'x', rejected_at = now()",
                 "status = 'APPROVED', approved_by = 'y', approved_at = now(), recheck = '{\"verifier\": \"y\"}'::jsonb",
                 "hold = '{\"stage\": \"rewritten\"}'::jsonb", "held_by = 'someone else'"):
        _refused(admin_engine, upd.format(sets), "learning proposal", p=pid)  # HELD is final, never rewritten
    with admin_engine.connect() as c:
        st = c.execute(text("SELECT status, hold, held_by FROM learning_proposals WHERE proposal_id = :p"),
                       {"p": pid}).one()
    assert (st[0], st[1], st[2]) == ("HELD", json.loads(HOLD), "m41lh-mig-approver")
    with admin_engine.begin() as c:  # a valid independent approval writes its recheck, exactly once
        ok = _proposal(c, status="EVALUATED", evaluated=True)
        c.execute(text(upd.format("status = 'APPROVED', approved_by = 'm41lh-mig-approver', approved_at = now(),"
                                  " recheck = '{\"verifier\": \"m41lh-mig-approver\"}'::jsonb")), {"p": ok})
    _refused(admin_engine, upd.format("recheck = '{\"verifier\": \"z\"}'::jsonb"), "learning proposal", p=ok)


def test_self_heal_rows_have_a_system_proposer_and_no_human_identity(db, admin_engine, scope_rows):
    for kw in ({"by": "m41lh-mig-editor"}, {"by": "system:self-heal", "user": "a-human"}):
        with pytest.raises(DBAPIError, match="learning_proposals_self_heal_check"):
            with admin_engine.begin() as c:
                _proposal(c, origin="self_heal", **kw)
    with db.scoped(TN, BR) as conn:  # the app role writes a self-heal proposal inside its own brand scope only
        pid = _proposal(conn, origin="self_heal", by="system:self-heal")
    with db.scoped(TN2, BR2) as conn:
        assert conn.execute(text("SELECT count(*) FROM learning_proposals WHERE proposal_id = :p"),
                            {"p": pid}).scalar_one() == 0
    with pytest.raises(DBAPIError) as e:
        with admin_engine.begin() as c:
            _proposal(c, origin="automatic")
    assert e.value.orig.sqlstate == "23514"
