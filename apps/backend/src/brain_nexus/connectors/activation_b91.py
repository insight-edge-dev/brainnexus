"""Named-human provider activation records + the independent billing approval (Batch 9 lane 1; sandbox, pre-T00).

Authorizes nothing by itself and never calls a provider. It records, and the gateway checks, the genuine human
actions the first controlled OpenAI staging evaluation needs (table ``provider_activation_records``, migration
``0019_billing_approval``; append-only, forced RLS):

=================  ==========================================  ==============================================
kind               who (PROPOSED roles, owner decision)         what the gateway checks
=================  ==========================================  ==============================================
OWNER_VERIFY       named owner (``account_owner``)             the routed config file's SHA-256 was verified
PROVIDER_APPROVE   named owner (``account_owner``)             provider approved for staging; model allow-list
BILLING_APPROVE    independent ``billing_approver``             total/request/run/daily limits <= the proposal;
                                                                approver != authorizer != operator (names + ids)
GO                 named human (``account_owner``) != operator  one bounded run: max_requests, max_microcredits
REVOKE             anyone in the tenant (stopping is free)      ends one kind or ALL
=================  ==========================================  ==============================================

Hard ceilings (``proposed_budget``) live in code, per provider (total <= 10,000,000 microcredits = USD 10 at the PROPOSED
1 microcredit = 1e-6 USD), with a wider DB CHECK behind them (15,000,000; migration ``0050_benchmark_limits``): a lower approval is always
possible, a higher one needs a reviewed code and migration change (a new approval). They are planning limits, never an
approval. Expiry <= 7 days (DB CHECK); a GO expires within 24 hours.

Identity: a record carries the actor id, the typed full name, the role and the attestation (``TTY_TYPED_PHRASE``
from the local CLI ``scripts/openai_activation.py``, or ``OIDC_MFA``). The CLI attestation proves an interactive
human typed the phrase; it is not an authenticated identity (that is the OIDC+MFA path, Lane 6 / T00).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import staging_usage as su
from brain_nexus.core.redaction import secret_kinds

KINDS = ("OWNER_VERIFY", "PROVIDER_APPROVE", "BILLING_APPROVE", "GO")
ATTESTATIONS = ("TTY_TYPED_PHRASE", "OIDC_MFA")
OWNER_ROLES = frozenset({"account_owner"})          # PROPOSED (owner decision pending)
BILLING_ROLES = frozenset({"billing_approver"})
GO_ROLES = frozenset({"account_owner"})             # PROPOSED
MAX_EXPIRY = timedelta(days=7)
GO_MAX_EXPIRY = timedelta(hours=24)
CLOCK_SKEW = timedelta(seconds=5)  # tolerated difference between the caller's clock and the database's
# Mission 44: enough for the full benchmark stage with its bounded repairs (``media/benchmark/costs``), for one provider
# and one day; the table's own CHECK allows at most 100.
GO_MAX_REQUESTS = 60


@dataclass(frozen=True)
class Budget:
    usd_total: str
    usd_per_microcredit: str
    max_microcredits: int
    per_request_max_microcredits: int
    per_run_max_microcredits: int
    daily_max_microcredits: int


# PROPOSAL (the owner's written test budget of 2026-12-26: USD 10 for each of OpenAI, ElevenLabs and HeyGen, HyperFrames
# included in the last; before that USD 15 and USD 5). The actual cap is 0 until a billing approver records one. The split per request / run / day is an
# AI-proposed default sized to the benchmark plan: lower values are always allowed.
PROPOSED_BUDGET = Budget(usd_total="10.00", usd_per_microcredit="0.000001", max_microcredits=10_000_000,
                         per_request_max_microcredits=100_000, per_run_max_microcredits=5_000_000,
                         daily_max_microcredits=5_000_000)
# One presenter clip of a minute costs far more than a picture or a paragraph of speech: at the upper bound of an
# unconfirmed price (``media/benchmark/costs.PRICES``) the longest clip of the benchmark is USD 6.10.
HEYGEN_BUDGET = Budget(usd_total="10.00", usd_per_microcredit="0.000001", max_microcredits=10_000_000,
                       per_request_max_microcredits=6_500_000, per_run_max_microcredits=10_000_000,
                       daily_max_microcredits=10_000_000)


def proposed_budget(provider_id: str) -> Budget:
    """The ceilings no approval of this provider may exceed."""
    return HEYGEN_BUDGET if provider_id == "heygen" else PROPOSED_BUDGET


class ActivationError(PermissionError):
    """Structured refusal of an activation write (``code`` is stable)."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# ---- identity helpers ---------------------------------------------------------------------------------------------
def norm_name(s: str | None) -> str:
    """Case-insensitive, accent-insensitive, whitespace-collapsed comparison form of a name or actor id."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.casefold().split())


_NAME_RE = re.compile(r"^[^\W\d_][^\W\d_.'\- ]*(?:[ .'\-]+[^\W\d_]+)+\.?$", re.UNICODE)


def valid_full_name(name: str) -> bool:
    """At least two alphabetic name parts (a full name, not a handle), 3..120 chars, no digits, never secret-like."""
    n = " ".join((name or "").split())
    return 3 <= len(n) <= 120 and bool(_NAME_RE.match(n)) and not secret_kinds(n)


def _clean(v: str | None, what: str, max_len: int = 300) -> str:
    if not v or not v.strip() or len(v) > max_len or secret_kinds(v):
        raise ActivationError("EVIDENCE_REQUIRED", f"a non-secret {what} (1..{max_len} chars) is required")
    return v.strip()


def same_person(a_id: str | None, a_name: str | None, b_id: str | None, b_name: str | None) -> bool:
    """True when two records name the same person by actor id OR by full name (case-insensitive)."""
    ids = norm_name(a_id) and norm_name(a_id) == norm_name(b_id)
    names = norm_name(a_name) and norm_name(a_name) == norm_name(b_name)
    return bool(ids or names)


# ---- reads --------------------------------------------------------------------------------------------------------
def latest(conn: Connection, tenant_id: str, provider_id: str, kind: str) -> dict | None:
    """The live record of ``kind`` (None if absent, expired, or revoked by a later REVOKE of that kind or ALL)."""
    row = conn.execute(
        text("SELECT *, (expires_at > now()) AS live FROM provider_activation_records"
             " WHERE tenant_id=:t AND provider_id=:p AND (kind=:k OR (kind='REVOKE' AND revokes IN (:k, 'ALL')))"
             " ORDER BY seq DESC LIMIT 1"),
        {"t": tenant_id, "p": provider_id, "k": kind}).mappings().first()
    if row is None or row["kind"] != kind or not row["live"] or row["synthetic"] or not row["human"]:
        return None
    return dict(row)


def billing_limit(conn: Connection, tenant_id: str, provider_id: str) -> dict | None:
    """The live BILLING_APPROVE record in the shape of the gateway's approved ``spend_limits`` row."""
    b = latest(conn, tenant_id, provider_id, "BILLING_APPROVE")
    if b is None or "billing_approver" != b["human_role"]:
        return None
    return {"max_microcredits": int(b["max_microcredits"]),
            "per_request_max_microcredits": int(b["per_request_max_microcredits"]),
            "per_run_max_microcredits": int(b["per_run_max_microcredits"]),
            "daily_max_microcredits": int(b["daily_max_microcredits"]),
            "purpose": su.PURPOSE, "requested_by": b["operator_actor_id"], "approved_by": b["actor_id"],
            "approver_name": b["human_name"], "requester_name": b["operator_name"], "seq": int(b["seq"])}


def _go_usage(conn: Connection, tenant_id: str, provider_id: str, since: datetime) -> tuple[int, int]:
    row = conn.execute(
        text("SELECT count(*), COALESCE(sum(estimate_microcredits), 0) FROM staging_usage_records"
             " WHERE tenant_id=:t AND provider_id=:p AND kind='RESERVED' AND created_at >= :s"),
        {"t": tenant_id, "p": provider_id, "s": since}).first()
    return (int(row[0]), int(row[1])) if row else (0, 0)


def activation_problems(conn: Connection, tenant_id: str, provider_id: str, *, config_sha256: str | None,
                        model_ids: list[str | None], estimate_microcredits: int = 0,
                        actor_id: str | None = None) -> list[dict[str, str]]:
    """Every missing activation pre-condition (not only the first) as ``{"code", "detail"}``. Empty = all hold."""
    out: list[dict[str, str]] = []

    def miss(code: str, detail: str) -> None:
        out.append({"code": code, "detail": detail})

    ov = latest(conn, tenant_id, provider_id, "OWNER_VERIFY")
    if ov is None:
        miss("OWNER_VERIFICATION_PENDING", "no live owner verification of the provider config (owner-verify)")
    elif not config_sha256 or ov["config_sha256"] != config_sha256:
        miss("OWNER_VERIFICATION_STALE", "the provider config changed after the owner verified it (re-verify)")
    pa = latest(conn, tenant_id, provider_id, "PROVIDER_APPROVE")
    if pa is None:
        miss("PROVIDER_APPROVAL_MISSING", "no live named-human provider approval (authorize)")
    else:
        for m in model_ids:
            if not m or m not in (pa["allowed_models"] or []):
                miss("MODEL_NOT_APPROVED", f"model {m or '(unrouted)'} is not in the approved allow-list")
    bl = billing_limit(conn, tenant_id, provider_id)
    if bl is None:
        miss("BILLING_APPROVAL_MISSING", "no live independent billing approval (billing-approve)")
    else:
        auth = su.active_authorization(conn, tenant_id, provider_id)
        others = [(pa or {}).get("actor_id"), (auth or {}).get("authorized_by")]
        if any(same_person(bl["approved_by"], bl["approver_name"], o, None) for o in others if o) or \
                (pa is not None and same_person(None, bl["approver_name"], None, pa["human_name"])) or \
                same_person(bl["approved_by"], bl["approver_name"], bl["requested_by"], bl["requester_name"]):
            miss("BILLING_APPROVAL_NOT_INDEPENDENT", "billing approver must differ from the authorizer and operator")
    go = latest(conn, tenant_id, provider_id, "GO")
    if go is None:
        miss("HUMAN_GO_MISSING", "no live named-human GO for this run (go)")
    else:
        n, spent = _go_usage(conn, tenant_id, provider_id, go["created_at"])
        if n >= int(go["max_requests"]):
            miss("GO_EXHAUSTED", "the GO's request count is used up (a new GO is needed)")
        if spent + max(0, estimate_microcredits) > int(go["max_microcredits"]):
            miss("GO_BUDGET_EXHAUSTED", "the GO's microcredit ceiling would be exceeded")
        if actor_id is not None and norm_name(actor_id) != norm_name(go["operator_actor_id"]):
            miss("GO_OPERATOR_MISMATCH", "the GO names a different operator")
    return out


def activation_problem(conn: Connection, tenant_id: str, provider_id: str, *, config_sha256: str | None,
                       model_id: str | None, estimate_microcredits: int, actor_id: str | None) -> str | None:
    probs = activation_problems(conn, tenant_id, provider_id, config_sha256=config_sha256, model_ids=[model_id],
                                estimate_microcredits=estimate_microcredits, actor_id=actor_id)
    return probs[0]["code"] if probs else None


def status(conn: Connection, tenant_id: str, provider_id: str) -> dict[str, Any]:
    """Read model for the CLI: per kind the live record's who/when/expiry (never a secret)."""
    out: dict[str, Any] = {}
    for k in KINDS:
        r = latest(conn, tenant_id, provider_id, k)
        out[k] = None if r is None else {
            "seq": int(r["seq"]), "human_name": r["human_name"], "human_role": r["human_role"],
            "actor_id": r["actor_id"], "attestation": r["attestation"], "created_at": str(r["created_at"]),
            "expires_at": str(r["expires_at"]), "allowed_models": list(r["allowed_models"] or []),
            "max_microcredits": r["max_microcredits"], "per_request_max_microcredits": r["per_request_max_microcredits"],
            "per_run_max_microcredits": r["per_run_max_microcredits"],
            "daily_max_microcredits": r["daily_max_microcredits"], "max_requests": r["max_requests"],
            "operator_actor_id": r["operator_actor_id"], "config_sha256": r["config_sha256"],
            "evidence_ref": r["evidence_ref"]}
    return out


# ---- writes -------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Human:
    actor_id: str
    full_name: str
    role: str
    attestation: str  # TTY_TYPED_PHRASE | OIDC_MFA


_COLS = ("provider_id", "kind", "revokes", "purpose", "actor_id", "human_name", "human_role", "human", "attestation",
         "operator_actor_id", "operator_name", "allowed_models", "max_microcredits", "per_request_max_microcredits",
         "per_run_max_microcredits", "daily_max_microcredits", "max_requests", "usd_per_microcredit",
         "config_sha256", "scope", "evidence_ref", "expires_at", "synthetic")


def _insert(conn: Connection, settings: Any, p: Any, vals: dict[str, Any]) -> int:
    from brain_nexus.core.contracts import EventStatus

    row = {c: vals.get(c) for c in _COLS}
    row.update(purpose=su.PURPOSE, synthetic=False, allowed_models=list(vals.get("allowed_models") or []))
    seq = conn.execute(
        text(f"INSERT INTO provider_activation_records (tenant_id, {', '.join(_COLS)})"
             f" VALUES (:tenant_id, {', '.join(':' + c for c in _COLS)}) RETURNING seq"),
        {"tenant_id": p.scope.tenant_id, **row}).scalar_one()
    detail = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()
              if k not in ("synthetic",) and v is not None}
    su._audit(conn, settings, p, f"provider_activation.{row['kind'].lower()}", f"provider-activation:{seq}",
              EventStatus.accepted, detail)
    return int(seq)


def _check_human(p: Any, h: Human, roles: frozenset[str]) -> None:
    if not getattr(p, "human", False) or h.attestation not in ATTESTATIONS:
        raise ActivationError("HUMAN_REQUIRED", "a named human with an interactive or OIDC+MFA attestation is required")
    if h.role not in roles or h.role not in set(p.roles):
        raise ActivationError("ROLE_REQUIRED", f"role {sorted(roles)} is required")
    if not valid_full_name(h.full_name):
        raise ActivationError("FULL_NAME_REQUIRED", "the human's full name (at least two name parts) is required")
    if norm_name(h.actor_id) != norm_name(p.actor_id) or not h.actor_id.strip() or len(h.actor_id) > 128 \
            or secret_kinds(h.actor_id):
        raise ActivationError("ACTOR_MISMATCH", "the actor id must be the principal's own id")


def _expiry(db: Any, p: Any, expires_at: datetime, ceiling: timedelta) -> datetime:
    """The table's CHECK measures the ceiling with the DATABASE clock, so the exact limit is decided with it. A caller
    whose clock runs slightly ahead asks for a hair more than the ceiling: shortened to the ceiling, never extended.
    What no such difference can explain is refused first, without a database."""
    if expires_at.tzinfo is None:
        raise ActivationError("EXPIRY_INVALID", "expires_at must carry a timezone")
    refused = ActivationError("EXPIRY_INVALID", f"expires_at must be in the future and within {ceiling}")
    local = datetime.now(timezone.utc)
    if expires_at <= local - CLOCK_SKEW or expires_at - local > ceiling + 2 * CLOCK_SKEW:
        raise refused
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        now = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
    if expires_at <= now or expires_at - now > ceiling + CLOCK_SKEW:
        raise refused
    return min(expires_at, now + ceiling)


def owner_verify(db: Any, settings: Any, p: Any, h: Human, *, provider_id: str, config_sha256: str,
                 models: list[str], expires_at: datetime, evidence_ref: str) -> int:
    _check_human(p, h, OWNER_ROLES)
    if not re.fullmatch(r"[0-9a-f]{64}", config_sha256 or ""):
        raise ActivationError("CONFIG_HASH_INVALID", "config_sha256 must be a SHA-256 hex digest")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        return _insert(conn, settings, p, {
            "provider_id": provider_id, "kind": "OWNER_VERIFY", "actor_id": h.actor_id, "human_name": h.full_name,
            "human_role": h.role, "human": True, "attestation": h.attestation, "config_sha256": config_sha256,
            "allowed_models": sorted(set(models)), "scope": "owner verification of model ids and prices (staging)",
            "evidence_ref": _clean(evidence_ref, "evidence reference"),
            "expires_at": _expiry(db, p, expires_at, MAX_EXPIRY)})


def provider_approve(db: Any, settings: Any, p: Any, h: Human, *, provider_id: str, allowed_models: list[str],
                     expires_at: datetime, evidence_ref: str) -> tuple[int, int]:
    """PROVIDER_APPROVE + the named-human staging authorization (``staging_eval_authorizations``) in one step."""
    _check_human(p, h, OWNER_ROLES)
    models = sorted({m.strip() for m in allowed_models if m and m.strip()})
    if not models:
        raise ActivationError("MODEL_NOT_ALLOWLISTED", "at least one model id is required")
    if provider_id not in su.ALLOWED_PROVIDERS:
        raise ActivationError("PROVIDER_NOT_ALLOWLISTED", "provider is not a staging-evaluation provider")
    exp = _expiry(db, p, expires_at, MAX_EXPIRY)
    ref = _clean(evidence_ref, "evidence reference")
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = _insert(conn, settings, p, {
            "provider_id": provider_id, "kind": "PROVIDER_APPROVE", "actor_id": h.actor_id, "human_name": h.full_name,
            "human_role": h.role, "human": True, "attestation": h.attestation, "allowed_models": models,
            "scope": "provider approval for the staging evaluation only (production HOLD)", "evidence_ref": ref,
            "expires_at": exp})
    auth_seq = su.authorize(db, settings, p, provider_id=provider_id, allowed_models=models, expires_at=exp,
                            evidence_ref=ref)
    return seq, auth_seq


def billing_approve(db: Any, settings: Any, p: Any, h: Human, *, provider_id: str, operator_actor_id: str,
                    operator_name: str, max_microcredits: int, per_request_max_microcredits: int,
                    per_run_max_microcredits: int, daily_max_microcredits: int, expires_at: datetime,
                    evidence_ref: str, budget: Budget | None = None) -> int:
    """The independent billing approval. Refused above the proposal, or when the approver is the authorizer or the
    operator (by actor id or by full name, case-insensitive)."""
    budget = budget or proposed_budget(provider_id)
    _check_human(p, h, BILLING_ROLES)
    if not valid_full_name(operator_name) or not operator_actor_id.strip():
        raise ActivationError("OPERATOR_REQUIRED", "the operator's actor id and full name are required")
    lim = {"max_microcredits": max_microcredits, "per_request_max_microcredits": per_request_max_microcredits,
           "per_run_max_microcredits": per_run_max_microcredits, "daily_max_microcredits": daily_max_microcredits}
    for k, v in lim.items():
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ActivationError("LIMIT_INVALID", f"{k} must be a positive integer")
        if v > getattr(budget, k):
            raise ActivationError("LIMIT_ABOVE_PROPOSAL", f"{k} exceeds the proposal ({getattr(budget, k)}); a "
                                  "higher limit needs a new reviewed approval")
    if not per_request_max_microcredits <= per_run_max_microcredits <= max_microcredits or \
            daily_max_microcredits > max_microcredits:
        raise ActivationError("LIMIT_INVALID", "require per_request <= per_run <= total and daily <= total")
    if same_person(h.actor_id, h.full_name, operator_actor_id, operator_name):
        raise ActivationError("SELF_APPROVAL", "the billing approver cannot be the operator (requester)")
    exp = _expiry(db, p, expires_at, MAX_EXPIRY)
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        pa = latest(conn, p.scope.tenant_id, provider_id, "PROVIDER_APPROVE")
        if pa is None:
            raise ActivationError("PROVIDER_APPROVAL_MISSING", "record the provider approval (authorize) first")
        auth = su.active_authorization(conn, p.scope.tenant_id, provider_id)
        if same_person(h.actor_id, h.full_name, pa["actor_id"], pa["human_name"]) or \
                same_person(h.actor_id, None, (auth or {}).get("authorized_by"), None):
            raise ActivationError("BILLING_APPROVAL_NOT_INDEPENDENT", "the billing approver cannot be the authorizer")
        if same_person(operator_actor_id, operator_name, pa["actor_id"], pa["human_name"]):
            raise ActivationError("OPERATOR_NOT_INDEPENDENT", "the operator cannot be the authorizer")
        return _insert(conn, settings, p, {
            "provider_id": provider_id, "kind": "BILLING_APPROVE", "actor_id": h.actor_id,
            "human_name": h.full_name, "human_role": h.role, "human": True, "attestation": h.attestation,
            "operator_actor_id": operator_actor_id.strip(), "operator_name": " ".join(operator_name.split()),
            "usd_per_microcredit": budget.usd_per_microcredit, **lim,
            "scope": f"staging evaluation spend; NON_BILLABLE; total USD <= {budget.usd_total}",
            "evidence_ref": _clean(evidence_ref, "evidence reference"), "expires_at": exp})


def go(db: Any, settings: Any, p: Any, h: Human, *, provider_id: str, operator_actor_id: str, max_requests: int,
       max_microcredits: int, expires_at: datetime, evidence_ref: str) -> int:
    """A named human GO for ONE bounded run by the billing-approved operator (not production; T50 stays pending)."""
    _check_human(p, h, GO_ROLES)
    if not isinstance(max_requests, int) or not 1 <= max_requests <= GO_MAX_REQUESTS:
        raise ActivationError("GO_INVALID", f"max_requests must be 1..{GO_MAX_REQUESTS}")
    exp = _expiry(db, p, expires_at, GO_MAX_EXPIRY)
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        bl = billing_limit(conn, p.scope.tenant_id, provider_id)
        if bl is None:
            raise ActivationError("BILLING_APPROVAL_MISSING", "record the independent billing approval first")
        if norm_name(operator_actor_id) != norm_name(bl["requested_by"]):
            raise ActivationError("GO_OPERATOR_MISMATCH", "the GO must name the billing-approved operator")
        if same_person(h.actor_id, h.full_name, bl["requested_by"], bl["requester_name"]):
            raise ActivationError("SELF_APPROVAL", "the operator cannot give their own GO")
        if not isinstance(max_microcredits, int) or not 0 < max_microcredits <= bl["per_run_max_microcredits"]:
            raise ActivationError("GO_INVALID", "max_microcredits must be > 0 and <= the approved per-run limit")
        return _insert(conn, settings, p, {
            "provider_id": provider_id, "kind": "GO", "actor_id": h.actor_id, "human_name": h.full_name,
            "human_role": h.role, "human": True, "attestation": h.attestation,
            "operator_actor_id": bl["requested_by"], "operator_name": bl["requester_name"],
            "max_requests": max_requests, "max_microcredits": max_microcredits,
            "scope": "GO for one bounded staging evaluation run (not a production GO)",
            "evidence_ref": _clean(evidence_ref, "evidence reference"), "expires_at": exp})


def revoke(db: Any, settings: Any, p: Any, *, provider_id: str, what: str, reason: str,
           human_name: str | None = None, auto: bool = False) -> int:
    """Append a REVOKE (one kind or ALL). Anyone authenticated in the tenant may stop; never blocked. ``ALL`` also
    revokes the staging authorization (``staging_eval_authorizations``)."""
    if what not in (*KINDS, "ALL"):
        raise ActivationError("REVOKE_INVALID", "what must be one of OWNER_VERIFY, PROVIDER_APPROVE, "
                              "BILLING_APPROVE, GO, ALL")
    why = _clean(reason, "reason")
    human = bool(getattr(p, "human", False))
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = _insert(conn, settings, p, {
            "provider_id": provider_id, "kind": "REVOKE", "revokes": what, "actor_id": p.actor_id,
            "human_name": (human_name or p.actor_id)[:120], "human_role": (sorted(p.roles) or ["system"])[0][:64],
            "human": human, "attestation": "TTY_TYPED_PHRASE" if human and not auto else "SYSTEM_AUTO_DISABLE",
            "scope": f"revoke {what}", "evidence_ref": why})
    if what in ("ALL", "PROVIDER_APPROVE"):
        su.revoke(db, settings, p, provider_id=provider_id, reason=why)
    return seq


__all__ = ["ATTESTATIONS", "ActivationError", "Budget", "Human", "KINDS", "PROPOSED_BUDGET", "activation_problem",
           "activation_problems", "billing_approve", "billing_limit", "go", "latest", "norm_name", "owner_verify",
           "proposed_budget", "provider_approve", "revoke", "same_person", "status", "valid_full_name"]
