"""What a brief should ask real providers for (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

``plan_assets(brief, max_images=n)`` returns the pictures, narrations and presenter clips a piece needs as
``AssetNeed`` records. It asks nobody and spends nothing.

A picture prompt is art direction for one unit, not a topic name: a concrete still life that carries the unit's idea,
the free area its layout needs for words, the brief's own colours, and one medium, light and lens for the whole series.
It never asks for text, figures, charts, logos, people or money: words and figures are set by the layout from the
verified calculation, never drawn by an image model. Every prompt passes ``artwork.screen_prompt``.

A directed unit (``setting``) and every unit of a real script is photographed in the category's own world (``category``):
one place, grade and light for the whole piece, another view for every scene. Screens and people from behind belong there;
nothing on a screen can be read. The things on a table (``SUBJECTS``) are only for undirected sandbox pieces.

The spoken text is exactly the text the scene is timed by and the captions show, in the language of the piece.
"""

from __future__ import annotations

import math
import re

from brain_nexus.media.creative import artwork as art
from brain_nexus.media.creative import category as cat
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import photo as PH
from brain_nexus.media.creative.asset_need import AssetNeed
from brain_nexus.media.creative.brief import VOICED_FORMATS, ContentUnit, StructuredCreativeBrief, timed_text
from brain_nexus.media.creative.formats import FRAMES, THUMB_FRAMES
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

CUTAWAY_FROM_S = 4.0  # a presenter who speaks longer than this is cut to the scene's picture

# one medium, light and lens for a whole piece (chosen by the brief's own artwork style)
_CRAFT = ("handmade layered paper craft with crisp cut edges and fine paper grain", "soft light from the left, short "
          "gentle shadows", "seen straight on")
_SOLID = ("matte sculpted objects with rounded edges, like a carefully built studio set", "large soft studio light "
          "from the upper left, clean shadows", "seen slightly from above")
_REAL = ("editorial still life with real materials and natural texture", "soft morning window light from the left, "
         "gentle falloff", "50 mm lens at eye level, shallow depth of field, softly blurred background")
# a video cuts from picture to picture: each scene is photographed from another distance and side
VIEWS = (("a wide view that shows the place around it", "wide-angle lens, everything calm and in order"),
         ("a close view, near enough to feel the material", "short telephoto lens, very shallow depth of field"),
         ("seen from straight above", "standard lens, clean graphic arrangement"),
         ("at a medium distance, at eye level", "standard lens, background softly out of focus"),
         ("from low down, close to the surface it stands on", "wide-angle lens, something near the camera out of focus"),
         ("in a three-quarter view from slightly above", "portrait lens, soft background"))
_OWN_VIEW = re.compile(r"\b(close|macro|wide|above|aerial|overhead|low angle|distance|through|behind)\b", re.I)
PLACES = ("on a wooden table by the window of a lived-in Indian family home", "on a tidy desk in a quiet study at dusk, "
          "one warm lamp on", "on the counter of a small neighbourhood shop in the early morning",
          "on a stone balcony ledge with green plants behind it", "on a linen cloth in a bright kitchen",
          "on a shelf in a calm living room, evening light")
_OUTSIDE = frozenset({"boat", "signpost", "summit", "umbrella", "shop", "circuit", "candle"})  # they bring their own place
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


# a scene in the category's own world: screens may glow in it and people may work in it, but nothing can be read
UNREADABLE = ("Every screen, page and sign in the picture is out of focus or turned away and shows only soft, blurred shapes: nothing on "
              "it can be read.")
AVOID_DIRECTED = ("Do not draw any text, letters, numbers, prices, currency symbols, chart labels, logos, brand marks or watermarks. No "
                  "faces turned to the camera, no recognisable people, no extra fingers. No banknotes, coins or piles of money. No borders, "
                  "no collage, no illustration, no visual metaphor.")
_FINE_DETAIL = " Fine natural detail, because the picture is also shown closer."
_BELIEVABLE = ": real materials, natural imperfections, believable work, nothing staged"
CLIP_MOST = 2000  # ``clip_tasks.ClipNeed``
_LIGHT = ("wide-angle lens, the foreground sharp, clear depth behind it", "short telephoto lens, very shallow depth of field",
          "standard lens at eye level, background softly out of focus", "wide-angle lens from low down, something near the camera out of focus",
          "portrait lens in a three-quarter view, soft background")


def is_real(brief: StructuredCreativeBrief) -> bool:
    """Made from the script of a real production run."""
    return "production-run:" in str(brief.messaging.copy_ref or "")


def is_directed(brief: StructuredCreativeBrief, unit: ContentUnit) -> bool:
    return bool(unit.setting) or is_real(brief)


def carried(unit: ContentUnit) -> str:
    """What carries a directed scene instead of a picture of its own: its presenter, its diagram or nothing ("")."""
    return "presenter" if unit.treatment == "presenter" and unit.presenter else \
        "diagram" if unit.treatment == "diagram" and unit.diagram else ""


def look_of(brief: StructuredCreativeBrief) -> cat.Look:
    """The visual world of a brief. Its notice says how broad its category is, its topic says the rest."""
    from brain_nexus.media.creative.brief import CATEGORY_NOTICE

    notice = next((d for d in brief.disclaimers if d.kind in ("finance", "category")), None)
    if notice is None or notice.kind == "finance":
        said = "finance"
    else:  # three categories share one notice: it names none of them
        same = [k.replace("_", " ") for k, t in CATEGORY_NOTICE.items() if t == notice.text]
        said = same[0] if len(same) == 1 else ""
    look = cat.look_for(said, brief.topic)
    # a Hindi topic nobody listed: its main sentence may name the subject (an English one is never guessed at like this)
    return cat.look_for(said, f"{brief.topic} {brief.messaging.key_message}") if look.derived and brief.audience.language != "en" else look


def scene_of(brief: StructuredCreativeBrief, unit: ContentUnit, look: cat.Look | None = None) -> str:
    """What the picture of a directed unit shows: the script's idea, or the category's own scene where the idea belongs
    to another world (an older script still brings such ideas)."""
    thumb = brief.format_kind == "thumbnail"
    return cat.fitting(look or look_of(brief), unit.picture_idea, timed_text(unit, True) or unit.headline, seed=brief.topic,
                       index=unit.index, thumb=thumb)


def _place(brief: StructuredCreativeBrief, unit: ContentUnit, look: cat.Look) -> str:
    given = unit.setting.strip()
    fits = bool(given) and cat.relevance(look, given).ok and not cat.readable(given) and not art.screen_prompt(given)
    return (given if fits else cat.place_for(look, brief.topic)).rstrip(" .")


def _directed_prompt(brief: StructuredCreativeBrief, unit: ContentUnit, aspect: str, room: str, *, wide: bool) -> str:
    """The order for one photograph in the category's own world. ``wide``: the picture stands behind a diagram."""
    look, p, n = look_of(brief), brief.visual.palette, unit.index
    place = _place(brief, unit, look)
    colours = (f"Grade: natural, slightly muted, with quiet touches of {colour_name(p.primary)} and one small accent of "
               f"{colour_name(p.accent)}")
    never = f"Nothing from another trade or world: no {', no '.join(look.unrelated[:8])}." if look.unrelated else ""
    if wide:
        base = (f"{place}. Realistic editorial photography, used as a calm background: the empty place itself, no person and no "
                "single object in front, wide-angle lens focused on the foreground edge, everything behind it softly out of focus, low "
                "contrast, dark and evenly toned over the whole middle of the frame, because a diagram will be placed there. "
                f"{colours}. Every picture of this series is taken in the same place, in the same light and grade.")
        scenes = [""]
    else:
        base = (f" The place: {place[0].lower()}{place[1:]}. Realistic editorial photography on a full-frame camera"
                f"{_BELIEVABLE}; {{view}}. The light of the place itself "
                f"with one clear direction, soft shadows, a foreground, a middle and a deep background. {room} {colours}. Every "
                "picture of this series is taken in the same place, on the same day, with the same light and grade; only the view "
                "and the distance change.")
        scenes = [scene_of(brief, unit, look), cat.own_scene(look, brief.topic, n)]
    for scene in scenes:
        view = "from the distance and side described" if _OWN_VIEW.search(scene) else _LIGHT[n % len(_LIGHT)]
        head = f"{scene[:1].upper()}{scene[1:].rstrip(' .')}." if scene else ""
        prompt = " ".join(x for x in (head, base.replace("{view}", view).strip(), UNREADABLE, never, AVOID_DIRECTED) if x)
        if not art.screen_prompt(prompt):
            return prompt[:4000]
    raise ValueError("the picture prompt fails the imagery rules")  # the fixed words are tested: cannot happen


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
    if is_directed(brief, unit) and carried(unit) == "diagram":
        return _directed_prompt(brief, unit, aspect, "", wide=True)
    if video:
        return _scene_prompt(brief, unit, scene, aspect)
    language = brief.audience.language
    arr = PH.static_arrangement(unit, kind=brief.format_kind, thumb=thumb)
    medium, light, lens = _REAL if unit.picture_idea else SERIES.get(brief.visual.design.artwork_style, _REAL)
    free = PH.free_area(arr, aspect)
    if free:
        where = {"the left half": "the right third", "the upper half": "the lower half", "the lower half":
                 "the upper half", "the upper third": "the middle", "the left two thirds": "the right third",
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
    if is_directed(brief, unit):
        return _directed_prompt(brief, unit, aspect, room, wide=False)
    subject = unit.picture_idea.rstrip(" .") or SUBJECTS.get(scene or "", FALLBACK)
    base = (f"{subject[0].upper()}{subject[1:]}. {medium[0].upper()}{medium[1:]}; {light}; {lens}. {room} Colours: "
            f"{_palette_words(brief)}. Mood: {brief.visual.artwork.mood}. Every picture of this series shares the same "
            f"medium, light and colours.")
    idea = _idea(unit, language)
    for told in ([f" It should suggest, without any words: {idea}."] if idea else []) + [""]:
        prompt = f"{base}{told} {AVOID}"
        if not art.screen_prompt(prompt):
            return prompt[:4000]
    raise ValueError("the picture prompt fails the imagery rules")  # the fixed words are tested: cannot happen


def _scene_prompt(brief: StructuredCreativeBrief, unit: ContentUnit, scene: str | None, aspect: str) -> str:
    """The order for one scene of a video: a photograph over the whole frame, with calm room for the words, that also
    bears a closer framing. The script's own idea comes first; without one the concept's subject gets a real place."""
    n = unit.index
    if is_directed(brief, unit):
        where, free = ("the right third", "the left half") if aspect == "16:9" else ("the upper half", "the lower half")
        return _directed_prompt(brief, unit, aspect, f"What matters stands in {where} of the frame, complete and not cut off, with a "
                                f"little space around it; {free} must stay calm, evenly toned and empty, because words will be placed "
                                f"there.{_FINE_DETAIL}", wide=False)
    if unit.picture_idea:
        subject = unit.picture_idea.rstrip(" .")
    else:
        subject = SUBJECTS.get(scene or "", FALLBACK)
        if scene not in _OUTSIDE:
            subject += f", {PLACES[n % len(PLACES)]}"
    view, lens = VIEWS[n % len(VIEWS)]
    if unit.picture_idea:  # any place or thing, not only one on a table: never straight from above
        near = [v for v in VIEWS if v is not VIEWS[2]]
        view, lens = near[n % len(near)]
        if _OWN_VIEW.search(unit.picture_idea):
            view = "from the distance and side described"
    where, free = ("the right third", "the left half") if aspect == "16:9" else ("the upper half", "the lower half")
    ends = "" if aspect == "16:9" else " and ends above the middle"
    p = brief.visual.palette
    base = (f"{subject[0].upper()}{subject[1:]}. Realistic editorial photography for a financial magazine: real materials, "
            f"natural imperfections, nothing staged or glossy; {view}; {lens}. Natural side light with soft shadows and gentle "
            f"contrast. The subject stands in {where} of the frame{ends}, complete and not cut off, with a little space "
            f"around it; {free} must stay calm, evenly toned and empty, because words will be placed there. Fine natural detail, "
            f"because the picture is also shown closer. Colours: natural, with quiet touches of {colour_name(p.primary)} "
            f"and one small accent of {colour_name(p.accent)}. Every picture of this series shares the same medium, light "
            "and grading, and each one shows another place and another distance.")
    idea = "" if unit.picture_idea else _idea(unit, brief.audience.language)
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


MOVES = ("a slow push towards the subject", "a slow sideways glide past the subject", "a still camera while the light and small "
         "things in the scene move")
CLIP_S = 6  # seconds of one ordered clip: longer than any single shot of it


def clip_prompt(brief: StructuredCreativeBrief, unit: ContentUnit, scene: str | None, aspect: str) -> str:
    """The same scene as its picture order, with what moves in it."""
    base = _scene_prompt(brief, unit, scene, aspect)
    film = (f" As a film clip of {CLIP_S} seconds: {MOVES[unit.index % len(MOVES)]}, natural speed, one take without a cut, "
            "no text and no sound.")
    if not is_directed(brief, unit):
        return (base + film)[:4000]
    out = base.replace(" Realistic editorial photography", f"{film} Realistic editorial photography", 1)
    for less in (_FINE_DETAIL, _BELIEVABLE):  # an order for a clip is shorter than one for a picture; its limits stay in it
        if len(out) > CLIP_MOST:
            out = out.replace(less, "")
    return out[:4000]


def plan_assets(brief: StructuredCreativeBrief, *, max_images: int, max_clips: int = 0) -> tuple[AssetNeed, ...]:
    """The pictures (at most ``max_images``), narrations and presenter clips of a piece, in the order of its units.
    The same brief always gives the same needs. With one picture for several units it is ordered for the whole piece.
    ``max_clips``: that many scenes may have a moving clip as well (the opening of a piece without a presenter first); a
    piece is complete without them. A directed scene that its presenter carries orders no picture; the diagrams of a piece
    share one calm view of its place, ordered last."""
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
        arr = PH.static_arrangement(u, kind=brief.format_kind, thumb=thumb)
        _x, _y, w, h = PH.picture_box(arr, aspect, video=video) if not video else (0.0, 0.0, 1.0, 1.0)
        purpose = ("thumbnail" if thumb else "b_roll" if u.presenter and video else "infographic"
                   if u.layout_family == "data_hero" else "hero" if u.index == 0 else "scene")
        return AssetNeed(need_id=need_id, role="artwork", unit_id=unit_id, purpose=purpose,  # type: ignore[arg-type]
                         text=picture_prompt(brief, u, scene, aspect, thumb=thumb, video=video),
                         width=max(256, min(4096, round(frame[0] * w))), height=max(256, min(4096, round(frame[1] * h))),
                         required=carried(u) != "diagram" and (u.index == 0 or (_picture_led(u) and not u.presenter)))
    wanted = [u for u in brief.units if not (video and u.presenter) or _seconds(brief, u) >= CUTAWAY_FROM_S]
    # moving graphics or plain brand colours were asked for: a diagram has no photograph behind it
    wanted = [u for u in wanted if not (carried(u) == "diagram" and u.backdrop in ("motion_graphics", "brand_colour"))]
    if video:  # what the presenter or a diagram carries has no picture of an object
        plates = [u for u in wanted if carried(u) == "diagram"][:1]
        wanted = [u for u in wanted if not carried(u) or u in plates]
    # a talking scene can do without its picture; the opening one and the scenes that are a picture cannot
    order = sorted(wanted, key=lambda u: (carried(u) == "diagram", bool(video and u.presenter), u.index != 0, not _picture_led(u),
                                          u.index))
    chosen = {u.unit_id for u in order[:max(0, max_images)]}
    out: list[AssetNeed] = []
    if max_images == 1 and len(brief.units) > 1 and (order or not any(carried(u) for u in brief.units)):
        lead = order[0] if order else brief.units[0]
        out.append(picture(lead, "art:cover", None).model_copy(update={"purpose": "hero", "required": True}))
        chosen = set()
    spoken = video and brief.format_key in VOICED_FORMATS
    moving = {u.unit_id for u in [x for x in order if carried(x) != "diagram"][:max(0, max_clips)]} if video else set()
    for u in brief.units:
        if u.unit_id in chosen:
            out.append(picture(u, f"art:{u.unit_id}", u.unit_id))
        if u.unit_id in moving:
            scene = scenes[u.index] if u.index < len(scenes) else None
            out.append(AssetNeed(need_id=f"roll:{u.unit_id}", role="b_roll", unit_id=u.unit_id, purpose="b_roll",
                                 text=clip_prompt(brief, u, scene, aspect), width=frame[0], height=frame[1],
                                 max_seconds=CLIP_S, required=False))
        if spoken:
            top = min(600, max(4, math.ceil(_seconds(brief, u) * (1.25 if u.presenter else 1.6))))
            text = timed_text(u, True)
            out.append(AssetNeed(need_id=f"pres:{u.unit_id}", role="presenter", unit_id=u.unit_id, purpose="presenter",
                                 text=text, language=language, width=frame[0], height=frame[1],  # type: ignore[arg-type]
                                 max_seconds=top) if u.presenter else
                       AssetNeed(need_id=f"say:{u.unit_id}", role="narration", unit_id=u.unit_id, purpose="voice_over",
                                 text=text, language=language, max_seconds=top))  # type: ignore[arg-type]
    return tuple(out)


assert set(ill.SCENES) <= set(SUBJECTS), "every concept picture needs a subject for its prompt"

__all__ = ["AVOID", "AVOID_DIRECTED", "SUBJECTS", "UNREADABLE", "VIEWS", "carried", "clip_prompt", "colour_name", "is_directed", "is_real",
           "look_of", "picture_prompt", "plan_assets", "scene_of"]
