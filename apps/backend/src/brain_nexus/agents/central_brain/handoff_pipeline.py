"""W20 context handoff: context facts, step inputs, finalizer and approval hook (T03 alignment).

Context (prepare), all read in the requester's brand scope:

* ``handoff_request``: the caller's purpose (sanitized, data only), subject, target workflow, due date.
* ``handoff_subject``: the calendar entry or execution being handed off, with the approvals that
  govern it and the memory items it was built on. Not found in this scope -> MISSING (the run holds).
* ``handoff_memory``: the brand's memory items as references (IDs, versions, hashes, status, trust),
  never their content; a secret-like item is only flagged, by deterministic code.
* ``handoff_decisions``: the subject's approvals (decision, exact hash, revocation reason).
* ``handoff_receiver``: the receiver resolved from the registry (target workflow step 1 owner and its
  exact, executable capability mappings). Never from agent output.

Finalize re-reads the policy version, the subject and its sources: anything that changed since the
passport was issued is stale and holds the run (route back to the originating owner). Otherwise it
writes the durable task record (``agents.handoff.repository``) and one PENDING approval: a human
accepts the handoff before the receiving workflow relies on it.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.compliance import disabled_platforms
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_handoff import PASSPORT_LIMIT, SECRET_RE
from brain_nexus.agents.handoff.repository import HandoffConflict
from brain_nexus.core.contracts import format_utc

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_MEMORY = 500
ENVELOPE_KEYS = ("envelope_id", "envelope_sha256", "allowed_refs", "denied_refs", "tools", "added_grants", "default")


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def _subject(brain: CentralBrain, tenant: str, brand: str, kind: str, sid: str) -> dict[str, Any]:
    if kind == "calendar_entry":
        e = brain.calendar.get_entry(tenant, brand, sid)
        if e is None:
            return {"kind": kind, "subject_id": sid, "found": False}
        content = brain.store.get(tenant, brand, e["content_execution_id"]) if e.get("content_execution_id") else None
        return {"kind": kind, "subject_id": sid, "found": True, "brand_id": e["brand_id"], "platform": e["platform"],
                "workflow_id": (content or {}).get("spec_workflow_id"), "status": e["status"],
                "version": int(e["version"]), "topic": e["topic"] or "",
                "approval_ids": [str(a) for a in (e.get("plan_approval_id"), e.get("approval_id")) if a],
                "source_item_ids": [str(i) for i in (e.get("knowledge_item_ids") or [])],
                "asset_sha256": ((content or {}).get("result") or {}).get("payload_sha256")}
    ex = brain.store.get(tenant, brand, sid)
    if ex is None:
        return {"kind": kind, "subject_id": sid, "found": False}
    know = next((i for i in (ex.get("context") or {}).get("items", []) if i["key"] == "topic_knowledge"), None)
    res = ex.get("result") or {}
    return {"kind": kind, "subject_id": sid, "found": True, "brand_id": ex["brand_id"],
            "platform": (ex.get("objective") or {}).get("platform") or "", "workflow_id": ex.get("spec_workflow_id"),
            "status": ex["status"], "version": None,
            "topic": ((ex.get("normalized") or {}).get("intent") or {}).get("topic") or "",
            "approval_ids": [str(ex["approval_id"])] if ex.get("approval_id") else [],
            "source_item_ids": [str(k["item_id"]) for k in ((know or {}).get("value") or [])],
            "asset_sha256": res.get("payload_sha256")}


def _decisions(brain: CentralBrain, tenant: str, brand: str, ids: list[str]) -> list[dict[str, Any]]:
    if not ids:
        return []
    with brain.db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT approval_id, decision, asset_sha256, level, revoked_reason, revoked_at FROM approvals"
            " WHERE brand_id=:b AND approval_id = ANY(:ids) ORDER BY created_at, approval_id"),
            {"b": brand, "ids": [uuid.UUID(i) for i in ids]}).mappings().all()
    # decided_at is unknown for GO/REJECTED (approvals has no decision timestamp): reported as None.
    return [{"approval_id": str(r["approval_id"]), "decision": r["decision"], "asset_sha256": r["asset_sha256"] or "",
             "level": r["level"], "revoked_reason": r["revoked_reason"],
             "decided_at": format_utc(r["revoked_at"]) if r["revoked_at"] else None} for r in rows]


def _memory(brain: CentralBrain, tenant: str, brand: str, ids: list[str] | None = None) -> list[dict[str, Any]]:
    """The brand's latest ``MAX_MEMORY`` items, or exactly ``ids`` (the stale check at finalize)."""
    where, params = "m.brand_id = :b", {"b": brand, "n": MAX_MEMORY}
    if ids is not None:
        where += " AND m.item_id = ANY(:ids)"
        params["ids"] = [uuid.UUID(i) for i in ids]
    with brain.db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT m.item_id, m.brand_id, m.kind, m.title, m.content, m.source_ref, m.version, m.status, m.trust,"
            " m.tags, m.content_sha256, m.created_at, NOT EXISTS (SELECT 1 FROM memory_items n"
            " WHERE n.supersedes = m.item_id AND n.kind = m.kind) AS current"
            " FROM memory_items m WHERE " + where + " ORDER BY m.created_at DESC, m.item_id LIMIT :n"),
            params).mappings().all()
    return [{"item_id": str(r["item_id"]), "brand_id": r["brand_id"], "kind": r["kind"], "title": r["title"] or "",
             "source_ref": r["source_ref"], "version": int(r["version"]), "status": r["status"], "trust": r["trust"],
             "tags": list(r["tags"] or []), "content_sha256": r["content_sha256"],
             "created_at": format_utc(r["created_at"]), "current": bool(r["current"]),
             "secret_like": bool(SECRET_RE.search(r["content"] or ""))} for r in rows]


def _receiver(brain: CentralBrain, target: str) -> dict[str, Any]:
    reg = brain.registry
    wf = reg.workflows.get(target)
    if wf is None or not wf.steps:
        return {"workflow_id": target, "step_index": 1, "role_id": None, "registry_owner_id": None}
    st = wf.steps[0]
    caps = [c for c in reg.mapped_capabilities(st.owner_id, target)
            if reg.implementation(st.owner_id, c, target) is not None and reg.executable_pair(st.owner_id, c)]
    return {"workflow_id": target, "step_index": st.index, "role_id": st.owner_id, "registry_owner_id": st.owner_id,
            "capability_ids": caps, "allowed_tools": sorted(reg.agents[st.owner_id].allowed_tools),
            "expected_output": st.output, "gate": st.gate}


def handoff_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    h = req.context_handoff
    assert h is not None
    purpose, notes = sanitize(h.purpose)
    subj = _subject(brain, tenant, brand, h.subject_kind, h.subject_id)
    decisions = _decisions(brain, tenant, brand, subj.get("approval_ids", [])) if subj["found"] else []
    return (
        _item("handoff_request", {"subject_kind": h.subject_kind, "subject_id": h.subject_id,
                                  "target_workflow_id": h.target_workflow_id, "purpose": purpose or "context handoff",
                                  "due_date": h.due_date, "purpose_notes": list(notes),
                                  "originating_owner": p.actor_id}, "request:context_handoff (caller text is data)",
              Trust.UNTRUSTED),
        _item("handoff_subject", subj, "db:content_calendar_entries" if h.subject_kind == "calendar_entry"
              else "db:brain_executions", ok=subj["found"]),
        _item("handoff_memory", _memory(brain, tenant, brand), "db:memory_items (references only)", Trust.TRUSTED),
        _item("handoff_decisions", decisions, "db:approvals"),
        _item("handoff_receiver", _receiver(brain, h.target_workflow_id), "registry:workflows+role_mappings"),
    )


# ---- step inputs (by step id: A48 and A03 each own two W20 steps) ------------------------------------
def task_id_for(tenant: str, brand: str, execution_id: str) -> str:
    """Opaque and deterministic per execution, so a replayed finalize finds the same record."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-task:{tenant}:{brand}:{execution_id}"))


def w20_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str) -> dict[str, Any]:
    req = _val(ctx, "handoff_request", {})
    subj = _val(ctx, "handoff_subject")
    item = ctx.get("handoff_subject")
    found = item is not None and item.status is ContextStatus.AVAILABLE
    pol = _val(ctx, "brand_policy", {"version": 0, "policy_sha256": None, "rules": []})
    policy = {"version": int(pol.get("version") or 0), "policy_sha256": pol.get("policy_sha256"),
              "disabled_platforms": sorted(disabled_platforms(pol.get("rules") or []))}
    receiver = _val(ctx, "handoff_receiver", {})
    scope = {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id, "property_id": ctx.scope.property_id}
    by_index = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    passport = (by_index.get(1) or {}).get("passport")
    env, rec = by_index.get(2) or {}, (by_index.get(3) or {}).get("record")
    receipt = (by_index.get(4) or {}).get("receipt") or {}
    plan_facts = {"context_version": plan.context_version, "registry_sha256": plan.registry_sha256,
                  "workflow_id": plan.workflow_id, "step_ids": [s.step_id for s in plan.steps]}
    idx = step.workflow_step_index
    if idx == 1:
        return {"stage": "passport", "scope": scope, "purpose": req.get("purpose", ""),
                "target_workflow_id": req.get("target_workflow_id", ""), "due_date": req.get("due_date"),
                "subject": {**subj, "found": found} if subj else None, "memory": _val(ctx, "handoff_memory", []),
                "decisions": _val(ctx, "handoff_decisions", []), "policy": policy, "receiver": receiver,
                "versions": {"context_version": plan.context_version, "registry_sha256": plan.registry_sha256},
                "limit": PASSPORT_LIMIT}
    if idx == 2:
        return {"scope": scope, "passport": passport, "receiver": receiver, "policy": policy}
    if idx in (3, 4):
        return {"stage": "task_record" if idx == 3 else "receipt",
                "task_id": task_id_for(ctx.scope.tenant_id, ctx.scope.brand_id or "", execution_id),
                "originating_owner": req.get("originating_owner") or ctx.actor_id, "execution_id": execution_id,
                "passport": passport, "envelope": env, "receiver": receiver, "plan": plan_facts,
                "record": rec if idx == 4 else None}
    if idx == 5:
        return {"stage": "feedback", "scope": scope, "passport": passport,
                "receipt_sha256": receipt.get("seal"), "receipt_accepted": receipt.get("accepted")}
    raise KeyError((step.role_id, step.capability_id))


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID", code: str | None = None) -> tuple[str, dict, dict]:
    failure = {"failure_class": cls, "message": message}
    if code:
        failure["code"] = code
    return "HELD", {"failure": failure}, {}


def stale_reasons(brain: CentralBrain, tenant: str, brand: str, passport: dict[str, Any]) -> list[str]:
    """Deterministic re-check at finalize: what changed since the passport was issued."""
    out: list[str] = []
    cur = brain.policy.current(tenant, brand)
    if (cur["policy_sha256"] if cur else None) != (passport.get("versions") or {}).get("policy_sha256"):
        out.append("brand policy changed since the passport was issued")
    s = passport.get("subject") or {}
    now = _subject(brain, tenant, brand, s.get("kind", ""), s.get("subject_id", "")) if s.get("kind") else None
    if now is None or not now["found"]:
        out.append("the subject no longer exists in this scope")
    elif s.get("version") is not None and now.get("version") != s.get("version"):
        out.append(f"the subject changed (version {s.get('version')} -> {now.get('version')})")
    if now and now["found"]:
        before = {d["approval_id"]: d["decision"] for d in passport.get("decisions", [])}
        for d in _decisions(brain, tenant, brand, now.get("approval_ids", [])):
            if d["approval_id"] in before and before[d["approval_id"]] != d["decision"]:
                out.append(f"decision {d['approval_id']} changed ({before[d['approval_id']]} -> {d['decision']})")
    srcs = [src["item_id"] for src in passport.get("sources", [])]
    current = {m["item_id"]: m for m in _memory(brain, tenant, brand, srcs)} if srcs else {}
    for src in passport.get("sources", []):
        m = current.get(src["item_id"])
        if m is None or not m["current"] or m["status"] != "active" or m["content_sha256"] != src["content_sha256"]:
            out.append(f"source {src['item_id']} was revoked, superseded or changed: revalidate")
    return out


def finalize_w20(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand, corr = str(row["execution_id"]), row["tenant_id"], row["brand_id"], row["correlation_id"]
    by_index = {s.workflow_step_index: outputs.get(s.step_id) or {} for s in plan.steps}
    s1, env, s3, s4, s5 = (by_index.get(i) or {} for i in (1, 2, 3, 4, 5))
    pp, rec, rcpt, fb = s1.get("passport") or {}, s3.get("record") or {}, s4.get("receipt") or {}, s5.get("feedback")
    psha = pp.get("passport_sha256")
    if (not psha or env.get("passport_sha256") != psha or rec.get("passport_sha256") != psha
            or rec.get("envelope_sha256") != env.get("envelope_sha256") or rcpt.get("record_sha256") !=
            rec.get("record_sha256") or rcpt.get("accepted") is not True or s5.get("receipt_sha256") != rcpt.get("seal")
            or s5.get("asset_sha256") != psha or s5.get("decision") != "HOLD_FOR_HUMAN_APPROVAL" or fb is None
            or rec.get("task_id") != task_id_for(tenant, brand, eid)):
        return _fail("final validation failed: passport/envelope/record/receipt hash chain mismatch")
    stale = stale_reasons(brain, tenant, brand, pp)
    if stale:
        return _fail("handoff rejected as stale; routed back to the originating owner "
                     f"{rec.get('originating_owner')}: " + "; ".join(stale[:5]), "POLICY_HOLD", "STALE_CONTEXT")
    subj = pp.get("subject") or {}
    lines = [f"Context handoff of {subj.get('kind')} {subj.get('subject_id')} to {rec['target_workflow_id']} "
             f"(receiver {rec['receiver_role_id']} / {rec['capability_id']}).",
             f"Purpose: {rec.get('objective') or '-'}",
             f"Passport {pp['passport_id']} ({psha}): {len(pp.get('sources', []))} source(s), "
             f"{len(pp.get('hypotheses', []))} labelled hypothes(i/e)s, {len(pp.get('decisions', []))} decision(s), "
             f"{len(pp.get('excluded', []))} excluded, {len(pp.get('conflicts', []))} conflict ticket(s), "
             f"{pp.get('trimmed', 0)} trimmed to the limit of {pp.get('limit')}.",
             f"Policy v{(pp.get('versions') or {}).get('policy_version', 0)}; task {rec['task_id']}; receipt seal "
             f"{rcpt['seal']} ({rcpt['seal_kind']}).",
             "Accept to let the receiving workflow rely on this context; reject to discard it. Nothing was published."]
    payload = "\n".join(lines)
    ahash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{ahash}")
    try:
        stored, created = brain.handoffs.create(tenant, brand, task_id=uuid.UUID(rec["task_id"]), values={
            "property_id": row["property_id"], "receiver_role_id": rec["receiver_role_id"],
            "receiver_capability_id": rec["capability_id"], "target_workflow_id": rec["target_workflow_id"],
            "subject_kind": subj["kind"], "subject_id": subj["subject_id"], "execution_id": eid,
            "originating_owner": rec["originating_owner"], "passport_sha256": psha,
            "envelope_sha256": env["envelope_sha256"], "record_sha256": rec["record_sha256"],
            "receipt_sha256": rcpt["seal"], "context_version": rec["context_version"],
            "policy_version": int((pp.get("versions") or {}).get("policy_version") or 0),
            "policy_sha256": rec.get("policy_sha256"), "passport": pp, "record": rec, "receipt": rcpt, "feedback": fb,
            "approval_id": approval_id}, actor="agent:A03", correlation_id=corr)
    except HandoffConflict as e:
        return _fail(e.message, "POLICY_HOLD", e.code)
    # the approval after the record: a refused record (collision) never leaves a dangling approval
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Context handoff to {rec['target_workflow_id']} ({subj.get('kind')})"[:500],
             "h": ahash, "au": row["actor_id"]})
    result = {"kind": "context_handoff", "title": f"Context handoff to {rec['target_workflow_id']}",
              "payload": payload, "payload_sha256": ahash, "task_id": rec["task_id"],
              "handoff_status": stored["status"], "target_workflow_id": rec["target_workflow_id"],
              "receiver_role_id": rec["receiver_role_id"], "receiver_capability_id": rec["capability_id"],
              "passport": pp, "envelope": {k: env.get(k) for k in ENVELOPE_KEYS},
              "record": rec, "receipt": rcpt, "feedback": fb, "approval_level": "sandbox_review",
              "approver_role": "sandbox_approver", "findings": [], "claims": [], "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": ahash, "task_id": rec["task_id"], "recorded": created}


# ---- approval hook ----------------------------------------------------------------------------------
def on_handoff_decision(brain: CentralBrain, actor: str, row: dict[str, Any], decision: str) -> dict[str, Any]:
    res = row["result"]
    status = "ACCEPTED" if decision == "GO" else "REJECTED"
    out = brain.handoffs.decide(row["tenant_id"], row["brand_id"], res["task_id"], status, actor,
                                row["correlation_id"])
    return {"task_id": res["task_id"], "status": (out or {}).get("status")}


__all__ = ["handoff_context", "w20_inputs", "finalize_w20", "on_handoff_decision", "stale_reasons", "task_id_for"]
