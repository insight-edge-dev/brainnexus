"""W21 prompt optimization and controlled promotion: context facts, step inputs, finalizer, approval hook,
release lineage and rollback.

Context (prepare): the request (free text sanitized, kept as untrusted data), the target role's manifest
and sandbox implementation binding from the registry, and the **incumbent** prompt version: the newest
human-approved, not rolled back W21 release for the same (role, capability) in this brand, else the
baseline composed from the pinned registry snapshot. Earlier W21 attempts on the same target are carried
along so failed experiments are retained in the learning record.

Finalize: checks the dossier -> candidate -> evaluation -> governance -> release -> learning hash chain and
writes one PENDING approval of the release (author = the requester, so the requester cannot approve it;
level ``L3_compliance_review`` for a material change). No table is added: releases live in the execution
result, their approval and the execution's events. The active-version pointer is *resolved*, never stored:
the newest release whose approval is GO and that has no rollback event. A human rollback records an event,
quarantines the release and moves the pointer back to the previous approved version (R06-01).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import prompt_release, prompt_trials
from brain_nexus.agents.central_brain.context import ContextScopeError
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills_prompt import (
    MAX_EVAL_ROUNDS,
    RegisteredPrompt,
    prompt_sha,
    registered_prompt,
)
from brain_nexus.core.authz import WHOLE_BRAND, Principal, property_in_scope

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

ROLLBACK_ACTION = "prompt_rollback"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean(s: str, limit: int) -> str:
    return sanitize(s)[0][:limit] if s else ""


# ---- target binding and lineage ---------------------------------------------------------------------
def target_binding(registry: CentralRegistry, role_id: str, capability_id: str) -> dict[str, Any]:
    a = registry.agents.get(role_id)
    if a is None or capability_id not in a.owned_capabilities:
        raise ContextScopeError("VALIDATION_FAILED", f"{role_id} does not own {capability_id} in the registry", 422)
    impl = registry.implementation(role_id, capability_id)
    return {"role_id": role_id, "capability_id": capability_id, "department": a.department, "authority": a.authority,
            "allowed_tools": list(a.allowed_tools), "implemented": impl is not None,
            "implementation_version": impl.version if impl else None,
            "implementation_tools": sorted(impl.tools) if impl else [],
            "input_schema": impl.input_model.__name__ if impl else None,
            "output_schema": impl.output_model.__name__ if impl else None}


def release_state(decision: str | None, rolled_back: bool) -> str:
    if rolled_back:
        return "ROLLED_BACK"
    return {"GO": "APPROVED", "REJECTED": "REJECTED"}.get(decision or "", "PENDING_APPROVAL")


def releases_from_rows(rows: list[dict[str, Any]], decisions: dict[str, str],
                       rollbacks: dict[str, dict[str, Any]], role_id: str, capability_id: str) -> list[dict[str, Any]]:
    """W21 executions of one target, newest first, with their release state (pure; rows from the store)."""
    out = []
    for r in rows:
        po = (r.get("objective") or {}).get("prompt_optimization") or {}
        if (po.get("target_role_id"), po.get("target_capability_id")) != (role_id, capability_id):
            continue
        res = r.get("result") or {}
        eid = str(r["execution_id"])
        aid = str(r["approval_id"]) if r.get("approval_id") else None
        if res.get("kind") != "prompt_optimization":
            fail = r.get("failure") or {}
            out.append({"execution_id": eid, "status": r["status"], "state": "NOT_RELEASED", "release_id": None,
                        "reason": (fail.get("message") or r["status"])[:300], "created_at": r.get("created_at")})
            continue
        rel = res["release"]
        out.append({"execution_id": eid, "status": r["status"], "release_id": rel["release_id"],
                    "version_id": rel["version_id"], "parent_version_id": rel["parent_version_id"],
                    "prompt_sha256": rel["prompt_sha256"], "sections": rel["sections"],
                    "rollback_target_version_id": rel["rollback"]["target_version_id"],
                    "risk_class": res.get("risk_class"), "approval_id": aid,
                    "state": release_state(decisions.get(aid or ""), eid in rollbacks),
                    "rollback": rollbacks.get(eid), "created_at": r.get("created_at")})
    return out


def resolve_active(baseline: RegisteredPrompt, releases: list[dict[str, Any]]) -> RegisteredPrompt:
    """The active version: the newest APPROVED release (not rolled back), else the registry baseline. A release that is or was
    on trial (``prompt_trials``) counts only after its result was accepted."""
    for r in releases:  # newest first
        if r.get("state") == "APPROVED" and r.get("trial") in (None, "accepted") and prompt_sha(r["sections"]) == r["prompt_sha256"]:
            return RegisteredPrompt(version_id=r["version_id"], role_id=baseline.role_id,
                                    capability_id=baseline.capability_id, sections=r["sections"],
                                    prompt_sha256=r["prompt_sha256"], registry_sha256=baseline.registry_sha256,
                                    manifest_version=baseline.manifest_version, source="release",
                                    parent_version_id=r["parent_version_id"])
    return baseline


def load_releases(brain: CentralBrain, tenant: str, brand: str, role_id: str, capability_id: str
                  ) -> list[dict[str, Any]]:
    rows = brain.store.list(tenant, brand, limit=100, workflow_id="W21")
    ids = [r["approval_id"] for r in rows if r.get("approval_id")]
    eids = [r["execution_id"] for r in rows]
    decisions: dict[str, str] = {}
    rollbacks: dict[str, dict[str, Any]] = {}
    with brain.db.scoped(tenant, brand) as conn:
        if ids:
            decisions = {str(a): d for a, d in conn.execute(
                text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}
        if eids:
            for e, payload in conn.execute(text(
                    "SELECT execution_id, payload FROM brain_execution_events WHERE kind='policy'"
                    " AND execution_id = ANY(:ids) ORDER BY seq"), {"ids": eids}).all():
                if (payload or {}).get("action") == ROLLBACK_ACTION:
                    rollbacks[str(e)] = payload
        trials = prompt_trials.states(conn, [str(e) for e in eids])
    return [{**r, "trial": (trials.get(r["execution_id"]) or {}).get("state")} for r in releases_from_rows(rows, decisions, rollbacks, role_id, capability_id)]


# ---- context facts (prepare) -----------------------------------------------------------------------
def prompt_context(brain: CentralBrain | None, p: Principal | None, req: ObjectiveRequest, as_of: str | None = None,
                   registry: CentralRegistry | None = None,
                   releases: list[dict[str, Any]] | None = None) -> tuple[ContextItem, ...]:
    po = req.prompt_optimization
    assert po is not None
    reg = registry or (brain.registry if brain is not None else None)
    assert reg is not None
    target = target_binding(reg, po.target_role_id, po.target_capability_id)
    if releases is None:
        releases = (load_releases(brain, p.scope.tenant_id, req.brand_id, po.target_role_id, po.target_capability_id)
                    if brain is not None and p is not None else [])
    baseline = registered_prompt(reg.snapshot, po.target_role_id, po.target_capability_id)
    incumbent = resolve_active(baseline, releases)
    value = {"trigger": po.trigger, "hypothesis": _clean(po.hypothesis, 500), "data_source": po.data_source,
             "defects": [{"defect_id": d.defect_id, "category": d.category, "description": _clean(d.description, 300),
                          "evidence_ref": _clean(d.evidence_ref, 200)} for d in po.defects],
             "changes": [{"section": c.section, "operation": c.operation, "text": _clean(c.text, 600),
                          "defect_id": c.defect_id, "rationale": _clean(c.rationale, 300)} for c in po.changes],
             "evaluation": [c.model_dump(mode="json") | {"input_ref": _clean(c.input_ref, 120)}
                            for c in po.evaluation],
             "evaluated_by": po.evaluated_by, "evaluation_round": po.evaluation_round,
             "min_held_out": po.min_held_out}
    lineage = [{k: r.get(k) for k in ("execution_id", "status", "state", "release_id", "version_id", "reason")}
               for r in releases]
    return (ContextItem(key="prompt_optimization_request", status=ContextStatus.AVAILABLE, value=value,
                        source="request:prompt_optimization", trust=Trust.UNTRUSTED),
            ContextItem(key="prompt_target", status=ContextStatus.AVAILABLE, value=target,
                        source="registry:pinned_snapshot", trust=Trust.SYSTEM),
            ContextItem(key="prompt_incumbent", status=ContextStatus.AVAILABLE, value=incumbent.model_dump(mode="json"),
                        source="registry:pinned_snapshot" if incumbent.source == "registry"
                        else "db:brain_executions.result", trust=Trust.SYSTEM),
            ContextItem(key="prompt_lineage", status=ContextStatus.AVAILABLE, value=lineage,
                        source="db:brain_executions", trust=Trust.SYSTEM),
            ContextItem(key="as_of", status=ContextStatus.AVAILABLE, value={"utc": as_of or _now()},
                        source="system:clock", trust=Trust.SYSTEM))


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def w21_inputs(plan: ExecutionPlan, key: tuple[str, str | None], ctx: ExecutionContext,
               by_role: dict[str, Any]) -> dict[str, Any]:
    req = _val(ctx, "prompt_optimization_request", {})
    target = _val(ctx, "prompt_target", {})
    base = _val(ctx, "prompt_incumbent", {})
    dossier, cand, ev = by_role.get("A50") or {}, by_role.get("A51") or {}, by_role.get("A52") or {}
    gov, rel = by_role.get("A53") or {}, by_role.get("A54") or {}
    if key == ("A50", "O50"):
        return {"target": target, "baseline": base, "trigger": req["trigger"], "hypothesis": req["hypothesis"],
                "data_source": req["data_source"], "defects": req["defects"], "changes": req["changes"],
                "fixtures": req["evaluation"], "as_of": _val(ctx, "as_of", {}).get("utc", "")}
    if key == ("A51", "O51"):
        return {"dossier": dossier, "baseline": base, "defects": req["defects"], "fixtures": req["evaluation"],
                "min_held_out": req["min_held_out"]}
    if key == ("A52", "O52"):
        return {"candidate": cand, "baseline": base, "results": req["evaluation"],
                "evaluated_by": req["evaluated_by"], "requester_id": ctx.actor_id,
                "evaluation_round": min(int(req["evaluation_round"]), MAX_EVAL_ROUNDS)}
    if key == ("A53", "O53"):
        return {"candidate": cand, "evaluation": ev, "baseline": base, "target": target, "requester_id": ctx.actor_id}
    if key == ("A54", "O54"):
        return {"candidate": cand, "evaluation": ev, "governance": gov, "baseline": base, "target": target}
    if key == ("A40", "O40"):
        prior = [{"execution_id": r["execution_id"], "status": r["status"], "recommendation": r.get("state"),
                  "reason": r.get("reason")} for r in _val(ctx, "prompt_lineage", [])]
        return {"dossier": dossier, "evaluation": ev, "release": rel, "prior_attempts": prior}
    raise KeyError(key)


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, failure_class: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": failure_class, "message": message}}, {}


def finalize_w21(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    d, c, ev, g, rel, learn = (role_out.get(r) or {} for r in ("A50", "A51", "A52", "A53", "A54", "A40"))
    au = rel.get("audit") or {}
    if (d.get("decision") != "ALLOW" or c.get("dossier_sha256") != d.get("dossier_sha256")
            or ev.get("candidate_sha256") != c.get("candidate_sha256") or ev.get("recommendation") != "PROMOTE"
            or g.get("decision") != "HOLD_FOR_HUMAN_APPROVAL" or g.get("candidate_sha256") != c.get("candidate_sha256")
            or g.get("evaluation_sha256") != ev.get("evaluation_sha256") or au.get("candidate") != c.get("candidate_sha256")
            or au.get("evaluation") != ev.get("evaluation_sha256") or au.get("governance") != g.get("receipt_sha256")
            or rel.get("activation") != "PENDING_HUMAN_APPROVAL" or (rel.get("active_pointer") or {}).get("moved")
            or learn.get("release_sha256") != rel.get("release_sha256")
            or prompt_sha(rel.get("sections") or {}) != rel.get("prompt_sha256")):
        return _fail("final validation failed: prompt release hash chain, decision or pointer mismatch")
    sc = ev["scorecard"]
    lines = [f"Prompt release {rel['release_id']} for {d['target_role_id']}/{d['target_capability_id']}: "
             f"{rel['parent_version_id']} -> {rel['version_id']}.",
             f"Prompt SHA-256 {rel['prompt_sha256']}; incumbent {rel['rollback']['target_prompt_sha256']}.",
             f"Trigger: {d['trigger']}. Hypothesis (unverified): {d['hypothesis']['text']}",
             "Changes:"]
    lines += [f"- {x['operation']} {x['section']} (defect {x['defect_id']}): {x['rationale']}" for x in c["diff"]]
    lines.append(f"Independent evaluation {ev['evaluation_id']} by {ev['evaluator']} (round {sc['round']}): "
                 f"{sc['held_out_n']} held-out cases, mean {sc['baseline_mean']} -> {sc['challenger_mean']} "
                 f"(delta {sc['mean_delta']}, s.e. {sc['standard_error']}), pass rate {sc['baseline_pass_rate']} -> "
                 f"{sc['challenger_pass_rate']}, no regression. Synthetic harness results: not gate evidence.")
    lines.append(f"Risk: {g['risk_class']}; approval level {g['approval_level']}; required: "
                 + "; ".join(g["required_approvals"]) + ".")
    lines.append(f"Rollback target {rel['rollback']['target_version_id']}; triggers: "
                 + "; ".join(rel["rollback"]["triggers"]) + ".")
    used = [prompt_release.TITLES[k] for k in prompt_release.tasks_of(d["target_role_id"], d["target_capability_id"])]
    lines.append(("Approve to make this version the active one of this brand: from the next model call on it is added to the fixed "
                  f"rules of: {', '.join(used)}. It can be rolled back at any time." if used else
                  "Approve to make this version the active one of this brand. No model task follows this instruction yet, so it is "
                  "kept as a record only.") + " Reject to keep the present version.")
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    target = f"{d['target_role_id']}/{d['target_capability_id']}"
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Prompt release {target} {rel['version_id']}"[:500], "h": psha, "au": row["actor_id"],
             "r": "material" if g["risk_class"] == "material" else "standard", "l": g["approval_level"]})
    result = {"kind": "prompt_optimization", "title": f"Prompt release {target}", "payload": payload,
              "payload_sha256": psha, "target_role_id": d["target_role_id"],
              "target_capability_id": d["target_capability_id"],
              "release": {k: rel[k] for k in ("release_id", "version_id", "parent_version_id", "prompt_sha256",
                                              "sections", "links", "compatibility", "active_pointer", "activation",
                                              "canary", "rollback", "release_sha256")},
              "diff": list(c["diff"]), "evaluation": {k: ev[k] for k in (
                  "evaluation_id", "recommendation", "scorecard", "deterministic_gates", "regression_report",
                  "evaluator", "evaluation_sha256", "synthetic", "counts_as_gate_evidence")},
              "governance": {k: g[k] for k in ("receipt_id", "decision", "risk_class", "approval_level",
                                               "required_approvals", "reasons", "receipt_sha256")},
              "learning": {k: learn[k] for k in ("learning_id", "learning_record", "optimization_proposal",
                                                 "rollback_criteria", "monitoring", "retained_experiments")},
              "risk_class": g["risk_class"], "approval_level": g["approval_level"], "approver_role": "sandbox_approver",
              "findings": [], "claims": [], "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "release_id": rel["release_id"]}


def on_prompt_decision(row: dict[str, Any], decision: str) -> dict[str, Any]:
    """Recorded on the execution. GO makes the release the resolved active registry entry (sandbox only)."""
    rel = row["result"]["release"]
    approved = decision == "GO"
    return {"release_id": rel["release_id"], "approved": approved,
            "active_version_id": rel["version_id"] if approved else rel["parent_version_id"],
            "runtime_effect": prompt_release.tasks_of(row["result"].get("target_role_id") or "",
                                                      row["result"].get("target_capability_id") or "") if approved else []}


# ---- rollback (human action) ------------------------------------------------------------------------
class RollbackRefused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def rollback_payload(row: dict[str, Any], decision: str | None, already: bool, actor_id: str,
                     reason: str) -> dict[str, Any]:
    """Validate and build the rollback record (pure). Only an approved, not yet rolled back release."""
    res = row.get("result") or {}
    if row.get("spec_workflow_id") != "W21" or res.get("kind") != "prompt_optimization":
        raise RollbackRefused(404, "NOT_FOUND", "no prompt release for this execution")
    if already:
        raise RollbackRefused(409, "ALREADY_ROLLED_BACK", "this release was already rolled back")
    if decision != "GO":
        raise RollbackRefused(409, "NOT_ACTIVE", "only an approved release can be rolled back; a pending one is "
                                                 "rejected in Approvals instead")
    rel = res["release"]
    return {"action": ROLLBACK_ACTION, "release_id": rel["release_id"], "quarantined_version_id": rel["version_id"],
            "rolled_back_to": rel["rollback"]["target_version_id"],
            "rolled_back_to_sha256": rel["rollback"]["target_prompt_sha256"], "actor_id": actor_id,
            "reason": _clean(reason, 300), "at": _now(), "synthetic": True}


def rollback_release(brain: CentralBrain, p: Principal, brand: str, execution_id: str, reason: str) -> dict[str, Any]:
    """The version ends for the next call, and what was written with it and is not published is held, in one transaction."""
    from brain_nexus.core import prompt_recall

    if not property_in_scope(p, None):
        raise RollbackRefused(403, "SCOPE_DENIED", WHOLE_BRAND)
    tenant = p.scope.tenant_id
    row = brain.store.get(tenant, brand, execution_id)
    if row is None:
        raise RollbackRefused(404, "NOT_FOUND", "execution not found")
    decision = None
    if row.get("approval_id"):
        with brain.db.scoped(tenant, brand) as conn:
            decision = conn.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"),
                                    {"a": row["approval_id"]}).scalar_one_or_none()
    already = any(e["kind"] == "policy" and (e.get("payload") or {}).get("action") == ROLLBACK_ACTION
                  for e in row.get("events", []))
    payload = rollback_payload(row, decision, already, p.actor_id, reason)
    brain.store.record(tenant, brand, execution_id, "policy", payload, audit_type="brain.prompt.rollback",
                       also=lambda conn: {"held": prompt_recall.hold(conn, brain.db, brain.settings, tenant, brand, payload["quarantined_version_id"],
                                                                     payload["reason"], p.actor_id)})
    return payload


__all__ = ["prompt_context", "w21_inputs", "finalize_w21", "on_prompt_decision", "target_binding",
           "releases_from_rows", "resolve_active", "load_releases", "rollback_release", "rollback_payload",
           "RollbackRefused", "ROLLBACK_ACTION"]
