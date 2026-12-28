"""Integrated sandbox pipeline around the Central Brain (W05 -> calendar -> W12/W09 -> approval -> W14).

Brand context -> W05 opportunity scoring/ideation -> proposed calendar (human approves the portfolio)
-> per entry: W12 (WhatsApp) or W09 (YouTube) drafting grounded in the entry's knowledge -> creative QA
-> human approval of the exact hash -> W14 scheduling *preparation* (publishing stays blocked).

This module holds the W05/W14-specific parts of the facade: the deterministic context facts the
service reads (calendar, posting config, approvals), the step input builders, the finalizers and the
approval hooks. Every state change of the calendar goes through ``publishing.calendar.CalendarStore``.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.context import ContextScopeError
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    NormalizedObjective,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.planner import PlanningRefused
from brain_nexus.core import content_strategy
from brain_nexus.core.contracts import Decision, format_utc
from brain_nexus.publishing import active_times
from brain_nexus.publishing.calendar import APPROVAL_MAX_AGE_DAYS, CalendarError, local_to_utc

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain
    from brain_nexus.core.authz import Principal

ACTIVE_ENTRY = ("PROPOSED", "PLANNED", "DRAFTING", "AWAITING_APPROVAL", "APPROVED", "SCHEDULE_PREPARED")


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def _authorized_channels(brand_id: str) -> list[dict[str, Any]]:
    from brain_nexus.sandbox.service import channels_for_brand

    return [c for c in channels_for_brand(brand_id) if c["planning_scope"] and c["platform"] in ("whatsapp", "youtube")]


# ---- context facts (prepare) -----------------------------------------------------------------------
def extra_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest,
                  obj: NormalizedObjective) -> tuple[tuple[ContextItem, ...], dict[str, Any] | None]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    cal = brain.calendar
    if req.calendar_entry_id is not None:
        entry = cal.get_entry(tenant, brand, req.calendar_entry_id)
        if entry is None:
            raise ContextScopeError("NOT_FOUND", "calendar entry not found", 404)
        if entry["channel_id"] != req.channel_id or entry["platform"] != obj.platform:
            raise ContextScopeError("SCOPE_DENIED", "request channel does not match the calendar entry")
        item = _item("calendar_entry", {k: entry[k] for k in (
            "entry_id", "topic", "angle", "category", "format", "financial", "status", "knowledge_item_ids",
            "planned_date", "slot_local", "timezone")}, "db:content_calendar_entries")
        if not entry["knowledge_item_ids"]:  # manual entry: ordinary topic retrieval
            return (item,), None
        return (item,), {"tags": entry["knowledge_tags"], "prefer_ids": entry["knowledge_item_ids"],
                         "limit": len(entry["knowledge_item_ids"])}
    if req.portfolio is not None:
        pr = req.portfolio
        chans = [c for c in _authorized_channels(brand) if not pr.channel_ids or c["channel_id"] in pr.channel_ids]
        plans = active_times.into_plans(brain.db, tenant, brand, cal.config(tenant, brand, chans))
        active = cal.list_entries(tenant, brand, include_inactive=False)
        active = [e for e in active if e["status"] in ACTIVE_ENTRY]
        research, quarantined = [], []
        for r in pr.research_inputs:
            clean, notes = sanitize(r.text)
            if "instruction_like_text_treated_as_data" in notes:
                quarantined.append(r.input_id)
                continue
            research.append({**r.model_dump(mode="json"), "text": clean, "sanitization": notes})
        items = [
            _item("portfolio_request", {"start_date": pr.start_date, "horizon_days": pr.horizon_days},
                  "request:portfolio"),
            _item("channel_plans", plans, "db:channel_schedule_config (+ documented sandbox defaults; times of readers from db:counted_visits)"),
            _item("calendar_state", {
                "occupied": [f"{e['channel_id']}|{e['planned_date']}|{e['slot_local']}" for e in active],
                "topic_keys": sorted({e["topic_key"] for e in active}),
                "channel_topic_keys": sorted({f"{e['channel_id']}|{e['topic_key']}" for e in active})},
                "db:content_calendar_entries"),
            _item("research_inputs", research or None, "request:research_inputs (caller-supplied; unverified)",
                  Trust.UNTRUSTED, ok=bool(research)),
        ]
        if quarantined:
            items.append(ContextItem(key="research_quarantine", status=ContextStatus.NOT_AUTHORIZED,
                                     value={"dropped_input_ids": quarantined, "reason": "instruction-like text"},
                                     source="policy.retrieved_text_is_data", trust=Trust.SYSTEM))
        return tuple(items), {"tags": (), "prefer_ids": (), "limit": 30}
    if req.schedule is not None:
        entry = cal.get_entry(tenant, brand, req.schedule.entry_id)
        if entry is None:
            raise ContextScopeError("NOT_FOUND", "calendar entry not found", 404)
        if entry["channel_id"] != req.channel_id:
            raise ContextScopeError("SCOPE_DENIED", "request channel does not match the calendar entry")
        try:
            at, notes = local_to_utc(datetime.fromisoformat(entry["planned_date"]).date(), entry["slot_local"],
                                     entry["timezone"])
        except CalendarError as e:
            raise PlanningRefused(Decision.HOLD, e.code, e.message) from e
        cfg = next(c for c in cal.config(tenant, brand, [c for c in _authorized_channels(brand)
                                                          if c["channel_id"] == entry["channel_id"]]))
        approval = _approval_facts(brain, tenant, brand, entry.get("approval_id"))
        content_sha = None
        if entry.get("content_execution_id"):
            ex = brain.store.get(tenant, brand, entry["content_execution_id"])
            content_sha = ((ex or {}).get("result") or {}).get("payload_sha256")
        prepared = cal.intents(tenant, brand, channel_id=entry["channel_id"], prepared_only=True)
        keys = {e["entry_id"]: e["topic_key"] for e in cal.list_entries(tenant, brand, channel_id=entry["channel_id"])}
        items = (
            _item("calendar_entry", {k: entry[k] for k in (
                "entry_id", "status", "channel_id", "platform", "topic", "topic_key", "trend_origin", "planned_date",
                "slot_local", "timezone", "financial", "approval_id", "content_execution_id")},
                  "db:content_calendar_entries"),
            _item("schedule_slot", {"scheduled_at_utc": format_utc(at), "notes": list(notes),
                                    "now_utc": format_utc(datetime.now(timezone.utc)),
                                    "min_gap_minutes": cfg["min_gap_minutes"]}, "deterministic:zoneinfo"),
            _item("approval_record", approval, "db:approvals", ok=approval is not None),
            _item("content_hash", content_sha, "db:brain_executions.result", ok=content_sha is not None),
            _item("channel_schedule", {"prepared": [
                {"intent_id": i["intent_id"], "entry_id": i["entry_id"], "scheduled_at_utc": i["scheduled_at"],
                 "topic_key": keys.get(i["entry_id"], "")} for i in prepared]}, "db:schedule_intents"),
        )
        return items, None
    if req.policy_change is not None:
        from brain_nexus.agents.central_brain.policy_pipeline import change_context

        return change_context(brain, p, req), None
    if req.context_handoff is not None:
        from brain_nexus.agents.central_brain.handoff_pipeline import handoff_context

        return handoff_context(brain, p, req), None
    if req.manual_evidence is not None:
        from brain_nexus.agents.central_brain.evidence_pipeline import evidence_context

        return evidence_context(brain, p, req), None
    if req.prompt_optimization is not None:
        from brain_nexus.agents.central_brain.prompt_pipeline import prompt_context

        return prompt_context(brain, p, req), None

    if req.credential_lifecycle is not None:
        from brain_nexus.agents.central_brain.security_pipeline import security_context

        return security_context(brain, p, req), None

    if req.agent_factory is not None:
        from brain_nexus.agents.central_brain.factory_pipeline import factory_context

        return factory_context(brain, p, req), None

    if req.think_tank is not None:
        from brain_nexus.agents.central_brain.thinktank_pipeline import thinktank_context

        return thinktank_context(brain, p, req), None

    if req.onboarding is not None:
        from brain_nexus.agents.central_brain.onboarding_pipeline import onboarding_context

        return onboarding_context(brain, p, req), None
    if req.cockpit is not None:
        from brain_nexus.agents.central_brain.cockpit_pipeline import cockpit_context

        return cockpit_context(brain, p, req), None
    if req.failure_recovery is not None:
        from brain_nexus.agents.central_brain.recovery_pipeline import recovery_context

        return recovery_context(brain, p, req), None
    if req.usage_metering is not None:  # W29
        from brain_nexus.agents.central_brain.usage_pipeline import usage_context

        return usage_context(brain, p, req), None
    if req.credit_ledger is not None:  # W30
        from brain_nexus.agents.central_brain.credit_pipeline import credit_context

        return credit_context(brain, p, req), None
    if req.analytics is not None:  # W16/W17/W18
        from brain_nexus.agents.central_brain.analytics_pipeline import analytics_context

        return analytics_context(brain, p, req), None
    if req.research is not None:  # Batch 4 lane E: W02/W03
        from brain_nexus.agents.central_brain.research_pipeline import research_context

        return research_context(brain, p, req), None
    if req.guardian is not None:  # Batch 5 lane E: W27/W28
        from brain_nexus.agents.central_brain.guardian_pipeline import guardian_context

        return guardian_context(brain, p, req), None
    if req.b6f is not None:  # Batch 6 lane F: W13/W15/W31-W34
        from brain_nexus.agents.central_brain.b6f_pipeline import b6f_context

        return b6f_context(brain, p, req), None
    return (), None


def _approval_facts(brain: CentralBrain, tenant: str, brand: str, approval_id: str | None) -> dict[str, Any] | None:
    if not approval_id:
        return None
    from brain_nexus.core import ai_governance as AG
    from brain_nexus.core import approval_decision as AD

    with brain.db.scoped(tenant, brand) as conn:
        r = conn.execute(text(
            "SELECT approval_id, decision, asset_sha256, level, approver_human, approver_kind, approver_id, author_id,"
            " created_at, expires_at FROM approvals WHERE approval_id=:a"), {"a": uuid.UUID(approval_id)}
        ).mappings().first()
        # Mission 39 lane H: a GO is only usable for scheduling when the single publish-authorization decision
        # (core.approval_decision) still holds: independent-approval requirement (e.g. two distinct humans for
        # dual_independent), content version, takeover fence. Otherwise the preflight sees a non-GO decision.
        decision = r["decision"] if r is not None else None
        if decision == "GO":
            why = AD.publish_authorization(conn, AD.load(conn, r["approval_id"]), None)
            if why is not None:
                decision = f"HELD:{why}"
        # Mission 47: an open approval whose piece went on as routine. It stays PENDING; only the preparation may use it
        went = AG.went_on(conn, AD.load(conn, r["approval_id"]), regulated_slugs=brain.settings.regulated_properties) if decision == "PENDING" else None
    if r is None:
        return None
    now = datetime.now(timezone.utc)
    return {"approval_id": str(r["approval_id"]), "decision": decision, **({"routine": {"case_id": str(went["case_id"]), "allowed_by": went["allowed_by"],
                                                                                        "rehearsal": went["rehearsal"]}} if went else {}), "asset_sha256": r["asset_sha256"] or "",
            "level": r["level"], "approver_human": bool(r["approver_human"]), "approver_kind": r["approver_kind"],
            "approver_id": r["approver_id"], "author_id": r["author_id"],
            "age_days": round((now - r["created_at"]).total_seconds() / 86400, 3),
            "expired": bool(r["expires_at"] and r["expires_at"] <= now)}


# ---- step inputs (execute) --------------------------------------------------------------------------
def w05_inputs(plan: ExecutionPlan, key: tuple[str, str | None], ctx: ExecutionContext,
               by_role: dict[str, Any], brand_id: str) -> dict[str, Any]:
    req = _val(ctx, "portfolio_request", {})
    state = _val(ctx, "calendar_state", {"occupied": [], "topic_keys": [], "channel_topic_keys": []})
    plans = _val(ctx, "channel_plans", [])
    disc, port = by_role.get("A10") or {}, by_role.get("A12") or {}
    align, dec = by_role.get("A13") or {}, by_role.get("A04") or {}
    if key == ("A10", "C011"):
        return {"brand_id": brand_id, "start_date": req["start_date"],
                "knowledge": [{"item_id": k["item_id"], "title": k.get("title") or k["content"][:60],
                               "text": k["content"], "tags": k.get("tags", [])} for k in _val(ctx, "topic_knowledge", [])],
                "audience": [{"item_id": a["item_id"], "text": a["content"]} for a in _val(ctx, "audience", [])],
                "history": [{"title": h["title"], "review": h["review"]} for h in _val(ctx, "content_history", [])
                            if h.get("title")],
                "planned_topic_keys": state["topic_keys"],
                "research": [{k: r[k] for k in ("input_id", "kind", "text", "source_ref", "observed_on", "synthetic")}
                             for r in _val(ctx, "research_inputs", [])]}
    if key == ("A12", "C016"):
        return {"opportunities": disc.get("opportunities", []), "start_date": req["start_date"],
                "horizon_days": req["horizon_days"], "occupied": state["occupied"],
                "channels": [{"channel_id": c["channel_id"], "platform": c["platform"], "label": c.get("label") or "",
                              "timezone": c["timezone"], "posts_per_week": c["posts_per_week"], "slots": c["slots"]}
                             for c in plans]}
    if key == ("A13", "C017"):
        return {"brand_id": brand_id, "allocations": port.get("allocations", []),
                "guidelines": [g["content"] for g in _val(ctx, "brand_guidelines", [])]}
    if key == ("A04", "O04"):
        return {"allocations": port.get("allocations", []), "aligned": align.get("aligned", []),
                "excluded": disc.get("excluded", []),
                "regulated_property": plan.approval.level == "L4_qualified_human"}
    if key == ("A03", "O03"):
        return {"allocations": port.get("allocations", []), "aligned": align.get("aligned", []),
                "recommendations": dec.get("recommendations", []), "decision_sha256": dec.get("decision_sha256", ""),
                "occupied": state["occupied"], "planned_topic_keys": state["channel_topic_keys"]}
    raise KeyError(key)


def w14_inputs(plan: ExecutionPlan, key: tuple[str, str | None], ctx: ExecutionContext,
               by_role: dict[str, Any], tenant_id: str) -> dict[str, Any]:
    entry = _val(ctx, "calendar_entry", {})
    slot = _val(ctx, "schedule_slot", {})
    prop = _val(ctx, "property") or {}
    chan = ctx.get("channel")
    if key == ("A27", "O27"):
        return {"entry_id": entry["entry_id"], "entry_status": entry["status"], "channel_id": entry["channel_id"],
                "platform": entry["platform"], "topic_key": entry["topic_key"], "trend_origin": entry["trend_origin"],
                "planned_date": entry["planned_date"], "slot_local": entry["slot_local"],
                "timezone": entry["timezone"], "scheduled_at_utc": slot["scheduled_at_utc"],
                "time_notes": slot["notes"], "now_utc": slot["now_utc"], "min_gap_minutes": slot["min_gap_minutes"],
                "other_prepared": _val(ctx, "channel_schedule", {"prepared": []})["prepared"]}
    if key == ("A42", "C037"):
        return {"approval": _val(ctx, "approval_record"), "content_sha256": _val(ctx, "content_hash"),
                "regulated": bool(entry.get("financial")) or prop.get("risk_class") == "REGULATED",
                "channel_in_scope": chan is not None and chan.status is ContextStatus.AVAILABLE,
                "platform": entry["platform"], "live_enabled": bool((chan.value or {}).get("live_enabled")) if chan
                else False, "max_approval_age_days": APPROVAL_MAX_AGE_DAYS}
    if key == ("A29", "C040"):
        cal, pre = by_role.get("A27") or {}, by_role.get("A42") or {}
        appr = _val(ctx, "approval_record") or {}
        return {"tenant_id": tenant_id, "entry_id": entry["entry_id"], "channel_id": entry["channel_id"],
                "approval_id": appr.get("approval_id", ""), "asset_sha256": appr.get("asset_sha256", ""),
                "scheduled_at_utc": cal.get("scheduled_at_utc", ""), "timezone": entry["timezone"],
                "local_time": cal.get("local_time", ""), "verdict": pre.get("verdict", "BLOCK"),
                "validation_sha256": cal.get("validation_sha256", ""), "manual_only": bool(cal.get("manual_only"))}
    raise KeyError(key)


# ---- finalizers -------------------------------------------------------------------------------------
def finalize_w05(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Returns (status, fields, detail). Proposed entries + one approval for the whole portfolio."""
    from brain_nexus.agents.central_brain.contracts import ExecutionStatus

    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    assign, dec = role_out.get("A03") or {}, role_out.get("A04") or {}
    disc, port = role_out.get("A10") or {}, role_out.get("A12") or {}
    entries = assign.get("entries", [])
    with brain.db.scoped(tenant, brand) as conn:  # Mission 44: a subject the approved strategy avoids is never proposed
        plan_ = content_strategy.in_force(conn, tenant, brand)
    kept = [e for e in entries if not content_strategy.avoided(plan_, e["topic"])]
    left_out = [{"topic": e["topic"], "reason": "the approved content strategy avoids this subject"} for e in entries if e not in kept]
    if entries and not kept:
        return ExecutionStatus.HELD.value, {"failure": {"failure_class": "POLICY_HOLD", "code": "TOPIC_AVOIDED",
                                                        "message": "every proposed subject is one the approved content strategy avoids"}}, {}
    entries = kept
    if not entries or not dec.get("decision_sha256"):
        return ExecutionStatus.HELD.value, {"failure": {"failure_class": "OUTPUT_INVALID",
                                                        "message": "no portfolio entries to propose"}}, {}
    req = row["objective"].get("portfolio") or {}
    lines = [f"Content portfolio from {req.get('start_date')} ({req.get('horizon_days')} days): "
             f"{len(entries)} proposed item(s). Recommendation only; a human decides."]
    if plan_:
        lines.append(f"Follows the brand's content strategy, version {plan_['version']}.")
    said = {c["channel_id"]: c.get("times_text") for i in (row.get("context") or {}).get("items", []) if i["key"] == "channel_plans" for c in i["value"] or []}
    lines += [f"Times of {c}: {said[c]}" for c in sorted({e["channel_id"] for e in entries}) if said.get(c)]
    for e in sorted(entries, key=lambda x: (x["planned_date"], x["slot_local"], x["channel_id"])):
        lines.append(f"- {e['planned_date']} {e['slot_local']} {e['timezone']} | {e['channel_id']} | {e['format']} | "
                     f"P{e['priority']} | {e['topic']}: {e['angle']}")
    payload = "\n".join(lines)
    sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{sha}")
    level = "L4_qualified_human" if (dec.get("decision_level") == "L4" or plan.approval.level ==
                                     "L4_qualified_human") else "sandbox_review"
    try:
        ids = brain.calendar.insert_entries(
            tenant, brand, "agent:A03", [{**e, "property_id": row["property_id"]} for e in entries],
            status="PROPOSED", source="W05", correlation_id=row["correlation_id"],
            source_execution_id=uuid.UUID(eid), decision_sha256=dec["decision_sha256"], plan_approval_id=approval_id)
    except CalendarError as e:
        return ExecutionStatus.HELD.value, {"failure": {"failure_class": "POLICY_HOLD", "code": e.code,
                                                        "message": e.message}}, {}
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, 'agent:A04', :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Content portfolio {req.get('start_date')} ({len(entries)} items)"[:500], "h": sha,
             "r": "regulated" if level == "L4_qualified_human" else "standard", "l": level})
    result = {"kind": "portfolio", "title": f"Content portfolio from {req.get('start_date')}", "payload": payload,
              "payload_sha256": sha, "entry_ids": ids, "decision_sha256": dec["decision_sha256"],
              "decision_level": dec.get("decision_level"), "approval_level": level,
              "approver_role": "release_human" if level == "L4_qualified_human" else "sandbox_approver",
              "excluded": [*disc.get("excluded", []), *left_out], "strategy_ref": plan_["ref"] if plan_ else None, "unfilled": port.get("unfilled", []),
              "notes": disc.get("notes", []), "coverage": port.get("coverage", {}),
              # Mission 45 (TR01-02): every subject that was weighed, with what it says about itself
              "opportunities": [{k: o.get(k) for k in ("topic", "engine", "confidence", "decision", "gates", "score_profile", "synthetic")}
                                | {"score": (o.get("scores") or {}).get("total")} for o in disc.get("opportunities", [])],
              "observed": disc.get("observed", []), "score_weights": disc.get("weights", {}),
              "findings": [], "claims": [], "synthetic": True}
    return ExecutionStatus.AWAITING_APPROVAL.value, {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": sha}


def finalize_w14(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    from brain_nexus.agents.central_brain.contracts import ExecutionStatus

    cal, pre, intent = role_out.get("A27") or {}, role_out.get("A42") or {}, role_out.get("A29") or {}
    ctx = ExecutionContext.model_validate(row["context"])
    entry, appr = _val(ctx, "calendar_entry", {}), _val(ctx, "approval_record") or {}
    slot = _val(ctx, "schedule_slot", {})
    if pre.get("verdict") != "PREPARE_ONLY" or intent.get("publish_state") != "NOT_PUBLISHED":
        return ExecutionStatus.HELD.value, {"failure": {"failure_class": "OUTPUT_INVALID",
                                                        "message": "preflight or intent invalid"}}, {}
    try:
        saved, created = brain.calendar.prepare_intent(
            row["tenant_id"], row["brand_id"], "agent:A29",
            {"entry_id": entry["entry_id"], "channel_id": entry["channel_id"], "approval_id": appr["approval_id"],
             "asset_sha256": appr["asset_sha256"], "scheduled_at_utc": intent["scheduled_at_utc"],
             "timezone": intent["timezone"], "local_time": intent["local_time"],
             "idempotency_key": intent["idempotency_key"], "manual_only": intent["manual_only"],
             "retry_plan": intent["retry_plan"], "execution_id": row["execution_id"],
             "preflight": {"verdict": pre["verdict"], "checks": pre["checks"],
                           "approval_attestation": pre.get("approval_attestation"),
                           "receipt": pre.get("policy_receipt")}},
            min_gap_minutes=int(slot.get("min_gap_minutes", 60)), correlation_id=row["correlation_id"])
    except CalendarError as e:
        return ExecutionStatus.HELD.value, {"failure": {"failure_class": "POLICY_HOLD", "code": e.code,
                                                        "message": e.message}}, {}
    result = {"kind": "schedule", "title": f"Schedule prepared: {entry.get('topic')}",
              "intent_id": saved["intent_id"], "scheduled_at_utc": saved["scheduled_at"],
              "local_time": saved["local_time"], "timezone": saved["timezone"], "state": saved["state"],
              "publish_state": saved["publish_state"], "published": False, "submitted": False,
              "manual_only": saved["manual_only"], "verdict": pre["verdict"],
              "approval_attestation": pre.get("approval_attestation"), "retry_plan": saved["retry_plan"],
              "calendar_checks": cal.get("checks"), "preflight_checks": pre.get("checks"),
              "idempotent_replay": not created, "payload_sha256": appr.get("asset_sha256"),
              "notes": list(cal.get("notes", [])) + ["prepared only: nothing was submitted or published"],
              "synthetic": True}
    return ExecutionStatus.PREPARED.value, {"result": result}, {"intent_id": saved["intent_id"]}


# ---- approval hooks ---------------------------------------------------------------------------------
def on_portfolio_decision(brain: CentralBrain, actor: str, row: dict[str, Any], approval_id: str,
                          decision: str) -> list[str]:
    changed = []
    for e in brain.calendar.by_link(row["tenant_id"], row["brand_id"], "plan_approval_id", approval_id):
        if e["status"] == "PROPOSED":
            brain.calendar.transition(row["tenant_id"], row["brand_id"], e["entry_id"],
                                      "PLANNED" if decision == "GO" else "DISCARDED", actor=actor,
                                      reason=f"portfolio approval {decision}", correlation_id=row["correlation_id"])
            changed.append(e["entry_id"])
    return changed


def on_content_decision(brain: CentralBrain, actor: str, row: dict[str, Any], approval_id: str,
                        decision: str) -> list[str]:
    changed = []
    for e in brain.calendar.by_link(row["tenant_id"], row["brand_id"], "approval_id", approval_id):
        if e["status"] == "AWAITING_APPROVAL":
            brain.calendar.transition(row["tenant_id"], row["brand_id"], e["entry_id"],
                                      "APPROVED" if decision == "GO" else "REJECTED", actor=actor,
                                      reason=f"content approval {decision}", correlation_id=row["correlation_id"])
            changed.append(e["entry_id"])
        elif decision == "REJECTED" and e["status"] in ("APPROVED", "SCHEDULE_PREPARED"):  # Mission 47: it had gone on as routine; the person ends that
            cal, t, b = brain.calendar, row["tenant_id"], row["brand_id"]
            for i in cal.intents(t, b, entry_id=e["entry_id"]):
                if i["state"] == "PREPARED":
                    cal.cancel_intent(t, b, i["intent_id"], actor=actor, reason="a person refused the piece", correlation_id=row["correlation_id"])
            cal.transition(t, b, e["entry_id"], "REJECTED", actor=actor, reason="content approval REJECTED", correlation_id=row["correlation_id"])
            changed.append(e["entry_id"])
    return changed


def on_routine(brain: CentralBrain, tenant: str, brand: str, approval_id: str, *, allowed_by: str, correlation_id: str) -> list[str]:
    """Mission 47: a checked routine piece goes on. The calendar says how: no person approved it."""
    changed = []
    for e in brain.calendar.by_link(tenant, brand, "approval_id", approval_id):
        if e["status"] == "AWAITING_APPROVAL":
            brain.calendar.transition(tenant, brand, e["entry_id"], "APPROVED", actor="system:routine-operation", correlation_id=correlation_id,
                                      reason=f"checked by AI agents; routine operation switched on by {allowed_by}. No person approved this piece")
            changed.append(e["entry_id"])
    return changed


__all__ = ["extra_context", "w05_inputs", "w14_inputs", "finalize_w05", "finalize_w14", "on_portfolio_decision",
           "on_content_decision", "on_routine"]
