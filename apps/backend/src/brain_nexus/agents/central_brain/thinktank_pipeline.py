"""W07 Creative Think Tank: context facts, step inputs, finalizer and approval hook.

Context (prepare), read in the requester's brand scope:

* ``think_tank_request``: the question, options and outcome criteria (caller text: sanitized, data only; an
  option with instruction-like text is quarantined and recorded, never used), the requested perspectives,
  impact, rounds, session kind and the optional target platform/format of the content the decision is about.
* ``think_tank_evidence``: the brand's approved knowledge, guideline, tone and audience items, retrieved
  through ``BrandMemory`` under forced RLS for this brand only (the same retrieval W26 uses). Instruction-like
  items are dropped and reported. Every participant uses exactly this set.

Finalize: checks the session -> records -> matrix -> plan -> review -> record hash chain, then writes one
PENDING approval of the decision (author = the person who asked for the session, so the creator cannot
approve it; L4 qualified human when the review says so). Nothing is written to brand memory, produced or
published; the Context Passport update stays a proposal on the execution record. A creative direction
(``think_tank_direction``) is re-checked by W26 when the brand policy changes; a non-creative decision
(``think_tank_decision``) is not content.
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
    NormalizedObjective,
    ObjectiveRequest,
    PlanStep,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

EVIDENCE_LIMIT = 60
EVIDENCE_KINDS = ("knowledge", "guideline", "tone", "audience")
MANIFEST_SEPARATOR = "\n\n---\n"  # same separator the W26 re-check splits on (policy_pipeline)
QUARANTINE = "instruction_like_text_treated_as_data"


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def request_item(req: ObjectiveRequest) -> ContextItem:
    tt = req.think_tank
    assert tt is not None
    question, qnotes = sanitize(tt.question)
    options, quarantined = [], []
    for i, o in enumerate(tt.options):
        title, n1 = sanitize(o.title)
        summary, n2 = sanitize(o.summary)
        if QUARANTINE in n1 + n2 or len(title) < 3 or len(summary) < 3:
            quarantined.append(i)
            continue
        options.append({"title": title[:120], "summary": summary[:400], "knowledge_refs": list(o.knowledge_refs)})
    criteria = [c for c in (sanitize(x)[0][:160] for x in tt.outcome_criteria) if len(c) >= 3]
    value = {"question": question or "think tank session", "question_notes": qnotes, "trigger": tt.trigger,
             "session_kind": tt.session_kind, "impact": tt.impact, "perspectives": list(tt.perspectives),
             "options": options, "quarantined_options": quarantined, "outcome_criteria": criteria or ["not stated"],
             "max_rounds": tt.max_rounds, "target_platform": tt.target_platform, "target_format": tt.target_format}
    return _item("think_tank_request", value, "request:think_tank (caller text is data)", Trust.UNTRUSTED)


def thinktank_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    from brain_nexus.agents.central_brain.context import _instruction_like

    tenant, brand = p.scope.tenant_id, req.brand_id
    agent = Principal(actor_id="agent:A55", roles=frozenset({"agent"}),
                      scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    rows = brain.memory.knowledge(agent, brand, EVIDENCE_KINDS, (), EVIDENCE_LIMIT)
    kept, dropped = [], []
    for r in rows:
        if _instruction_like(r["content"]):
            dropped.append(str(r["item_id"]))
            continue
        kept.append({"item_id": str(r["item_id"]), "brand_id": r["brand_id"], "kind": r["kind"],
                     "title": r["title"] or r["content"][:60], "text": r["content"], "source_ref": r["source_ref"],
                     "version": int(r["version"] or 1)})
    items = [request_item(req), _item("think_tank_evidence", kept or None, "db:memory_items (brand-scoped, RLS)",
                                      Trust.TRUSTED, ok=bool(kept))]
    if dropped:
        items.append(ContextItem(key="think_tank_quarantine", status=ContextStatus.NOT_AUTHORIZED,
                                 value={"dropped_item_ids": dropped, "reason": "instruction-like retrieved text"},
                                 source="policy.retrieved_text_is_data", trust=Trust.SYSTEM))
    return tuple(items)


# ---- step inputs ------------------------------------------------------------------------------------
def w07_inputs(plan: ExecutionPlan, step: PlanStep, ctx: ExecutionContext, obj: NormalizedObjective,
               by_role: dict[str, Any]) -> dict[str, Any]:
    key = (step.role_id, step.capability_id)
    req = _val(ctx, "think_tank_request", {})
    evidence = _val(ctx, "think_tank_evidence", [])
    pol = _val(ctx, "brand_policy", {"version": 0, "rules": []})
    rules, version = list(pol.get("rules") or []), pol.get("version")
    financial = obj.intent.domain.startswith("finance.")
    regulated = plan.approval.level == "L4_qualified_human"
    session, records = by_role.get("A03") or {}, by_role.get("A55") or {}
    matrix, proposal, review = by_role.get("A04") or {}, by_role.get("A18") or {}, by_role.get("A44") or {}
    if key == ("A03", "O03"):
        return {"brand_id": ctx.scope.brand_id or "", "question": req["question"], "trigger": req["trigger"],
                "session_kind": req["session_kind"], "impact": req["impact"], "perspectives": req["perspectives"],
                "options": req["options"], "outcome_criteria": req["outcome_criteria"],
                "max_rounds": req["max_rounds"], "regulated": regulated, "approver_role": plan.approval.approver_role,
                "quarantined_options": req.get("quarantined_options", []),
                "target_platform": req.get("target_platform"), "target_format": req.get("target_format")}
    if key == ("A55", "O55"):
        history = (_val(ctx, "content_history", []) or [])
        return {"session": session, "evidence": evidence, "financial": financial, "policy_rules": rules,
                "policy_version": version, "history_titles": [h["title"] for h in history if h.get("title")]}
    if key == ("A04", "O04"):
        return {"session": session, "records": records, "max_rounds": req["max_rounds"]}
    if key == ("A18", "C022"):
        return {"session": session, "records": records, "matrix": matrix, "evidence": evidence,
                "financial": financial}
    if key == ("A44", "C042"):
        proposers = tuple(s.role_id for s in plan.steps if s.workflow_step_index in (2, 3, 4))
        return {"session": session, "records": records, "matrix": matrix, "plan": proposal,
                "reviewer_role": step.role_id, "proposer_roles": proposers, "regulated": regulated,
                "financial": financial, "policy_rules": rules, "policy_version": version}
    if key == ("A48", "C035"):
        return {"session": session, "records": records, "matrix": matrix, "plan": proposal, "review": review,
                "registry_sha256": plan.registry_sha256, "context_version": plan.context_version}
    raise KeyError(key)


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, failure_class: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": failure_class, "message": message}}, {}


def approval_author(row: dict[str, Any]) -> str:
    """The person who asked for the session authors its approval, so they can never approve it (R16-02)."""
    return str(row["actor_id"])


def chain_ok(role_out: dict[str, Any]) -> bool:
    s, rec, mx, pl, rv, sr = (role_out.get(r) or {} for r in ("A03", "A55", "A04", "A18", "A44", "A48"))
    h = sr.get("hashes") or {}
    return bool(sr.get("record_sha256")) and (
        h.get("session") == s.get("session_sha256") == (rv.get("reviewed") or {}).get("session")
        and h.get("records") == rec.get("records_sha256") == mx.get("records_sha256")
        and h.get("matrix") == mx.get("matrix_sha256") == pl.get("matrix_sha256")
        and h.get("plan") == pl.get("plan_sha256") == (rv.get("reviewed") or {}).get("plan")
        and h.get("review") == rv.get("review_sha256")
        and rv.get("disposition") == "HOLD_FOR_HUMAN_APPROVAL" and sr.get("decision") == "HOLD_FOR_HUMAN_APPROVAL"
        and mx.get("outcome") == "EVIDENCE_LEADER" and mx.get("leading_option_id") == pl.get("option_id"))


def build_payload(session: dict[str, Any], proposal: dict[str, Any], record: dict[str, Any]) -> str:
    head = [f"Proposed decision: {proposal['title']}", proposal["summary"]]
    d = proposal.get("direction")
    if d:
        head += [f"Story: {d['story']}", f"Format: {d['format']}", f"CTA: {d['cta']}"]
    else:
        head.append(f"Synthesis routed to {proposal['synthesis_owner']}.")
    rec = record["record"]
    tail = [f"Think Tank session {session['session_id']} ({session['mode']}): {rec['question']}",
            f"Rationale: {rec['rationale']}",
            "Participants: " + ", ".join(f"{p['lens']} ({p['role_id']})" for p in rec["participants"]),
            f"Rounds: {rec['rounds_used']} of at most {rec['max_rounds']}. Evidence: {', '.join(rec['evidence_ids'])}."]
    tail += [f"- Alternative {a['option_id']} {a['title']} [{a['status']}]: {a['reason']}"
             for a in rec["rejected_alternatives"]]
    tail += [f"- Dissent ({d['kind']}) {d['lens']} {d['role_id']} -> {d['preferred_option_id']}: {d['reason']}"
             for d in rec["dissent"]] or ["- No dissent recorded."]
    tail.append("Required validation: " + "; ".join(proposal["required_validation"]))
    tail.append("Recommendation only: a named human decides. Brand knowledge is not independent evidence. "
                "Nothing was produced or published.")
    return "\n".join(head) + MANIFEST_SEPARATOR + "\n".join(tail)


def finalize_w07(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    if not chain_ok(role_out):
        return _fail("final validation failed: think tank hash chain or decision mismatch")
    s, pl, rv, sr = (role_out[r] for r in ("A03", "A18", "A44", "A48"))
    mx = role_out["A04"]
    payload = build_payload(s, pl, sr)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    level = "L4_qualified_human" if (rv["approval_level"] == "L4_qualified_human"
                                     or plan.approval.level == "L4_qualified_human") else "sandbox_review"
    approver = "release_human" if level == "L4_qualified_human" else plan.approval.approver_role
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Think Tank decision {pl['title']}"[:500], "h": psha, "au": approval_author(row),
             "r": "regulated" if level == "L4_qualified_human" else "standard", "l": level})
    creative = s["session_kind"] == "creative"
    result = {"kind": "think_tank_direction" if creative else "think_tank_decision",
              "title": f"Think Tank: {pl['title']}", "payload": payload, "payload_sha256": psha,
              "session_id": s["session_id"], "record_id": sr["record_id"], "record_sha256": sr["record_sha256"],
              "version_name": sr["version_name"], "mode": s["mode"], "question": s["question"],
              "participants": [{"lens": p["lens"], "role_id": p["role_id"], "role_name": p["role_name"],
                                "allocated_by": p["allocated_by"]} for p in s["participants"]],
              "decision": {"option_id": pl["option_id"], "title": pl["title"], "summary": pl["summary"],
                           "support": list(pl["support"]), "direction": pl.get("direction")},
              "alternatives": list(pl["alternatives"]), "dissent": list(sr["record"]["dissent"]),
              "tradeoffs": list(pl["tradeoffs"]), "uncertainty": list(pl["uncertainty"]),
              "required_validation": list(pl["required_validation"]), "rounds_used": mx["rounds_used"],
              "max_rounds": mx["max_rounds"], "votes": [dict(v) for v in mx["votes"]], "votes_decide": False,
              "majority_option_id": mx.get("majority_option_id"), "review": {
                  "review_id": rv["review_id"], "reviewer_role": rv["reviewer_role"], "disposition": rv["disposition"],
                  "findings": list(rv["findings"]), "checks": dict(rv["checks"])},
              "passport_update": dict(sr["passport_update"]), "target_platform": s.get("target_platform"),
              "unavailable_metrics": list(pl.get("unavailable_metrics") or []),
              "decision_owner": {**s["decision_owner"], "role": approver, "level": level},
              "approval_level": level, "approver_role": approver, "findings": list(rv["findings"]), "claims": [],
              "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "session_id": s["session_id"]}


def on_think_tank_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution: the approver's identity and the closure. The Context Passport update is
    applied to this execution record only; nothing is written to brand memory as verified knowledge."""
    res = row["result"]
    approved = decision == "GO"
    return {"session_id": res["session_id"], "record_id": res["record_id"], "approved": approved,
            "approver_id": actor, "closure": "APPROVED" if approved else "REJECTED",
            "passport_update": "RECORDED_ON_EXECUTION" if approved else "DISCARDED", "memory_written": False}


__all__ = ["thinktank_context", "request_item", "w07_inputs", "finalize_w07", "on_think_tank_decision",
           "approval_author", "chain_ok", "build_payload"]
