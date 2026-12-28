"""Mission 41 lane A: migration 0042 (``content_revisions``; numbered 0041 in the lane, renumbered at the central merge) on real rows (throwaway DB via ``./dev.sh test backend``).

* ENABLE + FORCE RLS with the brand policy: a row is visible only under its own tenant AND brand claim;
* composite (id, tenant, brand) foreign keys: a revision can only name a production run of the SAME tenant and brand
  (FK checks bypass RLS, so this is the only thing that stops a cross-tenant reference);
* append-only (no UPDATE / DELETE grant for the application role; the trigger refuses even the owner);
* the CHECKs (a regeneration names its new run, a revision request carries feedback) and the idempotency key;
* downgrade drops the table and the unique constraint and keeps ``brain_executions``; upgrade restores both.
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import T1, T2

PREV, HEAD = "0041_cloudinary_media_store", "0042_content_items"
TIP = SCHEMA_REVISION
BA, BA2, BB = "m41-0041-a", "m41-0041-a2", "m41-0041-b"


def _alembic(direction: str, rev: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    getattr(command, direction)(cfg, rev)


@pytest.fixture(scope="module")
def brands(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t1, 'M41 0041 brand A'), (:a2, :t1, 'M41 0041 brand A2'),"
                       " (:b, :t2, 'M41 0041 brand B') ON CONFLICT DO NOTHING"),
                  {"a": BA, "a2": BA2, "b": BB, "t1": T1, "t2": T2})
    return BA, BA2, BB


def _run(c, tenant: str, brand: str) -> uuid.UUID:
    eid = uuid.uuid4()
    c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id,"
                   " idempotency_key, request_sha256, temporal_workflow_id, status, objective) VALUES"
                   " (:e, :t, :b, 'm41-author', :e, :k, :h, :w, 'RUNNING', CAST(:o AS jsonb))"),
              {"e": eid, "t": tenant, "b": brand, "k": f"production-b9c:m41-{eid}", "h": "0" * 64, "w": f"wf-{eid}",
               "o": json.dumps({"kind": "production_run_b9c", "pipeline": "whatsapp", "topic": "m41 migration"})})
    return eid


def _ins(conn, *, tenant: str, brand: str, src: uuid.UUID, kind: str = "revision_requested",
         new: uuid.UUID | None = None, feedback: str | None = "tighten the hook", cid: str | None = None) -> uuid.UUID:
    rid = uuid.uuid4()
    conn.execute(text("INSERT INTO content_revisions (revision_id, tenant_id, brand_id, content_id, kind,"
                      " source_run_id, source_version, new_run_id, feedback, requested_by, requested_human)"
                      " VALUES (:r, :t, :b, :c,"
                      " :k, :s, 1, :n, :f, 'm41-reviewer', true)"),
                 {"r": rid, "t": tenant, "b": brand, "c": cid or f"pr-{src}", "k": kind, "s": src, "n": new,
                  "f": feedback})
    return rid


def test_at_tip_the_table_has_forced_rls_a_brand_policy_and_least_privilege(settings, admin_engine, brands):
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.connect() as c:
        rls = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname ="
                             " 'content_revisions' AND relkind = 'r'")).one()
        pol = c.execute(text("SELECT qual, with_check FROM pg_policies WHERE tablename = 'content_revisions' AND"
                             " permissive = 'PERMISSIVE' AND policyname NOT LIKE 'privacy_erase_%'")).all()
        grants = {r[0] for r in c.execute(text(
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE table_name = 'content_revisions'"
            " AND grantee = :r"), {"r": settings.db.app_role})}
        con = c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = 'brain_executions_id_scope_key'"
                             )).scalar_one()
    assert tuple(rls) == (True, True)
    assert len(pol) == 1 and all("app.tenant_id" in q and "app.brand_id" in q for q in pol[0])
    assert grants == {"SELECT", "INSERT"}
    assert con == 1


def test_rows_are_brand_scoped_and_references_cannot_cross_tenant_or_brand(db, admin_engine, brands):
    with admin_engine.begin() as c:
        run_a, run_b = _run(c, T1, BA), _run(c, T2, BB)
    with db.scoped(T1, BA) as conn:
        rid = _ins(conn, tenant=T1, brand=BA, src=run_a)
    with db.scoped(T1, BA) as conn:
        assert conn.execute(text("SELECT count(*) FROM content_revisions WHERE revision_id=:r"),
                            {"r": rid}).scalar_one() == 1
    for t, b in ((T1, BA2), (T2, BB), (T1, None)):
        with db.scoped(t, b) as conn:
            assert conn.execute(text("SELECT count(*) FROM content_revisions WHERE revision_id=:r"),
                                {"r": rid}).scalar_one() == 0, (t, b)
    # the claim matches the row, but the referenced run belongs to another brand / tenant: refused by the FK
    with pytest.raises(IntegrityError):
        with db.scoped(T1, BA2) as conn:
            _ins(conn, tenant=T1, brand=BA2, src=run_a)
    with pytest.raises(IntegrityError):
        with db.scoped(T2, BB) as conn:
            _ins(conn, tenant=T2, brand=BB, src=run_a)
    with pytest.raises(IntegrityError):
        with db.scoped(T1, BA) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, kind="regeneration", new=run_b, feedback=None,
                 cid=f"pr-{run_a}")
    # a row outside the claim is refused by the policy's WITH CHECK
    with pytest.raises(DBAPIError):
        with db.scoped(T1, BA2) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, cid=f"pr-{uuid.uuid4()}")


def test_checks_idempotency_and_append_only(db, admin_engine, brands):
    with admin_engine.begin() as c:
        run_a, run_new = _run(c, T1, BA), _run(c, T1, BA)
    with pytest.raises(IntegrityError):  # a regeneration must name its new run
        with db.scoped(T1, BA) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, kind="regeneration", new=None)
    with pytest.raises(IntegrityError):  # a revision request must carry feedback
        with db.scoped(T1, BA) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, feedback=None)
    with pytest.raises(IntegrityError):  # a revision request never names a new run
        with db.scoped(T1, BA) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, new=run_new)
    with pytest.raises(IntegrityError):  # malformed content id
        with db.scoped(T1, BA) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, cid="pr-not-a-uuid")
    with db.scoped(T1, BA) as conn:
        rid = _ins(conn, tenant=T1, brand=BA, src=run_a, kind="regeneration", new=run_new, feedback=None)
    with pytest.raises(IntegrityError):  # one regeneration per (item, source version)
        with db.scoped(T1, BA) as conn:
            _ins(conn, tenant=T1, brand=BA, src=run_a, kind="regeneration", new=run_new, feedback=None)
    for sql in ("UPDATE content_revisions SET feedback = 'x' WHERE revision_id = :r",
                "DELETE FROM content_revisions WHERE revision_id = :r"):
        with pytest.raises(DBAPIError):  # the application role holds no UPDATE / DELETE grant
            with db.scoped(T1, BA) as conn:
                conn.execute(text(sql), {"r": rid})
        with pytest.raises(DBAPIError):  # and the trigger refuses even the owner
            with admin_engine.begin() as c:
                c.execute(text(sql), {"r": rid})


def test_downgrade_drops_the_table_and_constraint_and_upgrade_restores(settings, admin_engine, downgradable, brands):
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.begin() as c:
        kept = _run(c, T1, BA)
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('content_revisions')")).scalar() is None
            assert c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname ="
                                  " 'brain_executions_id_scope_key'")).scalar_one() == 0
            assert c.execute(text("SELECT count(*) FROM brain_executions WHERE execution_id = :e"),
                             {"e": kept}).scalar_one() == 1
            flags = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname ="
                                   " 'brain_executions' AND relkind = 'r'")).one()
            assert tuple(flags) == (True, True)
        _alembic("upgrade", HEAD)
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM content_revisions")).scalar_one() == 0
        rls = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname ="
                             " 'content_revisions' AND relkind = 'r'")).one()
        assert tuple(rls) == (True, True)
