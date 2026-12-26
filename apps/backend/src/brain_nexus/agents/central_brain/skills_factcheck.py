"""A16 Fact-Checking Agent: C038 content factual QA (sandbox, shared by W06 and W11).

The workflows (registry snapshot):

* W06 step 4 "Fact-check report". Gate: critical unsupported claim blocks; return to draft owner.
* W11 step 3 "Verified copy". Gate: compliance-sensitive statements held.

A16 owns C019 (source claim ledger) and C038 (content factual QA). The planner routes exactly one capability
per step, so only C038 is implemented; its report *contains* the claim ledger (``compliance.claim_ledger``).
Registering C019 as well would add a capability that never runs.

Deterministic, no provider call:

* every sentence is typed (FACT / NUMERIC / PREDICTIVE / REGULATED / OPINION / GENERAL);
* a cited support ID must be one of the approved knowledge items handed to this step; an unknown ID is a
  fabricated reference -> the claim is UNSUPPORTED;
* the sentence must actually be backed by the cited text: at least ``MIN_COVERAGE`` of its content words
  appear in the cited items, otherwise SUPPORT_MISMATCH (unsupported);
* opinion is allowed only when it is labelled as opinion ("In our view", ...); it is not a factual claim;
* brand knowledge is not independent evidence (QA501-Q06-02): a supported claim stays
  ``BRAND_KNOWLEDGE_ONLY``, never VERIFIED;
* prohibited claims (signals, guarantees, predictions) -> BLOCKED; an unsupported NUMERIC or REGULATED claim is
  critical -> RETURN_TO_DRAFT_OWNER; any other unsupported claim -> RETURN_TO_DRAFT_OWNER as well (W06: every
  material claim must link to a source); regulated or financial copy -> ``requires_qualified_human``.

A16 never reviews copy it wrote, and never approves: a passing report hands the exact hash on to the next owner.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER, claim_ledger
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import (
    DraftSentence,
    HandlerResult,
    KnowledgePoint,
    SkillModel,
    StepRuntime,
)

MIN_COVERAGE = 0.5  # share of a sentence's content words that must appear in the cited knowledge
OPINION_MARKERS = (r"^in (our|my) (view|opinion)\b", r"^we (think|believe)\b", r"^i (think|believe)\b",
                   r"^opinion:", r"^our take:")
STOPWORDS = frozenset("""a an and are as at be been but by can could do does for from has have how if in into is it
its may might more most not of on or our so such than that the their them then there these this those to was we
were what when which while who will with would you your""".split())
CRITICAL_KINDS = frozenset({"NUMERIC", "REGULATED"})
# Batch 5 lane E: sentences a deterministic template generated whose only claim is a count of the generated
# structure. Such a sentence is verified against the structure manifest the fact-check receives (``structure``),
# recorded with ``verification: "STRUCTURE"``, and fails if the structure disagrees. Only a full-sentence match of a
# known template is eligible and only when every cited support is ``template:*``: financial or factual claims never
# match and keep needing knowledge evidence.
STRUCTURE_TEMPLATES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^We cover (\d+) parts?, with chapters to jump between them\.?$"), "parts"),
)


def structure_check(statement: str, support: tuple[str, ...], kind: str,
                    structure: dict[str, int] | None) -> dict[str, Any] | None:
    """None if the sentence is not a structural template sentence; else the verification record."""
    if structure is None or kind != "NUMERIC" or not support or not all(i.startswith("template:") for i in support):
        return None
    for rx, key in STRUCTURE_TEMPLATES:
        m = rx.fullmatch(statement.strip())
        if m is None:
            continue
        expected = structure.get(key)
        ok = expected is not None and int(m.group(1)) == int(expected)
        return {"status": "STRUCTURE_VERIFIED" if ok else "STRUCTURE_MISMATCH", "verification": "STRUCTURE",
                "structure_key": key, "structure_value": expected, "stated_value": int(m.group(1))}
    return None


def _words(s: str) -> set[str]:
    return {w for w in re.sub(r"[^a-z0-9\u0900-\u0963\u0966-\u097f ]", " ", s.lower()).split() if len(w) > 2 and w not in STOPWORDS}


def coverage(sentence: str, texts: list[str]) -> float:
    words = _words(sentence)
    if not words:
        return 1.0
    pool: set[str] = set()
    for t in texts:
        pool |= _words(t)
    return len(words & pool) / len(words)


def is_opinion(sentence: str) -> bool:
    low = sentence.strip().lower()
    return any(re.search(p, low) for p in OPINION_MARKERS)


class FactCheckInput(SkillModel):
    payload: str
    payload_sha256: str
    sentences: tuple[DraftSentence, ...]
    knowledge: tuple[KnowledgePoint, ...]  # the approved knowledge items the draft was allowed to use
    author_role: str
    reviewer_role: str = "A16"
    financial: bool = False
    regulated: bool = False
    workflow_id: Literal["W06", "W11"] = "W06"
    structure: dict[str, int] | None = None  # Batch 5 lane E: generated structure manifest (e.g. parts, chapters)


class FactCheckOutput(SkillModel):
    decision: Literal["PASS_TO_NEXT_OWNER", "RETURN_TO_DRAFT_OWNER", "BLOCKED"]
    asset_sha256: str
    claims: tuple[dict[str, Any], ...]
    critical_unsupported: tuple[str, ...]  # claim IDs
    unsupported: tuple[str, ...]  # claim IDs
    opinions: tuple[str, ...]  # claim IDs labelled as opinion
    fabricated_references: tuple[str, ...]  # cited IDs that are not approved knowledge items
    return_to: str | None
    requires_qualified_human: bool
    independent_evidence: str
    report_sha256: str
    summary: str


def content_factual_qa(rt: StepRuntime, inp: FactCheckInput) -> HandlerResult:
    rt.use_tool("claim verifier")
    rt.use_tool("read-only source registry")
    if inp.author_role == inp.reviewer_role:
        raise PermissionError("the fact-checker cannot check copy it authored (no self-approval)")
    if hashlib.sha256(inp.payload.encode("utf-8")).hexdigest() != inp.payload_sha256:
        raise ValueError("payload does not match the hash under fact-check")
    known = {k.item_id: k.text for k in inp.knowledge}
    fabricated: set[str] = set()
    support: dict[str, tuple[str, ...]] = {}
    for s in inp.sentences:
        ids = tuple(i for i in s.support if i.startswith("template:") or i in known)
        fabricated |= {i for i in s.support if not i.startswith("template:") and i not in known}
        support[s.text.strip("*_• ")] = ids
    claims: list[dict[str, Any]] = []
    critical: list[str] = []
    unsupported: list[str] = []
    opinions: list[str] = []
    blocked = False
    for c in claim_ledger(inp.payload.replace("*", "").replace("_", ""), support):
        d = c.as_dict()
        if c.status == "PROHIBITED":
            blocked = True
        elif is_opinion(c.statement) and c.kind not in {"REGULATED", "PREDICTIVE"}:
            d.update(kind="OPINION", status="OPINION_LABELLED", support=[])
            opinions.append(c.claim_id)
        elif (sc := structure_check(c.statement, c.support, c.kind, inp.structure)) is not None:
            d.update(sc)  # Batch 5 lane E: verified against the generated structure, never against knowledge
        elif c.status == "BRAND_KNOWLEDGE_ONLY":
            cited = [known[i] for i in c.support if i in known]
            cov = coverage(c.statement, cited)
            d["coverage"] = round(cov, 3)
            if cov < MIN_COVERAGE:
                d["status"] = "SUPPORT_MISMATCH"
        if d["status"] in {"UNSUPPORTED", "SUPPORT_MISMATCH", "STRUCTURE_MISMATCH"}:
            (critical if d["kind"] in CRITICAL_KINDS else unsupported).append(c.claim_id)
        claims.append(d)
    if blocked:
        decision = "BLOCKED"
    elif critical or unsupported or fabricated:
        decision = "RETURN_TO_DRAFT_OWNER"
    else:
        decision = "PASS_TO_NEXT_OWNER"
    material = [c for c in claims if c["status"] not in {"NO_MATERIAL_CLAIM", "OPINION_LABELLED"}]
    body = {"asset": inp.payload_sha256, "claims": claims, "decision": decision, "fabricated": sorted(fabricated)}
    report_sha = hashlib.sha256(repr(sorted(body.items())).encode("utf-8")).hexdigest()
    summary = (f"{inp.workflow_id} fact-check: {len(material)} material claims, {len(critical)} critical and "
               f"{len(unsupported)} other unsupported, {len(fabricated)} unknown references, {len(opinions)} "
               f"labelled opinions. Brand knowledge only, nothing independently verified. Decision: {decision}.")
    out = FactCheckOutput(
        decision=decision, asset_sha256=inp.payload_sha256, claims=tuple(claims),
        critical_unsupported=tuple(critical), unsupported=tuple(unsupported), opinions=tuple(opinions),
        fabricated_references=tuple(sorted(fabricated)),
        return_to=inp.author_role if decision == "RETURN_TO_DRAFT_OWNER" else None,
        requires_qualified_human=inp.regulated or inp.financial or FINANCE_DISCLAIMER in inp.payload,
        independent_evidence="none: brand knowledge is not independent evidence (QA501-Q06-02)",
        report_sha256=report_sha, summary=summary)
    if decision == "PASS_TO_NEXT_OWNER":
        return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)
    warnings = tuple(f"claim {cid} unsupported" for cid in critical + unsupported)
    warnings += tuple(f"unknown reference {r}" for r in sorted(fabricated))
    if blocked:
        warnings += ("prohibited claim (signal, guarantee or prediction)",)
    return HandlerResult(ResultStatus.HELD, out, warnings, 0.9)


def _t(name: str) -> str:
    return f"test_cb_factcheck_skills::{name}"


FACTCHECK_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A16", "C038", frozenset({"W06", "W11"}), FactCheckInput, FactCheckOutput,
                   frozenset({"claim verifier", "read-only source registry"}), content_factual_qa,
                   (_t("test_supported_copy_passes_without_verifying"), _t("test_unsupported_numeric_is_critical"),
                    _t("test_fabricated_reference_returns_to_author"), _t("test_prohibited_claim_blocks"),
                    _t("test_self_check_refused"), _t("test_hash_mismatch_refused"),
                    _t("test_support_mismatch_detected"), _t("test_labelled_opinion_is_not_a_claim")),
                   "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["FACTCHECK_IMPLEMENTATIONS", "FactCheckInput", "FactCheckOutput", "content_factual_qa", "coverage"]
