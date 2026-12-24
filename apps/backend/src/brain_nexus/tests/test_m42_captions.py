"""Mission 42 (operator OP-11, beyond RC4): burned-in captions have their own strip and never cover the design.

No database and no provider. The unit tests need no renderer; the two rendered checks are skipped when Node.js/Playwright
or FFmpeg are not installed.
"""

from __future__ import annotations

import io
import re

import pytest

from brain_nexus.media.composer import captions as cap
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import qc
from brain_nexus.media.creative import render as R
from brain_nexus.media.render import engine
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.media.subtitles import Cue, ScriptSegment, cues_from_script, joined_to_next

T, BR = "tenant-a", "brand-a1"
SAFE_V = {"left_px": 60, "right_px": 130, "top_px": 200, "bottom_px": 400}
SAFE_W = {"left_px": 96, "right_px": 96, "top_px": 54, "bottom_px": 120}
SPOKEN = ("Before you open a trade, decide how much you can lose. A stop-loss order closes a position at a level you "
          "set, although a fast market can fill it at a worse price. Position size follows from that distance.")


def _cues(text: str = SPOKEN, start: int = 0, ms: int = 14_000, n: int = 3) -> list[Cue]:
    w = text.split()
    size = -(-len(w) // n)
    groups = [w[i:i + size] for i in range(0, len(w), size)]
    edges = [start + round(ms * i / len(groups)) for i in range(len(groups) + 1)]
    return [Cue(index=i + 1, start_ms=edges[i], end_ms=edges[i + 1], lines=(" ".join(g),))
            for i, g in enumerate(groups)]


def _brief(fmt: str, topic: str, platform: str = "youtube", **kw) -> B.StructuredCreativeBrief:
    req = B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)
    return B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed="captions").briefs[0]


@pytest.mark.parametrize(("frame", "safe", "lines"), [((1080, 1920), SAFE_V, 2), ((1920, 1080), SAFE_W, 1)])
def test_the_strip_lies_inside_the_frame_and_below_what_the_layout_may_use(frame, safe, lines):
    b = cap.band(frame, safe)
    assert b.lines == lines and b.x == safe["left_px"] and b.x + b.w == frame[0] - safe["right_px"]
    assert b.y + b.h <= frame[1] - round(frame[1] * 0.05)
    assert frame[1] - (safe["bottom_px"] + b.reserve_px) < b.y  # the layout's last pixel row ends above the strip
    if lines == 2:  # a vertical player always covers the platform margin: the strip lies above it
        assert b.y + b.h == frame[1] - safe["bottom_px"]


@pytest.mark.parametrize(("frame", "safe"), [((1080, 1920), SAFE_V), ((1920, 1080), SAFE_W),
                                             ((270, 480), {k: v // 4 for k, v in SAFE_V.items()})])
def test_parts_keep_every_word_in_order_and_fit_the_strip(frame, safe):
    from PIL import ImageFont

    b, font = cap.band(frame, safe), cap.font_for()
    cues = _cues() + _cues("After a pause, a second passage begins here.", start=16_000, ms=3_000, n=1)
    parts = cap.split(cues, b, font)
    assert " ".join(x for p in parts for x in p.lines).split() == " ".join(x for c in cues for x in c.lines).split()
    f = ImageFont.truetype(io.BytesIO(font.data), b.font_px)
    for p in parts:
        assert 1 <= len(p.lines) <= b.lines and p.end_ms > p.start_ms
        assert max(f.getlength(x) for x in p.lines) <= b.w
    first = [p for p in parts if p.start_ms < 16_000]
    assert first[0].start_ms == 0 and first[-1].end_ms == 14_000  # a passage keeps its window
    assert all(a.end_ms == z.start_ms for a, z in zip(first, first[1:], strict=False))
    assert parts[len(first)].start_ms == 16_000 and parts[-1].end_ms == 19_000  # nothing is shown in the pause


def test_parts_end_at_a_sentence_where_the_strip_allows_it():
    parts = cap.split(_cues("Leverage raises gains and losses. Set a limit first.", ms=6_000, n=1),
                      cap.band((1080, 1920), SAFE_V), cap.font_for())
    assert [p.lines[-1][-1] for p in parts] == ["."] * len(parts)


def test_a_figure_is_never_parted_from_its_unit():
    text = ("₹10,000 a month for 10 years at an assumed 8% a year grows to about ₹18.42 lakh: ₹12 lakh invested and "
            "₹6.42 lakh of growth.")
    srt = [x for c in cues_from_script([ScriptSegment(text=text)]) for x in c.lines]
    burned = [x for p in cap.split(_cues(text, ms=10_000, n=2), cap.band((1080, 1920), SAFE_V), cap.font_for())
              for x in p.lines]
    for lines in (srt, burned):
        assert " ".join(lines) == text and len(lines) > 2
        assert not [(a, b) for a, b in zip(lines, lines[1:], strict=False)
                    if joined_to_next(a.split()[-1], b.split()[0])]
    assert not joined_to_next("In", "10") and not joined_to_next("step", "a") and joined_to_next("8%", "a")


def test_script_text_cannot_inject_ass_override_tags():
    b, font = cap.band((1080, 1920), SAFE_V), cap.font_for()
    doc = cap.ass(cap.split(_cues(r"{\an8\fs200} big \N text", ms=3_000, n=1), b, font), b, (1080, 1920), font)
    text = [ln for ln in doc.splitlines() if ln.startswith("Dialogue: 1,")]
    assert text and all(ln.count("{") == 1 and "\\fs200" not in ln and "\\an8" not in ln for ln in text)
    assert "PlayResX: 1080\nPlayResY: 1920" in doc


def _boxes(html: str) -> dict[str, tuple[float, float]]:
    """Top and bottom of every positioned box, by name."""
    return {k: (float(t), float(t) + float(h)) for k, t, h in re.findall(
        r'data-(?:fit-box|el)="([a-z_0-9]+)" style="left:[-\d.]+px;top:([-\d.]+)px;width:[-\d.]+px;height:([-\d.]+)px',
        html)}


def test_four_steps_in_a_wide_frame_are_a_grid_that_stays_above_the_strip():
    br = _brief("longform_education", "SIP compounding basics")
    unit = br.units[1].model_copy(update={
        "layout_family": "framework_grid", "composition": "steps_vertical", "cells": [],
        "points": [f"Step {i}: a short instruction" for i in range(1, 5)]})
    safe = P._safe(br, "16:9", (1920, 1080), thumbnail=False)
    b = cap.band((1920, 1080), safe)
    spec, _c, _w = P.page_spec(br, unit, "16:9", (1920, 1080), video=True, reserve_bottom_px=b.reserve_px)
    boxes = _boxes(H.page_html(spec))
    cells = [boxes[f"cell_{i}"] for i in range(1, 5)]
    assert cells[0] == cells[1] and cells[2] == cells[3] and cells[0][1] < cells[2][0]  # two rows of two
    assert max(z for k, (_a, z) in boxes.items() if k != "artwork") <= b.y


needs_video = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                 reason="Node.js with Playwright/Chromium or the dev-only FFmpeg is not installed")


def _frame(work, name: str, data: bytes, at_ms: int):
    from PIL import Image

    (work / f"{name}.mp4").write_bytes(data)
    engine.run_ffmpeg(["-y", "-ss", f"{at_ms / 1000:.3f}", "-i", f"{name}.mp4", "-frames:v", "1", f"{name}.png"],
                      cwd=work)
    return Image.open(work / f"{name}.png").convert("L")


@needs_video
def test_burned_captions_change_only_their_strip_and_qc_catches_a_covered_design(tmp_path):
    from PIL import ImageChops, ImageStat

    br = _brief("faceless_short", "Fund costs and expense ratio", units=3)
    ctx = RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=BR,
                        as_of="2026-12-24T00:00:00.000Z", workdir=tmp_path / "work")
    res = P.produce_brief(ctx, br, scale=4, artwork_results={
        "task_id": "bf-test-art", "decision": "ALLOW", "reason": "mock", "asset": None, "synthetic": True,
        "used_in_render": False, "stand_in": "procedural_svg", "provider_id": "mock"})
    v = res["video"]
    b = v["caption_band"]
    assert v["burned_in_captions"] is True and b["reserve_px"] > 0

    at = (v["windows"][0][0] + v["windows"][0][1]) // 2
    final, joined = (_frame(tmp_path, n, ctx.store.get(T, BR, v[k]), at)
                     for n, k in (("final", "primary_sha256"), ("joined", "joined_sha256")))
    diff = ImageChops.difference(final, joined)
    w, h = diff.size
    strip = ImageStat.Stat(diff.crop((b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]))).mean[0]
    above = ImageStat.Stat(diff.crop((0, 0, w, b["y"] - 2))).mean[0]
    below = ImageStat.Stat(diff.crop((0, b["y"] + b["h"] + 2, w, h))).mean[0]
    assert strip > 20 and above < 4 and below < 4, (strip, above, below)

    def cover(production):
        rep = qc.evaluate(br, production, tenant_id=T, brand_id=BR)
        return next(c for c in rep.checks if c.check_id == "S-CAPTION-COVER")

    assert cover(res).passed, cover(res).detail
    raised = cover({**res, "video": {**v, "caption_band": {**b, "y": h // 4}}})
    assert not raised.passed and raised.repairable and raised.component == "layout"
    assert not cover({**res, "video": {**v, "caption_band": None}}).passed  # captions without a reserved strip
