"""Production format specifications (Mission 39 lane F; sandbox, pre-T00).

One ``FormatSpec`` per producible format. Every number is copied from an existing registry in code, never invented:

* WhatsApp static / carousel and YouTube community image / carousel: ``skills_creative.CREATIVE_PROFILES`` (sandbox
  configuration, 1080x1080, 3..6 slides for a carousel);
* YouTube Shorts: frame/fps/codecs from ``skills_video.SHORTS_PROFILE`` (PROPOSED profile); the duration ceiling is the
  documented Shorts limit in ``publishing.platforms.formats.LIMITS`` (180 s, YouTube Help 10059070). The sandbox
  profile's own 60 s planning value is reported as ``profile_max_duration_s`` (stricter planning guidance), never as
  the platform limit;
* YouTube long-form: ``skills_longform.LONGFORM_PROFILE`` (16:9 1920x1080, 61..1800 s); thumbnail
  ``skills_longform.THUMBNAIL_PROFILE`` (1280x720) and the PROPOSED cover rules in ``media.validation.youtube_rules``;
* WhatsApp motion update: no WhatsApp video profile exists in the registries, so the square WhatsApp frame is reused
  and the duration bound is a SANDBOX assumption (``PENDING_OWNER``); ``formats.WA_MEDIA`` lists ``video`` as a
  work-order kind whose platform support is itself PENDING.

A platform outside the enabled planning scope (``descriptors.require_enabled``) has no spec: producing for it is
refused with the platform's own deny code (disabled platforms stay disabled).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

FormatKey = Literal["whatsapp_text", "whatsapp_static", "whatsapp_motion", "youtube_short", "youtube_long",
                    "static_post", "carousel", "youtube_carousel", "presenter_short", "presenter_long"]
FORMAT_KEYS: tuple[str, ...] = ("whatsapp_text", "whatsapp_static", "whatsapp_motion", "youtube_short",
                                "youtube_long", "static_post", "carousel", "youtube_carousel", "presenter_short",
                                "presenter_long")
WHATSAPP_MOTION_MAX_S = 30  # SANDBOX assumption (no WhatsApp video limit verified; formats.LIMIT "text" is PENDING too)


class FormatSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    platform: Literal["whatsapp", "youtube"]
    kind: Literal["text", "image", "carousel", "video"]
    width: int | None
    height: int | None
    aspect: str | None
    fps: int | None
    min_duration_ms: int | None
    max_duration_ms: int | None
    profile_max_duration_s: int | None = None
    thumbnail: tuple[int, int] | None = None  # (w, h) of the cover / thumbnail rendered with the video
    safe_area_key: str | None = None  # templates.SafeArea key for the brand template
    min_slides: int = 1
    max_slides: int = 1
    content_type: Literal["whatsapp", "shorts", "longform", "static", "carousel", "presenter"]
    workflow_id: Literal["W06", "W08", "W09", "W10", "W12"]
    use: str
    presenter: bool = False
    derived_from: tuple[str, ...]
    status: Literal["PROPOSED", "SANDBOX_CONFIG", "SANDBOX_ASSUMPTION_PENDING_OWNER"]


def _creative(key: str) -> dict:
    from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES

    return CREATIVE_PROFILES[key]


def _specs() -> dict[str, FormatSpec]:
    from brain_nexus.agents.central_brain.skills_longform import LONGFORM_PROFILE, THUMBNAIL_PROFILE
    from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE
    from brain_nexus.publishing.platforms.formats import LIMIT

    shorts_max = int(LIMIT[("youtube", "short_duration")].value or 0) * 1000
    wa_s, wa_c, yt_s, yt_c = (_creative(k) for k in ("whatsapp:static_post", "whatsapp:carousel",
                                                     "youtube:static_post", "youtube:carousel"))
    sq = {"aspect": "1:1", "fps": None, "min_duration_ms": None, "max_duration_ms": None}
    short_common = dict(platform="youtube", kind="video", width=int(SHORTS_PROFILE["width"]),
                        height=int(SHORTS_PROFILE["height"]), aspect="9:16", fps=int(SHORTS_PROFILE["fps"]),
                        min_duration_ms=1000, max_duration_ms=shorts_max,
                        profile_max_duration_s=int(SHORTS_PROFILE["max_duration_s"]),
                        thumbnail=(int(SHORTS_PROFILE["width"]), int(SHORTS_PROFILE["height"])),
                        safe_area_key="short_video", use="youtube", status="PROPOSED")
    long_common = dict(platform="youtube", kind="video", width=int(LONGFORM_PROFILE["width"]),
                       height=int(LONGFORM_PROFILE["height"]), aspect="16:9", fps=int(LONGFORM_PROFILE["fps"]),
                       min_duration_ms=int(LONGFORM_PROFILE["min_duration_s"]) * 1000,
                       max_duration_ms=int(LONGFORM_PROFILE["max_duration_s"]) * 1000,
                       thumbnail=(int(THUMBNAIL_PROFILE["width"]), int(THUMBNAIL_PROFILE["height"])),
                       safe_area_key="long_video", use="youtube", status="PROPOSED")
    yt_src = ("skills_video.SHORTS_PROFILE", "publishing.platforms.formats.LIMITS[youtube.short_duration]")
    lf_src = ("skills_longform.LONGFORM_PROFILE", "skills_longform.THUMBNAIL_PROFILE")
    out = [
        FormatSpec(key="whatsapp_text", platform="whatsapp", kind="text", width=None, height=None, aspect=None,
                   fps=None, min_duration_ms=None, max_duration_ms=None, content_type="whatsapp", workflow_id="W12",
                   use="whatsapp", derived_from=("publishing.platforms.formats.validate_whatsapp",),
                   status="SANDBOX_CONFIG"),
        FormatSpec(key="whatsapp_static", platform="whatsapp", kind="image", width=int(wa_s["width"]),
                   height=int(wa_s["height"]), safe_area_key="static_1x1", content_type="whatsapp",
                   workflow_id="W12", use="whatsapp", derived_from=("skills_creative.CREATIVE_PROFILES"
                                                                    "[whatsapp:static_post]",),
                   status="SANDBOX_CONFIG", **sq),
        FormatSpec(key="whatsapp_motion", platform="whatsapp", kind="video", width=int(wa_s["width"]),
                   height=int(wa_s["height"]), aspect="1:1", fps=30, min_duration_ms=1000,
                   max_duration_ms=WHATSAPP_MOTION_MAX_S * 1000, safe_area_key="static_1x1", content_type="whatsapp",
                   workflow_id="W12", use="whatsapp",
                   derived_from=("skills_creative.CREATIVE_PROFILES[whatsapp:static_post] (frame)",
                                 "composer.spec.WHATSAPP_MOTION_MAX_S (SANDBOX assumption)"),
                   status="SANDBOX_ASSUMPTION_PENDING_OWNER"),
        FormatSpec(key="youtube_short", content_type="shorts", workflow_id="W09", derived_from=yt_src, **short_common),
        FormatSpec(key="youtube_long", content_type="longform", workflow_id="W08", derived_from=lf_src, **long_common),
        FormatSpec(key="static_post", platform="youtube", kind="image", width=int(yt_s["width"]),
                   height=int(yt_s["height"]), safe_area_key="static_1x1", content_type="static", workflow_id="W10",
                   use="youtube", derived_from=("skills_creative.CREATIVE_PROFILES[youtube:static_post]",),
                   status="SANDBOX_CONFIG", **sq),
        FormatSpec(key="carousel", platform="whatsapp", kind="carousel", width=int(wa_c["width"]),
                   height=int(wa_c["height"]), safe_area_key="carousel_1x1", min_slides=int(wa_c["min_slides"]),
                   max_slides=int(wa_c["max_slides"]), content_type="carousel", workflow_id="W10", use="whatsapp",
                   derived_from=("skills_creative.CREATIVE_PROFILES[whatsapp:carousel]",), status="SANDBOX_CONFIG",
                   **sq),
        FormatSpec(key="youtube_carousel", platform="youtube", kind="carousel", width=int(yt_c["width"]),
                   height=int(yt_c["height"]), safe_area_key="carousel_1x1", min_slides=int(yt_c["min_slides"]),
                   max_slides=int(yt_c["max_slides"]), content_type="carousel", workflow_id="W10", use="youtube",
                   derived_from=("skills_creative.CREATIVE_PROFILES[youtube:carousel]",), status="SANDBOX_CONFIG",
                   **sq),
        FormatSpec(key="presenter_short", content_type="presenter", workflow_id="W09", presenter=True,
                   derived_from=yt_src + ("render.presenter_timeline (W09)",), **short_common),
        FormatSpec(key="presenter_long", content_type="presenter", workflow_id="W08", presenter=True,
                   derived_from=lf_src + ("render.presenter_timeline (W08)",), **long_common),
    ]
    return {s.key: s for s in out}


class FormatRefused(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def spec_for(key: str) -> FormatSpec:
    """The spec of ``key``; refuses an unknown format or a platform outside the enabled planning scope."""
    from brain_nexus.publishing.platforms.descriptors import PlatformDenied, require_enabled

    specs = _specs()
    if key not in specs:
        raise FormatRefused("UNKNOWN_FORMAT", f"format must be one of {list(FORMAT_KEYS)}")
    s = specs[key]
    try:
        require_enabled(s.platform)
    except PlatformDenied as e:  # disabled platforms provably deny (never produced for)
        raise FormatRefused(getattr(e, "code", "PLATFORM_DISABLED"), str(e)) from e
    return s


def all_specs() -> list[FormatSpec]:
    return [spec_for(k) for k in FORMAT_KEYS]


__all__ = ["FORMAT_KEYS", "FormatKey", "FormatRefused", "FormatSpec", "WHATSAPP_MOTION_MAX_S", "all_specs",
           "spec_for"]
