"""W26 policy and rights change: context facts, step inputs, finalizer and approval hook.

Context (prepare): the change request (caller text, sanitized and treated as data), the brand's current
policy version, the approvals the change could affect (PENDING or GO) with their exact content, the
calendar entries and prepared schedules linked to them, and the brand's knowledge sources.

Finalize: one policy transaction (``core.policy.PolicyStore.apply``: new version + approval revocations
+ impacts + audit), then the calendar holds and schedule cancellations through ``CalendarStore`` and the
memory retractions through ``BrandMemory``, then one PENDING approval of the policy version for a human.
A replay after a crash finds the version already written and only completes what is missing.

``brand_policy`` (every workflow): the current rules, so the planner refuses a disabled platform and
the review steps (W12 A43, W09 A22, W10 A43) block content that breaks the current policy.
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
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.policy import PolicyConflict
from brain_nexus.publishing.calendar import CalendarError

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_CANDIDATES = 200
MANIFEST_SEPARATOR = "\n\n---\n"  # skills_video.NARRATIVE_END == skills_creative.PACKAGE_END
LIVE_ENTRY = ("AWAITING_APPROVAL", "APPROVED", "SCHEDULE_PREPARED")
NOT_CONTENT = ("portfolio", "policy_change", "context_handoff", "manual_evidence",  # not content approvals
               "prompt_optimization", "credential_lifecycle", "agent_factory",
               "think_tank_decision")  # a W07 creative direction (think_tank_direction) is content


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def _agent(tenant: str, brand: str, role: str) -> Principal:
    return Principal(actor_id=f"agent:{role}", roles=frozenset({"agent"}),
                     scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))


# ---- context ----------------------------------------------------------------------------------------
def policy_context(brain: CentralBrain, tenant: str, brand: str) -> ContextItem:
    """Always AVAILABLE (version 0 = no brand policy yet), so it never adds to ``missing``."""
    cur = brain.policy.current(tenant, brand)
    value = ({"version": cur["version"], "policy_id": cur["policy_id"], "policy_sha256": cur["policy_sha256"],
              "rules": list(cur["rules"])} if cur else {"version": 0, "policy_id": None, "policy_sha256": None,
                                                        "rules": []})
    return _item("brand_policy", value, "db:policy_versions")


def _reviewable_text(workflow_id: str | None, payload: str, media: dict[str, Any]) -> tuple[str, int | None]:
    """The text the review step checked, so W26 judges an approved asset exactly as its review did:
    W09/W08 narrative (not the manifest); W10 caption plus slide copy, with the caption's length."""
    head = payload.split(MANIFEST_SEPARATOR, 1)[0]
    if workflow_id in ("W09", "W08", "W07"):  # W07: the proposed direction, not the session record
        return head, None
    if workflow_id == "W10":
        slides = "\n".join(f"{s.get('headline') or ''}. {s.get('body') or ''} {s.get('footer') or ''}".strip()
                           for s in media.get("slides", []))
        return head + "\n" + slides, len(head)
    return payload, None


def real_words(brain: CentralBrain, tenant: str, brand: str, approval_id: str) -> dict[str, Any] | None:
    """The words an approval is about when its production run wrote a real script (Mission 44)."""
    from brain_nexus.publishing.whatsapp.from_approved import piece

    with brain.db.scoped(tenant, brand) as conn:
        return piece(conn, tenant, brand, approval_id)


def _candidates(brain: CentralBrain, tenant: str, brand: str) -> tuple[list[dict[str, Any]], bool]:
    with brain.db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT approval_id, decision, asset_sha256, subject_ref FROM approvals WHERE brand_id=:b"
            " AND decision IN ('PENDING','GO') ORDER BY created_at, approval_id LIMIT :n"),
            {"b": brand, "n": MAX_CANDIDATES + 1}).mappings().all()
    out = []
    for r in rows[:MAX_CANDIDATES]:
        aid = str(r["approval_id"])
        cand: dict[str, Any] = {"approval_id": aid, "decision": r["decision"], "asset_sha256": r["asset_sha256"]}
        subject = r["subject_ref"] or ""
        if subject.startswith("brain:"):
            ex = brain.store.get(tenant, brand, subject.split(":", 2)[1])
            res = (ex or {}).get("result") or {}
            if res.get("kind") in NOT_CONTENT:
                continue
            if ex and res.get("payload") and res.get("payload_sha256") == r["asset_sha256"]:
                know = next((i for i in (ex.get("context") or {}).get("items", []) if i["key"] == "topic_knowledge"),
                            None)
                media = res.get("media") or {}
                body, chars = _reviewable_text(ex.get("spec_workflow_id"), res["payload"], media)
                cand.update(workflow_id=ex.get("spec_workflow_id"),
                            platform=res.get("target_platform") or (ex.get("objective") or {}).get("platform"),
                            text=body, chars=chars,
                            source_refs=sorted({k["source_ref"] for k in (know or {}).get("value") or []}),
                            licenses=[media["typeface_license"]] if media.get("typeface_license") else [])
            elif ex and (words := real_words(brain, tenant, brand, aid)) and words["sha256"] == r["asset_sha256"]:
                cand.update(workflow_id=ex.get("spec_workflow_id"), text=words["text"], chars=len(words["text"]),  # Mission 44
                            platform=res.get("target_platform") or (ex.get("objective") or {}).get("platform"),
                            source_refs=[], licenses=[])
        entries = [e for e in brain.calendar.by_link(tenant, brand, "approval_id", aid) if e["status"] in LIVE_ENTRY]
        cand["calendar_entry_ids"] = [e["entry_id"] for e in entries]
        cand["intent_ids"] = [i["intent_id"] for e in entries for i in brain.calendar.intents(
            tenant, brand, entry_id=e["entry_id"], prepared_only=True)]
        out.append(cand)
    return out, len(rows) > MAX_CANDIDATES


def change_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    pc = req.policy_change
    assert pc is not None
    summary, notes = sanitize(pc.summary)
    quarantined = []
    rules = []
    for i, r in enumerate(pc.rules):
        value = r.value
        if value is not None:
            value, rnotes = sanitize(value)
            if "instruction_like_text_treated_as_data" in rnotes:
                quarantined.append(i)
        rules.append({"rule": r.rule, "platform": r.platform, "value": value or None, "limit": r.limit})
    if "instruction_like_text_treated_as_data" in notes:
        quarantined.append(-1)  # the summary itself; recorded, the rules decide
    candidates, truncated = _candidates(brain, tenant, brand)
    knowledge = brain.memory.knowledge(_agent(tenant, brand, "A48"), brand, ("knowledge", "guideline", "tone",
                                                                             "audience"), (), 500)
    return (
        _item("policy_request", {"kind": pc.kind, "summary": summary or "policy change", "source_ref": pc.source_ref,
                                 "rules": rules, "override_veto": pc.override_veto,
                                 "quarantined_rules": [q for q in quarantined if q >= 0],
                                 "summary_notes": list(notes)}, "request:policy_change (caller text is data)",
              Trust.UNTRUSTED),
        _item("policy_candidates", {"candidates": candidates, "truncated": truncated},
              "db:approvals + brain_executions + content_calendar_entries + schedule_intents"),
        _item("knowledge_sources", [{"item_id": str(k["item_id"]), "kind": k["kind"], "title": k["title"],
                                     "source_ref": k["source_ref"], "version": k["version"]} for k in knowledge],
              "db:memory_items", Trust.TRUSTED),
    )


# ---- step inputs ------------------------------------------------------------------------------------
def w26_inputs(plan: ExecutionPlan, key: tuple[str, str | None], ctx: ExecutionContext,
               by_role: dict[str, Any], tenant_id: str) -> dict[str, Any]:
    req = _val(ctx, "policy_request", {})
    cur = _val(ctx, "brand_policy", {"version": 0, "policy_sha256": None, "rules": []})
    ch, imp = by_role.get("A42") or {}, by_role.get("A43") or {}
    disp, acc, q = by_role.get("A41") or {}, by_role.get("A46") or {}, by_role.get("A29") or {}
    if key == ("A42", "C046"):
        return {"kind": req["kind"], "summary": req["summary"], "source_ref": req["source_ref"], "rules": req["rules"],
                "current": {"version": cur["version"], "policy_sha256": cur["policy_sha256"], "rules": cur["rules"]},
                "quarantined_rules": req.get("quarantined_rules", []), "override_veto": req.get("override_veto", False)}
    if key == ("A43", "C034"):
        cands = _val(ctx, "policy_candidates", {"candidates": [], "truncated": False})
        return {"version": ch["version"], "policy_sha256": ch["policy_sha256"], "rules": ch["rules"],
                "candidates": cands["candidates"], "candidates_truncated": cands["truncated"],
                "knowledge": _val(ctx, "knowledge_sources", [])}
    if key == ("A41", "O41"):
        return {"version": ch["version"], "policy_sha256": ch["policy_sha256"], "parent_sha256": ch["parent_sha256"],
                "kind": ch["kind"], "added_rule_ids": [r["rule_id"] for r in ch.get("added", [])],
                "impact_sha256": imp["impact_sha256"], "counts": imp["counts"],
                "override_veto": req.get("override_veto", False)}
    if key == ("A46", "O46"):
        chans = (_val(ctx, "channel", {}) or {}).get("channels", [])
        return {"version": ch["version"], "policy_sha256": ch["policy_sha256"], "rules": ch["rules"],
                "channels": [{"channel_id": c["channel_id"], "platform": c["platform"],
                              "live_enabled": bool(c.get("live_enabled"))} for c in chans]}
    if key == ("A29", "C040"):
        return {"tenant_id": tenant_id, "version": ch["version"], "policy_sha256": ch["policy_sha256"],
                "impacts": imp["impacts"], "impact_sha256": imp["impact_sha256"],
                "disposition_sha256": disp["disposition_sha256"], "access_sha256": acc["access_sha256"]}
    if key == ("A48", "C035"):
        return {"version": ch["version"], "parent_sha256": ch["parent_sha256"], "policy_sha256": ch["policy_sha256"],
                "kind": ch["kind"], "summary": ch["summary"], "impacts": imp["impacts"],
                "queue_sha256": q["queue_sha256"], "added_rule_ids": [r["rule_id"] for r in ch.get("added", [])]}
    raise KeyError(key)


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID", code: str | None = None) -> tuple[str, dict, dict]:
    failure = {"failure_class": cls, "message": message}
    if code:
        failure["code"] = code
    return "HELD", {"failure": failure}, {}


def finalize_w26(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand, corr = str(row["execution_id"]), row["tenant_id"], row["brand_id"], row["correlation_id"]
    ch, imp, disp = role_out.get("A42") or {}, role_out.get("A43") or {}, role_out.get("A41") or {}
    acc, q, lin = role_out.get("A46") or {}, role_out.get("A29") or {}, role_out.get("A48") or {}
    sha = ch.get("policy_sha256")
    if (not sha or any(x.get("policy_sha256") != sha for x in (imp, disp, acc, q, lin))
            or lin.get("decision") != "HOLD_FOR_HUMAN_APPROVAL" or q.get("publish_state") != "NOT_PUBLISHED"
            or q.get("submitted") is not False or not disp.get("mandatory_veto")):
        return _fail("final validation failed: policy hash chain or decision mismatch")
    version = int(ch["version"])
    policy_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-policy:{eid}:{sha}")
    reasons = {(i["subject_kind"], i["subject_id"]): list(i["reasons"]) for i in imp.get("impacts", [])}
    revoke = [{**r, "reasons": reasons.get(("approval", r["approval_id"]), [])} for r in q.get("revoke_approvals", [])]
    flagged = [{"approval_id": i["subject_id"], "asset_sha256": i.get("asset_sha256"), "reasons": list(i["reasons"])}
               for i in imp.get("impacts", []) if i["subject_kind"] == "approval" and i["action"] == "FLAG"]
    change = {"change_id": ch["change_id"], "source_ref": ch["source_ref"], "added": ch.get("added", []),
              "receipt": ch.get("receipt"), "disposition": disp.get("disposition"),
              "override_requested": disp.get("override_requested"), "override_refused": disp.get("override_refused"),
              "access_removed": acc.get("removed", []), "lineage": lin.get("lineage"),
              "hashes": {k: v for k, v in (("impact", imp.get("impact_sha256")), ("disposition",
                         disp.get("disposition_sha256")), ("access", acc.get("access_sha256")),
                         ("queue", q.get("queue_sha256")), ("lineage", lin.get("lineage_sha256")))}}
    try:
        applied = brain.policy.apply(
            tenant, brand, policy_id=policy_id, version=version, parent_sha256=ch.get("parent_sha256"),
            policy_sha256=sha, change_kind=ch["kind"], summary=ch["summary"], rules=list(ch["rules"]), change=change,
            execution_id=eid, actor="agent:A41", revoke=revoke, flagged=flagged, correlation_id=corr)
    except PolicyConflict as e:
        return _fail(e.message, "POLICY_HOLD", e.code)
    revoked = applied["revoked"] if applied["created"] else [
        i["subject_id"] for i in brain.policy.impacts(tenant, brand, str(policy_id))
        if i["subject_kind"] == "approval" and i["action"] == "REVOKED"]
    revoked_set = set(revoked)
    # Holds and cancellations only follow an approval that was actually revoked (not one skipped as changed).
    owner = {i["subject_id"]: i for i in imp.get("impacts", [])
             if i["subject_kind"] in ("calendar_entry", "schedule_intent") and i.get("via_approval_id")}
    cancelled, held, retracted = [], [], []
    for intent_id in q.get("cancel_intents", []):
        if owner.get(intent_id, {}).get("via_approval_id") not in revoked_set:
            continue
        try:
            brain.calendar.cancel_intent(tenant, brand, intent_id, actor="agent:A29",
                                         reason=f"approval revoked by policy v{version}", correlation_id=corr)
        except CalendarError:
            pass  # already cancelled / superseded (replay): nothing to do
        brain.policy.record_impact(tenant, brand, policy_id, "schedule_intent", intent_id,
                                   owner[intent_id].get("asset_sha256"), "CANCELLED",
                                   [f"approval revoked by policy v{version}"], "agent:A29")
        cancelled.append(intent_id)
    for entry_id in q.get("hold_entries", []):
        if owner.get(entry_id, {}).get("via_approval_id") not in revoked_set:
            continue
        entry = brain.calendar.get_entry(tenant, brand, entry_id)
        if entry is not None and entry["status"] in ("AWAITING_APPROVAL", "APPROVED"):
            brain.calendar.transition(tenant, brand, entry_id, "REJECTED", actor="agent:A29",
                                      reason=f"approval revoked by policy v{version}",
                                      fields={"last_error": f"approval revoked by policy v{version}; redraft"},
                                      correlation_id=corr)
        brain.policy.record_impact(tenant, brand, policy_id, "calendar_entry", entry_id,
                                   owner[entry_id].get("asset_sha256"), "HELD",
                                   [f"approval revoked by policy v{version}"], "agent:A29")
        held.append(entry_id)
    agent = _agent(tenant, brand, "A48")
    for r in lin.get("retract", []):
        new = brain.memory.retract_knowledge(agent, brand, item_id=uuid.UUID(r["item_id"]), reason=r["reason"],
                                             source_ref=f"policy:{policy_id}")
        brain.policy.record_impact(tenant, brand, policy_id, "memory_item", r["item_id"], None, "RETRACTED",
                                   [r["reason"]], "agent:A48")
        retracted.append({"item_id": r["item_id"], "retraction_item_id": str(new) if new else None})
    lines = [f"Brand policy v{version} ({ch['kind']}): {ch['summary']}",
             f"Policy hash {sha}; parent {ch.get('parent_sha256') or 'none (first version)'}.",
             f"Rules now in force: {len(ch['rules'])}; added by this change: {len(ch.get('added', []))}."]
    lines += [f"- {r['rule']} [{r['platform']}]" + (f": {r['value']}" if r.get("value") else "")
              + (f" ({r['limit']} chars)" if r.get("limit") else "") for r in ch.get("added", [])]
    lines += [f"Applied now: {len(revoked)} approval(s) revoked, {len(held)} calendar entr(y/ies) held, "
              f"{len(cancelled)} prepared schedule(s) cancelled, {len(retracted)} memory item(s) retracted, "
              f"{len(flagged)} approval(s) flagged for manual review.",
              "Confirm to keep this version; reject to append a revert (revoked approvals stay revoked).",
              "Nothing was published or submitted."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Brand policy v{version}: {ch['summary']}"[:500], "h": psha, "au": row["actor_id"]})
    result = {"kind": "policy_change", "title": f"Brand policy v{version}", "payload": payload,
              "payload_sha256": psha, "policy_id": str(policy_id), "version": version, "policy_sha256": sha,
              "parent_sha256": ch.get("parent_sha256"), "added_rules": ch.get("added", []),
              "revoked_approval_ids": revoked, "held_entry_ids": held, "cancelled_intent_ids": cancelled,
              "retracted": retracted, "flagged_approval_ids": [f["approval_id"] for f in flagged],
              "skipped": applied.get("skipped", []), "kept_count": int((imp.get("counts") or {}).get("KEPT", 0)),
              "override_requested": bool(disp.get("override_requested")),
              "override_refused": bool(disp.get("override_refused")), "access_removed": acc.get("removed", []),
              "decision_rights": disp.get("decision_rights", []), "approval_level": "sandbox_review",
              "approver_role": "sandbox_approver", "findings": [], "claims": [], "published": False,
              "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "policy_id": str(policy_id)}


# ---- approval hook ----------------------------------------------------------------------------------
def on_policy_decision(brain: CentralBrain, actor: str, row: dict[str, Any], decision: str,
                       note: str | None) -> dict[str, Any]:
    res = row["result"]
    if decision == "GO":
        return {"policy_id": res["policy_id"], "version": res["version"], "confirmed": True}
    rev = brain.policy.revert(row["tenant_id"], row["brand_id"], rejected_version=int(res["version"]), actor=actor,
                              reason=note or "rejected by a human reviewer", correlation_id=row["correlation_id"])
    return {"policy_id": res["policy_id"], "version": res["version"], "confirmed": False, "revert": rev}


__all__ = ["policy_context", "change_context", "w26_inputs", "finalize_w26", "on_policy_decision"]
