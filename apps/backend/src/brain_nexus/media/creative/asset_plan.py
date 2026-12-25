"""What a brief should ask real providers for (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

``plan_assets(brief, max_images=n)`` returns the pictures, narrations and presenter clips a piece needs as
``AssetNeed`` records. It asks nobody and spends nothing.

A picture prompt is art direction for one unit, not a topic name: a concrete still life that carries the unit's idea,
the free area its layout needs for words, the brief's own colours, and one medium, light and lens for the whole series.
It never asks for text, figures, charts, logos, people or money: words and figures are set by the layout from the
verified calculation, never drawn by an image model. Every prompt passes ``artwork.screen_prompt``.

The spoken text is exactly the text the scene is timed by and the captions show, in the language of the piece.
"""

from __future__ import annotations

import math
import re

from brain_nexus.media.creative import artwork as art
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import photo as PH
from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.creative.brief import VOICED_FORMATS, ContentUnit, StructuredCreativeBrief, timed_text
from brain_nexus.media.creative.formats import FRAMES, THUMB_FRAMES
from brain_nexus.media.creative.motion import CUT_MIN_S
from brain_nexus.media.creative.palette import hls

# the idea of every concept picture as a thing one can put on a table and light
SUBJECTS: dict[str, str] = {
    "baskets": "three woven baskets side by side, each holding a different kind of fruit",
    "one_basket": "a single small woven basket overfilled with eggs near the edge of a table",
    "boat": "a small wooden sailing boat model on calm rippled water",
    "bowl": "a ceramic bowl of fresh vegetables and grains",
    "bulb": "a clear glass light bulb glowing softly on a wooden surface",
    "calendar": "twelve smooth river stones set in an even row, one a little larger than the others",
    "candle": "a tall and a short unlit pillar candle standing side by side",
    "chat": "two paper speech bubbles without any marks, leaning against each other",
    "checklist": "a neat row of small wooden pegs, most of them standing in their holes",
    "circuit": "copper lines crossing a dark slate surface like small paths",
    "compass": "a brass compass with a plain unmarked dial lying open on linen cloth",
    "dumbbell": "a pair of small dumbbells beside a folded towel and a glass of water",
    "gears": "a few brass gears of different sizes fitting into each other",
    "globe": "a plain matte globe with raised land shapes and no lettering",
    "growth": "a row of potted seedlings, each one a little taller than the one before",
    "heart": "a smooth red glass heart resting in a bed of green leaves",
    "home_key": "a small wooden house model with an old brass key in front of it",
    "hourglass": "an hourglass with fine sand running through it",
    "jar": "a clear glass jar slowly filling with golden grains",
    "laptop": "a closed laptop with a notebook and a pencil on a tidy desk",
    "leaky_tank": "a glass jug of water with a thin steady drip leaving it",
    "loaf": "a freshly baked loaf of bread with two slices cut from it",
    "magnifier": "a magnifying glass lying over the grain of a wooden board",
    "mat": "a rolled exercise mat beside a pair of clean trainers",
    "megaphone": "a matte paper cone shaped like a megaphone on a plain stand",
    "oven": "a tray of bread rolls in front of a warm glowing oven",
    "plate": "a ceramic plate divided into colourful portions of food",
    "price_range": "a glass marble resting in a groove between two wooden rails",
    "risk_reward": "a wooden seesaw with a small stone on one side and a larger one on the other",
    "risk_slice": "a round cake with one very thin slice set apart",
    "scale": "a brass balance scale at rest, a green leaf on one pan and a stone on the other",
    "shield": "a small plant under a clear glass dome",
    "shop": "the front of a small shop model with an open door and warm light inside",
    "shrinking_basket": "three market baskets in a row, each holding fewer vegetables than the last",
    "signpost": "a wooden signpost with two blank boards at a fork of a gravel path",
    "stairs": "wooden building blocks forming a gentle flight of stairs",
    "starter": "a glass jar of lively sourdough starter with a wooden spoon",
    "steady": "a stack of five smooth stones in perfect balance",
    "summit": "a small flag without any marks on top of a rounded rock, soft hills behind it",
    "target": "three plain concentric wooden rings with a dart resting in the centre",
    "trend_average": "a smooth ribbon laid over a rough wavy rope",
    "umbrella": "an open umbrella standing over a small potted plant while soft rain falls around it"}
FALLBACK = "a small arrangement of a ceramic vase, a folded cloth and a single green branch"

# one medium, light and lens for a whole piece (chosen by the brief's own artwork style)
_CRAFT = ("handmade layered paper craft with crisp cut edges and fine paper grain", "soft light from the left, short "
          "gentle shadows", "seen straight on")
_SOLID = ("matte sculpted objects with rounded edges, like a carefully built studio set", "large soft studio light "
          "from the upper left, clean shadows", "seen slightly from above")
_REAL = ("editorial still life with real materials and natural texture", "soft morning window light from the left, "
         "gentle falloff", "50 mm lens at eye level, shallow depth of field, softly blurred background")
SERIES = {"paper_layers": _CRAFT, "flow_ribbons": _CRAFT, "isometric_blocks": _SOLID, "geometric_grid": _SOLID,
          "concentric_orbits": _SOLID}
AVOID = ("Do not draw any text, letters, numbers, currency symbols, charts, graphs, arrows, logos, brand marks, "
         "watermarks, screens, people, faces or hands. No banknotes, coins or piles of money. One subject only, no "
         "borders, no collage.")
_HUES = ((0.03, "red"), (0.1, "warm orange"), (0.17, "golden yellow"), (0.3, "leaf green"), (0.45, "deep green"),
         (0.54, "teal"), (0.69, "blue"), (0.8, "violet"), (0.93, "magenta"), (1.01, "red"))


def colour_name(c: str) -> str:
    """A colour in words (an image model may draw a hex code as text)."""
    h, li, s = hls(c)
    if s < 0.12:
        return "near black" if li < 0.12 else "charcoal" if li < 0.35 else "soft grey" if li < 0.75 else "off-white"
    hue = next(n for top, n in _HUES if h <= top)
    depth = "very dark " if li < 0.16 else "dark " if li < 0.34 else "" if li < 0.66 else "pale " if li < 0.88 else "very pale "
    return f"{depth}{hue}"


def _palette_words(brief: StructuredCreativeBrief) -> str:
    p = brief.visual.palette
    names = list(dict.fromkeys(colour_name(c) for c in (p.background, p.primary, p.secondary, p.artwork[1])))
    return f"{', '.join(names[:3])}, with one accent of {colour_name(p.accent)}"


def _idea(unit: ContentUnit, language: str) -> str:
    """The thought behind the picture, without any figure in it. Hindi words are left out: a model tends to draw them."""
    if language != "en":
        return ""
    line = re.sub(r"[₹$€£]?\s?\d[\d,.]*\s?(%|lakh|crore)?", "", unit.headline)
    line = re.sub(r"\s+", " ", line).strip(" .?!:;,")
    return line if 8 <= len(line) <= 110 else ""


def picture_prompt(brief: StructuredCreativeBrief, unit: ContentUnit, scene: str | None, aspect: str, *,
                   thumb: bool = False, video: bool = False) -> str:
    language = brief.audience.language
    arr: PH.Arrangement = "presenter" if unit.presenter and video else PH.arrangement(
        unit.layout_family, unit.composition, aspect, thumb=thumb, video=video)
    medium, light, lens = SERIES.get(brief.visual.design.artwork_style, _REAL)
    free = PH.free_area(arr, aspect)
    if free:
        where = {"the left half": "the right third", "the upper half": "the lower half", "the lower half":
                 "the upper half", "the left two thirds": "the right third",
                 "the lower two thirds": "the upper third"}[free]
        room = (f"The subject stands in {where} of the frame, complete and not cut off; {free} must stay calm, evenly toned "
                "and empty, because words will be placed there.")
    else:
        room = ("The subject stands in the middle, complete, with clear space around it on every side; nothing "
                "important near the edges.")
    _x, _y, bw, bh = PH.picture_box(arr, aspect, video=video)
    fw, fh = (THUMB_FRAMES if thumb else FRAMES)[aspect]
    if fw * bw > fh * bh * 1.6:
        room += " It fills no more than half of the picture's height."  # a wide strip is cut from this picture
    subject = SUBJECTS.get(scene or "", FALLBACK)
    base = (f"{subject[0].upper()}{subject[1:]}. {medium[0].upper()}{medium[1:]}; {light}; {lens}. {room} Colours: "
            f"{_palette_words(brief)}. Mood: {brief.visual.artwork.mood}. Every picture of this series shares the same "
            f"medium, light and colours.")
    idea = _idea(unit, language)
    for told in ([f" It should suggest, without any words: {idea}."] if idea else []) + [""]:
        prompt = f"{base}{told} {AVOID}"
        if not art.screen_prompt(prompt):
            return prompt[:4000]
    raise ValueError("the picture prompt fails the imagery rules")  # the fixed words are tested: cannot happen


def _picture_led(unit: ContentUnit) -> bool:
    return unit.layout_family in ("editorial_split", "typographic_poster")


def _seconds(brief: StructuredCreativeBrief, unit: ContentUnit) -> float:
    t = brief.timing
    if t is not None and unit.index < len(t.scenes_ms):
        return t.scenes_ms[unit.index] / 1000
    return len(timed_text(unit, True).split()) / 2.4


def plan_assets(brief: StructuredCreativeBrief, *, max_images: int) -> tuple[AssetNeed, ...]:
    """The pictures (at most ``max_images``), narrations and presenter clips of a piece, in the order of its units.
    The same brief always gives the same needs. With one picture for several units it is ordered for the whole piece."""
    from brain_nexus.media.creative.produce import unit_scenes

    if brief.format_kind not in ("static", "carousel", "thumbnail", "video"):
        return ()
    aspect = brief.visual.primary_aspect
    thumb = brief.format_kind == "thumbnail"
    frame = (THUMB_FRAMES if thumb else FRAMES)[aspect]
    video = brief.format_kind == "video"
    language = brief.audience.language
    scenes = unit_scenes(brief)

    def picture(u: ContentUnit, need_id: str, unit_id: str | None) -> AssetNeed:
        scene = scenes[u.index] if u.index < len(scenes) else None
        arr: PH.Arrangement = "presenter" if u.presenter and video else PH.arrangement(
            u.layout_family, u.composition, aspect, thumb=thumb, video=video)
        _x, _y, w, h = PH.picture_box(arr, aspect, video=video)
        purpose = ("thumbnail" if thumb else "b_roll" if u.presenter and video else "infographic"
                   if u.layout_family == "data_hero" else "hero" if u.index == 0 else "scene")
        return AssetNeed(need_id=need_id, role="artwork", unit_id=unit_id, purpose=purpose,  # type: ignore[arg-type]
                         text=picture_prompt(brief, u, scene, aspect, thumb=thumb, video=video),
                         width=max(256, min(4096, round(frame[0] * w))), height=max(256, min(4096, round(frame[1] * h))),
                         required=u.index == 0 or (_picture_led(u) and not u.presenter))
    wanted = [u for u in brief.units if not (video and u.presenter) or _seconds(brief, u) >= CUT_MIN_S]
    # a talking scene can do without its picture; the opening one and the scenes that are a picture cannot
    order = sorted(wanted, key=lambda u: (bool(video and u.presenter), u.index != 0, not _picture_led(u), u.index))
    chosen = {u.unit_id for u in order[:max(0, max_images)]}
    out: list[AssetNeed] = []
    if max_images == 1 and len(brief.units) > 1:
        lead = order[0] if order else brief.units[0]
        out.append(picture(lead, "art:cover", None).model_copy(update={"purpose": "hero", "required": True}))
        chosen = set()
    spoken = video and brief.format_key in VOICED_FORMATS
    for u in brief.units:
        if u.unit_id in chosen:
            out.append(picture(u, f"art:{u.unit_id}", u.unit_id))
        if spoken:
            top = min(600, max(4, math.ceil(_seconds(brief, u) * 1.6)))
            text = timed_text(u, True)
            out.append(AssetNeed(need_id=f"pres:{u.unit_id}", role="presenter", unit_id=u.unit_id, purpose="presenter",
                                 text=text, language=language, width=frame[0], height=frame[1],  # type: ignore[arg-type]
                                 max_seconds=top) if u.presenter else
                       AssetNeed(need_id=f"say:{u.unit_id}", role="narration", unit_id=u.unit_id, purpose="voice_over",
                                 text=text, language=language, max_seconds=top))  # type: ignore[arg-type]
    return tuple(out)


assert set(ill.SCENES) <= set(SUBJECTS), "every concept picture needs a subject for its prompt"

__all__ = ["AVOID", "SUBJECTS", "colour_name", "picture_prompt", "plan_assets"]
