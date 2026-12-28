"""Start ``PublicationWorkflow`` for a publication job (Mission 39 lane J; sandbox, pre-T00; PROPOSED beyond RC4).

``POST /sandbox/v1/publishing/jobs/{job_id}/start`` calls ``start_publication``. Deterministic code decides every
step (never an LLM); first failure wins:

  1. caller: a human, internal principal with ``publisher`` or ``tenant_admin`` (workloads and clients refused);
     the job must be visible to it (tenant, brand and account scope: ``PublishingEngine.get``)
  2. job state: ``PUBLISHED`` -> returned as ``ALREADY_PUBLISHED`` (never a second workflow, never a second upload);
     ``DELIVERING`` / ``RECONCILE_REQUIRED`` / closed states -> 409 (an attempt or a reconciliation owns the job)
  3. destination: the platform adapter resolves through the registry (disabled platforms are refused before any
     lookup), the job's format is a declared adapter capability, the account is eligible and its authorization is
     healthy (``check_account``). An unhealthy authorization or an ineligible account HOLDs the job
  4. approval: ``core.approval_decision.publish_authorization`` (the single publish-authorization function: GO bound to
     the exact asset hash, unexpired, not fenced, the brand's independent-approval requirement satisfied). Without it
     the job is HELD (``preflight_hold``) and no workflow starts
  5. Temporal: one deterministic workflow id per (tenant, job, job version) (``workflows.dispatch.workflow_id_for``,
     ``REJECT_DUPLICATE`` + ``USE_EXISTING``): a duplicate request attaches to the same run; the engine adds its
     billable key, the per-attempt gate key and the sticky gate ALLOW, so nothing is ever uploaded twice

The workflow runs on the **publisher** queue (``BN_TEMPORAL_DISPATCH=queue``: ``worker_main --role publisher``, the only
worker with the token vault key; Mission 44). That worker is off by default: without ``BN_PUBLISHER_WORKER_ENABLED=1`` a
start answers 409 ``PUBLISHER_WORKER_DISABLED`` and the job stays as it was. In development/test (``inprocess``) it runs on a throwaway in-process worker bound to the API's publishing
services. Every attempt still goes through the sole delivery gateway (``publishing.gate``) as the workload principal
``system:publication-worker``, so the gate re-checks the approval at delivery time. Sandbox deliveries only: receipts
are ``synthetic: true``; live publishing stays OFF.
"""

from __future__ import annotations

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.publishing.engine.service import EngineError

START_ROLES = frozenset({"publisher", "tenant_admin"})
STARTABLE = ("PENDING", "FAILED_RETRYABLE", "HELD")
INELIGIBLE = ("suspended", "disabled", "archived")
MAX_INPROCESS_WAIT_S = 120.0


def _check_caller(p: Principal) -> None:
    if is_client(p):
        raise EngineError(403, "FORBIDDEN", "client principals cannot publish")
    if not p.human or AD.is_workload(p):
        raise EngineError(403, "HUMAN_REQUIRED", "only a human publisher or tenant administrator starts a publication")
    if not p.roles & START_ROLES:
        raise EngineError(403, "FORBIDDEN", f"one of the roles {sorted(START_ROLES)} is required")


def preflight(services: Any, p: Principal, job: dict[str, Any]) -> str | None:
    """``None`` when the job may be started now, else the HELD reason. Raises ``EngineError`` for hard refusals
    (disabled platform, undeclared format)."""
    engine = services.engine
    tenant = p.scope.tenant_id
    ad = engine.adapter(job["platform"])  # disabled platforms: PlatformDenied -> EngineError(403)
    caps = ad.capabilities()
    if job["format"] not in caps.formats:
        raise EngineError(422, "FORMAT_NOT_SUPPORTED", f"{job['platform']} adapter does not declare format "
                          f"{job['format']!r}", {"declared": list(caps.formats)})
    with engine.db.scoped(tenant, job["brand_id"]) as conn:
        status = conn.execute(text("SELECT status FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                              {"t": tenant, "a": job["account_id"]}).scalar()
        if status is None:
            raise EngineError(404, "DESTINATION_NOT_FOUND", "destination account not found")
        if status in INELIGIBLE:
            return f"ACCOUNT_{str(status).upper()}"
        if job["approval_id"] is None:
            return "APPROVAL_REQUIRED"
        row = AD.load(conn, job["approval_id"])
        if row is None or (row["tenant_id"], row["brand_id"]) != (tenant, job["brand_id"]):
            return "APPROVAL_NOT_FOUND"
        why = AD.publish_authorization(conn, row, job["asset_sha256"],
                                       regulated_slugs=engine.settings.regulated_properties)
        if why:
            return why
    chk = ad.check_account(tenant, job["account_id"])
    return None if chk.ok else chk.code


def workflow_id(tenant_id: str, job: dict[str, Any]) -> str:
    from brain_nexus.workflows.dispatch import workflow_id_for

    return workflow_id_for("publication", tenant_id, f"{job['job_id']}:v{job['version']}")


def request_sha(job: dict[str, Any]) -> str:
    return hashlib.sha256(f"{job['job_id']}|{job['version']}|{job['asset_sha256']}".encode()).hexdigest()


def start_publication(services: Any, p: Principal, job_id: str, *, worker_config: Any = None,
                      connect: Any = None, now: datetime | None = None) -> dict[str, Any]:
    """Run the deterministic checks above, then start (queue) or run (inprocess) ``PublicationWorkflow``."""
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.publication import PublicationInput

    _check_caller(p)
    engine = services.engine
    job = engine.get(p, job_id)  # tenant / brand / account visibility
    base = {"workflow_id": None, "task_queue": None, "dispatch": None, "outcome": None, "synthetic": True,
            "live_publishing_enabled": False}
    if job["state"] == "PUBLISHED":
        return {**base, "status": "ALREADY_PUBLISHED", "reason": None, "job": job}
    if job["state"] not in STARTABLE:
        raise EngineError(409, "NOT_STARTABLE", f"publication job is {job['state']}")
    why = preflight(services, p, job)
    if why:
        held = engine.preflight_hold(p, job_id, why)
        return {**base, "status": "HELD", "reason": why, "job": held}
    wc = worker_config or load_worker_config()
    if wc.dispatch == "queue" and not wc.publisher_enabled:
        raise EngineError(409, "PUBLISHER_WORKER_DISABLED", "the publishing worker is switched off "
                          "(BN_PUBLISHER_WORKER_ENABLED): nothing was started")
    now = now or datetime.now(timezone.utc)
    wait_s = min(float(wc.dispatch_timeout_s), MAX_INPROCESS_WAIT_S)
    nb = job.get("not_before")
    nb_dt = datetime.fromisoformat(nb.replace("Z", "+00:00")) if nb else None
    if wc.dispatch != "queue" and nb_dt is not None and nb_dt > now + timedelta(seconds=wait_s):
        raise EngineError(409, "INPROCESS_SCHEDULE_UNSUPPORTED", "a publication scheduled beyond the in-process "
                          "wait needs BN_TEMPORAL_DISPATCH=queue (the in-process worker lives only for this call)",
                          {"not_before": nb, "max_wait_s": wait_s})
    tenant = p.scope.tenant_id
    wid = workflow_id(tenant, job)
    inp = PublicationInput(tenant_id=tenant, brand_id=job["brand_id"], job_id=str(job["job_id"]), not_before=nb)
    from brain_nexus.workflows.dispatch import DispatchConflict

    try:
        out = asyncio.run(_run(services, wc, inp, wid, request_sha(job), wait_s, connect))
    except DispatchConflict:
        raise EngineError(409, "IDEMPOTENCY_CONFLICT", "the job's workflow id belongs to a different request") from None
    except (OSError, RuntimeError, ConnectionError) as e:  # Temporal unreachable: nothing started, job untouched
        raise EngineError(503, "TEMPORAL_UNAVAILABLE", f"Temporal is not reachable ({type(e).__name__})") from None
    return {**base, **out, "reason": None, "job": engine.get(p, job_id)}


async def _run(services: Any, wc: Any, inp: Any, wid: str, sha: str, wait_s: float, connect: Any) -> dict[str, Any]:
    from temporalio.client import WorkflowFailureError
    from temporalio.worker import Worker

    from brain_nexus.workflows.dispatch import inprocess_queue_for, start_or_attach
    from brain_nexus.workflows.publication import PublicationActivities, PublicationWorkflow

    if connect is None:
        from brain_nexus.workflows.worker import connect
    client = await connect()
    if wc.dispatch == "queue":
        await start_or_attach(client, PublicationWorkflow.run, inp, workflow_id=wid, task_queue=wc.publisher_queue,
                              request_sha256=sha, execution_timeout=timedelta(days=400))
        return {"status": "STARTED", "workflow_id": wid, "task_queue": wc.publisher_queue, "dispatch": "queue"}
    queue = inprocess_queue_for(wid)
    acts = PublicationActivities(services)
    with ThreadPoolExecutor(max_workers=2) as ex:
        async with Worker(client, task_queue=queue, workflows=[PublicationWorkflow],
                          activities=[acts.publication_attempt, acts.publication_reconcile], activity_executor=ex):
            h = await start_or_attach(client, PublicationWorkflow.run, inp, workflow_id=wid, task_queue=queue,
                                      request_sha256=sha)
            try:
                res = await asyncio.wait_for(h.result(), timeout=wait_s)
            except asyncio.TimeoutError:
                return {"status": "PENDING_WORKER", "workflow_id": wid, "task_queue": queue, "dispatch": "inprocess"}
            except WorkflowFailureError as e:  # e.g. CREDENTIALS_NOT_IN_WORKER: the job itself is untouched
                cause = getattr(e.cause, "type", None) or type(e.cause).__name__
                return {"status": "FAILED", "workflow_id": wid, "task_queue": queue, "dispatch": "inprocess",
                        "outcome": {"state": None, "code": str(cause)[:64], "platform_ref": None, "history": []}}
    return {"status": "COMPLETED", "workflow_id": wid, "task_queue": queue, "dispatch": "inprocess",
            "outcome": {"state": res.get("state"), "code": res.get("code"), "platform_ref": res.get("platform_ref"),
                        "history": res.get("history") or []}}


__all__ = ["start_publication", "preflight", "workflow_id", "START_ROLES"]
