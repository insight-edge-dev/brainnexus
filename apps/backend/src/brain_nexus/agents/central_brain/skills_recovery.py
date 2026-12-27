"""Sandbox implementations for W24 "Durable event processing and failure recovery".

Starts when a worker, connector or service failed, a time limit passed or a job is damaged. Six steps
in the spec's order (A47 owns steps 3 and 5; the same handler serves both, selected by ``stage``):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A45 Systems Operations | C045 (W24 variant) | Processing claim + trace |
| 2 | A03 Orchestration | O03 (W24 variant) | Stage checkpoint and follow-up event |
| 3 | A47 Reliability & Recovery | O47 (W24 variant) | Recovery disposition |
| 4 | A29 Scheduling & Publishing | C041 Publication receipt verification | Reconciled state or unknown-side-effect hold |
| 5 | A47 Reliability & Recovery | O47 (W24 variant) | Resumed workflow or rollback plan |
| 6 | A44 Risk & Quality Audit | C042 (W24 variant) | Incident report and corrective action |

Rules (deterministic code, never an LLM; no step calls a model provider):

* The claim is idempotent: the earliest live W24 execution for an event key owns it; any other one is a
  duplicate and a no-op (HELD with the duplicate recorded on the execution and in the audit log).
* The checkpoint refuses out-of-order recovery: a subject still under its Temporal workflow, one that reached
  its human gate, an illegal transition history or a step that completed before its predecessor.
* Classification: transient/timeout -> bounded exponential backoff with deterministic jitter (seeded by the
  claim; capped; at most ``MAX_RECOVERY_RETRIES``), repeated -> dead-letter; permanent/unauthorized ->
  block; ambiguous side effect or corrupted job -> reconcile/manual; storage failure -> pause new writes
  (plan only); a watchdog freeze or systemic incident -> hold (never a silent resume); W07 timeout -> escalate.
* Reconciliation reads real ``publish_records`` / ``schedule_intents`` rows: an irreversible action is never
  retried; no receipt -> unknown-side-effect hold for a human; nothing is ever (re-)published.
* A resume is a proposal: a NEW derived idempotency key, a fresh plan through every gate (no unapproved
  output is replayed), and only after a named human approves. Rollbacks and corrective actions are proposals.

``BACKOFF`` values are sandbox configuration, not a provider's retry policy.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import ALLOWED_TRANSITIONS, ExecutionStatus, ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.core.contracts import SCHEMA_VERSION, K01Envelope

BACKOFF = {"base_s": 2.0, "cap_s": 60.0, "max_recovery_retries": 3, "jitter": "deterministic half-jitter"}
MAX_RECOVERY_RETRIES = int(BACKOFF["max_recovery_retries"])
TRANSIENT = frozenset({"TRANSIENT", "TIMEOUT"})
UNAUTHORIZED = frozenset({"SCOPE_DENIED", "TOOL_DENIED", "AGENT_NOT_EXECUTABLE", "SPEND_DENIED"})
PERMANENT = frozenset({"POLICY_BLOCKED", "POLICY_HOLD", "PLAN_INVALID", "CAPABILITY_UNSUPPORTED", "OUTPUT_INVALID",
                       "MISSING_CONTEXT", "CANCELLED"})
# W07 exceptions: "Timeout, irresolvable contradiction or no compliant proposal -> escalate/hold".
ESCALATE_ON_TIMEOUT = frozenset({"W07"})
RECOVERABLE_SUBJECT = frozenset({"FAILED", "HELD", "DENIED", "CANCELLED"})
IN_FLIGHT = frozenset({"RECEIVED", "PLANNED", "RUNNING"})
DONE = frozenset({"DRAFT", "NEEDS_REVIEW", "COMPLETED"})
DISPOSITIONS = ("RETRY_PROPOSED", "DEAD_LETTER", "BLOCKED", "RECONCILE_REQUIRED", "ESCALATE_TO_HUMAN",
                "PAUSE_WRITES", "HOLD_SYSTEMIC")
RECONCILE_STATES = ("NO_SIDE_EFFECT", "RECONCILED_NOT_PUBLISHED", "RECONCILED_PUBLISHED", "RECONCILED_PREPARED_ONLY",
                    "UNKNOWN_SIDE_EFFECT_HOLD")
W24_GATES = ("Each change happens completely or not at all; a repeated event only leaves a log entry.",
             "Steps keep their order; the step before and its approvals are complete.",
             "Only passing errors are retried, with growing random pauses; after that the job is set aside.",
             "What cannot be undone is never retried blindly.",
             "Unapproved changes are not repeated; edits by hand are logged.",
             "Large recoveries are approved; after a general failure nothing restarts quietly.")
W24_EXCEPTIONS = ("Not permitted or permanent: block. Unclear outside effect: reconcile or ask a person. Storage "
                  "failed: pause writing and restore with an integrity check.")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def event_key(subject_execution_id: str, trigger: str, event_ref: str | None, failure_seq: int | None) -> str:
    """Deterministic identity of one failure event (the caller's own id when given)."""
    return f"{subject_execution_id}:{trigger}:{event_ref or ('seq-' + str(failure_seq) if failure_seq else 'none')}"


def backoff_delay_s(seed: str, attempt: int) -> float:
    """Capped exponential backoff with deterministic half-jitter: delay in [d/2, d], d = min(cap, base*2^(n-1))."""
    if attempt < 1:
        raise ValueError("attempt starts at 1")
    d = min(float(BACKOFF["cap_s"]), float(BACKOFF["base_s"]) * 2 ** (attempt - 1))
    j = int(hashlib.sha256(f"{seed}:{attempt}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return round(d / 2 + j * d / 2, 3)


def derived_key(base: str, purpose: str, n: int = 1) -> str:
    """A NEW idempotency key derived from the claim (never the subject's own key)."""
    return f"recovery-{purpose}:{hashlib.sha256(f'{base}:{purpose}:{n}'.encode()).hexdigest()[:32]}"


# ---- shared models ----------------------------------------------------------------------------------
class ScopeRef(SkillModel):
    tenant_id: str
    brand_id: str
    property_id: str | None = None


class RecoveryRequest(SkillModel):
    subject_execution_id: str
    trigger: str
    requested_action: Literal["assess", "resume", "rollback"]
    event_ref: str | None = None
    suspected_side_effect: bool = False
    note: str | None = None


class SubjectStep(SkillModel):
    step_id: str
    index: int
    role_id: str
    capability_id: str | None
    disposition: str
    depends_on: tuple[str, ...] = ()
    max_attempts: int = 1
    side_effect: Literal["none", "reversible_write", "irreversible"] = "none"


class SubjectStepView(SkillModel):
    step_id: str
    status: str
    attempt: int | None = None


class Transition(SkillModel):
    seq: int
    from_status: str | None
    to_status: str | None
    at: str | None = None


class Subject(SkillModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None
    correlation_id: str
    idempotency_key_sha256: str  # the subject's own key is never re-used; only its digest is traced
    failure_class: str | None = None
    failure_step_id: str | None = None
    failure_message: str | None = None
    failure_seq: int | None = None
    steps: tuple[SubjectStep, ...] = ()
    step_views: tuple[SubjectStepView, ...] = ()
    transitions: tuple[Transition, ...] = ()
    approval_id: str | None = None
    approval_decision: str | None = None
    asset_sha256: str | None = None


class HistoryEntry(SkillModel):
    execution_id: str
    event_key: str
    status: str
    created_at: str
    disposition: str | None = None
    failed_step_id: str | None = None
    approval_decision: str | None = None


class Watchdog(SkillModel):
    available: bool
    frozen: bool = False
    systemic: bool = False
    incident_ids: tuple[str, ...] = ()
    reason: str
    status: str | None = None  # Batch 5 lane E: OK / MISSING / STALE / INVALID (None = not reported -> hold)


def watchdog_healthy(wd: Watchdog) -> bool:
    """Batch 5 lane E (PROVISIONAL default): a resume needs a readable, current, healthy watchdog state."""
    from brain_nexus.config.provisional_defaults import RECOVERY_RESUME_WATCHDOG_OK

    return wd.available and wd.status in RECOVERY_RESUME_WATCHDOG_OK


# ---- 1. A45 / C045 (W24): processing claim + trace --------------------------------------------------
class ClaimInput(SkillModel):
    scope: ScopeRef
    execution_id: str
    as_of: str
    request: RecoveryRequest
    subject: Subject | None
    history: tuple[HistoryEntry, ...] = ()


class Claim(SkillModel):
    claim_id: str
    event_key: str
    idempotency_key: str
    claimed_by_execution_id: str
    duplicate: bool
    duplicate_of: str | None = None
    decision: Literal["CLAIMED", "NO_OP_DUPLICATE", "REFUSED"]
    trace: dict[str, Any]
    audit: dict[str, Any]
    claim_sha256: str


def processing_claim(rt: StepRuntime, inp: ClaimInput) -> HandlerResult:
    rt.use_tool("queue and resource monitoring")
    rt.use_tool("telemetry")
    req, sub = inp.request, inp.subject
    seq = sub.failure_seq if sub else None
    key = event_key(req.subject_execution_id, req.trigger, req.event_ref, seq)
    trace = {"subject_execution_id": req.subject_execution_id, "trigger": req.trigger,
             "subject_status": sub.status if sub else None,
             "subject_workflow_id": sub.spec_workflow_id if sub else None,
             "correlation_id": sub.correlation_id if sub else None,
             "subject_idempotency_key_sha256": sub.idempotency_key_sha256 if sub else None,
             "failure_class": sub.failure_class if sub else None,
             "failure_step_id": sub.failure_step_id if sub else None, "failure_event_seq": seq,
             "transitions_sha256": _sha([t.model_dump() for t in sub.transitions]) if sub else None}
    live = sorted((h for h in inp.history if h.event_key == key and h.status not in ("FAILED", "CANCELLED", "DENIED")),
                  key=lambda h: (h.created_at, h.execution_id))
    owner = live[0].execution_id if live else inp.execution_id
    refused = None
    if sub is None:
        refused = "subject execution not found in this tenant/brand scope"
    elif sub.spec_workflow_id == "W24":
        refused = "a recovery run is never itself recovered by W24 (no recursive recovery)"
    duplicate = refused is None and owner != inp.execution_id
    decision: Literal["CLAIMED", "NO_OP_DUPLICATE", "REFUSED"] = (
        "REFUSED" if refused else "NO_OP_DUPLICATE" if duplicate else "CLAIMED")
    claim_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-w24-claim:{inp.scope.tenant_id}:{key}"))
    audit = {"event": f"recovery.claim.{decision.lower()}", "event_key": key, "execution_id": inp.execution_id,
             "owner_execution_id": owner, "at": inp.as_of, "reason": refused or (
                 f"duplicate of {owner}: no-op" if duplicate else "first live claim for this event key")}
    body = {"claim_id": claim_id, "event_key": key, "idempotency_key": derived_key(claim_id, "claim"),
            "claimed_by_execution_id": owner, "duplicate": duplicate, "duplicate_of": owner if duplicate else None,
            "decision": decision, "trace": trace, "audit": audit}
    out = Claim(**body, claim_sha256=_sha(body))
    if refused:
        return HandlerResult(ResultStatus.HELD, out, (f"claim refused: {refused}",), 0.0)
    if duplicate:
        return HandlerResult(ResultStatus.HELD, out, (f"duplicate event {key}: no-op (already claimed by {owner}; "
                                                      "recorded in the audit log)",), 1.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 2. A03 / O03 (W24): stage checkpoint + follow-up event -----------------------------------------
class CheckpointInput(SkillModel):
    scope: ScopeRef
    execution_id: str
    as_of: str
    claim: Claim
    subject: Subject


class Checkpoint(SkillModel):
    decision: Literal["CHECKPOINTED", "OUT_OF_ORDER"]
    problems: tuple[str, ...]
    completed_steps: tuple[str, ...]
    last_completed_step: str | None
    failed_step: str | None
    resume_from: str | None
    approval_gate: Literal["NONE", "PENDING", "GO", "REJECTED", "OTHER"]
    follow_up_event: dict[str, Any]
    claim_sha256: str
    checkpoint_sha256: str


def stage_checkpoint(rt: StepRuntime, inp: CheckpointInput) -> HandlerResult:
    rt.use_tool("workflow state")
    rt.use_tool("task queue")
    sub, claim = inp.subject, inp.claim
    problems: list[str] = []
    if sub.status in IN_FLIGHT:
        problems.append(f"subject is {sub.status}: its Temporal workflow is still the state authority; recovery "
                        "never races a live run")
    elif sub.status not in RECOVERABLE_SUBJECT:
        problems.append(f"subject is {sub.status}: it reached its human gate; there is nothing to recover")
    prev: str | None = None
    for t in sorted(sub.transitions, key=lambda x: x.seq):
        try:
            frm = ExecutionStatus(t.from_status) if t.from_status else None
            to = ExecutionStatus(t.to_status) if t.to_status else None
        except ValueError:
            problems.append(f"transition #{t.seq} names an unknown status")
            continue
        if to is None:
            continue
        if frm is not None and prev is not None and frm.value != prev:
            problems.append(f"transition #{t.seq} starts at {frm.value} but the execution was {prev}")
        if frm is not None and to not in ALLOWED_TRANSITIONS[frm]:
            problems.append(f"illegal transition #{t.seq} {frm.value} -> {to.value}")
        prev = to.value
    if prev is not None and prev != sub.status:
        problems.append(f"transition history ends at {prev} but the execution is {sub.status}")
    views = {v.step_id: v for v in sub.step_views}
    executed = [s for s in sorted(sub.steps, key=lambda x: x.index) if s.disposition == "EXECUTE"]
    done = [s.step_id for s in executed if views.get(s.step_id) and views[s.step_id].status in DONE]
    for s in executed:
        v = views.get(s.step_id)
        if v is not None and v.status in DONE and any(d not in done for d in s.depends_on):
            problems.append(f"{s.step_id} completed before its predecessor {list(s.depends_on)} (out of order)")
    failed = sub.failure_step_id or next((s.step_id for s in executed if s.step_id not in done), None)
    last = next((sid for sid in reversed(done)), None)
    gate = ("NONE" if not sub.approval_id else sub.approval_decision if sub.approval_decision in (
        "PENDING", "GO", "REJECTED") else "OTHER")
    if gate == "REJECTED":
        problems.append("the subject's approval was rejected: its change is never replayed")
    decision: Literal["CHECKPOINTED", "OUT_OF_ORDER"] = "OUT_OF_ORDER" if problems else "CHECKPOINTED"
    envelope = K01Envelope.model_validate({
        "event_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-w24-checkpoint:{claim.claim_id}")),
        "event_type": "recovery.checkpoint_recorded", "schema_version": SCHEMA_VERSION,
        "tenant_id": inp.scope.tenant_id, "brand_id": inp.scope.brand_id, "niche_id": None,
        "property_id": inp.scope.property_id, "task_id": sub.execution_id, "correlation_id": sub.correlation_id,
        "causation_id": claim.claim_id, "actor_id": "agent:A03", "occurred_at": inp.as_of, "received_at": inp.as_of,
        "idempotency_key": claim.idempotency_key, "payload_ref": f"brain:{inp.execution_id}:checkpoint",
        "provenance": {"source_id": "central-brain:W24", "permission_ref": "policy.sandbox_execution"},
        "status": "rejected" if problems else "accepted", "trace_id": sub.correlation_id}).model_dump(mode="json")
    body = {"decision": decision, "problems": tuple(problems), "completed_steps": tuple(done),
            "last_completed_step": last, "failed_step": failed, "resume_from": None if problems else failed,
            "approval_gate": gate, "follow_up_event": envelope, "claim_sha256": claim.claim_sha256}
    out = Checkpoint(**body, checkpoint_sha256=_sha(body))
    if problems:
        return HandlerResult(ResultStatus.HELD, out, ("out-of-order recovery refused: " + "; ".join(problems),), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 3 + 5. A47 / O47 (W24): recovery disposition; resume or rollback plan --------------------------
class Disposition(SkillModel):
    disposition: Literal["RETRY_PROPOSED", "DEAD_LETTER", "BLOCKED", "RECONCILE_REQUIRED", "ESCALATE_TO_HUMAN",
                         "PAUSE_WRITES", "HOLD_SYSTEMIC"]
    category: Literal["transient", "permanent", "unauthorized", "ambiguous_side_effect", "corrupted", "storage",
                      "systemic", "unknown"]
    failure_class: str | None
    side_effect: Literal["none", "reversible_write", "irreversible"]
    retry_allowed: bool
    attempt: int | None
    max_retries: int
    prior_recovery_retries: int
    temporal_attempts_used: int | None
    schedule_s: tuple[float, ...]
    backoff: dict[str, Any]
    reasons: tuple[str, ...]
    hashes: dict[str, str]
    disposition_sha256: str


class Plan(SkillModel):
    kind: Literal["RESUME_PLAN", "ROLLBACK_PLAN", "NO_AUTOMATIC_ACTION"]
    requested_action: str
    resume_allowed: bool
    resume_from: str | None
    new_idempotency_key: str | None
    replay: Literal["NONE_FRESH_PLAN"] = "NONE_FRESH_PLAN"
    excluded_from_replay: tuple[str, ...]
    rollback_actions: tuple[dict[str, Any], ...]
    preconditions: tuple[str, ...]
    refusals: tuple[str, ...]
    requires_human: Literal[True] = True
    status: Literal["PENDING_HUMAN_APPROVAL"] = "PENDING_HUMAN_APPROVAL"
    manual_edits: Literal["AUDITED_ON_EXECUTION"] = "AUDITED_ON_EXECUTION"
    hashes: dict[str, str]
    plan_sha256: str


class Reconciliation(SkillModel):
    state: Literal["NO_SIDE_EFFECT", "RECONCILED_NOT_PUBLISHED", "RECONCILED_PUBLISHED", "RECONCILED_PREPARED_ONLY",
                   "UNKNOWN_SIDE_EFFECT_HOLD"]
    side_effect: Literal["none", "reversible_write", "irreversible"]
    receipts: tuple[dict[str, Any], ...]
    prepared_intents: tuple[dict[str, Any], ...]
    retry_allowed: bool
    republish: Literal[False] = False
    reasons: tuple[str, ...]
    hashes: dict[str, str]
    reconcile_sha256: str


class RecoveryInput(SkillModel):
    stage: Literal["disposition", "resume"]
    scope: ScopeRef
    request: RecoveryRequest
    claim: Claim
    checkpoint: Checkpoint
    subject: Subject
    history: tuple[HistoryEntry, ...] = ()
    watchdog: Watchdog
    disposition: Disposition | None = None
    reconciliation: Reconciliation | None = None


class RecoveryOutput(SkillModel):
    stage: Literal["disposition", "resume"]
    disposition: Disposition | None = None
    plan: Plan | None = None


def _failed_step(sub: Subject, failed: str | None) -> SubjectStep | None:
    return next((s for s in sub.steps if s.step_id == failed), None)


def classify(inp: RecoveryInput) -> Disposition:
    sub, req, cp, wd = inp.subject, inp.request, inp.checkpoint, inp.watchdog
    cls = sub.failure_class
    step = _failed_step(sub, cp.failed_step)
    side = step.side_effect if step else "none"
    view = next((v for v in sub.step_views if v.step_id == cp.failed_step), None)
    prior = sum(1 for h in inp.history if h.execution_id != inp.claim.claimed_by_execution_id
                and h.disposition == "RETRY_PROPOSED" and h.failed_step_id == cp.failed_step
                and h.approval_decision != "REJECTED")
    reasons: list[str] = []
    attempt = None
    schedule: tuple[float, ...] = ()
    if wd.frozen or wd.systemic:
        disp, cat = "HOLD_SYSTEMIC", "systemic"
        reasons.append(f"watchdog: {wd.reason}; no retry or resume until a named human resets the incident")
    elif req.trigger == "storage_failure":
        disp, cat = "PAUSE_WRITES", "storage"
        reasons.append("storage failure: pause new writes (plan only); restore with an integrity check first")
    elif req.trigger == "corrupted_job":
        disp, cat = "RECONCILE_REQUIRED", "corrupted"
        reasons.append("corrupted job: integrity check and manual reconciliation; never re-run blindly")
    elif side == "irreversible" or req.suspected_side_effect:
        disp, cat = "RECONCILE_REQUIRED", "ambiguous_side_effect"
        reasons.append("possible external side effect: reconcile against receipts; an irreversible action is never "
                       "retried blindly")
    elif sub.status == "CANCELLED":  # a cancellation is a decision, never a failure to retry around
        disp, cat = "BLOCKED", "permanent"
        reasons.append(f"subject was cancelled ({cls or 'no failure class'}): a cancelled run is never retried or "
                       "resumed; a new request is a new run")
    elif cls in UNAUTHORIZED:
        disp, cat = "BLOCKED", "unauthorized"
        reasons.append(f"{cls}: unauthorized -> block (retrying cannot change an authorization decision)")
    elif cls in PERMANENT:
        disp, cat = "BLOCKED", "permanent"
        reasons.append(f"{cls}: permanent -> block (a deterministic re-run gives the same result)")
    elif cls == "TIMEOUT" and sub.spec_workflow_id in ESCALATE_ON_TIMEOUT:
        disp, cat = "ESCALATE_TO_HUMAN", "transient"
        reasons.append(f"{sub.spec_workflow_id} exceptions: timeout -> escalate/hold; failed agent output is not "
                       "silently ignored")
    elif cls in TRANSIENT:
        cat = "transient"
        if prior >= MAX_RECOVERY_RETRIES:
            disp = "DEAD_LETTER"
            reasons.append(f"repeated failure: {prior} recovery retries already proposed (max "
                           f"{MAX_RECOVERY_RETRIES}) -> dead-letter")
        else:
            disp, attempt = "RETRY_PROPOSED", prior + 1
            schedule = tuple(backoff_delay_s(inp.claim.claim_id, n) for n in range(attempt, MAX_RECOVERY_RETRIES + 1))
            reasons.append(f"{cls}: transient -> bounded retry {attempt}/{MAX_RECOVERY_RETRIES} after "
                           f"{schedule[0]}s (exponential backoff with jitter; proposal pending a human)")
    else:
        disp, cat = "ESCALATE_TO_HUMAN", "unknown"
        reasons.append(f"failure class {cls or 'not recorded'}: cause unknown -> manual review")
    body = {"disposition": disp, "category": cat, "failure_class": cls, "side_effect": side,
            "retry_allowed": disp == "RETRY_PROPOSED", "attempt": attempt, "max_retries": MAX_RECOVERY_RETRIES,
            "prior_recovery_retries": prior, "temporal_attempts_used": view.attempt if view else None,
            "schedule_s": schedule, "backoff": dict(BACKOFF), "reasons": tuple(reasons),
            "hashes": {"claim": inp.claim.claim_sha256, "checkpoint": cp.checkpoint_sha256}}
    return Disposition(**body, disposition_sha256=_sha(body))


def plan_recovery(inp: RecoveryInput) -> Plan:
    d, rec, cp, req, sub, wd = (inp.disposition, inp.reconciliation, inp.checkpoint, inp.request, inp.subject,
                                inp.watchdog)
    assert d is not None and rec is not None
    refusals: list[str] = []
    if wd.frozen or wd.systemic:
        refusals.append("watchdog freeze / systemic incident: no resume until a named human resets it")
    elif not watchdog_healthy(wd):  # Batch 5 lane E: MISSING / STALE / INVALID / unreported -> resume holds
        refusals.append(f"watchdog state {wd.status or 'NOT_REPORTED'}"
                        f"{'' if wd.available else ' (unavailable)'}: resume holds until the independent watchdog "
                        "is readable, current and healthy (verify it manually)")
    if d.disposition != "RETRY_PROPOSED":
        refusals.append(f"disposition {d.disposition}: no automatic retry")
    if rec.state != "NO_SIDE_EFFECT":
        refusals.append(f"reconciliation {rec.state}: resume needs a state with no external side effect")
    if cp.approval_gate in ("PENDING", "REJECTED"):
        refusals.append(f"subject approval {cp.approval_gate}: an unapproved change is never replayed")
    views = {v.step_id: v.status for v in sub.step_views}
    unapproved = tuple(s for s in cp.completed_steps if views.get(s) in DONE)
    rollback: list[dict[str, Any]] = []
    if req.requested_action == "rollback":
        rollback.append({"action": "discard the subject's unapproved step outputs (record only; nothing deleted)",
                         "target": sub.execution_id, "irreversible": False, "requires_human": True})
        for i in rec.prepared_intents:
            rollback.append({"action": "cancel the prepared (never submitted) schedule intent",
                             "target": i.get("intent_id"), "irreversible": False, "requires_human": True})
        if rec.state in ("RECONCILED_PUBLISHED", "UNKNOWN_SIDE_EFFECT_HOLD"):
            rollback.append({"action": "an external effect cannot be rolled back automatically: correction or "
                                       "withdrawal through the corrective action, by a human",
                             "target": sub.asset_sha256, "irreversible": True, "requires_human": True})
    resume_ok = req.requested_action == "resume" and not refusals
    if req.requested_action == "resume" and refusals:
        kind = "NO_AUTOMATIC_ACTION"
    elif req.requested_action == "rollback":
        kind = "ROLLBACK_PLAN"
    elif req.requested_action == "resume":
        kind = "RESUME_PLAN"
    else:
        kind = "RESUME_PLAN" if not refusals else "NO_AUTOMATIC_ACTION"
    pre = ("a named human approves this plan (the requester cannot)",
           "re-check the watchdog freeze state at resume time (fail closed)",
           "the resumed run gets a fresh plan through every gate and a new idempotency key")
    body = {"kind": kind, "requested_action": req.requested_action,
            "resume_allowed": resume_ok or (req.requested_action == "assess" and not refusals),
            "resume_from": cp.resume_from if not refusals else None,
            "new_idempotency_key": derived_key(inp.claim.claim_id, "resume", d.attempt or 1) if not refusals else None,
            "excluded_from_replay": unapproved, "rollback_actions": tuple(rollback), "preconditions": pre,
            "refusals": tuple(refusals),
            "hashes": {"claim": inp.claim.claim_sha256, "checkpoint": cp.checkpoint_sha256,
                       "disposition": d.disposition_sha256, "reconcile": rec.reconcile_sha256}}
    return Plan(**body, plan_sha256=_sha(body))


def reliability_recovery(rt: StepRuntime, inp: RecoveryInput) -> HandlerResult:
    rt.use_tool("workflow checkpoint")
    if inp.stage == "disposition":
        rt.use_tool("retry")
        rt.use_tool("dead-letter")
        d = classify(inp)
        warn = () if d.disposition == "RETRY_PROPOSED" else (f"disposition {d.disposition}: {d.reasons[0]}",)
        return HandlerResult(ResultStatus.COMPLETED, RecoveryOutput(stage="disposition", disposition=d), warn, 1.0)
    if inp.disposition is None or inp.reconciliation is None:
        raise ValueError("resume stage needs the disposition and the reconciliation")
    rt.use_tool("restore tooling")
    p = plan_recovery(inp)
    return HandlerResult(ResultStatus.COMPLETED, RecoveryOutput(stage="resume", plan=p),
                         tuple(f"refused: {r}" for r in p.refusals), 1.0)


# ---- 4. A29 / C041: publication receipt verification (reconcile only) -------------------------------
class ReconcileInput(SkillModel):
    scope: ScopeRef
    subject: Subject
    disposition: Disposition
    suspected_side_effect: bool = False
    publish_records: tuple[dict[str, Any], ...] = ()
    schedule_intents: tuple[dict[str, Any], ...] = ()


def reconcile_receipts(rt: StepRuntime, inp: ReconcileInput) -> HandlerResult:
    rt.use_tool("publish receipt ledger")
    rt.use_tool("idempotency store")
    d = inp.disposition
    side = d.side_effect
    recs = [r for r in inp.publish_records if r.get("asset_sha256") == inp.subject.asset_sha256] \
        if inp.subject.asset_sha256 else []
    receipts = tuple({"idempotency_key_sha256": hashlib.sha256(str(r.get("idempotency_key")).encode()).hexdigest(),
                      "platform": r.get("platform"), "decision": r.get("decision"),
                      "has_receipt": bool(r.get("delivery_ref")), "synthetic": bool(r.get("synthetic", True))}
                     for r in recs)
    intents = tuple({"intent_id": str(i.get("intent_id")), "state": i.get("state"),
                     "publish_state": i.get("publish_state")} for i in inp.schedule_intents)
    reasons: list[str] = []
    if recs or side == "irreversible" or inp.suspected_side_effect:
        side = "irreversible" if (recs or side == "irreversible") else side
        allowed = [r for r in receipts if r["decision"] == "ALLOW"]
        if any(r["has_receipt"] for r in allowed):
            state = "RECONCILED_PUBLISHED"
            reasons.append("a delivery receipt exists: the effect happened; it is never repeated")
        elif allowed or not recs:
            state = "UNKNOWN_SIDE_EFFECT_HOLD"
            reasons.append("no delivery receipt for a possibly executed irreversible action: unknown side effect; "
                           "held for a human (never re-published)")
        else:
            state = "RECONCILED_NOT_PUBLISHED"
            reasons.append("only denied publish records: nothing was delivered")
    elif side == "reversible_write" or intents:
        state = "RECONCILED_PREPARED_ONLY"
        reasons.append(f"{len(intents)} prepared schedule intent(s), never submitted (publish_state NOT_PUBLISHED); "
                       "idempotent by key")
    else:
        state = "NO_SIDE_EFFECT"
        reasons.append("the failed step only wrote the execution record: no external side effect")
    body = {"state": state, "side_effect": side, "receipts": receipts, "prepared_intents": intents,
            "retry_allowed": state == "NO_SIDE_EFFECT" and d.retry_allowed, "reasons": tuple(reasons),
            "hashes": {"disposition": d.disposition_sha256}}
    out = Reconciliation(**body, reconcile_sha256=_sha(body))
    warn = (reasons[0],) if state == "UNKNOWN_SIDE_EFFECT_HOLD" else ()
    return HandlerResult(ResultStatus.COMPLETED, out, warn, 1.0)


# ---- 6. A44 / C042 (W24): incident report + corrective action ----------------------------------------
class IncidentInput(SkillModel):
    scope: ScopeRef
    as_of: str
    reviewer_role: str
    proposer_roles: tuple[str, ...]
    request: RecoveryRequest
    claim: Claim
    checkpoint: Checkpoint
    subject: Subject
    disposition: Disposition
    reconciliation: Reconciliation
    plan: Plan
    watchdog: Watchdog


class IncidentReport(SkillModel):
    incident_id: str
    severity: Literal["high", "medium", "low"]
    high_impact: bool
    summary: str
    root_cause_class: str | None
    timeline: tuple[dict[str, Any], ...]
    corrective_actions: tuple[dict[str, Any], ...]
    approval_level: Literal["sandbox_review", "L4_qualified_human"]
    silent_resume: Literal[False] = False
    watchdog: dict[str, Any]
    findings: tuple[dict[str, str], ...]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"] = "HOLD_FOR_HUMAN_APPROVAL"
    hashes: dict[str, str]
    report_sha256: str


def incident_report(rt: StepRuntime, inp: IncidentInput) -> HandlerResult:
    rt.use_tool("incident investigation")
    rt.use_tool("read-only trace review")
    if inp.reviewer_role in inp.proposer_roles:
        raise ValueError("the incident reviewer must not be a proposer of the recovery")
    d, rec, p, wd, sub = inp.disposition, inp.reconciliation, inp.plan, inp.watchdog, inp.subject
    chain_ok = (p.hashes.get("disposition") == d.disposition_sha256 and p.hashes.get("reconcile") == rec.reconcile_sha256
                and rec.hashes.get("disposition") == d.disposition_sha256
                and d.hashes.get("checkpoint") == inp.checkpoint.checkpoint_sha256
                and d.hashes.get("claim") == inp.claim.claim_sha256)
    if not chain_ok:
        raise ValueError("recovery hash chain mismatch")
    high = (d.disposition in ("HOLD_SYSTEMIC", "PAUSE_WRITES", "DEAD_LETTER")
            or rec.state in ("RECONCILED_PUBLISHED", "UNKNOWN_SIDE_EFFECT_HOLD") or d.category == "corrupted")
    sev: Literal["high", "medium", "low"] = "high" if high else "medium" if d.disposition != "RETRY_PROPOSED" else "low"
    actions: list[dict[str, Any]] = []

    def act(action: str, owner: str, irreversible: bool = False) -> None:
        actions.append({"action": action, "owner_role": owner, "requires_human": True, "irreversible": irreversible,
                        "status": "PROPOSED", "applied": False})

    if d.disposition == "RETRY_PROPOSED":
        act(f"approve bounded retry {d.attempt}/{d.max_retries} after {d.schedule_s[0]}s with a new idempotency key",
            "sandbox_approver")
    elif d.disposition == "DEAD_LETTER":
        act("move the event to the dead-letter record and investigate the repeated failure", "ops_owner")
    elif d.disposition == "BLOCKED":
        act("fix the authorization, policy or input cause; then submit a new request (never a forced retry)",
            "brand_admin")
    elif d.disposition == "RECONCILE_REQUIRED":
        act("reconcile the external state manually against the platform; record the outcome", "publishing_owner")
    elif d.disposition == "PAUSE_WRITES":
        act("pause new writes; restore storage from backup and verify integrity before resuming", "ops_owner")
    elif d.disposition == "HOLD_SYSTEMIC":
        act("resolve the watchdog incident and reset it as a named human before any resume", "ops_owner")
    else:
        act("a named human reviews the failed step; its output is not ignored", "sandbox_approver")
    if rec.state in ("RECONCILED_PUBLISHED", "UNKNOWN_SIDE_EFFECT_HOLD"):
        act("withdraw or correct the externally visible item if needed (C042 corrective action)", "publishing_owner",
            irreversible=True)
    findings: list[dict[str, str]] = []
    if not wd.available:
        findings.append({"rule": "watchdog.unavailable", "severity": "WARN",
                         "detail": "the watchdog state could not be read: a human must verify it before approving"})
    timeline = tuple({"seq": t.seq, "from": t.from_status, "to": t.to_status, "at": t.at} for t in sub.transitions)
    iid = f"rinc-{_sha([inp.claim.claim_id, d.disposition_sha256])[:16]}"
    summary = (f"{inp.request.trigger} on {sub.spec_workflow_id or '-'} execution {sub.execution_id} "
               f"({sub.failure_class or 'no failure class'} at {inp.checkpoint.failed_step or '-'}): "
               f"{d.disposition}; reconciliation {rec.state}; plan {p.kind}.")
    body = {"incident_id": iid, "severity": sev, "high_impact": high, "summary": summary,
            "root_cause_class": sub.failure_class, "timeline": timeline, "corrective_actions": tuple(actions),
            "approval_level": "L4_qualified_human" if high else "sandbox_review",
            "watchdog": wd.model_dump(mode="json"), "findings": tuple(findings),
            "hashes": {"claim": inp.claim.claim_sha256, "checkpoint": inp.checkpoint.checkpoint_sha256,
                       "disposition": d.disposition_sha256, "reconcile": rec.reconcile_sha256, "plan": p.plan_sha256}}
    out = IncidentReport(**body, report_sha256=_sha(body))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_recovery_skills::{name}"


W24 = frozenset({"W24"})
RECOVERY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A45", "C045", W24, ClaimInput, Claim,
                   frozenset({"queue and resource monitoring", "telemetry"}), processing_claim,
                   (_t("test_claim_is_idempotent_and_duplicate_is_a_noop_with_audit"),
                    _t("test_claim_refuses_missing_subject_and_recursive_recovery")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A03", "O03", W24, CheckpointInput, Checkpoint, frozenset({"workflow state", "task queue"}),
                   stage_checkpoint,
                   (_t("test_checkpoint_refuses_out_of_order_transitions"),
                    _t("test_checkpoint_records_k01_follow_up_event")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A47", "O47", W24, RecoveryInput, RecoveryOutput,
                   frozenset({"workflow checkpoint", "retry", "dead-letter", "restore tooling"}), reliability_recovery,
                   (_t("test_transient_retry_is_bounded_with_jitter_then_dead_letter"),
                    _t("test_permanent_and_unauthorized_failures_block"),
                    _t("test_watchdog_freeze_forces_hold_and_no_resume"),
                    _t("test_w07_timeout_escalates_to_a_human"),
                    _t("test_unapproved_resume_refused")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A29", "C041", W24, ReconcileInput, Reconciliation,
                   frozenset({"publish receipt ledger", "idempotency store"}), reconcile_receipts,
                   (_t("test_irreversible_action_never_retried_missing_receipt_holds"),
                    _t("test_reconcile_receipt_and_prepared_only_states")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A44", "C042", W24, IncidentInput, IncidentReport,
                   frozenset({"incident investigation", "read-only trace review"}), incident_report,
                   (_t("test_w24_chain_and_finalize"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["RECOVERY_IMPLEMENTATIONS", "BACKOFF", "MAX_RECOVERY_RETRIES", "DISPOSITIONS", "RECONCILE_STATES",
           "W24_GATES", "W24_EXCEPTIONS", "ESCALATE_ON_TIMEOUT", "event_key", "backoff_delay_s", "derived_key",
           "classify", "plan_recovery"]
