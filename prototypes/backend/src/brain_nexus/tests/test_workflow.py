"""Temporal (local dev server, namespace brain-nexus-dev, task queue proto-*) + bounded LangGraph.

Must-test: failed task recovers per contract (activity retry) without a second reservation.
"""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from temporalio.client import WorkflowFailureError

from brain_nexus.agents.draft_graph import run_draft_graph
from brain_nexus.connectors.provider_gateway import BudgetedHandle, ProviderGateway
from brain_nexus.workflows.activities import ContentActivities
from brain_nexus.workflows.content_task import ContentTaskWorkflow
from brain_nexus.workflows.types import ContentTaskInput, ContentTaskResult
from brain_nexus.workflows.worker import build_worker, connect
from brain_nexus.tests.conftest import B1, P_STD, T1, principal


def _input(**over) -> ContentTaskInput:
    base = dict(task_id=f"task-{uuid.uuid4()}", tenant_id=T1, brand_id=B1, property_id=P_STD, actor_id="agent-A",
                brief="Weekly explainer on index funds for beginners", idempotency_key=f"idem-{uuid.uuid4()}")
    base.update(over)
    return ContentTaskInput(**base)


def run_workflow(db, settings, inp: ContentTaskInput) -> tuple[ContentTaskResult, str]:
    async def main():
        client = await connect()
        queue = f"proto-test-{uuid.uuid4()}"
        wf_id = f"proto-content-{uuid.uuid4()}"
        acts = ContentActivities(ProviderGateway(db, settings))
        with ThreadPoolExecutor(max_workers=4) as ex:
            async with build_worker(client, queue, acts, ex):
                res = await client.execute_workflow(ContentTaskWorkflow.run, inp, id=wf_id, task_queue=queue,
                                                    result_type=ContentTaskResult)
        return res, wf_id

    return asyncio.run(main())


def _reservations(admin_engine, wf_id):
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT reservation_id, state, synthetic FROM spend_reservations"
                              " WHERE idempotency_key = :k"), {"k": f"{wf_id}:reserve_spend"}).all()
        ledger = c.execute(text("SELECT kind FROM spend_ledger WHERE reservation_id = ANY(:r) ORDER BY entry_id"),
                           {"r": [r[0] for r in rows]}).scalars().all()
    return rows, ledger


def test_task_queue_prefix_enforced():
    with pytest.raises(ValueError):
        build_worker(None, "content", None, None)  # type: ignore[arg-type]


def test_content_task_workflow_happy_path(db, settings, admin_engine):
    res, wf_id = run_workflow(db, settings, _input())
    assert res.status == "APPROVAL_PENDING" and res.synthetic is True and res.draft_attempt == 1
    rows, ledger = _reservations(admin_engine, wf_id)
    assert [(r[1], r[2]) for r in rows] == [("SETTLED", True)]
    assert ledger == ["reserve", "settle"]
    with admin_engine.connect() as c:
        a = c.execute(text("SELECT decision, synthetic, asset_sha256 FROM approvals WHERE approval_id=:a"),
                      {"a": uuid.UUID(res.approval_id)}).one()
    assert a == ("PENDING", True, res.draft_sha256)


def test_failed_activity_recovers_via_temporal_retry_single_reservation(db, settings, admin_engine):
    res, wf_id = run_workflow(db, settings, _input(fail_draft_attempts=2))
    assert res.status == "APPROVAL_PENDING"
    assert res.draft_attempt == 3  # two injected failures, recovered on attempt 3
    rows, ledger = _reservations(admin_engine, wf_id)
    assert len(rows) == 1 and ledger == ["reserve", "settle"]  # retries never re-reserve or double-debit


def test_spend_denied_is_non_retryable_and_fails_closed(db, settings, kill_switch):
    with kill_switch("tenant", T1):
        with pytest.raises(WorkflowFailureError) as ei:
            run_workflow(db, settings, _input())
    app_err = ei.value.cause.cause  # WorkflowFailureError -> ActivityError -> ApplicationError
    assert app_err.type == "SpendDenied" and app_err.non_retryable and "KILL_SWITCH" in str(app_err)


def test_langgraph_is_bounded_and_uses_one_reservation(db, settings):
    gw = ProviderGateway(db, settings)
    p = principal(actor="agent-A")
    out = gw.reserve(p, p.scope, "mock", 50, f"k-{uuid.uuid4()}")
    handle = BudgetedHandle(gw, p, out.reservation_id, 50)
    state = run_draft_graph(handle, "x" * 10, max_steps=3)
    assert state["steps"] <= 3 and state["synthetic"] is True
    tiny = BudgetedHandle(gw, p, out.reservation_id, 1)
    with pytest.raises(PermissionError):
        run_draft_graph(tiny, "y" * 400, max_steps=5)  # budget exhausted -> HOLD, no new reservation
