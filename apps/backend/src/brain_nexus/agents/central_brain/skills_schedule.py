"""Sandbox implementations for W14 "Publication scheduling, preflight and verification" — the
*preparation* part only. Live publishing is OFF, so:

| Step | Pair | Sandbox behaviour |
|---|---|---|
| 1 | A27 Distribution Director / O27 | validates the calendar slot: approved entry, future time, channel gap, no duplicate post |
| 2 | A42 Platform Compliance / C037 Native publishing approval | preflight: GO approval of the exact hash, fresh, human, right level; channel in scope |
| 3 | A29 Scheduling & Publishing / C040 Distribution scheduling | **intent and lock only** (idempotency store); never submits |
| 4 | A29 publish + result | BLOCKED_BY_POLICY (no authorized publishing adapter) |
| 5-6 | A45 / A28 verification | NOT_REACHED: nothing was published, so nothing can be verified |

A prepared intent is never a publication: its ``publish_state`` is NOT_PUBLISHED and the database
refuses any other value. Retry *preparation* is recorded (bounded backoff, never auto-resend an unknown
state) but is not armed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

AUTHORIZED_PLATFORMS = ("whatsapp", "youtube")
RETRY_PLAN = {"max_attempts": 3, "backoff_s": [120, 240, 480], "retry_key": "intent idempotency key",
              "on_429": "bounded backoff", "on_timeout_after_submit": "reconcile, then manual hold",
              "on_unknown_state": "manual reconcile; never auto-resend", "armed": False,
              "reason_not_armed": "live publishing is OFF: nothing will be submitted"}


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---- 1. A27 / O27 validated calendar -------------------------------------------------------------
class PreparedSlot(SkillModel):
    intent_id: str
    entry_id: str
    scheduled_at_utc: str
    topic_key: str


class CalendarCheckInput(SkillModel):
    entry_id: str
    entry_status: str
    channel_id: str
    platform: str
    topic_key: str
    trend_origin: bool
    planned_date: str
    slot_local: str
    timezone: str
    scheduled_at_utc: str
    time_notes: tuple[str, ...]
    now_utc: str
    other_prepared: tuple[PreparedSlot, ...]
    min_gap_minutes: int = Field(ge=0, le=1440)


class CalendarCheckOutput(SkillModel):
    validated: bool
    scheduled_at_utc: str
    local_time: str
    checks: dict[str, bool]
    conflicts: tuple[dict[str, str], ...]
    manual_only: bool
    notes: tuple[str, ...]
    validation_sha256: str


def validate_calendar(rt: StepRuntime, inp: CalendarCheckInput) -> HandlerResult:
    rt.use_tool("publishing calendar")
    rt.use_tool("channel queue")
    rt.use_tool("approval ledger")
    at, now = _dt(inp.scheduled_at_utc), _dt(inp.now_utc)
    gap = timedelta(minutes=inp.min_gap_minutes)
    others = [o for o in inp.other_prepared if o.entry_id != inp.entry_id]
    conflicts = [{"intent_id": o.intent_id, "scheduled_at_utc": o.scheduled_at_utc,
                  "reason": f"within {inp.min_gap_minutes} min on the same channel"}
                 for o in others if abs(_dt(o.scheduled_at_utc) - at) < gap]
    dupes = [{"intent_id": o.intent_id, "scheduled_at_utc": o.scheduled_at_utc,
              "reason": "same topic already prepared on this channel (duplicate automated post)"}
             for o in others if o.topic_key == inp.topic_key]
    checks = {"entry_approved": inp.entry_status == "APPROVED", "in_future": at > now,
              "no_slot_conflict": not conflicts, "no_duplicate_post": not dupes,
              "platform_authorized": inp.platform in AUTHORIZED_PLATFORMS}
    notes = list(inp.time_notes)
    if inp.trend_origin:
        notes.append("trend-derived topic: no automatic publication; manual handoff only")
    out = CalendarCheckOutput(
        validated=all(checks.values()), scheduled_at_utc=inp.scheduled_at_utc,
        local_time=f"{inp.planned_date} {inp.slot_local} {inp.timezone}", checks=checks,
        conflicts=tuple(conflicts + dupes), manual_only=inp.trend_origin, notes=tuple(notes),
        validation_sha256=_sha({"entry": inp.entry_id, "at": inp.scheduled_at_utc, "checks": checks}))
    if not out.validated:
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"calendar validation failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ---- 2. A42 / C037 preflight verdict -------------------------------------------------------------
class RoutineFacts(SkillModel):
    """Mission 47: the open approval of a piece that independent AI agents passed and that goes on as routine."""
    case_id: str
    allowed_by: str = Field(min_length=3)
    rehearsal: bool


class ApprovalFacts(SkillModel):
    approval_id: str
    decision: str
    asset_sha256: str
    level: str
    approver_human: bool
    approver_kind: str | None
    approver_id: str | None
    author_id: str
    age_days: float
    expired: bool
    routine: RoutineFacts | None = None


class PreflightInput(SkillModel):
    approval: ApprovalFacts | None
    content_sha256: str | None
    regulated: bool
    channel_in_scope: bool
    platform: str
    live_enabled: bool
    max_approval_age_days: int = Field(ge=1, le=90)


class PreflightOutput(SkillModel):
    verdict: Literal["PREPARE_ONLY", "BLOCK"]
    checks: dict[str, bool]
    reasons: tuple[str, ...]
    approval_attestation: Literal["HUMAN_ATTESTED", "SANDBOX_SYNTHETIC_UNATTESTED"]
    policy_receipt: dict[str, Any]


def preflight(rt: StepRuntime, inp: PreflightInput) -> HandlerResult:
    rt.use_tool("rule registry")
    rt.use_tool("access checks")
    rt.use_tool("policy receipts")
    a = inp.approval
    # Mission 47 (PROPOSED ADR-0080): a routine piece has no approval. It is prepared like one, never published on it; regulated content never
    on = a.routine if a and a.decision == "PENDING" and not inp.regulated else None
    checks = {
        "approval_present": a is not None,
        "approval_go": bool(a and (a.decision == "GO" or on)),
        "hash_matches_content": bool(a and inp.content_sha256 and a.asset_sha256 == inp.content_sha256),
        "approval_fresh": bool(a and not a.expired and a.age_days <= inp.max_approval_age_days),
        "authenticated_approver": bool(a and (a.approver_id or on)),
        "approver_not_author": bool(a and (on or a.approver_id and a.approver_id != a.author_id)),
        "level_sufficient": bool(a and (not inp.regulated or a.level == "L4_qualified_human")),
        "channel_in_scope": inp.channel_in_scope,
        "platform_authorized": inp.platform in AUTHORIZED_PLATFORMS,
    }
    reasons = [k for k, v in checks.items() if not v]
    verdict = "PREPARE_ONLY" if not reasons else "BLOCK"
    notes = ["live publishing is OFF: the best possible verdict is PREPARE_ONLY (never PUBLISH)"]
    attestation = "HUMAN_ATTESTED" if a and a.approver_human else "SANDBOX_SYNTHETIC_UNATTESTED"
    if attestation != "HUMAN_ATTESTED":
        notes.append("approval is sandbox/synthetic and not human-attested: never valid for a real publication "
                     "(release needs a named human GO, T50)")
    if on:
        notes.append(f"no person approved this piece: it was checked by independent AI agents and goes on under the routine operation that {on.allowed_by} "
                     "switched on. Publishing needs its own approval")
    if inp.live_enabled:  # defensive: the sandbox channel config never enables live delivery
        verdict, reasons = "BLOCK", reasons + ["channel unexpectedly marked live: refused"]
    receipt = {"receipt_id": "pr-" + _sha([a.approval_id if a else None, checks])[:16], "synthetic": True,
               "rules": sorted(checks), "notes": notes}
    out = PreflightOutput(verdict=verdict, checks=checks, reasons=tuple(reasons), approval_attestation=attestation,
                          policy_receipt=receipt)
    if verdict == "BLOCK":
        return HandlerResult(ResultStatus.HELD, out, (f"preflight blocked: {tuple(reasons)}",), 0.95)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


# ---- 3. A29 / C040 intent and lock (prepare only) ------------------------------------------------
class IntentInput(SkillModel):
    tenant_id: str
    entry_id: str
    channel_id: str
    approval_id: str
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scheduled_at_utc: str
    timezone: str
    local_time: str
    verdict: str
    validation_sha256: str
    manual_only: bool


class IntentOutput(SkillModel):
    idempotency_key: str
    lock_key: str
    scheduled_at_utc: str
    timezone: str
    local_time: str
    state: Literal["PREPARED"]
    publish_state: Literal["NOT_PUBLISHED"]
    submitted: Literal[False]
    manual_only: bool
    retry_plan: dict[str, Any]


def prepare_intent(rt: StepRuntime, inp: IntentInput) -> HandlerResult:
    rt.use_tool("idempotency store")
    if inp.verdict != "PREPARE_ONLY":
        raise PermissionError("preflight verdict does not allow preparation")
    key = _sha([inp.tenant_id, inp.entry_id, inp.approval_id, inp.asset_sha256, inp.scheduled_at_utc, inp.channel_id])
    out = IntentOutput(idempotency_key=f"sched-{key}", lock_key=f"{inp.channel_id}@{inp.scheduled_at_utc}",
                       scheduled_at_utc=inp.scheduled_at_utc, timezone=inp.timezone, local_time=inp.local_time,
                       state="PREPARED", publish_state="NOT_PUBLISHED", submitted=False, manual_only=inp.manual_only,
                       retry_plan=RETRY_PLAN)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


def _t(name: str) -> str:
    return f"test_cb_schedule_skills::{name}"


W14 = frozenset({"W14"})
SCHEDULE_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A27", "O27", W14, CalendarCheckInput, CalendarCheckOutput,
                   frozenset({"publishing calendar", "channel queue", "approval ledger"}), validate_calendar,
                   (_t("test_calendar_validation_passes_and_detects_conflicts"),
                    _t("test_calendar_validation_refuses_past_and_unapproved")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A42", "C037", W14, PreflightInput, PreflightOutput,
                   frozenset({"rule registry", "access checks", "policy receipts"}), preflight,
                   (_t("test_preflight_prepare_only_when_all_checks_pass"), _t("test_preflight_blocks_bad_approvals")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A29", "C040", W14, IntentInput, IntentOutput, frozenset({"idempotency store"}), prepare_intent,
                   (_t("test_intent_is_idempotent_and_never_published"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["SCHEDULE_IMPLEMENTATIONS", "RETRY_PLAN", "AUTHORIZED_PLATFORMS"]
