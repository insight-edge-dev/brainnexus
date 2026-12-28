"""Mission 44: Hindi words on the composer's own scenes are joined correctly, at the size of the layout. No database."""

from __future__ import annotations

import dataclasses
import io

import pytest
from PIL import Image, ImageChops, ImageFont

from brain_nexus.media.composer import brand, motion, shaped

pytestmark = pytest.mark.skipif(not shaped.available(), reason="needs FFmpeg with libass")
SAFE = {"left_px": 30, "right_px": 30, "top_px": 40, "bottom_px": 60}


def scene(heading: str, kind: str = "intro"):
    from brain_nexus.media.composer.storyboard import StoryScene

    return StoryScene(scene_id="s01", index=0, kind=kind, start_ms=0, duration_ms=2000, narration="", narration_start_ms=None,
                      narration_ms=0, narration_measured=False, section_index=None, heading=heading, on_screen="",
                      transition_in="cut", transition_ms=0)


def picture(style, sc):
    return Image.open(io.BytesIO(motion.still(sc, style, (540, 960), SAFE))).convert("RGB")


def test_letters_are_joined_and_have_the_size_of_the_layout():
    text, px = "स्टॉप-लॉस क्या करता है", 100
    mask, m = shaped.line_mask(text, px)
    x0, y0, x1, y1 = mask.getbbox()
    assert abs(x0 - m) < 12 and x1 < mask.width - 4 and y1 < mask.height - 4 and y0 > 0  # nothing is cut off
    font = shaped.HindiFont(px)
    assert abs(font.getlength(text) - (x1 - x0)) < 0.12 * (x1 - x0)  # what the layout measures is what is drawn
    from brain_nexus.media.creative import fonts as fnt

    row = ImageFont.truetype(io.BytesIO(fnt.devanagari()), px, layout_engine=ImageFont.Layout.BASIC)  # Pillow may join them itself
    assert (x1 - x0) < row.getlength(text)  # joined letters are narrower than letters in a row
    drawn = [(b[3] - b[1]) for b in (shaped.line_mask("का", px)[0].getbbox(), shaped.line_mask("का", 2 * px)[0].getbbox())]
    assert 0.6 * px < drawn[0] < px and abs(drawn[1] - 2 * drawn[0]) <= 4


def test_a_hindi_scene_shows_hindi_and_an_english_one_stays_as_it_was():
    en = brand.resolve_style("sandbox")
    hi = dataclasses.replace(en, language="hi")
    empty, full = picture(hi, scene("")), picture(hi, scene("लीवरेज छोटी चाल को कैसे बदलता है"))
    box = ImageChops.difference(empty, full).getbbox()
    assert box and box[0] >= SAFE["left_px"] - 4 and box[2] <= 540 - SAFE["right_px"] + 4  # inside the safe area
    assert hi.record()["font_family"] == "Noto Sans Devanagari" and "language" not in en.record()
    assert type(motion.Canvas(60, 60, en, SAFE).d) is not shaped.Draw


def test_without_the_font_hindi_is_refused_and_never_drawn_wrongly(monkeypatch):
    from brain_nexus.media.creative import fonts

    monkeypatch.setattr(fonts, "devanagari", lambda: None)
    assert shaped.available() is False
    shaped._plain.cache_clear()
    with pytest.raises(shaped.HindiUnavailable):
        shaped.HindiFont(31)
