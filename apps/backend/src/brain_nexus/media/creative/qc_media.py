"""Quality checks of the finished media (Mission 44, operator OP-11/OP-16, beyond RC4; sandbox, pre-T00).

These checks look at what a viewer would call broken: words that cannot be read on their picture, an empty picture, the
same picture twice or for too long, a stand-in or timing tones instead of the ordered picture or voice, a scene nobody speaks,
captions that run away from the voice, a spoken figure without evidence, the wrong language. Each one is a blocking
defect: ``qc.decide`` never averages it away, and the shown score stays below ``qc.BLOCKED_SCORE``.

``Reviewer`` is the place for an external visual review (a person's tool or an AI model behind the provider gateway).
Its findings can only add defects: it has no way to clear a failing check or to raise a score.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import stamp
from brain_nexus.media.creative import watch as W
from brain_nexus.media.creative.brief import VOICED_FORMATS, StructuredCreativeBrief, numbers_outside, timed_text
from brain_nexus.media.creative.html import NOTICE_MIN_PX

LARGE_PX = 48.0  # at the 1080 reference: display type is readable at a lower contrast
CONTRAST_LARGE, CONTRAST_SMALL, CONTRAST_AIM = 3.0, 4.0, 4.5  # below the first two: blocking; below the aim: advice
BLANK_DETAIL = 0.035  # spread of a picture's lightness: an empty or single-colour field stays below it
FLAT_DRAWING = 0.5  # share of flat colour in an ordered photograph from which on it looks drawn (a hint: ``flat_share``)
FLAT_CLIP = 0.7  # the same for a presenter clip: video compression smooths a filmed wall as well
SAME_PICTURE_BITS = 3  # of 64: two "different" pictures this close are the same one
SUBJECT_CUT, SUBJECT_TIGHT = 0.5, 0.75  # share of the picture's subject that is visible
MAX_DRIFT_MS = 250  # a caption further from its first spoken word is out of sync
REUSED_UNITS = 4
PHONE_W = 360  # a vertical video on a phone; a wide one shows its short side about as large
PHONE_COVER_PX = 7.4  # smallest word of a wide cover that fills the phone's width
PHONE_FINE_PX, PHONE_TEXT_PX = 8.9, 9.9  # smallest fine print and smallest other word there
NOTICE_CONTRAST = 4.5  # of a required notice, whatever its size
AI_VOICE_PX = PHONE_FINE_PX * 1080 / PHONE_W  # smallest size of the AI voice or presenter line at the 1080 reference
FACE_WORDS_MS, FACE_WORDS_CHARS = 4000, 130  # words on a presenter who fills the frame: for how long, how many
GHOST_MS = 120  # a longer dissolve between presenter and picture shows a ghost of the face
FROZEN_MS = 400  # a clip that is too short for its shot may hold its last frame for so long
BLOCK_WORDS = ("Planned loss", "Trade size", "तय नुकसान", "ट्रेड साइज़")  # what may stand on the block of a cover (``stills``)
EYES_SHUT_MS = 80  # a blink of two pictures is not noticed
CLOSING_LEAST_MS = 2200
ONE_LIGHT = 0.3  # of the whole range from black to white: drawn pages of one piece lie closer together
STANDS_MS, STANDS_LONG_MS = 1700, 3500  # the main content of an explaining scene moves again within this time
ON_SUBJECT = 0.1  # share of the picture's subject that one text may cover
THIN_PAGE = 0.34  # share of the picture's height the words beside it take at least
_FINE = frozenset({"disclaimer", "source", "badge", "counter"})
_ENGLISH_IDS = frozenset({"disclaimer", "source", "lower_third", "brand"})  # fixed compliance wording, English in every piece
_ART = frozenset({"static", "carousel", "thumbnail"})

Add = Callable[..., None]


# ---- external review --------------------------------------------------------------------------------------------
class ReviewFinding(BaseModel):
    """One defect an external review saw. There is no way to say "fine"."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    target: str = Field(default="", max_length=60)  # page or scene id; empty: the whole piece
    severity: Literal["blocker", "major", "minor"]
    component: Literal["typography", "chart", "artwork", "layout", "subtitle", "audio", "presenter", "narration", "copy"]
    detail: str = Field(min_length=3, max_length=300)


class Reviewer(Protocol):
    """An external visual review. ``production`` names the stored pictures and clips by sha256: the reviewer reads them
    itself, inside the same tenant and brand scope, and reports what it saw."""
    name: str
    synthetic: bool  # True: a mock; its findings are recorded as synthetic

    def review(self, brief: StructuredCreativeBrief, production: dict[str, Any]) -> Iterable[ReviewFinding]: ...


class CreativeQcReview(BaseModel):
    """That an external review took place, for the report."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    reviewer: str
    status: Literal["done", "failed"]
    synthetic: bool
    findings: int = 0
    note: str = ("External review: it can add defects, never clear one. Independent human review stays required.")


def external(reviewer: Reviewer | None, brief: StructuredCreativeBrief, production: dict[str, Any]
             ) -> tuple[list[ReviewFinding], CreativeQcReview | None]:
    if reviewer is None:
        return [], None
    name = str(getattr(reviewer, "name", "") or type(reviewer).__name__)[:80]
    fake = bool(getattr(reviewer, "synthetic", True))
    try:
        got = [f if isinstance(f, ReviewFinding) else ReviewFinding.model_validate(f)
               for f in reviewer.review(brief, production)][:40]
    except Exception as e:  # noqa: BLE001 - a review that did not happen is recorded; the deterministic verdict stands
        return [], CreativeQcReview(reviewer=name, status="failed", synthetic=fake, note=f"not reviewed: {type(e).__name__}")
    return got, CreativeQcReview(reviewer=name, status="done", synthetic=fake, findings=len(got))


# ---- what the piece consists of -----------------------------------------------------------------------------------
def _sources(production: dict[str, Any]) -> list[dict[str, Any]]:
    audio = (production.get("video") or {}).get("audio") or {}
    return list((audio.get("provider_voice") or {}).get("sources") or [])


def is_fixture_piece(production: dict[str, Any]) -> bool:
    """Made from marked test fixtures: no AI media, so nothing to disclose as AI (it carries its own mark instead)."""
    return any(stamp.is_fixture(i.get("provider_id")) for i in production.get("provider_inputs") or [])


def stand_ins(brief: StructuredCreativeBrief, production: dict[str, Any]) -> list[str]:
    """What the piece contains instead of real pictures, speech and presenters, by its recorded origin."""
    out = []
    if is_fixture_piece(production):
        out.append("test fixtures (drawn stand-ins, not AI output)")
    art = production.get("artwork") or {}
    video = production.get("video") or {}
    if (brief.format_kind in _ART or video) and not art.get("used_in_render") and not art.get("designed"):
        out.append("own drawn stand-in artwork")
    if (video.get("audio") or {}).get("voice") and not _sources(production):
        out.append("timing tones instead of speech")
    pres = video.get("presenter") or {}
    if pres and (pres.get("synthetic") is not False or pres.get("provider_id") == "mock"):
        out.append("mock presenter")
    return out


def _shows_ai_media(production: dict[str, Any]) -> bool:
    """Whether any generated picture, voice or presenter is in the piece: one the director left out is not in it."""
    out = {str(x.get("asset_sha256")) for x in production.get("pictures_left_out") or [] if isinstance(x, dict)}
    return any(str(i.get("asset_sha256")) not in out for i in production.get("provider_inputs") or [])


def _tokens(text: str) -> list[str]:
    return re.sub(r"[^\w₹%.,ऀ-ॿ]+", " ", text).split()


def parse_srt(srt: str) -> list[tuple[int, int, str]]:
    out = []
    for block in re.split(r"\n\s*\n", srt.replace("\r", "").strip()):
        m = re.search(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)\s*\n(.+)", block, re.S)
        if m:
            v = [int(x) for x in m.groups()[:8]]
            out.append((((v[0] * 60 + v[1]) * 60 + v[2]) * 1000 + v[3], ((v[4] * 60 + v[5]) * 60 + v[6]) * 1000 + v[7],
                        " ".join(m.group(9).split())))
    return out


def caption_drift(srt: str, sources: list[dict[str, Any]]) -> tuple[int | None, str]:
    """(largest distance between a caption and its first spoken word in ms, what is wrong with the wording). The words
    are the measured ones of the stored speech."""
    words = [(t, int(w[1])) for s in sources for w in s.get("words") or [] for t in _tokens(str(w[0]))]
    cues = parse_srt(srt)
    if not words or not cues:
        return None, "no captions" if words else "the speech has no measured word times"
    i, worst = 0, 0
    for start, _end, text in cues:
        toks = _tokens(text)
        if [t for t, _ in words[i:i + len(toks)]] != toks:
            return worst, f"captions differ from the spoken words at {start} ms"
        if toks:
            worst = max(worst, abs(start - words[i][1]))
        i += len(toks)
    return worst, "" if i == len(words) else f"{len(words) - i} spoken word(s) have no caption"


# ---- checks -------------------------------------------------------------------------------------------------------
def _scene_checks(add: Add, tid: str, m: dict[str, Any], scene: dict[str, Any], real_art: bool, side: float) -> None:
    """What a viewer sees on a phone: words large enough, a filled frame, a clear face, clean cuts."""
    _phone_size(add, tid, m, side)
    if "fills_frame" in m:
        add(f"V-DEAD-BLOCK:{tid}", "visual_design", bool(m["fills_frame"]), "major" if real_art else "minor", "layout",
            "the picture or the presenter runs to the lower edge" if m["fills_frame"] else
            "an empty block below the content of a vertical frame", target=tid)
    ms = scene.get("words_on_presenter_ms")
    if ms is not None:
        ids = {"headline", "fact", "body", "figure_label"} if scene.get("cutaway_ms") is None else {"headline"}
        n = sum(len(str(t.get("text") or "")) for t in m.get("texts") or [] if t["id"] in ids or (
            scene.get("cutaway_ms") is None and str(t["id"]).startswith(("item_", "side"))))
        ok = ms <= FACE_WORDS_MS and n <= FACE_WORDS_CHARS
        add(f"V-FACE:{tid}", "visual_design", ok, "major", "layout",
            f"the headline leaves the presenter after {ms / 1000:.1f} s" if ok else
            f"{n} characters stand on the presenter for {ms / 1000:.1f} s", target=tid)
    if scene.get("cut_fade_ms") is not None:
        add(f"V-GHOST:{tid}", "visual_design", scene["cut_fade_ms"] <= GHOST_MS, "major", "render",
            f"clean cut between presenter and picture ({scene['cut_fade_ms']} ms)" if scene["cut_fade_ms"] <= GHOST_MS
            else f"a ghost of the face over the picture for {scene['cut_fade_ms']} ms", target=tid)


def _phone_size(add: Add, tid: str, m: dict[str, Any], side: float, *, cover: bool = False) -> None:
    small = []
    for t in m.get("texts") or []:
        px = float(t.get("font_px") or 0) * PHONE_W / side
        if str(t.get("text") or "").strip() and px < (
                PHONE_COVER_PX if cover else PHONE_FINE_PX if t["id"] in _FINE else PHONE_TEXT_PX):
            small.append((t["id"], round(px, 1)))
    add(f"V-PHONE-SIZE:{tid}", "readability_storytelling", not small, "major", "typography",
        f"every word readable on a phone ({PHONE_W} px wide)" if not small else
        f"too small on a phone ({PHONE_W} px wide): {small[:5]}", target=tid)


def surface_checks(add: Add, brief: StructuredCreativeBrief, production: dict[str, Any], tid: str,
                   m: dict[str, Any], scene: dict[str, Any] | None = None) -> None:
    """One page or scene: contrast, how the picture is cut, language, disclosure of AI media."""
    real_art = bool((production.get("artwork") or {}).get("used_in_render"))
    side = min(m.get("frame") or [1080, 1080])
    if m.get("contrast"):
        low, soft = [], []
        for c in m["contrast"]:
            px, ratio = float(c.get("font_px") or 0) * 1080 / side, float(c["ratio"])
            need = CONTRAST_LARGE if px >= LARGE_PX else CONTRAST_SMALL
            if ratio < need:
                low.append((c["id"], round(ratio, 2)))
            elif px < LARGE_PX and ratio < CONTRAST_AIM:
                soft.append((c["id"], round(ratio, 2)))
        add(f"V-CONTRAST:{tid}", "visual_design", not low and not soft, "major" if low or not soft else "minor",
            "artwork" if real_art else "typography", f"unreadable on its background: {low[:5]}" if low else
            f"weak contrast: {soft[:5]}" if soft else "every text readable where it stands (measured in the picture)",
            target=tid, repairable=real_art and bool(low))
    notice = [t for t in m.get("texts") or [] if t["id"] == "disclaimer" and str(t.get("text") or "").strip()]
    if notice and production.get("provider_inputs"):  # a required notice counts only when it can be read
        width = (m.get("frame") or [1080, 1080])[0]
        size = min(float(t.get("font_px") or 0) * 1080 / width for t in notice)
        ratio = min((float(c["ratio"]) for c in m.get("contrast") or [] if c["id"] == "disclaimer"), default=None)
        ok = size >= NOTICE_MIN_PX - 0.05 and (ratio is None or ratio >= NOTICE_CONTRAST)
        add(f"C-NOTICE:{tid}", "compliance", ok, "blocker", "compliance",
            f"required notice {size:.0f} px in a 1080 px wide frame (at least {NOTICE_MIN_PX:.0f})"
            + (f", contrast {ratio:.1f}:1 (at least {NOTICE_CONTRAST})" if ratio is not None else ", contrast not measured"), target=tid)
    seen = [p["subject_seen"] for p in m.get("photo") or [] if p.get("el") == "artwork" and "subject_seen" in p]
    if seen:
        s = min(seen)
        add(f"V-SUBJECT:{tid}", "visual_design", s >= SUBJECT_TIGHT, "major" if s < SUBJECT_CUT else "minor", "artwork",
            f"{s:.0%} of the picture's subject is visible", target=tid, repairable=s < SUBJECT_CUT)
    over = [(o["id"], f"{o['share']:.0%}") for o in m.get("on_subject") or [] if o["share"] > ON_SUBJECT]
    if m.get("photo"):
        add(f"V-ON-SUBJECT:{tid}", "visual_design", not over, "major", "layout", "no words over the picture's subject"
            if not over else f"words over the picture's subject: {over[:4]}", target=tid, repairable=True)
    if m.get("beside_picture") is not None:
        add(f"V-THIN:{tid}", "visual_design", m["beside_picture"] >= THIN_PAGE, "major", "layout",
            f"words take {m['beside_picture']:.0%} of the height beside the picture (at least {THIN_PAGE:.0%})", target=tid)
    if m.get("struck") is not None:
        add(f"S-STRIKE:{tid}", "readability_storytelling", not m["struck"], "major", "typography",
            "no words struck through" if not m["struck"] else f"struck through, hard to read: {m['struck'][:4]}", target=tid)
    texts = {t["id"]: t for t in m.get("texts") or []}
    asks = str(texts.get("headline", {}).get("text") or "").strip()
    drawn = [c for c in m.get("charts") or [] if c.get("h")]
    if asks.endswith(("?", "？")) and drawn and not production.get("video") and str((m.get("chart") or {}).get("kind") or "").startswith("diagram:"):
        first = float(texts["headline"]["box"]["y"]) < min(float(c["y"]) + float(c["h"]) * 0.5 for c in drawn)
        add(f"V-QUESTION-FIRST:{tid}", "readability_storytelling", first, "major", "layout",
            "the question is read before its answer" if first else "the picture gives the answer above the question", target=tid)
    on_it = "".join(str(m.get("svg_text") or "").split()).casefold()  # the words of a block stand in rows of their own
    block = next((w for w in BLOCK_WORDS if w.replace(" ", "").casefold() in on_it), "") if tid.startswith("thumbnail_") else ""
    if block and asks:
        from brain_nexus.media.creative import stills as ST

        ok = ST.answers(asks, block, brief.audience.language)
        add(f"V-COVER-ANSWERS:{tid}", "readability_storytelling", ok, "major", "layout", f"the block ({block}) is what the headline asks about"
            if ok else f"the headline asks {asks!r}, the block shows {block!r}", target=tid)
    frame = m.get("frame") or [1, 1]
    if tid.startswith("thumbnail_") and frame[1] > 1.5 * frame[0]:  # the cover of an upright video
        _phone_size(add, tid, m, side)
    elif tid.startswith("thumbnail_") and frame[0] > 1.5 * frame[1]:  # a wide one stands over the phone's full width
        _phone_size(add, tid, m, frame[0], cover=True)
    elif not tid.startswith("thumbnail_") and production.get("video"):
        _scene_checks(add, tid, m, scene or {}, real_art, side)
    want = brief.audience.language
    wrong = [t["id"] for t in m.get("texts") or [] if t["id"] not in _ENGLISH_IDS
             and len(re.findall(r"[^\W\d_]", str(t.get("text") or ""))) >= 4 and not lang.matches(str(t["text"]), want)]
    add(f"L-LANGUAGE:{tid}", "readability_storytelling", not wrong, "blocker", "copy",
        f"every text in the language of the piece ({want})" if not wrong else
        f"not in the language of the piece ({want}): {wrong[:5]}", target=tid)
    if _shows_ai_media(production) and not is_fixture_piece(production):  # the providers' terms: AI voice, presenter and pictures are disclosed
        told = production.get("ai_disclosure") or {}
        t = next((t for t in m.get("texts") or [] if t["id"] == "badge"), {})
        shown, size = str(t.get("text") or "").strip(), float(t.get("font_px") or 0) * 1080 / side
        spoken = bool(told.get("spoken")) and not tid.startswith("thumbnail_")
        ok = shown == told.get("on_screen") and size >= AI_VOICE_PX if spoken else bool(shown)
        add(f"C-AI-LABEL:{tid}", "compliance", ok, "blocker", "compliance",
            f"AI-generated media disclosed on screen: {shown!r}" if ok else
            "the AI voice or presenter is not disclosed on screen in a readable size" if spoken else
            "AI-generated media is not disclosed on screen", target=tid)


def _surf(production: dict[str, Any]) -> Iterable[tuple[str, str, dict[str, Any], Any, dict[str, Any]]]:
    from brain_nexus.media.creative.qc import surfaces

    return surfaces(production)


def _each(add: Add, cid: str, criterion: str, severity: str, component: str, bad: dict[str, str], fine: str) -> None:
    """One failing check per unit, so that a repair knows which one; a single passing check otherwise."""
    if not bad:
        add(cid, criterion, True, severity, component, fine)
    for unit, detail in bad.items():
        add(f"{cid}:{unit}", criterion, False, severity, component, detail, target=unit)


def piece_checks(add: Add, brief: StructuredCreativeBrief, production: dict[str, Any], *, allowed: set[str],
                 percents: set[str]) -> None:
    """The whole piece: its pictures, its voice and its captions."""
    art = production.get("artwork") or {}
    units = list(art.get("units") or [])
    if units:
        own = {u["asset_sha256"]: u for u in units}
        blank = [u["unit_id"] for u in own.values() if float(u.get("detail", 1)) < BLANK_DETAIL]
        _each(add, "V-BLANK", "visual_design", "blocker", "artwork", {u: "empty picture" for u in blank},
              "every picture shows something")
        made = [u for u in units if u.get("source") == "own"]
        same = [(a["unit_id"], b["unit_id"]) for i, a in enumerate(made) for b in made[i + 1:]
                if a["asset_sha256"] == b["asset_sha256"] or (a.get("dhash") and b.get("dhash") and
                bin(int(a["dhash"], 16) ^ int(b["dhash"], 16)).count("1") <= SAME_PICTURE_BITS)]
        same = [x for x in same if not set(x) & set(blank)]  # an empty picture is reported once
        _each(add, "V-DUPLICATE", "originality", "major", "artwork",
              {z: f"the same picture was made for {a} and {z}" for a, z in same}, "every unit's own picture is a different one")
        lent = [u["unit_id"] for u in units if u.get("source") == "borrowed" or int(u.get("view") or 0) > 0]
        if len(units) >= REUSED_UNITS and len(lent) > len(units) / 2:
            add("V-REUSE", "originality", False, "info", "artwork",
                f"{len(own)} picture(s) serve {len(units)} units: more pictures would give more variety")
    left = stand_ins(brief, production)
    if production.get("synthetic") is False:
        add("P-STANDIN", "professional_presentation", not left, "blocker", "artwork" if left and "artwork" in left[0] else
            "narration", "no sandbox placeholder in a piece that claims real media" if not left else
            f"presented as finished but contains {', '.join(left)}")
    if brief.format_kind in _ART or production.get("video"):
        add("V-PLACEHOLDER", "professional_presentation", not left, "blocker", "artwork", "no stand-in in the piece"
            if not left else f"a draft, not a finished piece: it contains {', '.join(left)}")
    drawn = [u["unit_id"] for u in units if float(u.get("flat") or 0) > FLAT_DRAWING]
    drawn += [f"{s['unit_id']} (presenter)" for s in (production.get("video") or {}).get("scenes") or []
              if float(s.get("clip_flat") or 0) > FLAT_CLIP]
    if units or drawn:
        add("V-FLAT-DRAWING", "visual_design", not drawn, "minor", "artwork", "pictures and clips have the texture of photographs"
            if not drawn else f"looks like a flat drawing where a photograph was ordered (please look): {drawn[:6]}")
    seen = (production.get("video") or {}).get("watched") or {}
    if production.get("video"):
        if not seen.get("samples"):
            add("V-REPETITION", "originality", False, "major", "render", "the finished video was not watched: render it "
                "again", repairable=True)
        for part, ok, told_ in W.verdict(seen, long=brief.format_key == "longform_education") if seen.get("samples") else ():
            add(f"V-REPETITION:{part}", "originality", ok, "blocker", "layout", told_)
    vid = production.get("video") or {}
    if vid.get("lip_sync"):
        from brain_nexus.media.creative import avsync

        ok, told_ = avsync.verdict(vid["lip_sync"])
        known = any(x.get("lips_ms") is not None for x in vid["lip_sync"])
        add("T-LIPSYNC", "technical_platform", ok, "blocker" if known else "minor", "render", told_)
    faces = {sc["unit_id"]: s for sc in vid.get("scenes") or [] for s in sc.get("shots") or [] if s.get("eyes_shut_ms") is not None}
    asleep = {k: s["eyes_shut_ms"] for k, s in faces.items() if s["eyes_shut_ms"] > EYES_SHUT_MS and not s.get("eyes_covered")}
    if faces:
        add("P-EYES", "professional_presentation", not asleep, "blocker", "render", "no scene opens on a presenter with shut eyes" if not asleep else
            f"the presenter's clip opens with shut eyes for longer than a title card can cover (ms): {asleep}: order this clip again")
    held = {f"{sc['unit_id']}{s['key']}": s["clip_frozen_ms"] for sc in vid.get("scenes") or [] for s in sc.get("shots") or []
            if (s.get("clip_frozen_ms") or 0) > FROZEN_MS}
    if any(s.get("kind") in ("clip", "motion") for sc in vid.get("scenes") or [] for s in sc.get("shots") or []):
        add("V-FROZEN", "visual_design", not held, "major", "artwork", "every clip moves for as long as it is shown" if not held
            else f"a clip ends before its shot does and stands still (ms): {held}")
    shown = [(f"{sc['unit_id']}{s['key']}", s) for sc in vid.get("scenes") or [] for s in sc.get("shots") or []]
    pages = {k: float(s["luma"]) for k, s in shown if s.get("drawn") and s.get("luma") is not None}
    if len(pages) > 1:  # photographs and filmed scenes bring their own light; what we draw keeps to one
        jump = max(pages.values()) - min(pages.values())
        add("V-MOOD", "visual_design", jump <= ONE_LIGHT, "major", "layout", f"all drawn pages play in one light ({jump:.0%} apart)"
            if jump <= ONE_LIGHT else f"the piece jumps between dark and light pages: {min(pages, key=pages.__getitem__)} is dark, "
            f"{max(pages, key=pages.__getitem__)} is light ({jump:.0%} apart, at most {ONE_LIGHT:.0%})")
    blank = [k for k, s in shown if s["kind"] in ("type", "myth", "item", "list") and s.get("says") is False]
    if shown:
        add("V-EMPTY-PAGE", "visual_design", not blank, "blocker", "layout", "no page stands empty" if not blank else
            f"nothing stands on these pages: {blank}")
    if shown and all(s.get("drawn") for _k, s in shown) and any("object" in s for _k, s in shown):  # a film without any photograph
        bare = [k for k, s in shown if s["kind"] in ("type", "myth", "item", "list") and not s.get("object")]
        add("V-BARE", "visual_design", not bare, "major", "layout", "every page of words stands beside the thing it speaks of" if not bare else
            f"only words on a coloured field, nothing that shows what they speak of: {bare}")
    limit = STANDS_LONG_MS if brief.format_key == "longform_education" else STANDS_MS
    waits = {k: s["stands_ms"] for k, s in shown[:-1] if s.get("stands_ms") is not None}  # the closing card is there to be read
    late = {k: v for k, v in waits.items() if v > limit}
    if waits:
        add("V-STANDS", "visual_design", not late, "major", "render", f"nothing that is explained stands still for more than {limit / 1000:.1f} s"
            f" (longest {max(waits.values()) / 1000:.1f} s)" if not late else f"the main content stands still for longer than {limit / 1000:.1f} s (ms): {late}")
    if shown and shown[-1][1]["kind"] == "type" and brief.format_key != "longform_education" and production.get("provider_inputs"):
        s = shown[-1][1]
        stands = int(s["end_ms"]) - int(s["start_ms"])
        add("S-CLOSING", "readability_storytelling", stands >= CLOSING_LEAST_MS, "minor", "plan",
            f"the closing card stands for {stands / 1000:.1f} s (at least {CLOSING_LEAST_MS / 1000:.1f} s to be read)")
    said = {u.unit_id: timed_text(u, True) for u in brief.units}
    want = brief.audience.language
    if brief.audience.language != "en":
        named = [d.text for d in brief.disclaimers if d.kind == "source"]  # names stay as they are; the label is in the language

        def ours(shown_text: str) -> str:
            for n in named:
                shown_text = shown_text.replace(n, " ") if n.startswith(lang.label(brief.audience.language, "source")) else shown_text  # type: ignore[arg-type]
            return shown_text.strip()

        missing = sorted({str(t["text"]).strip() for _t, _k, m, _v, _r in _surf(production) for t in m.get("texts") or []
                          if t["id"] in ("disclaimer", "source") and str(t.get("text") or "").strip()
                          and not lang.matches(ours(str(t["text"])), brief.audience.language)})
        draft = lang.drafts(brief.audience.language)
        used = sorted({draft[w] for _t, _k, m, _v, _r in _surf(production) for t in m.get("texts") or [] for w in draft
                       if t["id"] in ("disclaimer", "source") and w in str(t.get("text") or "")})
        # a draft is no defect of the design, but it holds the piece (a failing compliance check always does)
        add("C-WORDING", "compliance", not missing and not used, "blocker" if missing else "minor", "compliance",
            "required sentences in their approved wording" if not missing and not used else
            f"{lang.DRAFT_NOTE}: " + " | ".join(used) if not missing else
            "WORDING_MISSING: the owner has to approve a wording in the language of the piece for: " + " | ".join(missing))
    if _shows_ai_media(production) and not is_fixture_piece(production):
        told = str((production.get("ai_disclosure") or {}).get("caption") or "")
        carried = not production.get("video") or production["video"].get("file_comment") == told
        ok = "AI" in told and lang.matches(told.replace("AI", ""), want) and carried
        add("C-AI-CAPTION", "compliance", ok, "blocker", "compliance",
            "the caption and the video file say what is AI-generated" if ok else
            "the caption or the video file does not say that AI-generated media is used")
    if brief.format_key in VOICED_FORMATS:
        wrong = [k for k, t in said.items() if not lang.matches(t, want)]
        add("L-SPOKEN", "readability_storytelling", not wrong, "blocker", "copy", f"spoken words in {want}" if not wrong
            else f"spoken words not in the language of the piece ({want}): {wrong[:5]}")
        loose = {k: n for k, t in said.items() if (n := numbers_outside(t, allowed, percents))}
        add("F-SPOKEN", "financial_accuracy", not loose, "blocker", "copy",
            "every spoken figure comes from the verified calculation" if not loose else
            f"spoken figures without evidence: {list(loose.items())[:4]}")
    video = production.get("video") or {}
    if not video or brief.format_key not in VOICED_FORMATS:
        return
    sources = _sources(production)
    if not sources and not (video.get("audio") or {}).get("voice"):
        add("P-NARRATION", "professional_presentation", False, "blocker", "narration", "the piece has no narration at all")
    if not sources:
        return
    silent = [u for u in said if u not in {s.get("unit_id") for s in sources}]
    _each(add, "P-NARRATION-GAPS", "professional_presentation", "blocker", "narration",
          {u: f"nobody speaks in {u}" for u in silent}, "every scene is spoken")
    if video.get("cues") or video.get("srt"):
        drift, trouble = caption_drift(str(video.get("srt") or ""), sources)
        ok = drift is not None and drift <= MAX_DRIFT_MS and not trouble
        add("T-CAPTION-DRIFT", "technical_platform", ok, "major", "subtitle",
            f"captions within {drift} ms of the spoken words ({video.get('caption_timing')})" if ok else
            trouble or f"captions up to {drift} ms away from the spoken words (limit {MAX_DRIFT_MS} ms)", repairable=True)
    else:
        add("T-CAPTION-DRIFT", "technical_platform", False, "major", "subtitle", "a spoken piece without captions",
            repairable=True)


__all__ = ["CreativeQcReview", "ReviewFinding", "Reviewer", "caption_drift", "external", "parse_srt", "piece_checks",
           "stand_ins", "surface_checks"]
