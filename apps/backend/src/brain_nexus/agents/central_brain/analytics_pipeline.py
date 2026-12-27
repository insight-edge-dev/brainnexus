"""W16/W17/W18 analytics: context facts, step inputs (by step index), finalizers and the approval hook.

Context (prepare), all read in the requester's tenant/brand scope (forced RLS):

* ``analytics_request``: the structured request (observations/events are caller data; the note is sanitized).
* ``analytics_channels``: the brand's channel configuration (``channels_for_brand``: state, platform).
* ``analytics_seen``: observation/event ids of this brand's earlier live runs of the same workflow, per
  execution (the input builder excludes the current execution): repeated ids are replays, never double counted.
* ``analytics_sources`` (W18 only): the named W16/W17 executions with their status, approval decision, approver
  and result facts. W18 refuses any source that is not a human-approved (GO) W16/W17 run by someone other than
  the requester, that has insufficient evidence, or whose evidence is synthetic only (never synthetic-as-real).

Finalize checks the sealed hash chain of every step, then writes one PENDING approval (author = the requester)
or, with insufficient evidence, ends HELD with an explicit "insufficient evidence" result. Nothing is applied:
an approved W18 proposal is recorded only (no strategy, schedule, prompt, memory or publication change).
"""

from __future__ import annotations

import hashlib
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_analytics import beyond_reporting, chain_ok

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_SEEN_RUNS = 100
LIVE_STATUSES = ("RECEIVED", "PLANNED", "RUNNING", "AWAITING_APPROVAL", "COMPLETED", "DRAFT", "NEEDS_REVIEW")
STEPS = {"W16": 6, "W17": 5, "W18": 7}
PENDING_TEXT = {"W16": "metric report recorded; pending independent human approval",
                "W17": "attribution and outcome report recorded; pending independent human approval",
                "W18": "optimization proposal recorded; pending human approval (never applied automatically)"}


def _now() -> str:
    from brain_nexus.core.contracts import format_utc, utc_now_ms

    return format_utc(utc_now_ms())


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    a = req.analytics
    assert a is not None
    d = a.model_dump(mode="json")
    note, notes = sanitize(a.note) if a.note else (None, [])
    d["note"], d["note_notes"] = (note or None) and note[:500], notes
    return d


def seen_from_rows(rows: list[dict[str, Any]], workflow: str) -> dict[str, list[str]]:
    """Per execution: the observation ids (W16) or event ids (W17) it carried."""
    out: dict[str, list[str]] = {}
    for r in rows:
        a = (r.get("objective") or {}).get("analytics") or {}
        if a.get("workflow") != workflow or r.get("status") not in LIVE_STATUSES:
            continue
        ids = [o["observation_id"] for o in a.get("observations") or []] if workflow == "W16" else \
            [e["event_id"] for e in a.get("events") or []]
        out[str(r["execution_id"])] = ids
    return out


def analytics_rows(brain: CentralBrain, tenant: str, brand: str, workflow: str) -> list[dict[str, Any]]:
    from brain_nexus.agents.central_brain.store import COLUMNS

    with brain.db.scoped(tenant, brand) as conn:
        return [dict(r) for r in conn.execute(text(
            f"SELECT {COLUMNS} FROM brain_executions WHERE tenant_id=:t AND brand_id=:b"
            " AND objective->'analytics'->>'workflow' = :w ORDER BY created_at DESC LIMIT :n"),
            {"t": tenant, "b": brand, "w": workflow, "n": MAX_SEEN_RUNS}).mappings().all()]


def _approvals(brain: CentralBrain, tenant: str, brand: str, ids: list[Any]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    with brain.db.scoped(tenant, brand) as conn:
        return {str(r["approval_id"]): dict(r) for r in conn.execute(text(
            "SELECT approval_id, decision, approver_id, author_id, asset_sha256 FROM approvals"
            " WHERE approval_id = ANY(:ids)"), {"ids": ids}).mappings()}


def source_fact(row: dict[str, Any] | None, execution_id: str, approval: dict[str, Any] | None) -> dict[str, Any]:
    """One W18 source as W18 sees it: the verified (approved) result facts, or why it cannot be used."""
    if row is None:
        return {"execution_id": execution_id, "found": False, "workflow": None, "status": None,
                "approval_decision": None, "approver_id": None, "requester_id": None, "payload_sha256": None,
                "approved_sha256": None, "verdict": None, "measurement_changed": False, "facts": [],
                "window_start_at": None, "window_end_at": None}
    res = row.get("result") or {}
    return {"execution_id": str(row["execution_id"]), "found": True, "workflow": row.get("spec_workflow_id"),
            "status": row["status"], "approval_decision": (approval or {}).get("decision"),
            "approver_id": (approval or {}).get("approver_id"), "requester_id": row.get("actor_id"),
            "payload_sha256": res.get("payload_sha256"), "approved_sha256": (approval or {}).get("asset_sha256"),
            "verdict": res.get("verdict"), "measurement_changed": bool(res.get("measurement_changed")),
            "facts": beyond_reporting(res.get("facts") or []), "window_start_at": res.get("window_start_at"),
            "window_end_at": res.get("window_end_at")}


def analytics_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    from brain_nexus.sandbox.service import channels_for_brand  # single source of channel config

    tenant, brand = p.scope.tenant_id, req.brand_id
    fact = request_fact(req)
    wf = fact["workflow"]
    chans = [{"channel_id": c["channel_id"], "platform": c["platform"], "state": c["state"]}
             for c in channels_for_brand(brand)]
    items = [_item("analytics_request", fact, "request:analytics (observations/events/note are data)", Trust.UNTRUSTED),
             _item("as_of", {"utc": _now()}, "system:clock"),
             _item("analytics_channels", chans, "config:channels_for_brand")]
    if wf in ("W16", "W17"):
        items.append(_item("analytics_seen", seen_from_rows(analytics_rows(brain, tenant, brand, wf), wf),
                           f"db:brain_executions ({wf} runs of this brand; replay detection)"))
    else:
        rows = {sid: brain.store.get(tenant, brand, sid) for sid in fact["source_execution_ids"]}
        appr = _approvals(brain, tenant, brand, [r["approval_id"] for r in rows.values() if r and r.get("approval_id")])
        srcs = [source_fact(r, sid, appr.get(str(r["approval_id"])) if r and r.get("approval_id") else None)
                for sid, r in rows.items()]
        items.append(_item("analytics_sources", srcs, "db:brain_executions+approvals (brand-scoped, RLS)"))
    return tuple(items)


# ---- step inputs ------------------------------------------------------------------------------------
def _scope(ctx: ExecutionContext) -> dict[str, Any]:
    return {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "", "property_id": ctx.scope.property_id}


def _seen(ctx: ExecutionContext, execution_id: str) -> list[str]:
    seen = _val(ctx, "analytics_seen", {}) or {}
    return sorted({i for eid, ids in seen.items() if eid != execution_id for i in ids})


def _disabled(ctx: ExecutionContext) -> list[str]:
    from brain_nexus.agents.central_brain.compliance import disabled_platforms

    return sorted(disabled_platforms(_val(ctx, "brand_policy", {"rules": []}).get("rules") or []))


def w16_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = _val(ctx, "analytics_request", {})
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    window = {"start_at": req.get("window_start_at"), "end_at": req.get("window_end_at")}
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    obs = [{k: v for k, v in o.items()} for o in req.get("observations") or []]
    idx = step.workflow_step_index
    if idx == 1:
        return {"scope": scope, "as_of": as_of, "channels": _val(ctx, "analytics_channels", []),
                "disabled_platforms": _disabled(ctx),
                "requested": [{"platform": o["platform"], "channel_id": o["channel_id"], "metric": o["metric"]}
                              for o in obs]}
    if idx == 2:
        return {"scope": scope, "as_of": as_of, "window": window, "observations": obs,
                "seen_observation_ids": _seen(ctx, execution_id), "matrix": by[1]}
    if idx == 3:
        return {"scope": scope, "raw": by[2]}
    if idx == 4:
        return {"scope": scope, "facts": by[3], "quarantined": int(by[2].get("quarantined") or 0)}
    if idx == 5:
        return {"scope": scope, "as_of": as_of, "matrix": by[1], "raw": by[2], "facts": by[3], "quality": by[4]}
    if idx == 6:
        return {"scope": scope, "window": window, "facts": by[3], "quality": by[4], "snapshot": by[5]}
    raise KeyError((step.role_id, step.capability_id))


def w17_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = _val(ctx, "analytics_request", {})
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    window = {"start_at": req.get("window_start_at"), "end_at": req.get("window_end_at")}
    comp = ({"start_at": req["comparison_window_start_at"], "end_at": req["comparison_window_end_at"]}
            if req.get("comparison_window_start_at") else None)
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    idx = step.workflow_step_index
    if idx == 1:
        return {"scope": scope, "as_of": as_of, "window": window, "comparison": comp,
                "events": list(req.get("events") or [])}
    if idx == 2:
        # a stored event is one record: reading it again for another report counts nothing twice (Mission 45)
        return {"scope": scope, "as_of": as_of, "acceptance": by[1],
                "seen_event_ids": [] if req.get("from_records") else _seen(ctx, execution_id)}
    if idx == 3:
        return {"scope": scope, "window": window, "comparison": comp, "events": by[2],
                "native_observations": list(req.get("observations") or [])}
    if idx == 4:
        return {"scope": scope, "events": by[2], "funnel": by[3]}
    if idx == 5:
        return {"scope": scope, "as_of": as_of, "window": window, "comparison": comp, "funnel": by[3],
                "attribution": by[4]}
    raise KeyError((step.role_id, step.capability_id))


def w18_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = _val(ctx, "analytics_request", {})
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    prop = _val(ctx, "property", {}) or {}
    idx = step.workflow_step_index
    if idx == 1:
        return {"scope": scope, "as_of": as_of, "requester_id": ctx.actor_id, "trigger": req.get("trigger"),
                "objective_metric": req.get("objective_metric"), "sources": list(_val(ctx, "analytics_sources", []))}
    if idx == 2:
        return {"scope": scope, "signal": by[1]}
    if idx == 3:
        return {"scope": scope, "regulated": prop.get("risk_class") == "REGULATED", "signal": by[1],
                "hypotheses": by[2]}
    if idx == 4:
        return {"scope": scope, "signal": by[1], "recommendation": by[3]}
    if idx == 5:
        return {"scope": scope, "plan": by[4]}
    if idx == 6:
        return {"scope": scope, "plan": by[4], "variants": by[5], "guardrails": by[1].get("guardrails") or []}
    if idx == 7:
        return {"scope": scope, "signal": by[1], "recommendation": by[3], "record": by[6]}
    raise KeyError((step.role_id, step.capability_id))


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
                execution_id: str = "") -> dict[str, Any]:
    fn = {"W16": w16_inputs, "W17": w17_inputs, "W18": w18_inputs}.get(plan.workflow_id)
    if fn is None:
        raise KeyError(plan.workflow_id)
    return fn(plan, step, ctx, prior, execution_id)


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": cls, "message": message}}, {}


def _insert_approval(brain: CentralBrain, row: dict[str, Any], psha: str, subject: str, level: str) -> uuid.UUID:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"], "s": f"brain:{eid}:{subject}"[:500],
             "h": psha, "au": row["actor_id"], "r": "regulated" if level == "L4_qualified_human" else "standard",
             "l": level})
    return approval_id


def compact_facts(facts: list[dict[str, Any]], usable: set[str]) -> list[dict[str, Any]]:
    keys = ("fact_id", "version", "platform", "channel_id", "metric", "value", "unit", "status", "missing_reason",
            "measure_class", "evidence_class", "synthetic", "window_start_at", "window_end_at", "window_days",
            "definition_version", "evidence_ref", "segment", "region")
    return [{**{k: f.get(k) for k in keys}, "usable": f["fact_id"] in usable} for f in facts]


def finalize_w16(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = [outputs.get(s.step_id) or {} for s in sorted(plan.steps, key=lambda s: s.workflow_step_index)]
    if len(outs) != 6 or not chain_ok(outs):
        return _fail("final validation failed: W16 entitlement/raw/fact/quality/snapshot/view hash chain mismatch")
    matrix, raw, facts, q, snap, view = outs
    usable = {x["fact_id"] for x in q["per_fact"] if x["usable"]}
    req = (row.get("objective") or {}).get("analytics") or {}
    lines = [f"Metric report {req.get('window_start_at')} to {req.get('window_end_at')}: verdict {q['verdict']}.",
             *view["statements"],
             f"Snapshot {snap['snapshot_id']}: {len(snap['restricted_fact_ids'])} restricted fact(s) isolated from AI "
             "memory; nothing was written to memory.",
             "Approve to mark the report verified for W18 diagnostics; reject to discard it. Nothing was fetched, "
             "estimated, published or changed."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    result = {"kind": "metric_report", "workflow": "W16", "title": f"Metric report ({q['verdict']})",
              "payload": payload, "payload_sha256": psha, "verdict": q["verdict"],
              "insufficient_evidence": q["verdict"] == "INSUFFICIENT_EVIDENCE",
              "evidence_synthetic_only": q["verdict"] == "SYNTHETIC_ONLY",
              "measurement_changed": q["measurement_changed"], "window_start_at": req.get("window_start_at"),
              "window_end_at": req.get("window_end_at"), "facts": compact_facts(facts["facts"], usable),
              "quarantined": [{"record_id": r["record_id"], "observation_id": r["observation"]["observation_id"],
                               "reasons": r["reasons"]} for r in raw["records"] if r["status"] == "QUARANTINED"],
              "conflicts": q["conflicts"], "entitlements": matrix["rows"], "snapshot": snap, "view": view,
              "approval_level": plan.approval.level, "independent_approval_required": True, "findings": [],
              "claims": [], "applied": False, "published": False, "synthetic": True}
    if result["insufficient_evidence"]:
        return "HELD", {"result": result, "failure": {
            "failure_class": "MISSING_CONTEXT", "code": "INSUFFICIENT_EVIDENCE",
            "message": "insufficient evidence: no usable recorded or synthetic observation (nothing estimated)"}}, {
            "verdict": q["verdict"]}
    approval_id = _insert_approval(brain, row, psha, f"Metric report {q['verdict']}", plan.approval.level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "verdict": q["verdict"]}


def _outs(plan: ExecutionPlan, outputs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [outputs.get(s.step_id) or {} for s in sorted(plan.steps, key=lambda s: s.workflow_step_index)]


def finalize_w17(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = _outs(plan, outputs)
    if len(outs) != 5 or not chain_ok(outs):
        return _fail("final validation failed: W17 acceptance/event/funnel/attribution/report hash chain mismatch")
    acc, ev, fun, att, rep = outs
    req = (row.get("objective") or {}).get("analytics") or {}
    verdict = "INSUFFICIENT_EVIDENCE" if rep["insufficient_evidence"] else \
        "SYNTHETIC_ONLY" if rep["evidence_synthetic_only"] else "SUFFICIENT"
    lines = [f"First-party attribution {req.get('window_start_at')} to {req.get('window_end_at')}: {acc['accepted']} "
             f"event(s) accepted, {acc['rejected']} rejected, {ev['replays_ignored']} replay(s) ignored.",
             *rep["statements"], "First-party scope is PENDING: every event is manual evidence or synthetic; nothing "
             "was tracked, inferred, fetched or published.",
             "Approve to mark the report verified for W18 diagnostics; reject to discard it."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    result = {"kind": "attribution_report", "workflow": "W17", "title": f"Attribution report ({verdict})",
              "payload": payload, "payload_sha256": psha, "verdict": verdict,
              "insufficient_evidence": rep["insufficient_evidence"],
              "evidence_synthetic_only": rep["evidence_synthetic_only"], "measurement_changed": False,
              "window_start_at": req.get("window_start_at"), "window_end_at": req.get("window_end_at"),
              "facts": compact_facts(fun["facts"], {f["fact_id"] for f in fun["facts"]}),
              "rejection_log": ev["rejection_log"], "funnels": fun["funnels"], "attribution": att["claims"],
              "causality": att["causality"], "comparison": rep["comparison"], "report": rep,
              "approval_level": plan.approval.level, "independent_approval_required": True, "findings": [],
              "claims": [], "applied": False, "published": False, "synthetic": True}
    if rep["insufficient_evidence"]:
        return "HELD", {"result": result, "failure": {
            "failure_class": "MISSING_CONTEXT", "code": "INSUFFICIENT_EVIDENCE",
            "message": "insufficient evidence: no accepted first-party event in the reporting window"}}, {
            "verdict": verdict}
    approval_id = _insert_approval(brain, row, psha, f"Attribution report {verdict}", plan.approval.level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "verdict": verdict}


def finalize_w18(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = _outs(plan, outputs)
    if len(outs) != 7 or not chain_ok(outs):
        return _fail("final validation failed: W18 signal/hypotheses/recommendation/experiment/variants/record/"
                     "memory hash chain mismatch")
    sig, hyp, rec, exp, var, record, mem = outs
    if sig["decision"] != "DIAGNOSED":
        return _fail("W18 sources refused: " + "; ".join(sig["refusals"]), "POLICY_HOLD")
    level = rec["approval_level"]
    lines = [f"Optimization proposal {mem['proposal_id']} from approved run(s) "
             f"{', '.join(sig['source_execution_ids'])}: data status {sig['data_status']}.",
             f"{len(sig['signals'])} signal(s); {len(hyp['items'])} untested hypothesis(es); no single-metric cause.",
             f"Recommendation ({rec['threshold_level']}, {rec['status']}): {rec['recommendation']['summary']}.",
             "Alternatives: " + "; ".join(a["summary"] for a in rec["alternatives"]) + ".",
             f"Experiment {exp['experiment_id'] or '-'}: {exp['status']}; {len(var['variants'])} variant "
             f"specification(s); record {record['outcome']}.",
             "Approve to record the proposal (it is never applied automatically: no strategy, schedule, prompt, "
             "memory or publication change); reject to discard it."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    result = {"kind": "optimization_proposal", "workflow": "W18", "title": f"Optimization proposal {mem['proposal_id']}",
              "payload": payload, "payload_sha256": psha, "proposal_id": mem["proposal_id"],
              "source_execution_ids": sig["source_execution_ids"], "data_status": sig["data_status"],
              "signals": sig["signals"], "hypotheses": hyp["items"], "recommendation": rec["recommendation"],
              "alternatives": rec["alternatives"], "threshold_level": rec["threshold_level"],
              "compliance_hold": rec["compliance_hold"], "experiment": exp, "variants": var["variants"],
              "experiment_record": record, "memory_proposal": mem, "approval_level": level,
              "approver_role": "release_human" if level == "L4_qualified_human" else plan.approval.approver_role,
              "independent_approval_required": True, "findings": [], "claims": [], "proposal_status": "PENDING",
              "applied": False, "published": False, "synthetic": True}
    approval_id = _insert_approval(brain, row, psha, f"Optimization proposal {mem['proposal_id']}", level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "proposal_id": mem["proposal_id"]}


def finalize_analytics(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                       outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    fn = {"W16": finalize_w16, "W17": finalize_w17, "W18": finalize_w18}[plan.workflow_id]
    return fn(brain, row, plan, outputs)


# ---- approval hook ----------------------------------------------------------------------------------
def on_analytics_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution. A GO marks a W16/W17 report as verified input for W18, and records an approved
    W18 proposal; it never applies anything (no strategy, schedule, prompt, memory or publication change)."""
    res = row.get("result") or {}
    approved = decision == "GO"
    return {"workflow": row.get("spec_workflow_id"), "approved": approved, "approver_id": actor,
            "verified_for_optimization": bool(approved and row.get("spec_workflow_id") in ("W16", "W17")),
            "proposal_id": res.get("proposal_id"), "recorded_only": True, "applied": False, "published": False}


__all__ = ["analytics_context", "step_inputs", "finalize_analytics", "on_analytics_decision", "request_fact",
           "seen_from_rows", "source_fact", "PENDING_TEXT", "compact_facts"]

# Mission 40 recovery S6B: W17 format ``link_tag_validation`` (A36 C122 at step 1, skills_m40r_journey). The context
# adds the ACTIVE link-rule entries for the events' tagged origin platforms, resolved in the requester's tenant/brand
# scope (registries: approved, current, non-synthetic; any failure or missing scope -> nothing verified, so every tag
# counts unlinked); step 1 receives them with the brand-policy disabled platforms. Other runs: unchanged.
S6B_W17_FORMAT = "link_tag_validation"
_s6b_analytics_context_before = analytics_context
_s6b_w17_inputs_before = w17_inputs


def s6b_link_rules(brain: CentralBrain, tenant: str | None, brand: str | None, platforms: set[str]) -> dict[str, Any]:
    empty: dict[str, Any] = {"available": False, "rules": {}}
    if not tenant or not brand:
        return empty
    from brain_nexus.publishing.registries.store import RegistryStore

    try:
        got = RegistryStore(brain.db).resolve(tenant, brand, "link_rule", sorted(platforms))
    except Exception:  # noqa: BLE001  fail closed: a registry that cannot be read verifies nothing
        return empty
    rules = {k: {"entry_id": v["entry_id"], "links_allowed": bool(v["value"]["links_allowed"])}
             for k, v in sorted(got.items())}
    return {"available": True, "rules": rules}


def analytics_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:  # noqa: F811
    items = _s6b_analytics_context_before(brain, p, req)
    a = req.analytics
    if req.format != S6B_W17_FORMAT or a is None or a.workflow != "W17":
        return items
    plats = {e.origin_platform for e in a.events if e.link_tag and e.origin_platform}
    return items + (_item("link_rules", s6b_link_rules(brain, getattr(getattr(p, "scope", None), "tenant_id", None),
                                                       req.brand_id, plats),
                          "registries: ACTIVE link_rule entries (approved, current, non-synthetic)"),)


def w17_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext,  # noqa: F811
               prior: dict[str, dict[str, Any]], execution_id: str = "") -> dict[str, Any]:
    out = _s6b_w17_inputs_before(plan, step, ctx, prior, execution_id)
    if (step.workflow_step_index, step.capability_id) != (1, "C122"):
        return out
    lr = _val(ctx, "link_rules", {}) or {}
    return {**out, "link_rules": {k: v["links_allowed"] for k, v in (lr.get("rules") or {}).items()},
            "disabled_platforms": _disabled(ctx)}
# end Mission 40 recovery S6B
