"""Mission 44 (operator OP-16, beyond RC4): a directed real script, from the script to the finished file, without a
database and without a provider. The media are plain local fixtures (``m44_media``), never real AI output."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import production_script as PS
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative.asset_plan import plan_assets
from brain_nexus.media.render import engine
from brain_nexus.sandbox.creative_lab_router import CreativeLabItem
from brain_nexus.tests import m44_media as M
from brain_nexus.tests import m44_real as MR
from brain_nexus.tests.test_m41_lc_produce import BR, T, _ctx
from brain_nexus.tests.test_m44_media_quality import SUBJECTS, _put, _report

needs_render = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                  reason="Node.js with Playwright/Chromium and FFmpeg are needed")
POINTS = ("A stop-loss closes a forex position at a level that was set before the trade.",
          "The distance to the stop and the size of the trade belong together.",
          "Moving the stop away raises the risk beyond what was accepted before.")


def directed(fmt: str, *, topic: str = "Placing a stop-loss for forex beginners", platform: str = "youtube", face: bool = False):
    ends = {"treatment": "presenter" if face else "place", "diagram": ""}
    script = {"title": "One idea before you begin", "hook": "What would a careful person look at first?",
              "key_message": "One calm habit helps a beginner more than speed does.",
              "points": [{"heading": h, "text": t} for h, t in zip(("Begin with the idea", "Keep it in writing", "Think it through"), POINTS, strict=True)],
              "closing": "Read it again tomorrow, slowly and without any hurry.", "pictures": [*MR.SCENES[:4], MR.SCENES[-1]], "place": MR.PLACE,
              "scenes": [ends, *({"treatment": "diagram" if k % 2 or face else "place", "diagram": "the price reaches the stop level" if k % 2 or face else ""} for k in range(3)), ends]}
    item = CreativeLabItem(topic=topic, format_key=fmt, platform=platform, copy_override=PS.copy_of(script, "4803bf42"))
    return B.build_batch(tenant_id=T, brand_id=BR, seed="s", requests=[B.BriefRequest.model_validate(item.model_dump(exclude_none=True))]).briefs[0]


def made(tmp, b, *, size=(960, 540), scale=2, aspects=None):
    ctx, given = _ctx(tmp), []
    for i, n in enumerate(x for x in plan_assets(b, max_images=99) if x.role == "artwork"):
        given.append(_put(ctx, "artwork", M.photo(i + 1, (1536, 1024) if b.format_kind == "thumbnail" else (1024, 1536), subject=SUBJECTS[i % 4]), n.unit_id))
    for i, u in enumerate(b.units if b.format_kind == "video" else ()):
        wav, words = M.speech(B.timed_text(u, True), seed=i + 1)
        given.append(_put(ctx, "presenter", M.head(wav, tmp / "fx", name=u.unit_id, size=size), u.unit_id) if u.presenter
                     else _put(ctx, "narration", wav, u.unit_id, words=tuple(words)))
    return P.produce_brief(ctx, b, provider_inputs=given, scale=scale, aspects=aspects, brand_name="Northlight FX School 24")  # a figure in a name is no claim


def faults(b, res):
    return {d.check_id.split(":")[0]: d.detail for d in _report(b, res).blocking_defects} | {
        c.check_id.split(":")[0]: c.detail for c in _report(b, res).checks if not c.passed and c.severity in ("blocker", "major")}


def wider(monkeypatch, share: float) -> None:
    """Every letter a little wider, as another computer's text engine sets it (Linux against Windows)."""
    from brain_nexus.media.creative.fonts import FontSet

    css = FontSet.css
    monkeypatch.setattr(FontSet, "css", lambda self, **kw: css(self, **kw).replace("font-display:block;", f"font-display:block;size-adjust:{100 + share}%;"))


@needs_render
@pytest.mark.parametrize("size,more", [((960, 540), 0), ((540, 960), 0), ((960, 540), 3), ((540, 960), 3)],
                         ids=["filmed_wide", "filmed_tall", "filmed_wide_wider_text", "filmed_tall_wider_text"])
def test_a_presenter_piece_is_made_from_either_kind_of_clip(tmp_path, monkeypatch, size, more):
    if more:
        wider(monkeypatch, more)
    b = directed("presenter_short", face=True)
    res = made(tmp_path, b, size=size)
    assert sum(u.presenter for u in b.units) == 3
    bad = {k: v for k, v in faults(b, res).items() if k != "P-PRESENTER" and not k.startswith(("T-SCALE", "R-", "V-PLACEHOLDER"))}
    assert not bad, bad


def test_a_diagram_that_cannot_be_drawn_says_why(tmp_path, monkeypatch):
    from brain_nexus.media.creative import diagrams as DIA

    def small(*_a, **_k):
        raise DIA.DiagramError("no room")
    monkeypatch.setattr(P, "_load_media", small)
    with pytest.raises(P.CreativeProductionError) as e:
        P.produce_brief(_ctx(tmp_path), directed("educational_graphic", platform="whatsapp"))
    assert e.value.code == "DIAGRAM_NOT_DRAWN" and "no room" in e.value.message


@needs_render
@pytest.mark.parametrize("fmt,platform,aspect", [("educational_graphic", "whatsapp", "1:1"), ("educational_graphic", "whatsapp", "4:5"),
                                                 ("youtube_thumbnail", "youtube", "16:9")])
def test_a_still_with_a_paid_picture_has_no_fault_of_its_own(tmp_path, fmt, platform, aspect):
    b = directed(fmt, platform=platform, topic="Position sizing for forex beginners" if fmt == "youtube_thumbnail" else "Risk per trade for forex beginners")
    bad = {k: v for k, v in faults(b, made(tmp_path, b, scale=1, aspects=(aspect,))).items() if not k.startswith(("R-", "V-PLACEHOLDER"))}  # the media here are fixtures, and are called that
    assert not bad, bad
