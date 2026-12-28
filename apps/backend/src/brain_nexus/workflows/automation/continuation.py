"""Mission 43 (OP-12; PROPOSED beyond RC4; sandbox, pre-T00): what follows a person's decision on an automated piece.

A production run stops at the independent approval, and only its requester may continue it. An automation has no
person to do that, so the approval service hands the decided run to Temporal (``AutomationRunWorkflow`` with
``resume=True``) and the brand's own ``automation_runner`` identity continues it: approved content gets its scheduling
preparation (publishing stays blocked), rejected content ends its run. The guards are read again first: a suspended
client, a takeover or an owner's OFF stops the continuation. A decision that could not be handed over (Temporal was
down, the client was suspended) is picked up by the client's next scheduled run (``sweep``).

``continue_run`` is idempotent: a run leaves ``awaiting_approval`` once, and a production run that was already
continued is only read.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.core import owner_toggles as OT
from brain_nexus.core import takeover as TK
from brain_nexus.core.clients import ClientError, ClientStore, _json, row

DECIDED = ("GO", "REJECTED")
REJECTED = "CONTENT_REJECTED"
SWEEP_LIMIT = 5
# production run status -> (automation run status, reason)
SETTLED = {"AWAITING_EVIDENCE": ("succeeded", None), "AWAITING_REVIEW": ("succeeded", None),
           "COMPLETED": ("succeeded", None), "REJECTED": ("held", REJECTED),
           "COMPLETED_WITH_HOLDS": ("held", "SCHEDULING_HELD"), "FAILED": ("failed", "CONTINUATION_FAILED")}
_DECISION = "detail->'result'->'waiting_for'->>'approval_id'"


def after_decision(db: Any, tenant_id: str, approval_id: str) -> str | None:
    """After the decision was committed: hand the automated run it belongs to over to Temporal. Never raises."""
    from brain_nexus.workflows.automation.runs import start_run_workflow

    try:
        with db.scoped(tenant_id) as conn:
            run = TK.automated_run_for_approval(conn, tenant_id, approval_id)
        if run is None or run["status"] != "awaiting_approval":
            return None
        return start_run_workflow(tenant_id, str(run["run_id"]), resume=True)
    except Exception:  # noqa: BLE001 - the decision stands; the next scheduled run of the client continues it
        return None


def decided(store: Any, tid: str, limit: int = SWEEP_LIMIT) -> list[str]:
    """Runs of this client that a person decided on and nothing continued yet, oldest first."""
    with store.db.scoped(tid) as conn:
        return [str(x) for x in conn.execute(text(
            f"SELECT r.run_id FROM automation_runs r JOIN approvals a ON a.tenant_id=r.tenant_id AND"
            f" a.approval_id::text = r.{_DECISION} WHERE r.tenant_id=:t AND r.status='awaiting_approval' AND"
            " (a.decision IN ('GO','REJECTED') OR (a.decision='PENDING' AND EXISTS (SELECT 1 FROM ai_piece_listenings l WHERE l.tenant_id=a.tenant_id"
            " AND l.approval_id=a.approval_id AND l.asset_sha256=a.asset_sha256))) ORDER BY a.decision='PENDING', r.created_at LIMIT :n"), {"t": tid, "n": limit}).scalars()]


def _heard(conn: Any, svc: Any, tid: str, run: dict[str, Any], aid: str) -> bool:
    """Mission 47 (PROPOSED ADR-0080): somebody listened to this open spoken piece, and nothing else stands in its way as a routine piece."""
    from brain_nexus.core import ai_governance as AG
    from brain_nexus.core.content_items import FORMAT_PLATFORM

    a = conn.execute(text("SELECT a.property_id, a.asset_sha256, (SELECT e.objective->>'pipeline' FROM ai_review_cases c JOIN brain_executions e ON"
                          " e.execution_id=c.production_run_id AND e.tenant_id=c.tenant_id WHERE c.tenant_id=a.tenant_id AND c.approval_id=a.approval_id ORDER BY c.seq DESC LIMIT 1)"
                          " AS pipeline FROM approvals a WHERE a.tenant_id=:t AND a.approval_id=:a"), {"t": tid, "a": uuid.UUID(aid)}).mappings().first()
    return (a is not None and AG.heard(conn, tid, aid, a["asset_sha256"]) is not None and AG.routine_release(
        conn, tenant_id=tid, brand_id=run["brand_id"], property_id=a["property_id"], approval_id=aid, asset_sha256=a["asset_sha256"],
        platform=str(FORMAT_PLATFORM.get(a["pipeline"]) or "unknown"), regulated_slugs=svc.settings.regulated_properties).passed)


def sweep(svc: Any, app: Any, store: Any, tid: str) -> list[dict[str, Any]]:
    """Continue what was decided while nothing could. One failure never stops the others or the schedule."""
    try:
        rids = decided(store, tid)
    except Exception as e:  # noqa: BLE001 - the slot itself has run; the next scheduled run looks again
        logging.getLogger(__name__).warning("the look for decided runs failed: %s", type(e).__name__)
        return []
    out = []
    for rid in rids:
        try:
            out.append(continue_run(svc, app, store, tid, rid))
        except Exception as e:  # noqa: BLE001 - tried again by the next scheduled run
            out.append({"run_id": rid, "status": "awaiting_approval", "reason": type(e).__name__})
    return out


def _settle(store: Any, tid: str, run: dict[str, Any], actor: str, status: str, code: str | None,
            facts: dict[str, Any]) -> dict[str, Any]:
    rid = str(run["run_id"])
    with store.db.scoped(tid) as conn:
        if status == "succeeded" and TK.is_stale(conn, tid, run["brand_id"], run, lock="share"):
            status, code = "held", TK.FENCED  # a person took over while the run was being continued
        n = conn.execute(text(
            "UPDATE automation_runs SET status=:s, error_code=:e, finished_at=now(), detail = detail || CAST(:d AS jsonb)"
            " WHERE tenant_id=:t AND run_id=:r AND status='awaiting_approval'"),
            {"s": status, "e": code, "d": _json({"continued": facts}), "t": tid, "r": uuid.UUID(rid)}).rowcount
        if n:
            conn.execute(text("UPDATE automation_schedule_fires SET run_status=:s, updated_at=now()"
                              " WHERE tenant_id=:t AND run_id=:r"), {"s": status, "t": tid, "r": uuid.UUID(rid)})
            store._audit(conn, tid, run["brand_id"], actor, "automation.run_continued", rid,
                         {"status": status, "error_code": code, **facts})
    return {"run_id": rid, "status": status, "reason": code}


def _release_topic(store: Any, tid: str, brand: str, production_run_id: str, actor: str) -> None:
    """A finished test leaves the calendar (Mission 44, D-42): its entry held back the automation's real run of that topic."""
    from brain_nexus.publishing.calendar import CalendarError, CalendarStore

    with store.db.scoped(tid, brand) as conn:
        entry = conn.execute(text("SELECT result->'state'->'entry'->>'entry_id' FROM brain_executions WHERE tenant_id=:t AND"
                                  " execution_id=:e"), {"t": tid, "e": uuid.UUID(str(production_run_id))}).scalar()
    if entry is None:
        return
    try:
        CalendarStore(store.db, store.settings).cancel_entry(tid, brand, entry, actor=actor, reason="the test run has ended",
                                                             correlation_id=str(production_run_id))
    except CalendarError:
        pass  # already cancelled


def continue_run(svc: Any, app: Any, store: Any, tid: str, run_id: str) -> dict[str, Any]:
    """Returns run_id, status and reason. ``ClientError`` when a guard refuses: the run keeps waiting."""
    from brain_nexus.agents.central_brain.production_b9c import (ProductionAdvance, ProductionCoordinator,
                                                                 ProductionError)
    from brain_nexus.workflows.automation.runner_identity import runner_principal, runner_session

    rid = uuid.UUID(str(run_id))
    with store.db.scoped(tid) as conn:
        r = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND run_id=:r"),
                         {"t": tid, "r": rid}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "run not found")
        run = row(r)
        result = run["detail"].get("result") or {}
        aid, prod = TK.waiting_approval_id(run["detail"]), result.get("run_id")
        decision = conn.execute(text("SELECT decision FROM approvals WHERE tenant_id=:t AND approval_id=:a"),
                                {"t": tid, "a": uuid.UUID(aid)}).scalar() if aid else None
        if run["status"] != "awaiting_approval" or not prod or (decision not in DECIDED and not (decision == "PENDING" and _heard(conn, svc, tid, run, aid))):
            return {"run_id": str(rid), "status": run["status"], "reason": run["error_code"]}
        test = run["trigger"] == "test"
        ClientStore.require_executable(conn, tid, synthetic_test=test, brand=run["brand_id"], new_work=False)
        fenced = TK.is_stale(conn, tid, run["brand_id"], dict(r), lock="share")
        if not fenced and OT.off_ref(conn, tid, run["brand_id"], "automation", str(run["automation_id"])):
            raise ClientError(409, OT.OFF_CODE, "an owner switched this client, brand or automation OFF")
    p = runner_principal(tid, run["brand_id"], f"run:{rid}")
    facts = {"decision": decision, "production_run_id": prod}
    if fenced:
        return _settle(store, tid, run, p.actor_id, "held", TK.FENCED, facts)
    if test:  # a test ends with the decision: it prepares no schedule
        ok = decision in ("GO", "PENDING")  # PENDING: somebody listened to a checked routine piece
        _release_topic(store, tid, run["brand_id"], prod, p.actor_id)
        return _settle(store, tid, run, p.actor_id, "succeeded" if ok else "held", None if ok else REJECTED, facts)
    with runner_session(p) as authorization:
        coord = ProductionCoordinator(svc, app, {"authorization": authorization})
        view = coord.get(p, prod)
        if view["run_status"] in ("AWAITING_APPROVAL", "RUNNING"):  # RUNNING: a worker died while continuing it
            try:
                view = coord.advance(p, prod, ProductionAdvance())
            except ProductionError as e:
                if e.code != "RUN_FINISHED":
                    raise
                view = coord.get(p, prod)
    status, code = SETTLED.get(view["run_status"], ("awaiting_approval", None))
    if status == "awaiting_approval":
        raise RuntimeError(f"the production run is still {view['run_status']}")
    return _settle(store, tid, run, p.actor_id, status, code, {**facts, "run_status": view["run_status"]})


__all__ = ["REJECTED", "after_decision", "continue_run", "decided", "sweep"]
