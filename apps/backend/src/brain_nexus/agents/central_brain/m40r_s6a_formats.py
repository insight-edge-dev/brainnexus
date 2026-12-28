"""Mission 40 recovery S6A (sandbox, pre-T00): request formats that select the RC4 creative placements.

Each format names exactly one workflow step whose (role, capability, workflow) triple is an RC4 roleMapping of
that step's owner. The planner routes that step to the variant capability only for this format and only on the
listed platforms; every other format, and the default plan, keeps today's selection (pinned explicitly). The
variant receives the inputs its default capability would receive (planner.VARIANT_DEFAULTS) and returns a superset
of the default's output (skills_m40r_creative), so every downstream step consumes it unchanged.

Pure data: the planner imports this module, so it imports nothing from the Central Brain.

Two media placements own no plan step: A22 C063 (W10 step 4) checks the YouTube carousel slideshow MP4 and A43 C030
(W12 step 4) clears the sound of the WhatsApp motion video. Both run after the render as one-step plans through the
StepEngine (media/render/capability_runtime), like the Final mission fm-4 media capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FormatVariant:
    fmt: str  # request format (ObjectiveRequest.format, normalized lower case)
    workflow_id: str
    step: int
    role_id: str  # the step owner (T03 receiver)
    capability_id: str  # the variant capability
    default_capability_id: str  # today's selection for the step (pinned)
    base_format: str  # the format the workflow's builders and profiles use
    platforms: tuple[str, ...]


VARIANTS: tuple[FormatVariant, ...] = (
    # W09 Shorts (YouTube)
    FormatVariant("short_video_brand_identity", "W09", 2, "A18", "C023", "C022", "short_video", ("youtube",)),
    FormatVariant("short_video_graphic_cover", "W09", 5, "A20", "C024", "C056", "short_video", ("youtube",)),
    FormatVariant("short_video_accessibility_review", "W09", 7, "A22", "C033", "C039", "short_video", ("youtube",)),
    # W08 long-form video (YouTube)
    FormatVariant("long_video_brand_identity", "W08", 2, "A18", "C023", "C022", "long_video", ("youtube",)),
    FormatVariant("long_video_shorts_cutdown", "W08", 3, "A19", "C051", "C052", "long_video", ("youtube",)),
    FormatVariant("long_video_graphic_thumbnail", "W08", 5, "A20", "C024", "C056", "long_video", ("youtube",)),
    FormatVariant("long_video_accessibility_review", "W08", 7, "A22", "C033", "C039", "long_video", ("youtube",)),
    # W10 static image / carousel (C056 is a YouTube capability: YouTube only)
    FormatVariant("carousel_storyboard", "W10", 1, "A18", "C022", "C023", "carousel", ("whatsapp", "youtube")),
    FormatVariant("carousel_cover_variants", "W10", 3, "A20", "C056", "C024", "carousel", ("youtube",)),
    FormatVariant("static_post_cover_variants", "W10", 3, "A20", "C056", "C024", "static_post", ("youtube",)),
    FormatVariant("carousel_final_inspection", "W10", 4, "A22", "C039", "C033", "carousel", ("whatsapp", "youtube")),
    FormatVariant("static_post_final_inspection", "W10", 4, "A22", "C039", "C033", "static_post",
                  ("whatsapp", "youtube")),
)
BY_FORMAT: dict[str, FormatVariant] = {v.fmt: v for v in VARIANTS}
BASE_FORMAT: dict[str, str] = {v.fmt: v.base_format for v in VARIANTS}
# (workflow, step) of the media placements: one-step engine plans only, never selected by a workflow plan
MEDIA_PLACEMENTS: dict[tuple[str, str, str], int] = {("A22", "C063", "W10"): 4, ("A43", "C030", "W12"): 4}


def variant_for(fmt: str | None) -> FormatVariant | None:
    return BY_FORMAT.get(fmt or "")


def variant_steps(workflow_id: str) -> dict[tuple[int, str, str], FormatVariant]:
    """(step, capability, base format) -> variant for one workflow (recognises a variant step in a plan; W10 has two
    variants per step, one per base format, so the base format the run produced decides which one ran)."""
    return {(v.step, v.capability_id, v.base_format): v for v in VARIANTS if v.workflow_id == workflow_id}


__all__ = ["BASE_FORMAT", "BY_FORMAT", "FormatVariant", "MEDIA_PLACEMENTS", "VARIANTS", "variant_for", "variant_steps"]
