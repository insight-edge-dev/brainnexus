"""An unfinished Central Brain run gets a person's decision: continue it, or end it (Mission 44, D-19; operator-approved,
beyond RC4; sandbox, pre-T00).

A Central Brain run never waits for a decision inside the scheduler: a run that needs an approval has ended there and its
approval waits in the approvals list. A run that stays open lost the program that worked on it. In ``inprocess`` dispatch
the worker lives in the API process and listens on a queue of this one run (``dispatch.inprocess_queue_for``); when that
process stops, nobody ever listens there again unless the same request is sent once more. This module offers both ways out:

* ``resume``: a worker is started here on the run's own queue. Finished steps are not repeated (the scheduler's history),
  the stored rules, limits and approvals apply as before.
* ``end``: the run is asked to cancel; when nobody answers it is terminated. The stored run becomes CANCELLED with the
  name of the person and the reason, and a calendar entry that was being drafted is planned again.

Both are recorded in the client's audit chain. Nothing here approves, publishes or orders anything.
"""

from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ExecutionStatus
from brain_nexus.core.authz import Principal, why_not_property
from brain_nexus.core.clients import ClientError, is_platform_admin, target_tenant

OPEN = frozenset({"RECEIVED", "PLANNED", "RUNNING"})
ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})
CONTINUE_WITHIN_S = 120.0
ANSWER_WITHIN_S = 10.0


def may_decide(p: Principal) -> bool:
    return p.human and (is_platform_admin(p) or bool(p.roles & ROLES))


def quiet(row: dict[str, Any]) -> bool:
    from brain_nexus.workflows.execution_graph import STALL_AFTER

    return datetime.now(timezone.utc) - row["updated_at"] > STALL_AFTER


def offer(p: Principal, row: dict[str, Any]) -> dict[str, Any] | None:
    """What this person can do with this unfinished run; None when it has ended or the person may not decide."""
    if row["status"] not in OPEN or not may_decide(p) or why_not_property(p, row["property_id"]):
        return None
    still = quiet(row)
    return {"can_end": True, "can_continue": still,
            "text": "The program that worked on this run has stopped. It waits for no decision and does not go on by itself: "
                    "continue it or end it." if still else "This run is being worked on. You can end it."}


class RunRecovery:
    def __init__(self, brain: Any):
        self.brain = brain

    def _open(self, p: Principal, tenant_id: str | None, run_id: str) -> tuple[str, dict[str, Any]]:
        t = target_tenant(p, tenant_id)
        try:
            uuid.UUID(run_id)
        except ValueError:
            raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found") from None
        with self.brain.db.scoped(t, p.scope.brand_id) as conn:
            brand, prop = conn.execute(text("SELECT brand_id, property_id FROM brain_executions WHERE tenant_id = :t AND"
                                            " execution_id = CAST(:e AS uuid)"), {"t": t, "e": run_id}).first() or (None, None)
        if brand is None or p.scope.brand_id not in (None, brand):
            raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found")
        if not may_decide(p):
            raise ClientError(403, "FORBIDDEN", "an unfinished run is continued or ended by the client's team or a platform administrator")
        if (why := why_not_property(p, prop)) is not None:  # Mission 46
            raise ClientError(403, "SCOPE_DENIED", why)
        row = self.brain.store.get(t, brand, run_id)
        if (row["objective"] or {}).get("kind") == "production_run_b9c":
            raise ClientError(409, "INVALID_STATE", "a content production is continued by the production service itself")
        if row["status"] not in OPEN:
            raise ClientError(409, "INVALID_STATE", f"this run has ended already ({row['status']})")
        return t, row

    # ---- end ---------------------------------------------------------------------------------------------------------
    def end(self, p: Principal, tenant_id: str | None, run_id: str, reason: str) -> dict[str, Any]:
        t, row = self._open(p, tenant_id, run_id)
        how = self._ask(self._cancel(f"central-brain-{run_id}", f"ended by {p.actor_id}"))
        self.brain.finalize(run_id, t, row["brand_id"], "CANCELLED",
                            {"failure_class": "CANCELLED", "message": f"ended by {p.actor_id}: {reason}"[:500]}, {})
        return self._after(p, t, row, "ended", {"reason": reason[:500], "scheduler": how})

    @staticmethod
    async def _cancel(workflow_id: str, why: str) -> str:
        from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError
        from temporalio.service import RPCError, RPCStatusCode

        from brain_nexus.workflows.worker import connect

        h = (await connect()).get_workflow_handle(workflow_id)
        try:
            if (await h.describe()).status != WorkflowExecutionStatus.RUNNING:
                return "had ended"
            await h.cancel()
            await asyncio.wait_for(h.result(), timeout=ANSWER_WITHIN_S)
            return "cancelled"
        except asyncio.TimeoutError:  # nobody works on it
            try:
                await h.terminate(why)
            except RPCError as e:
                if e.status != RPCStatusCode.NOT_FOUND:  # it ended in this very moment
                    raise
            return "terminated"
        except WorkflowFailureError:
            return "cancelled"
        except RPCError as e:
            if e.status != RPCStatusCode.NOT_FOUND:
                raise
            return "unknown to the scheduler"

    # ---- continue ----------------------------------------------------------------------------------------------------
    def resume(self, p: Principal, tenant_id: str | None, run_id: str) -> dict[str, Any]:
        t, row = self._open(p, tenant_id, run_id)
        if not quiet(row):
            raise ClientError(409, "RUN_IS_MOVING", "this run was worked on within the last 15 minutes")
        self.brain.store.record(t, row["brand_id"], run_id, "policy", {"decision": "continue", "by": p.actor_id},
                                audit_type="brain.execution.continued")
        how = self._ask(self._continue(f"central-brain-{run_id}"))
        if how != "finished":
            raise ClientError(409, "RUN_CANNOT_CONTINUE", how)
        return self._after(p, t, row, "continued", {"scheduler": how})

    async def _continue(self, workflow_id: str) -> str:
        from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError
        from temporalio.service import RPCError, RPCStatusCode

        from brain_nexus.config.settings import TASK_QUEUE_PREFIX, load_worker_config
        from brain_nexus.workflows.central_brain import build_brain_worker
        from brain_nexus.workflows.worker import connect

        client = await connect()
        h = client.get_workflow_handle(workflow_id)
        try:
            d = await h.describe()
        except RPCError as e:
            if e.status != RPCStatusCode.NOT_FOUND:
                raise
            return "the scheduler does not know this run any more; end it and start a new one"
        if d.status != WorkflowExecutionStatus.RUNNING:
            return "the scheduler has closed this run without a result; end it and start a new one"
        queue = d.task_queue or ""
        if queue == load_worker_config().core_queue:
            return "this run belongs to the worker service: it goes on when that service runs again"
        if not queue.startswith(TASK_QUEUE_PREFIX):
            return "this run belongs to another system"
        with ThreadPoolExecutor(max_workers=4) as ex:
            async with build_brain_worker(client, queue, self.brain, ex):
                try:
                    await asyncio.wait_for(h.result(), timeout=CONTINUE_WITHIN_S)
                except WorkflowFailureError:
                    pass  # it ended without a result: the stored run says what is known
                except asyncio.TimeoutError:
                    return "the run did not finish within two minutes; continue it again or end it"
        return "finished"

    # ---- shared ------------------------------------------------------------------------------------------------------
    @staticmethod
    def _ask(coro: Any) -> str:
        try:
            return asyncio.run(coro)
        except (OSError, RuntimeError) as e:  # an unreachable scheduler: nothing was changed
            raise ClientError(503, "WORKFLOW_UNAVAILABLE", f"the scheduler does not answer ({type(e).__name__})") from None

    def _after(self, p: Principal, t: str, row: dict[str, Any], what: str, detail: dict[str, Any]) -> dict[str, Any]:
        eid, brand = str(row["execution_id"]), row["brand_id"]
        self.brain.store.record(t, brand, eid, "policy", {"decision": what, "by": p.actor_id, **detail},
                                audit_type=f"brain.execution.person_{what}")
        now = self.brain.store.get(t, brand, eid)
        entry_id = (row["objective"] or {}).get("calendar_entry_id")
        entry = self.brain.calendar.get_entry(t, brand, entry_id) if entry_id else None
        if entry is not None and entry["status"] == "DRAFTING":
            waits = now["status"] == ExecutionStatus.AWAITING_APPROVAL.value and now["approval_id"]
            self.brain.calendar.transition(
                t, brand, entry_id, "AWAITING_APPROVAL" if waits else "PLANNED", actor=p.actor_id,
                reason=f"the interrupted drafting was {what}",
                fields={"content_execution_id": uuid.UUID(eid),
                        **({"approval_id": now["approval_id"], "last_error": None} if waits else {
                            "last_error": ((now.get("failure") or {}).get("message") or now["status"])[:300]})},
                correlation_id=str(row["correlation_id"]))
        return {"id": eid, "result": what, "status": now["status"], "scheduler": detail["scheduler"],
                "approval_id": str(now["approval_id"]) if now["approval_id"] else None}


__all__ = ["OPEN", "RunRecovery", "may_decide", "offer"]
