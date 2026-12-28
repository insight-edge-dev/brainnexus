"""W06 standard cross-department content pipeline: context facts, step inputs, run orchestration and summary.

One run = one approved calendar entry on its own authorized channel (WhatsApp; YouTube ``short_video`` /
``long_video`` entries reuse the W09/W08 scripts and hold at the creative step until an owner-approved YouTube
creative profile exists, see ``w06_youtube``). Composition, not duplication:

* opportunity scoring and content planning: the W05 entry as stored (priority, decision hash, portfolio
  approval), read here; W05 is not re-run;
* context assembly: the Central Brain context engine grounded in the entry's knowledge items, the brand policy
  (W26) and, if one was accepted, the entry's W20 Context Passport;
* generation, fact-check, creative package, candidate and compliance record: the W06 plan (``skills_standard``);
* approval: the generic Central Brain finalizer writes one PENDING approval of the exact candidate hash
  (author ``agent:A15``); the approvals API refuses agents and the creator;
* scheduling preparation: only after a human GO, through the existing W14 path (``CentralBrain.schedule_entry``).

A step result HELD stops every descendant (the Temporal workflow stops at the first HELD step). A fact-check
RETURN_TO_DRAFT_OWNER gets at most one deterministic redraft round (``skills_standard.redraft_directive``) as a
new execution linked to the returned one; otherwise the run ends HELD with the returned claims listed.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import TYPE_CHECKING, Any

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    NormalizedObjective,
    ObjectiveRequest,
    StandardPipelineParams,
    Trust,
)
from brain_nexus.agents.central_brain.context import ContextScopeError
from brain_nexus.agents.central_brain.skills_standard import (
    MAX_REDRAFT_ROUNDS,
    NOT_REACHED,
    W06_GATES,
    redraft_directive,
)
from brain_nexus.publishing.calendar import CalendarError

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain
    from brain_nexus.core.authz import Principal

DRAFTABLE = ("PLANNED", "REJECTED")
# Context the W06 input contract cannot do without (step 1 gate). Optional items (audience, history, guidelines)
# that are missing stay listed in the execution context but do not hold the run.
ESSENTIAL_CONTEXT = frozenset({"calendar_entry", "opportunity", "topic_knowledge", "channel", "brand_policy"})
W06_PLATFORMS = ("whatsapp", "youtube")


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def _sha(text_: str) -> str:
    return hashlib.sha256(text_.encode("utf-8")).hexdigest()


# ---- context facts (prepare) -----------------------------------------------------------------------
def w06_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest) -> tuple[tuple[ContextItem, ...],
                                                                                    dict[str, Any] | None]:
    from brain_nexus.agents.central_brain import topic_choice
    from brain_nexus.agents.central_brain.pipeline import _approval_facts

    sp = req.standard_pipeline
    assert sp is not None
    tenant, brand = p.scope.tenant_id, req.brand_id
    entry = brain.calendar.get_entry(tenant, brand, sp.entry_id)
    if entry is None:
        raise ContextScopeError("NOT_FOUND", "calendar entry not found", 404)
    if entry["channel_id"] != req.channel_id or entry["platform"] != req.platform:
        raise ContextScopeError("SCOPE_DENIED", "request channel does not match the calendar entry")
    if entry["source"] == "W05":
        opportunity = {"basis": "W05_portfolio", "source_execution_id": str(entry["source_execution_id"] or "") or None,
                       "decision_sha256": entry["decision_sha256"], "priority": entry["priority"],
                       "trend_origin": entry["trend_origin"],
                       "portfolio_approval": _approval_facts(brain, tenant, brand,
                                                             str(entry["plan_approval_id"]) if entry["plan_approval_id"]
                                                             else None)}
    else:  # entered by a person: no W05 opportunity score exists, and none is invented
        opportunity = {"basis": "human_entry", "created_by": entry["created_by"], "priority": entry["priority"],
                       "score": None, "score_note": "not scored: manual calendar entry"}
    handoff = None
    for h in brain.handoffs.list(tenant, brand, status="ACCEPTED"):
        if str(h.get("subject_id")) == sp.entry_id:
            handoff = {"task_id": str(h["task_id"]), "status": h["status"],
                       "passport_sha256": h.get("passport_sha256"), "target_workflow_id": h.get("target_workflow_id")}
            break
    items = (
        _item("calendar_entry", {k: entry[k] for k in (
            "entry_id", "status", "channel_id", "platform", "topic", "angle", "category", "format", "financial",
            "priority", "planned_date", "slot_local", "timezone", "knowledge_item_ids", "source", "version")},
              "db:content_calendar_entries"),
        _item("opportunity", opportunity, "db:content_calendar_entries + db:approvals"),
        _item("context_passport", handoff, "db:context_handoffs (accepted W20 handoff)", ok=True)
        if handoff else ContextItem(key="context_passport", status=ContextStatus.AVAILABLE, value=None,
                                    source="none accepted: the work plan references the assembled context",
                                    trust=Trust.SYSTEM),
        _item("w06_directive", {"round": sp.redraft_round, "redraft_of": sp.redraft_of,
                                "exclude_item_ids": list(sp.exclude_item_ids)}, "request:standard_pipeline"),
    )
    with brain.db.scoped(tenant, brand) as conn:
        waiting = topic_choice.held_back(conn, tenant)
    if waiting:
        items = (*items, _item("notes_waiting", waiting, "db:client_intelligence_items (no answer whether AI may read them)"))
    knowledge = None
    if entry["knowledge_item_ids"]:
        knowledge = {"tags": entry["knowledge_tags"], "prefer_ids": entry["knowledge_item_ids"],
                     "limit": len(entry["knowledge_item_ids"])}
    return items, knowledge


# ---- step inputs (execute) --------------------------------------------------------------------------
def w06_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, obj: NormalizedObjective,
               prior: dict[str, dict[str, Any]], registry_sha256: str) -> dict[str, Any]:
    """Every value comes from the plan, the context or an earlier step. Raises KeyError for unknown keys."""
    from brain_nexus.agents.central_brain.skills_creative import profile_for

    by_role = {s.role_id: prior.get(s.step_id) for s in plan.steps}
    entry = _val(ctx, "calendar_entry", {})
    directive = _val(ctx, "w06_directive", {"round": 0, "redraft_of": None, "exclude_item_ids": []})
    excluded = set(directive.get("exclude_item_ids") or [])
    knowledge = [k for k in _val(ctx, "topic_knowledge", []) if k["item_id"] not in excluded]
    guidelines = _val(ctx, "brand_guidelines", [])
    history = _val(ctx, "content_history", [])
    limit = _val(ctx, "execution_constraints", {}).get("format_limit_chars", 1000)
    financial = bool(entry.get("financial")) or obj.intent.domain.startswith("finance.")
    regulated = plan.approval.level == "L4_qualified_human"
    topic = entry.get("topic") or obj.intent.topic
    brief, draft = by_role.get("A14") or {}, by_role.get("A15") or {}
    fc, concept = by_role.get("A16") or {}, by_role.get("A18") or {}
    adapted, wp = by_role.get("A28") or {}, by_role.get("A03") or {}
    author = next((s.role_id for s in plan.steps if s.workflow_step_index == 3), "A15")
    key = (step.role_id, step.capability_id)
    if obj.platform == "youtube":  # Batch 4 lane D: W08/W09 script -> W06 draft contract; creative profile gate
        from brain_nexus.agents.central_brain import w06_youtube as yt
        from brain_nexus.agents.central_brain.engine import StepFailure

        script = draft
        if draft:
            draft = yt.script_as_draft(draft, yt.SCRIPT_CAPABILITY.get(obj.format, "C021")).model_dump(mode="json")
        if key == ("A18", "C023"):
            try:
                yt.creative_profile_gate(obj.format)
            except yt.CreativeProfilePending as e:
                raise StepFailure(e.failure_class, step.step_id, str(e)) from e
        if key in (("A15", "C021"), ("A15", "C058"), ("A28", "C027")):
            title = next((i["title"] for i in brief.get("ideas", []) if i["idea_id"] == brief.get("selected_idea_id")),
                         topic)
            return yt.youtube_inputs(key, obj.format, draft.get("title") or title, topic, list(obj.keywords),
                                     financial, brief, knowledge, script, limit, plan.limits.max_optimization_rounds)
    if key == ("A03", "O03"):
        chan = ctx.get("channel")
        policy = ctx.get("brand_policy")
        return {"entry": entry, "opportunity": _val(ctx, "opportunity", {}),
                "passport": _val(ctx, "context_passport"),
                "policy": ({k: (policy.value or {}).get(k) for k in ("version", "policy_sha256")}
                           if policy is not None and policy.status is ContextStatus.AVAILABLE else None),
                "channel_in_scope": chan is not None and chan.status is ContextStatus.AVAILABLE,
                "knowledge_ids": [k["item_id"] for k in knowledge],
                "missing_context": [k for k in ctx.missing if k in ESSENTIAL_CONTEXT], "notes_waiting": _val(ctx, "notes_waiting", 0),
                "context_version": ctx.context_version, "registry_sha256": registry_sha256,
                "steps": [{"step_id": s.step_id, "index": s.workflow_step_index, "role_id": s.role_id,
                           "capability_id": s.capability_id, "disposition": s.disposition.value} for s in plan.steps],
                "redraft": directive}
    if key == ("A14", "C018"):
        return {"topic": topic, "keywords": list(obj.keywords), "financial": financial, "platform": obj.platform,
                "history_titles": [h["title"] for h in history if h.get("title")],
                "knowledge": [{"item_id": k["item_id"], "text": k["content"]} for k in knowledge],
                "guidelines": [g["content"] for g in guidelines], "max_ideas": 4}
    if key == ("A15", "C096"):
        title = next((i["title"] for i in brief.get("ideas", []) if i["idea_id"] == brief.get("selected_idea_id")),
                     topic)
        return {"title": title, "topic": topic, "key_points": brief.get("key_points", []),
                "tone": [g["content"] for g in guidelines if g["kind"] == "tone"], "platform": obj.platform}
    if key == ("A16", "C038"):
        body = draft.get("body", "")
        return {"payload": body, "payload_sha256": _sha(body), "sentences": draft.get("sentences", []),
                "knowledge": brief.get("key_points", []), "author_role": author, "reviewer_role": step.role_id,
                "financial": financial, "regulated": regulated, "workflow_id": "W06",
                # Batch 5 lane E: the generated script structure (YouTube W08/W09 script), for template sentences
                "structure": ({"parts": sum(1 for b in draft.get("beats") or [] if b.get("kind") == "point"),
                               "chapters": len(draft.get("chapters") or [])} if obj.platform == "youtube" else None)}
    if key == ("A18", "C023"):
        aud = ctx.get("audience")
        return {"title": draft.get("title") or topic, "topic": topic, "platform": obj.platform,
                "format": "static_post", "profile": profile_for(obj.platform, "static_post") or {},
                "brand_style": [g["content"] for g in guidelines],
                "point_ids": [k["item_id"] for k in brief.get("key_points", [])], "financial": financial,
                "audience_available": aud is not None and aud.value is not None}
    if key == ("A28", "C036"):
        return {"body": draft.get("body", ""), "sentences": draft.get("sentences", []), "platform": obj.platform,
                "format_limit_chars": limit, "financial": financial,
                "max_rounds": plan.limits.max_optimization_rounds}
    if key == ("A41", "O41"):
        policy = _val(ctx, "brand_policy", {})
        return {"payload": adapted.get("payload", ""), "payload_sha256": adapted.get("payload_sha256", ""),
                "sentences": adapted.get("sentences", []), "draft_sha256": _sha(draft.get("body", "")),
                "draft_sentences": draft.get("sentences", []), "fact_check": fc,
                "creative": {k: concept.get(k)
                             for k in ("checks", "brand_consistency", "concept_sha256", "profile_id")},
                "adapt_checks": adapted.get("checks", {}), "work_plan_sha256": wp.get("work_plan_sha256", ""),
                "financial": financial, "regulated": regulated, "format_limit_chars": limit,
                "platform": obj.platform, "policy_rules": list(policy.get("rules") or []),
                "policy_version": policy.get("version"),
                "source_refs": {k["item_id"]: k["source_ref"] for k in knowledge}, "author_role": author,
                "reviewer_role": step.role_id}
    raise KeyError(key)


# ---- run (one entry, at most one bounded redraft) ----------------------------------------------------
def _request(entry: dict[str, Any], params: StandardPipelineParams) -> ObjectiveRequest:
    return ObjectiveRequest(
        objective=(f"Topic: {entry['topic']}\n\nRun the standard content pipeline for {entry['platform']}: "
                   f"{entry['topic']}. Angle: {entry['angle'] or 'the basics'}. Category: {entry['category']}."),
        brand_id=entry["brand_id"], property_id=entry["property_id"], platform=entry["platform"],
        channel_id=entry["channel_id"], format=entry["format"], standard_pipeline=params,
        language=entry.get("language"), test_run=entry.get("test_run") or None)


def _step_output(view: dict[str, Any], role_id: str) -> dict[str, Any]:
    return next((s.get("output") or {} for s in view.get("steps") or [] if s.get("role_id") == role_id
                 and s.get("output")), {})


def run_for_entry(brain: CentralBrain, p: Principal, entry_id: str, idem: str, correlation_id: str) -> dict[str, Any]:
    """W06 for one approved calendar entry. Returns {"entry_id", "executions": [views...], "redraft"}."""
    t, b = p.scope.tenant_id, p.scope.brand_id
    entry = brain.calendar.get_entry(t, b, entry_id)
    if entry is None:
        raise CalendarError(404, "NOT_FOUND", "calendar entry not found")
    if entry["platform"] not in W06_PLATFORMS:
        raise CalendarError(409, "NO_EXECUTABLE_WORKFLOW", f"W06 does not run on {entry['platform']}")
    brand = entry["brand_id"]
    key = f"standard-pipeline:{entry_id}:{idem}"
    again = brain.interrupted(p, brand, entry, key)  # Mission 44: the caller of this very request died
    if entry["status"] not in DRAFTABLE and not again:
        raise CalendarError(409, "ILLEGAL_TRANSITION", f"entry is {entry['status']}; W06 needs an approved "
                                                       "opportunity (PLANNED) or a rejected draft (REJECTED)")
    if not again:
        brain.calendar.transition(t, brand, entry_id, "DRAFTING", actor=p.actor_id, reason="W06 pipeline requested",
                                  expected_version=entry["version"], correlation_id=correlation_id, request=key)
    views: list[dict[str, Any]] = []
    redraft: dict[str, Any] = {"rounds_used": 0, "max_rounds": MAX_REDRAFT_ROUNDS, "reason": None,
                               "excluded_item_ids": []}
    try:
        params = StandardPipelineParams(entry_id=entry_id)
        _, view = brain.submit(p, _request(entry, params), key, correlation_id)
        views.append(view)
        while view["status"] == "HELD" and redraft["rounds_used"] < MAX_REDRAFT_ROUNDS:
            fc = _step_output(view, "A16")
            if not fc:
                break
            ctx_ids = [i for it in ((view.get("context") or {}).get("items") or [])
                       if it["key"] == "topic_knowledge" for i in it.get("ref_ids") or []]
            known = ctx_ids or [k["item_id"] for k in _step_output(view, "A14").get("key_points", [])]
            known = [k for k in known if k not in set(params.exclude_item_ids)]
            exclude, reason = redraft_directive(fc, _step_output(view, "A15"), redraft["rounds_used"], known)
            redraft["reason"] = reason
            if exclude is None:
                break
            redraft["rounds_used"] += 1
            redraft["excluded_item_ids"] = list(exclude)
            params = StandardPipelineParams(entry_id=entry_id, redraft_round=redraft["rounds_used"],
                                            redraft_of=view["execution_id"], exclude_item_ids=exclude)
            _, view = brain.submit(p, _request(entry, params),
                                   f"{key}:redraft-{redraft['rounds_used']}", correlation_id)
            views.append(view)
    except Exception as e:  # noqa: BLE001 - recover the entry; the caller sees the error
        brain.calendar.transition(t, brand, entry_id, "PLANNED", actor="central-brain",
                                  reason="W06 pipeline failed to start", fields={"last_error": type(e).__name__},
                                  correlation_id=correlation_id)
        raise
    final = views[-1]
    fields = {"content_execution_id": uuid.UUID(final["execution_id"])}
    if entry["status"] == "AWAITING_APPROVAL":
        pass  # the interrupted request had come this far
    elif final["status"] == "AWAITING_APPROVAL" and final.get("approval_id"):
        brain.calendar.transition(t, brand, entry_id, "AWAITING_APPROVAL", actor="central-brain",
                                  reason="W06 candidate pending independent human approval",
                                  fields={**fields, "approval_id": uuid.UUID(final["approval_id"]), "last_error": None},
                                  correlation_id=correlation_id, request=key)
    else:
        msg = ((final.get("failure") or {}).get("message") or final["status"])[:300]
        brain.calendar.transition(t, brand, entry_id, "PLANNED", actor="central-brain",
                                  reason=f"W06 ended {final['status']}", fields={**fields, "last_error": msg},
                                  correlation_id=correlation_id)
    return {"entry_id": entry_id, "executions": views, "redraft": redraft}


# ---- summary (API / console) ------------------------------------------------------------------------
def pipeline_summary(view: dict[str, Any], approval_decision: str | None = None) -> dict[str, Any]:
    """What happened at each of the 10 W06 steps, from the stored execution only (nothing estimated)."""
    plan = view.get("plan") or {}
    ran = {s["step_id"]: s for s in view.get("steps") or []}
    fail = view.get("failure") or {}
    held_at = fail.get("step_id")
    stopped = False
    steps = []
    for s in plan.get("steps") or []:
        idx, sid = int(s["workflow_step_index"]), s["step_id"]
        r = ran.get(sid)
        if r is not None:
            status, note = r["status"], None
            if r["status"] in ("HELD", "FAILED"):
                stopped, note = True, "; ".join(r.get("warnings") or [])[:300] or None
        elif s["disposition"] == "EXECUTE" and sid == held_at and view["status"] == "HELD":  # Batch 4 lane D
            stopped, status, note = True, "HELD", (fail.get("message") or "")[:300] or None  # held before running
        elif s["disposition"] == "EXECUTE":
            status = "NOT_RUN"
            note = (f"descendant of the hold at {held_at}: blocked" if (stopped or held_at)
                    else f"execution is {view['status']}")
        else:
            status, note = s["disposition"], NOT_REACHED.get(idx)
        if idx == 8 and approval_decision == "GO":
            note = "human approved the exact hash: scheduling may now be prepared through W14 (never published)"
        steps.append({"step_id": sid, "index": idx, "role_id": s["role_id"], "capability_id": s.get("capability_id"),
                      "status": status, "gate": W06_GATES.get(idx, s.get("gate", "")), "note": note})
    out = {s.get("role_id"): s.get("output") or {} for s in view.get("steps") or []}
    wp, fc, comp = out.get("A03") or {}, out.get("A16") or {}, out.get("A41") or {}
    res = view.get("result") or {}
    sp = (view.get("objective") or {}).get("standard_pipeline") or {}
    returned = [c for c in fc.get("claims") or []
                if c.get("claim_id") in set(fc.get("critical_unsupported") or ()) | set(fc.get("unsupported") or ())]
    return {
        "execution_id": view["execution_id"], "status": view["status"],
        "spec_workflow_id": view.get("spec_workflow_id"),
        "entry_id": sp.get("entry_id"), "revision": int(sp.get("redraft_round") or 0) + 1,
        "redraft_of": sp.get("redraft_of"), "excluded_item_ids": list(sp.get("exclude_item_ids") or []),
        "approval_id": view.get("approval_id"), "approval_decision": approval_decision,
        "asset_sha256": res.get("payload_sha256"), "title": res.get("title"), "payload": res.get("payload"),
        "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
        "held_at_step": held_at, "steps": steps,
        "opportunity": wp.get("opportunity"), "passport": wp.get("passport"),
        "work_plan_checks": wp.get("checks"), "fact_check_decision": fc.get("decision"),
        "returned_claims": [{k: c.get(k) for k in ("claim_id", "statement", "kind", "status")} for c in returned],
        "compliance_decision": comp.get("decision"), "mandatory_reviews": list(comp.get("mandatory_reviews") or []),
        "findings": list(comp.get("findings") or []), "hash_chain": comp.get("hash_chain"),
        "approval_level": res.get("approval_level"), "approver_role": res.get("approver_role"),
        "performance_record": None, "learning_ticket": None,
        "created_at": view.get("created_at"), "published": False, "synthetic": True}


__all__ = ["pipeline_summary", "run_for_entry", "w06_context", "w06_inputs"]
