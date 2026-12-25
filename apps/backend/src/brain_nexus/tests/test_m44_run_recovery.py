"""Mission 44, D-19: a Central Brain run whose program stopped is continued or ended by a person.

The interruption is real: the run is started in the scheduler on the queue of its own API process, and no process listens.
Throwaway database and scheduler, synthetic clients."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
from brain_nexus.agents.central_brain.service import CentralBrain, request_sha256
from brain_nexus.tests import test_m44_learning_effect as LE
from brain_nexus.tests.test_m44_learning_effect import c  # noqa: F401

W = LE.bakeries("m44rr")
ONE, TWO = W.clients
URL = "/sandbox/v1/executions/workflow"


def interrupted(db, settings, admin, cid: str, *, in_scheduler: bool = True) -> str:
    """A run as a dying API process leaves it: stored, started, nobody listening on its queue."""
    from brain_nexus.workflows.central_brain import BrainRunInput, CentralBrainWorkflow
    from brain_nexus.workflows.dispatch import inprocess_queue_for, start_or_attach
    from brain_nexus.workflows.worker import connect

    brand, actor = f"{cid}-one", f"{cid}-one-writer"
    req = ObjectiveRequest(objective="Explain how steam makes a crisp crust.", brand_id=brand, property_id=None,
                           platform="youtube", channel_id=f"{brand}-youtube", format="short")
    row, created = CentralBrain(db, settings).store.create(
        tenant_id=cid, brand_id=brand, property_id=None, actor_id=actor, correlation_id="corr-m44-d19",
        idempotency_key=f"d19-{uuid.uuid4().hex}", request_sha256=request_sha256(actor, req), objective=req.model_dump(mode="json"))
    assert created
    eid = str(row["execution_id"])

    async def start():
        wid = f"central-brain-{eid}"
        await start_or_attach(await connect(), CentralBrainWorkflow.run, BrainRunInput(
            execution_id=eid, tenant_id=cid, brand_id=brand, correlation_id="corr-m44-d19", inject=None),
            workflow_id=wid, task_queue=inprocess_queue_for(wid))

    if in_scheduler:
        asyncio.run(start())
    return eid


def old(admin, eid: str) -> None:
    with admin.begin() as conn:
        conn.execute(text("UPDATE brain_executions SET updated_at = now() - interval '6 days' WHERE execution_id = CAST(:e AS uuid)"), {"e": eid})


def scheduler_state(eid: str) -> str:
    from brain_nexus.workflows.worker import connect

    async def ask():
        return (await (await connect()).get_workflow_handle(f"central-brain-{eid}").describe()).status.name

    return asyncio.run(ask())


def post(c, who: str, eid: str, what: str, code: int = 200, *, tenant: str | None = None, **body):  # noqa: F811
    r = c.post(f"{URL}/{eid}/{what}", headers=W.h(who, idem=True), params={"tenant_id": tenant} if tenant else {}, json=body)
    assert r.status_code == code, r.text
    return r.json()


def graph(c, who: str, eid: str, tenant: str | None = None):  # noqa: F811
    r = c.get(f"{URL}/{eid}/graph", headers=W.h(who), params={"tenant_id": tenant} if tenant else {})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_stopped_run_is_continued_to_its_end(c, db, settings, admin_engine):  # noqa: F811
    eid = interrupted(db, settings, admin_engine, ONE)
    assert post(c, f"{ONE}:admin1", eid, "continue", 409)["error_code"] == "RUN_IS_MOVING"
    old(admin_engine, eid)
    g = graph(c, f"{ONE}:admin1", eid)
    assert g["stalled"] and g["unfinished"]["can_continue"] and "waits for no decision" in g["unfinished"]["text"]
    out = post(c, f"{ONE}:admin1", eid, "continue")
    assert out["result"] == "continued" and out["status"] not in ("RECEIVED", "PLANNED", "RUNNING")
    assert scheduler_state(eid) == "COMPLETED" and graph(c, f"{ONE}:admin1", eid)["unfinished"] is None
    assert post(c, f"{ONE}:admin1", eid, "end", 409, reason="too late")["error_code"] == "INVALID_STATE"


def test_a_stopped_run_is_ended_with_a_reason_and_only_by_those_who_may(c, db, settings, admin_engine):  # noqa: F811
    eid = interrupted(db, settings, admin_engine, ONE)
    old(admin_engine, eid)
    post(c, f"{TWO}:admin1", eid, "end", 404, reason="not my run")
    post(c, f"{TWO}:admin1", eid, "end", 403, reason="not my run", tenant=ONE)
    post(c, f"{ONE}-one:writer", eid, "end", 403, reason="a reader")
    post(c, f"{ONE}:admin1", eid, "end", 422, reason="")
    out = post(c, "padmin1", eid, "end", reason="left over from an old session", tenant=ONE)
    assert (out["result"], out["status"], out["scheduler"]) == ("ended", "CANCELLED", "terminated")
    assert scheduler_state(eid) == "TERMINATED"
    with db.scoped(ONE, f"{ONE}-one") as conn:
        fail = conn.execute(text("SELECT failure FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": eid}).scalar()
        audit = conn.execute(text("SELECT count(*) FROM audit_log WHERE event::text LIKE '%brain.execution.person_ended%'")).scalar()
    assert "left over from an old session" in fail["message"] and audit >= 1


@pytest.mark.parametrize("what", ["continue", "end"])
def test_a_run_the_scheduler_never_got(c, db, settings, admin_engine, what):  # noqa: F811
    eid = interrupted(db, settings, admin_engine, TWO, in_scheduler=False)
    old(admin_engine, eid)
    if what == "continue":
        assert "end it" in post(c, f"{TWO}:admin1", eid, "continue", 409)["message"]
    assert post(c, f"{TWO}:admin1", eid, "end", reason="never started")["scheduler"] == "unknown to the scheduler"
