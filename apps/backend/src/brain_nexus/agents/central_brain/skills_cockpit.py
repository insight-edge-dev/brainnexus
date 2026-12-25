"""Sandbox implementations for W19 "Decision cockpit and scoped reporting" (sandbox, pre-T00).

Every number is computed by deterministic code from rows read in the caller's RLS scope (executions,
approvals, policy impacts, calendar entries, W04 manual evidence, execution events). Nothing here calls a
provider, an LLM or a live telemetry feed, and no step approves, releases, retries or publishes anything.

| Role | Capability | W19 step | Output |
|---|---|---|---|
| A46 Security & Access Agent | O46 (W19 variant) | 1 | Allowed query scope (server-side audience + brand) |
| A38 Analytics Agent | C048 Metric definition registry (W19 variant) | 2 | Scoped measure view (missing != zero) |
| A04 Decision Intelligence Agent | O04 (W19 variant) | 3 | Decision cards linked to a real approval/hold/escalation |
| A45 Systems Operations Agent | C045 (W19 variant) | 4 | Verified activity stream (recorded events only) |
| A37 Performance Director Agent | C050 Executive exception review (new) | 5 | Approved reporting view, held for a human |

Gates (registry wording): founder internal, team authorized assigned work, clients only permitted brand views,
no browser-only security; no artificial universal ranking or missing values disguised as zero; require
versioned approval, hold or escalation, no cosmetic simulated approval as real; disconnected or sample stream
clearly labelled, never fabricate live nodes; client sees approved subset, no confidential rationale across
brands. A38's platform-analytics capabilities (C062 C079 C088 C094 C103 C119 C127) need provider data and stay
unimplemented: their measures are reported MISSING with that reason.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

Audience = Literal["founder", "team", "client"]
FOUNDER_ROLES = frozenset({"founder"})
TEAM_ROLES = frozenset({"publisher", "brand_editor", "sandbox_approver", "sandbox_reviewer"})
CLIENT_ROLES = frozenset({"client_viewer"})
INTERNAL_SECTIONS = ("measures", "decision_cards", "activity_stream", "exceptions", "client_view_preview")
CLIENT_SECTIONS = ("approved_reporting_view",)
CLIENT_MEASURES = ("approved_items", "pending_approvals", "calendar_entries_by_status", "platform_reach",
                   "platform_engagement")
STALE_AFTER_S = 24 * 3600
SILENT_AFTER_S = 15 * 60  # an unfinished run without any record for this long is marked, never shown as progressing
OPEN_STATUSES = frozenset({"RECEIVED", "PLANNED", "RUNNING"})
MAX_CARDS = 50
MAX_STREAM = 50
PROVIDER_ANALYTICS_CAPS = ("C062", "C079", "C088", "C094", "C103", "C119", "C127")
NO_PROVIDER = ("no authorized provider analytics in the sandbox: A38 platform-analytics capabilities "
               f"({', '.join(PROVIDER_ANALYTICS_CAPS)}) are not implemented and the spend cap is 0")
SEVERITY_ORDER = {"BLOCKING": 0, "ATTENTION": 1, "INFO": 2}
W19_GATES = (
    "Founder internal, team authorized assigned work, clients only permitted brand views; no browser-only security.",
    "No artificial universal ranking or missing values disguised as zero.",
    "Require versioned approval, hold or escalation; no cosmetic simulated approval as real.",
    "Disconnected or sample stream clearly labeled; never fabricate live nodes.",
    "Client sees approved subset; no confidential rationale across brands.",
)
KNOWLEDGE_MARKERS = ("knowledge", "grounding", "fabricated facts")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _fmt(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def audience_for(roles: frozenset[str] | set[str] | tuple[str, ...]) -> Audience | None:
    """Server-side audience from the authenticated roles; the most restrictive role wins."""
    r = frozenset(roles)
    if r & CLIENT_ROLES:
        return "client"
    if r & FOUNDER_ROLES:
        return "founder"
    if r & TEAM_ROLES:
        return "team"
    return None


# ---- record shapes (read by cockpit_pipeline from the caller's RLS scope) ----------------------------
class ExecutionRec(SkillModel):
    execution_id: str
    brand_id: str
    workflow_id: str | None
    status: str
    failure_class: str | None = None
    failure_code: str | None = None
    failure_message: str = ""
    approval_id: str | None = None
    updated_at: str
    synthetic: bool = True


class ApprovalRec(SkillModel):
    approval_id: str
    brand_id: str | None
    subject: str
    decision: str
    level: str
    risk_class: str
    created_at: str
    synthetic: bool


class HoldRec(SkillModel):
    impact_id: str
    brand_id: str
    policy_id: str
    policy_version: int | None
    subject_kind: str
    subject_id: str
    action: str
    reasons: tuple[str, ...] = ()
    created_at: str


class CalendarRec(SkillModel):
    entry_id: str
    brand_id: str
    channel_id: str
    platform: str
    planned_date: str
    topic: str
    priority: int
    status: str
    approval_id: str | None = None
    last_error: str | None = None
    version: int
    updated_at: str
    synthetic: bool = True


class GapRec(SkillModel):
    execution_id: str
    brand_id: str
    channel_id: str
    platform: str
    metric: str
    status: str
    window: str
    approval_id: str | None = None
    updated_at: str


class EventRec(SkillModel):
    execution_id: str
    brand_id: str
    workflow_id: str | None
    seq: int
    kind: str
    to_status: str | None = None
    step_id: str | None = None
    role_id: str | None = None
    capability_id: str | None = None
    created_at: str


class SourceRec(SkillModel):
    source: str
    readable: bool
    rows: int = Field(ge=0)
    last_seen_at: str | None = None
    error: str | None = None


# ---- pure views (shared by the W19 handlers and the read-only GET snapshot) ---------------------------
def query_scope_view(audience: str | None, roles: tuple[str, ...], tenant_wide: bool, brand_id: str,
                     observed_brands: tuple[str, ...]) -> dict[str, Any]:
    reasons: list[str] = []
    foreign = sorted({b for b in observed_brands if b != brand_id})
    if audience not in ("founder", "team", "client"):
        reasons.append("no cockpit audience for the authenticated roles (deny by default)")
    if audience == "client" and tenant_wide:
        reasons.append("a client view needs exactly one permitted brand")
    if tenant_wide and audience == "team":
        reasons.append("team members see assigned brand work only; a tenant-wide team principal is not assigned")
    if foreign:
        reasons.append(f"{len(foreign)} foreign brand(s) observed in the collected rows: refused (fail closed)")
    allow = not reasons
    sections = (INTERNAL_SECTIONS if audience in ("founder", "team") else CLIENT_SECTIONS) if allow else ()
    denied = tuple(s for s in INTERNAL_SECTIONS + CLIENT_SECTIONS if s not in sections)
    body = {"audience": audience, "brand_id": brand_id, "decision": "ALLOW" if allow else "DENY",
            "allowed_sections": list(sections), "denied_sections": list(denied), "reasons": reasons,
            "requester_roles": sorted(roles), "tenant_wide": tenant_wide, "foreign_brand_rows": len(foreign),
            "enforced_by": "server: authenticated principal + forced RLS + explicit brand predicate on every query",
            "browser_only_security": False}
    return {**body, "scope_sha256": _sha(body)}


def _mine(rows: list[dict[str, Any]], brand_id: str) -> tuple[list[dict[str, Any]], int]:
    kept = [r for r in rows if r.get("brand_id") == brand_id]
    return kept, len(rows) - len(kept)


def _src(sources: dict[str, dict[str, Any]], name: str) -> dict[str, Any]:
    return sources.get(name) or {"source": name, "readable": False, "rows": 0, "last_seen_at": None,
                                 "error": "not collected"}


def _measure(mid: str, label: str, definition: str, value: int | None, src: dict[str, Any],
             missing_reason: str | None = None, breakdown: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if not src.get("readable"):
        value, missing_reason = None, f"source {src['source']} not readable: {src.get('error') or 'unavailable'}"
        breakdown = None
    return {"measure_id": mid, "label": label, "definition": definition, "unit": "count", "value": value,
            "status": "MEASURED" if value is not None else "MISSING",
            "missing_reason": missing_reason if value is None else None, "source": src["source"],
            "last_seen_at": src.get("last_seen_at"), "breakdown": breakdown or [], "client_visible": mid in
            CLIENT_MEASURES}


def measure_view(scope: dict[str, Any], window_days: int, as_of: str, executions: list[dict[str, Any]],
                 approvals: list[dict[str, Any]], holds: list[dict[str, Any]], calendar: list[dict[str, Any]],
                 gaps: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if scope.get("decision") != "ALLOW":
        return {"measures": [], "excluded_foreign_rows": 0, "ranking": None, "universal_ranking": False,
                "window_days": window_days, "as_of": as_of, "measures_sha256": _sha([])}
    b = scope["brand_id"]
    ex, f1 = _mine(executions, b)
    ap, f2 = _mine(approvals, b)
    ho, f3 = _mine(holds, b)
    ca, f4 = _mine(calendar, b)
    ga, f5 = _mine(gaps, b)
    s_ex, s_ap, s_ho = _src(sources, "executions"), _src(sources, "approvals"), _src(sources, "policy_holds")
    s_ca, s_ev = _src(sources, "calendar"), _src(sources, "manual_evidence")

    def count_by(rows: list[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
        acc: dict[tuple, int] = {}
        for r in rows:
            k = tuple(r.get(x) or "UNSPECIFIED" for x in keys)
            acc[k] = acc.get(k, 0) + 1
        return [{**dict(zip(keys, k)), "count": n} for k, n in sorted(acc.items())]

    failed = [e for e in ex if e["status"] == "FAILED"]
    held = [e for e in ex if e["status"] == "HELD"]
    thin = [e for e in held if is_thin_knowledge(e)]
    w04_runs = [e for e in ex if e.get("workflow_id") == "W04"]
    m = [
        _measure("executions_by_workflow_status", "Workflow runs by workflow and status",
                 f"Central Brain executions updated in the last {window_days} days, counted per workflow and status",
                 len(ex), s_ex, breakdown=count_by(ex, "workflow_id", "status")),
        _measure("pending_approvals", "Pending human approvals",
                 "Approvals with decision PENDING (any age); a human decides each one",
                 sum(1 for a in ap if a["decision"] == "PENDING"), s_ap,
                 breakdown=count_by([a for a in ap if a["decision"] == "PENDING"], "level")),
        _measure("approved_items", "Approved by a human",
                 f"Approvals with decision GO created in the last {window_days} days",
                 sum(1 for a in ap if a["decision"] == "GO"), s_ap),
        _measure("policy_holds", "Policy holds and revocations",
                 f"Policy impact records (held, revoked, cancelled, retracted, flagged) in the last {window_days} days",
                 len(ho), s_ho, breakdown=count_by(ho, "action")),
        _measure("failed_executions", "Failed runs", "Executions in status FAILED, by failure class",
                 len(failed), s_ex, breakdown=count_by(failed, "failure_class")),
        _measure("held_executions", "Held runs", "Executions in status HELD, by failure class",
                 len(held), s_ex, breakdown=count_by(held, "failure_class")),
        _measure("thin_knowledge_holds", "Held for missing brand knowledge",
                 "HELD executions whose failure is missing context or missing approved brand knowledge",
                 len(thin), s_ex),
        _measure("evidence_gaps", "Manual evidence gaps",
                 "Requested metrics not covered (missing, stale, rejected or in conflict) in W04 manual evidence runs",
                 len(ga) if w04_runs else None, s_ev,
                 missing_reason=None if w04_runs else
                 "no W04 manual evidence run in this scope and window: coverage is unknown, not zero",
                 breakdown=count_by(ga, "platform", "status")),
        _measure("calendar_entries_by_status", "Content calendar entries by status",
                 "Active content calendar entries (cancelled and discarded excluded), per status",
                 len(ca), s_ca, breakdown=count_by(ca, "status")),
        _measure("platform_reach", "Platform reach", "Native platform reach from an authorized analytics connector",
                 None, {"source": "none:no_authorized_provider", "readable": True, "last_seen_at": None},
                 missing_reason=NO_PROVIDER),
        _measure("platform_engagement", "Platform engagement",
                 "Native platform engagement from an authorized analytics connector",
                 None, {"source": "none:no_authorized_provider", "readable": True, "last_seen_at": None},
                 missing_reason=NO_PROVIDER),
    ]
    out = {"measures": m, "excluded_foreign_rows": f1 + f2 + f3 + f4 + f5, "ranking": None,
           "universal_ranking": False, "window_days": window_days, "as_of": as_of,
           "note": "Counts of recorded rows in this brand's scope; platform-native definitions only; no score, "
                   "no cross-brand or cross-platform ranking; a missing value is MISSING, never zero."}
    return {**out, "measures_sha256": _sha(out)}


def is_thin_knowledge(e: dict[str, Any]) -> bool:
    msg = (e.get("failure_message") or "").lower()
    return e.get("failure_class") == "MISSING_CONTEXT" or any(k in msg for k in KNOWLEDGE_MARKERS)


def _card(kind: str, severity: str, title: str, detail: str, record: dict[str, Any], basis: str, action: str,
          path: str, at: str | None, synthetic: bool = True) -> dict[str, Any]:
    rid = str(record.get("id") or "")
    return {"card_id": f"card-{kind.lower()}-{_sha([kind, rid])[:12]}", "kind": kind, "severity": severity,
            "title": title[:160], "detail": detail[:300], "record": record, "basis": basis,
            "required_human_action": action, "console_path": path, "authority": "human_decides",
            "performs_action": False, "record_at": at, "synthetic": synthetic}


def decision_card_view(scope: dict[str, Any], measures: dict[str, Any], executions: list[dict[str, Any]],
                       approvals: list[dict[str, Any]], holds: list[dict[str, Any]], calendar: list[dict[str, Any]],
                       gaps: list[dict[str, Any]], today: str) -> dict[str, Any]:
    if scope.get("decision") != "ALLOW" or scope.get("audience") == "client":
        return {"cards": [], "dropped_without_record": 0, "truncated": 0, "order_rule": "",
                "cards_sha256": _sha([])}
    b = scope["brand_id"]
    cards: list[dict[str, Any]] = []
    dropped = 0
    for a in _mine(approvals, b)[0]:
        if a["decision"] != "PENDING":
            continue
        if not a.get("approval_id"):
            dropped += 1
            continue
        cards.append(_card("APPROVAL_PENDING", "ATTENTION", a["subject"].split(":", 2)[-1] or "Pending approval",
                           f"Level {a['level']}, risk {a['risk_class']}; source "
                           f"{'synthetic sandbox' if a['synthetic'] else 'recorded'} approval request",
                           {"kind": "approval", "id": a["approval_id"], "level": a["level"]},
                           "versioned approval record (PENDING)",
                           "Review and decide GO or REJECTED in Approvals; the requester cannot approve their own item",
                           "/approvals", a["created_at"], a["synthetic"]))
    for h in _mine(holds, b)[0]:
        if not h.get("impact_id") or h.get("policy_version") is None:
            dropped += 1
            continue
        cards.append(_card("POLICY_HOLD", "BLOCKING", f"{h['action'].title()} {h['subject_kind']} by policy "
                           f"v{h['policy_version']}", "; ".join(h.get("reasons") or ())[:300] or h["action"],
                           {"kind": "policy_impact", "id": h["impact_id"], "policy_id": h["policy_id"],
                            "policy_version": h["policy_version"], "subject_kind": h["subject_kind"],
                            "subject_id": h["subject_id"]},
                           f"versioned policy hold (policy v{h['policy_version']})",
                           "Review the held item against the current policy; confirm or revert the policy version in "
                           "Policy", "/policy", h["created_at"]))
    for e in _mine(executions, b)[0]:
        if e["status"] not in ("FAILED", "HELD"):
            continue
        thin = e["status"] == "HELD" and is_thin_knowledge(e)
        kind = "THIN_KNOWLEDGE" if thin else "FAILURE"
        sev = "ATTENTION" if thin else "BLOCKING"
        action = ("Add or approve brand knowledge for this topic, then resubmit if still wanted" if thin else
                  "Inspect the failure; a human decides whether to resubmit (the cockpit never retries)"
                  if e["status"] == "FAILED" else "Resolve the hold reason, then resubmit if still wanted")
        cards.append(_card(kind, sev, f"{e.get('workflow_id') or 'Unplanned'} run {e['status']}"
                           f" ({e.get('failure_class') or 'unclassified'})", e.get("failure_message") or e["status"],
                           {"kind": "execution", "id": e["execution_id"], "workflow_id": e.get("workflow_id"),
                            "failure_class": e.get("failure_class")},
                           f"escalation: execution {e['status']} recorded with failure class "
                           f"{e.get('failure_class') or 'unclassified'}", action, "/workflows", e["updated_at"],
                           e.get("synthetic", True)))
    by_run: dict[str, list[dict[str, Any]]] = {}
    for g in _mine(gaps, b)[0]:
        by_run.setdefault(g["execution_id"], []).append(g)
    for eid, gs in sorted(by_run.items()):
        g0 = gs[0]
        cards.append(_card("EVIDENCE_GAP", "ATTENTION", f"{len(gs)} uncovered metric(s) on {g0['channel_id']}",
                           ", ".join(f"{g['metric']} {g['status']}" for g in gs),
                           {"kind": "execution", "id": eid, "workflow_id": "W04", "approval_id": g0.get("approval_id"),
                            "window": g0["window"]},
                           "W04 manual evidence snapshot with uncovered metrics (missing, not zero)",
                           "File permitted manual evidence for the uncovered metrics in Evidence",
                           "/evidence", g0["updated_at"]))
    for c in _mine(calendar, b)[0]:
        if c["status"] not in ("PLANNED", "REJECTED") or c["planned_date"] < today:
            continue
        cards.append(_card("CONTENT_PRIORITY", "INFO", f"{c['topic']} on {c['planned_date']} ({c['platform']})",
                           f"Stored priority {c['priority']} (as planned by W05; not re-scored); status {c['status']}"
                           + (f"; last error: {c['last_error']}" if c.get("last_error") else ""),
                           {"kind": "calendar_entry", "id": c["entry_id"], "version": c["version"],
                            "priority": c["priority"]},
                           f"versioned calendar entry v{c['version']} ({c['status']})",
                           "Start drafting from the Content Calendar (a human starts it; nothing is drafted "
                           "automatically)", "/calendar", c["updated_at"], c.get("synthetic", True)))
    cards.sort(key=lambda c: (SEVERITY_ORDER[c["severity"]], c["record_at"] or "", c["card_id"]))
    truncated = max(0, len(cards) - MAX_CARDS)
    cards = cards[:MAX_CARDS]
    out = {"cards": cards, "dropped_without_record": dropped, "truncated": truncated,
           "order_rule": "fixed rule order: BLOCKING, ATTENTION, INFO, then oldest record first (not a score)",
           "measures_sha256": measures.get("measures_sha256")}
    return {**out, "cards_sha256": _sha(out)}


def silent_traces(events: list[dict[str, Any]], as_of: str) -> list[dict[str, Any]]:
    """Runs whose newest recorded status is unfinished and whose newest record is old (RC4 T064). ``events`` come newest
    first by time and sequence, whatever order they arrived in."""
    now = _parse(as_of)
    seen: dict[str, dict[str, Any]] = {}
    for e in events:
        t = seen.setdefault(e["execution_id"], {"execution_id": e["execution_id"], "workflow_id": e.get("workflow_id"),
                                                "last_seen_at": e["created_at"], "last_status": None})
        t["last_status"] = t["last_status"] or e.get("to_status")
    out = []
    for t in seen.values():
        last = _parse(t["last_seen_at"])
        if t["last_status"] in OPEN_STATUSES and now and last and (now - last).total_seconds() > SILENT_AFTER_S:
            out.append({**t, "silent_for_s": int((now - last).total_seconds()),
                        "label": "no record for a while: delayed or lost, progress unknown"})
    return out


def activity_view(scope: dict[str, Any], events: list[dict[str, Any]], sources: dict[str, dict[str, Any]],
                  as_of: str, stale_after_s: int = STALE_AFTER_S) -> dict[str, Any]:
    src = _src(sources, "events")
    if scope.get("decision") != "ALLOW" or scope.get("audience") == "client":
        status, items, silent = "NOT_PERMITTED", [], []
    else:
        mine = sorted(_mine(events, scope["brand_id"])[0], key=lambda e: (e["created_at"], e["seq"]), reverse=True)
        items = [{"event_ref": f"{e['execution_id']}:{e['seq']}", "execution_id": e["execution_id"],
                  "workflow_id": e.get("workflow_id"), "kind": e["kind"], "to_status": e.get("to_status"),
                  "step_id": e.get("step_id"), "role_id": e.get("role_id"), "capability_id": e.get("capability_id"),
                  "created_at": e["created_at"], "recorded": True, "source": "db:brain_execution_events"}
                 for e in mine[:MAX_STREAM]]
        silent = silent_traces(mine, as_of)
        last = _parse(src.get("last_seen_at"))
        now = _parse(as_of)
        if not src.get("readable"):
            status, items, silent = "DISCONNECTED", [], []
        elif last is None:
            status = "EMPTY"
        elif now is not None and (now - last).total_seconds() > stale_after_s:
            status = "STALE"
        else:
            status = "VERIFIED"
    labels = {"VERIFIED": "Recorded activity from the execution store (not a live telemetry feed)",
              "STALE": f"Stale: last recorded activity at {src.get('last_seen_at')}",
              "EMPTY": "No recorded activity in this scope",
              "DISCONNECTED": "Disconnected: the execution store could not be read; nothing is shown",
              "NOT_PERMITTED": "Not part of the permitted view"}
    out = {"stream_status": status, "label": labels[status], "last_seen_at": src.get("last_seen_at"),
           "stale_after_s": stale_after_s, "items": items, "silent_traces": silent, "live_nodes": [], "live_telemetry": False,
           "sample": False, "synthetic": True,
           "sources": [{k: s.get(k) for k in ("source", "readable", "rows", "last_seen_at")}
                       for _, s in sorted(sources.items())]}
    return {**out, "stream_sha256": _sha(out)}


def reporting_view(scope: dict[str, Any], measures: dict[str, Any], cards: dict[str, Any],
                   stream: dict[str, Any]) -> dict[str, Any]:
    """Executive exception review (internal) + the client-shareable subset (no rationale, ids or actors)."""
    ok = scope.get("decision") == "ALLOW" and scope.get("audience") in ("founder", "team")
    exceptions = [{"card_id": c["card_id"], "kind": c["kind"], "title": c["title"], "record": c["record"],
                   "required_human_action": c["required_human_action"]}
                  for c in cards.get("cards", []) if c["severity"] == "BLOCKING"] if ok else []
    client_measures = [{k: m[k] for k in ("measure_id", "label", "definition", "unit", "value", "status",
                                          "missing_reason", "last_seen_at")}
                       | {"breakdown": [{k: v for k, v in x.items() if k in ("status", "level", "count")}
                                        for x in m["breakdown"]]}
                       for m in measures.get("measures", []) if m["client_visible"]] if ok else []
    client_view = {"brand_id": scope.get("brand_id"), "window_days": measures.get("window_days"),
                   "as_of": measures.get("as_of"), "measures": client_measures,
                   "stream_status": stream.get("stream_status"), "data_last_seen_at": stream.get("last_seen_at"),
                   "excluded": ["failure messages", "policy hold rationale", "actor and execution identifiers",
                                "decision cards", "other brands"],
                   "synthetic": True}
    view_sha = _sha(client_view)
    hashes = {"scope": scope.get("scope_sha256"), "measures": measures.get("measures_sha256"),
              "cards": cards.get("cards_sha256"), "stream": stream.get("stream_sha256")}
    checks = {"scope_allowed": ok, "no_foreign_rows": scope.get("foreign_brand_rows") == 0
              and measures.get("excluded_foreign_rows") == 0,
              "missing_not_zero": all(m["value"] is not None or m["status"] == "MISSING"
                                      for m in measures.get("measures", [])),
              "cards_linked": all(c["record"].get("id") for c in cards.get("cards", [])),
              "no_action_performed": not any(c["performs_action"] for c in cards.get("cards", [])),
              "no_live_nodes": not stream.get("live_nodes")}
    out = {"exceptions": exceptions, "client_view": client_view, "client_view_sha256": view_sha, "hashes": hashes,
           "checks": checks, "decision": "HOLD_FOR_HUMAN_APPROVAL", "requires_approval": True}
    return {**out, "report_sha256": _sha(out)}


# ---- W19 handlers -------------------------------------------------------------------------------------
class ScopeInput(SkillModel):
    audience: str | None
    requester_roles: tuple[str, ...]
    tenant_wide: bool
    brand_id: str = Field(min_length=1)
    observed_brands: tuple[str, ...]


class ScopeOutput(SkillModel):
    audience: str | None
    brand_id: str
    decision: Literal["ALLOW", "DENY"]
    allowed_sections: tuple[str, ...]
    denied_sections: tuple[str, ...]
    reasons: tuple[str, ...]
    requester_roles: tuple[str, ...]
    tenant_wide: bool
    foreign_brand_rows: int
    enforced_by: str
    browser_only_security: Literal[False]
    scope_sha256: str


def allowed_query_scope(rt: StepRuntime, inp: ScopeInput) -> HandlerResult:
    rt.use_tool("IAM grant metadata")
    rt.use_tool("security audit console")
    out = ScopeOutput(**query_scope_view(inp.audience, inp.requester_roles, inp.tenant_wide, inp.brand_id,
                                         inp.observed_brands))
    if out.decision != "ALLOW":
        return HandlerResult(ResultStatus.HELD, out, tuple(out.reasons), 0.0)
    if out.audience == "client":  # a client reads the approved view; it never runs internal reporting
        return HandlerResult(ResultStatus.HELD, out, ("a client audience cannot run internal reporting",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


class MeasureInput(SkillModel):
    scope: dict[str, Any]
    window_days: int = Field(ge=1, le=90)
    as_of: str
    executions: tuple[ExecutionRec, ...]
    approvals: tuple[ApprovalRec, ...]
    holds: tuple[HoldRec, ...]
    calendar: tuple[CalendarRec, ...]
    gaps: tuple[GapRec, ...]
    sources: dict[str, SourceRec]


class MeasureOutput(SkillModel):
    measures: tuple[dict[str, Any], ...]
    excluded_foreign_rows: int
    ranking: None
    universal_ranking: Literal[False]
    window_days: int
    as_of: str
    note: str = ""
    measures_sha256: str


def _d(rows: tuple[SkillModel, ...]) -> list[dict[str, Any]]:
    return [r.model_dump() for r in rows]


def scoped_measures(rt: StepRuntime, inp: MeasureInput) -> HandlerResult:
    rt.use_tool("schema validation")
    out = MeasureOutput(**measure_view(inp.scope, inp.window_days, inp.as_of, _d(inp.executions), _d(inp.approvals),
                                       _d(inp.holds), _d(inp.calendar), _d(inp.gaps),
                                       {k: v.model_dump() for k, v in inp.sources.items()}))
    if inp.scope.get("decision") != "ALLOW":
        return HandlerResult(ResultStatus.HELD, out, ("query scope not allowed",), 0.0)
    if out.excluded_foreign_rows:
        return HandlerResult(ResultStatus.HELD, out, (f"{out.excluded_foreign_rows} foreign-brand rows refused",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


class CardsInput(SkillModel):
    scope: dict[str, Any]
    measures: dict[str, Any]
    executions: tuple[ExecutionRec, ...]
    approvals: tuple[ApprovalRec, ...]
    holds: tuple[HoldRec, ...]
    calendar: tuple[CalendarRec, ...]
    gaps: tuple[GapRec, ...]
    today: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class CardsOutput(SkillModel):
    cards: tuple[dict[str, Any], ...]
    dropped_without_record: int
    truncated: int
    order_rule: str
    measures_sha256: str | None = None
    cards_sha256: str


def decision_cards(rt: StepRuntime, inp: CardsInput) -> HandlerResult:
    rt.use_tool("read-only evidence")
    rt.use_tool("decision register")
    out = CardsOutput(**decision_card_view(inp.scope, inp.measures, _d(inp.executions), _d(inp.approvals),
                                           _d(inp.holds), _d(inp.calendar), _d(inp.gaps), inp.today))
    if any(c["performs_action"] or not c["record"].get("id") for c in out.cards):
        return HandlerResult(ResultStatus.HELD, out, ("a card performs an action or has no record",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


class StreamInput(SkillModel):
    scope: dict[str, Any]
    events: tuple[EventRec, ...]
    sources: dict[str, SourceRec]
    as_of: str
    stale_after_s: int = Field(default=STALE_AFTER_S, ge=60, le=30 * 86400)


class StreamOutput(SkillModel):
    stream_status: Literal["VERIFIED", "STALE", "EMPTY", "DISCONNECTED", "NOT_PERMITTED"]
    label: str
    last_seen_at: str | None
    stale_after_s: int
    items: tuple[dict[str, Any], ...]
    silent_traces: tuple[dict[str, Any], ...] = ()  # unfinished runs without a recent record
    live_nodes: tuple[str, ...] = Field(default=(), max_length=0)  # never fabricated
    live_telemetry: Literal[False]
    sample: Literal[False]
    synthetic: Literal[True]
    sources: tuple[dict[str, Any], ...]
    stream_sha256: str


def verified_activity_stream(rt: StepRuntime, inp: StreamInput) -> HandlerResult:
    rt.use_tool("telemetry")
    rt.use_tool("queue and resource monitoring")
    out = StreamOutput(**activity_view(inp.scope, _d(inp.events), {k: v.model_dump() for k, v in inp.sources.items()},
                                       inp.as_of, inp.stale_after_s))
    warn = (out.label,) if out.stream_status in ("STALE", "DISCONNECTED") else ()
    return HandlerResult(ResultStatus.COMPLETED, out, warn, 0.9)


class ReportInput(SkillModel):
    scope: dict[str, Any]
    measures: dict[str, Any]
    cards: dict[str, Any]
    stream: dict[str, Any]


class ReportOutput(SkillModel):
    exceptions: tuple[dict[str, Any], ...]
    client_view: dict[str, Any]
    client_view_sha256: str
    hashes: dict[str, str | None]
    checks: dict[str, bool]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    requires_approval: Literal[True]
    report_sha256: str


def executive_exception_review(rt: StepRuntime, inp: ReportInput) -> HandlerResult:
    rt.use_tool("approved KPI dashboard")
    rt.use_tool("review and recommendation queue")
    out = ReportOutput(**reporting_view(inp.scope, inp.measures, inp.cards, inp.stream))
    if not all(out.checks.values()):
        failed = tuple(k for k, v in out.checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"reporting view checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.85)


def _t(name: str) -> str:
    return f"test_cb_cockpit_skills::{name}"


W19 = frozenset({"W19"})
COCKPIT_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A46", "O46", W19, ScopeInput, ScopeOutput,
                   frozenset({"IAM grant metadata", "security audit console"}), allowed_query_scope,
                   (_t("test_scope_audience_from_roles_and_deny_by_default"),
                    _t("test_scope_refuses_foreign_brand_rows"),
                    _t("test_client_cannot_run_internal_reporting")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A38", "C048", W19, MeasureInput, MeasureOutput, frozenset({"schema validation"}),
                   scoped_measures,
                   (_t("test_measures_count_real_rows_and_missing_is_not_zero"),
                    _t("test_measures_drop_cross_brand_rows")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A04", "O04", W19, CardsInput, CardsOutput,
                   frozenset({"read-only evidence", "decision register"}), decision_cards,
                   (_t("test_cards_link_real_records_and_never_act"),
                    _t("test_cards_order_is_a_fixed_rule_not_a_score")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A45", "C045", W19, StreamInput, StreamOutput,
                   frozenset({"telemetry", "queue and resource monitoring"}), verified_activity_stream,
                   (_t("test_stream_labels_stale_empty_and_disconnected"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A37", "C050", W19, ReportInput, ReportOutput,
                   frozenset({"approved KPI dashboard", "review and recommendation queue"}),
                   executive_exception_review,
                   (_t("test_client_view_is_the_approved_subset_only"),
                    _t("test_report_is_held_for_a_human")), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["COCKPIT_IMPLEMENTATIONS", "W19_GATES", "audience_for", "query_scope_view", "measure_view",
           "decision_card_view", "activity_view", "reporting_view", "is_thin_knowledge", "CLIENT_MEASURES",
           "NO_PROVIDER", "STALE_AFTER_S"]
