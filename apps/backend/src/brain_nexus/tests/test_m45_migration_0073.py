"""Migration 0073 (credits of an edited piece; throwaway database): only functions change, and down and up again gives the same."""

from __future__ import annotations

from sqlalchemy import text

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0073_edited_piece_credits"


def functions(engine) -> dict[str, str]:
    with engine.connect() as c:
        return {r[0]: r[1].replace("\r\n", "\n") for r in c.execute(text(
            "SELECT proname, prosrc FROM pg_proc WHERE proname IN ('piece_credits_close', 'client_credits_close', 'automation_run_credits',"
            " 'production_run_credits', 'approval_run_credits')"))}


def test_0073_goes_down_and_up(settings, admin_engine):
    drop_m44_rows(admin_engine)
    now = functions(admin_engine)
    assert len(now) == 5 and all("piece_credits_close" in now[f] for f in ("production_run_credits", "approval_run_credits"))
    try:
        _alembic("downgrade", f"{REV}-1")
        before = functions(admin_engine)
        assert "piece_credits_close" not in before and not [f for f, body in before.items() if "piece_credits_close" in body or "PIECE_EDITED" in body]
        assert before["client_credits_close"] == now["client_credits_close"]
        _alembic("upgrade", REV)
        assert functions(admin_engine) == now
    finally:
        bootstrap.migrate(settings)
