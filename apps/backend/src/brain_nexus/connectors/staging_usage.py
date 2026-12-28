"""Isolated staging-evaluation usage accounting (batch 6 lane A; sandbox, pre-T00). Authorizes nothing by itself.

Purpose ``staging_evaluation`` only. This is NOT commercial billing (billing stays OFF): every record carries
``billing_scope = 'NON_BILLABLE'`` (DB CHECK) and nothing here produces an invoice, a customer charge or a credit.

What this module adds on top of the hardened gateway (``provider_gateway.py``, ADR-0017 order unchanged):

* **Authorization gate** (``authorization_problem``), evaluated by the gateway for every *real* provider request,
  after the existing real-mode gate and before the adapter is built. First failure wins, structured reason:
  ``STAGING_SHUTDOWN`` (env ``BN_STAGING_EVAL_SHUTDOWN=1`` or the tenant's latest control row is SHUTDOWN),
  ``PROVIDER_NOT_ALLOWLISTED`` (not in ``ALLOWED_PROVIDERS``), ``HUMAN_AUTHORIZATION_MISSING`` (no active,
  unexpired, non-synthetic AUTHORIZE row by a named human), ``BILLING_APPROVAL_NOT_INDEPENDENT`` (the
  ``spend_limits`` billing approver is the human authorizer or the requester), ``MODEL_NOT_ALLOWLISTED``.
* **Append-only usage records** (``record``): RESERVED (estimate) -> SETTLED (provider-reported tokens, cost,
  ``variance = cost - estimate``) | RELEASED | UNCERTAIN -> RECONCILED. Corrections are new CORRECTION rows that
  reference the corrected row (``correct``); the app role has no UPDATE/DELETE grant and triggers refuse both.
* **Emergency shutdown** (``shutdown`` / ``resume``): append-only control rows, audited; the gateway checks it
  before the reservation and again before every attempt, so it denies immediately. Anyone in the tenant may stop;
  only a named human with an authorizer role may resume.
* **Readiness** (``readiness``): the structured list of what is missing before a first real call (used by
  ``scripts/provider_smoke.py --live``). Never makes a call.
* **Summary** (``summary``): read model for W29 (``usage_pipeline``), labelled NON_BILLABLE.

Roles: ``AUTHORIZER_ROLES`` is a PROPOSED default (owner decision pending); ``billing_approver`` stays the only
role that approves spend limits (``spend_limits``) and reconciles.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.redaction import secret_kinds

PURPOSE = "staging_evaluation"
BILLING_SCOPE = "NON_BILLABLE"
SHUTDOWN_ENV = "BN_STAGING_EVAL_SHUTDOWN"
# Providers a staging evaluation may ever target (code allow-list; the DB authorization narrows it to models).
# 2026-12-21 office HeyGen lane: heygen (P06 SCOPE_AFTER_APPROVAL) added so a named human CAN authorize a bounded
# HeyGen staging evaluation; nothing is authorized by this line (DB authorization + activation records still required).
# Mission 39 lane E: elevenlabs (P07 SCOPE_AFTER_APPROVAL) on the same terms: allow-listed for a named-human
# authorization only; nothing is authorized by this line.
# Mission 41 lane B: cloudinary (operator OP-12, the managed media store) on the same terms: a named human may record
# its activation; nothing is authorized by this line (activation records + the owner-verified store config required).
ALLOWED_PROVIDERS = frozenset({"openai", "heygen", "elevenlabs", "cloudinary"})
# PROPOSED (owner decision pending): who may write a staging-evaluation authorization or resume after shutdown.
AUTHORIZER_ROLES = frozenset({"account_owner"})
# PROPOSAL ONLY, never read by any gate: the initial staging cap the owner may approve. The approved cap is 0.
PROPOSED_INITIAL_CAP_USD = "5.00"
RECORD_KINDS = ("RESERVED", "SETTLED", "RELEASED", "UNCERTAIN", "RECONCILED", "CORRECTION")


class StagingUsageError(PermissionError):
    """Structured refusal of a staging-usage write (``code`` is stable)."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def env_shutdown(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return env.get(SHUTDOWN_ENV) == "1"


# ---- reads ------------------------------------------------------------------------------------------------------
def shutdown_active(conn: Connection, tenant_id: str, environ: Mapping[str, str] | None = None) -> str | None:
    """``"env"`` / ``"tenant"`` when an emergency shutdown is in force, else None."""
    if env_shutdown(environ):
        return "env"
    row = conn.execute(text("SELECT action FROM staging_eval_controls WHERE tenant_id=:t ORDER BY seq DESC LIMIT 1"),
                       {"t": tenant_id}).first()
    return "tenant" if row is not None and row[0] == "SHUTDOWN" else None


def active_authorization(conn: Connection, tenant_id: str, provider_id: str) -> dict | None:
    """The latest authorization row for (tenant, provider) if it is an unexpired, non-synthetic human AUTHORIZE."""
    row = conn.execute(
        text("SELECT seq, action, allowed_models, authorized_by, authorizer_human, evidence_ref, expires_at,"
             " synthetic, expires_at > now() AS live FROM staging_eval_authorizations"
             " WHERE tenant_id=:t AND provider_id=:p AND purpose=:u ORDER BY seq DESC LIMIT 1"),
        {"t": tenant_id, "p": provider_id, "u": PURPOSE}).mappings().first()
    if row is None or row["action"] != "AUTHORIZE" or not row["live"] or row["synthetic"] \
            or not row["authorizer_human"]:
        return None
    return dict(row)


def authorization_problem(conn: Connection, tenant_id: str, provider_id: str, model_id: str | None,
                          limit: Mapping[str, Any] | None, environ: Mapping[str, str] | None = None) -> str | None:
    """None only when the staging-evaluation authorization holds for this real request (fail closed)."""
    if shutdown_active(conn, tenant_id, environ):
        return "STAGING_SHUTDOWN"
    if provider_id not in ALLOWED_PROVIDERS:
        return "PROVIDER_NOT_ALLOWLISTED"
    auth = active_authorization(conn, tenant_id, provider_id)
    if auth is None:
        return "HUMAN_AUTHORIZATION_MISSING"
    approver = (limit or {}).get("approved_by")
    if not approver or approver == auth["authorized_by"] or approver == (limit or {}).get("requested_by"):
        return "BILLING_APPROVAL_NOT_INDEPENDENT"
    if not model_id or model_id not in (auth["allowed_models"] or []):
        return "MODEL_NOT_ALLOWLISTED"
    return None


def readiness(conn: Connection, tenant_id: str, provider_id: str, model_ids: list[str | None],
              limit: Mapping[str, Any] | None, environ: Mapping[str, str] | None = None) -> list[dict[str, str]]:
    """Every missing pre-condition (not only the first) as ``{"code", "detail"}``. Empty list = ready."""
    out: list[dict[str, str]] = []

    def miss(code: str, detail: str) -> None:
        out.append({"code": code, "detail": detail})

    if (s := shutdown_active(conn, tenant_id, environ)) is not None:
        miss("STAGING_SHUTDOWN", f"emergency shutdown in force ({s})")
    if provider_id not in ALLOWED_PROVIDERS:
        miss("PROVIDER_NOT_ALLOWLISTED", f"{provider_id} is not a staging-evaluation provider")
    if limit is None or int(limit.get("max_microcredits") or 0) <= 0:
        miss("BILLING_APPROVAL_MISSING", "no APPROVED spend limit > 0 by an independent billing_approver")
    elif limit.get("purpose") != PURPOSE or any(limit.get(k) is None for k in (
            "per_request_max_microcredits", "per_run_max_microcredits", "daily_max_microcredits")):
        miss("STAGED_LIMITS_MISSING", "approved limit lacks purpose staging_evaluation or per-request/run/daily limits")
    auth = active_authorization(conn, tenant_id, provider_id)
    if auth is None:
        miss("HUMAN_AUTHORIZATION_MISSING", "no active named-human staging_evaluation authorization record")
    else:
        approver = (limit or {}).get("approved_by")
        if limit is not None and (not approver or approver == auth["authorized_by"]
                                  or approver == limit.get("requested_by")):
            miss("BILLING_APPROVAL_NOT_INDEPENDENT", "billing approver must differ from the authorizer and requester")
        for m in model_ids:
            if not m or m not in (auth["allowed_models"] or []):
                miss("MODEL_NOT_ALLOWLISTED", f"model {m or '(unrouted)'} is not in the authorization allow-list")
    return out


# ---- writes (caller's transaction) -------------------------------------------------------------------------------
@dataclass(frozen=True)
class UsageEvent:
    kind: str
    request_key: str
    provider_id: str
    actor_id: str
    synthetic: bool
    brand_id: str | None = None
    model_id: str | None = None
    run_id: str | None = None
    request_id: uuid.UUID | None = None
    reservation_id: uuid.UUID | None = None
    estimate_microcredits: int | None = None
    input_units: int | None = None
    output_units: int | None = None
    cost_microcredits: int | None = None
    cost_status: str | None = None
    charge_status: str | None = None
    variance_microcredits: int | None = None
    reason: str | None = None
    evidence_ref: str | None = None
    corrects_seq: int | None = None


_COLS = ("kind", "request_key", "provider_id", "actor_id", "synthetic", "brand_id", "model_id", "run_id",
         "request_id", "reservation_id", "estimate_microcredits", "input_units", "output_units", "cost_microcredits",
         "cost_status", "charge_status", "variance_microcredits", "reason", "evidence_ref", "corrects_seq")


def record(conn: Connection, tenant_id: str, ev: UsageEvent) -> int | None:
    """Append one usage row. A repeat of the same (request, kind) is a no-op (returns None), never a second row."""
    if ev.kind not in RECORD_KINDS:
        raise StagingUsageError("INVALID_KIND", "unknown usage record kind")
    vals = {c: getattr(ev, c) for c in _COLS}
    row = conn.execute(
        text(f"INSERT INTO staging_usage_records (tenant_id, purpose, {', '.join(_COLS)})"
             f" VALUES (:tenant_id, :purpose, {', '.join(':' + c for c in _COLS)})"
             " ON CONFLICT (tenant_id, request_key, kind) WHERE kind <> 'CORRECTION' DO NOTHING RETURNING seq"),
        {"tenant_id": tenant_id, "purpose": PURPOSE, **vals}).first()
    return int(row[0]) if row else None


def _audit(conn: Connection, settings: Any, p: Any, event_type: str, key: str, status: Any, detail: dict) -> None:
    from brain_nexus.core import audit

    s = p.scope
    env = audit.audit_envelope(tenant_id=s.tenant_id, brand_id=s.brand_id, property_id=s.property_id,
                               actor_id=p.actor_id, event_type=event_type, task_id="n/a", correlation_id=key,
                               idempotency_key=key, payload_ref=f"staging_usage:{key}", status=status)
    audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, detail)


def _clean_ref(v: str | None, what: str) -> str:
    if not v or not v.strip() or len(v) > 300 or secret_kinds(v):
        raise StagingUsageError("EVIDENCE_REQUIRED", f"a non-secret {what} (1..300 chars) is required")
    return v.strip()


def authorize(db: Any, settings: Any, p: Any, *, provider_id: str, allowed_models: list[str], expires_at: datetime,
              evidence_ref: str) -> int:
    """Append a named-human AUTHORIZE record. Refused unless ``p`` is human with an authorizer role."""
    from brain_nexus.core.contracts import EventStatus

    if not p.human or not (AUTHORIZER_ROLES & set(p.roles)):
        raise StagingUsageError("NOT_AUTHORIZED", "a named human with an authorizer role is required")
    if provider_id not in ALLOWED_PROVIDERS:
        raise StagingUsageError("PROVIDER_NOT_ALLOWLISTED", "provider is not a staging-evaluation provider")
    models = sorted({m for m in allowed_models if m and m.strip()})
    if not models:
        raise StagingUsageError("MODEL_NOT_ALLOWLISTED", "at least one model id is required")
    ref = _clean_ref(evidence_ref, "evidence reference")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = conn.execute(
            text("INSERT INTO staging_eval_authorizations (tenant_id, provider_id, action, purpose, allowed_models,"
                 " authorized_by, authorizer_human, evidence_ref, expires_at, synthetic)"
                 " VALUES (:t, :p, 'AUTHORIZE', :u, :m, :a, true, :e, :x, false) RETURNING seq"),
            {"t": p.scope.tenant_id, "p": provider_id, "u": PURPOSE, "m": models, "a": p.actor_id, "e": ref,
             "x": expires_at}).scalar_one()
        _audit(conn, settings, p, "staging_eval.authorized", f"staging-auth:{seq}", EventStatus.accepted,
               {"provider_id": provider_id, "allowed_models": models, "evidence_ref": ref,
                "expires_at": expires_at.isoformat(), "purpose": PURPOSE})
    return int(seq)


def revoke(db: Any, settings: Any, p: Any, *, provider_id: str, reason: str) -> int:
    """Append a REVOKE record (any authenticated principal of the tenant; stopping is always allowed)."""
    from brain_nexus.core.contracts import EventStatus

    ref = _clean_ref(reason, "reason")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = conn.execute(
            text("INSERT INTO staging_eval_authorizations (tenant_id, provider_id, action, purpose, authorized_by,"
                 " authorizer_human, evidence_ref, synthetic) VALUES (:t, :p, 'REVOKE', :u, :a, :h, :e, false)"
                 " RETURNING seq"),
            {"t": p.scope.tenant_id, "p": provider_id, "u": PURPOSE, "a": p.actor_id, "h": bool(p.human),
             "e": ref}).scalar_one()
        _audit(conn, settings, p, "staging_eval.revoked", f"staging-auth:{seq}", EventStatus.accepted,
               {"provider_id": provider_id, "reason": ref})
    return int(seq)


def shutdown(db: Any, settings: Any, p: Any, *, reason: str) -> int:
    """Emergency stop for the tenant's staging evaluation. Effective for the next gateway check (before the
    reservation and before every attempt). Any authenticated principal of the tenant may stop; audited."""
    from brain_nexus.core.contracts import EventStatus

    why = _clean_ref(reason, "reason")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = conn.execute(
            text("INSERT INTO staging_eval_controls (tenant_id, action, actor_id, actor_human, reason)"
                 " VALUES (:t, 'SHUTDOWN', :a, :h, :r) RETURNING seq"),
            {"t": p.scope.tenant_id, "a": p.actor_id, "h": bool(p.human), "r": why}).scalar_one()
        _audit(conn, settings, p, "staging_eval.shutdown", f"staging-control:{seq}", EventStatus.accepted,
               {"reason": why, "actor_human": bool(p.human)})
    return int(seq)


def resume(db: Any, settings: Any, p: Any, *, reason: str) -> int:
    """Lift a shutdown. Only a named human with an authorizer role or ``billing_approver``; audited."""
    from brain_nexus.core.contracts import EventStatus

    if not p.human or not ((AUTHORIZER_ROLES | {"billing_approver"}) & set(p.roles)):
        with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            _audit(conn, settings, p, "staging_eval.resume_denied", f"staging-resume:{p.actor_id}",
                   EventStatus.rejected, {"reason": "NOT_AUTHORIZED"})
        raise StagingUsageError("NOT_AUTHORIZED", "resume requires a named human authorizer or billing_approver")
    why = _clean_ref(reason, "reason")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = conn.execute(
            text("INSERT INTO staging_eval_controls (tenant_id, action, actor_id, actor_human, reason)"
                 " VALUES (:t, 'RESUME', :a, true, :r) RETURNING seq"),
            {"t": p.scope.tenant_id, "a": p.actor_id, "r": why}).scalar_one()
        _audit(conn, settings, p, "staging_eval.resumed", f"staging-control:{seq}", EventStatus.accepted,
               {"reason": why})
    return int(seq)


def correct(db: Any, settings: Any, p: Any, *, corrects_seq: int, cost_microcredits: int | None,
            input_units: int | None = None, output_units: int | None = None, reason: str,
            evidence_ref: str) -> int:
    """Append a CORRECTION row for an existing record (never an UPDATE). ``billing_approver`` only, with evidence;
    the requester of the original request can never correct it (R16-02)."""
    from brain_nexus.core.contracts import EventStatus
    from brain_nexus.core.separation import is_same_person

    if "billing_approver" not in p.roles:
        raise StagingUsageError("NOT_AUTHORIZED", "corrections require the billing_approver role")
    ref = _clean_ref(evidence_ref, "evidence reference")
    why = _clean_ref(reason, "reason")
    if cost_microcredits is not None and cost_microcredits < 0:
        raise StagingUsageError("INVALID_COST", "cost cannot be negative")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        orig = conn.execute(text("SELECT * FROM staging_usage_records WHERE seq=:s"), {"s": corrects_seq}) \
            .mappings().first()
        if orig is None:
            raise StagingUsageError("NOT_FOUND", "no usage record with this seq in the tenant")
        reserved = conn.execute(text("SELECT actor_id FROM staging_usage_records WHERE tenant_id=:t AND"
                                     " request_key=:k AND kind='RESERVED'"),
                                {"t": p.scope.tenant_id, "k": orig["request_key"]}).first()
        if reserved is not None and is_same_person(conn, p.scope.tenant_id, p, reserved[0]):
            raise StagingUsageError("SELF_APPROVAL", "the requester cannot correct its own usage (R16-02)")
        variance = None
        if cost_microcredits is not None and orig["estimate_microcredits"] is not None:
            variance = cost_microcredits - int(orig["estimate_microcredits"])
        seq = record(conn, p.scope.tenant_id, UsageEvent(
            kind="CORRECTION", request_key=orig["request_key"], provider_id=orig["provider_id"], actor_id=p.actor_id,
            synthetic=bool(orig["synthetic"]), brand_id=orig["brand_id"], model_id=orig["model_id"],
            run_id=orig["run_id"], request_id=orig["request_id"], reservation_id=orig["reservation_id"],
            estimate_microcredits=orig["estimate_microcredits"], input_units=input_units, output_units=output_units,
            cost_microcredits=cost_microcredits, cost_status="KNOWN" if cost_microcredits is not None else None,
            variance_microcredits=variance, reason=why, evidence_ref=ref, corrects_seq=corrects_seq))
        assert seq is not None
        _audit(conn, settings, p, "staging_usage.corrected", f"staging-usage:{seq}", EventStatus.accepted,
               {"corrects_seq": corrects_seq, "cost_microcredits": cost_microcredits, "evidence_ref": ref})
    return seq


# ---- read model (W29) ------------------------------------------------------------------------------------------
def effective_rows(rows: list[dict]) -> list[dict]:
    """Per request: the latest CORRECTION supersedes the latest RECONCILED/SETTLED cost (originals stay)."""
    by_key: dict[str, dict] = {}
    for r in sorted(rows, key=lambda x: x["seq"]):
        k = r["request_key"]
        cur = by_key.setdefault(k, {"request_key": k, "provider_id": r["provider_id"], "model_id": r["model_id"],
                                    "run_id": r["run_id"], "brand_id": r["brand_id"], "state": None,
                                    "estimate_microcredits": None, "cost_microcredits": None, "input_units": None,
                                    "output_units": None, "variance_microcredits": None, "corrected": False,
                                    "synthetic": bool(r["synthetic"])})
        if r["kind"] == "RESERVED":
            cur["estimate_microcredits"] = r["estimate_microcredits"]
            cur["state"] = cur["state"] or "RESERVED"
            continue
        if r["kind"] == "CORRECTION":
            cur["corrected"] = True
        else:
            cur["state"] = r["kind"]
        if r["kind"] == "RELEASED":
            cur["cost_microcredits"], cur["variance_microcredits"] = 0, None
            continue
        for f in ("cost_microcredits", "input_units", "output_units", "variance_microcredits"):
            if r.get(f) is not None:
                cur[f] = r[f]
    return list(by_key.values())


def summary(conn: Connection, tenant_id: str, brand_id: str | None, start: str, end: str) -> dict[str, Any]:
    """NON_BILLABLE staging usage of the window (brand + tenant-level rows). Read-only."""
    rows = [dict(r) for r in conn.execute(
        text("SELECT seq, kind, request_key, provider_id, model_id, run_id, brand_id, estimate_microcredits,"
             " input_units, output_units, cost_microcredits, variance_microcredits, synthetic"
             " FROM staging_usage_records WHERE tenant_id=:t AND (brand_id=:b OR brand_id IS NULL)"
             " AND created_at >= CAST(:s AS timestamptz) AND created_at < CAST(:e AS timestamptz)"
             " ORDER BY seq LIMIT 5000"),
        {"t": tenant_id, "b": brand_id, "s": start, "e": end}).mappings()]
    eff = effective_rows(rows)
    known = [e["cost_microcredits"] for e in eff if e["cost_microcredits"] is not None]
    uncertain = [e["request_key"] for e in eff if e["state"] == "UNCERTAIN"]
    return {
        "purpose": PURPOSE, "billing_scope": BILLING_SCOPE, "commercial_billing": "OFF",
        "requests": len(eff), "records": len(rows),
        "settled_cost_microcredits": sum(known),
        "reserved_open_microcredits": sum(e["estimate_microcredits"] or 0 for e in eff
                                          if e["state"] in ("RESERVED", "UNCERTAIN")),
        "input_units": sum(e["input_units"] or 0 for e in eff),
        "output_units": sum(e["output_units"] or 0 for e in eff),
        "variance_microcredits": sum(e["variance_microcredits"] or 0 for e in eff),
        "uncertain_request_keys": uncertain, "corrected_requests": sum(1 for e in eff if e["corrected"]),
        "items": eff,
    }
