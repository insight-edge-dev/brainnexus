"""Batch 7 lane D: A15 C057 "Description and references" (YouTube) at W08/W09 step 1 (sandbox, pre-T00).

RC4 sources (``TEAM_REQUIREMENTS_TREE_RC3.json``): ``capabilities[C057]`` (owner A15, platform YouTube);
``roleMappings`` (A15, C057, W06|W08|W09|W10|W11|W12|W14); A15 owns W08/W09 step 1 "Script with timing and claims"
(gate "Fact-Checking Agent accepts all claims and disclaimers"). Only W08 and W09 are declared (the YouTube video
workflows where A15 owns step 1).

The missing piece (B6_C_capabilities.md): the step-1 output contracts (``LongScriptOutput`` W08 / ``ScriptOutput``
W09) have no description field, so C057 could not return a description honestly. Resolution, **additive**:

* ``DescribedLongScriptOutput(LongScriptOutput)`` / ``DescribedShortScriptOutput(ScriptOutput)`` add exactly one
  field, ``description_references`` (``DescriptionReferences``). Every existing field, its type and its meaning are
  unchanged, so every downstream input builder (storyboard, cut, captions, cover, metadata, QA) reads the same keys.
* The inputs add exactly one optional field, ``source_refs`` (knowledge item id -> recorded source reference).
* C058/C021 keep their output types: no existing output or digest changes. C057 is selected only through the
  PROPOSED, default-OFF routing proposal ``RP-W08-W09-DESCRIPTION-REFERENCES`` (planner lane D block).

Field diff (output): ``+ description_references: {description, chapter_lines, references[{ref, item_id, source_ref,
status}], unresolved_item_ids, checks, applied: false, synthetic: true, description_sha256}``.
Field diff (input): ``+ source_refs: dict[str, str] = {}``.

Rules: the script is produced by the unchanged C058/C021 handler first (every timing/claim/disclosure rule applies);
the description restates only the script's own point beats, each followed by its reference number; a reference is
RESOLVED only when the knowledge item's recorded source reference is supplied, else UNRESOLVED (never invented); the
finance disclaimer is appended for financial topics; ``applied`` is False (A28 C027 still renders the publish
candidate description at step 6, and nothing is published).
"""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import Field

from brain_nexus.agents.central_brain import brand_voice, wording
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_longform import LongScriptInput, LongScriptOutput, longform_script
from brain_nexus.agents.central_brain.skills_video import ScriptInput, ScriptOutput, clock, short_script

DISCLOSURE = "AI-assisted synthetic sandbox draft."


class Reference(SkillModel):
    ref: int
    item_id: str
    source_ref: str | None
    status: Literal["RESOLVED", "UNRESOLVED"]


class DescriptionReferences(SkillModel):
    description: str
    chapter_lines: tuple[str, ...]
    references: tuple[Reference, ...]
    unresolved_item_ids: tuple[str, ...]
    checks: dict[str, bool]
    applied: Literal[False] = False
    synthetic: Literal[True] = True
    description_sha256: str


class DescribedLongScriptInput(LongScriptInput):
    source_refs: dict[str, str] = Field(default_factory=dict)


class DescribedShortScriptInput(ScriptInput):
    source_refs: dict[str, str] = Field(default_factory=dict)


class DescribedLongScriptOutput(LongScriptOutput):
    description_references: DescriptionReferences


class DescribedShortScriptOutput(ScriptOutput):
    description_references: DescriptionReferences


def describe(topic: str, beats, chapters, financial: bool, source_refs: dict[str, str],
             long_form: bool, voice: brand_voice.HouseVoice | None = None) -> DescriptionReferences:
    points = [b for b in beats if b.kind == "point"]
    order: list[str] = []
    for b in points:
        for s in b.support:
            if s not in order and not s.startswith(("template:", "policy.")):
                order.append(s)
    num = {item: i + 1 for i, item in enumerate(order)}
    chapter_lines = tuple(f"{clock(float(c.start_s))} {c.title}" for c in chapters)
    # Mission 44: nothing is translated. A Hindi description opens with the topic itself, and a heading without an
    # approved Hindi label is left out; the disclaimer and the synthetic notice always stay
    intro = wording.line(brand_voice.intro(voice, topic, long_form), topic)

    def heading(english: str, key: str) -> str:
        words = wording.line(english, wording.label(key))
        return f"{words}:\n" if words else ""

    body = [intro]
    if chapter_lines:
        body.append(heading("Chapters", "chapters") + "\n".join(chapter_lines))
    body.append("\n".join(f"• {b.text} " + "".join(f"[{num[s]}]" for s in b.support if s in num) for b in points))
    refs = tuple(Reference(ref=num[i], item_id=i, source_ref=source_refs.get(i),
                           status="RESOLVED" if source_refs.get(i) else "UNRESOLVED") for i in order)
    if refs:
        body.append(heading("References", "sources") + "\n".join(
            f"[{r.ref}] {r.source_ref or r.item_id + wording.line(' (source reference not recorded)')}"
            for r in refs))
    if financial:
        body.append(f"_{FINANCE_DISCLAIMER}_")
    body.append(DISCLOSURE)
    desc = "\n\n".join(body)
    unresolved = tuple(r.item_id for r in refs if r.status == "UNRESOLVED")
    checks = {"every_point_referenced": all(any(s in num for s in b.support) for b in points),
              "references_resolved": not unresolved, "disclaimer_ok": (not financial) or FINANCE_DISCLAIMER in desc,
              "only_script_points": all(b.text in desc for b in points)}
    return DescriptionReferences(description=desc, chapter_lines=chapter_lines, references=refs,
                                 unresolved_item_ids=unresolved, checks=checks,
                                 description_sha256=hashlib.sha256(desc.encode("utf-8")).hexdigest())


def _finish(base: HandlerResult, out, dr: DescriptionReferences) -> HandlerResult:
    warnings = list(base.warnings)
    if dr.unresolved_item_ids:
        warnings.append(f"references without a recorded source: {list(dr.unresolved_item_ids)} (UNRESOLVED; the "
                        "fact-check step must resolve them)")
    status = base.status
    if status in (ResultStatus.COMPLETED, ResultStatus.DRAFT) and not dr.checks["every_point_referenced"]:
        status = ResultStatus.HELD
        warnings.append("a script point has no claim reference")
    return HandlerResult(status, out, tuple(warnings), base.confidence)


def long_description(rt: StepRuntime, inp: DescribedLongScriptInput) -> HandlerResult:
    """W08 step 1: the unchanged C058 long-form script plus its description and reference list."""
    base = longform_script(rt, LongScriptInput(**inp.model_dump(exclude={"source_refs"})))
    s: LongScriptOutput = base.output
    dr = describe(inp.topic, s.beats, s.chapters, inp.financial, inp.source_refs, True, inp.voice)
    return _finish(base, DescribedLongScriptOutput(**s.model_dump(), description_references=dr), dr)


def short_description(rt: StepRuntime, inp: DescribedShortScriptInput) -> HandlerResult:
    """W09 step 1: the unchanged C021 Shorts script plus its description and reference list."""
    base = short_script(rt, ScriptInput(**inp.model_dump(exclude={"source_refs"})))
    s: ScriptOutput = base.output
    dr = describe(inp.topic, s.beats, (), inp.financial, inp.source_refs, False, inp.voice)
    return _finish(base, DescribedShortScriptOutput(**s.model_dump(), description_references=dr), dr)


def _t(name: str) -> str:
    return f"test_cb_b7d_description::{name}"


TOOLS = frozenset({"draft authoring", "claim references", "native format templates"})
_TESTS = (_t("test_c057_is_an_additive_superset_of_the_script_contracts"),
          _t("test_c057_references_resolve_only_from_recorded_sources"), _t("test_c057_routing_is_opt_in"))
B7D_DESCRIPTION_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A15", "C057", frozenset({"W08"}), DescribedLongScriptInput, DescribedLongScriptOutput, TOOLS,
                   long_description, _TESTS, "1.0.0-sandbox", platforms=frozenset({"YouTube"})),
    Implementation("A15", "C057", frozenset({"W09"}), DescribedShortScriptInput, DescribedShortScriptOutput, TOOLS,
                   short_description, _TESTS, "1.0.0-sandbox", platforms=frozenset({"YouTube"})),
)

__all__ = ["B7D_DESCRIPTION_IMPLEMENTATIONS", "DescriptionReferences", "describe"]
