"""Wiring of the claims pipeline into the existing claims/compliance steps (Batch 8 lane B, sandbox, pre-T00).

Same (role, capability, workflow) triples, same handlers: each wired implementation runs the unchanged step handler
first and then ``claims_b8b.run_claims_pipeline`` on the same payload; the pipeline can only add findings and turn a
HOLD into BLOCKED (deterministic BLOCK findings), never relax a decision. No new executable pair.

| Workflow step | Pair | Handler kept |
|---|---|---|
| W12 step 4 provenance + claims review (WhatsApp) | A43 C034 | ``skills.review_provenance_and_claims`` |
| W09 step 8 creative final inspection (Shorts) | A22 C039 | ``skills_video.creative_final_inspection`` |
| W08 step 7 creative final inspection (long-form) | A22 C039 | same |
| W06 step 4 fact-check report (standard pipeline) | A16 C038 | ``skills_factcheck.content_factual_qa`` (W11 unchanged) |

The step input gains optional ``claims_evidence`` / ``claims_brief`` / ``prior_content`` (filled by the service hook
``b8b_claims_inputs`` from the run's context and brand memory); the step output gains ``claims_pipeline`` (the
``ClaimsPipelineReport``). Model assistance runs only when the engine binds a provider-mode handle to the step: that needs
``BN_CLAIMS_MODEL_ASSIST=1`` (the wired steps then reserve a step budget) and an engine in ``model_task_mode="provider"``
with an authorized, approved gateway; by default these steps reserve nothing and every task takes its deterministic
fallback.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Callable, Iterable
from typing import Any

from brain_nexus.agents.central_brain.claims_b8b import (
    ClaimsPipelineReport,
    EvidenceRecord,
    PipelineInput,
    PriorContent,
    run_claims_pipeline,
)
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult
from brain_nexus.agents.central_brain.skills_factcheck import FactCheckInput, FactCheckOutput
from brain_nexus.agents.central_brain.skills_video import NARRATIVE_END, CreativeQAInput, CreativeQAOutput

EXTRA_INPUTS = frozenset({"claims_evidence", "claims_brief", "prior_content"})
TEST = "test_b8b_claims_pipeline"
WIRED_STEPS: frozenset[tuple[str, str, str]] = frozenset({
    ("W12", "A43", "C034"), ("W09", "A22", "C039"), ("W08", "A22", "C039"), ("W06", "A16", "C038")})
# Batch 9 lane 2: W10 step 6 (A43 C034 exact-version claims/rights review of the static/carousel creative), W11 step 3
# (A16 C038 verified copy of the article) and the W11 step-3 claim-ledger variant (A16 C019, skills_b9b_claims) receive
# the same service inputs and copy their report to the result. Same rules: findings only tighten; model never verifies.
WIRED_STEPS = WIRED_STEPS | frozenset({("W10", "A43", "C034"), ("W11", "A16", "C038"), ("W11", "A16", "C019")})


def _models(base_in: type, base_out: type) -> tuple[type, type]:
    from pydantic import create_model

    # Same class names as the base models: plans name the output model in their validation text, so plans (and
    # their digests) stay byte-identical; only the step payload gains the optional fields.
    inp = create_model(base_in.__name__, __base__=base_in,
                       claims_evidence=(tuple[EvidenceRecord, ...], ()), claims_brief=(str, ""),
                       prior_content=(tuple[PriorContent, ...], ()))
    out = create_model(base_out.__name__, __base__=base_out,
                       claims_pipeline=(ClaimsPipelineReport | None, None))
    return inp, out


def _evidence(inp: Any, knowledge: Iterable[Any] = ()) -> tuple[EvidenceRecord, ...]:
    extra = tuple(getattr(inp, "claims_evidence", ()) or ())
    seen = {e.item_id for e in extra}
    own = tuple(EvidenceRecord(item_id=k.item_id, text=k.text[:4000], source_ref="db:memory_items (approved)",
                               origin="human", approval="APPROVED", store="memory_items")
                for k in knowledge if k.item_id not in seen and k.text)
    return extra + own


def _pipeline(rt: Any, impl: Implementation, inp: Any, base: Any, out: Any, text: str,
              knowledge: Iterable[Any] = ()) -> ClaimsPipelineReport | None:
    if not text.strip():
        return None
    return run_claims_pipeline(rt, PipelineInput(
        text=text[:20_000], sentences=tuple(base.sentences), ledger=tuple(out.claims),
        evidence=_evidence(inp, knowledge)[:60], brief=(inp.claims_brief or "")[:20_000],
        prior_content=tuple(inp.prior_content)[:20], financial=bool(base.financial),
        base_findings=tuple(getattr(out, "findings", ()) or ())), role_id=impl.role_id,
        capability_id=impl.capability_id)


def _merge_review(hr: HandlerResult, report: ClaimsPipelineReport | None, out_model: type) -> HandlerResult:
    d = hr.output.model_dump(mode="python")
    status, warnings = hr.status, tuple(hr.warnings)
    if report is not None:
        d["findings"] = tuple(d["findings"]) + tuple(
            {"rule": f.rule, "severity": f.severity, "detail": f.detail} for f in report.findings)
        if report.decision_effect == "BLOCK" and d["decision"] != "BLOCKED":
            d["decision"], status = "BLOCKED", ResultStatus.HELD
            d["summary"] = f"{d['summary']} BLOCKED by the claims pipeline."
            warnings += tuple(f.detail for f in report.findings if f.severity == "BLOCK")
    d["claims_pipeline"] = report
    return HandlerResult(status, out_model.model_validate(d), warnings, hr.confidence)


def _merge_factcheck(hr: HandlerResult, report: ClaimsPipelineReport | None, out_model: type) -> HandlerResult:
    d = hr.output.model_dump(mode="python")
    status, warnings = hr.status, tuple(hr.warnings)
    if report is not None and report.decision_effect == "BLOCK" and d["decision"] != "BLOCKED":
        d.update(decision="BLOCKED", return_to=None, summary=f"{d['summary']} BLOCKED by the claims pipeline.")
        status = ResultStatus.HELD
        warnings += tuple(f.detail for f in report.findings if f.severity == "BLOCK")
    d["claims_pipeline"] = report
    return HandlerResult(status, out_model.model_validate(d), warnings, hr.confidence)


def _wrap(impl: Implementation, workflows: frozenset[str], text_of: Callable[[Any], str],
          merge: Callable[..., HandlerResult], knowledge_of: Callable[[Any], Iterable[Any]] = lambda b: (),
          tests: tuple[str, ...] = (), model_assist: bool = False) -> Implementation:
    in_model, out_model = _models(impl.input_model, impl.output_model)
    base_in, handler = impl.input_model, impl.handler

    def wired(rt: Any, inp: Any) -> HandlerResult:
        base = base_in.model_validate(inp.model_dump(mode="python", exclude=set(EXTRA_INPUTS)))
        hr = handler(rt, base)
        report = _pipeline(rt, impl, inp, base, hr.output, text_of(base), knowledge_of(base))
        return merge(hr, report, out_model)

    wired.__name__ = f"{getattr(handler, '__name__', 'handler')}_with_claims_pipeline"
    return dataclasses.replace(impl, workflows=workflows, input_model=in_model, output_model=out_model,
                               handler=wired, tests=impl.tests + tests, version=f"{impl.version}+b8b",
                               uses_provider=impl.uses_provider or model_assist)


def _narrative(b: Any) -> str:
    return b.payload.split(NARRATIVE_END, 1)[0]


# Batch 9 lane 2: W10 creative review text (caption + slide copy) and the test module of the B9 wiring
B9_TEST = "test_b9b_claims"


def _is_creative_review(i: Implementation) -> bool:
    from brain_nexus.agents.central_brain.skills_creative import CreativeReviewInput, CreativeReviewOutput

    return i.input_model is CreativeReviewInput and i.output_model is CreativeReviewOutput


def _creative_text(b: Any) -> str:
    slides = "\n".join(f"{s.headline}. {s.body}" for s in b.slides)
    return f"{b.caption}\n{slides}".strip()


def model_assist_enabled() -> bool:
    """``BN_CLAIMS_MODEL_ASSIST=1`` (default OFF): the wired steps reserve a step budget so that, in an engine
    running ``model_task_mode="provider"`` for an authorized staging evaluation, the assisting tasks get a
    ``BudgetedHandle``. OFF keeps plans byte-identical (no reservation, deterministic fallbacks only)."""
    return os.environ.get("BN_CLAIMS_MODEL_ASSIST", "").strip() == "1"


def wire_claims_pipeline(impls: tuple[Implementation, ...], model_assist: bool | None = None
                         ) -> tuple[Implementation, ...]:
    """``impls`` with the wired steps replaced in place (W11 keeps the unchanged A16 C038)."""
    ma = model_assist_enabled() if model_assist is None else model_assist
    out: list[Implementation] = []
    for i in impls:
        key = (i.role_id, i.capability_id)
        if key == ("A43", "C034") and i.workflows == frozenset({"W12"}):
            out.append(_wrap(i, i.workflows, lambda b: b.payload, _merge_review,
                             tests=(f"{TEST}::test_w12_review_wired_blocks_misleading_promotion",), model_assist=ma))
        elif key == ("A22", "C039") and i.workflows in (frozenset({"W09"}), frozenset({"W08"})) \
                and i.input_model is CreativeQAInput and i.output_model is CreativeQAOutput:
            out.append(_wrap(i, i.workflows, _narrative, _merge_review,
                             tests=(f"{TEST}::test_w09_w08_inspection_wired_keeps_decision_and_adds_report",),
                             model_assist=ma))
        elif key == ("A16", "C038") and "W06" in i.workflows and i.input_model is FactCheckInput \
                and i.output_model is FactCheckOutput:
            rest = i.workflows - {"W06", "W11"}  # Batch 9 lane 2: W11 is wired too (was: W11 unchanged)
            if rest:
                out.append(dataclasses.replace(i, workflows=rest))
            out.append(_wrap(i, frozenset({"W06"}), lambda b: b.payload, _merge_factcheck,
                             knowledge_of=lambda b: b.knowledge,
                             tests=(f"{TEST}::test_w06_factcheck_wired_blocks_and_records_report",),
                             model_assist=ma))
            if "W11" in i.workflows:
                out.append(_wrap(i, frozenset({"W11"}), lambda b: b.payload, _merge_factcheck,
                                 knowledge_of=lambda b: b.knowledge,
                                 tests=(f"{B9_TEST}::test_w11_factcheck_wired_blocks_and_records_report",),
                                 model_assist=ma))
        elif key == ("A43", "C034") and i.workflows == frozenset({"W10"}) and _is_creative_review(i):
            out.append(_wrap(i, i.workflows, _creative_text, _merge_review,  # Batch 9 lane 2
                             tests=(f"{B9_TEST}::test_w10_review_wired_blocks_misleading_promotion",),
                             model_assist=ma))
        else:
            out.append(i)
    return tuple(out)


# ---- service hook: what the wired steps receive ------------------------------------------------------------------
def _approval(state: Any) -> str:
    s = str(state or "").upper()
    return "APPROVED" if s in ("APPROVED", "VERIFIED") else (s if s in ("PENDING", "REJECTED") else "UNKNOWN")


def evidence_from_context(ctx: Any) -> list[dict[str, Any]]:
    """Approved knowledge the step builders use (``topic_knowledge``: ``memory_items`` + the B7-F claim-support
    chunks) plus the retrieval adapter's context-only items (never claim support)."""
    out: dict[str, dict[str, Any]] = {}
    tk = ctx.get("topic_knowledge")
    for k in (tk.value or []) if tk else []:
        if not k.get("content"):
            continue
        mem = bool(k.get("memory_chunk"))
        out.setdefault(str(k["item_id"]), {
            "item_id": str(k["item_id"]), "text": str(k["content"])[:4000],
            "source_ref": str(k.get("source_ref") or "")[:500], "origin": "human", "approval": "APPROVED",
            "store": "memory_chunks" if mem else "other" if str(k["item_id"]).startswith("signal:") else "memory_items"})
    me = ctx.get("memory_evidence")
    for i in ((me.value or {}).get("items") or []) if me else []:
        if i.get("usage") == "claim_support" or not i.get("content"):
            continue  # claim-support chunks already arrive through topic_knowledge (as mem:<chunk>)
        prov = i.get("provenance") or {}
        origin = prov.get("origin") if prov.get("origin") in ("human", "model", "system") else "unknown"
        out.setdefault(f"mem:{i['chunk_id']}", {
            "item_id": f"mem:{i['chunk_id']}", "text": str(i["content"])[:4000],
            "source_ref": str(prov.get("source_ref") or "")[:500], "origin": origin,
            "approval": _approval(prov.get("approval_state")),
            "store": "memory_chunks"})
    return list(out.values())[:40]


def prior_content(dups_items: Iterable[dict[str, Any]], dups_chunks: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [{"ref": f"memory_item:{d['item_id']}", "kind": "similar", "score": d.get("similarity"),
            "store": "memory_items"} for d in dups_items]
    out += [{"ref": f"memory_chunk:{d['chunk_id']}", "kind": d.get("kind", "near"), "score": d.get("distance"),
             "store": "memory_chunks"} for d in dups_chunks]
    return out[:20]


__all__ = ["EXTRA_INPUTS", "WIRED_STEPS", "evidence_from_context", "model_assist_enabled", "prior_content",
           "wire_claims_pipeline"]
