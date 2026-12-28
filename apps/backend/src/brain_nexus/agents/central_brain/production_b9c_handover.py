"""An accepted production run is carried out by the core worker, not by the HTTP request (Mission 44; beyond RC4;
sandbox, pre-T00).

``ProductionCoordinator.start(durable=True)`` stores the run (status PLANNED: "queued", visible at once), commits, hands
its id to Temporal (``AutomationRunWorkflow`` with ``kind="production"``) and answers. The worker then runs exactly the
stages the request used to run. Nothing is lost:

* Temporal down or a crash right after the commit: the row is the outbox. ``relay_pending`` (a loop of the core worker)
  and a repeated accept or start with the same key hand it over again; the workflow id is derived from the run id, so a
  second hand-over never starts a second execution.
* the worker dies: Temporal starts the activity again on another worker after the missed heartbeats. Finished stages are
  kept, the interrupted one runs again with the same idempotency keys (``CallerApi``), so no second calendar entry,
  generation or media job appears.

Identity: a worker holds no person's credentials. The run is executed by the brand's ``automation_runner`` workload
identity, limited to the content roles the person who accepted has (``delegation``, stored on the run). The person stays
the requester (``actor_id``), so ``core.approval_decision`` still refuses their approval of this content.

A run in ``ai_mode=real`` goes to the ``generation`` worker only (``workflows/generation``; PROPOSED ADR-0073; off by
default), and only when a named person started it or its automation has a standing approval (PROPOSED ADR-0076). The core worker refuses it: it holds no provider key. Without
that worker the request runs the stages itself, as before.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal, Scope
from brain_nexus.core.clients import CLIENT_ADMIN_ROLE, PLATFORM_ADMIN_ROLE

DELEGABLE = frozenset({"brand_editor", "publisher"})
RELAY_EVERY_S = 30.0
RELAY_AFTER_S = 20        # a queued run nobody took: hand it over (again)
RELAY_STALE_S = 600       # a running one without any progress: harmless when its workflow is still alive
RELAY_LIMIT = 200
_LOG = logging.getLogger(__name__)


def delegation(p: Principal) -> dict[str, Any] | None:
    """What the worker may do for ``p``: their content roles in their scope. None: nothing can be delegated."""
    from brain_nexus.workflows.automation.runner_identity import RUNNER_ROLE

    roles = p.roles & DELEGABLE
    if not roles and p.human and p.scope.brand_id is not None and p.roles & {CLIENT_ADMIN_ROLE, PLATFORM_ADMIN_ROLE}:
        roles = frozenset({"brand_editor"})  # the client's owner and the Super Admin, as in Automation Studio
    return {"roles": sorted(roles | {RUNNER_ROLE}), "property_id": p.scope.property_id,
            "human": bool(p.human)} if roles else None


def waits_for_worker(row: dict[str, Any]) -> bool:
    return bool((((row.get("result") or {}).get("state")) or {}).get("delegation"))


async def _workers_polling(real: bool = False) -> bool:
    from temporalio.api.enums.v1 import TaskQueueType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.automation import temporal_schedules as TS

    sync = TS.TemporalScheduleSync()
    queue = load_worker_config().generation_queue if real else TS.scheduler_queue_for(sync.core_queue)
    c = await sync.client()
    got = await asyncio.wait_for(c.workflow_service.describe_task_queue(DescribeTaskQueueRequest(
        namespace=c.namespace, task_queue=TaskQueue(name=queue),
        task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY)), sync.timeout_s)
    return len(got.pollers) > 0


def wanted(p: Principal, ai_mode: str) -> bool:
    """Is this run handed to a worker? Yes with the queue dispatch, when a core worker polls, and when Temporal cannot be
    asked (the run waits for it). No without any worker (development): the request runs the stages itself, as before.
    A real run: only for a person, and only with the generation worker (switched on here, or polling)."""
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.core.approval_decision import is_workload
    from brain_nexus.workflows.automation import temporal_schedules as TS

    real = ai_mode == "real"
    if (real and not p.human) or is_workload(p) or delegation(p) is None or not TS.scheduler_config().sync_enabled:
        return False
    if load_worker_config().generation_enabled if real else load_worker_config().dispatch == "queue":
        return True
    try:
        return asyncio.run(_workers_polling(real))
    except Exception:  # noqa: BLE001 - Temporal does not answer
        return not real


def generation_ready() -> bool:
    """Is there a worker that makes real content: switched on here, or asking for work at this moment?"""
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.automation import temporal_schedules as TS

    if not TS.scheduler_config().sync_enabled:
        return False
    if load_worker_config().generation_enabled:
        return True
    try:
        return asyncio.run(_workers_polling(True))
    except Exception:  # noqa: BLE001 - Temporal does not answer
        return False


def hand_over(row: dict[str, Any]) -> str | None:
    """The workflow id, or None when Temporal is unreachable (the relay takes the run later). Never raises."""
    from brain_nexus.workflows import generation
    from brain_nexus.workflows.automation.runs import start_run_workflow

    if (row.get("objective") or {}).get("ai_mode") == "real":
        return generation.start(row["tenant_id"], row["brand_id"], str(row["execution_id"]))
    return start_run_workflow(row["tenant_id"], str(row["execution_id"]), brand_id=row["brand_id"], kind="production")


def _real_problem(svc: Any, row: dict[str, Any], given: dict[str, Any]) -> tuple[str, str] | None:
    """Why the generation worker does not start this real run. One that is already under way is left to the checks of each
    order, so that a restart can still collect what was paid for."""
    from brain_nexus.connectors import client_spend as cs
    from brain_nexus.connectors import development_mode as dev

    with svc.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
        if cs.paid_run(conn, str(row["execution_id"])) is not None:  # confirmed, with its own money; asked again at each order
            return None
    if given.get("human") is not True:
        return "HUMAN_OPERATOR_REQUIRED", "real media are made only for a run that a named person started"
    if row["status"] == "PLANNED" and not dev.live_providers(svc.db, svc.settings, row["tenant_id"]):
        return "DEVELOPMENT_AUTHORIZATION_REQUIRED", ("the owner has not allowed paid development tests for this client, or "
                                                      "they are stopped or used up; nothing was ordered")
    return None


def _stopped(svc: Any, row: dict[str, Any], generation: bool) -> tuple[str, str] | None:
    """Mission 45: a switch of the property was turned off, or the person who started the run lost the brand, while the run
    waited. A real run that is under way goes on: what was ordered is paid for and is collected."""
    from brain_nexus.core import access_grants, property_gate

    if generation and row["status"] == "RUNNING":
        return None
    t, b = row["tenant_id"], row["brand_id"]
    with svc.db.scoped(t, b) as conn:
        if not access_grants.still_has_brand(conn, t, row["actor_id"], b):
            return "ACCESS_WITHDRAWN", "the person who started this run no longer works for this brand"
        may = property_gate.check(conn, t, b, "content", row["property_id"], rehearsal=bool(row["objective"].get("test")))
    return None if may.allowed else (str(may.code), str(may.message))


def execute(svc: Any, app: Any, tenant_id: str, brand_id: str, run_id: str, *, generation: bool = False) -> dict[str, Any]:
    """Worker side: start or resume the run. Returns ``status`` and ``run_status``; raises ``ProductionError``
    ``RUN_BUSY`` while another process works on it. ``generation``: the caller is the generation worker, which takes real
    runs and nothing else; every other worker takes everything else."""
    from brain_nexus.agents.central_brain.contracts import ExecutionStatus
    from brain_nexus.agents.central_brain.production_b9c import KIND, ProductionCoordinator, ProductionError
    from brain_nexus.connectors import client_spend
    from brain_nexus.core.work_control import PAUSED
    from brain_nexus.workflows.automation.runner_identity import runner_actor_id, runner_session

    store = svc.brain.store
    row = store.get(tenant_id, brand_id, run_id)
    if row is None or (row.get("objective") or {}).get("kind") != KIND:
        raise ProductionError(404, "NOT_FOUND", "production run not found")
    res = row.get("result") or {}
    given = (res.get("state") or {}).get("delegation")
    if row["status"] not in ("PLANNED", "RUNNING") or res.get("waiting_for") or not given:
        return {"status": row["status"], "run_status": res.get("run_status")}
    if (row["objective"].get("ai_mode") == "real") is not generation:
        return {"status": row["status"], "run_status": res.get("run_status"), "error_code": "OTHER_WORKER_REQUIRED"}

    def held(code: str, why: str) -> dict[str, Any]:
        new = {**res, "run_status": "COMPLETED_WITH_HOLDS"}
        store.transition(tenant_id, brand_id, run_id, ExecutionStatus.HELD, reason=f"{code}: {why}", fields={"result": new})
        client_spend.end_run(svc.db, tenant_id, brand_id, run_id)
        return {"status": "HELD", "run_status": new["run_status"], "error_code": code}

    p = Principal(actor_id=runner_actor_id(brand_id), roles=frozenset(given["roles"]), human=False,
                  scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=given.get("property_id")))
    try:
        svc.require_client_executable(tenant_id, brand_id, new_work=False)
    except Exception as e:  # noqa: BLE001 - a suspended client starts nothing; the run says so
        code = getattr(e, "error_code", None) or getattr(e, "code", None)
        if not code:
            raise
        if code == PAUSED:  # Mission 45: it stays queued; the end of the stop hands it over again
            return {"status": row["status"], "run_status": res.get("run_status"), "error_code": code}
        return held(str(code), "the client may not start work")
    if generation and (no := _real_problem(svc, row, given)) is not None:
        return held(*no)
    if (no := _stopped(svc, row, generation)) is not None:
        return held(*no)
    with runner_session(p, max_age_s=3 * 3600.0 if generation else 3600.0) as authorization:
        row = ProductionCoordinator(svc, app, {"authorization": authorization}).carry_out(p, row)
    return {"status": row["status"], "run_status": (row.get("result") or {}).get("run_status")}


# ---- the relay (core worker) ----------------------------------------------------------------------------------------
def relay_pending(db: Any) -> int:
    """Hand over every production run that waits for a worker. Returns how many were handed over."""
    with db.engine.begin() as conn:
        rows = [dict(r) for r in conn.execute(text(
            "SELECT tenant_id, brand_id, execution_id FROM production_runs_to_hand_over(:a, :s, :n)"),
            {"a": RELAY_AFTER_S, "s": RELAY_STALE_S, "n": RELAY_LIMIT}).mappings()]
    n = 0
    for r in rows:
        with db.scoped(r["tenant_id"], r["brand_id"]) as conn:  # a real run belongs to the generation worker
            r["objective"] = {"ai_mode": conn.execute(text(
                "SELECT objective->>'ai_mode' FROM brain_executions WHERE execution_id = :e"),
                {"e": r["execution_id"]}).scalar()}
        if hand_over(r) is None:
            break  # Temporal is unreachable: the next round tries again
        n += 1
    return n


def start_relay(db: Any, stop: threading.Event, get: Any = os.environ.get) -> threading.Thread | None:
    from brain_nexus.workflows.automation import temporal_schedules as TS

    if db is None or not TS.scheduler_config(get).sync_enabled:
        return None

    def loop() -> None:
        while not stop.is_set():
            try:
                relay_pending(db)
            except Exception as e:  # noqa: BLE001 - the loop must survive a database or Temporal restart
                _LOG.warning("the look for queued production runs failed: %s", type(e).__name__)
            stop.wait(RELAY_EVERY_S)

    t = threading.Thread(target=loop, name="production-run-relay", daemon=True)
    t.start()
    return t


__all__ = ["DELEGABLE", "delegation", "execute", "generation_ready", "hand_over", "relay_pending", "start_relay", "waits_for_worker",
           "wanted"]
