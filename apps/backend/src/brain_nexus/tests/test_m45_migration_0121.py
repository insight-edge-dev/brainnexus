"""Migration 0121 (how the shared copy of a client's text ends; throwaway database): three rules open for one change each, down and up again."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.config.settings import load_settings
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0121_shared_copy_end"


def rules(engine) -> dict[str, str]:
    with engine.connect() as c:
        return {"offer": c.execute(text("SELECT prosrc FROM pg_proc WHERE proname = 'knowledge_promotions_guard'")).scalar_one(),
                "copy": c.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'shared_knowledge_items_kind_check'")).scalar_one(),
                "used": c.execute(text("SELECT p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid WHERE t.tgname = 'knowledge_references_append_only'"
                                       " AND t.tgenabled = 'O'")).scalar_one(),
                "may": str(c.execute(text("SELECT has_column_privilege(:r, 'knowledge_references', 'title', 'UPDATE')"), {"r": load_settings().db.app_role}).scalar_one()),
                "forced": str(c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'shared_knowledge_items'")).scalar_one())}


def test_round_trip_keeps_every_rule_of_before(settings, admin_engine):
    drop_m44_rows(admin_engine)  # ended copies of other files of this run
    after, mark = rules(admin_engine), "IF NEW.tenant_id <> OLD.tenant_id"
    try:
        _alembic("downgrade", REV + "-1")
        before = rules(admin_engine)
        assert "(deleted)" in after["offer"] and "(deleted)" not in before["offer"] and "(deleted)" not in before["copy"]
        assert after["offer"][after["offer"].index(mark):].split() == before["offer"][before["offer"].index(mark):].split()  # every rule of 0043 still stands
        assert (after["used"], before["used"]) == ("knowledge_references_guard", "forbid_mutation") and (after["may"], before["may"], before["forced"]) == ("True", "False", "True")
        _alembic("upgrade", REV)
        assert rules(admin_engine) == after
        with admin_engine.begin() as c:  # a copy that has let go of its client cannot be given back
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO shared_knowledge_items (tenant_id, node_id, title, content, content_sha256, source_kind, source_label, permission_basis, review_state,"
                           " reviewed_by, reviewed_at, status, synthetic, created_by, embedding, space_id, dim, embedding_synthetic) VALUES ('t-0121', gen_random_uuid(), '(deleted)', '(deleted)', repeat('0', 64), 'promotion', 'x',"
                           " 'client_supplied', 'approved', 'x', now(), 'revoked', true, 'x', '[1,0]', 'x', 2, true)"))
        with pytest.raises(RuntimeError, match="SHARED_COPIES_ENDED"):
            _alembic("downgrade", REV + "-1")
        assert rules(admin_engine) == after
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM shared_knowledge_items WHERE tenant_id = 't-0121'"))
        bootstrap.migrate(settings)
