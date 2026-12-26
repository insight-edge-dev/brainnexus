"""/sandbox/v1/calendar: content calendar, W05 planning, drafting, W14 scheduling preparation (PROTOTYPE).

Every POST needs an ``Idempotency-Key`` (same key + same body replays the stored response; a different
body is 409). Writes need the ``publisher`` or ``brand_editor`` role; approvals stay in /approvals with
the ``sandbox_approver`` role. Nothing here publishes: a schedule is only ever *prepared*.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter
from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.context import ContextScopeError
from brain_nexus.agents.central_brain.contracts import PortfolioParams, ResearchInput
from brain_nexus.agents.central_brain.intent import FINANCE_TERMS, PROMOTION_PATTERNS, SIGNAL_PATTERNS
from brain_nexus.agents.central_brain.store import IdempotencyConflict
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.authz import Principal
from brain_nexus.media import media_status
from brain_nexus.publishing import progress
from brain_nexus.publishing.calendar import CalendarError, check_timezone, local_to_utc, parse_date, topic_key
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService, channels_for_brand

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
WORKFLOW_FOR = {"whatsapp": "W12", "youtube": "W09"}
FORMAT_FOR = {"whatsapp": "text_post", "youtube": "short_video"}
FORMATS_ALLOWED = {"whatsapp": ("text_post", "static_post", "carousel"),
                   "youtube": ("short_video", "long_video", "static_post", "carousel")}
# static/carousel -> W10 specs; long_video -> W08 long-form specs; otherwise the channel's workflow
FORMAT_WORKFLOW = {"static_post": "W10", "carousel": "W10", "long_video": "W08"}


def _hash(op: str, request: Request, body: Any) -> str:
    raw = body.model_dump(mode="json") if body is not None else None
    return hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": raw}, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def summarize(view: dict[str, Any]) -> dict[str, Any]:
    """Outcome of a Central Brain run for the calendar UI; never claims publication."""
    res, fail = view.get("result") or {}, view.get("failure") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
            "entry_ids": list(res.get("entry_ids", [])), "excluded_count": len(res.get("excluded", [])),
            "unfilled_count": len(res.get("unfilled", [])), "notes": [str(n) for n in res.get("notes", [])][:20],
            "intent_id": res.get("intent_id"),
            "publish_state": "NOT_PUBLISHED" if res.get("kind") == "schedule" else None,
            "published": False, "synthetic": True}


def build_calendar_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/calendar")

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

    def call(fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except CalendarError as e:
            raise SandboxError(e.status, e.code, e.message) from e
        except ContextScopeError as e:
            raise SandboxError(e.status, e.code, e.message) from e
        except IdempotencyConflict as e:
            raise SandboxError(409, "IDEMPOTENCY_CONFLICT", str(e)) from e

    def writer(p: Principal) -> None:
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "calendar changes need the publisher or brand_editor role")

    def brand_of(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return b

    def channel(brand: str, channel_id: str) -> dict[str, Any]:
        c = next((c for c in channels_for_brand(brand) if c["channel_id"] == channel_id), None)
        if c is None or not c["planning_scope"] or c["platform"] not in WORKFLOW_FOR:
            raise SandboxError(403, "PLATFORM_DISABLED", "channel is not in the authorized planning scope "
                                                         "(7 WhatsApp + 3 YouTube)")
        return c

    def entry_out(e: dict[str, Any]) -> dict[str, Any]:
        try:
            utc = format_utc(local_to_utc(parse_date(e["planned_date"]), e["slot_local"], e["timezone"])[0])
        except CalendarError:
            utc = None
        keep = set(m.CalendarEntryOut.model_fields) - {"scheduled_at_utc", "workflow_id", "media_status", "publication_progress", "synthetic"}
        wf = FORMAT_WORKFLOW.get(e.get("format") or "", WORKFLOW_FOR[e["platform"]])
        return {**{k: e.get(k) for k in keep}, "scheduled_at_utc": utc, "workflow_id": wf, "synthetic": True}

    def with_media(p: Principal, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What the files made for each entry are, and whether they may be published."""
        found: dict[str, dict[str, Any]] = {}
        posts: dict[str, dict[str, str]] = {}
        for b in sorted({e["brand_id"] for e in rows}):
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                found.update(media_status.of_entries(conn, p.scope.tenant_id, b,
                                                     [e["entry_id"] for e in rows if e["brand_id"] == b]))
                posts.update(progress.of_entries(conn, p.scope.tenant_id, b,
                                                 [e["entry_id"] for e in rows if e["brand_id"] == b]))
        return [{**entry_out(e), "media_status": found.get(str(e["entry_id"])), "publication_progress": posts.get(str(e["entry_id"]))}
                for e in rows]

    def intent_out(i: dict[str, Any]) -> dict[str, Any]:
        keep = set(m.ScheduleIntentOut.model_fields) - {"scheduled_at_utc", "synthetic"}
        return {**{k: i.get(k) for k in keep}, "scheduled_at_utc": i["scheduled_at"], "synthetic": True}

    def idem_post(p: Principal, request: Request, op: str, body: Any, status: int, fn) -> JSONResponse:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        h = _hash(op, request, body)
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            result = fn(key)
            svc._save_idem(p, op, key, h, status, result)
            return JSONResponse(status_code=status, content=result)

    brain = svc.brain

    # ---- reads ------------------------------------------------------------------------------------
    @r.get("/entries", response_model=m.CalendarEntryList)
    def entries(start: str | None = None, end: str | None = None, channel_id: str | None = None,
                brand_id: str | None = None, include_inactive: bool = True,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = call(brain.calendar.list_entries, p.scope.tenant_id, b,
                    start=parse_date(start) if start else None, end=parse_date(end) if end else None,
                    channel_id=channel_id, include_inactive=include_inactive)
        return {"items": with_media(p, rows), "next_cursor": None,
                "counts": dict(Counter(e["status"].lower() for e in rows)), "synthetic": True}

    @r.get("/entries/{entry_id}", response_model=m.CalendarEntryDetail)
    def entry(entry_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        e = brain.calendar.get_entry(p.scope.tenant_id, p.scope.brand_id, entry_id)
        if e is None:
            raise SandboxError(404, "NOT_FOUND", "calendar entry not found")
        return {"entry": with_media(p, [e])[0], "synthetic": True,
                "events": brain.calendar.events(p.scope.tenant_id, e["brand_id"], entry_id),
                "schedules": [intent_out(i) for i in brain.calendar.intents(p.scope.tenant_id, e["brand_id"],
                                                                            entry_id=entry_id)]}

    @r.get("/schedules", response_model=m.ScheduleIntentList)
    def schedules(brand_id: str | None = None, channel_id: str | None = None,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        return {"items": [intent_out(i) for i in brain.calendar.intents(p.scope.tenant_id, b, channel_id=channel_id)],
                "next_cursor": None, "synthetic": True}

    @r.get("/config", response_model=m.ChannelConfigList)
    def config(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        chans = [c for c in channels_for_brand(b) if c["planning_scope"] and c["platform"] in WORKFLOW_FOR]
        return {"items": brain.calendar.config(p.scope.tenant_id, b, chans), "synthetic": True}

    # ---- writes -----------------------------------------------------------------------------------
    @r.put("/config/{channel_id}", response_model=m.ChannelConfigItem)
    def set_config(channel_id: str, body: m.ChannelConfigUpdate, request: Request, brand_id: str | None = None,
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        writer(p)
        b = brand_of(p, brand_id)
        c = channel(b, channel_id)
        call(brain.calendar.set_config, p.scope.tenant_id, b, p.actor_id, c, tz=body.timezone,
             posts_per_week=body.posts_per_week, slots=body.slots, min_gap_minutes=body.min_gap_minutes,
             correlation_id=corr(request))
        return next(x for x in brain.calendar.config(p.scope.tenant_id, b, [c]))

    @r.post("/plan", status_code=202, response_model=m.CalendarExecutionSummary)
    def plan(body: m.CalendarPlanCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        b = brand_of(p, body.brand_id)
        call(parse_date, body.start_date)
        for cid in body.channel_ids:
            channel(b, cid)
        params = PortfolioParams(start_date=body.start_date, horizon_days=body.horizon_days,
                                 channel_ids=tuple(body.channel_ids),
                                 research_inputs=tuple(ResearchInput(**x.model_dump()) for x in body.research_inputs))

        def run(key: str) -> dict[str, Any]:
            _, view = call(svc._brain_call, brain.plan_portfolio, p, b, body.property_id, params, key,
                                 corr(request))
            return summarize(view)

        return idem_post(p, request, "calendar_plan", body, 202, run)

    @r.post("/entries", status_code=201, response_model=m.CalendarEntryOut)
    def create_entry(body: m.CalendarEntryCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        b = brand_of(p, body.brand_id)
        c = channel(b, body.channel_id)
        low = body.topic.lower()
        if any(re.search(pat, low) for pat in SIGNAL_PATTERNS + PROMOTION_PATTERNS) or \
                wording.prohibited_hi(body.topic):
            raise SandboxError(422, "POLICY_BLOCKED", "topic is a signal, promise or regulated promotion")
        fmt = body.format or FORMAT_FOR[c["platform"]]
        if fmt not in FORMATS_ALLOWED[c["platform"]]:
            raise SandboxError(422, "FORMAT_UNSUPPORTED", f"format {fmt} is not available for {c['platform']}")
        tz = body.timezone or next(x for x in brain.calendar.config(p.scope.tenant_id, b, [c]))["timezone"]
        call(check_timezone, tz)
        call(local_to_utc, parse_date(body.planned_date), body.slot_local, tz)

        def run(key: str) -> dict[str, Any]:
            words = set(re.findall(r"[a-z]+", low))
            # Mission 44: named after the request, so the repetition of a request whose worker stopped finds its own entry
            eid = uuid.uuid5(uuid.NAMESPACE_URL, "\n".join(("bn-calendar-entry", p.scope.tenant_id, b, p.actor_id, key,
                                                             body.model_dump_json())))
            ids = call(brain.calendar.insert_entries, p.scope.tenant_id, b, p.actor_id, [{
                "entry_id": str(eid), "channel_id": c["channel_id"], "platform": c["platform"], "planned_date": body.planned_date,
                "slot_local": body.slot_local, "timezone": tz, "topic": body.topic, "topic_key": topic_key(body.topic),
                "angle": body.angle, "category": body.category, "format": fmt,
                "priority": body.priority, "financial": bool(words & set(FINANCE_TERMS)) or wording.financial_hi(body.topic),
                "language": body.language, "test_run": body.test_run,
                "property_id": body.property_id}], status="PLANNED", source="manual", correlation_id=corr(request))
            return entry_out(brain.calendar.get_entry(p.scope.tenant_id, b, ids[0]))

        return idem_post(p, request, "calendar_entry_create", body, 201, run)

    @r.post("/entries/{entry_id}/generate", status_code=202, response_model=m.CalendarActionResult)
    def generate(entry_id: str, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)

        def run(key: str) -> dict[str, Any]:
            view = call(svc._brain_call, brain.generate_for_entry, p, entry_id, key, corr(request))
            e = brain.calendar.get_entry(p.scope.tenant_id, p.scope.brand_id, entry_id)
            return {"entry": entry_out(e), "execution": summarize(view),
                    "synthetic": True}

        return idem_post(p, request, f"calendar_generate:{entry_id}", None, 202, run)

    @r.post("/entries/{entry_id}/schedule", status_code=202, response_model=m.CalendarActionResult)
    def schedule(entry_id: str, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)

        def run(key: str) -> dict[str, Any]:
            _, view = call(svc._brain_call, brain.schedule_entry, p, entry_id, key, corr(request))
            e = brain.calendar.get_entry(p.scope.tenant_id, p.scope.brand_id, entry_id)
            return {"entry": entry_out(e), "execution": summarize(view),
                    "synthetic": True}

        return idem_post(p, request, f"calendar_schedule:{entry_id}", None, 202, run)

    @r.post("/entries/{entry_id}/reschedule", response_model=m.CalendarEntryOut)
    def reschedule(entry_id: str, body: m.CalendarReschedule, request: Request,
                   authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        e = brain.calendar.get_entry(p.scope.tenant_id, p.scope.brand_id, entry_id)
        if e is None:
            raise SandboxError(404, "NOT_FOUND", "calendar entry not found")

        def run(key: str) -> dict[str, Any]:
            return entry_out(call(brain.calendar.reschedule, p.scope.tenant_id, e["brand_id"], entry_id,
                                  actor=p.actor_id, planned_date=body.planned_date, slot_local=body.slot_local,
                                  tz=body.timezone, expected_version=body.expected_version,
                                  correlation_id=corr(request)))

        return idem_post(p, request, f"calendar_reschedule:{entry_id}", body, 200, run)

    @r.post("/entries/{entry_id}/cancel", response_model=m.CalendarEntryOut)
    def cancel(entry_id: str, body: m.CalendarCancel, request: Request,
               authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        e = brain.calendar.get_entry(p.scope.tenant_id, p.scope.brand_id, entry_id)
        if e is None:
            raise SandboxError(404, "NOT_FOUND", "calendar entry not found")

        def run(key: str) -> dict[str, Any]:
            return entry_out(call(brain.calendar.cancel_entry, p.scope.tenant_id, e["brand_id"], entry_id,
                                  actor=p.actor_id, reason=body.reason, correlation_id=corr(request)))

        return idem_post(p, request, f"calendar_cancel:{entry_id}", body, 200, run)

    @r.post("/schedules/{intent_id}/cancel", response_model=m.ScheduleIntentOut)
    def cancel_schedule(intent_id: str, body: m.CalendarCancel, request: Request,
                        authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)

        def run(key: str) -> dict[str, Any]:
            return intent_out(call(brain.calendar.cancel_intent, p.scope.tenant_id, p.scope.brand_id, intent_id,
                                   actor=p.actor_id, reason=body.reason, correlation_id=corr(request)))

        return idem_post(p, request, f"calendar_schedule_cancel:{intent_id}", body, 200, run)

    return r


__all__ = ["build_calendar_router"]
