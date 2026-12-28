"""Batch 6 lane C: editorial format variants (sandbox, pre-T00).

Same pattern as ``skills_b6c_research``. A variant takes the typed input of the step's default capability, runs the
default handler first (so every gate of the step still applies) and returns the default's typed output, so the next
steps run unchanged. The service builds a variant's inputs exactly as it would for the default capability (the
Batch 6 lane C block at the end of ``service.py``). The planner routes a variant only when the request names its
format, and only on a platform enabled in the sandbox.

| Workflow step (platform) | Default (unchanged) | Variant (format) | Role / capability |
|---|---|---|---|
| W12 2 Native copy (whatsapp) | C096 | ``opening_hook`` | A15 C020 Opening hook |
| W11 1 Master knowledge brief (article) | C014 | ``glossary`` | A17 C078 Glossary/tools/research page |

C020 keeps everything C096 produces (bounded LangGraph, the typed model task with its deterministic fallback, only
approved knowledge). It then opens the copy with the shortest supported knowledge point instead of the generic
intro. The hook is a restated approved item that keeps its evidence ID: no new claim, question bait or CTA. Every
claim stays linked to its item. Length and accessibility are still enforced by A28 C036 at step 3, and the claims
review by A43 C034 at step 4.

C078 keeps every C014 gate: a unique purpose, brand-scoped knowledge only, an evidence-mapped outline, research
notes never used as support, and a HOLD on thin knowledge or a duplicate purpose. When the caller requests no
sections, the outline becomes one entry per term: the approved item's title, in alphabetical order, each defined
only by that item. Requested sections are kept as the caller ordered them. Nothing is published: the website scope
is pending.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import DraftSentence, HandlerResult, StepRuntime
from brain_nexus.agents.central_brain.skills_article import (
    BriefInput,
    BriefOutput,
    OutlineSection,
    _sha,
    knowledge_brief,
)

# Routing tables (format per step, variant -> default) live in the planner's Batch 6 lane C block. ``skills`` builds
# the C020 implementation with its own W12 draft handler and models (``editorial_implementations``), so this module
# never imports ``skills`` (no import cycle).
GLOSSARY_NOTE = "glossary: one entry per approved term, defined only by its approved item (no invented definition)"


def _is_claim(s: DraftSentence) -> bool:
    return bool(s.support) and not all(i.startswith("template:") or i == "model_generated" for i in s.support)


def opening_hook(draft_copy: Callable[[StepRuntime, Any], HandlerResult], rt: StepRuntime, inp: Any) -> HandlerResult:
    """A15 C020 (W12 step 2, format ``opening_hook``): ``draft_copy`` is the A15 C096 handler (skills.draft_copy)."""
    base = draft_copy(rt, inp)
    d = base.output
    sents = list(d.sentences)
    title, closing = sents[0], sents[-1]
    intro = next(s for s in sents if s.support[:1] == ("template:intro",))
    points = [s for s in sents[2:-1] if _is_claim(s)]
    if not points:  # nothing supported to open with: keep the C096 copy unchanged (never invent a hook)
        return HandlerResult(base.status, d, (*base.warnings, "no supported point to open with: C096 copy kept"),
                             base.confidence)
    hook = min(points, key=lambda s: (len(s.text), points.index(s)))
    rest = [s for s in points if s is not hook]
    bullets = "\n".join(f"• {s.text}" for s in rest)
    body = f"*{title.text}*\n\n{hook.text}\n\n" + (f"{bullets}\n\n" if bullets else "") + closing.text
    out = d.model_copy(update={"body": body, "sentences": (title, hook, *rest, closing), "opening": hook.text})
    dropped = f"generic intro replaced by an evidence-linked opening hook ({', '.join(hook.support)})"
    return HandlerResult(base.status, out, (*base.warnings, dropped) if intro.text not in body else base.warnings,
                         base.confidence)


def glossary_brief(rt: StepRuntime, inp: BriefInput) -> HandlerResult:
    """A17 C078 (W11 step 1, format ``glossary``)."""
    base = knowledge_brief(rt, inp)
    b: BriefOutput = base.output
    if inp.sections or b.hold_code is not None:  # requested order kept; a HOLD is returned exactly as C014 made it
        return base
    facts = {k.item_id: k for k in b.knowledge}
    entries = sorted(b.outline, key=lambda s: (facts[s.support_ids[0]].title.strip().lower(), s.support_ids[0]))
    outline = tuple(OutlineSection(section_id=f"term-{i}", heading=facts[s.support_ids[0]].title.strip().rstrip(".:;"),
                                   support_ids=s.support_ids[:1], requested=False)
                    for i, s in enumerate(entries, start=1))
    body = {"brand": b.brand_id, "title": inp.title, "purpose": inp.purpose,
            "outline": [s.model_dump() for s in outline], "support": [k.item_id for k in b.knowledge],
            "gaps": list(b.evidence_gaps), "page": "glossary"}
    sha = _sha(body)
    out = b.model_copy(update={"outline": outline, "style_notes": (*b.style_notes, GLOSSARY_NOTE),
                               "brief_id": f"akb-{sha[:16]}", "brief_sha256": sha})
    return HandlerResult(base.status, out, base.warnings, base.confidence)


def _t(name: str) -> str:
    return f"test_cb_b6c_editorial::{name}"


def editorial_implementations(draft_input: type, draft_output: type,
                               draft_copy: Callable[[StepRuntime, Any], HandlerResult]) -> tuple[Implementation, ...]:
    """Called once by ``skills`` with the W12 A15 C096 models and handler."""
    def hook(rt: StepRuntime, inp: Any) -> HandlerResult:
        return opening_hook(draft_copy, rt, inp)

    return (
        Implementation("A15", "C020", frozenset({"W12"}), draft_input, draft_output,
                       frozenset({"draft authoring", "claim references", "native format templates"}), hook,
                       (_t("test_c020_hook_is_a_supported_point_never_invented"), _t("test_c020_w12_chain_and_gates")),
                       "1.0.0-sandbox", platforms=frozenset({"WhatsApp Channels"})),
    )


B6C_GLOSSARY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A17", "C078", frozenset({"W11"}), BriefInput, BriefOutput,
                   frozenset({"topic taxonomy", "knowledge graph", "source lineage"}), glossary_brief,
                   (_t("test_c078_glossary_terms_alphabetical_each_defined_by_one_item"),
                    _t("test_c078_keeps_c014_gates"), _t("test_c078_w11_chain_and_finalize")),
                   "1.0.0-sandbox", platforms=frozenset({"Google / Search"}), uses_provider=False),
)

__all__ = ["editorial_implementations", "opening_hook", "glossary_brief", "B6C_GLOSSARY_IMPLEMENTATIONS"]
