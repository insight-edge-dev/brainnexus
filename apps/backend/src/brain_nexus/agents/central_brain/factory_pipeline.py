"""W22 Agent Factory and capacity scaling: context facts, step inputs, finalizer and approval hook.

Context (prepare): the factory request with its free text (summary, proposed role texts) sanitized and treated
as untrusted data, and the time the run was assembled (``as_of``, UTC). Registry facts are not copied into the
context: every step gets a read-only view of the pinned registry (``skills_factory.registry_view``) built from
the same snapshot the plan was validated against.

Finalize: checks the diagnosis -> proposal -> candidate -> evaluation -> record -> report hash chain and that
the pinned registry and the sandbox execution policy still have the digests every step saw, then writes one
PENDING approval for a human (author = the requester, so the creator cannot approve it). No table is added:
the proposal lives in the execution result and its approval. Nothing is registered, activated, spawned or
published, and an approval does not change that either.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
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
from brain_nexus.agents.central_brain.planner import PUBLISH_ROLES
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills_factory import (
    NOT_A_CLAIM,
    SANDBOX_MAX_WORKERS,
    execution_policy_sha256,
    registry_view,
)
from brain_nexus.core.authz import Principal

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

ROLE_ORDER = ("A63", "A61", "A62", "A64", "A65", "A45")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean(s: str, limit: int) -> str:
    return sanitize(s)[0][:limit] if s else ""


def factory_context(brain: CentralBrain | None, p: Principal | None, req: ObjectiveRequest,
                    as_of: str | None = None) -> tuple[ContextItem, ...]:
    af = req.agent_factory
    assert af is not None
    proposal = None
    if af.proposal is not None:
        pr = af.proposal.model_dump(mode="json")
        for k, n in (("name", 80), ("mission", 400), ("failure_path", 300), ("rollback", 300)):
            pr[k] = _clean(pr[k], n)
        for k, n in (("inputs", 120), ("outputs", 120), ("acceptance", 200)):
            pr[k] = [_clean(x, n) for x in pr[k]]
        proposal = pr
    value = {"trigger": af.trigger, "summary": _clean(af.summary, 300), "target_role_id": af.target_role_id,
             "samples": [s.model_dump(mode="json") for s in af.samples], "limits": af.limits.model_dump(mode="json"),
             "target": af.target.model_dump(mode="json"), "proposal": proposal}
    return (ContextItem(key="agent_factory_request", status=ContextStatus.AVAILABLE, value=value,
                        source="request:agent_factory", trust=Trust.UNTRUSTED),
            ContextItem(key="as_of", status=ContextStatus.AVAILABLE, value={"utc": as_of or _now()},
                        source="system:clock", trust=Trust.SYSTEM))


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def _role_for(plan: ExecutionPlan, capability_id: str) -> str:
    return next(s.role_id for s in plan.steps if s.capability_id == capability_id)


def w22_inputs(plan: ExecutionPlan, key: tuple[str, str | None], ctx: ExecutionContext, by_role: dict[str, Any],
               registry: CentralRegistry) -> dict[str, Any]:
    req = _val(ctx, "agent_factory_request", {})
    as_of = _val(ctx, "as_of", {}).get("utc", "")
    view = registry_view(registry)
    reg = view.model_dump(mode="json")
    diag, prop, cand, ev, rec = (by_role.get(r) or {} for r in ("A63", "A61", "A62", "A64", "A65"))
    if key == ("A63", "O63"):
        target = next(r for r in view.roles if r.id == req["target_role_id"])
        return {"trigger": req["trigger"], "target_role": target.model_dump(mode="json"), "samples": req["samples"],
                "limits": req["limits"], "as_of": as_of}
    if key == ("A61", "O61"):
        return {"trigger": req["trigger"], "summary": req["summary"], "target_role_id": req["target_role_id"],
                "diagnosis": diag, "proposal": req["proposal"], "target": req["target"], "registry": reg}
    if key == ("A62", "O62"):
        return {"proposal": prop, "diagnosis": diag, "request_proposal": req["proposal"], "limits": req["limits"],
                "registry": reg, "builder_role": _role_for(plan, "O62")}
    if key == ("A64", "O64"):
        publishing = sorted(c.id for c in view.capabilities if c.owner_id in PUBLISH_ROLES)
        return {"candidate": cand, "proposal": prop, "diagnosis": diag, "evaluator_role": _role_for(plan, "O64"),
                "builder_role": _role_for(plan, "O62"), "proposer_role": _role_for(plan, "O61"), "registry": reg,
                "publishing_capabilities": publishing, "sandbox_step_timeout_s": plan.limits.step_timeout_s}
    if key == ("A65", "O65"):
        return {"candidate": cand, "evaluation": ev, "diagnosis": diag, "proposal": prop, "limits": req["limits"],
                "registry": reg, "as_of": as_of}
    if key == ("A45", "C045"):
        return {"diagnosis": diag, "proposal": prop, "candidate": cand, "evaluation": ev, "record": rec,
                "limits": req["limits"], "registry": reg, "real_spend_cap": plan.spend.get("real_spend_cap", 0),
                "max_units_total": plan.spend.get("max_units_total", 0), "as_of": as_of}
    raise KeyError(key)


def _fail(message: str, failure_class: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": failure_class, "message": message}}, {}


def finalize_w22(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    diag, prop, cand, ev, rec, rep = (role_out.get(r) or {} for r in ROLE_ORDER)
    h = rep.get("hashes") or {}
    chain_ok = (bool(rep.get("report_sha256")) and h.get("diagnosis") == diag.get("diagnosis_sha256")
                and h.get("proposal") == prop.get("proposal_sha256") == cand.get("proposal_sha256")
                and h.get("candidate") == cand.get("candidate_sha256") == ev.get("candidate_sha256")
                == rec.get("candidate_sha256")
                and h.get("evaluation") == ev.get("evaluation_sha256") == rec.get("evaluation_sha256")
                and h.get("record") == rec.get("record_sha256") and prop.get("diagnosis_sha256") == h.get("diagnosis"))
    if (not chain_ok or prop.get("decision") != "PROPOSE" or rep.get("decision") != "HOLD_FOR_HUMAN_APPROVAL"
            or ev.get("recommendation") != "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL"
            or rec.get("lifecycle_state") != "PENDING_HUMAN_APPROVAL"):
        return _fail("final validation failed: agent factory hash chain or decision mismatch")
    act = rec.get("activation") or {}
    live_policy = execution_policy_sha256(brain.registry.authorized)
    if (act.get("activated") is not False or act.get("registry_sha256") != brain.registry.sha256
            or act.get("execution_policy_sha256") != live_policy or prop.get("execution_policy_sha256") != live_policy):
        return _fail("final validation failed: the registry or the sandbox execution policy changed during the run",
                     "POLICY_BLOCKED")
    m = cand["manifest"]
    meas = diag["measured"]
    target = prop["target_role_id"]
    lines = [f"Agent Factory proposal {prop['proposal_id']} ({prop['kind']}) for {target} "
             f"{diag['target_role_name']}; trigger {diag['trigger']}.",
             f"Diagnosis {diag['diagnosis_id']}: {diag['load_pattern']}, bottleneck {diag['bottleneck']}; "
             f"{meas['windows']} windows / {meas['minutes']} min; {meas['arrivals_per_hour_recent']} arrivals/h "
             f"(recent) vs {meas['throughput_per_hour']} completed/h; backlog {meas['backlog_start']} -> "
             f"{meas['backlog_end']}; service rate {meas['service_rate_per_worker_hour']}/worker-h "
             f"({meas['service_rate_source']})."]
    if cand["kind"] == "worker_pool_change":
        pool, r = m["pool"], diag["recommendation"]
        lines.append(f"Change: {pool['from_workers']} -> {pool['to_workers']} workers of {target} (approved cap "
                     f"{pool['approved_max_workers']}, sandbox cap {SANDBOX_MAX_WORKERS}"
                     + (f", bound by {r['binding_constraint']}" if r.get("binding_constraint") else "")
                     + f"); projected utilization {diag['simulation'].get('projected_utilization')}; the role "
                       "definition is unchanged.")
    else:
        lines.append(f"Candidate role {m['name']!r} (no role ID: only the registry owner assigns one): capabilities "
                     f"{m['capabilities']} reused from {m['capability_owners']}; tools {m['tools']}; authority "
                     f"{m['authority']}; memory per brand.")
    lines.append("Alternatives: " + "; ".join(f"{a['option']} ({'feasible' if a['feasible'] else 'not feasible'})"
                                              for a in prop["alternatives"]) + ".")
    if prop.get("rejected_duplicative_roles"):
        lines.append(f"Rejected as duplicative: {', '.join(prop['rejected_duplicative_roles'])}.")
    lines.append(f"Target: {prop['measurable_target']['metric']} {prop['measurable_target']['value']} (baseline "
                 f"{prop['measurable_target']['baseline']}); measured only in a sandbox canary after approval.")
    lines.append(f"Independent evaluation {ev['evaluation_id']} by {ev['evaluator_role']}: {ev['counts']['passed']} "
                 f"checks passed, {ev['counts']['failed']} failed; {ev['recommendation']}. AI-run fixture checks; "
                 "not the required independent human review.")
    lines.append(f"Lifecycle {rec['record_id']}: pending human approval. Nothing activated, no worker spawned; the "
                 "pinned registry and the sandbox execution policy are unchanged.")
    lines.append(f"Approval: {rec['approval']['production_level']}.")
    lines.append(f"Capacity report {rep['report_id']}: {NOT_A_CLAIM}")
    own = cand["kind"] == "worker_pool_change" and ((row.get("objective") or {}).get("agent_factory") or {}).get(
        "measured") == "stored_runs"  # Mission 45: counted by this server, so the approval takes effect (core/brand_places.py)
    if own:
        n = m["pool"]["to_workers"]
        lines = [f"This brand makes at most {n} pieces at the same time from the approval on (now: {m['pool']['from_workers']}).",
                 "The figures were counted from the stored runs of this brand.", *(x for x in lines if not x.startswith("Lifecycle")),
                 f"Approve: the number {n} is in force for the next piece that starts. Reject: nothing changes. A person can end it"
                 " again at any time."]
    else:
        lines.append("Approve to accept this as a reviewed proposal; reject to discard it. Approval does not activate "
                     "anything.")
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    title = f"Pieces of this brand at the same time: {m['pool']['from_workers']} to {m['pool']['to_workers']}" if own else (
        f"Agent Factory: {target} {m['pool']['from_workers']} -> {m['pool']['to_workers']} workers"
             if cand["kind"] == "worker_pool_change" else f"Agent Factory: candidate role {m['name']}")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"], "s": f"brain:{eid}:{title}"[:500],
             "h": psha, "au": row["actor_id"]})
    result = {"kind": "agent_factory", "title": title, "payload": payload, "payload_sha256": psha,
              "proposal_kind": cand["kind"], "target_role_id": target, "proposal_id": prop["proposal_id"],
              "candidate_id": cand["candidate_id"], "candidate_sha256": cand["candidate_sha256"],
              "candidate_version": cand["version"], "evaluation_id": ev["evaluation_id"],
              "recommendation": ev["recommendation"], "record_id": rec["record_id"], "report_id": rep["report_id"],
              "diagnosis": {"load_pattern": diag["load_pattern"], "bottleneck": diag["bottleneck"],
                            "action": diag["recommendation"]["action"],
                            "current_workers": diag["recommendation"]["current_workers"],
                            "recommended_workers": diag["recommendation"]["recommended_workers"],
                            "measured": meas, "simulation": diag["simulation"]},
              "alternatives": list(prop["alternatives"]), "overlap": list(prop["overlap"]),
              "rejected_duplicative_roles": list(prop["rejected_duplicative_roles"]),
              "evaluation_tests": list(ev["tests"]), "scaling": rec.get("scaling"), "approval": rec["approval"],
              "stability": rep["stability"], "backpressure": rep["backpressure"], "checks": rep["checks"],
              "approval_level": "sandbox_review", "approver_role": "sandbox_approver", "findings": [], "claims": [],
              "published": False, "activated": False, "registry_changed": False, "execution_policy_changed": False,
              "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "candidate_id": cand["candidate_id"]}


def takes_effect(row: dict[str, Any]) -> bool:
    return (row["result"].get("proposal_kind") == "worker_pool_change"
            and ((row.get("objective") or {}).get("agent_factory") or {}).get("measured") == "stored_runs")


def on_factory_decision(row: dict[str, Any], decision: str) -> dict[str, Any]:
    """Recorded on the execution only: an approved proposal is still not registered or activated."""
    res = row["result"]
    return {"candidate_id": res["candidate_id"], "approved": decision == "GO", "activated": False,
            "registry_changed": False, "execution_policy_changed": False,
            "next": "activation needs a reviewed code change to the sandbox execution policy and, for production, "
                    "the T47 gate and a T50 named human GO"}


__all__ = ["factory_context", "w22_inputs", "finalize_w22", "on_factory_decision", "takes_effect"]
