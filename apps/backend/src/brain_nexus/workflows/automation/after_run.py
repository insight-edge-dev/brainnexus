"""Mission 43 (OP-12; PROPOSED beyond RC4; sandbox, pre-T00): what an automation does after a run ended well.

Two nodes compile to ``plan["after_run"]``: ``brand_memory_storage`` (the topic joins the brand's content history,
quarantined and pending approval) and ``sub_workflow`` (one run of another automation of the same brand, with every
guard of its own). Both run after the run reached its approval or succeeded, never after a failure, a hold or a test.
``finish`` is idempotent: the child run has a fixed key, the memory item a fixed source reference, and the outcome is
recorded once in ``detail.after_run``, so a worker that died in between repeats nothing.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import ClientError, _json, row

MAX_CHAIN = 3  # a run, the run it started, and the run that one started
DONE = ("awaiting_approval", "succeeded")


def _topic(run: dict[str, Any]) -> str | None:
    d = run.get("detail") or {}
    return (d.get("result") or {}).get("topic") or (d.get("plan") or {}).get("topic_hint")


def _remember(store: Any, tid: str, run: dict[str, Any], topic: str | None) -> dict[str, Any]:
    from brain_nexus.memory.brand_memory import BrandMemory
    from brain_nexus.workflows.automation.runner_identity import runner_principal

    if not topic:
        return {"status": "skipped", "reason": "TOPIC_NOT_REPORTED"}
    ref, brand = f"automation-run:{run['run_id']}", run["brand_id"]
    with store.db.scoped(tid, brand) as conn:
        have = conn.execute(text("SELECT item_id FROM memory_items WHERE tenant_id=:t AND brand_id=:b AND source_ref=:s"
                                 " ORDER BY created_at LIMIT 1"), {"t": tid, "b": brand, "s": ref}).scalar()
    if have is None:
        plan = run["detail"]["plan"]
        have = BrandMemory(store.db).record_content(
            runner_principal(tid, brand, f"run:{run['run_id']}"), brand, title=topic[:200],
            content=f"{topic}\nFormat: {plan.get('pipeline')}. Produced by an automation, not approved yet.",
            source_ref=ref, tags=("automation", str(plan.get("pipeline"))))
    return {"status": "stored", "memory_item_id": str(have), "trust": "quarantined"}


def _start_child(store: Any, tid: str, run: dict[str, Any], step: dict[str, Any], topic: str | None) -> dict[str, Any]:
    from brain_nexus.workflows.automation.runner_identity import runner_principal
    from brain_nexus.workflows.automation.runs import start_run_workflow

    target, brand = step["automation_id"], run["brand_id"]
    ctx = run["detail"]["plan"].get("event_context") or {}
    chain = [*(ctx.get("chain") or []), str(run["automation_id"])]
    if target in chain:
        return {"status": "refused", "automation_id": target, "reason": "SUB_WORKFLOW_CYCLE"}
    if len(chain) >= MAX_CHAIN:
        return {"status": "refused", "automation_id": target, "reason": "SUB_WORKFLOW_DEPTH"}
    if step.get("topic", "same") == "same" and not topic:
        return {"status": "refused", "automation_id": target, "reason": "TOPIC_NOT_REPORTED"}
    try:
        with store.db.scoped(tid) as conn:
            a = store._automation(conn, tid, target)
            if a["brand_id"] != brand:
                raise ClientError(404, "NOT_FOUND", "automation not found in this brand")
            child, created = store._guard_and_queue(
                conn, runner_principal(tid, brand, f"run:{run['run_id']}"), tid, a, trigger="event",
                idem=f"event:sub_workflow:{run['run_id']}:{target}", account_id=None,
                topic=topic if step.get("topic", "same") == "same" else None,
                event={"event": "sub_workflow", "reference": str(run["run_id"]), "chain": chain})
    except ClientError as e:  # the first run stands; the record says why nothing followed
        return {"status": "refused", "automation_id": target, "reason": e.code}
    if created:
        start_run_workflow(tid, str(child["run_id"]))  # after the commit; without Temporal the tick takes the run
    return {"status": "queued", "automation_id": target, "run_id": str(child["run_id"])}


def finish(store: Any, tid: str, run_id: str) -> list[dict[str, Any]]:
    """Do what the run's plan asks for after a good end. Returns and records one outcome per node; [] when there is
    nothing to do or it was done already."""
    rid = uuid.UUID(str(run_id))
    with store.db.scoped(tid) as conn:
        r = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND run_id=:r"),
                         {"t": tid, "r": rid}).mappings().first()
    if r is None:
        return []
    run = row(r)
    steps = (run["detail"].get("plan") or {}).get("after_run") or []
    if not steps or run["detail"].get("after_run") or run["status"] not in DONE:
        return []
    topic, out = _topic(run), []
    for s in steps:
        if run["trigger"] == "test":
            res = {"status": "skipped", "reason": "TEST_RUN"}
        elif s["type"] == "brand_memory_storage":
            res = _remember(store, tid, run, topic)
        else:
            res = _start_child(store, tid, run, s, topic)
        out.append({"node": s["node"], "type": s["type"], **res})
    with store.db.scoped(tid) as conn:
        n = conn.execute(text("UPDATE automation_runs SET detail = detail || CAST(:d AS jsonb) WHERE tenant_id=:t AND"
                              " run_id=:r AND NOT detail ? 'after_run'"),
                         {"d": _json({"after_run": out}), "t": tid, "r": rid}).rowcount
        if n:
            store._audit(conn, tid, run["brand_id"], "system:automation-after-run", "automation.run_followed_up",
                         str(rid), {"outcomes": [{k: v for k, v in o.items() if k != "node"} for o in out]})
    return out


__all__ = ["MAX_CHAIN", "finish"]
