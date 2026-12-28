"""W19 Decision cockpit and scoped reporting: source collection, context, step inputs, finalizer, approval hook
and the read-only snapshot the console shows.

Collection (``collect``) reads real rows for exactly one brand in the caller's tenant, each source in its own
RLS-scoped transaction with an explicit ``brand_id`` predicate (``brain_executions`` and ``approvals`` have a
tenant-level RLS policy, so the brand predicate is what keeps other brands out): executions, approvals,
policy impacts (holds), active calendar entries, W04 manual evidence gaps, execution events and the audit
chain's last entry for the brand. A source that cannot be read is reported unreadable (its measures MISSING),
never as zero. Timestamps are RFC 3339 UTC with milliseconds.

Snapshot (``snapshot``): the GET view. Founder and team audiences get the internal cockpit computed by the same
pure functions the W19 steps use; a client gets only the latest reporting view a human approved (GO), else
nothing. Nothing here approves, releases, retries or publishes.

W19 run: the same collection becomes context; the five steps produce scope -> measures -> cards -> stream ->
reporting view; finalize checks the hash chain and writes one PENDING approval of the client reporting view
(author = the requester, so they cannot approve it). Only after a human GO does a client see it.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    PlanStep,
    Trust,
)
from brain_nexus.agents.central_brain.skills_cockpit import (
    W19_GATES,
    activity_view,
    decision_card_view,
    measure_view,
    query_scope_view,
    reporting_view,
)
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.infra.db import Database

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

ROW_LIMIT = 500
HOLD_ACTIONS = ("HELD", "REVOKED", "CANCELLED", "RETRACTED", "FLAGGED")


def _ts(v: Any) -> str | None:
    return format_utc(v) if v is not None else None


def _max_ts(values: list[str | None]) -> str | None:
    vals = [v for v in values if v]
    return max(vals) if vals else None


# ---- collection -------------------------------------------------------------------------------------
def collect(db: Database, tenant_id: str, brand_id: str, window_days: int,
            now: datetime | None = None) -> dict[str, Any]:
    now = now or utc_now_ms()
    since = now - timedelta(days=window_days)
    p = {"t": tenant_id, "b": brand_id, "since": since, "n": ROW_LIMIT}
    out: dict[str, Any] = {"executions": [], "approvals": [], "holds": [], "calendar": [], "gaps": [], "events": [],
                           "sources": {}}

    def read(name: str, fn) -> None:
        try:
            with db.scoped(tenant_id, brand_id) as conn:
                rows, last = fn(conn)
            out["sources"][name] = {"source": SOURCE_NAMES[name], "readable": True, "rows": len(rows),
                                    "last_seen_at": last, "error": None}
            return rows
        except Exception as e:  # noqa: BLE001 - an unreadable source is reported, never shown as zero
            out["sources"][name] = {"source": SOURCE_NAMES[name], "readable": False, "rows": 0,
                                    "last_seen_at": None, "error": type(e).__name__}
            return None

    def executions(conn):
        from brain_nexus.workflows.execution_graph import PERSON_ENDED_SQL, WAITS_FOR_A_PERSON_SQL

        rows = conn.execute(text(
            "SELECT execution_id, brand_id, spec_workflow_id, failure, approval_id, synthetic, updated_at,"
            # Mission 45: a piece a person stopped or edited is not held; nobody has to decide about it
            f" CASE WHEN status='HELD' AND {PERSON_ENDED_SQL} THEN 'CANCELLED'"
            f" WHEN {WAITS_FOR_A_PERSON_SQL} THEN 'AWAITING_APPROVAL' ELSE status END AS status,"
            " CASE WHEN spec_workflow_id='W04' THEN result END AS w04_result FROM brain_executions e"
            " WHERE tenant_id=:t AND brand_id=:b AND updated_at >= :since ORDER BY updated_at DESC LIMIT :n"),
            p).mappings().all()
        recs, gaps = [], []
        for r in rows:
            f = r["failure"] or {}
            recs.append({"execution_id": str(r["execution_id"]), "brand_id": r["brand_id"],
                         "workflow_id": r["spec_workflow_id"], "status": r["status"],
                         "failure_class": f.get("failure_class"), "failure_code": f.get("code"),
                         "failure_message": str(f.get("message") or "")[:300],
                         "approval_id": str(r["approval_id"]) if r["approval_id"] else None,
                         "updated_at": _ts(r["updated_at"]), "synthetic": bool(r["synthetic"])})
            res = r["w04_result"] or {}
            for e in res.get("entries") or []:
                if e.get("status") != "COVERED_MANUAL":
                    w = res.get("window") or ["", ""]
                    gaps.append({"execution_id": str(r["execution_id"]), "brand_id": r["brand_id"],
                                 "channel_id": res.get("channel_id") or "", "platform": res.get("platform") or "",
                                 "metric": str(e.get("metric")), "status": str(e.get("status")),
                                 "window": f"{w[0]}..{w[1]}",
                                 "approval_id": str(r["approval_id"]) if r["approval_id"] else None,
                                 "updated_at": _ts(r["updated_at"])})
        out["gaps"] = gaps
        out["sources"]["manual_evidence"] = {"source": SOURCE_NAMES["manual_evidence"], "readable": True,
                                             "rows": len(gaps), "error": None,
                                             "last_seen_at": _max_ts([x["updated_at"] for x in recs
                                                                      if x["workflow_id"] == "W04"])}
        return recs, _max_ts([x["updated_at"] for x in recs])

    def approvals(conn):
        rows = conn.execute(text(
            "SELECT approval_id, brand_id, subject_ref, decision, level, risk_class, synthetic, created_at"
            " FROM approvals WHERE tenant_id=:t AND brand_id=:b AND (decision='PENDING' OR created_at >= :since)"
            " ORDER BY created_at, approval_id LIMIT :n"), p).mappings().all()
        recs = [{"approval_id": str(r["approval_id"]), "brand_id": r["brand_id"], "subject": r["subject_ref"] or "",
                 "decision": r["decision"], "level": r["level"], "risk_class": r["risk_class"],
                 "created_at": _ts(r["created_at"]), "synthetic": bool(r["synthetic"])} for r in rows]
        return recs, _max_ts([x["created_at"] for x in recs])

    def holds(conn):
        rows = conn.execute(text(
            "SELECT i.impact_id, i.brand_id, i.policy_id, v.version, i.subject_kind, i.subject_id, i.action,"
            " i.reasons, i.created_at FROM policy_impacts i JOIN policy_versions v ON v.policy_id = i.policy_id"
            " WHERE i.tenant_id=:t AND i.brand_id=:b AND v.brand_id=:b AND i.created_at >= :since"
            " AND i.action = ANY(:acts) ORDER BY i.created_at, i.impact_id LIMIT :n"),
            {**p, "acts": list(HOLD_ACTIONS)}).mappings().all()
        recs = [{"impact_id": str(r["impact_id"]), "brand_id": r["brand_id"], "policy_id": str(r["policy_id"]),
                 "policy_version": int(r["version"]), "subject_kind": r["subject_kind"],
                 "subject_id": str(r["subject_id"]), "action": r["action"],
                 "reasons": [str(x)[:200] if not isinstance(x, dict) else str(x.get("detail") or x.get("rule") or x)
                             [:200] for x in (r["reasons"] or [])][:5],
                 "created_at": _ts(r["created_at"])} for r in rows]
        return recs, _max_ts([x["created_at"] for x in recs])

    def calendar(conn):
        rows = conn.execute(text(
            "SELECT entry_id, brand_id, channel_id, platform, planned_date, topic, priority, status, approval_id,"
            " last_error, version, synthetic, updated_at FROM content_calendar_entries"
            " WHERE tenant_id=:t AND brand_id=:b AND NOT test_run AND status NOT IN ('CANCELLED','DISCARDED')"
            " ORDER BY planned_date, entry_id LIMIT :n"), p).mappings().all()
        recs = [{"entry_id": str(r["entry_id"]), "brand_id": r["brand_id"], "channel_id": r["channel_id"],
                 "platform": r["platform"], "planned_date": r["planned_date"].isoformat(), "topic": r["topic"],
                 "priority": int(r["priority"]), "status": r["status"],
                 "approval_id": str(r["approval_id"]) if r["approval_id"] else None,
                 "last_error": (r["last_error"] or None) and str(r["last_error"])[:200], "version": int(r["version"]),
                 "updated_at": _ts(r["updated_at"]), "synthetic": bool(r["synthetic"])} for r in rows]
        return recs, _max_ts([x["updated_at"] for x in recs])

    def events(conn):
        rows = conn.execute(text(
            "SELECT e.execution_id, x.brand_id, x.spec_workflow_id, e.seq, e.kind, e.to_status, e.step_id,"
            " e.role_id, e.capability_id, e.created_at FROM brain_execution_events e"
            " JOIN brain_executions x ON x.execution_id = e.execution_id"
            " WHERE x.tenant_id=:t AND x.brand_id=:b AND e.created_at >= :since AND e.kind <> 'step_started'"
            " ORDER BY e.created_at DESC, e.event_id DESC LIMIT 50"), p).mappings().all()
        last = conn.execute(text(
            "SELECT max(e.created_at) FROM brain_execution_events e JOIN brain_executions x"
            " ON x.execution_id = e.execution_id WHERE x.tenant_id=:t AND x.brand_id=:b"), p).scalar()
        recs = [{"execution_id": str(r["execution_id"]), "brand_id": r["brand_id"],
                 "workflow_id": r["spec_workflow_id"], "seq": int(r["seq"]), "kind": r["kind"],
                 "to_status": r["to_status"], "step_id": r["step_id"], "role_id": r["role_id"],
                 "capability_id": r["capability_id"], "created_at": _ts(r["created_at"])} for r in rows]
        return recs, _ts(last)

    def audit(conn):
        last = conn.execute(text(
            "SELECT max(created_at) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'brand_id' = :b"),
            p).scalar()
        return [], _ts(last)

    for name, fn in (("executions", executions), ("approvals", approvals), ("policy_holds", holds),
                     ("calendar", calendar), ("events", events), ("audit", audit)):
        rows = read(name, fn)
        if rows is not None and name != "audit":
            out[{"policy_holds": "holds"}.get(name, name)] = rows
    if not out["sources"]["executions"]["readable"]:
        out["sources"]["manual_evidence"] = {"source": SOURCE_NAMES["manual_evidence"], "readable": False,
                                             "rows": 0, "last_seen_at": None, "error": "executions unreadable"}
    out["as_of"] = format_utc(now)
    out["today"] = now.date().isoformat()
    out["window_days"] = window_days
    return out


SOURCE_NAMES = {"executions": "db:brain_executions", "approvals": "db:approvals",
                "policy_holds": "db:policy_impacts+policy_versions", "calendar": "db:content_calendar_entries",
                "manual_evidence": "db:brain_executions (W04 results)", "events": "db:brain_execution_events",
                "audit": "db:audit_log"}


def observed_brands(c: dict[str, Any]) -> list[str]:
    return sorted({r["brand_id"] for k in ("executions", "approvals", "holds", "calendar", "gaps", "events")
                   for r in c.get(k) or [] if r.get("brand_id") is not None})


# ---- views (pure, shared with the W19 steps) ---------------------------------------------------------
def compute(c: dict[str, Any], audience: str | None, roles: tuple[str, ...], tenant_wide: bool,
            brand_id: str) -> dict[str, Any]:
    scope = query_scope_view(audience, roles, tenant_wide, brand_id, tuple(observed_brands(c)))
    meas = measure_view(scope, c["window_days"], c["as_of"], c["executions"], c["approvals"], c["holds"],
                        c["calendar"], c["gaps"], c["sources"])
    cards = decision_card_view(scope, meas, c["executions"], c["approvals"], c["holds"], c["calendar"], c["gaps"],
                               c["today"])
    stream = activity_view(scope, c["events"], c["sources"], c["as_of"])
    report = reporting_view(scope, meas, cards, stream)
    return {"scope": scope, "measures": meas, "cards": cards, "stream": stream, "report": report}


def latest_reports(db: Database, tenant_id: str, brand_id: str, limit: int = 20) -> list[dict[str, Any]]:
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT x.execution_id, x.status, x.approval_id, x.result, x.created_at, x.updated_at, a.decision"
            " FROM brain_executions x LEFT JOIN approvals a ON a.approval_id = x.approval_id AND a.brand_id = x.brand_id"
            " WHERE x.tenant_id=:t AND x.brand_id=:b AND x.spec_workflow_id='W19'"
            " ORDER BY x.created_at DESC LIMIT :n"), {"t": tenant_id, "b": brand_id, "n": limit}).mappings().all()
    return [dict(r) for r in rows]


def snapshot(db: Database, p: Principal, audience: str | None, brand_id: str, window_days: int = 7,
             now: datetime | None = None) -> dict[str, Any]:
    tenant_wide = p.scope.brand_id is None
    roles = tuple(sorted(p.roles))
    reports = latest_reports(db, p.scope.tenant_id, brand_id)
    approved = next((r for r in reports if r["decision"] == "GO" and (r["result"] or {}).get("client_view")), None)
    last = reports[0] if reports else None
    base = {"brand_id": brand_id, "audience": audience, "window_days": window_days, "gates": list(W19_GATES),
            "performs_actions": False, "published": False, "synthetic": True,
            "last_report": {"execution_id": str(last["execution_id"]), "status": last["status"],
                            "approval_id": str(last["approval_id"]) if last["approval_id"] else None,
                            "approval_decision": last["decision"], "created_at": _ts(last["created_at"])}
            if last and audience in ("founder", "team") else None}
    if audience == "client":
        scope = query_scope_view(audience, roles, tenant_wide, brand_id, ())
        ok = scope["decision"] == "ALLOW"
        return {**base, "as_of": format_utc(now or utc_now_ms()), "scope": scope, "measures": [],
                "decision_cards": [], "cards_meta": None, "activity_stream": None, "exceptions": [],
                "client_view": (approved["result"]["client_view"] if ok and approved else None),
                "client_view_status": ("APPROVED" if ok and approved else "NONE_APPROVED"),
                "client_view_approval_id": str(approved["approval_id"]) if ok and approved else None}
    c = collect(db, p.scope.tenant_id, brand_id, window_days, now)
    v = compute(c, audience, roles, tenant_wide, brand_id)
    ok = v["scope"]["decision"] == "ALLOW"
    cm = v["cards"]
    return {**base, "as_of": c["as_of"], "scope": v["scope"], "measures": v["measures"]["measures"] if ok else [],
            "decision_cards": cm["cards"] if ok else [],
            "cards_meta": {"dropped_without_record": cm["dropped_without_record"], "truncated": cm["truncated"],
                           "order_rule": cm["order_rule"]} if ok else None,
            "activity_stream": v["stream"] if ok else None,
            "exceptions": v["report"]["exceptions"] if ok else [],
            "client_view": v["report"]["client_view"] if ok else None,
            "client_view_status": "PREVIEW_NOT_APPROVED" if ok else "NONE_APPROVED",
            "client_view_approval_id": str(approved["approval_id"]) if ok and approved else None}


# ---- context + step inputs ---------------------------------------------------------------------------
def cockpit_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    cp = req.cockpit
    assert cp is not None
    c = collect(brain.db, p.scope.tenant_id, req.brand_id, cp.window_days)
    value = {"trigger": cp.trigger, "window_days": cp.window_days, "audience": cp.audience,
             "requester_roles": list(cp.requester_roles), "tenant_wide": cp.tenant_wide}
    return (ContextItem(key="cockpit_request", status=ContextStatus.AVAILABLE, value=value,
                        source="request:cockpit (audience and roles from the authenticated principal)",
                        trust=Trust.SYSTEM),
            ContextItem(key="cockpit_sources", status=ContextStatus.AVAILABLE, value=c,
                        source="db:brand-scoped reads (RLS + brand predicate)", trust=Trust.SYSTEM))


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def w19_inputs(plan: ExecutionPlan, step: PlanStep, ctx: ExecutionContext, by_role: dict[str, Any]) -> dict[str, Any]:
    key = (step.role_id, step.capability_id)
    req, c = _val(ctx, "cockpit_request", {}), _val(ctx, "cockpit_sources", {})
    brand = ctx.scope.brand_id or ""
    scope, meas = by_role.get("A46") or {}, by_role.get("A38") or {}
    cards, stream = by_role.get("A04") or {}, by_role.get("A45") or {}
    if key == ("A46", "O46"):
        return {"audience": req.get("audience"), "requester_roles": req.get("requester_roles", []),
                "tenant_wide": bool(req.get("tenant_wide")), "brand_id": brand,
                "observed_brands": observed_brands(c)}
    if key == ("A38", "C048"):
        return {"scope": scope, "window_days": c["window_days"], "as_of": c["as_of"], "executions": c["executions"],
                "approvals": c["approvals"], "holds": c["holds"], "calendar": c["calendar"], "gaps": c["gaps"],
                "sources": c["sources"]}
    if key == ("A04", "O04"):
        return {"scope": scope, "measures": meas, "executions": c["executions"], "approvals": c["approvals"],
                "holds": c["holds"], "calendar": c["calendar"], "gaps": c["gaps"], "today": c["today"]}
    if key == ("A45", "C045"):
        return {"scope": scope, "events": c["events"], "sources": c["sources"], "as_of": c["as_of"]}
    if key == ("A37", "C050"):
        return {"scope": scope, "measures": meas, "cards": cards, "stream": stream}
    raise KeyError(key)


# ---- finalize -----------------------------------------------------------------------------------------
def _fail(message: str, failure_class: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": failure_class, "message": message}}, {}


def chain_ok(role_out: dict[str, Any]) -> bool:
    s, m, c, st, r = (role_out.get(k) or {} for k in ("A46", "A38", "A04", "A45", "A37"))
    h = r.get("hashes") or {}
    return bool(r.get("report_sha256")) and (
        s.get("decision") == "ALLOW" and s.get("audience") in ("founder", "team")
        and h.get("scope") == s.get("scope_sha256") and h.get("measures") == m.get("measures_sha256")
        and c.get("measures_sha256") == m.get("measures_sha256") and h.get("cards") == c.get("cards_sha256")
        and h.get("stream") == st.get("stream_sha256") and r.get("decision") == "HOLD_FOR_HUMAN_APPROVAL"
        and all((r.get("checks") or {}).values()))


def finalize_w19(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    if not chain_ok(role_out):
        return _fail("final validation failed: cockpit hash chain, scope or reporting decision mismatch")
    scope, meas, cards, stream, rep = (role_out[k] for k in ("A46", "A38", "A04", "A45", "A37"))
    payload = json.dumps(rep["client_view"], sort_keys=True, separators=(",", ":"))
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    as_of = rep["client_view"].get("as_of")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Cockpit reporting view {brand} as of {as_of}"[:500], "h": psha,
             "au": str(row["actor_id"])})
    result = {"kind": "cockpit_report", "title": f"Cockpit reporting view {brand} as of {as_of}",
              "payload": payload, "payload_sha256": psha, "client_view": rep["client_view"],
              "client_view_sha256": rep["client_view_sha256"], "report_sha256": rep["report_sha256"],
              "audience": scope["audience"], "exceptions": list(rep["exceptions"]),
              "card_count": len(cards.get("cards") or []), "stream_status": stream["stream_status"],
              "measure_count": len(meas.get("measures") or []), "checks": dict(rep["checks"]),
              "approval_level": "sandbox_review", "approver_role": "sandbox_approver", "findings": [], "claims": [],
              "performs_actions": False, "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha}


def on_cockpit_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution: a GO makes this exact view (by hash) the client-visible one. Nothing is sent."""
    res = row["result"]
    return {"client_view_sha256": res["client_view_sha256"], "approved": decision == "GO", "approver_id": actor,
            "client_visible": decision == "GO", "sent_externally": False}


__all__ = ["collect", "compute", "snapshot", "latest_reports", "cockpit_context", "w19_inputs", "finalize_w19",
           "on_cockpit_decision", "chain_ok", "observed_brands"]
