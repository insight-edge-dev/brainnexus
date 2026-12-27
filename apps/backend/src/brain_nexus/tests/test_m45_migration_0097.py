"""Migration 0097 (a trial is held by the system; throwaway database): down and up again leave the same rules, and going back is
refused while a trial was held."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0097_trial_hold"
T, B = "tenant-m45-0097", "brand-m45-0097"
WORSE = {"result": {"state": "worse"}, "new": {"decided": 10}, "before": {"decided": 10}}


def rules(engine) -> tuple[list[str], list[str]]:
    with engine.connect() as c:
        checks = c.execute(text("SELECT conname || ' ' || pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'prompt_trial_events'::regclass ORDER BY 1")).scalars().all()
        bodies = c.execute(text("SELECT prosrc FROM pg_proc WHERE proname IN ('prompt_trial_event_rules', 'prompt_trial_piece_rules') ORDER BY proname")).scalars().all()
        assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'prompt_trial_events'::regclass")).scalar_one()
        return list(checks), list(bodies)


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    up = rules(admin_engine)
    assert any("'held'" in x for x in up[0]) and not any("UNIQUE (trial_id, kind)" in x for x in up[0]) and all("resumed" in b for b in up[1])
    try:
        _alembic("downgrade", REV + "-1")
        down = rules(admin_engine)
        assert not any("'held'" in x for x in down[0]) and any("UNIQUE (trial_id, kind)" in x for x in down[0]) and not any("resumed" in b for b in down[1])
        _alembic("upgrade", REV)
        assert rules(admin_engine) == up
        e, i = uuid.uuid4(), uuid.uuid4()
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": T})
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"t": T, "b": B})
            c.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true)"), {"t": T, "b": B})
            c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256, temporal_workflow_id, status,"
                           " objective, result) VALUES (:e, :t, :b, 'x', 'c', :k, :h, :k, 'RUNNING', '{}', '{}')"), {"e": e, "t": T, "b": B, "k": f"m45-0097-{e}", "h": "a" * 64})
            c.execute(text("INSERT INTO prompt_trials (trial_id, tenant_id, brand_id, execution_id, role_id, capability_id, version_id, share_percent, reason, created_by) VALUES"
                           " (:i, :t, :b, :e, 'A15', 'C021', 'v2', 20, 'a trial of a test', 'x')"), {"i": i, "t": T, "b": B, "e": e})
            c.execute(text("INSERT INTO prompt_trial_events (event_id, trial_id, tenant_id, brand_id, kind, note, detail, actor_id) VALUES (:v, :i, :t, :b, 'held', 'worse',"
                           " CAST(:d AS jsonb), 'system:prompt-trial')"), {"v": uuid.uuid4(), "i": i, "t": T, "b": B, "d": json.dumps(WORSE)})
        with pytest.raises(DBAPIError, match="TRIAL_HOLDS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        assert rules(admin_engine) == up  # nothing changed by the refusal
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
