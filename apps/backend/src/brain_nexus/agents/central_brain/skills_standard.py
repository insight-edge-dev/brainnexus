"""W06 "Standard cross-department content pipeline" (sandbox, pre-T00): W06 variants and the two new handlers.

W06 composes capabilities that already exist. Most steps are **variants**: the same handler, input and output
models as the workflow that introduced them, declared for W06 as well (the planner routes a workflow step only
to an implementation declared for that workflow). No new (role, capability) pair becomes executable.

| Step | Owner | Capability | Implementation |
|---|---|---|---|
| 1 Work plan + context passport | A03 | O03 | **new** ``work_plan`` (W06 input contract + passport reference) |
| 2 Editorial strategy | A14 | C018 | variant of W12 ``editorial_brief`` |
| 3 Versioned draft | A15 | C096 (WhatsApp) | variant of W12 ``draft_copy`` |
| 4 Fact-check report | A16 | C038 | already declared for W06 (``skills_factcheck``) |
| 5 Creative package | A18 | C023 | variant of W10 ``visual_concept`` (companion card spec, not rendered) |
| 6 Versioned publish candidate | A28 | C036 | variant of W12 ``adapt_for_channel`` |
| 7 Approval/hold/block record | A41 | O41 | **new** ``compliance_record`` (W26 brand policy on the exact hash) |
| 8 Verified placement | A29 | C040 | not a W06 step: blocked until a human approves; then W14 prepares it |
| 9 / 10 Performance / learning | A38 / A40 | - | not reached: they need a real publication, which cannot happen |

YouTube (Batch 4 lane D, ``w06_youtube``): ``short_video`` / ``long_video`` entries use YouTube-scoped W06 variants
of A15 C021 / C058 and A28 C027 and hold at the creative step until an owner-approved YouTube creative profile
exists; any other YouTube format is HELD (``NO_EXECUTABLE_AGENT``). C057 has no implementation. C065 (Google /
Search article) belongs to W11.

Deterministic code only; no provider call in the new handlers. The compliance record never approves: the best
outcome is HOLD_FOR_HUMAN_APPROVAL of the exact candidate hash by an independent named human.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import (
    FINANCE_DISCLAIMER,
    brand_policy_findings,
    claim_ledger,
    content_policy,
)
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import DraftSentence, HandlerResult, SkillModel, StepRuntime

W06 = frozenset({"W06"})
MISSING_IN_WORDS = {"topic_knowledge": "there is no approved knowledge about this subject yet"}  # a person reads the reason
MAX_REDRAFT_ROUNDS = 1  # one deterministic redraft after a fact-check return; then HELD with the claims listed
W06_GATES = {
    1: "The input is complete, and the permission and policy versions in force are known.",
    2: "Copied content needs added value; fact and opinion are told apart.",
    3: "Each important claim has its source; nothing is predicted without proof.",
    4: "A critical claim without proof stops the piece; it goes back to its author.",
    5: "It fits the brand and its rights are cleared; each platform gets its own version.",
    6: "The platform can do this and its rules of today were checked.",
    7: "Someone independent approves this exact file; no required review can be skipped.",
    8: "Right before publishing: approval still valid and not published already.",
    9: "Metric definitions and the age of the data are kept.",
    10: "Fact and assumption are marked; approved prompts are not changed directly.",
}
NOT_REACHED = {
    8: "publishing role: live publishing is OFF; after a human GO of the exact hash, scheduling is prepared "
       "(never submitted) through W14",
    9: "needs a real publication and its native analytics; none exists in the sandbox, so no performance record "
       "is produced (nothing is fabricated)",
    10: "needs a performance record; not reached, no learning ticket or prompt change is proposed",
}


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


# ---- A03 / O03 (W06 variant, new handler): work plan + context passport ----------------------------------
class WorkPlanInput(SkillModel):
    entry: dict[str, Any]  # the calendar entry (status DRAFTING while this run owns it)
    opportunity: dict[str, Any]  # how the opportunity was approved (W05 portfolio approval or a human entry)
    passport: dict[str, Any] | None  # an accepted W20 handoff for this entry, if any
    policy: dict[str, Any] | None  # current brand policy version (version 0 = no brand policy yet)
    channel_in_scope: bool
    knowledge_ids: tuple[str, ...]
    missing_context: tuple[str, ...]
    notes_waiting: int = 0  # approved notes held back because nobody has said whether AI may read them
    context_version: str
    registry_sha256: str
    steps: tuple[dict[str, Any], ...]  # step_id, index, role_id, capability_id, disposition (from the plan)
    redraft: dict[str, Any]  # round, redraft_of, exclude_item_ids


class WorkPlanOutput(SkillModel):
    decision: Literal["READY", "HELD"]
    checks: dict[str, bool]
    problems: tuple[str, ...]
    work_plan: tuple[dict[str, Any], ...]
    passport: dict[str, Any]
    opportunity: dict[str, Any]
    policy_version: int | None
    policy_sha256: str | None
    revision: int
    work_plan_sha256: str


def _opportunity_ok(op: dict[str, Any]) -> tuple[bool, str]:
    if op.get("basis") == "W05_portfolio":
        appr = op.get("portfolio_approval") or {}
        if not op.get("decision_sha256"):
            return False, "W05 entry without a decision hash"
        if appr.get("decision") != "GO" or not appr.get("approver_human"):
            return False, f"portfolio approval is {appr.get('decision') or 'missing'}; a human GO is required"
        if appr.get("expired"):
            return False, "portfolio approval expired: stale brief must be revalidated"
        return True, "W05 portfolio approved by a human"
    if op.get("basis") == "human_entry":
        if str(op.get("created_by") or "").startswith("agent:"):
            return False, "entry was created by an agent without a portfolio approval"
        return True, "calendar entry created by a human editor (no W05 score)"
    return False, "no approved opportunity"


def work_plan(rt: StepRuntime, inp: WorkPlanInput) -> HandlerResult:
    from brain_nexus.agents.central_brain.topic_choice import waits_for_answer

    rt.use_tool("task queue")
    rt.use_tool("workflow state")
    rt.use_tool("agent capability registry")
    entry, problems = inp.entry, []
    opp_ok, opp_note = _opportunity_ok(inp.opportunity)
    policy = inp.policy or {}
    rd = inp.redraft
    checks = {
        "approved_opportunity": opp_ok,
        "entry_in_drafting": entry.get("status") == "DRAFTING",
        "input_contract_complete": bool(entry.get("topic")) and bool(inp.knowledge_ids) and not inp.missing_context,
        "permission_resolved": inp.channel_in_scope,
        "policy_version_resolved": isinstance(policy.get("version"), int),
        "registry_pinned": len(inp.registry_sha256) == 64,
        "redraft_bounded": int(rd.get("round", 0)) <= MAX_REDRAFT_ROUNDS
        and (int(rd.get("round", 0)) == 0 or (bool(rd.get("redraft_of")) and bool(rd.get("exclude_item_ids")))),
    }
    if not opp_ok:
        problems.append(opp_note)
    if not checks["entry_in_drafting"]:
        problems.append(f"entry is {entry.get('status')}, not DRAFTING")
    if not checks["input_contract_complete"]:
        problems.append("input contract incomplete: " + ", ".join(
            [x for x in (None if entry.get("topic") else "topic", None if inp.knowledge_ids else "approved knowledge")
             if x] + [MISSING_IN_WORDS.get(m, f"missing {m}") for m in inp.missing_context])
            + (f"; {waits_for_answer(inp.notes_waiting)}" if inp.notes_waiting and not inp.knowledge_ids else ""))
    if not checks["permission_resolved"]:
        problems.append("channel is not in the authorized scope")
    if not checks["policy_version_resolved"]:
        problems.append("brand policy version could not be resolved")
    if not checks["redraft_bounded"]:
        problems.append("redraft beyond the single bounded round")
    plan = tuple({"step_id": s["step_id"], "index": s["index"], "owner": s["role_id"],
                  "capability_id": s.get("capability_id"), "disposition": s["disposition"],
                  "gate": W06_GATES.get(int(s["index"]), ""),
                  "note": NOT_REACHED.get(int(s["index"])) if s["disposition"] != "EXECUTE" else None}
                 for s in inp.steps)
    if inp.passport:
        passport = {"kind": "W20_handoff", "task_id": inp.passport.get("task_id"),
                    "status": inp.passport.get("status"), "passport_sha256": inp.passport.get("passport_sha256"),
                    "context_version": inp.context_version}
    else:  # a reference to the assembled context (source IDs + versions), not a copy and not a W20 handoff
        passport = {"kind": "assembled_context_reference", "task_id": None, "status": "ASSEMBLED",
                    "passport_sha256": _sha({"context_version": inp.context_version,
                                             "knowledge_ids": sorted(inp.knowledge_ids),
                                             "policy_sha256": policy.get("policy_sha256"),
                                             "registry_sha256": inp.registry_sha256}),
                    "context_version": inp.context_version}
    passport["source_ids"] = sorted(inp.knowledge_ids)
    passport["excluded_item_ids"] = sorted(rd.get("exclude_item_ids") or [])
    opportunity = {**inp.opportunity, "approved": opp_ok, "note": opp_note}
    body = {"entry_id": entry.get("entry_id"), "plan": plan, "passport": passport, "checks": checks,
            "revision": int(rd.get("round", 0)) + 1}
    out = WorkPlanOutput(
        decision="READY" if all(checks.values()) else "HELD", checks=checks, problems=tuple(problems),
        work_plan=plan, passport=passport, opportunity=opportunity,
        policy_version=policy.get("version") if isinstance(policy.get("version"), int) else None,
        policy_sha256=policy.get("policy_sha256"), revision=int(rd.get("round", 0)) + 1, work_plan_sha256=_sha(body))
    if out.decision == "HELD":
        return HandlerResult(ResultStatus.HELD, out, tuple(problems), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ---- A41 / O41 (W06 variant, new handler): approval / hold / block record --------------------------------
class ComplianceRecordInput(SkillModel):
    payload: str
    payload_sha256: str
    sentences: tuple[DraftSentence, ...]  # the candidate's sentences (A28)
    draft_sha256: str  # hash of the A15 draft the fact-check judged
    draft_sentences: tuple[DraftSentence, ...]
    fact_check: dict[str, Any]  # A16 report (decision, asset_sha256, report_sha256, ...)
    creative: dict[str, Any]  # A18 concept: checks, brand_consistency, concept_sha256, profile_id
    adapt_checks: dict[str, bool]
    work_plan_sha256: str
    financial: bool
    regulated: bool
    format_limit_chars: int = Field(ge=200, le=5000)
    platform: str
    policy_rules: tuple[dict[str, Any], ...]
    policy_version: int | None
    source_refs: dict[str, str]
    author_role: str
    reviewer_role: str = "A41"


class ComplianceRecordOutput(SkillModel):
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL", "HELD", "BLOCKED"]
    asset_sha256: str
    claims: tuple[dict[str, Any], ...]
    findings: tuple[dict[str, str], ...]
    mandatory_reviews: tuple[dict[str, str], ...]
    hash_chain: dict[str, str]
    policy_version: int | None
    requires_qualified_human: bool
    approver: str
    published: Literal[False] = False
    record_sha256: str
    summary: str


def compliance_record(rt: StepRuntime, inp: ComplianceRecordInput) -> HandlerResult:
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    if inp.author_role == inp.reviewer_role:
        raise PermissionError("creator cannot review or approve its own output (R16-02)")
    if hashlib.sha256(inp.payload.encode("utf-8")).hexdigest() != inp.payload_sha256:
        raise ValueError("payload does not match the hash under review")
    findings: list[dict[str, str]] = []

    def add(rule: str, severity: str, detail: str) -> None:
        findings.append({"rule": rule, "severity": severity, "detail": detail[:200]})

    fc = inp.fact_check
    if fc.get("decision") != "PASS_TO_NEXT_OWNER":  # a mandatory review cannot be overridden
        add("w06.fact_check_not_passed", "BLOCK", f"fact-check decision is {fc.get('decision') or 'missing'}")
    if fc.get("asset_sha256") != inp.draft_sha256:
        add("w06.fact_check_hash_mismatch", "BLOCK", "the fact-checked hash is not the draft's hash")
    checked = {s.text for s in inp.draft_sentences}
    added = [s.text for s in inp.sentences if s.text not in checked
             and not all(x.startswith("policy.") for x in s.support)]
    if added:
        add("w06.claim_added_after_fact_check", "BLOCK", f"{len(added)} sentence(s) added after the fact-check")
    for f in content_policy(inp.payload, financial=inp.financial, max_chars=inp.format_limit_chars):
        add(f.rule, f.severity, f.detail)
    for f in brand_policy_findings(inp.payload, inp.policy_rules, inp.platform,
                                   source_refs=tuple(sorted(set(inp.source_refs.values())))):
        add(f.rule, f.severity, f.detail)
    support = {s.text.strip("*_• "): s.support for s in inp.sentences}
    claims = claim_ledger(inp.payload.replace("*", "").replace("_", ""), support)
    for c in claims:
        if c.status == "PROHIBITED":
            add("claim_prohibited", "BLOCK", c.statement[:80])
        elif c.status == "UNSUPPORTED":
            add("claim_unsupported", "HOLD", c.statement[:80])
    cchecks = inp.creative.get("checks") or {}
    if not cchecks or not all(cchecks.values()):
        add("w06.creative_package", "HOLD",
            f"creative checks failing: {sorted(k for k, v in cchecks.items() if not v)}")
    if not inp.adapt_checks or not all(inp.adapt_checks.values()):
        add("w06.platform_rules", "BLOCK",
            f"platform checks failing: {sorted(k for k, v in inp.adapt_checks.items() if not v)}")
    sev = {f["severity"] for f in findings}
    decision = "BLOCKED" if "BLOCK" in sev else "HELD" if "HOLD" in sev else "HOLD_FOR_HUMAN_APPROVAL"
    reviews = (
        {"review": "fact_check (A16 C038)", "status": "PASSED" if fc.get("decision") == "PASS_TO_NEXT_OWNER"
         else "FAILED"},
        {"review": f"brand policy v{inp.policy_version} (W26) + content policy",
         "status": "FAILED" if any(f["rule"].startswith(("brand_policy.", "claim_", "cta", "link", "length",
                                                         "disclaimer")) and f["severity"] == "BLOCK"
                                   for f in findings) else "PASSED"},
        {"review": "creative package (A18)", "status": "PASSED" if cchecks and all(cchecks.values()) else "FAILED"},
        {"review": "independent human approval of the exact hash", "status": "PENDING"},
    )
    chain = {"work_plan": inp.work_plan_sha256, "draft": inp.draft_sha256,
             "fact_check_report": str(fc.get("report_sha256") or ""),
             "creative": str(inp.creative.get("concept_sha256") or ""), "candidate": inp.payload_sha256}
    regulated = inp.regulated or inp.financial or bool(fc.get("requires_qualified_human")) \
        or FINANCE_DISCLAIMER in inp.payload
    material = [c for c in claims if c.status != "NO_MATERIAL_CLAIM"]
    summary = (f"W06 compliance record: {len(material)} material claims (brand knowledge only, none independently "
               f"verified), {len(findings)} findings. "
               + {"BLOCKED": "BLOCKED: the candidate cannot go forward.",
                  "HELD": "HELD: findings need resolution before any approval.",
                  "HOLD_FOR_HUMAN_APPROVAL": "Held for an independent human approval of the exact hash."}[decision])
    out = ComplianceRecordOutput(
        decision=decision, asset_sha256=inp.payload_sha256, claims=tuple(c.as_dict() for c in claims),
        findings=tuple(findings), mandatory_reviews=reviews, hash_chain=chain, policy_version=inp.policy_version,
        requires_qualified_human=regulated,
        approver="independent named human (pending); never the creator and never an agent",
        record_sha256=_sha({"chain": chain, "decision": decision, "findings": findings}), summary=summary)
    if decision != "HOLD_FOR_HUMAN_APPROVAL":
        return HandlerResult(ResultStatus.HELD, out,
                             tuple(f["detail"] for f in findings if f["severity"] in ("BLOCK", "HOLD")), 0.9)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.8)


# ---- deterministic redraft directive (one bounded round) ----------------------------------------------
def redraft_directive(fact_check: dict[str, Any], draft: dict[str, Any], rounds_used: int,
                      knowledge_ids: tuple[str, ...] | list[str]) -> tuple[tuple[str, ...] | None, str]:
    """(items to exclude, reason) for the single redraft, or (None, reason) when the run must stay HELD.

    The returned claims are mapped back to the draft sentence that carried them and that sentence's approved
    knowledge item(s). The redraft drops those items; it never adds, rewrites or invents content."""
    if fact_check.get("decision") != "RETURN_TO_DRAFT_OWNER":
        return None, f"fact-check decision {fact_check.get('decision')!r} is not a return to the draft owner"
    if rounds_used >= MAX_REDRAFT_ROUNDS:
        return None, f"redraft limit reached ({MAX_REDRAFT_ROUNDS} round); held with the returned claims listed"
    flagged = set(fact_check.get("critical_unsupported") or ()) | set(fact_check.get("unsupported") or ())
    fabricated = set(fact_check.get("fabricated_references") or ())
    sentences = [s for s in draft.get("sentences") or []]
    exclude: set[str] = set()
    for c in fact_check.get("claims") or []:
        if c.get("claim_id") not in flagged:
            continue
        hit = [s for s in sentences if c["statement"] and c["statement"] in str(s.get("text", "")).strip("*_• ")]
        ids = {i for s in hit for i in s.get("support") or () if not str(i).startswith(("template:", "policy."))}
        if not ids:
            return None, f"claim {c.get('claim_id')} cannot be traced to an approved knowledge item"
        exclude |= ids
    for s in sentences:
        if fabricated & set(s.get("support") or ()):
            exclude |= {i for i in s.get("support") or () if i in set(knowledge_ids)}
    if not exclude:
        return None, "no returned claim maps to a removable knowledge item"
    if not set(knowledge_ids) - exclude:
        return None, "every approved knowledge item was returned; nothing grounded is left to draft from"
    return tuple(sorted(exclude)), f"redraft without {len(exclude)} returned knowledge item(s)"


def _t(name: str) -> str:
    return f"test_cb_standard_skills::{name}"


STANDARD_IMPLEMENTATIONS: tuple[Implementation, ...] = (  # the two genuinely new W06 handlers
    Implementation("A03", "O03", W06, WorkPlanInput, WorkPlanOutput,
                   frozenset({"task queue", "workflow state", "agent capability registry"}), work_plan,
                   (_t("test_work_plan_ready_with_approved_opportunity"), _t("test_work_plan_holds_unapproved"),
                    _t("test_work_plan_holds_incomplete_contract")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A41", "O41", W06, ComplianceRecordInput, ComplianceRecordOutput,
                   frozenset({"policy registry", "hold and approval system"}), compliance_record,
                   (_t("test_compliance_record_holds_for_human"), _t("test_compliance_blocks_failed_fact_check"),
                    _t("test_compliance_blocks_brand_policy"), _t("test_compliance_refuses_self_review"),
                    _t("test_compliance_blocks_claim_added_after_fact_check")), "1.0.0-sandbox",
                   uses_provider=False),
)
# (role, capability, workflow whose implementation W06 reuses unchanged: same handler, models and tools)
REUSED = (("A14", "C018", "W12"), ("A15", "C096", "W12"), ("A18", "C023", "W10"), ("A28", "C036", "W12"))
W06_CHAIN_TEST = _t("test_w06_chain_reaches_human_approval")


def w06_variants(existing: Iterable[Implementation]) -> tuple[Implementation, ...]:
    """W06 variants of existing implementations: a copy declared for W06 only, the handler untouched. The
    source implementation's own acceptance tests still apply; the W06 chain test is added."""
    pool = list(existing)
    out = []
    for role, cap, wf in REUSED:
        src = next(i for i in pool if (i.role_id, i.capability_id) == (role, cap) and wf in i.workflows)
        out.append(dataclasses.replace(src, workflows=W06, tests=tuple(src.tests) + (W06_CHAIN_TEST,)))
    return tuple(out)


__all__ = ["STANDARD_IMPLEMENTATIONS", "REUSED", "w06_variants", "MAX_REDRAFT_ROUNDS", "NOT_REACHED", "W06_GATES",
           "ComplianceRecordInput",
           "ComplianceRecordOutput", "WorkPlanInput", "WorkPlanOutput", "compliance_record", "redraft_directive",
           "work_plan"]
