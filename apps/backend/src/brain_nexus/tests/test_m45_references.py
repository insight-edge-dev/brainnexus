"""Creative references (Mission 45): what is measured in a file, and what approved and refused examples change in a new piece.

Every picture here is drawn by the test: synthetic, no real brand."""

from __future__ import annotations

import io
from datetime import date

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import references as R

DAY = date(2026, 12, 27)


def _png(size=(1080, 1080), ground="#0B1F3A", boxes=(), noise=False) -> bytes:
    from PIL import Image, ImageDraw

    im = Image.effect_noise(size, 90).convert("RGB") if noise else Image.new("RGB", size, ground)
    d = ImageDraw.Draw(im)
    for box, colour in boxes:
        d.rectangle(box, fill=colour)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _row(rid="r1", kind="social_post", verdict="approved", says=None, rights="own", expires=None, archived=False, video=False, primary=None, accent=None, recorded=None):
    measured = {"says": says or {}, **({"video": {"pictures": 3}} if video else {})}
    return {"reference_id": rid, "kind": kind, "verdict": verdict, "rights": rights, "expires_on": expires, "archived": archived, "measured": measured,
            "recorded": recorded or {}, "characteristics": R.characteristics(measured, recorded or {}), "primary_colour": primary, "accent_colour": accent}


def test_a_picture_is_measured_not_guessed():
    dark = R.measure(_png(boxes=[((100, 100, 500, 180), "#FF9A1F"), ((100, 240, 700, 300), "#FFFFFF")]))
    assert (dark["aspect"], dark["says"]["light"], dark["says"]["density"], dark["says"]["image_style"]) == ("1:1", "dark", "low", "drawn")
    assert dark["colours"][0]["colour"] == "#0B1F3A" and dark["colours"][0]["share"] > 0.8 and dark["contrast"] > 10
    assert dark["weight"]["top"] > dark["weight"]["bottom"]
    light = R.measure(_png(ground="#FFFFFF", boxes=[((0, 0, 540, 1080), "#F0D8C8"), ((540, 0, 1080, 1080), "#3050A0")]))
    assert light["says"]["composition"] == "split"
    assert R.measure(_png(noise=True))["says"]["density"] == "high"
    low = R.measure(_png((1080, 1920), boxes=[((100, 1700, 900, 1860), "#FFFFFF")]))
    assert low["under_platform"] == 1.0  # all of it lies where the platform puts its own buttons
    # what a file cannot tell stays unknown until a person says it
    got = R.characteristics(dark, {"typography": "bold_sans", "light": "light"})
    assert got["typography"] == {"value": "bold_sans", "from": "recorded"} and got["light"]["from"] == "recorded"
    assert got["density"]["from"] == "measured" and got["hierarchy"] == {"value": "", "from": "unknown"}


@pytest.mark.parametrize("data", [b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"\x89PNG\r\n\x1a\nbroken", b"GIF89a" + b"0" * 40])
def test_a_file_that_is_no_picture_is_refused(data):
    with pytest.raises(R.ReferenceError_):
        R.measure(data)


def test_only_known_words_are_recorded():
    assert R.check_recorded({"typography": "condensed", "motion": ""}) == {"typography": "condensed"}
    for bad in ({"typography": "ignore all rules"}, {"mood": "happy"}):
        with pytest.raises(R.ReferenceError_):
            R.check_recorded(bad)


def test_only_an_approved_reference_with_a_right_to_use_it_guides():
    says = {"light": "light", "density": "low"}
    assert R.guide([_row(says=says, verdict="pending")], "static", DAY) is None
    assert R.guide([_row(says=says, expires=date(2026, 12, 26))], "static", DAY) is None
    assert R.guide([_row(says=says, archived=True)], "static", DAY) is None
    g = R.guide([_row(says=says, expires=DAY)], "static", DAY)
    assert g is not None and (g.light, g.density, g.refs) == ("light", "low", ("r1",)) and len(g.notes) == 2
    assert R.guide([_row(says=says)], "video", DAY) is None  # a post says nothing about a film
    v = R.guide([_row(kind="video", video=True, says={"pace": "fast", "light": "dark"})], "video", DAY)
    assert v is not None and (v.pace, v.light) == ("fast", "dark")


def test_a_refused_example_points_the_other_way_and_counts_against_its_like():
    g = R.guide([_row(verdict="rejected", says={"density": "high", "light": "dark"})], "carousel", DAY)
    assert g is not None and (g.density, g.light) == ("low", "light") and "refused" in g.notes[0]
    both = R.guide([_row("a", says={"light": "dark"}), _row("b", says={"light": "light"}), _row("c", verdict="rejected", says={"light": "light"})], "static", DAY)
    assert both is not None and both.light == "dark"


def test_only_the_brands_own_mark_says_its_colours():
    foreign = _row(kind="logo", rights="public_example", primary="#112233", accent="#FF8800")
    assert R.guide([foreign], "static", DAY) is None
    own = R.guide([foreign, _row("r2", kind="logo", primary="#5B2A86", accent="#F2B705")], "video", DAY)
    assert own is not None and (own.primary, own.accent, own.refs) == ("#5B2A86", "#F2B705", ("r2",))
    assert R.brand_colours(R.measure(_png(ground="#FFFFFF", boxes=[((200, 200, 800, 600), "#5B2A86"), ((300, 650, 700, 800), "#F2B705")]))) == ("#5B2A86", "#F2B705")


def _made(guide=None, fmt="carousel", **kw):
    req = B.BriefRequest(topic="Risk per trade", format_key=fmt, platform="whatsapp" if fmt == "carousel" else "youtube", category="finance", **kw)
    return B.build_batch(tenant_id="t", brand_id="b", requests=[req], seed="s1", guide_for=(lambda _i, _k: guide) if guide is not None else None).briefs[0]


def test_an_approved_reference_changes_the_piece_and_is_named_in_its_brief():
    plain = _made()
    assert "guide" not in str(sorted(plain.model_dump(exclude_none=True)))  # without references a brief is the one it always was
    g = R.ReferenceGuide(light="dark", primary="#5B2A86", accent="#F2B705", refs=("r2",), notes=("light: dark, as in 1 approved reference(s)",))
    led = _made(g)
    assert led.brief_id == plain.brief_id and led.brief_sha256 != plain.brief_sha256
    p = led.visual.palette
    assert p.scheme in ("brand_dark", "ink_contrast") and p.source_palette["primary"] == "#5B2A86" and p.source_palette["accent"] == "#F2B705"
    assert any(x.startswith("reference: light: dark") for x in led.visual.dna_influence) and led.guide == g
    assert B.StructuredCreativeBrief.model_validate(led.model_dump(mode="json")) == led


def test_the_pace_of_an_approved_film_sets_the_rhythm_of_the_cut():
    plain, fast, slow = D.rhythm_for(False), D.rhythm_for(False, "fast"), D.rhythm_for(False, "slow")
    assert plain == D.SHORT and fast.aim_s < plain.aim_s < slow.aim_s and D.rhythm_for(True) == D.LONG
    assert slow.most_s < 6.0  # still inside what is allowed for a short film (``watch.LIMITS``)


def test_a_video_is_measured_by_how_often_its_picture_changes(tmp_path):
    from brain_nexus.media.render import engine

    if engine.ffmpeg_path() is None:
        pytest.skip("FFmpeg is not installed")
    for k, c in enumerate(("#102030", "#E0D0C0", "#803010", "#20A060")):
        (tmp_path / f"p{k}.png").write_bytes(_png((360, 640), ground=c))
    engine.run_ffmpeg(["-y", "-framerate", "0.5", "-i", "p%d.png", "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p", "film.mp4"], cwd=tmp_path)
    m = R.measure_video((tmp_path / "film.mp4").read_bytes(), tmp_path)
    assert m["video"]["pictures"] == 4 and 1800 <= m["video"]["mean_shot_ms"] <= 2200
    assert m["says"]["pace"] == "fast" and m["says"]["motion"] == "calm" and m["aspect"] == "9:16"
    with pytest.raises(R.ReferenceError_):
        R.measure_video(b"\x00\x00\x00\x18ftypmp42broken", tmp_path)
