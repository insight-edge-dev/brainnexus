"""W11 step 3 format variant ``claim_ledger``: A16 C019 Source claim ledger (Batch 9 lane 2; sandbox, pre-T00).

RC4 ``capabilities[C019]`` (Cross-platform, owner A16; ``roleMappings`` (A16, C019, W06|W11); W11 step 3 owner A16):
inputs "Draft and verified source dossier"; execution "Map material claims to references, dates, caveats and approved
wording"; validation "Hold conflicting or unsupported claims"; metric "Claim verification coverage; corrections. If
unsupported or permission absent, mark unavailable". Technology: local "Claim ledger, exact numeric checks", fallback
"Human source review".

Routing (B6 decision kept): the W11 step-3 output stays produced by C038 by default; C019 runs only for an article
request whose format is ``claim_ledger`` (planner pin), with exactly the inputs C038 receives (``VARIANT_DEFAULTS``)
plus the claims-pipeline inputs (``claims_b8b_wiring.WIRED_STEPS``). W06 keeps C038 (its format slot carries the
YouTube script format; the wired C038 already records the claims-pipeline ledger there).

The handler runs the unchanged C038 factual QA, then ``claims_b8b.run_claims_pipeline`` (deterministic lexical +
semantic mapping; model assistance only under the B8-B switch and never verifying), then builds one ledger row per
material claim: references (evidence id, source ref, relation, method), dates (claim vs mapped source), caveats (source
caveats the claim must keep), approved wording (the mapped approved source sentence). It HOLDS (returns to the draft
owner) any claim that is not ``SUPPORTED``, states a date the source does not, or drops a source caveat; a pipeline
BLOCK blocks. ``SUPPORTED`` is still not independently verified and the article still needs human approval.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from pydantic import create_model

from brain_nexus.agents.central_brain.claims_b8b import EvidenceRecord, PipelineInput, run_claims_pipeline
from brain_nexus.agents.central_brain.claims_b8b_semantic import semantic_match
from brain_nexus.agents.central_brain.claims_b8b_wiring import EXTRA_INPUTS, _evidence, _models
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, StepRuntime
from brain_nexus.agents.central_brain.skills_factcheck import FactCheckInput, FactCheckOutput, content_factual_qa

FORMAT = "claim_ledger"
_MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DATE = re.compile(rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b(?:\d{{1,2}}\s+)?(?:{_MONTHS}|may(?=\s+\d))\b\.?(?:\s+\d{{1,2}}\b)?"
                  rf"(?:,?\s+\d{{4}})?|\b(?:19|20)\d{{2}}\b|\bfy\s?\d{{2,4}}(?:-\d{{2,4}})?\b|\bq[1-4]\b", re.IGNORECASE)
CAVEAT = re.compile(r"\b(subject to|past performance|not guaranteed|no guarantee|provisional|estimated|approximately|"
                    r"as of|may change|risk of loss|can lose|before fees|pre-tax)\b", re.IGNORECASE)

_In, _WiredOut = _models(FactCheckInput, FactCheckOutput)
LedgerInput = _In
ClaimLedgerOutput = create_model("ClaimLedgerOutput", __base__=_WiredOut,
                                 claim_ledger=(tuple[dict[str, Any], ...], ()),
                                 ledger_summary=(dict[str, Any], {}), ledger_sha256=(str, ""))


def _dates(s: str) -> set[str]:
    return {re.sub(r"\s+", " ", m.group(0).lower().strip(" .,")) for m in DATE.finditer(s)}


def _caveats(s: str) -> set[str]:
    return {m.group(0).lower() for m in CAVEAT.finditer(s)}


def _best_sentence(claim: str, text: str) -> str:
    sents = [x.strip() for x in re.split(r"(?<=[.!?;])\s+|\n+", text) if x.strip()] or [text]
    return max(sents, key=lambda x: (semantic_match(claim, x).score, -len(x)))


def ledger_rows(report: Any, evidence: dict[str, EvidenceRecord]) -> list[dict[str, Any]]:
    refs = {s.evidence_id: s for s in report.sources}
    rows: list[dict[str, Any]] = []
    for c in report.claims:
        if c.ledger_status == "OPINION_LABELLED":
            continue
        mapped = [x for x in c.sources if x.relation == "matches" and x.usage == "claim_support"]
        wording = None
        src_dates: set[str] = set()
        src_caveats: set[str] = set()
        if mapped:
            best = max(mapped, key=lambda x: (x.semantic_score or 0.0, x.match_score))
            e = evidence.get(best.evidence_id)
            if e is not None:
                wording = _best_sentence(c.text, e.text)[:600]
                src_dates, src_caveats = _dates(wording), _caveats(wording)
        cdates, ccav = _dates(c.text), _caveats(c.text)
        hold: list[str] = []
        if c.verdict != "SUPPORTED":
            hold.append(f"{c.verdict.lower()}: " + "; ".join(c.reasons[:3]))
        if wording is not None and cdates - src_dates:
            hold.append(f"date(s) not in the source: {sorted(cdates - src_dates)}")
        if wording is not None and src_caveats - ccav:
            hold.append(f"source caveat(s) dropped: {sorted(src_caveats - ccav)}")
        rows.append({
            "claim_id": c.claim_id, "statement": c.text, "claim_type": c.claim_type, "verdict": c.verdict,
            "references": [{"evidence_id": x.evidence_id, "source_ref": getattr(refs.get(x.evidence_id), "source_ref",
                                                                               None),
                            "usage": x.usage, "relation": x.relation, "method": x.method} for x in c.sources],
            "dates": {"claim": sorted(cdates), "source": sorted(src_dates)},
            "caveats": {"source": sorted(src_caveats), "claim": sorted(ccav)},
            "approved_wording": wording, "decision": "HOLD" if hold else "MAPPED", "hold_reasons": hold,
            "independently_verified": False, "verified_at": None})
    return rows


def source_claim_ledger(rt: StepRuntime, inp: Any) -> HandlerResult:
    """A16 C019 (W11 step 3, format ``claim_ledger``)."""
    base = FactCheckInput.model_validate(inp.model_dump(mode="python", exclude=set(EXTRA_INPUTS)))
    hr = content_factual_qa(rt, base)  # same tools, self-check and hash refusals as C038
    out = hr.output
    ev = _evidence(inp, base.knowledge)[:60]
    report = run_claims_pipeline(rt, PipelineInput(
        text=base.payload[:20_000], sentences=tuple(base.sentences), ledger=tuple(out.claims), evidence=ev,
        brief=(inp.claims_brief or "")[:20_000], prior_content=tuple(inp.prior_content)[:20],
        financial=bool(base.financial), base_findings=()), role_id="A16", capability_id="C019") \
        if base.payload.strip() else None
    rows = ledger_rows(report, {e.item_id: e for e in ev}) if report is not None else []
    material = len(rows)
    mapped = sum(r["decision"] == "MAPPED" for r in rows)
    held = [r["claim_id"] for r in rows if r["decision"] == "HOLD"]
    d = out.model_dump(mode="python")
    status, warnings = hr.status, tuple(hr.warnings)
    if report is not None and report.decision_effect == "BLOCK" and d["decision"] != "BLOCKED":
        d.update(decision="BLOCKED", return_to=None, summary=f"{d['summary']} BLOCKED by the claims pipeline.")
        status = ResultStatus.HELD
        warnings += tuple(f.detail for f in report.findings if f.severity == "BLOCK")
    elif held and d["decision"] == "PASS_TO_NEXT_OWNER":
        d.update(decision="RETURN_TO_DRAFT_OWNER", return_to=base.author_role,
                 summary=f"{d['summary']} Claim ledger HOLD: {len(held)} claim(s) not mapped.")
        status = ResultStatus.HELD
        warnings += tuple(f"claim {cid} held by the claim ledger" for cid in held)
    summary = {"material_claims": material, "mapped": mapped, "held": len(held),
               "mapped_coverage": None if material == 0 else round(mapped / material, 3),
               "coverage_note": "mapping to approved brand knowledge; not independent verification (QA501-Q06-02)",
               "corrections": "UNAVAILABLE: no published asset records (publishing OFF)", "verified": 0}
    d.update(claims_pipeline=report, claim_ledger=tuple(rows), ledger_summary=summary,
             ledger_sha256=hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest())
    return HandlerResult(status, ClaimLedgerOutput.model_validate(d), warnings, hr.confidence)


B9B_CLAIMS_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A16", "C019", frozenset({"W11"}), LedgerInput, ClaimLedgerOutput,
                   frozenset({"claim verifier", "read-only source registry"}), source_claim_ledger,
                   ("test_b9b_claims::test_c019_ledger_maps_references_dates_caveats_and_wording",
                    "test_b9b_claims::test_c019_holds_unsupported_conflicting_and_dropped_caveats",
                    "test_b9b_claims::test_c019_routes_only_for_claim_ledger_format"),
                   "1.0.0-sandbox+b8b", uses_provider=False),  # runs the claims_b8b pipeline
)

__all__ = ["B9B_CLAIMS_IMPLEMENTATIONS", "ClaimLedgerOutput", "FORMAT", "LedgerInput", "ledger_rows",
           "source_claim_ledger"]
