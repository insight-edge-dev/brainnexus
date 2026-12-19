"""W06 standard content pipeline on YouTube (Batch 4 lane D, sandbox, pre-T00).

Composition, not duplication: W06 on a YouTube calendar entry reuses the W09 Shorts script (A15 C021) or the W08
chaptered long-form script (A15 C058) at step 3 and the W08/W09 YouTube metadata candidate (A28 C027) at step 6, as
W06 variants of the unchanged handlers (scoped to YouTube in the planner, so WhatsApp routing is untouched). This
module holds only:

* ``script_as_draft``: a typed adapter from a W08/W09 script output to the W06 draft contract the fact-check (A16
  C038), creative (A18 C023) and compliance (A41 O41) steps read (``title``, ``body``, ``sentences``);
* the step input builders for the three YouTube variants;
* the creative profile gate at step 5. W06 step 5 ("Creative package": brand consistency and permitted rights;
  direct variant per platform) needs an owner-approved YouTube creative/visual profile. None is approved
  (owner decision), so the step HOLDS with ``CREATIVE_PROFILE_PENDING``: steps 1-4 run, nothing after step 5 runs,
  nothing is published. No profile is invented here: ``APPROVED_YOUTUBE_CREATIVE_PROFILES`` is empty and only an
  owner decision recorded outside this module may fill it.

Supported YouTube W06 formats are the in-scope native profiles ``youtube/shorts`` and ``youtube/long_form``
(``docs/h0/CLIENT_SCOPE_MAPPING.json``): calendar formats ``short_video`` and ``long_video``. Any other format has
no W06 YouTube drafting variant and the plan is HELD (``NO_EXECUTABLE_AGENT``) instead of improvising an owner.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from typing import Any, Literal, NoReturn

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import FailureClass
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import DraftSentence, SkillModel
from brain_nexus.agents.central_brain.skills_video import ScriptBeat

W06 = frozenset({"W06"})
YOUTUBE_FORMATS = ("short_video", "long_video")
SCRIPT_CAPABILITY = {"short_video": "C021", "long_video": "C058"}
CREATIVE_PROFILE_PENDING = "CREATIVE_PROFILE_PENDING"


# ---- adapter: W08/W09 script -> W06 draft contract ----------------------------------------------
class W06Draft(SkillModel):
    """What W06 steps 4-7 read from the step-3 draft. The body is the reviewable narrative (title + beats in
    order); every sentence keeps the support of the script beat it came from (nothing is added or reworded).

    A policy disclosure beat (kind ``disclosure``, e.g. the ADR-0020 finance disclaimer) is not a claim. As in the
    WhatsApp W06 draft, it is kept out of the fact-checked draft and comes back in the candidate (A28 C027 adds the
    disclaimer for financial content) where the compliance record (A41 O41) verifies it on the exact hash.
    ``beats`` keeps every script beat unchanged for the candidate step."""

    title: str = Field(min_length=1)
    body: str = Field(min_length=1)
    sentences: tuple[DraftSentence, ...] = Field(min_length=1)
    beats: tuple[ScriptBeat, ...] = Field(min_length=1)
    chapters: tuple[dict[str, Any], ...] = ()
    source_capability: Literal["C021", "C058"]


def script_as_draft(script: Mapping[str, Any], capability: str) -> W06Draft:
    """Typed adapter; raises ``pydantic.ValidationError`` on a malformed or empty script (never fills gaps)."""
    beats = tuple(ScriptBeat.model_validate(b) for b in script.get("beats") or ())
    title = str(script.get("title") or "")
    claims = [b for b in beats if b.kind != "disclosure"]
    disclosures = {b.text for b in beats if b.kind == "disclosure"}
    body = f"*{title}*\n\n" + "\n\n".join(b.text for b in claims) if claims else ""
    sentences = tuple(s for s in (DraftSentence.model_validate(x) for x in script.get("sentences") or ())
                      if s.text not in disclosures)
    return W06Draft(title=title, body=body, sentences=sentences, beats=beats,
                    chapters=tuple({"title": c["title"], "start_s": c["start_s"]}
                                   for c in script.get("chapters") or ()),
                    source_capability=capability)  # type: ignore[arg-type]


# ---- creative profile gate (step 5) -------------------------------------------------------------
class YouTubeCreativeProfile(SkillModel):
    """Required fields of an owner-approved YouTube creative/visual profile for W06 step 5 (schema only).

    Sourced from the W06 step 5 gate ("Brand consistency and permitted rights; direct variant per platform") and
    the fields the existing sandbox destination profiles already carry (``skills_video.SHORTS_PROFILE``,
    ``skills_longform.LONGFORM_PROFILE``). Values are an owner decision; none is assumed."""

    profile_id: str = Field(min_length=1)
    platform: Literal["youtube"]
    format: Literal["short_video", "long_video"]
    version: int = Field(ge=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    aspect: str = Field(min_length=3)
    safe_zone: dict[str, int]
    brand_palette: dict[str, str] = Field(min_length=1)  # role -> colour, from the brand style registry
    typeface: str = Field(min_length=1)
    typeface_license: str = Field(min_length=1)
    permitted_rights: tuple[str, ...] = Field(min_length=1)  # asset classes the brand holds rights to use
    approval_id: str = Field(min_length=1)  # the owner approval of this exact profile version
    approved_by_human: Literal[True]
    synthetic: bool


# Owner-approved profiles by format. EMPTY: no YouTube creative profile has been approved (owner decision).
APPROVED_YOUTUBE_CREATIVE_PROFILES: Mapping[str, YouTubeCreativeProfile] = {}


class CreativeProfilePending(Exception):
    """W06 YouTube step 5 cannot run: no owner-approved creative profile for the format."""

    code = CREATIVE_PROFILE_PENDING
    failure_class = FailureClass.MISSING_CONTEXT  # a HELD failure: escalated to the owner, never retried

    def __init__(self, fmt: str | None, approved_present: bool = False):
        self.fmt, self.approved_present = fmt, approved_present
        detail = ("an approved profile exists, but wiring it into the creative step is a pending follow-up (the "
                  "reused W10 C023 handler accepts static/carousel profiles only)" if approved_present
                  else "owner decision required")
        super().__init__(
            f"{CREATIVE_PROFILE_PENDING}: no usable owner-approved YouTube creative profile for format {fmt!r} "
            f"(W06 step 5 gate: brand consistency and permitted rights); {detail}. Nothing after the creative step "
            "runs and nothing is published.")


def creative_profile_gate(fmt: str | None,
                          approved: Mapping[str, YouTubeCreativeProfile] = APPROVED_YOUTUBE_CREATIVE_PROFILES
                          ) -> NoReturn:
    """W06 YouTube step 5 always holds in this batch. A synthetic or non-human-approved profile never counts."""
    prof = approved.get(fmt or "")
    usable = prof is not None and not prof.synthetic and prof.approved_by_human and prof.format == fmt
    raise CreativeProfilePending(fmt, approved_present=usable)


# ---- step inputs for the YouTube variants ------------------------------------------------------
def youtube_inputs(key: tuple[str, str | None], fmt: str | None, title: str, topic: str, keywords: list[str],
                   financial: bool, brief: Mapping[str, Any], knowledge: list[dict[str, Any]],
                   script: Mapping[str, Any], limit: int, max_rounds: int) -> dict[str, Any]:
    """Inputs for A15 C021 / A15 C058 / A28 C027 in W06. Every value comes from the context or an earlier step.
    Raises KeyError for any other key."""
    from brain_nexus.agents.central_brain.skills_longform import CHAPTER_RULES, LONGFORM_PROFILE
    from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE

    points = list(brief.get("key_points") or [])
    if key == ("A15", "C021"):
        return {"title": title, "topic": topic, "financial": financial, "platform": "youtube",
                "key_points": points[:5], "max_duration_s": int(SHORTS_PROFILE["max_duration_s"]) - 5}
    if key == ("A15", "C058"):
        titles = {k["item_id"]: k.get("title") for k in knowledge}
        return {"title": title, "topic": topic, "financial": financial, "platform": "youtube",
                "points": [{"item_id": p["item_id"], "title": (titles.get(p["item_id"]) or p["text"][:60])[:120],
                            "text": p["text"]} for p in points[:10]],
                "profile": LONGFORM_PROFILE, "chapter_rules": CHAPTER_RULES}
    if key == ("A28", "C027"):
        draft = script_as_draft(script, SCRIPT_CAPABILITY.get(fmt or "", "C021"))
        # W06 has no render, caption or cover step: those asset hashes stay empty (never invented), so the
        # candidate's assets_complete check holds it until a W08/W09 media package is attached.
        return {"title": draft.title, "topic": topic, "keywords": keywords,
                "beats": [b.model_dump(mode="json") for b in draft.beats], "financial": financial,
                "format_limit_chars": max(200, min(5000, limit)), "max_rounds": max_rounds,
                "assets": {"storyboard": "", "render_manifest": "", "captions": "", "cover": ""},
                "long_form": fmt == "long_video", "chapters": list(draft.chapters),
                "media_spec": _media_spec(fmt)}  # Batch 5 lane C: W09 (short) / W08 (long) package spec, no hashes
    raise KeyError(key)


# Batch 5 lane C: the W09 / W08 media package specification for the W06 YouTube candidate (spec only, no hashes)
def _media_spec(fmt: str | None) -> dict[str, Any] | None:
    from brain_nexus.agents.central_brain.media_contracts import package_spec_for

    spec = package_spec_for(fmt)
    return spec.model_dump(mode="json") if spec is not None else None


# ---- W06 YouTube variants (handlers untouched) ----------------------------------------------------
# (role, capability, workflow whose implementation W06-YouTube reuses unchanged)
REUSED_YOUTUBE = (("A15", "C021", "W09"), ("A15", "C058", "W08"), ("A28", "C027", "W09"))
W06_YOUTUBE_TEST = "test_cb_w06_youtube::test_w06_youtube_chain_holds_at_creative_profile"


def w06_youtube_variants(existing: Iterable[Implementation]) -> tuple[Implementation, ...]:
    pool = list(existing)
    out = []
    for role, cap, wf in REUSED_YOUTUBE:
        src = next(i for i in pool if (i.role_id, i.capability_id) == (role, cap) and wf in i.workflows)
        out.append(dataclasses.replace(src, workflows=W06, tests=tuple(src.tests) + (W06_YOUTUBE_TEST,)))
    return tuple(out)


__all__ = ["APPROVED_YOUTUBE_CREATIVE_PROFILES", "CREATIVE_PROFILE_PENDING", "CreativeProfilePending",
           "REUSED_YOUTUBE", "SCRIPT_CAPABILITY", "W06Draft", "YOUTUBE_FORMATS", "YouTubeCreativeProfile",
           "creative_profile_gate", "script_as_draft", "w06_youtube_variants", "youtube_inputs"]
