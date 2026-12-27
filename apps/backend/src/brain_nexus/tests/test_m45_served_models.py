"""Mission 45, T27: the model a provider names in its answer is compared with the one that was ordered (in-process stand-ins only)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.connectors.adapters import openai_adapter as oa
from brain_nexus.core.contracts import Decision
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import served_models as SM
from brain_nexus.tests.conftest import T1, T2, principal
from brain_nexus.tests.test_staging_usage_db import FakeReal, gateway, limits, oreq, staging_auth  # noqa: F401 - fixtures

OP = "platform-operator"


@pytest.mark.parametrize(("ordered", "served", "fits"), [
    ("model-x", "model-x", True), ("model-x", "model-x-2026-03-05", True), ("model-x", "model-x-20260305", True),
    ("model-x", "model-x-mini", False), ("model-x", "model-x-mini-2026-03-05", False), ("model-x", "model-w", False),
    ("model-x-2026-03-05", "model-x-2026-01-01", False), ("model-x", None, None), ("model-x", "", None)])
def test_only_the_same_model_or_a_dated_version_of_it_fits(ordered, served, fits):
    assert SM.fits(ordered, served) is fits


def test_the_adapter_reads_the_name_and_never_makes_one_up():
    assert oa._model(SimpleNamespace(model="model-x-2026-03-05")) == "model-x-2026-03-05"
    assert oa._model(SimpleNamespace()) is None and oa._model(SimpleNamespace(model="no model, but words")) is None


class Answers(FakeReal):
    served: str | None = "test-model"

    def execute(self, request, *, timeout_s, cancel):
        return super().execute(request, timeout_s=timeout_s, cancel=cancel).model_copy(update={"served_model": self.served})


@pytest.fixture
def clean(admin_engine):
    def wipe():
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM guardian_measurements WHERE measure = 'served_model'"))
            c.execute(text("DELETE FROM guardian_alert_events WHERE alert_id IN (SELECT alert_id FROM guardian_alerts WHERE source = 'served_model')"))
            c.execute(text("DELETE FROM guardian_alerts WHERE source = 'served_model'"))
    wipe()
    yield
    wipe()


def stored(admin_engine) -> list[tuple]:
    with admin_engine.connect() as c:
        return [tuple(r) for r in c.execute(text(
            "SELECT tenant_id, subject, state, detail->>'served' FROM guardian_measurements WHERE measure = 'served_model' ORDER BY seq"))]


def alerts(db) -> list[dict]:
    with db.scoped(OP) as conn:
        return [a for a in AL.rows(conn, OP, "open") if a["source"] == SM.SOURCE]


def test_another_model_warns_until_a_later_answer_fits(db, settings, admin_engine, limits, staging_auth, clean, monkeypatch):  # noqa: F811
    fake, me, watch = Answers(), principal(), SM.ServedModels(db, settings)
    limits()
    gw, _ = gateway(db, settings, fake)
    monkeypatch.setattr(watch.store, "tenant_ids", lambda: [T1, T2])

    def order(served):
        fake.served = served
        out = gw.execute(me, me.scope, oreq(run_id=f"run-{uuid.uuid4()}"))
        assert out.decision is Decision.ALLOW and out.response.model_id == "test-model"  # what was ordered stays named
        watch.check()
        return out

    order("test-model")
    order("test-model")  # the same again is not stored again
    assert stored(admin_engine) == [(T1, "openai:test-model", "ok", "test-model")] and alerts(db) == []
    out = order("test-model-mini")
    (a,) = alerts(db)
    assert a["severity"] == "critical" and "test-model-mini" in a["detail"] and a["tenant_id"] == OP
    order(None)  # an answer without a name closes nothing
    assert stored(admin_engine)[-1] == (T1, "openai:test-model", "unknown", None) and len(alerts(db)) == 1
    (row,) = watch.read()
    assert (row["state"], row["served"], row["tenant_id"]) == ("unknown", None, T1)
    order("test-model-2026-03-05")
    assert alerts(db) == [] and watch.read()[0]["state"] == "ok"
    with admin_engine.connect() as c:  # the record of the order names both, for good
        said = c.execute(text("SELECT event->'detail'->>'served_model' FROM audit_log WHERE tenant_id=:t AND event::text LIKE :r"
                              " AND event->'envelope'->>'event_type'='provider.succeeded'"), {"t": T1, "r": f"%{out.request_id}%"}).scalars().all()
    assert said == ["test-model-mini"]
    with db.scoped(T2) as conn:  # another client sees nothing of it
        assert conn.execute(text("SELECT count(*) FROM guardian_measurements WHERE measure='served_model'")).scalar_one() == 0


def test_a_note_that_cannot_be_written_never_loses_a_paid_answer(db, settings, admin_engine, limits, staging_auth, clean, monkeypatch):  # noqa: F811
    limits()
    fake, me = Answers(), principal()
    gw, _ = gateway(db, settings, fake)

    def broken(*_a, **_k):
        raise RuntimeError("no room")

    monkeypatch.setattr(SM, "note", broken)
    r = oreq(run_id=f"run-{uuid.uuid4()}")
    out = gw.execute(me, me.scope, r)
    assert out.decision is Decision.ALLOW and out.response.output_text == "fake" and stored(admin_engine) == []
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT state FROM provider_requests WHERE idempotency_key=:k"), {"k": r.idempotency_key}).scalar_one() == "SUCCEEDED"
