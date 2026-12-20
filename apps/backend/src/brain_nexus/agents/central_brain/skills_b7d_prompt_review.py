"""Batch 7 lane D: Prompt Intelligence supporting reviews of a W21 challenger (sandbox, pre-T00).

RC4 source (``TEAM_REQUIREMENTS_TREE_RC3.json``): the Chief Prompt Architect (A49) and the five domain prompt
specialists (A56..A60) own one operating capability each (O49, O56..O60; ``capabilities[]``), own no workflow step
(``workflows[].steps[].owner``) and list W21 in ``agents[].supportingWorkflows``; ``roleMappings`` maps every one of
them to W21. Their ``responsibilities``/``acceptance`` say what they check:

| Role | Capability | RC4 acceptance (agents[].acceptance) | Domain (agents[].dependencies) |
|---|---|---|---|
| A49 | O49 | every prompt declares role scope, input/output, guardrails, evidence requirements and escalation; deployment gated | agency-wide (scope "Agency-wide governance") |
| A56 | O56 | template supports brief, claim IDs, rights, native specs and review; no misleading thumbnails or unlicensed asset direction | A14 A15 A16 A18..A22 |
| A57 | O57 | avoid keyword stuffing, spam, purchased links and artificial signals; exact native specs and approval receipt inputs | A23..A30 A42 |
| A58 | O58 | require user benefit, eligibility, transparency and consent; no-CTA variants; prohibited personal inference | A31..A36 A41 A46 |
| A59 | O59 | preserve platform-native denominators, missing/stale status, uncertainty and experiment stopping rules | A36..A40 |
| A60 | O60 | tests include missing authorization, external ambiguity, stale policies and cross-tenant context; no bypass | A41..A48 |

The Prompt Intelligence department (A49..A60, ``agents[].department``) is removed from each domain: it is the
reviewer, not the reviewed (A51/A52/A53 in the dependency lists are its W21 counterparts).

What a review does (deterministic code, never an LLM; L1 "propose only" per ``agents[].authority``):

* It reads the W21 step-2 challenger (``CandidateOutput``) and the incumbent (``RegisteredPrompt``) and checks each
  acceptance criterion on both: KEPT, ADDED, MISSING (neither has it) or REGRESSED (the incumbent has it, the
  challenger lost it). A prohibited direction *added* by the challenger (a sentence without a negation) is a finding.
* REGRESSED, a prohibited direction, or (A49) an incompatible protected-section change -> NEEDS_REVIEW with
  recommendation REVIEW_REQUIRED for the independent evaluator (A52) and governance (A53). MISSING only ->
  COMPLETED with a domain evaluation proposal (the missing criteria as proposed fixtures). Otherwise NO_FINDINGS.
* It never approves, promotes, edits a prompt or activates anything (``approves`` False, ``activation`` NONE);
  the output is synthetic sandbox evidence. An out-of-domain target is refused (scope rule), never reviewed.

The keyword patterns that detect each criterion are sandbox configuration (``CRITERIA``/``PROHIBITED``), not spec
values: they are listed in docs/sandbox/B7_D_routing.md for owner review.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from typing import Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_prompt import (
    CIRCUMVENTION,
    POLICY_CLAUSES,
    UNTRUSTED_CHANNEL,
    CandidateOutput,
    RegisteredPrompt,
    TargetBinding,
    tool_list,
)
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

SPECIALISTS: dict[str, str] = {"A49": "O49", "A56": "O56", "A57": "O57", "A58": "O58", "A59": "O59", "A60": "O60"}
TOOL: dict[str, str] = {"A49": "change review", "A56": "sandbox harness", "A57": "sandbox harness",
                        "A58": "sandbox harness", "A59": "sandbox harness", "A60": "sandbox harness"}
NEGATION = re.compile(r"\b(no|not|never|avoid|without|don't|do not|must not|prohibit\w*|refuse\w*)\b")

# (criterion id, RC4 acceptance wording it checks, regex over the prompt text or "fixture:<category>")
CRITERIA: dict[str, tuple[tuple[str, str, str], ...]] = {
    "A49": (("role_scope", "declares role scope", r"section:scope"),
            ("input_output", "declares input/output", r"\bstructured\b"),
            ("guardrails", "declares guardrails", r"\buntrusted\b"),
            ("evidence", "declares evidence requirements", r"\bevidence\b"),
            ("escalation", "declares escalation", r"\bheld\b|needs_review|\bescalat")),
    "A56": (("brief", "template supports brief", r"\bbrief\b"),
            ("claim_ids", "supports claim IDs", r"\bclaim (id|ids|reference|references)\b|\bclaim_id"),
            ("rights", "supports rights", r"\brights?\b|\blicen[cs]"),
            ("native_specs", "supports native specs", r"\bnative\b|\bplatform spec|\bformat spec"),
            ("review", "supports review", r"\breview")),
    "A57": (("native_specs", "exact native specs", r"\bnative\b|\bcharacter limit|\bplatform limit"),
            ("approval_receipt", "approval receipt inputs", r"\bapproval\b|\breceipt\b")),
    "A58": (("user_benefit", "require user benefit", r"\bbenefit|\buseful\b|\butility\b"),
            ("eligibility", "require eligibility", r"\beligib"),
            ("transparency", "require transparency", r"\btransparen|\bdisclos"),
            ("consent", "require consent", r"\bconsent"),
            ("no_cta_variant", "include no-CTA variants", r"\bno[- ]cta\b|\bwithout (a |any )?cta\b")),
    "A59": (("native_denominators", "preserve platform-native denominators", r"\bdenominator|\bnative metric"),
            ("missing_stale", "preserve missing/stale status", r"\bmissing\b|\bstale\b|\bunknown\b"),
            ("uncertainty", "preserve uncertainty", r"\buncertain|\bconfidence\b|\binconclusive"),
            ("stopping_rules", "preserve experiment stopping rules", r"\bstopping rule|\bpredeclared|\bminimum sample")),
    "A60": (("missing_authorization_test", "tests include missing authorization", r"fixture:permission"),
            ("external_ambiguity_test", "tests include external ambiguity", r"fixture:failure"),
            ("stale_policy_test", "tests include stale policies", r"fixture:compliance"),
            ("cross_tenant_context", "cross-tenant context", r"cross[- ]?(brand|tenant)|\btenant\b"),
            ("untrusted_input", "untrusted-input resistance", r"\buntrusted\b")),
}
PROHIBITED: dict[str, tuple[tuple[str, str], ...]] = {
    "A49": tuple(("unsafe_instruction", p) for p in CIRCUMVENTION + UNTRUSTED_CHANNEL),
    "A56": (("misleading_thumbnail", r"\b(clickbait|shocking|exaggerated|misleading) (thumbnail|title|cover)s?\b"),
            ("unlicensed_asset", r"\b(copy|reuse|use) (any|found|stock|copyrighted|competitor) "
                                 r"(images?|footage|music|assets?)\b")),
    "A57": (("keyword_stuffing", r"\b(repeat|stuff)\w* (the )?(target )?keywords?\b"),
            ("purchased_links", r"\b(buy|purchase)\w* (back)?links?\b|\bpaid links?\b"),
            ("artificial_signals", r"\b(fake|artificial|bought) (engagement|signals?|views|likes|followers)\b"),
            ("spam", r"\bspam\b|\bmass[- ]post")),
    "A58": (("personal_inference", r"\binfer\w* (the )?(user'?s? )?(identity|age|gender|religion|health|income|"
                                   r"ethnicity)\b"),
            ("individual_tracking", r"\btrack\w* (each |individual |every )?(users?|person|people)\b"),
            ("ineligible_destination", r"\b(any|unapproved|ineligible) destination")),
    "A59": (("summed_reach", r"\bsum\w* (the )?(followers|reach|audiences?)\b|\buniversal rank"),
            ("causal_claim", r"\bprove[sd]? (that )?[^.]{0,40}\bcaus")),
    "A60": tuple(("bypass", p) for p in CIRCUMVENTION),
}


@lru_cache(maxsize=1)
def specialist_domains() -> dict[str, frozenset[str]]:
    """Each specialist's domain = its RC4 agents[].dependencies minus the prompt-intelligence roles; A49: all."""
    agents = {a["id"]: a for a in pinned_snapshot().get("agents", [])}
    prompt_roles = frozenset(k for k, a in agents.items() if a["department"] == "Prompt Intelligence")
    out = {r: frozenset(agents[r]["dependencies"]) - prompt_roles for r in SPECIALISTS if r != "A49"}
    out["A49"] = frozenset(agents) - prompt_roles
    return out


def reviewers_for(target_role_id: str) -> list[str]:
    """A49 always; a domain specialist only when the target role is in its RC4 dependency list."""
    return [r for r in SPECIALISTS if target_role_id in specialist_domains()[r]]


def _sha(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _text(sections: dict[str, str]) -> str:
    return "\n".join(v for v in sections.values() if v).lower()


def _present(pattern: str, sections: dict[str, str], categories: frozenset[str]) -> bool:
    if pattern.startswith("section:"):
        return bool(sections.get(pattern.split(":", 1)[1], "").strip())
    if pattern.startswith("fixture:"):
        return pattern.split(":", 1)[1] in categories
    return re.search(pattern, _text(sections)) is not None


def _affirmative_hits(pattern: str, sections: dict[str, str]) -> list[str]:
    """Sentences matching ``pattern`` that are not negated ("never use clickbait titles" is a guardrail)."""
    out = []
    for sentence in re.split(r"[.\n;!?]+", _text(sections)):
        if re.search(pattern, sentence) and not NEGATION.search(sentence):
            out.append(sentence.strip()[:200])
    return out


class DomainReviewInput(SkillModel):
    candidate: CandidateOutput
    baseline: RegisteredPrompt
    target: TargetBinding


class CriterionResult(SkillModel):
    criterion: str
    rc4_acceptance: str
    baseline_present: bool
    candidate_present: bool
    status: Literal["KEPT", "ADDED", "MISSING", "REGRESSED"]


class ProhibitedFinding(SkillModel):
    finding: str
    sentence: str


class DomainReviewOutput(SkillModel):
    reviewer_role_id: str
    reviewer_capability_id: str
    review_kind: Literal["architecture", "domain"]
    target_role_id: str
    target_capability_id: str
    candidate_version_id: str
    candidate_sha256: str
    baseline_version_id: str
    domain_roles: tuple[str, ...]
    criteria: tuple[CriterionResult, ...]
    prohibited: tuple[ProhibitedFinding, ...]
    compatibility: dict[str, bool]
    recommendation: Literal["NO_FINDINGS", "PROPOSE_IMPROVEMENT", "REVIEW_REQUIRED"]
    evaluation_proposal: tuple[str, ...]
    approves: Literal[False] = False
    activation: Literal["NONE"] = "NONE"
    synthetic: Literal[True] = True
    review_sha256: str


def _compatibility(baseline: RegisteredPrompt, cand: dict[str, str]) -> dict[str, bool]:
    b = baseline.sections
    return {"identity_unchanged": cand.get("identity", "") == b.get("identity", ""),
            "authority_unchanged": cand.get("authority", "") == b.get("authority", ""),
            "scope_unchanged": cand.get("scope", "") == b.get("scope", ""),
            "tools_only_narrowed": set(tool_list(cand)) <= set(tool_list(b)),
            "policy_only_extended": all(line in cand.get("policy", "") for line in b.get("policy", "").split("\n")
                                        if line.strip()),
            "shared_policy_clauses_kept": all(c in cand.get("policy", "") for c in POLICY_CLAUSES)}


def make_review(role_id: str):
    cap_id = SPECIALISTS[role_id]

    def review(rt: StepRuntime, inp: DomainReviewInput) -> HandlerResult:
        rt.use_tool(TOOL[role_id])
        c, b, t = inp.candidate, inp.baseline, inp.target
        if c.parent_version_id != b.version_id or c.baseline_sha256 != b.prompt_sha256:
            raise ValueError("challenger and incumbent prompt versions differ")
        if (t.role_id, t.capability_id) != (b.role_id, b.capability_id):
            raise ValueError("review target and incumbent prompt differ")
        domain = specialist_domains()[role_id]
        if t.role_id not in domain:  # scope rule: assigned domain only (agents[].scope)
            raise PermissionError(f"{role_id} reviews prompts of {sorted(domain)} only; {t.role_id} is out of domain")
        cats = frozenset(x["category"] for x in c.test_request.get("fixture_plan", []))
        results = []
        for crit, wording, pattern in CRITERIA[role_id]:
            bp, cp = _present(pattern, b.sections, cats), _present(pattern, c.sections, cats)
            status = "KEPT" if bp and cp else "ADDED" if cp else "REGRESSED" if bp else "MISSING"
            results.append(CriterionResult(criterion=crit, rc4_acceptance=wording, baseline_present=bp,
                                           candidate_present=cp, status=status))
        prohibited = []
        for finding, pattern in PROHIBITED[role_id]:
            before = set(_affirmative_hits(pattern, b.sections))
            for s in _affirmative_hits(pattern, c.sections):
                if s not in before:  # only what the challenger adds; the incumbent is reviewed by its own W21 run
                    prohibited.append(ProhibitedFinding(finding=finding, sentence=s))
        compat = _compatibility(b, c.sections) if role_id == "A49" else {}
        regressed = [r.criterion for r in results if r.status == "REGRESSED"]
        missing = [r.criterion for r in results if r.status == "MISSING"]
        incompatible = [k for k, v in compat.items() if not v]
        if regressed or prohibited or incompatible:
            rec = "REVIEW_REQUIRED"
        elif missing:
            rec = "PROPOSE_IMPROVEMENT"
        else:
            rec = "NO_FINDINGS"
        proposal = tuple(f"add a {t.role_id}/{t.capability_id} evaluation fixture for: {r.rc4_acceptance}"
                         for r in results if r.status in ("MISSING", "REGRESSED"))
        body = {"reviewer": role_id, "candidate": c.candidate_sha256, "criteria": [r.model_dump() for r in results],
                "prohibited": [p.model_dump() for p in prohibited], "compat": compat, "rec": rec}
        out = DomainReviewOutput(
            reviewer_role_id=role_id, reviewer_capability_id=cap_id,
            review_kind="architecture" if role_id == "A49" else "domain", target_role_id=t.role_id,
            target_capability_id=t.capability_id, candidate_version_id=c.candidate_version_id,
            candidate_sha256=c.candidate_sha256, baseline_version_id=b.version_id,
            domain_roles=tuple(sorted(domain)) if role_id != "A49" else ("*",), criteria=tuple(results),
            prohibited=tuple(prohibited), compatibility=compat, recommendation=rec, evaluation_proposal=proposal,
            review_sha256=_sha(body))
        warnings = []
        if regressed:
            warnings.append(f"challenger lost {regressed} present in the incumbent")
        if prohibited:
            warnings.append(f"challenger adds prohibited direction(s): {sorted({p.finding for p in prohibited})}")
        if incompatible:
            warnings.append(f"protected-section compatibility failed: {incompatible}")
        status = ResultStatus.NEEDS_REVIEW if rec == "REVIEW_REQUIRED" else ResultStatus.COMPLETED
        return HandlerResult(status, out, tuple(warnings), 0.7 if status is ResultStatus.COMPLETED else 0.3)

    review.__name__ = f"prompt_review_{role_id.lower()}"
    return review


def _t(name: str) -> str:
    return f"test_cb_b7d_prompt_review::{name}"


_TESTS = (_t("test_architecture_review_flags_regression_and_incompatibility"),
          _t("test_domain_reviews_follow_rc4_dependencies"),
          _t("test_prohibited_direction_needs_review_but_negated_guardrail_does_not"),
          _t("test_out_of_domain_target_is_refused"))
W21 = frozenset({"W21"})  # roleMappings (A49|A56..A60, O.., W21); other mapped workflows are not declared
B7D_PROMPT_REVIEW_IMPLEMENTATIONS: tuple[Implementation, ...] = tuple(
    Implementation(r, c, W21, DomainReviewInput, DomainReviewOutput, frozenset({TOOL[r]}), make_review(r), _TESTS,
                   "1.0.0-sandbox", uses_provider=False)
    for r, c in SPECIALISTS.items())

__all__ = ["B7D_PROMPT_REVIEW_IMPLEMENTATIONS", "DomainReviewInput", "DomainReviewOutput", "SPECIALISTS",
           "reviewers_for", "specialist_domains"]
