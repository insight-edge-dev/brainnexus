"""RC4 read models of K02-K24 (Mission 44, D-12; sandbox, pre-T00). PROPOSED: the L00 contract review is still open.

A stored record of this system rarely has every field of its RC4 contract, because the rest of the facts lies in other
tables. This module joins them: one projection per contract reads real stored rows under the caller's own row security
and returns every RC4 field of the contract. A field is either a value that comes from stored data (``SOURCES`` names
where) or null with a reason in plain words (``not_known``). Two kinds of null exist and are kept apart: the data has no
answer for this record, or the system never records the fact at all (``NO_SOURCE``). Nothing is guessed to fill a field.

``rc4_contracts`` stays the list of names and of the direct mappings; ``tests/test_rc4_contract_conformance.py`` checks
that the two modules together cover every RC4 field, and projects the rows that the real producers stored.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import step_leases
from brain_nexus.core.contracts import format_utc

VERSION = "0.1.0-proposed"
Row = dict[str, Any]

# contract -> field -> where a value comes from
SOURCES: dict[str, dict[str, str]] = {
    "K02": {
        "task_id": "context_handoffs.task_id", "version": "count of context_handoffs for the same subject",
        "niche_id": "context_handoffs.niche_id, else the primary brand_niche_selections",
        "audience": "content_strategies, else memory_items (audience), else social_accounts",
        "opportunity_id": "brain_executions.steps of the run that planned the calendar entry",
        "brand_profile_ref": "content_strategies in force, else memory_items (tone, guideline)",
        "experiment_refs": "knowledge_references (approved learning) of the subject's run",
        "memory_scope": "row security of the handoff (tenant, brand, property)",
        "expiry_at": "approvals.expires_at of the handoff's acceptance"},
    "K03": {
        "classification": "memory_items.kind (fixed table, no judgement)",
        "owner": "memory_items: the reviewer's feedback entry on this item",
        "acl": "row security of memory_items (tenant, brand, property)"},
    "K04": {
        "keyword_cluster": "search_terms groups found in the topic", "demand_window": "the signal's observed_at and expires_at",
        "sources": "the verified dossier of the same run", "geo_language": "brain_executions.objective (language)",
        "momentum": "the signal's evidence entries", "original_value": "content_calendar_entries.angle of the same topic",
        "target_properties": "brain_executions.property_id, else properties of the brand",
        "constraints": "the opportunity's risk and the dossier's claim status and next action"},
    "K05": {
        "opportunity_id": "the calendar entry of the asset's run", "property_id": "media_asset_scopes.property_id, else brain_executions and approvals",
        "platform_account_id": "publication_jobs.account_id", "context_version": "brain_executions.plan.context_version",
        "variant_id": "provider_request_links.brief_id", "component_ids": "provider_request_links of the same run",
        "artifact_refs": "media_assets.storage_key, media_storage_objects", "approval_refs": "approvals.asset_sha256",
        "publication_id": "publication_jobs.platform_ref", "metric_refs": "youtube_analytics_snapshots.video_id"},
    "K06": {
        "leased": "brain_execution_events step_leased without a later step_started",
        "lease_until": "the time the step was taken plus the plan's timeout, while a worker holds it", "max_attempts": "plan.steps.max_attempts",
        "priority": "content_calendar_entries.priority", "dependencies": "plan.steps.depends_on",
        "deadline": "content_calendar_entries.planned_date and slot", "approval_gates": "plan.steps.gate, plan.approval.level",
        "input_refs": "digest of each step this one depends on", "output_refs": "digest of the step's output",
        "error_code": "steps.failure.failure_class",
        "queued": "the plan has the step, no attempt started", "running": "brain_execution_events step_started",
        "awaiting_evidence": "steps.failure_class MISSING_CONTEXT", "retry_wait": "a retryable failure with attempts left",
        "cancelled": "brain_executions.status", "dead_letter": "a failure after the last attempt"},
    "K07": {
        "proposal": "brain_executions.result.title or the subject of the approval",
        "options": "the Think Tank record of the same run", "evidence_refs": "knowledge_references of the run",
        "required_approvals": "plan.approval, approvals.level", "approval_timestamp": "approvals.decided_at, else approval_signoffs",
        "action_result": "publication_jobs, publish_records"},
    "K08": {
        "metric_name": "skills_analytics.METRIC_CATALOG", "permission": "the entitlement row of the same run",
        "coverage": "the fact's window, evidence class and missing reason",
        "conversion_event_id": "the first-party record of the fact"},
    "K09": {
        "approval_refs": "brain_executions.approval_id", "worker_limits": "plan.steps (attempts, seconds, units)"},
    "K10": {
        "task_id": "brain_executions and step", "time_limit": "plan.steps.timeout_s",
        "gate_status": "the record's checks and the approval", "learning_refs": "knowledge_references (approved learning)"},
    "K11": {
        "property_id": "brain_executions.property_id", "role": "the grantee is an agent role",
        "ai_use_allowed": "provider_activation_records of the connector",
        "revocation_state": "the approval of the grant"},
    "K15": {
        "history": "backfill_days and retention_days of the source", "cadence": "fetch_interval_minutes of the source",
        "fallback": "the manual evidence path of the source gateway"},
    "K16": {"limit": "youtube_analytics_snapshots.availability"},
    "K17": {
        "event_id": "watchdog events.seq, else automation_schedule_fires", "tenant_id": "the platform operator, or the client whose automation stopped",
        "brand_id": "automation_schedule_fires.brand_id", "property_id": "brain_executions.property_id of the failed run",
        "task_id": "automation_runs.production_run_id",
        "version": "number of journal events of the incident", "evidence_refs": "watchdog events.seq",
        "status": "an incident is a detected fact", "safe_action": "freezes.actions",
        "ack_deadline": "incidents.opened_at_ms plus services.ack_timeout_s"},
    "K18": {
        "event_id": "run, step and resource", "tenant_id": "brain_executions", "brand_id": "brain_executions",
        "property_id": "brain_executions", "task_id": "run and step", "version": "steps.attempt",
        "occurred_at": "steps.created_at", "status": "whether the resource's state is known",
        "owner_ref": "the asset list of the run's request", "last_verified_at": "the run in which its state was known",
        "renewal_status": "whether renewal evidence was given"},
    "K19": {
        "version": "append-only: a correction is a new line", "evidence_refs": "record_sha256, provider_requests",
        "status": "usage_records.source and quantity", "model_or_tool": "provider_requests.model_id",
        "attempt_id": "provider_requests.attempts", "workflow_id": "brain_executions.spec_workflow_id",
        "platform": "content_calendar_entries.platform of the run", "native_currency": "usage_rate_cards or provider_requests",
        "native_cost_microunits": "commercial.orders.cost, else usage_meter.price_line",
        "inr_cost_micropaisa": "usage_price_locks, else usage_meter.price_line with usage_fx_records",
        "rate_version": "usage_price_locks or usage_rate_cards.version", "fx_ref": "usage_price_locks or usage_fx_records.fx_id",
        "valuation": "how the cost is known"},
    "K20": {
        "version": "append-only: a correction is a new entry", "evidence_refs": "reservation and run of the entry",
        "status": "the posting happened", "policy_version": "policy_versions in force at the time",
        "approval_ref": "brain_executions.approval_id", "reservation_microcredits": "credit_reservations.amount_microcredits",
        "price_version": "credit_reservations.price_version"},
    "K21": {
        "event_id": "client and version", "evidence_refs": "tenant_lifecycle_events, client_subscription_events",
        "status": "a recorded setting", "plan_version": "client_subscriptions.plan_version, else subscription_plans.version",
        "state": "client_subscriptions.state, else tenants.status", "valid_until": "client_subscriptions.period_end",
        "payment_verification_ref": "payment_events of the subscription's documents (simulated)",
        "feature_ids": "subscription_plans.entitlements with client_entitlements.overrides",
        "valid_from": "client_subscriptions.period_start, else the first activation in tenant_lifecycle_events",
        "checkout_enabled": "no checkout exists in this system"},
    "K22": {
        "version": "immutable: a change is a new grant", "evidence_refs": "client_invitations", "status": "a recorded grant",
        "future_brands": "client_team_members.include_new_brands; a grant without a team entry covers later brands when it names none",
        "expires_at": "client_team_members.access_expires_at", "grant_approval_ref": "client_invitations",
        "future_policy_ref": "the team entry that says what happens with later brands"},
    "K23": {
        "event_id": "view, metric and time", "tenant_id": "the client, or the platform operator", "brand_id": "the caller's brand",
        "version": "version of this read model", "evidence_refs": "the counted table",
        "status": "availability of the value", "view": "the dashboard that shows the value", "metric_id": "fixed list",
        "value": "counted when it is read", "unit": "fixed list", "scope_ids": "client and brand"},
    "K24": {
        "event_id": "run and step", "tenant_id": "brain_executions", "brand_id": "brain_executions",
        "property_id": "brain_executions", "task_id": "run and step", "version": "steps.attempt",
        "occurred_at": "steps.created_at", "evidence_refs": "the sealed evidence chain",
        "release_sha": "the release manifest", "gate_id": "the approvals the record asks for",
        "test_ids": "the release manifest", "approver_ref": "approvals.approver_id",
        "decision": "the recommendation; a GO is never recorded here", "actual_stage": "the environment of this service",
        "rollback_ref": "the record's rollback reference", "asset_hash": "the release manifest",
        "approval_ref": "brain_executions.approval_id", "spend_limit_ref": "spend_limits in force"}}

# contract -> field -> why no value can exist today
NO_SOURCE: dict[str, dict[str, str]] = {
    "K23": {"property_id": "the dashboards count per client and brand"}}


# ==== helpers =======================================================================================================
def _wire(v: Any) -> Any:
    if isinstance(v, datetime):
        return format_utc(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, Mapping):
        return {str(k): _wire(x) for k, x in v.items()}
    if isinstance(v, list | tuple | set | frozenset):
        return [_wire(x) for x in v]
    return v


def _all(c: Connection, sql: str, /, **p: Any) -> list[Row]:
    return [_wire(dict(r)) for r in c.execute(text(sql), p).mappings()]


def _one(c: Connection, sql: str, /, **p: Any) -> Row | None:
    return next(iter(_all(c, sql + " LIMIT 1", **p)), None)


def _sha(v: Any) -> str:
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _get(base: Any, path: str) -> Any:
    for part in path.split("."):
        base = base.get(part) if isinstance(base, Mapping) else None
    return base


def _ms(v: int | None) -> str | None:
    return None if v is None else format_utc(datetime.fromtimestamp(v / 1000, timezone.utc))


def _micro(v: str | None) -> int | None:
    if v is None:
        return None
    n = Decimal(v) * 1_000_000
    return int(n) if n == n.to_integral_value() else None


@lru_cache(maxsize=32)
def _shape(contract: str) -> tuple[tuple[str, str, str, tuple[str, ...], str, str], ...]:
    from brain_nexus.core.rc4_contracts import ENTRIES  # names only; imported late, it pulls in every producer

    return ENTRIES[contract]


@dataclass
class Record:
    """One stored record as its RC4 contract. ``base`` is the record itself; its mapped fields are read from it."""

    contract: str
    ref: str
    base: Mapping[str, Any]
    synthetic: bool
    found: dict[str, Any] = field(default_factory=dict)
    why: dict[str, str] = field(default_factory=dict)

    def put(self, name: str, value: Any, why: str = "") -> None:
        self.found[name] = value
        if value is None:
            self.why[name] = why or "not recorded for this record"

    def out(self) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        payload: dict[str, Any] = {}
        why: dict[str, str] = {}
        states: dict[str, None] = {}
        never = NO_SOURCE.get(self.contract, {})
        for tier, name, status, paths, _types, note in _shape(self.contract):
            if tier == "state":
                states[name] = None
                continue
            if name == "payload" and paths == ("$",):
                continue
            if name in self.found:
                value, reason = self.found[name], self.why.get(name, "")
            elif name in never:
                value, reason = None, never[name]
            elif status == "NOT_APPLICABLE":
                value, reason = None, note
            elif status == "MAPPED":
                got = {p: _get(self.base, p) for p in paths}
                value = next(iter(got.values())) if len(got) == 1 else got if any(v is not None for v in got.values()) else None
                reason = "" if value is not None else "empty on the stored record"
            else:  # a field without a value and without a reason is a defect of this module, never an answer
                raise LookupError(f"{self.contract}.{name} has neither a source nor a reason")
            (payload if tier == "payload" else fields)[name] = value
            if value is None:
                why[name] = reason
        out: dict[str, Any] = {"contract": self.contract, "record_ref": self.ref, "synthetic": self.synthetic,
                               "fields": fields, "not_known": why}
        if payload:
            fields["payload"] = payload
        if states:
            out["state"] = self.found.get("state")
        return out


@dataclass(frozen=True)
class Ask:
    c: Connection
    tenant: str
    brand: str | None
    limit: int
    env: str
    manifest: Mapping[str, Any] | None = None

    @property
    def p(self) -> dict[str, Any]:
        return {"t": self.tenant, "b": self.brand, "n": self.limit}


IN_BRAND = "tenant_id = :t AND (CAST(:b AS text) IS NULL OR brand_id = :b)"


def _runs(q: Ask, workflow: str | tuple[str, ...]) -> list[Row]:
    return _all(q.c, f"SELECT * FROM brain_executions WHERE {IN_BRAND} AND spec_workflow_id = ANY(:w)"
                     " ORDER BY created_at DESC LIMIT :n", w=[workflow] if isinstance(workflow, str) else list(workflow), **q.p)


def _steps(run: Row) -> Iterator[tuple[Row, Row, Row]]:
    """(stored step, its output, its place in the plan) of every step that left an output."""
    plan = {s["step_id"]: s for s in (run.get("plan") or {}).get("steps") or []}
    for s in run.get("steps") or []:
        yield s, s.get("output") or {}, plan.get(s["step_id"], {})


def _learned(q: Ask, run_id: str | None) -> list[str]:
    return [r["item_ref"] for r in _all(
        q.c, "SELECT DISTINCT item_ref FROM knowledge_references WHERE tenant_id = :t AND execution_id = CAST(:e AS uuid)"
             " AND source_kind = 'learning_proposals' ORDER BY 1", t=q.tenant, e=run_id)] if run_id else []


def _approval(q: Ask, approval_id: str | None) -> Row | None:
    return _one(q.c, "SELECT * FROM approvals WHERE approval_id = CAST(:a AS uuid)", a=approval_id) if approval_id else None


def _entry_of(q: Ask, run_id: str | None) -> Row | None:
    return _one(q.c, "SELECT * FROM content_calendar_entries WHERE content_execution_id = CAST(:e AS uuid)"
                     " ORDER BY created_at DESC", e=run_id) if run_id else None


def _opportunity(q: Ask, entry: Row | None) -> str | None:
    """The opportunity from which the planning run made this calendar entry."""
    if not entry or not entry.get("source_execution_id"):
        return None
    run = _one(q.c, "SELECT steps FROM brain_executions WHERE execution_id = CAST(:e AS uuid)", e=entry["source_execution_id"])
    for s in (run or {}).get("steps") or []:
        for e in (s.get("output") or {}).get("entries") or []:
            if e.get("opportunity_id") and e.get("topic_key") == entry["topic_key"]:
                return str(e["opportunity_id"])
    return None


def _audience(q: Ask, brand: str) -> Any:
    from brain_nexus.core import content_strategy

    st = content_strategy.in_force(q.c, q.tenant, brand)
    if st and st["payload"].get("audience"):
        return {"source": st["ref"], "text": st["payload"]["audience"], "languages": st["payload"].get("languages") or None}
    m = _one(q.c, "SELECT item_id, title, content FROM memory_items m WHERE brand_id = :b AND kind = 'audience' AND trust ="
                  " 'trusted' AND status IN ('active', 'approved') AND NOT EXISTS (SELECT 1 FROM memory_items n WHERE"
                  " n.supersedes = m.item_id) ORDER BY created_at DESC", b=brand)
    if m:
        return {"source": f"memory:{m['item_id']}", "text": m["content"][:600], "languages": None}
    acc = [a for a in _all(q.c, "SELECT account_id, language, target_audience FROM social_accounts WHERE brand_id = :b"
                                " ORDER BY account_id", b=brand) if a["target_audience"]]
    return {"source": f"account:{acc[0]['account_id']}", "text": acc[0]["target_audience"],
            "languages": sorted({a["language"] for a in acc})} if acc else None


# ==== one projection per contract ===================================================================================
def _k02(q: Ask) -> Iterator[Record]:
    from brain_nexus.core import content_strategy

    for h in _all(q.c, f"SELECT * FROM context_handoffs WHERE {IN_BRAND} ORDER BY created_at DESC LIMIT :n", **q.p):
        r = Record("K02", f"handoff:{h['task_id']}", h["passport"], h["synthetic"])
        entry = _one(q.c, "SELECT * FROM content_calendar_entries WHERE entry_id::text = :i", i=h["subject_id"]) \
            if h["subject_kind"] == "calendar_entry" else _entry_of(q, h["subject_id"])
        run_id = (entry or {}).get("content_execution_id") if h["subject_kind"] == "calendar_entry" else h["subject_id"]
        r.put("task_id", h["task_id"])
        r.put("version", _one(q.c, "SELECT count(*) AS n FROM context_handoffs WHERE brand_id = :b AND subject_id = :s AND"
                                   " created_at <= CAST(:at AS timestamptz)", b=h["brand_id"], s=h["subject_id"],
                              at=h["created_at"])["n"] or 1)  # type: ignore[index]
        niche = h["niche_id"] or (_one(q.c, "SELECT node_id FROM brand_niche_selections WHERE brand_id = :b AND is_primary AND"
                                            " removed_at IS NULL", b=h["brand_id"]) or {}).get("node_id")
        r.put("niche_id", niche, "no main niche is chosen for this brand")
        r.put("audience", _audience(q, h["brand_id"]), "no audience is described for this brand yet")
        r.put("opportunity_id", _opportunity(q, entry), "the work did not start from a recorded opportunity")
        st = content_strategy.in_force(q.c, q.tenant, h["brand_id"])
        profile = [st["ref"]] if st else [f"memory:{m['item_id']}" for m in _all(
            q.c, "SELECT item_id FROM memory_items m WHERE brand_id = :b AND kind IN ('tone', 'guideline') AND trust = 'trusted'"
                 " AND status IN ('active', 'approved') AND NOT EXISTS (SELECT 1 FROM memory_items n WHERE n.supersedes ="
                 " m.item_id) ORDER BY created_at DESC LIMIT 10", b=h["brand_id"])]
        r.put("brand_profile_ref", profile or None, "the brand has no tone, guideline or approved strategy yet")
        r.put("experiment_refs", _learned(q, run_id))
        r.put("memory_scope", {"read": {k: h[k] for k in ("tenant_id", "brand_id", "property_id")}, "write": []})
        r.put("expiry_at", (_approval(q, h["approval_id"]) or {}).get("expires_at"), "its acceptance has no time limit")
        yield r


CLASS_OF = {"knowledge": "factual", "audience": "factual", "guideline": "procedural", "tone": "procedural",
            "content_history": "experiential", "feedback": "experiential"}


def _k03(q: Ask) -> Iterator[Record]:
    for m in _all(q.c, "SELECT item_id, tenant_id, brand_id, property_id, content, trust, created_at, kind, title, source_ref,"
                       " version, supersedes, status, tags, content_sha256, created_by, confidence, confidence_reason, expires_at,"
                       " retention_rule FROM memory_items WHERE " + IN_BRAND +
                       " ORDER BY created_at DESC LIMIT :n", **q.p):
        r = Record("K03", f"memory:{m['item_id']}", m, False)
        r.put("classification", CLASS_OF.get(m["kind"]), "a free note belongs to no class")
        rev = _one(q.c, "SELECT created_by FROM memory_items WHERE brand_id = :b AND kind = 'feedback' AND supersedes ="
                        " CAST(:i AS uuid) ORDER BY created_at DESC", b=m["brand_id"], i=m["item_id"])
        r.put("owner", (rev or {}).get("created_by"), "nobody has reviewed this entry; its author is known, a reviewer is not")
        r.put("acl", {"read": {k: m[k] for k in ("tenant_id", "brand_id", "property_id")}, "enforced_by": "row security"})
        r.put("confidence", {"level": m["confidence"], "reason": m["confidence_reason"]} if m["confidence"] else None,
              "the person who added it did not say how sure it is")
        r.put("expires_at", m["expires_at"], "it has no end date: it counts until it is replaced or withdrawn")
        r.put("retention_rule", m["retention_rule"], "added before the rule was recorded")
        yield r


def _k04(q: Ask) -> Iterator[Record]:
    from brain_nexus.memory import search

    terms = search.terms_in_force(q.c)
    for run in _runs(q, "W03"):
        outs = [o for _, o, _ in _steps(run)]
        cands = {c["signal_id"]: c for o in outs for c in o.get("candidates") or [] if isinstance(c, dict) and "signal_id" in c}
        doss = {d["dossier_id"]: d for o in outs for d in o.get("dossiers") or []}
        for o in next((x["opportunities"] for x in outs if x.get("opportunities") and "signal_id" in x["opportunities"][0]), []):
            r = Record("K04", f"run:{run['execution_id']}/{o['opportunity_id']}", o, bool(o.get("synthetic", True)))
            c, d = cands.get(o["signal_id"]) or {}, doss.get(o["dossier_id"]) or {}
            _, words = terms.read(search.stems(o["topic"]), search.tokens(o["topic"]))
            r.put("keyword_cluster", sorted(set(words)) or None, "no word group of the platform is about this topic")
            r.put("demand_window", {"from": c["observed_at"], "to": c["expires_at"]} if c.get("observed_at") else None,
                  "the signal is not part of this run's record")
            r.put("sources", {"evidence_refs": d["evidence_refs"], "supporting": d["supporting_sources"],
                              "contradicting": d["contradicting"]} if d else None, "the dossier is not part of this run's record")
            lang = (run.get("objective") or {}).get("language")
            r.put("geo_language", {"language": lang} if lang else None, "the request named neither a language nor a place")
            ev = c.get("evidence") or []
            r.put("momentum", {"observations": len(ev), "observed_at": c.get("observed_at")} if ev else None,
                  "the signal has no counted observations")
            e = _one(q.c, "SELECT angle FROM content_calendar_entries WHERE brand_id = :b AND topic_key = :k AND angle IS NOT NULL"
                          " ORDER BY created_at DESC", b=run["brand_id"], k=_topic_key(o["topic"]))
            r.put("original_value", (e or {}).get("angle"), "nothing was planned from it yet, so no own angle exists")
            props = [run["property_id"]] if run["property_id"] else [x["property_id"] for x in _all(
                q.c, "SELECT property_id FROM properties WHERE brand_id = :b ORDER BY 1", b=run["brand_id"])]
            r.put("target_properties", props or None, "the brand has no property")
            r.put("stream", {"stream": o["stream"], "reason": o.get("stream_reason")} if o.get("stream") else None,
                  "scored before traffic streams were assigned")
            r.put("constraints", {"risk": o["risk"], "claim_status": d.get("claim_status"), "next_action": d.get("next_action")})
            yield r


def _topic_key(topic: str) -> str:
    from brain_nexus.publishing.calendar import topic_key

    return topic_key(topic)


def _k05(q: Ask) -> Iterator[Record]:
    for a in _all(q.c, f"SELECT * FROM media_assets WHERE {IN_BRAND} ORDER BY created_at DESC LIMIT :n", **q.p):
        base = {**a, "info": {"format": a["mime_type"] or a["kind"]},
                "provenance": {"license_status": a["license_status"],
                               "license_evidence_ref": (a["provenance"] or {}).get("license_evidence_ref")}}
        r = Record("K05", f"asset:{a['asset_id']}", base, a["synthetic"])
        k = {"b": a["brand_id"], "s": a["sha256"]}
        link = _one(q.c, "SELECT * FROM provider_request_links WHERE brand_id = :b AND asset_sha256 = :s ORDER BY seq DESC", **k)
        apps = _all(q.c, "SELECT approval_id, property_id, subject_ref FROM approvals WHERE brand_id = :b AND asset_sha256 = :s"
                         " ORDER BY created_at DESC", **k)
        run_id = (link or {}).get("execution_id") or next(
            (x["subject_ref"].split(":")[1] for x in apps if x["subject_ref"].startswith("brain:")), None)
        run = _one(q.c, "SELECT property_id, plan, objective FROM brain_executions WHERE execution_id::text = :e", e=run_id)
        pub = _one(q.c, "SELECT * FROM publication_jobs WHERE brand_id = :b AND asset_sha256 = :s ORDER BY created_at DESC", **k)
        no_run = "the file is not tied to a production run"
        r.put("opportunity_id", _opportunity(q, _entry_of(q, run_id)), "the piece did not start from a recorded opportunity"
              if run else no_run)
        own = _one(q.c, "SELECT property_id FROM media_asset_scopes WHERE asset_id = CAST(:i AS uuid) ORDER BY seq DESC", i=a["asset_id"])
        r.put("property_id", own["property_id"] if own else (run or {}).get("property_id") or next((x["property_id"] for x in apps if x["property_id"]), None),
              "the file belongs to the whole brand" if own or run or apps else no_run)
        r.put("platform_account_id", (pub or {}).get("account_id"), "nothing was prepared for an account with this file")
        r.put("context_version", ((run or {}).get("plan") or {}).get("context_version"), no_run if not run else
              "the run has no pinned context")
        r.put("variant_id", (link or {}).get("brief_id"), "the file was not ordered for a variant")
        parts = _all(q.c, "SELECT DISTINCT role, asset_sha256 FROM provider_request_links WHERE brand_id = :b AND execution_id = :e"
                          " AND asset_sha256 IS NOT NULL ORDER BY 1, 2", b=a["brand_id"], e=run_id) if run_id else []
        r.put("component_ids", [{"role": x["role"], "sha256": x["asset_sha256"]} for x in parts] or None,
              "no parts of this file are recorded")
        r.put("artifact_refs", [f"{a['backend']}:{a['storage_key']}"] + [
            f"{x['provider']}:{x['public_id']}:v{x['version']}" for x in _all(
                q.c, "SELECT provider, public_id, version FROM media_storage_objects WHERE asset_id = CAST(:i AS uuid)"
                     " ORDER BY created_at", i=a["asset_id"])])
        r.put("approval_refs", [x["approval_id"] for x in apps])
        pub = pub if pub and pub["state"] == "PUBLISHED" else None  # only the final receipt makes a publication
        r.put("publication_id", (pub or {}).get("platform_ref"), "it was never published")
        snaps = _all(q.c, "SELECT snapshot_id FROM youtube_analytics_snapshots WHERE brand_id = :b AND video_id = :v ORDER BY"
                          " period_end DESC LIMIT 20", b=a["brand_id"], v=pub["platform_ref"]) if pub and pub["platform_ref"] else []
        r.put("metric_refs", [x["snapshot_id"] for x in snaps])
        yield r


RETRY = ("TRANSIENT", "TIMEOUT")


def _state(run: Row, step: Row | None, started: bool, plan: Row, leased: bool = False) -> str:
    """One RC4 task state from what is stored; the first rule that fits decides."""
    if step is None:
        return ("cancelled" if run["status"] == "CANCELLED" else "running" if started and run["status"] == "RUNNING" else
                "failed" if run["status"] == "FAILED" else "blocked" if run["status"] in ("HELD", "DENIED") else
                "leased" if leased and run["status"] in ("PLANNED", "RUNNING") else "queued")
    code = (step.get("failure") or {}).get("failure_class")
    if step["status"] == "FAILED":
        left = int(step.get("attempt") or 1) < int(plan.get("max_attempts") or 1)
        if code in RETRY:
            return "retry_wait" if left and run["status"] in ("RUNNING", "PLANNED") else "dead_letter"
        return "awaiting_evidence" if code == "MISSING_CONTEXT" else "failed"
    return {"NEEDS_REVIEW": "awaiting_approval", "HELD": "blocked", "COMPLETED": "completed"}.get(step["status"], "running")


def _k06(q: Ask) -> Iterator[Record]:
    left = q.limit
    for run in _all(q.c, f"SELECT * FROM brain_executions WHERE {IN_BRAND} AND plan IS NOT NULL ORDER BY created_at DESC LIMIT :n",
                    **q.p):
        plan = run["plan"] or {}
        done = {s["step_id"]: s for s in run["steps"] or []}
        log = _all(q.c, "SELECT step_id, kind, payload, created_at FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid)"
                        " AND kind IN ('step_started', 'step_leased', 'step') ORDER BY seq", e=run["execution_id"])
        began = {e["step_id"]: e for e in log if e["kind"] == "step_started"}  # the last one of each step
        taken = {e["step_id"]: e for e in log if e["kind"] == "step_leased"}
        entry = _entry_of(q, run["execution_id"]) or (_one(
            q.c, "SELECT * FROM content_calendar_entries WHERE entry_id::text = :i", i=str((run["objective"] or {}).get("entry_id")))
            if (run["objective"] or {}).get("entry_id") else None)
        for p in plan.get("steps") or []:
            if not left:
                return
            left -= 1
            s = done.get(p["step_id"])
            ref = f"{run['execution_id']}:{p['step_id']}"
            r = Record("K06", f"task:{ref}", {
                "task_id": ref, "workflow_version": f"{plan.get('workflow_id')}@{str(plan.get('registry_sha256') or '')[:12]}",
                "role_id": p["role_id"], "worker_id": None, "lease_fence": (s or {}).get("attempt"),
                "context_version": plan.get("context_version")}, run["synthetic"])
            state = _state(run, s, p["step_id"] in began, p, p["step_id"] in taken)
            lease = step_leases.lease([e for e in log if e["step_id"] == p["step_id"]], timeout_s=p["timeout_s"], run_status=run["status"])
            if s is None and lease.state == "expired" and state in ("running", "leased"):  # its worker brought nothing in its time
                state = "retry_wait" if (lease.attempt or 1) < int(p["max_attempts"] or 1) else "dead_letter"
            if s is None and lease.attempt:
                r.found["lease_fence"] = lease.attempt
            r.found["state"] = state
            gone = s is None and lease.state in ("expired", "lost")
            held = {} if gone else began.get(p["step_id"]) or taken.get(p["step_id"]) or {}
            r.put("worker_id", (held.get("payload") or {}).get("worker_id"), "its worker brought no result and lost the step" if gone
                  else "the step was recorded before its worker was kept"
                  if held or s else "no worker has taken it")
            at = held.get("created_at") if s is None else s.get("started_at")
            r.put("lease_until", format_utc(datetime.fromisoformat(at.replace("Z", "+00:00")) + timedelta(seconds=p["timeout_s"]))
                  if state in ("running", "leased") and at else None, "no worker holds this step now")
            r.put("max_attempts", p["max_attempts"])
            r.put("priority", f"P{entry['priority']}" if entry else None, "the work belongs to no calendar entry")
            r.put("dependencies", [f"{run['execution_id']}:{d}" for d in p["depends_on"]])
            r.put("deadline", {"date": entry["planned_date"], "time": entry["slot_local"], "timezone": entry["timezone"]}
                  if entry else None, "the work belongs to no calendar entry")
            r.put("approval_gates", [x for x in (p.get("gate"), (plan.get("approval") or {}).get("level")) if x])
            r.put("input_refs", [f"{run['execution_id']}:{d}@{_sha(done[d].get('output'))}" for d in p["depends_on"] if d in done])
            r.put("output_refs", [f"{ref}@{_sha(s['output'])}"] if s and s.get("output") else [])
            r.put("error_code", ((s or {}).get("failure") or {}).get("failure_class"), "no error is recorded")
            yield r


def _k07(q: Ask) -> Iterator[Record]:
    for a in _all(q.c, f"SELECT * FROM approvals WHERE {IN_BRAND} ORDER BY created_at DESC LIMIT :n", **q.p):
        r = Record("K07", f"approval:{a['approval_id']}", a, a["synthetic"])
        kind, _, rest = a["subject_ref"].partition(":")
        run_id = rest.split(":")[0] if kind == "brain" else None
        run = _one(q.c, "SELECT execution_id, plan, result, steps, spec_workflow_id FROM brain_executions WHERE approval_id ="
                        " CAST(:a AS uuid) OR execution_id::text = :e ORDER BY created_at DESC", a=a["approval_id"], e=run_id)
        res = (run or {}).get("result") or {}
        r.put("proposal", res.get("title") or a["subject_ref"])
        rec = next((o["record"] for _, o, _ in _steps(run) if isinstance(o.get("record"), dict) and "decision" in o["record"]),
                   None) if run else None
        r.put("options", [rec["decision"], *rec["rejected_alternatives"]] if rec else None, "one proposal was made, without options")
        ev = _all(q.c, "SELECT DISTINCT item_ref, claim_support FROM knowledge_references WHERE execution_id = CAST(:e AS uuid)"
                       " ORDER BY 1", e=run["execution_id"]) if run else []
        r.put("evidence_refs", [x["item_ref"] for x in ev])
        need = ((run or {}).get("plan") or {}).get("approval") or {}
        r.put("required_approvals", {"level": need.get("level") or a["level"], "role": need.get("approver_role")})
        sign = _one(q.c, "SELECT created_at FROM approval_signoffs WHERE approval_id = CAST(:a AS uuid) ORDER BY created_at DESC",
                    a=a["approval_id"]) if not a["decided_at"] else None
        r.put("approval_timestamp", a["decided_at"] or (sign or {}).get("created_at"), "nobody has decided yet"
              if a["decision"] == "PENDING" else "decided before the time of a decision was recorded")
        pub = _one(q.c, "SELECT job_id, state, platform_ref FROM publication_jobs WHERE approval_id = CAST(:a AS uuid) ORDER BY"
                        " created_at DESC", a=a["approval_id"])
        old = _one(q.c, "SELECT decision, mode, synthetic FROM publish_records WHERE brand_id = :b AND asset_sha256 = :s ORDER BY"
                        " created_at DESC", b=a["brand_id"], s=a["asset_sha256"]) if a["asset_sha256"] and not pub else None
        r.put("action_result", {"publication_job": pub["job_id"], "state": pub["state"], "platform_ref": pub["platform_ref"]}
              if pub else {"delivery": old["decision"], "mode": old["mode"], "synthetic": old["synthetic"]} if old else
              {"action": "none recorded"})
        yield r


def _k08(q: Ask) -> Iterator[Record]:
    from brain_nexus.agents.central_brain.skills_analytics import METRIC_CATALOG

    left = q.limit
    for run in _runs(q, ("W16", "W17")):
        outs = [o for _, o, _ in _steps(run)]
        access = {(x["platform"], x["channel_id"]): x for o in outs for x in o.get("rows") or []
                  if isinstance(x, dict) and "allowed_sources" in x}
        for f in next((o["facts"] for o in outs if o.get("facts") and isinstance(o["facts"][0], dict)
                       and {"fact_id", "metric", "window_days"} <= set(o["facts"][0])), []):
            if not left:
                return
            left -= 1
            r = Record("K08", f"run:{run['execution_id']}/{f['fact_id']}", f, bool(f.get("synthetic", True)))
            cat = METRIC_CATALOG.get(f["metric"])
            r.put("metric_name", {"name": f["metric"].replace("_", " "), "measures": cat[0], "defined_by": "this system"}
                  if cat else None, "the metric is not in the catalogue")
            acc = access.get((f["platform"], f["channel_id"]))
            r.put("permission", {"access": acc["status"], "may_be_learned_from": acc["memory_eligible"]} if acc else None,
                  "the run kept no access row for this channel")
            r.put("numerator_denominator", {"numerator": f["numerator"], "denominator": f["denominator"]}
                  if f.get("denominator") is not None else None, "the source gave the finished rate only"
                  if f["unit"] in ("percent", "ratio") else "this number is no rate")
            r.put("confidence", {"level": f["confidence"], "reason": f["confidence_reason"]} if f.get("confidence") else None,
                  "the estimate was given without one" if f["measure_class"] == "estimated" else "a reported number is no estimate")
            r.put("coverage", {"days": f["window_days"], "evidence": f["evidence_class"], "missing": f.get("missing_reason")})
            r.put("conversion_event_id", f["record_id"] if f["measure_class"] == "first_party" else None,
                  "the platform reports this number; it is no conversion on the client's own site")
            yield r


def _output_records(q: Ask, contract: str, workflows: tuple[str, ...], fits: Callable[[Row], bool]
                    ) -> Iterator[tuple[Row, Row, Row, Record]]:
    for run in _runs(q, workflows):
        for s, o, p in _steps(run):
            if fits(o):
                yield run, s, p, Record(contract, f"task:{run['execution_id']}:{s['step_id']}", o, run["synthetic"])


def _k09(q: Ask) -> Iterator[Record]:
    for run, _s, p, r in _output_records(q, "K09", ("W21",), lambda o: "release_id" in o and "links" in o):
        r.put("approval_refs", [run["approval_id"]] if run["approval_id"] else [])
        r.put("memory_scope", _get(r.base, "links.memory_scope"), "released before the memory rule was part of a release")
        r.put("worker_limits", {"attempts": p["max_attempts"], "seconds": p["timeout_s"], "units": p["max_units"]} if p else None,
              "the plan of the run is not stored")
        yield r


def _k10(q: Ask) -> Iterator[Record]:
    for run, s, p, r in _output_records(q, "K10", ("W07",), lambda o: "record_id" in o and "passport_update" in o):
        r.put("task_id", f"{run['execution_id']}:{s['step_id']}")
        r.put("time_limit", {"seconds": p["timeout_s"]} if p else None, "the plan of the run is not stored")
        a = _approval(q, run["approval_id"])
        r.put("gate_status", {"checks_passed": all((r.base.get("checks") or {}).values()), "approval": (a or {}).get("decision")})
        r.put("learning_refs", _learned(q, run["execution_id"]))
        yield r


def _k11(q: Ask) -> Iterator[Record]:
    for run, _s, _p, r in _output_records(q, "K11", ("W23",), lambda o: o.get("stage") == "grant" and bool(o.get("grant"))):
        g = r.base["grant"]
        r.put("property_id", run["property_id"], "the grant covers the whole brand")
        r.put("role", "worker")
        r.put("retention_rule", g.get("retention_rule"), "the request did not say how long the data may be kept")
        on = _one(q.c, "SELECT record_id FROM provider_activation_records a WHERE provider_id = :c AND kind = 'GO' AND NOT synthetic"
                       " AND expires_at > now() AND NOT EXISTS (SELECT 1 FROM provider_activation_records r WHERE r.kind = 'REVOKE'"
                       " AND r.provider_id = a.provider_id AND r.seq > a.seq)", c=g["connector_id"])
        r.put("ai_use_allowed", on is not None)
        a = _approval(q, run["approval_id"])
        state = ("revoked" if a and a["decision"] == "REVOKED" else "active" if a and a["decision"] == "GO" and
                 g["decision"] == "PROPOSED" else None)
        r.put("revocation_state", state, "the grant was refused" if g["decision"] == "DENY" else "no person has approved the grant yet")
        yield r


def _k15(q: Ask) -> Iterator[Record]:
    rows = _all(q.c, "SELECT source_id, name, source_type, collector, permission_basis, status, backfill_days, retention_days,"
                     " fetch_interval_minutes, synthetic, level, ai_use FROM knowledge_sources WHERE tenant_id = :t ORDER BY created_at DESC"
                     " LIMIT :n", t=q.tenant, n=q.limit)
    rows += _all(q.c, "SELECT source_id, name, source_type, collector, permission_basis, status, backfill_days, retention_days,"
                      f" fetch_interval_minutes, false AS synthetic, 'brand' AS level, ai_use FROM research_sources WHERE {IN_BRAND}"
                      " ORDER BY created_at DESC LIMIT :n", **q.p)
    for s in rows[:q.limit]:
        manual = s["collector"].startswith("manual") or s["fetch_interval_minutes"] is None
        r = Record("K15", f"source:{s['source_id']}", {
            "connector_id": s["collector"], "provider_category": s["source_type"], "kind": "manual" if manual else "collected",
            "entitlement": s["permission_basis"], "paid": None, "ai_use": s["ai_use"], "admitted_now": s["status"].lower() == "active"}, s["synthetic"])
        r.put("history", {"days_back": s["backfill_days"], "kept_days": s["retention_days"]})
        r.put("cadence", {"minutes": s["fetch_interval_minutes"]} if s["fetch_interval_minutes"] else None,
              "a person adds the data by hand")
        r.put("fallback", "a person enters permitted evidence by hand, with its source and date")
        yield r


def _k16(q: Ask) -> Iterator[Record]:
    for s in _all(q.c, f"SELECT * FROM youtube_analytics_snapshots WHERE {IN_BRAND} ORDER BY created_at DESC LIMIT :n", **q.p):
        r = Record("K16", f"snapshot:{s['snapshot_id']}", {
            "platform": "youtube", "metrics": [{"metric": k, "value": v} for k, v in sorted(s["metrics"].items())]}, s["synthetic"])
        r.put("limit", {"period": [s["period_start"], s["period_end"]], "availability": s["availability"]})
        yield r


STATE_OF = {"OPEN": "open", "ACKED": "acknowledged", "RESOLVED": "resolved"}


def _stopped_automations(q: Ask) -> Iterator[Record]:
    """Mission 45: the incidents of one client: a schedule that the system stopped after repeated failures."""
    for f in _all(q.c, "SELECT f.fire_id, f.tenant_id, f.brand_id, f.schedule_id, f.run_id, f.reason, f.updated_at, f.synthetic,"
                       " s.status, s.status_reason, s.created_by, s.updated_at AS changed_at, r.detail->>'production_run_id' AS production_run_id, x.property_id"
                       " FROM automation_schedule_fires f JOIN automation_schedules s ON s.schedule_id = f.schedule_id"
                       " LEFT JOIN automation_runs r ON r.run_id = f.run_id LEFT JOIN brain_executions x ON"
                       " x.execution_id::text = r.detail->>'production_run_id' WHERE f.escalated AND f.tenant_id = :t AND"
                       " (CAST(:b AS text) IS NULL OR f.brand_id = :b) ORDER BY f.updated_at DESC LIMIT :n", **q.p):
        r = Record("K17", f"stopped:{f['fire_id']}", {
            "incident_id": f["fire_id"], "service_id": f"automation-schedule:{f['schedule_id']}", "kind": "automation_stopped",
            "severity": "SEV2", "owner_role": f["created_by"]}, f["synthetic"])
        still = f["status"] == "paused" and f["status_reason"] == "ESCALATED_CONSECUTIVE_FAILURES"
        r.put("event_id", f"fire:{f['fire_id']}")
        r.put("tenant_id", f["tenant_id"])
        r.put("brand_id", f["brand_id"])
        r.put("property_id", f["property_id"], "the automation works for the whole brand")
        r.put("task_id", f["production_run_id"] or f["run_id"], "the last fire started no run")
        r.put("version", "1")
        r.put("occurred_at", f["updated_at"])
        r.put("evidence_refs", [x for x in (f"fire:{f['fire_id']}", f["run_id"] and f"run:{f['run_id']}") if x])
        r.put("status", "observed")
        r.put("state", "open" if still else "resolved")
        r.put("safe_action", "stopped: the schedule, until a person resumes it")
        r.put("ack_deadline", None, "no time limit is set for a person's answer; the schedule stays stopped")
        yield r


def _k17(q: Ask) -> Iterator[Record]:
    """A client's stopped automations; and the watchdog's own file, which the platform administrator reads."""
    from brain_nexus.core.clients import operator_tenant

    yield from _stopped_automations(q)

    path = os.environ.get("BN_WATCHDOG_STATE", "")
    if q.tenant != operator_tenant() or not path or not Path(path).is_file():
        return
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in db.execute("SELECT i.*, s.ack_timeout_s FROM incidents i JOIN services s USING (service_id)"
                                            " ORDER BY opened_at_ms DESC LIMIT ?", (q.limit,))]
        for i in rows:
            seqs = [dict(e) for e in db.execute("SELECT seq, kind FROM events WHERE instr(payload, ?) > 0 ORDER BY seq",
                                                (i["incident_id"],))]
            frozen = [dict(f) for f in db.execute("SELECT actions FROM freezes WHERE incident_id = ?", (i["incident_id"],))]
            r = Record("K17", f"incident:{i['incident_id']}", i, bool(i["synthetic"]))
            first = next((e["seq"] for e in seqs if e["kind"] == "incident.opened"), None)
            r.put("event_id", f"watchdog:{first}" if first else None, "the journal has no opening entry for this incident")
            r.put("tenant_id", q.tenant)
            for k in ("brand_id", "property_id", "task_id"):
                r.put(k, None, "the service belongs to the whole platform, not to one client's work")
            r.put("version", str(max(1, len(seqs))))
            r.put("occurred_at", _ms(i["opened_at_ms"]))
            r.put("evidence_refs", [f"watchdog:{e['seq']}" for e in seqs])
            r.put("status", "observed")
            r.put("state", "recovering" if i["service_recovered_at_ms"] and i["status"] != "RESOLVED" else STATE_OF[i["status"]])
            r.put("safe_action", "; ".join(sorted({"stopped: " + ", ".join(json.loads(f["actions"])) for f in frozen})) or None,
                  "nothing was stopped because of this incident")
            r.put("ack_deadline", _ms(i["opened_at_ms"] + i["ack_timeout_s"] * 1000))
            yield r
    finally:
        db.close()


HEALTH = {"ACTIVE": "healthy", "NOTICE": "degraded", "BLOCKED_EXPIRED": "expired", "FLAGGED_UNKNOWN": "unknown"}


def _scope(r: Record, run: Row, s: Row, more: str = "") -> None:
    ref = f"{run['execution_id']}:{s['step_id']}"
    r.put("event_id", ref + more)
    r.put("tenant_id", run["tenant_id"])
    r.put("brand_id", run["brand_id"])
    r.put("property_id", run["property_id"], "the run covers the whole brand")
    r.put("task_id", ref)
    r.put("version", str(s.get("attempt") or 1))
    r.put("occurred_at", s.get("created_at"), "the step kept no time")


def _k18(q: Ask) -> Iterator[Record]:
    for run in _runs(q, "W28"):
        given = {a.get("asset_id"): a for v in (run["objective"] or {}).values() if isinstance(v, dict)
                 for a in v.get("assets") or [] if isinstance(a, dict)}
        for s, o, _p in _steps(run):
            for a in [x for x in o.get("rows") or [] if isinstance(x, dict) and "renewal_evidence_ref" in x]:
                r = Record("K18", f"run:{run['execution_id']}/{a['asset_id']}", a, bool(a.get("synthetic", True)))
                _scope(r, run, s, f":{a['asset_id']}")
                known = a["status"] != "FLAGGED_UNKNOWN"
                r.put("evidence_refs", [a["renewal_evidence_ref"]] if a["renewal_evidence_ref"] else [])
                r.put("status", "observed" if known else "unknown")
                r.put("owner_ref", (given.get(a["asset_id"]) or {}).get("owner_role"), "the request named no owner")
                r.put("last_verified_at", s.get("created_at") if known else None, "its state was never known")
                r.put("renewal_status", "pending" if a["renewal_evidence_ref"] else "unknown")
                r.put("health", HEALTH[a["status"]])
                yield r


OUTCOME = {"SUCCEEDED": "success", "FAILED": "failed", "INCOMPLETE": "unknown"}


def _k19(q: Ask) -> Iterator[Record]:
    from brain_nexus.agents.central_brain.usage_meter import price_line

    rates = _all(q.c, "SELECT * FROM usage_rate_cards WHERE tenant_id = :t", t=q.tenant)
    fx = _all(q.c, "SELECT * FROM usage_fx_records WHERE tenant_id = :t", t=q.tenant)
    for u in _all(q.c, "SELECT * FROM usage_records WHERE tenant_id = :t AND (CAST(:b AS text) IS NULL OR brand_id = :b OR brand_id"
                       " IS NULL) ORDER BY created_at DESC, occurred_at DESC LIMIT :n", **q.p):
        r = Record("K19", f"usage:{u['usage_record_id']}", u, u["synthetic"])
        order = _one(q.c, "SELECT * FROM provider_requests WHERE request_id::text = :r OR provider_request_ref = :r ORDER BY"
                          " created_at DESC", r=u["request_id"])
        run = _one(q.c, "SELECT spec_workflow_id FROM brain_executions WHERE execution_id::text = :e", e=u["execution_id"])
        entry = _entry_of(q, u["execution_id"]) if run else None
        priced = price_line(u, rates, fx)
        rate, money = priced["rate"], None if priced["cost"] == "UNKNOWN" else priced["cost"]
        inr = None if priced["cost_inr"] == "UNKNOWN" else priced["cost_inr"]
        why = "; ".join(priced["reasons"]) or "the amount is finer than a millionth"
        billed = _one(q.c, "SELECT entry_id FROM usage_invoice_entries WHERE provider_id = :p AND line_id = :l AND NOT synthetic",
                      p=u["provider_id"], l=u["line_id"])
        currency, version, valued = priced["currency"] if rate else None, f"{rate['rate_card_id']}:v{rate['version']}" if rate else None, None
        fx_ref, micro, micropaisa = (priced["fx"] or {}).get("fx_id"), _micro(money), _micro(inr) * 100 if _micro(inr) is not None else None  # type: ignore[operator]
        if u["source"] == "PROVIDER_GATEWAY" and order is not None:  # the system's own line: what the gateway knows about the order
            first = str(u["line_id"]).split("-")[0] == "order"
            m = _order_cost(q, order) if first else {"class": "unknown", "currency": None, "micro": None, "inr_micropaisa": None,
                                                    "rate_ref": None, "fx_ref": None}
            why = "the cost is known for the whole order; it stands on the order's first line" if not first else (
                "nobody knows yet what this order cost" if m["micro"] is None else "no exchange rate was recorded for that time")
            valued = "reconciled" if m["class"] == "not_charged" else m["class"]
            currency, version, fx_ref, micro, micropaisa = m["currency"], m["rate_ref"], m["fx_ref"], m["micro"], m["inr_micropaisa"]
        r.put("version", "1")
        r.put("evidence_refs", [f"record:{u['record_sha256']}", *([f"request:{order['request_id']}"] if order else [])])
        r.put("status", "unknown" if u["quantity"] is None else "reconciled" if billed else
              "observed" if u["source"] in ("RECORDED_EXPORT", "PROVIDER_GATEWAY") else "estimated")
        no_order = "the line belongs to no order placed by this system"
        r.put("model_or_tool", (order or {}).get("model_id"), "the order names no model" if order else no_order)
        r.put("attempt_id", f"{order['request_id']}:{order['attempts']}" if order else None, no_order)
        r.put("workflow_id", (run or {}).get("spec_workflow_id"), "the line belongs to no stored run")
        r.put("platform", (entry or {}).get("platform"), "the run belongs to no planned publication")
        r.put("quantity_microunits", _micro(u["quantity"]), "the quantity is unknown")
        r.put("native_currency", currency, why)
        r.put("native_cost_microunits", micro, why)
        r.put("inr_cost_micropaisa", micropaisa, why)
        r.put("rate_version", version, "the service stated the cost itself" if valued and micro is not None else why)
        r.put("fx_ref", fx_ref, "no conversion was needed" if micropaisa is not None else why)
        r.put("outcome", OUTCOME[u["outcome"]])
        r.put("provider_account_ref", u["provider_account_ref"], "the line did not name the account at the provider")
        r.put("valuation", valued or ("unknown" if money is None else "reconciled" if billed else "estimated"))
        yield r


def _order_cost(q: Ask, order: Row) -> dict[str, Any]:
    from brain_nexus.core.commercial import orders

    key = order["idempotency_key"]
    locks = {x["kind"]: x for x in _all(q.c, "SELECT * FROM usage_price_locks WHERE tenant_id = :t AND request_id = CAST(:r AS uuid)",
                                        t=q.tenant, r=order["request_id"])}
    return orders.money(*orders.cost(order, orders.staging_of(q.c, q.tenant, [key]).get(key)), locks)


def _k20(q: Ask) -> Iterator[Record]:
    for e in _all(q.c, f"SELECT * FROM credit_ledger_entries WHERE {IN_BRAND} ORDER BY created_at DESC LIMIT :n", **q.p):
        r = Record("K20", f"credit:{e['transaction_id']}", e, e["synthetic"])
        hold = _one(q.c, "SELECT amount_microcredits, price_version FROM credit_reservations WHERE reservation_id = CAST(:r AS uuid)",
                    r=e["reservation_id"]) if e["reservation_id"] else None
        run = _one(q.c, "SELECT approval_id FROM brain_executions WHERE execution_id = CAST(:x AS uuid)", x=e["execution_id"]) \
            if e["execution_id"] else None
        pol = _one(q.c, "SELECT version, policy_sha256 FROM policy_versions WHERE brand_id = :b AND created_at <= CAST(:at AS"
                        " timestamptz) ORDER BY version DESC", b=e["brand_id"], at=e["created_at"])
        r.put("version", "1")
        r.put("evidence_refs", [x for x in (e["reservation_id"] and f"reservation:{e['reservation_id']}",
                                            e["execution_id"] and f"run:{e['execution_id']}") if x])
        r.put("status", "observed")
        r.put("policy_version", f"v{pol['version']}:{pol['policy_sha256']}" if pol else None, "the brand has no policy version of its own")
        r.put("approval_ref", (run or {}).get("approval_id"), "the entry belongs to no approved run")
        version = (hold or {}).get("price_version")
        r.put("price_version", f"v{version}" if version else None, "the entry states an amount that a person or a plan set, not a price")
        r.put("reservation_microcredits", (hold or {}).get("amount_microcredits"), "a grant holds nothing back")
        yield r


LIFE = {"onboarding": "draft", "active": "active", "suspended": "suspended", "archived": "expired"}


def _k21(q: Ask) -> Iterator[Record]:
    e = _one(q.c, "SELECT * FROM client_entitlements WHERE tenant_id = :t", t=q.tenant)
    if e is None:
        return
    r = Record("K21", f"entitlement:{q.tenant}", e, False)
    plan = _one(q.c, "SELECT version, entitlements FROM subscription_plans WHERE plan_id = :p", p=e["plan_id"]) if e["plan_id"] else None
    life = _all(q.c, "SELECT event_id, to_status, created_at FROM tenant_lifecycle_events WHERE tenant_id = :t ORDER BY created_at",
                t=q.tenant)
    ten = _one(q.c, "SELECT status FROM tenants WHERE tenant_id = :t", t=q.tenant) or {}
    sub = _one(q.c, "SELECT * FROM client_subscriptions WHERE tenant_id = :t ORDER BY created_at DESC", t=q.tenant) or {}
    steps = _all(q.c, "SELECT seq FROM client_subscription_events WHERE tenant_id = :t AND subscription_id = CAST(:s AS uuid)"
                      " ORDER BY seq", t=q.tenant, s=str(sub["subscription_id"])) if sub else []
    paid = _one(q.c, "SELECT ev.event_id FROM payment_events ev JOIN payment_intents p ON p.tenant_id = ev.tenant_id AND p.gateway ="
                     " ev.gateway AND p.gateway_ref = ev.gateway_ref JOIN client_invoices i ON i.tenant_id = p.tenant_id AND i.invoice_id"
                     " = p.invoice_id WHERE ev.tenant_id = :t AND i.subscription_id = CAST(:s AS uuid) AND p.state = 'succeeded' ORDER BY ev.received_at DESC",
                t=q.tenant, s=str(sub["subscription_id"])) if sub else None
    none = "the client has no subscription" if not sub else "the subscription has not started"
    r.put("event_id", f"{q.tenant}:v{e['version']}")
    r.put("evidence_refs", [f"lifecycle:{x['event_id']}" for x in life] + [f"subscription:{x['seq']}" for x in steps])
    r.put("status", "observed")
    r.put("plan_version", f"v{sub['plan_version']}" if sub else f"v{plan['version']}" if plan else None, "no plan is assigned to the client")
    r.put("state", sub.get("state") or LIFE.get(str(ten.get("status")).lower()), "the client's state has no counterpart in the contract")
    r.put("valid_until", sub.get("period_end"), none)
    r.put("payment_verification_ref", f"simulated:{paid['event_id']}" if paid else None, "nothing was paid; payments are simulated only")
    on = {**((plan or {}).get("entitlements") or {}), **(e["overrides"] or {})}
    r.put("feature_ids", sorted(k for k, v in on.items() if v))
    r.put("valid_from", sub.get("period_start") or next((x["created_at"] for x in life if str(x["to_status"]).lower() == "active"), None),
          "the client was never activated, or before activations were recorded")
    r.put("checkout_enabled", False)
    yield r


ROLE = {"client_viewer": "viewer", "viewer": "viewer", "sandbox_approver": "approver", "tenant_admin": "client_admin"}


def _k22(q: Ask) -> Iterator[Record]:
    for m in _all(q.c, "SELECT * FROM tenant_memberships WHERE tenant_id = :t AND (CAST(:b AS text) IS NULL OR brand_id = :b OR"
                       " brand_id IS NULL) ORDER BY created_at DESC LIMIT :n", **q.p):
        r = Record("K22", f"membership:{m['membership_id']}", m, False)
        inv = _one(q.c, "SELECT invitation_id FROM client_invitations WHERE tenant_id = :t AND accepted_user_id = CAST(:u AS uuid)"
                        " ORDER BY accepted_at DESC", t=q.tenant, u=m["user_id"])
        team = _one(q.c, "SELECT access_mode, include_new_brands, access_expires_at, version FROM client_team_members WHERE tenant_id = :t"
                         " AND actor_id = :a", t=q.tenant, a=m["actor_id"]) or {}
        given = _all(q.c, "SELECT brand_id, property_id FROM member_access_grants WHERE tenant_id = :t AND actor_id = :a AND revoked_at IS NULL"
                          " AND (expires_at IS NULL OR expires_at > now()) ORDER BY brand_id, property_id NULLS FIRST",
                     t=q.tenant, a=m["actor_id"]) if team.get("access_mode") == "selected" else [m]
        r.put("version", "1")
        r.put("evidence_refs", [f"invitation:{inv['invitation_id']}"] if inv else [])
        r.put("status", "observed")
        r.put("brand_ids", sorted({g["brand_id"] for g in given if g["brand_id"]}))
        r.put("property_ids", sorted({g["property_id"] for g in given if g["property_id"]}))
        r.put("expires_at", team.get("access_expires_at"), "it has no end date; an administrator ends it")
        r.put("future_policy_ref", f"team-entry:{m['actor_id']}@v{team['version']}" if team else None, "this person is not in the client's team list")
        r.put("role", next((ROLE[x] for x in ("tenant_admin", "sandbox_approver", "viewer", "client_viewer") if x in m["roles"]), None),
              "the person works inside the team; the contract lists client roles only")
        r.put("revoked", not m["active"])
        r.put("future_brands", bool(team["include_new_brands"]) if team else m["brand_id"] is None)
        r.put("grant_approval_ref", f"invitation:{inv['invitation_id']}" if inv else None,
              "an administrator granted it directly, without an invitation")
        yield r


COUNTS = (  # metric, unit, table, condition
    ("content_waiting_for_approval", "items", "content_index", "status = 'awaiting_approval'"),
    ("content_all", "items", "content_index", "true"),
    ("approvals_open", "decisions", "approvals", "decision = 'PENDING' AND invalidated_at IS NULL"),
    ("runs_failed", "runs", "brain_executions", "status = 'FAILED'"),
    ("publications_confirmed", "publications", "publication_jobs", "state = 'PUBLISHED'"))


def _k23(q: Ask) -> Iterator[Record]:
    from brain_nexus.core.clients import operator_tenant

    now = format_utc(datetime.now(timezone.utc))

    def rec(view: str, metric: str, unit: str, value: float | None, table: str, seen: str | None, why: str = "") -> Record:
        r = Record("K23", f"view:{view}/{metric}", {"checked_at": now}, False)
        r.put("event_id", f"{view}:{metric}:{now}")
        r.put("tenant_id", q.tenant)
        r.put("brand_id", q.brand, "the number covers every brand")
        r.put("version", VERSION)
        r.put("evidence_refs", [table])
        r.put("status", "unknown" if value is None else "observed")
        r.put("view", view)
        r.put("metric_id", metric)
        r.put("value", value, why)
        r.put("unit", unit)
        r.put("availability", "unavailable" if value is None else "derived")
        r.put("observed_at", seen, why or "nothing was observed yet")
        r.put("scope_ids", [x for x in (q.tenant, q.brand) if x])
        return r

    for metric, unit, table, cond in COUNTS[:q.limit]:
        n = q.c.execute(text(f"SELECT count(*) FROM {table} WHERE {IN_BRAND} AND {cond}"), {"t": q.tenant, "b": q.brand}).scalar()
        yield rec("brand" if q.brand else "client", metric, unit, int(n or 0), table, now)
    if q.tenant == operator_tenant():
        from brain_nexus.sandbox.watchdog_router import read_watchdog_state

        w = read_watchdog_state(os.environ.get("BN_WATCHDOG_STATE"))
        known = w["status"] in ("OK", "STALE")
        for metric, key in (("incidents_open", "open_incidents"), ("services_watched", "services"), ("freezes_active", "active_freezes")):
            yield rec("guardian", metric, "count", len(w.get(key) or []) if known else None, "watchdog", w.get("last_activity_at"),
                      "" if known else w["reason"])


def _k24(q: Ask) -> Iterator[Record]:
    m = q.manifest or {}
    for run, s, _p, r in _output_records(q, "K24", ("W25",), lambda o: o.get("workflow") == "W25"):
        _scope(r, run, s)
        rows = [x for x in r.base.get("rows") or [] if isinstance(x, dict)]
        ask = next((x for x in rows if "required_approvals" in x), {})
        a = _approval(q, run["approval_id"])
        other = "this step of the record asks for no decision; the last one does"
        no_man = "no release manifest is stored with this installation"
        r.put("evidence_refs", [x for x in (r.base.get("prior_sha256"), r.base.get("sha256")) if x])
        r.put("release_sha", (m.get("source") or {}).get("commit"), no_man)
        r.put("gate_id", ", ".join(x["gate"] for x in ask.get("required_approvals") or []) or None, other)
        r.put("test_ids", m.get("tests") or None, no_man if not m else "the manifest names no test report")
        r.put("approver_ref", (a or {}).get("approver_id"), "nobody has decided")
        r.put("decision", {"NO_GO": "no_go"}.get(str(ask.get("recommendation")), "held"))
        r.put("actual_stage", {"production": "production", "staging": "staging"}.get(q.env, "sandbox"))
        r.put("rollback_ref", ask.get("rollback_ref"), "the request names no way back" if ask else other)
        r.put("asset_hash", m.get("manifest_sha256"), no_man)
        r.put("approval_ref", run["approval_id"], "no approval was asked for")
        lim = _one(q.c, "SELECT limit_id FROM spend_limits WHERE tenant_id = :t AND decision = 'APPROVED' AND expires_at > now()"
                        " ORDER BY expires_at DESC", t=run["tenant_id"])
        r.put("spend_limit_ref", (lim or {}).get("limit_id"), "no spending limit is approved for the client")
        yield r


PROJECTIONS: dict[str, Callable[[Ask], Iterator[Record]]] = {
    "K02": _k02, "K03": _k03, "K04": _k04, "K05": _k05, "K06": _k06, "K07": _k07, "K08": _k08, "K09": _k09, "K10": _k10,
    "K11": _k11, "K15": _k15, "K16": _k16, "K17": _k17, "K18": _k18, "K19": _k19, "K20": _k20, "K21": _k21, "K22": _k22,
    "K23": _k23, "K24": _k24}


def records(conn: Connection, tenant: str, brand: str | None, contract: str, *, limit: int = 20, env: str = "sandbox",
            manifest: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The newest stored records of one contract, complete. ``conn`` is already scoped to the tenant (and brand)."""
    out: list[dict[str, Any]] = []
    for r in PROJECTIONS[contract](Ask(conn, tenant, brand, max(1, min(limit, 100)), env, manifest)):
        out.append(r.out())
        if len(out) >= limit:
            break
    return out


__all__ = ["NO_SOURCE", "PROJECTIONS", "SOURCES", "VERSION", "Record", "records"]
