"""Migration 0102 (judgements about the roles, and the step "more"; throwaway database): down and up again leave the same tables and
rules, and going back is refused while a judgement, an evaluation or such a look back exists."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0102_role_judgements"
JUDGEMENT = ("INSERT INTO role_judgements (judgement_id, tenant_id, role_id, example_sha256, good_is_right, bad_is_wrong, verdict, finding, person_name,"
             " evidence_ref, independent, recorded_by) VALUES (gen_random_uuid(), :t, 'A01', repeat('a', 64), true, true, 'fits', 'made up for this test',"
             " 'Test Person', 'a note', true, 'x')")
EVALUATION = ("INSERT INTO role_evaluations (evaluation_id, tenant_id, scope, role_id, example_sha256, outcome, note, practice, given_by) VALUES"
              " (gen_random_uuid(), :t, 'platform', 'A01', repeat('a', 64), 'unclear', 'made up for this test', true, 'x')")
LOOK_BACK = ("INSERT INTO published_reviews (tenant_id, brand_id, job_id, days, version, synthetic, figures, limits, finding, next_step, next_text, person, do_by,"
             " written_by) VALUES (:t, 'b-0102', gen_random_uuid(), 7, 1, true, '{}', ARRAY['practice'], 'made up for this test', 'more', 'nothing to do', 'x',"
             " current_date, 'x')")


def there(engine) -> tuple:
    with engine.connect() as c:
        return (c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name IN ('role_judgements', 'role_evaluations')")).scalar_one(),
                sorted(c.execute(text("SELECT policyname FROM pg_policies WHERE tablename IN ('role_judgements', 'role_evaluations') AND policyname NOT LIKE 'privacy_erase_%'")).scalars()),
                c.execute(text("SELECT string_agg(rule, ' ' ORDER BY table_name) FROM privacy_rules WHERE table_name IN ('role_judgements', 'role_evaluations')")).scalar(),
                "'more'" in c.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'published_reviews_next_step_check'")).scalar_one(),
                c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'published_reviews'::regclass")).scalar_one())


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    up = there(admin_engine)
    assert up[0] == 28 and {"role_judgements_insert", "role_judgements_read", "role_evaluations_scope"} <= set(up[1]) and up[2:] == ("ERASE KEEP", True, True)
    try:
        _alembic("downgrade", REV + "-1")
        assert there(admin_engine) == (0, [], None, False, True)
        _alembic("upgrade", REV)
        assert there(admin_engine) == up
        for sql in (JUDGEMENT, EVALUATION, LOOK_BACK):
            with admin_engine.begin() as c:
                c.execute(text("SET LOCAL session_replication_role = replica"))
                c.execute(text(sql), {"t": operator_tenant()})
            with pytest.raises(DBAPIError, match="JUDGEMENTS_PRESENT"):
                _alembic("downgrade", REV + "-1")
            assert there(admin_engine) == up  # nothing changed by the refusal
            drop_m44_rows(admin_engine)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
