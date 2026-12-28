"""Creative format catalogue (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

Each creative format maps onto an existing production format (``media.composer.spec``) for its platform, bounds and
enablement: a disabled platform is refused by ``spec_for`` (``descriptors.require_enabled``), so this catalogue can
never route around the publishing switches. Frames per aspect ratio and their safe zones come from the brand template
registry (``media.templates``); the 4:5 zone has no registry entry and is derived from the 1:1 static margins
(SANDBOX assumption, PENDING owner).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.creative.design import FAMILIES, LayoutFamily

Aspect = Literal["1:1", "4:5", "9:16", "16:9"]
ASPECTS: tuple[Aspect, ...] = ("1:1", "4:5", "9:16", "16:9")
FRAMES: dict[str, tuple[int, int]] = {"1:1": (1080, 1080), "4:5": (1080, 1350), "9:16": (1080, 1920),
                                      "16:9": (1920, 1080)}
THUMB_FRAMES: dict[str, tuple[int, int]] = {"16:9": (1280, 720), "9:16": (1080, 1920)}
SAFE_KEYS: dict[str, str] = {"1:1": "static_1x1", "9:16": "short_video", "16:9": "long_video"}
Kind = Literal["static", "carousel", "thumbnail", "video", "text"]


class CreativeFormat(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    label: str
    kind: Kind
    base: dict[str, str]  # platform -> composer FormatSpec key (enablement, bounds, use)
    aspects: tuple[Aspect, ...]  # first = primary
    layouts: tuple[LayoutFamily, ...]
    presenter: Literal["none", "full", "alternate"] = "none"
    requires_calculation: bool = False
    requires_dataset: bool = False  # supplied figures with their source (``dataset``)
    requires_copy: bool = False  # only the client's own approved words
    min_units: int = 1
    max_units: int = 1
    note: str = ""


_ALL = tuple(FAMILIES)
FORMATS: dict[str, CreativeFormat] = {f.key: f for f in (
    CreativeFormat(key="social_static", label="Static social graphic", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("1:1", "4:5", "9:16",
                                                                                           "16:9"), layouts=_ALL),
    CreativeFormat(key="educational_graphic", label="Educational graphic", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("4:5", "1:1", "9:16"),
                   layouts=("framework_grid", "checklist_card", "myth_fact", "editorial_split")),
    CreativeFormat(key="market_education", label="Market-education graphic", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("1:1", "4:5", "16:9"),
                   layouts=("editorial_split", "comparison_split", "typographic_poster", "myth_fact"),
                   note="concepts only: no market data, prices, index levels or fund returns"),
    CreativeFormat(key="financial_infographic", label="Financial infographic", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("4:5", "1:1", "9:16"),
                   layouts=("data_hero", "timeline_flow", "comparison_split"), requires_calculation=True,
                   note="numbers only from a verified calculation (media.creative.finance)"),
    CreativeFormat(key="data_visualization", label="Data visualization", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("4:5", "1:1", "16:9", "9:16"),
                   layouts=("data_hero", "timeline_flow", "comparison_split"), requires_dataset=True,
                   note="numbers only from supplied data with its source and date (media.creative.dataset)"),
    CreativeFormat(key="market_update", label="Financial market update", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("4:5", "1:1", "9:16"),
                   layouts=("data_hero",), requires_dataset=True,
                   note="supplied market data only: licensed feed, official publication or client records, days old at "
                        "most; no cause, outlook or advice"),
    CreativeFormat(key="concept_explainer", label="Trading concept explainer", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("4:5", "1:1", "9:16", "16:9"),
                   layouts=("editorial_split", "framework_grid", "typographic_poster"),
                   note="labelled schematic diagrams, never market data"),
    CreativeFormat(key="brand_promo", label="Brand promotion", kind="static",
                   base={"youtube": "static_post", "whatsapp": "whatsapp_static"}, aspects=("1:1", "4:5", "9:16", "16:9"),
                   layouts=("typographic_poster", "editorial_split", "framework_grid"), requires_copy=True,
                   note="the client's approved words only; finance content keeps its call-to-action rules"),
    CreativeFormat(key="carousel", label="Multi-slide carousel", kind="carousel",
                   base={"whatsapp": "carousel", "youtube": "youtube_carousel"}, aspects=("1:1", "4:5"), layouts=_ALL,
                   min_units=3, max_units=6),
    CreativeFormat(key="motion_graphic", label="Motion graphic", kind="video",
                   base={"whatsapp": "whatsapp_motion", "youtube": "youtube_short"}, aspects=("1:1", "4:5", "9:16"),
                   layouts=_ALL, min_units=2, max_units=6),
    CreativeFormat(key="faceless_short", label="Faceless Short", kind="video", base={"youtube": "youtube_short"},
                   aspects=("9:16",), layouts=_ALL, min_units=3, max_units=8),
    CreativeFormat(key="presenter_short", label="AI presenter Short", kind="video",
                   base={"youtube": "presenter_short"}, aspects=("9:16",), layouts=_ALL, presenter="full",
                   min_units=2, max_units=6, note="presenter from the mock provider: SYNTHETIC placeholder"),
    CreativeFormat(key="hybrid_short", label="Hybrid presenter + B-roll Short", kind="video",
                   base={"youtube": "presenter_short"}, aspects=("9:16",), layouts=_ALL, presenter="alternate",
                   min_units=3, max_units=8),
    CreativeFormat(key="longform_education", label="Long-form educational video", kind="video",
                   base={"youtube": "youtube_long"}, aspects=("16:9",), layouts=_ALL, min_units=4, max_units=24),
    CreativeFormat(key="youtube_thumbnail", label="YouTube thumbnail", kind="thumbnail",
                   base={"youtube": "youtube_long"}, aspects=("16:9", "9:16"),
                   layouts=("typographic_poster", "data_hero", "comparison_split", "editorial_split")),
    CreativeFormat(key="script_captions", label="Script and captions", kind="text",
                   base={"youtube": "youtube_short", "whatsapp": "whatsapp_text"}, aspects=("9:16",), layouts=_ALL,
                   min_units=3, max_units=8),
)}


class FormatRefused(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


def resolve(key: str, platform: str) -> tuple[CreativeFormat, object]:
    """``(creative format, composer FormatSpec)``; a disabled platform or unknown pairing is refused."""
    from brain_nexus.media.composer.spec import FormatRefused as SpecRefused
    from brain_nexus.media.composer.spec import spec_for

    f = FORMATS.get(key)
    if f is None:
        raise FormatRefused("CREATIVE_FORMAT_UNKNOWN", f"format must be one of {sorted(FORMATS)}")
    base = f.base.get(platform)
    if base is None:
        raise FormatRefused("PLATFORM_NOT_SUPPORTED_FOR_FORMAT", f"{key} supports {sorted(f.base)}")
    try:
        spec = spec_for(base)
    except SpecRefused as e:  # disabled platforms provably deny
        raise FormatRefused(e.code, e.message) from e
    return f, spec


def safe_zone(aspect: str, frame: tuple[int, int], *, thumbnail: bool = False, brand_id: str = "",
              template_id: str | None = None) -> dict[str, int | str]:
    """Pixel insets for a frame from the template registry (``status`` says where the numbers came from)."""
    from brain_nexus.media.templates import resolve_template

    sa = resolve_template(brand_id or "sandbox", template_id).safe_areas
    key = ("thumbnail_16x9" if aspect == "16:9" else "thumbnail_9x16") if thumbnail else SAFE_KEYS.get(aspect)
    w, h = frame
    if key and key in sa:
        z = sa[key]
        sx, sy = w / z["width"], h / z["height"]
        return {"top_px": round(z["top_px"] * sy), "bottom_px": round(z["bottom_px"] * sy),
                "left_px": round(z["left_px"] * sx), "right_px": round(z["right_px"] * sx),
                "source": f"templates:{key}", "status": "REGISTRY"}
    base = sa["static_1x1"]
    m = base["left_px"] / base["width"]
    return {"top_px": round(h * m), "bottom_px": round(h * m), "left_px": round(w * m), "right_px": round(w * m),
            "source": "derived from templates:static_1x1 margins", "status": "SANDBOX_ASSUMPTION_PENDING_OWNER"}


__all__ = ["ASPECTS", "Aspect", "CreativeFormat", "FORMATS", "FRAMES", "FormatRefused", "SAFE_KEYS", "THUMB_FRAMES",
           "resolve", "safe_zone"]
