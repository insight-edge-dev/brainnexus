"""Sandbox implementations for W20 "Unified memory retrieval and context handoff" (+ T03 alignment).

A subject (a calendar entry or an earlier Central Brain execution) is handed to the receiving workflow
with a **Context Passport**: references to the authorized brand memory, prior human decisions, the
policy version and the gates, never the chat transcript. Five steps, three (role, capability) pairs in
the spec's order (the same handler serves both steps of a role, selected by ``stage``):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A48 Knowledge & Memory | C035 (W20 variant) | Context Passport with source IDs and versions |
| 2 | A46 Security & Access | O46 (W20 variant) | Authorized context envelope |
| 3 | A03 Orchestration | O03 (W20 variant) | Durable task record |
| 4 | A03 Orchestration | O03 (W20 variant) | Signed handoff receipt |
| 5 | A48 Knowledge & Memory | C035 (W20 variant) | Memory feedback record |

Rules (deterministic code, never an LLM):

* Retrieval is brand-scoped (R09-01): an item of another brand is excluded and reported, never used.
  Secret-like text and items tagged restricted are excluded from AI use. Retracted or superseded
  versions are never current. Generated drafts and unreviewed feedback are **hypotheses**, kept apart
  from approved facts.
* Missing mandatory context (the subject) holds the run (R09-02). The passport stays within the
  configured item limit while every essential source and decision link is kept (R09-05).
* The envelope is deny-by-default and never widens access: no grant is added, the receiver keeps its
  own registry allowlist, and a receiver that is not the registry owner of the target step is refused
  (unknown receiver: escalate to A03, never guess the owner).
* A subject whose approval was revoked (W26) is blocked with its dependent artifacts (R02-07).
* The receipt rejects stale or incomplete context and routes it back to the originating owner. Its
  seal is a SHA-256 digest of the canonical receipt; the sandbox holds no signing key, so it is **not**
  a cryptographic signature.
* Approved decisions are never overwritten: the feedback record lists them and proposes no change.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import Field, model_validator

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

PASSPORT_LIMIT = 24  # configured context limit (R09-05): items in one passport, essentials first
FACT_KINDS = ("knowledge", "guideline", "tone", "audience")
RESTRICTED_TAGS = frozenset({"restricted", "platform-restricted", "no-ai"})
SECRET_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|passwd)\s*[:=]\s*\S+"
    r"|\bbearer\s+[A-Za-z0-9._\-]{16,}|\bsk-[A-Za-z0-9]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b")
SEAL_KIND = "sha256-digest (sandbox: no signing key; not a cryptographic signature)"
W20_GATES = ("Clients stay separate, secrets are left out, and AI gets no restricted platform data.",
             "Access is denied unless granted; no agent gains rights.",
             "The task is recorded for good and does not rely on a chat.",
             "Context missing or requirement outdated: refuse and return it to its owner.",
             "Fact and assumption, accepted and rejected are told apart; an approved decision is never replaced "
             "quietly.")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", s.lower()) if len(t) > 2}


# ---- shared models ------------------------------------------------------------------------------------
class Subject(SkillModel):
    kind: Literal["calendar_entry", "execution"]
    subject_id: str = Field(min_length=1, max_length=64)
    found: bool
    brand_id: str = ""
    platform: str = ""
    workflow_id: str | None = None  # the workflow that produced the subject (execution) or will draft it
    status: str = ""
    version: int | None = None  # calendar entry optimistic version (stale detection at finalize)
    topic: str = ""
    approval_ids: tuple[str, ...] = ()  # decisions that govern the subject
    source_item_ids: tuple[str, ...] = ()  # memory items the subject was built on (essential links)
    asset_sha256: str | None = None


class MemoryItem(SkillModel):
    item_id: str
    brand_id: str
    kind: str
    title: str = ""
    source_ref: str
    version: int
    status: str
    trust: Literal["trusted", "quarantined"]
    tags: tuple[str, ...] = ()
    content_sha256: str
    created_at: str
    current: bool  # latest version of its chain
    secret_like: bool = False  # set by deterministic context code over the full content (never copied)


class Decision(SkillModel):
    approval_id: str
    decision: Literal["PENDING", "GO", "REJECTED", "REVOKED"]
    asset_sha256: str = ""
    level: str = ""
    decided_at: str | None = None
    revoked_reason: str | None = None


class PolicyPin(SkillModel):
    version: int = Field(ge=0)
    policy_sha256: str | None = None
    disabled_platforms: tuple[str, ...] = ()


class Receiver(SkillModel):
    """Resolved by deterministic code from the registry (target workflow step 1); never from agent output."""

    workflow_id: str
    step_index: int = Field(ge=1)
    role_id: str | None  # None: the registry has no owner for the step (unknown receiver)
    registry_owner_id: str | None
    capability_ids: tuple[str, ...] = ()  # exact (role, capability, workflow) mappings
    allowed_tools: tuple[str, ...] = ()
    expected_output: str = ""
    gate: str = ""


class SourceRef(SkillModel):
    item_id: str
    kind: str
    source_ref: str
    version: int
    content_sha256: str
    created_at: str
    classification: Literal["fact", "hypothesis"]
    essential: bool
    relevance: float


class Exclusion(SkillModel):
    item_id: str
    reason: str


class DecisionRef(SkillModel):
    approval_id: str
    decision: str
    asset_sha256: str
    decided_at: str | None
    binding: bool  # GO: an approved decision the receiver must respect


class ContextPassport(SkillModel):
    passport_id: str
    task: dict[str, Any]
    scope: dict[str, Any]
    subject: dict[str, Any]
    sources: tuple[SourceRef, ...]
    hypotheses: tuple[SourceRef, ...]
    decisions: tuple[DecisionRef, ...]
    excluded: tuple[Exclusion, ...]
    conflicts: tuple[dict[str, Any], ...]
    versions: dict[str, Any]
    gates: tuple[str, ...]
    expected_output: str
    next_owner: str
    due_date: str | None
    state: Literal["PASSPORT_ISSUED"]
    limit: int
    trimmed: int = Field(ge=0)
    transcript_used: Literal[False] = False
    passport_sha256: str


# ---- 1 / 5. A48 / C035 (W20): Context Passport, then memory feedback -----------------------------------
class MemoryInput(SkillModel):
    stage: Literal["passport", "feedback"]
    scope: dict[str, Any]  # tenant_id, brand_id, property_id, platform, channel_id
    purpose: str = Field(default="", max_length=300)
    target_workflow_id: str = ""
    due_date: str | None = None
    subject: Subject | None = None
    memory: tuple[MemoryItem, ...] = ()
    decisions: tuple[Decision, ...] = ()
    policy: PolicyPin | None = None
    receiver: Receiver | None = None
    versions: dict[str, Any] = {}
    limit: int = Field(default=PASSPORT_LIMIT, ge=1, le=200)
    # feedback stage
    passport: ContextPassport | None = None
    receipt_sha256: str | None = None
    receipt_accepted: bool | None = None


class MemoryFeedback(SkillModel):
    facts_used: tuple[str, ...]
    hypotheses_labelled: tuple[str, ...]
    accepted_decisions: tuple[str, ...]
    rejected_decisions: tuple[str, ...]  # REJECTED and REVOKED
    pending_decisions: tuple[str, ...]
    conflict_tickets: tuple[dict[str, Any], ...]
    excluded_count: int
    overwrites: tuple[str, ...] = Field(default=(), max_length=0)  # approved decisions are never overwritten
    promotions: tuple[str, ...] = Field(default=(), max_length=0)  # no hypothesis becomes a fact here
    note: str


class MemoryOutput(SkillModel):
    stage: Literal["passport", "feedback"]
    passport: ContextPassport | None = None
    feedback: MemoryFeedback | None = None
    receipt_sha256: str | None = None
    decision: Literal["PASSPORT_ISSUED", "HOLD_FOR_HUMAN_APPROVAL", "HOLD"]
    asset_sha256: str
    feedback_sha256: str | None = None

    @model_validator(mode="after")
    def _stage_payload(self) -> "MemoryOutput":
        if self.stage == "passport" and (self.passport is None or self.feedback is not None):
            raise ValueError("passport stage carries exactly the passport")
        if self.stage == "feedback" and (self.feedback is None or self.receipt_sha256 is None):
            raise ValueError("feedback stage carries the feedback record and the receipt hash")
        return self


def _classify(item: MemoryItem, brand: str) -> tuple[str | None, str | None]:
    """-> (classification, exclusion reason); exactly one is set."""
    if item.brand_id != brand:
        return None, "other brand: cross-brand retrieval denied (R09-01)"
    if item.status == "retracted":
        return None, "retracted (revoked source)"
    if not item.current:
        return None, "superseded by a newer version"
    if item.secret_like or SECRET_RE.search(item.title):
        return None, "secret-like content excluded from AI context"
    if RESTRICTED_TAGS & set(item.tags):
        return None, "restricted platform data excluded from AI use"
    if item.kind in FACT_KINDS and item.trust == "trusted" and item.status == "active":
        return "fact", None
    if item.kind in ("content_history", "feedback"):
        return "hypothesis", None  # generated drafts / reviewer notes: never approved truth
    return None, f"not eligible for retrieval ({item.kind}/{item.status})"


def _passport(rt: StepRuntime, inp: MemoryInput) -> HandlerResult:
    rt.use_tool("scoped document and knowledge retrieval")
    rt.use_tool("versioned memory store")
    subj, recv = inp.subject, inp.receiver
    if subj is None or not subj.found:
        return HandlerResult(ResultStatus.HELD, MemoryOutput(
            stage="passport", decision="HOLD", asset_sha256=_sha(["missing", inp.scope]),
            passport=_empty_passport(inp)), ("missing mandatory context: the handoff subject was not found in this "
                                             "brand scope (R09-02); routed to the originating owner",), 0.0)
    if subj.brand_id and subj.brand_id != inp.scope.get("brand_id"):
        raise PermissionError("subject belongs to another brand: cross-brand handoff denied (R09-01)")
    brand = str(inp.scope.get("brand_id") or "")
    essential_ids = set(subj.source_item_ids)
    topic = _tokens(subj.topic + " " + inp.purpose)
    facts: list[SourceRef] = []
    hyps: list[SourceRef] = []
    excluded: list[Exclusion] = []
    seen_titles: dict[tuple[str, str], MemoryItem] = {}
    conflicts: list[dict[str, Any]] = []
    for it in sorted(inp.memory, key=lambda m: (m.created_at, m.item_id)):
        cls, reason = _classify(it, brand)
        if reason is not None:
            excluded.append(Exclusion(item_id=it.item_id, reason=reason))
            continue
        tags = set(it.tags)
        overlap = len(topic & (_tokens(it.title) | {t.lower() for t in tags}))
        ref = SourceRef(item_id=it.item_id, kind=it.kind, source_ref=it.source_ref, version=it.version,
                        content_sha256=it.content_sha256, created_at=it.created_at, classification=cls,
                        essential=it.item_id in essential_ids, relevance=round(min(1.0, overlap / 3), 3))
        if cls == "fact":
            key = (it.kind, (it.title or "").strip().lower())
            prior = seen_titles.get(key) if key[1] else None
            if prior is not None and prior.content_sha256 != it.content_sha256:
                conflicts.append({"ticket": f"conflict-{_sha([prior.item_id, it.item_id])[:12]}", "kind": it.kind,
                                  "title": it.title, "item_ids": [prior.item_id, it.item_id],
                                  "resolution": "conflicting memoranda: both kept out of the binding context; a "
                                                "brand editor decides which version is current"})
            seen_titles[key] = it
            facts.append(ref)
        else:
            hyps.append(ref)
    ticket_of = {i: c["ticket"] for c in conflicts for i in c["item_ids"]}
    conflicted = set(ticket_of)
    for f in facts:
        if f.item_id in conflicted:
            excluded.append(Exclusion(item_id=f.item_id, reason=f"conflicting memoranda ({ticket_of[f.item_id]})"))
    facts = [f for f in facts if f.item_id not in conflicted]
    missing_essentials = sorted(essential_ids - {f.item_id for f in facts} - {e.item_id for e in excluded})
    blocked_essentials = sorted(essential_ids & {e.item_id for e in excluded})
    decisions = tuple(DecisionRef(approval_id=d.approval_id, decision=d.decision, asset_sha256=d.asset_sha256,
                                  decided_at=d.decided_at, binding=d.decision == "GO")
                      for d in inp.decisions if d.approval_id in set(subj.approval_ids))
    # R09-05: essentials (the subject's own sources) always stay; the rest fill the limit by relevance.
    ess = [f for f in facts if f.essential]
    rest = sorted([f for f in facts if not f.essential], key=lambda f: (-f.relevance, f.created_at, f.item_id))
    room = max(0, inp.limit - len(ess) - len(decisions))
    kept_facts = ess + rest[:room]
    hyp_room = max(0, inp.limit - len(kept_facts) - len(decisions))
    hyps_sorted = sorted(hyps, key=lambda h: (-h.relevance, h.created_at, h.item_id))
    kept_hyps = hyps_sorted[:hyp_room]
    trimmed = (len(rest) - len(rest[:room])) + (len(hyps) - len(kept_hyps))
    warnings: list[str] = []
    if len(ess) + len(decisions) > inp.limit:
        return HandlerResult(ResultStatus.HELD, MemoryOutput(
            stage="passport", decision="HOLD", asset_sha256=_sha(["limit", subj.subject_id]),
            passport=_empty_passport(inp)),
            (f"context limit {inp.limit} is smaller than the {len(ess) + len(decisions)} essential source and "
             "decision links (R09-05); raise the limit or split the task",), 0.0)
    if blocked_essentials:
        warnings.append(f"{len(blocked_essentials)} source(s) the subject was built on are no longer usable "
                        f"({', '.join(blocked_essentials[:5])}): revalidate before reuse")
    if missing_essentials:
        warnings.append(f"{len(missing_essentials)} source(s) the subject was built on were not found in brand memory")
    if conflicts:
        warnings.append(f"{len(conflicts)} conflict ticket(s) raised for conflicting memoranda")
    task = {"origin_workflow_id": "W20", "target_workflow_id": inp.target_workflow_id,
            "receiver_role_id": recv.role_id if recv else None,
            "receiver_capability_ids": list(recv.capability_ids) if recv else [],
            "objective": inp.purpose, "subject_kind": subj.kind, "subject_id": subj.subject_id}
    body = {
        "task": task, "scope": {**inp.scope, "niche_id": None},
        "subject": {"kind": subj.kind, "subject_id": subj.subject_id, "platform": subj.platform,
                    "workflow_id": subj.workflow_id, "status": subj.status, "version": subj.version,
                    "asset_sha256": subj.asset_sha256, "blocked_sources": blocked_essentials,
                    "missing_sources": missing_essentials},
        "sources": [f.model_dump(mode="json") for f in kept_facts],
        "hypotheses": [h.model_dump(mode="json") for h in kept_hyps],
        "decisions": [d.model_dump(mode="json") for d in decisions],
        "excluded": [e.model_dump(mode="json") for e in excluded], "conflicts": conflicts,
        "versions": {**inp.versions, "policy_version": inp.policy.version if inp.policy else 0,
                     "policy_sha256": inp.policy.policy_sha256 if inp.policy else None},
        "gates": list(W20_GATES) + ([recv.gate] if recv and recv.gate else []),
        "expected_output": recv.expected_output if recv else "", "next_owner": recv.role_id if recv else "A03",
        "due_date": inp.due_date, "state": "PASSPORT_ISSUED", "limit": inp.limit, "trimmed": trimmed,
        "transcript_used": False}
    sha = _sha(body)
    passport = ContextPassport(passport_id=f"cp-{sha[:16]}", passport_sha256=sha, **body)
    out = MemoryOutput(stage="passport", passport=passport, decision="PASSPORT_ISSUED", asset_sha256=sha)
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(warnings), 0.9)


def _empty_passport(inp: MemoryInput) -> ContextPassport:
    body = {"task": {"origin_workflow_id": "W20", "target_workflow_id": inp.target_workflow_id},
            "scope": {**inp.scope, "niche_id": None}, "subject": {}, "sources": [], "hypotheses": [],
            "decisions": [], "excluded": [], "conflicts": [], "versions": dict(inp.versions), "gates": list(W20_GATES),
            "expected_output": "", "next_owner": "A03", "due_date": inp.due_date, "state": "PASSPORT_ISSUED",
            "limit": inp.limit, "trimmed": 0, "transcript_used": False}
    sha = _sha(body)
    return ContextPassport(passport_id=f"cp-{sha[:16]}", passport_sha256=sha, **body)


def _feedback(rt: StepRuntime, inp: MemoryInput) -> HandlerResult:
    rt.use_tool("versioned memory store")
    pp = inp.passport
    if pp is None or not inp.receipt_sha256 or inp.receipt_accepted is not True:
        raise ValueError("feedback needs the passport and an accepted handoff receipt")
    fb = MemoryFeedback(
        facts_used=tuple(s.item_id for s in pp.sources), hypotheses_labelled=tuple(h.item_id for h in pp.hypotheses),
        accepted_decisions=tuple(d.approval_id for d in pp.decisions if d.decision == "GO"),
        rejected_decisions=tuple(d.approval_id for d in pp.decisions if d.decision in ("REJECTED", "REVOKED")),
        pending_decisions=tuple(d.approval_id for d in pp.decisions if d.decision == "PENDING"),
        conflict_tickets=pp.conflicts, excluded_count=len(pp.excluded),
        note=("facts and hypotheses kept apart; accepted and rejected decisions kept apart; no approved decision "
              "overwritten; no hypothesis promoted to fact (promotion needs a brand editor)"))
    fsha = _sha([pp.passport_sha256, inp.receipt_sha256, fb.model_dump(mode="json")])
    out = MemoryOutput(stage="feedback", feedback=fb, receipt_sha256=inp.receipt_sha256,
                       decision="HOLD_FOR_HUMAN_APPROVAL", asset_sha256=pp.passport_sha256, feedback_sha256=fsha)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.9)


def memory_context(rt: StepRuntime, inp: MemoryInput) -> HandlerResult:
    return _passport(rt, inp) if inp.stage == "passport" else _feedback(rt, inp)


# ---- 2. A46 / O46 (W20): authorized context envelope -------------------------------------------------
class EnvelopeInput(SkillModel):
    scope: dict[str, Any]
    passport: ContextPassport
    receiver: Receiver
    policy: PolicyPin


class EnvelopeOutput(SkillModel):
    envelope_id: str
    passport_sha256: str
    receiver_role_id: str
    receiver_capability_id: str
    target_workflow_id: str
    scope: dict[str, Any]
    allowed_refs: tuple[dict[str, Any], ...]
    denied_refs: tuple[Exclusion, ...]
    tools: tuple[str, ...]  # the receiver's own registry allowlist, unchanged
    added_grants: tuple[str, ...] = Field(default=(), max_length=0)  # no access expansion
    default: Literal["deny"] = "deny"
    envelope_sha256: str


def context_envelope(rt: StepRuntime, inp: EnvelopeInput) -> HandlerResult:
    rt.use_tool("IAM grant metadata")
    rt.use_tool("security audit console")
    pp, recv = inp.passport, inp.receiver
    if not recv.role_id or recv.role_id != recv.registry_owner_id:
        raise PermissionError(f"unknown receiver for {recv.workflow_id} step {recv.step_index}: escalated to the "
                              "Orchestration Agent (A03); the owner is never guessed")
    if not recv.capability_ids:
        raise PermissionError(f"no exact ({recv.role_id}, capability, {recv.workflow_id}) mapping: handoff refused")
    if pp.scope.get("tenant_id") != inp.scope.get("tenant_id") or pp.scope.get("brand_id") != inp.scope.get("brand_id"):
        raise PermissionError("passport scope differs from the execution scope: denied")
    platform = (pp.subject or {}).get("platform") or ""
    if platform and platform in inp.policy.disabled_platforms:
        raise PermissionError(f"{platform} is disabled by brand policy v{inp.policy.version}: handoff refused")
    revoked = [d.approval_id for d in pp.decisions if d.decision == "REVOKED"]
    if revoked:
        raise PermissionError(f"the subject's approval {revoked[0]} was revoked by policy: the subject and its "
                              "dependent artifacts are blocked from further use (R02-07)")
    allowed: list[dict[str, Any]] = []
    denied: list[Exclusion] = list(pp.excluded)
    for s in pp.sources:
        allowed.append({"ref": s.item_id, "kind": s.kind, "version": s.version, "use": "fact",
                        "content_sha256": s.content_sha256})
    for h in pp.hypotheses:
        allowed.append({"ref": h.item_id, "kind": h.kind, "version": h.version, "use": "hypothesis (not binding)",
                        "content_sha256": h.content_sha256})
    for d in pp.decisions:
        allowed.append({"ref": d.approval_id, "kind": "decision", "use": "binding" if d.binding else "informative",
                        "decision": d.decision, "content_sha256": d.asset_sha256})
    cap = sorted(recv.capability_ids)[0]
    body = {"passport_sha256": pp.passport_sha256, "receiver_role_id": recv.role_id, "receiver_capability_id": cap,
            "target_workflow_id": recv.workflow_id,
            "scope": {k: pp.scope.get(k) for k in ("tenant_id", "brand_id", "property_id", "niche_id")},
            "allowed_refs": allowed, "denied_refs": [d.model_dump(mode="json") for d in denied],
            "tools": sorted(recv.allowed_tools)}
    sha = _sha(body)
    out = EnvelopeOutput(envelope_id=f"env-{sha[:16]}", envelope_sha256=sha, **body)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


# ---- 3 / 4. A03 / O03 (W20): durable task record, then handoff receipt --------------------------------
class TaskRecord(SkillModel):
    task_id: str
    scope: dict[str, Any]  # five-part: tenant, brand, property, niche, role (receiver)
    origin_workflow_id: Literal["W20"]
    target_workflow_id: str
    target_step_index: int
    receiver_role_id: str
    capability_id: str  # explicit capability (T03)
    originating_owner: str
    objective: str
    passport_sha256: str
    envelope_sha256: str
    context_version: str
    policy_sha256: str | None
    registry_sha256: str
    due_date: str | None
    state: Literal["READY_FOR_HANDOFF"]
    checkpoints: tuple[str, ...]
    lineage: dict[str, Any]
    depends_on_transcript: Literal[False] = False
    record_sha256: str


class HandoffReceipt(SkillModel):
    receipt_id: str
    task_id: str
    record_sha256: str
    accepted: bool
    checks: dict[str, bool]
    route_back_to: str | None
    reasons: tuple[str, ...]
    seal_kind: str
    seal: str


class TaskInput(SkillModel):
    stage: Literal["task_record", "receipt"]
    task_id: str
    originating_owner: str
    execution_id: str
    passport: ContextPassport
    envelope: EnvelopeOutput
    receiver: Receiver
    plan: dict[str, Any]  # context_version, registry_sha256, workflow_id, step ids
    record: TaskRecord | None = None


class TaskOutput(SkillModel):
    stage: Literal["task_record", "receipt"]
    record: TaskRecord | None = None
    receipt: HandoffReceipt | None = None
    asset_sha256: str

    @model_validator(mode="after")
    def _stage_payload(self) -> "TaskOutput":
        if self.stage == "task_record" and (self.record is None or self.receipt is not None):
            raise ValueError("task_record stage carries exactly the record")
        if self.stage == "receipt" and self.receipt is None:
            raise ValueError("receipt stage carries the receipt")
        return self


def _record(inp: TaskInput) -> TaskRecord:
    pp, env, recv, plan = inp.passport, inp.envelope, inp.receiver, inp.plan
    body = {"task_id": inp.task_id,
            "scope": {"tenant_id": pp.scope.get("tenant_id"), "brand_id": pp.scope.get("brand_id"),
                      "property_id": pp.scope.get("property_id"), "niche_id": None, "role_id": env.receiver_role_id},
            "origin_workflow_id": "W20", "target_workflow_id": env.target_workflow_id,
            "target_step_index": recv.step_index, "receiver_role_id": env.receiver_role_id,
            "capability_id": env.receiver_capability_id, "originating_owner": inp.originating_owner,
            "objective": str(pp.task.get("objective") or ""), "passport_sha256": pp.passport_sha256,
            "envelope_sha256": env.envelope_sha256, "context_version": str(plan.get("context_version") or ""),
            "policy_sha256": pp.versions.get("policy_sha256"),
            "registry_sha256": str(plan.get("registry_sha256") or ""),
            "due_date": pp.due_date, "state": "READY_FOR_HANDOFF",
            "checkpoints": ["passport issued", "envelope authorized", "task record written"],
            "lineage": {"execution_id": inp.execution_id, "steps": list(plan.get("step_ids") or []),
                        "subject": {"kind": pp.subject.get("kind"), "subject_id": pp.subject.get("subject_id")}},
            "depends_on_transcript": False}
    return TaskRecord(record_sha256=_sha(body), **body)


def task_handoff(rt: StepRuntime, inp: TaskInput) -> HandlerResult:
    if inp.stage == "task_record":
        rt.use_tool("workflow state")
        rt.use_tool("task queue")
        rec = _record(inp)
        return HandlerResult(ResultStatus.COMPLETED, TaskOutput(stage="task_record", record=rec,
                                                                asset_sha256=rec.record_sha256), (), 0.95)
    rt.use_tool("agent capability registry")
    rt.use_tool("workflow state")
    rec, pp, env, recv, plan = inp.record, inp.passport, inp.envelope, inp.receiver, inp.plan
    if rec is None:
        raise ValueError("receipt needs the durable task record")
    expected = _record(inp)
    checks = {
        "record_intact": rec == expected,
        "passport_pinned": rec.passport_sha256 == pp.passport_sha256 == env.passport_sha256,
        "envelope_pinned": rec.envelope_sha256 == env.envelope_sha256,
        "receiver_is_registry_owner": bool(recv.role_id) and recv.role_id == recv.registry_owner_id
        == rec.receiver_role_id,
        "capability_explicit_and_mapped": rec.capability_id in recv.capability_ids,
        "context_current": rec.context_version == str(pp.versions.get("context_version") or "")
        == str(plan.get("context_version") or ""),
        "registry_current": rec.registry_sha256 == str(pp.versions.get("registry_sha256") or "")
        == str(plan.get("registry_sha256") or ""),
        "subject_present": bool(pp.subject.get("subject_id")),
        "no_transcript_dependency": rec.depends_on_transcript is False and pp.transcript_used is False,
        "scope_matches": rec.scope.get("tenant_id") == env.scope.get("tenant_id")
        and rec.scope.get("brand_id") == env.scope.get("brand_id"),
    }
    failed = tuple(k for k, ok in checks.items() if not ok)
    accepted = not failed
    body = {"task_id": rec.task_id, "record_sha256": rec.record_sha256, "accepted": accepted, "checks": checks,
            "route_back_to": None if accepted else inp.originating_owner,
            "reasons": tuple(f"check failed: {k}" for k in failed), "seal_kind": SEAL_KIND}
    seal = _sha(body)
    receipt = HandoffReceipt(receipt_id=f"rcpt-{seal[:16]}", seal=seal, **body)
    out = TaskOutput(stage="receipt", receipt=receipt, asset_sha256=seal)
    if not accepted:
        return HandlerResult(ResultStatus.HELD, out,
                             (f"handoff rejected ({', '.join(failed)}): stale or missing context routed back to "
                              f"the originating owner {inp.originating_owner}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


def _t(name: str) -> str:
    return f"test_cb_handoff_skills::{name}"


W20 = frozenset({"W20"})
HANDOFF_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A48", "C035", W20, MemoryInput, MemoryOutput,
                   frozenset({"scoped document and knowledge retrieval", "versioned memory store"}), memory_context,
                   (_t("test_passport_scopes_classifies_and_excludes"),
                    _t("test_passport_limit_keeps_essentials_and_holds_missing_subject"),
                    _t("test_feedback_separates_and_never_overwrites")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A46", "O46", W20, EnvelopeInput, EnvelopeOutput,
                   frozenset({"IAM grant metadata", "security audit console"}), context_envelope,
                   (_t("test_envelope_denies_by_default_and_refuses_unknown_receiver"),
                    _t("test_envelope_blocks_revoked_subject_and_disabled_platform")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A03", "O03", W20, TaskInput, TaskOutput,
                   frozenset({"workflow state", "task queue", "agent capability registry"}), task_handoff,
                   (_t("test_task_record_and_receipt_pin_hashes"),
                    _t("test_receipt_rejects_stale_context_and_routes_back")), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["HANDOFF_IMPLEMENTATIONS", "PASSPORT_LIMIT", "SEAL_KIND", "SECRET_RE", "W20_GATES"]
