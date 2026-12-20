"""Batch 7 lane D: A08 C009 "Unanswered-question mining" (W03 step 3 format variant of C008; sandbox, pre-T00).

RC4 sources (``TEAM_REQUIREMENTS_TREE_RC3.json``): ``capabilities[C009]`` (owner A08, Cross-platform);
``roleMappings`` (A08, C009, W03) and (A08, C009, W05); A08 owns W03 step 3 "Audience context"
(``workflows[W03].steps[2]``, gate "Only aggregate/consented permitted signals; no sensitive profiling") and no W05
step, so only W03 is declared. ``agents[A08]``: inputs "questions", outputs "question bank"; responsibilities
"Cluster recurring questions and intents"; acceptance "sample limitations noted", "no unauthorized personal data".

Deciding that a question is *unanswered* needs an index of what the brand has already published. Real publishing is
OFF, so no real index exists. This module defines the interface and one synthetic implementation:

* ``PublishedContentIndex`` (protocol): ``snapshot(tenant_id, brand_id) -> PublishedIndexSnapshot``, scoped to one
  tenant and brand. ``NoPublishedIndex`` (default, coverage NONE) and ``SyntheticPublishedIndex`` (caller fixtures,
  coverage SYNTHETIC_FIXTURE, every entry ``synthetic: true``). A real index (published receipts, W14 verified
  placements) is a later implementation of the same protocol; it needs real publishing.
* The handler runs C008 unchanged first (every aggregate/consent/cohort/sensitive-attribute rule still applies).
  An admitted audience signal whose ``attributes`` contain ``question`` is an aggregated question cluster: its
  ``segment`` is the cluster label and ``cohort_size`` the number of askers (existing ``AudienceSignalIn`` contract;
  no new field). Each such cluster is marked:
  - ANSWERED: an index entry of the same tenant and brand declares the same question (normalized exact match; no
    similarity threshold is invented), with the matching content ids;
  - UNANSWERED: the index covers the brand and no entry declares it (labelled synthetic when the index is);
  - UNKNOWN_NO_INDEX: there is no index (coverage NONE). Never reported as unanswered.
* An index snapshot or entry for another tenant or brand is refused (scope), never filtered silently.
* Output type is C008's ``AudienceContext`` (sealed, ``prior_sha256`` chain kept): the status is added to the
  accepted item, so the step-4 input builder and the W03 finalizer run unchanged.
"""

from __future__ import annotations

import re
from typing import Literal, Protocol

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, seal
from brain_nexus.agents.central_brain.skills_research import (
    AudienceContext,
    AudienceInput,
    Verification,
    audience_context,
)

FORMAT = "unanswered_questions"
QUESTION_ATTRIBUTE = "question"


class PublishedEntry(SkillModel):
    content_id: str = Field(min_length=1, max_length=80)
    tenant_id: str
    brand_id: str
    title: str = Field(min_length=1, max_length=200)
    answers_questions: tuple[str, ...] = Field(default=(), max_length=50)
    published_at: str | None = None
    synthetic: bool


class PublishedIndexSnapshot(SkillModel):
    tenant_id: str
    brand_id: str
    coverage: Literal["NONE", "SYNTHETIC_FIXTURE"]
    synthetic: bool
    source_label: str
    entries: tuple[PublishedEntry, ...] = ()


class PublishedContentIndex(Protocol):
    def snapshot(self, tenant_id: str, brand_id: str) -> PublishedIndexSnapshot: ...


class NoPublishedIndex:
    """Default: no published-content index exists (live publishing OFF)."""

    def snapshot(self, tenant_id: str, brand_id: str) -> PublishedIndexSnapshot:
        return PublishedIndexSnapshot(tenant_id=tenant_id, brand_id=brand_id, coverage="NONE", synthetic=False,
                                      source_label="no published-content index (live publishing OFF)")


class SyntheticPublishedIndex:
    """Caller-supplied fixture entries, labelled synthetic; returns only the requested tenant/brand's entries."""

    def __init__(self, entries: list[PublishedEntry] | tuple[PublishedEntry, ...]):
        if any(not e.synthetic for e in entries):
            raise ValueError("a synthetic index holds synthetic entries only")
        self.entries = tuple(entries)

    def snapshot(self, tenant_id: str, brand_id: str) -> PublishedIndexSnapshot:
        return PublishedIndexSnapshot(
            tenant_id=tenant_id, brand_id=brand_id, coverage="SYNTHETIC_FIXTURE", synthetic=True,
            source_label="synthetic published-content fixture (not real publications)",
            entries=tuple(e for e in self.entries if (e.tenant_id, e.brand_id) == (tenant_id, brand_id)))


def normalize_question(q: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", q.lower()))


class UnansweredInput(SkillModel):
    scope: ScopeRef
    audience: tuple[dict, ...]
    verification: Verification
    published_index: PublishedIndexSnapshot


def unanswered_questions(rt: StepRuntime, inp: UnansweredInput) -> HandlerResult:
    """A08 C009 (W03 step 3, format ``unanswered_questions``): C008 plus a question status per admitted cluster."""
    idx = inp.published_index
    if (idx.tenant_id, idx.brand_id) != (inp.scope.tenant_id, inp.scope.brand_id):
        raise PermissionError("published-content index belongs to another tenant or brand")
    if any((e.tenant_id, e.brand_id) != (idx.tenant_id, idx.brand_id) for e in idx.entries):
        raise PermissionError("published-content index holds an entry of another tenant or brand")
    if idx.coverage == "SYNTHETIC_FIXTURE" and not (idx.synthetic and all(e.synthetic for e in idx.entries)):
        raise ValueError("a synthetic-fixture index must label itself and every entry synthetic")
    base: AudienceContext = audience_context(rt, AudienceInput(scope=inp.scope, audience=inp.audience,
                                                               verification=inp.verification)).output
    rt.use_tool("feedback classifier")
    clusters = {a["audience_id"] for a in inp.audience if QUESTION_ATTRIBUTE in (a.get("attributes") or ())}
    answered_by: dict[str, list[str]] = {}
    for e in idx.entries:
        for q in e.answers_questions:
            answered_by.setdefault(normalize_question(q), []).append(e.content_id)
    accepted, counts = [], {"ANSWERED": 0, "UNANSWERED": 0, "UNKNOWN_NO_INDEX": 0}
    for item in base.accepted:
        if item["audience_id"] not in clusters:
            accepted.append(item)
            continue
        key = normalize_question(str(item.get("segment") or ""))
        if idx.coverage == "NONE":
            status, matched = "UNKNOWN_NO_INDEX", []
        else:
            matched = sorted(set(answered_by.get(key, [])))
            status = "ANSWERED" if matched else "UNANSWERED"
        counts[status] += 1
        accepted.append({**item, "question_cluster": {
            "question": item.get("segment"), "status": status, "matched_content_ids": matched,
            "askers_aggregate": item.get("cohort_size"), "index_coverage": idx.coverage,
            "index_synthetic": idx.synthetic, "basis": "normalized exact match against the brand's published-content "
            "index; no similarity threshold", "sample_limitations": "aggregate cluster from one W03 request; not a "
            "population estimate"}})
    out = seal(AudienceContext, {"accepted": tuple(accepted), "rejected": base.rejected, "by_signal": base.by_signal,
                                 "prior_sha256": base.prior_sha256})
    warnings = []
    if idx.coverage == "NONE" and clusters:
        warnings.append("no published-content index: question status UNKNOWN_NO_INDEX (never assumed unanswered)")
    if idx.synthetic:
        warnings.append("published-content index is a synthetic fixture: statuses are sandbox evidence only")
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(warnings), 1.0 if idx.coverage != "NONE" else 0.5)


def _t(name: str) -> str:
    return f"test_cb_b7d_research::{name}"


B7D_RESEARCH_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A08", "C009", frozenset({"W03"}), UnansweredInput, AudienceContext,
                   frozenset({"aggregate audience analytics", "anonymizer", "feedback classifier"}),
                   unanswered_questions,
                   (_t("test_c009_marks_answered_unanswered_and_unknown_without_index"),
                    _t("test_c009_keeps_c008_gates_and_refuses_other_scope"), _t("test_c009_w03_chain_and_routing")),
                   "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["B7D_RESEARCH_IMPLEMENTATIONS", "FORMAT", "NoPublishedIndex", "PublishedContentIndex", "PublishedEntry",
           "PublishedIndexSnapshot", "SyntheticPublishedIndex", "normalize_question"]
