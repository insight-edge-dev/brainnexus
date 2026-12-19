"""PROPOSED YouTube visual profiles for W06 step 5 (Batch 5 lane C, sandbox, pre-T00).

These are *proposals for the owner*, not approvals. Every value is copied from an existing sandbox W08/W09
specification in code (``skills_video.SHORTS_PROFILE`` / ``CAPTION_RULES`` / cover constants,
``skills_longform.LONGFORM_PROFILE`` / ``THUMBNAIL_PROFILE`` / ``CHAPTER_RULES``); fields that only the owner can
decide (brand palette, typeface and its licence, permitted rights, approval id) are listed in
``pending_owner_fields`` and left empty. A proposal has ``status="PROPOSED"``, ``approved_by=None`` and
``synthetic=True``; it is never placed in ``w06_youtube.APPROVED_YOUTUBE_CREATIVE_PROFILES`` and cannot satisfy the
W06 creative-profile gate (``creative_profile_gate`` keeps holding with ``CREATIVE_PROFILE_PENDING``).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PENDING_OWNER_FIELDS = ("brand_palette", "typeface", "typeface_license", "permitted_rights", "approval_id")


class ProposedYouTubeCreativeProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str
    platform: Literal["youtube"]
    format: Literal["short_video", "long_video"]
    version: int = Field(ge=1)
    status: Literal["PROPOSED"]
    approved_by: None = None
    synthetic: Literal[True]
    width: int
    height: int
    aspect: str
    fps: int
    container: str
    video_codec: str
    audio_codec: str
    min_duration_s: int | None
    max_duration_s: int
    safe_zone: dict[str, int]
    caption_rules: dict[str, float]
    thumbnail: dict[str, Any]  # frame, aspect, safe zone, headline rules of the cover/thumbnail
    chapter_rules: dict[str, int] | None
    media_package_spec_id: str
    pending_owner_fields: tuple[str, ...]
    derived_from: tuple[str, ...]
    note: str


def _build() -> dict[str, ProposedYouTubeCreativeProfile]:
    from brain_nexus.agents.central_brain.media_contracts import w08_package_spec, w09_package_spec
    from brain_nexus.agents.central_brain.skills_longform import CHAPTER_RULES, LONGFORM_PROFILE, THUMBNAIL_PROFILE
    from brain_nexus.agents.central_brain.skills_video import (
        CAPTION_RULES,
        COVER_FONT_PX,
        COVER_MAX_LINES,
        SHORTS_PROFILE,
    )

    note = ("PROPOSED by the sandbox from existing W08/W09 sandbox specifications; not an owner decision. Values "
            "must be verified against the platform's current published rules and approved by the owner.")
    cover_rules = {"font_px": COVER_FONT_PX, "max_lines": COVER_MAX_LINES, "layout": "brand_template_centered",
                   "imagery": "brand template only (no stock, generated or third-party imagery)"}

    def common(p: Mapping[str, Any]) -> dict[str, Any]:
        return {"platform": "youtube", "version": 1, "status": "PROPOSED", "approved_by": None, "synthetic": True,
                "width": int(p["width"]), "height": int(p["height"]), "aspect": str(p["aspect"]), "fps": int(p["fps"]),
                "container": str(p["container"]), "video_codec": str(p["video_codec"]),
                "audio_codec": str(p["audio_codec"]), "max_duration_s": int(p["max_duration_s"]),
                "safe_zone": dict(p["safe_zone"]), "caption_rules": dict(CAPTION_RULES),
                "pending_owner_fields": PENDING_OWNER_FIELDS, "note": note}

    short = ProposedYouTubeCreativeProfile(
        profile_id="proposed.youtube_shorts.visual.v1", format="short_video", **common(SHORTS_PROFILE),
        min_duration_s=None, chapter_rules=None,
        thumbnail={"width": int(SHORTS_PROFILE["width"]), "height": int(SHORTS_PROFILE["height"]),
                   "aspect": SHORTS_PROFILE["aspect"], "safe_zone": dict(SHORTS_PROFILE["safe_zone"]), **cover_rules},
        media_package_spec_id=w09_package_spec().spec_id,
        derived_from=("skills_video.SHORTS_PROFILE", "skills_video.CAPTION_RULES",
                      "skills_video.COVER_FONT_PX/COVER_MAX_LINES/cover_variants"))
    long_ = ProposedYouTubeCreativeProfile(
        profile_id="proposed.youtube_longform.visual.v1", format="long_video", **common(LONGFORM_PROFILE),
        min_duration_s=int(LONGFORM_PROFILE["min_duration_s"]), chapter_rules=dict(CHAPTER_RULES),
        thumbnail={"width": int(THUMBNAIL_PROFILE["width"]), "height": int(THUMBNAIL_PROFILE["height"]),
                   "aspect": THUMBNAIL_PROFILE["aspect"], "safe_zone": dict(THUMBNAIL_PROFILE["safe_zone"]),
                   **cover_rules},
        media_package_spec_id=w08_package_spec().spec_id,
        derived_from=("skills_longform.LONGFORM_PROFILE", "skills_longform.THUMBNAIL_PROFILE",
                      "skills_longform.CHAPTER_RULES", "skills_video.CAPTION_RULES"))
    return {"short_video": short, "long_video": long_}


# Read-only mapping: format -> proposal. NOT approvals; never merged into APPROVED_YOUTUBE_CREATIVE_PROFILES.
PROPOSED_YOUTUBE_CREATIVE_PROFILES: Mapping[str, ProposedYouTubeCreativeProfile] = MappingProxyType(_build())


def proposals_view() -> dict[str, Any]:
    """JSON view for a future read-only endpoint (main session wires the route; see the lane report)."""
    from brain_nexus.agents.central_brain.w06_youtube import APPROVED_YOUTUBE_CREATIVE_PROFILES

    return {"items": [p.model_dump(mode="json") for _, p in sorted(PROPOSED_YOUTUBE_CREATIVE_PROFILES.items())],
            "approved_count": len(APPROVED_YOUTUBE_CREATIVE_PROFILES), "status": "PROPOSED", "synthetic": True}


__all__ = ["PENDING_OWNER_FIELDS", "PROPOSED_YOUTUBE_CREATIVE_PROFILES", "ProposedYouTubeCreativeProfile",
           "proposals_view"]
