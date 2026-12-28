"""W02/W03 research (Batch 4 lane E): context facts, step inputs (by step index), finalizers and the approval hook.

Context (prepare), read in the requester's tenant/brand scope (forced RLS):

* ``research_request``: the structured request (sources, records, signals, audience context are caller data; the
  note is sanitized). Nothing is fetched: every source goes through the source connector gateway (real disabled).
* ``as_of``: the system clock (expiry and SLA are computed against it).
* ``research_seen``: record ids (W02) or signal ids (W03) of this brand's earlier live runs of the same workflow,
  per execution (the input builder excludes the current one): repeated ids are replays, never double counted. A run
  a person refused or took back is no live run: what it held can be entered again.
* ``research_entered`` (W03, only when there is any): what became of each of those runs, for the person who enters one again.
* ``research_history`` (Mission 45, only when there is any): the usable entries of runs a person approved; they join the
  baseline and the trends of the next run (``research_history.py``).

Finalize checks the sealed hash chain of every step, then writes one PENDING approval (author = the requester) or
ends HELD: W02 with no admissible source at all (connector stopped, routed to W04); W03 with nothing to queue
(conflicting evidence -> hold for clarification; pending evidence / unavailable connector -> W04). Nothing is
published, dispatched or written to memory, even after GO.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import research_history
from brain_nexus.agents.central_brain.analytics_pipeline import _insert_approval, _item, _now, _val
from brain_nexus.agents.central_brain.contracts import ContextItem, ExecutionContext, ExecutionPlan, ObjectiveRequest, Trust
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_analytics import chain_ok
from brain_nexus.agents.central_brain.skills_research import ENTERED_BEFORE, TRADE_CALL, announcement_keys

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_SEEN_RUNS = 100
LIVE_STATUSES = ("RECEIVED", "PLANNED", "RUNNING", "AWAITING_APPROVAL", "COMPLETED", "DRAFT", "NEEDS_REVIEW")
TURNED_DOWN = ("REJECTED", "REVOKED")  # the decision; the run itself keeps its status
STEPS = {"W02": 6, "W03": 5}
PENDING_TEXT = {"W02": "historical backfill evidence recorded; pending independent human approval",
                "W03": "verified opportunities queued; pending independent human approval (nothing dispatched)"}


def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    r = req.research
    assert r is not None
    d = r.model_dump(mode="json")
    note, notes = sanitize(r.note) if r.note else (None, [])
    d["note"], d["note_notes"] = (note or None) and note[:500], notes
    return d


def seen_from_rows(rows: list[dict[str, Any]], workflow: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in rows:
        a = (r.get("objective") or {}).get("research") or {}
        if a.get("workflow") != workflow or r.get("status") not in LIVE_STATUSES or r.get("approval_decision") in TURNED_DOWN:
            continue
        key, idk = ("records", "record_id") if workflow == "W02" else ("signals", "signal_id")
        rows_in = a.get(key) or []
        if workflow == "W03" and r.get("result"):  # held back for want of an answer about AI: it may be entered again with the answer
            rows_in = [x for x in rows_in if research_history.no_ai(r, [str(x["source_id"])]) is None]
        out[str(r["execution_id"])] = [x[idk] for x in rows_in] + ([k for x in rows_in for k in announcement_keys(x)] if workflow == "W03" else [])
    return out


def entered_from_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """What became of each run: it waits for a decision, is approved or still runs, under which title and since when."""
    out = {}
    for r in rows:
        decision, at = r.get("approval_decision"), r.get("created_at")
        at = at.astimezone(timezone.utc) if isinstance(at, datetime) else None
        state = ("approved" if decision == "GO" else "waiting" if decision == "PENDING" else
                 "running" if r.get("status") in ("RECEIVED", "PLANNED", "RUNNING") else "entered")
        out[str(r["execution_id"])] = {"state": state, "title": str((r.get("result") or {}).get("title") or "Observed demand"),
                                       "since": f"{at.day} {at:%B %Y, %H:%M} UTC" if at else "an earlier day"}
    return out


def research_rows(brain: CentralBrain, tenant: str, brand: str, workflow: str) -> list[dict[str, Any]]:
    from brain_nexus.agents.central_brain.store import COLUMNS

    with brain.db.scoped(tenant, brand) as conn:
        return [dict(r) for r in conn.execute(text(
            f"SELECT {COLUMNS}, (SELECT a.decision FROM approvals a WHERE a.approval_id = brain_executions.approval_id AND"
            " a.tenant_id = brain_executions.tenant_id) AS approval_decision FROM brain_executions WHERE tenant_id=:t AND brand_id=:b"
            " AND objective->'research'->>'workflow' = :w ORDER BY created_at DESC LIMIT :n"),
            {"t": tenant, "b": brand, "w": workflow, "n": MAX_SEEN_RUNS}).mappings().all()]


def research_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    fact = request_fact(req)
    wf = fact["workflow"]
    runs = research_history.approved_runs(brain.db, tenant, brand, wf)
    earlier = research_history.records_of(runs) if wf == "W02" else research_history.signals_of(runs)
    known = (_item("research_history", earlier, f"db:brain_executions ({wf} runs of this brand a person approved)"),) if earlier else ()
    rows = research_rows(brain, tenant, brand, wf)
    entered = entered_from_rows(rows) if wf == "W03" else {}
    if entered:
        known = (*known, _item("research_entered", entered, "db:brain_executions, approvals (what became of the earlier entries)"))
    return (*known, _item("research_request", fact, "request:research (sources/records/signals/note are data)",
                  Trust.UNTRUSTED),
            _item("as_of", {"utc": _now()}, "system:clock"),
            _item("research_seen", seen_from_rows(rows, wf),
                  f"db:brain_executions ({wf} runs of this brand; replay detection)"))


# ---- step inputs ------------------------------------------------------------------------------------
def _scope(ctx: ExecutionContext) -> dict[str, Any]:
    return {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "", "property_id": ctx.scope.property_id}


def _seen(ctx: ExecutionContext, execution_id: str) -> list[str]:
    seen = _val(ctx, "research_seen", {}) or {}
    return sorted({i for eid, ids in seen.items() if eid != execution_id for i in ids})


def _entered(ctx: ExecutionContext, execution_id: str) -> dict[str, dict[str, str]]:
    """Every id and announcement of the earlier runs with what became of it."""
    of_run, out = _val(ctx, "research_entered", {}) or {}, {}
    for eid, ids in (_val(ctx, "research_seen", {}) or {}).items():
        for i in ids if eid != execution_id and eid in of_run else ():
            out.setdefault(i, of_run[eid])
    return out


def w02_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = _val(ctx, "research_request", {})
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    windows = {"demand_start_at": req.get("demand_window_start_at"), "demand_end_at": req.get("demand_window_end_at"),
               "content_start_at": req.get("content_window_start_at"),
               "content_end_at": req.get("content_window_end_at")}
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    idx = step.workflow_step_index
    known = [{k: v for k, v in x.items() if k != "run_id"} for x in _val(ctx, "research_history", [])]
    if idx == 1:
        return {"scope": scope, "as_of": as_of, "sources": list(req.get("sources") or [])}
    if idx == 2:
        return {"scope": scope, "windows": windows, "authorization": by[1]}
    if idx == 3:
        return {"scope": scope, "as_of": as_of, "sources": list(req.get("sources") or []),
                "records": list(req.get("records") or []), "queue": by[2]}
    if idx == 4:
        return {"scope": scope, "as_of": as_of, "seen_record_ids": _seen(ctx, execution_id), "manifests": by[3], "history": known}
    if idx == 5:
        return {"scope": scope, "as_of": as_of, "authorization": by[1], "validated": by[4]}
    if idx == 6:
        return {"scope": scope, "as_of": as_of, "windows": windows, "validated": by[4], "registry": by[5],
                "route_to_w04": list(by[1].get("route_to_w04") or []),
                "history": known}
    raise KeyError((step.role_id, step.capability_id))


def w03_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = _val(ctx, "research_request", {})
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    prop = _val(ctx, "property", {}) or {}
    idx = step.workflow_step_index
    if idx == 1:
        return {"scope": scope, "as_of": as_of, "sources": list(req.get("sources") or []),
                "signals": list(req.get("signals") or []), "seen_signal_ids": _seen(ctx, execution_id), "entered": _entered(ctx, execution_id),
                "earlier": [{k: v for k, v in x.items() if k != "run_id"} for x in _val(ctx, "research_history", [])]}
    if idx == 2:
        return {"scope": scope, "candidates": by[1]}
    if idx == 3:
        return {"scope": scope, "audience": list(req.get("audience") or []), "verification": by[2]}
    if idx == 4:
        return {"scope": scope, "as_of": as_of, "regulated": prop.get("risk_class") == "REGULATED", "candidates": by[1],
                "verification": by[2], "audience": by[3]}
    if idx == 5:
        return {"scope": scope, "as_of": as_of, "regulated": prop.get("risk_class") == "REGULATED",
                "opportunities": by[4], "audience": by[3]}
    raise KeyError((step.role_id, step.capability_id))


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
                execution_id: str = "") -> dict[str, Any]:
    fn = {"W02": w02_inputs, "W03": w03_inputs}.get(plan.workflow_id)
    if fn is None:
        raise KeyError(plan.workflow_id)
    return fn(plan, step, ctx, prior, execution_id)


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": cls, "message": message}}, {}


def _outs(plan: ExecutionPlan, outputs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [outputs.get(s.step_id) or {} for s in sorted(plan.steps, key=lambda s: s.workflow_step_index)]


def finalize_w02(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = _outs(plan, outputs)
    if len(outs) != 6 or not chain_ok(outs):
        return _fail("final validation failed: W02 authorization/queue/manifest/validation/evidence/brief hash chain "
                     "mismatch")
    auth, queue, man, val, reg, brief = outs
    lines = [f"Historical backfill: {auth['authorized']} admitted source(s), {auth['gaps']} gap(s), "
             f"{auth['refused']} refused; {len(queue['items'])} queue item(s).",
             f"Fetch outcomes: {man['by_outcome']} (delayed/unavailable/failed are reported, never zero); "
             f"{man['secrets_withheld']} record(s) withheld for secret-like content.",
             f"Records: {val['usable']} usable, {val['missing']} missing (MISSING, never 0), {val['rejected']} "
             f"rejected, {val['conflicts']} in conflict.",
             *brief["statements"],
             f"Evidence registry {reg['registry_id']}: {len(reg['searchable_after_approval'])} record(s) searchable "
             f"after approval, {len(reg['reporting_only'])} reporting-only, {len(reg['exclusions'])} exclusion(s); "
             "nothing was written to memory.",
             "Approve to make the evidence searchable for this brand; reject to discard it. Nothing was fetched from "
             "a network, published or billed."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    result = {"kind": "historical_backfill", "workflow": "W02", "title": f"Historical backfill ({brief['evidence_status']})",
              "payload": payload, "payload_sha256": psha, "evidence_status": brief["evidence_status"],
              "sources": auth["rows"], "route_to_w04": auth["route_to_w04"], "queue": queue["items"],
              "manifests": [{k: v for k, v in m.items() if k != "records"} for m in man["manifests"]],
              "coverage": val["coverage"], "records": val["records"], "evidence_registry": reg,
              "baselines": brief["baselines"], "coverage_gaps": brief["coverage_gaps"], "day1_hold": False,
              "approval_level": plan.approval.level, "independent_approval_required": True, "findings": [],
              "claims": [], "applied": False, "published": False, "synthetic": True}
    if auth["authorized"] == 0:
        return "HELD", {"result": result, "failure": {
            "failure_class": "POLICY_HOLD", "code": "SOURCE_NOT_AUTHORIZED", "route_to": "W04",
            "message": "no admissible source: every connector stopped or refused; gaps routed to W04 manual evidence"}}, {
            "evidence_status": brief["evidence_status"]}
    approval_id = _insert_approval(brain, row, psha, f"Historical backfill {brief['evidence_status']}",
                                   plan.approval.level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "evidence_status": brief["evidence_status"]}


def finalize_w03(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = _outs(plan, outputs)
    if len(outs) != 5 or not chain_ok(outs):
        return _fail("final validation failed: W03 candidate/dossier/audience/opportunity/queue hash chain mismatch")
    cand, ver, aud, opp, q = outs
    by_status: dict[str, int] = {}
    for c in cand["candidates"]:
        by_status[c["status"]] = by_status.get(c["status"], 0) + 1
    held = [d for d in ver["dossiers"] if d["status"] == "CONFLICTING"]
    synthetic_only = bool(opp["opportunities"]) and all(o["synthetic"] for o in opp["opportunities"])
    lines = [f"Live signals: {by_status} (expired -> revalidate or archive; duplicates ignored).",
             f"Dossiers: {ver['verified']} verified, {ver['pending']} pending evidence (never stated as fact), "
             f"{ver['conflicting']} held for clarification (conflicting evidence).",
             f"Audience context: {len(aud['accepted'])} aggregate consented item(s) accepted, {len(aud['rejected'])} "
             "rejected; no individual or sensitive profiling.",
             f"{len(opp['opportunities'])} opportunity(ies) with rationale and expiry; {len(opp['not_scored'])} not "
             "scored.", *q["statements"]]
    if synthetic_only:
        lines.insert(0, "SYNTHETIC ONLY: every opportunity rests on synthetic test signals.")
    if cand["route_to_w04"]:
        lines.append("Routed to W04 (unavailable or unentitled connector): " + ", ".join(cand["route_to_w04"]) + ".")
    lines.append("Approve to accept the queue for planning; reject to discard it. Nothing is published or "
                 "dispatched automatically.")
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    result = {"kind": "signal_opportunities", "workflow": "W03", "title": f"Observed demand ({len(q['items'])})",
              "payload": payload, "payload_sha256": psha, "candidates": cand["candidates"],
              "sources": cand["sources"], "polling_targets": cand["polling_targets"], "fetches": cand["fetches"],
              "route_to_w04": cand["route_to_w04"], "dossiers": ver["dossiers"], "audience": aud,
              "opportunities": opp["opportunities"], "observed": opp.get("observed") or [], "not_scored": opp["not_scored"], "queue": q["items"],
              "held_for_clarification": [d["signal_id"] for d in held], "evidence_synthetic_only": synthetic_only,
              "approval_level": plan.approval.level, "independent_approval_required": True, "findings": [],
              "claims": [], "applied": False, "published": False, "synthetic": True}
    again = list(dict.fromkeys(c["reasons"][1] for c in cand["candidates"] if ENTERED_BEFORE in c["reasons"][:1]))
    if not q["items"]:
        code, msg = (("CONFLICTING_EVIDENCE", "conflicting evidence: held; clarification requested") if held else
                     ("PENDING_EVIDENCE", "no verified signal: pending evidence (route to W04 manual evidence)")
                     if ver["pending"] else
                     ("TRADE_CALL_REFUSED", "the observation reads like a call to buy or sell; that is never used")
                     if any(TRADE_CALL in c["reasons"] for c in cand["candidates"]) else
                     ("SIGNAL_ENTERED_BEFORE", " ".join(again[:3])) if again else
                     ("NO_CANDIDATE_SIGNAL", "no admissible, unexpired candidate signal (nothing to queue)"))
        return "HELD", {"result": result, "failure": {"failure_class": "POLICY_HOLD", "code": code, "message": msg,
                                                      "route_to": "W04" if code not in ("CONFLICTING_EVIDENCE", "TRADE_CALL_REFUSED", "SIGNAL_ENTERED_BEFORE") else None}}, {
            "queued": 0}
    approval_id = _insert_approval(brain, row, psha, f"Observed demand ({len(q['items'])})", plan.approval.level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "queued": len(q["items"])}


def finalize_research(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                      outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    return {"W02": finalize_w02, "W03": finalize_w03}[plan.workflow_id](brain, row, plan, outputs)


def on_research_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution only. A GO never fetches, publishes, dispatches or writes memory."""
    return {"workflow": row.get("spec_workflow_id"), "approved": decision == "GO", "approver_id": actor,
            "recorded_only": True, "applied": False, "published": False, "dispatched": False}


__all__ = ["research_context", "step_inputs", "finalize_research", "on_research_decision", "request_fact",
           "entered_from_rows", "seen_from_rows", "PENDING_TEXT"]
