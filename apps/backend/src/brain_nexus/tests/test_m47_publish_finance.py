"""What a publication does with a trading signal (Mission 47, PROPOSED ADR-0081 and ADR-0083; throwaway database): recorded as published after a real
receipt only, and a signal that was recalled in the meantime never costs the receipt. Invented signals and prices; nothing is posted."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from brain_nexus.publishing import financial
from brain_nexus.tests.conftest import B1, T1
from brain_nexus.tests.test_m47_finance_db import everything, values, x  # noqa: F401 (fixtures)


def test_a_signal_is_recorded_as_published_after_a_real_receipt_only(everything, db):  # noqa: F811
    use = everything
    s = use.call("writer", "POST", "/signals", {"signal": values()})
    job = {"job_id": uuid.uuid4(), "tenant_id": T1, "brand_id": B1, "asset_sha256": s["words"][0]["sha256"], "platform_ref": "ref-1"}
    now = lambda: use.call("writer", "GET", "/signals")["items"][0]  # noqa: E731
    with db.scoped(T1) as conn:
        for receipt in ({"synthetic": True}, {}, None):
            financial.published(conn, {**job, "receipt": receipt})
        financial.published(conn, {**job, "asset_sha256": "0" * 64, "receipt": {"synthetic": False}})  # no signal
    assert now()["state"] == "eligible"
    with db.scoped(T1) as conn:
        financial.published(conn, {**job, "receipt": {"synthetic": False, "placement_url": "https://example.org/post/1"}})
        assert conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() in ("", None)
    assert (now()["state"], now()["history"][-1]["receipt"]) == ("published", "https://example.org/post/1")


def test_a_signal_recalled_before_its_receipt_never_costs_the_receipt(everything, db):  # noqa: F811
    use = everything
    s = use.call("writer", "POST", "/signals", {"signal": values()})
    use.call("writer", "POST", f"/signals/{s['signal_id']}/recall", {"version": 1, "reason": "too late"})
    notes = []

    class Notes:
        """The connection, with the note about the job kept here: this job is invented."""
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def execute(self, q, a=None):
            return notes.append(a) if "publication_job_events" in str(q) else self.conn.execute(q, a or {})

    with db.scoped(T1) as conn:
        financial.published(Notes(conn), {"job_id": uuid.uuid4(), "tenant_id": T1, "brand_id": B1, "asset_sha256": s["words"][0]["sha256"], "platform_ref": "r",
                                          "receipt": {"synthetic": False}})
    assert [n["e"] for n in notes] == [financial.NOT_MARKED] and '"recalled"' in notes[0]["d"]
    assert use.call("writer", "GET", "/signals")["items"][0]["state"] == "recalled"
