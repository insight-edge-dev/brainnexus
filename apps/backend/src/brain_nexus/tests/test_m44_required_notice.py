"""Mission 44 (operator OP-11, beyond RC4): the required notice can be read on a phone, whatever the photograph behind it
shows. The pictures are made here as test fixtures; no provider is called."""

from __future__ import annotations

import io
import random

import pytest
from PIL import Image, ImageDraw

from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import qc_media as qm
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative.asset_plan import plan_assets
from brain_nexus.tests.m44_copy import HINDI
from brain_nexus.tests.test_m41_lc_produce import _ctx
from brain_nexus.tests.test_m43_creative_types import _copy
from brain_nexus.tests.test_m44_media_quality import _brief, _put

needs_renderer = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
ANNOUNCEMENT = {"category": "education", "copy_override": _copy(
    headline="Your first class is on us", highlight="on us",
    key_message="Join a live online class and see how our teachers work before you decide.")}
PIECES = {
    "announcement": ("brand_promo", "Free first class", "whatsapp", ANNOUNCEMENT),
    "graphic": ("social_static", "Inflation and your savings", "youtube", {}),
    "carousel": ("carousel", "Diversification basics", "whatsapp", {"units": 5}),
    "hindi": ("carousel", "SIP की समझ", "whatsapp", {"units": 5, "language": "hi", "copy_override": HINDI}),
    "cover": ("youtube_thumbnail", "Inflation and your savings", "youtube", {}),
    "short": ("faceless_short", "Inflation and your savings", "youtube", {"units": 3}),
    "short_hindi": ("faceless_short", "SIP की समझ", "youtube", {"language": "hi", "copy_override": HINDI})}


def _picture(kind: str, seed: int, size: tuple[int, int]) -> bytes:
    """A bright one: a dark object before white. A busy one: many small light and dark things all over the frame."""
    w, h = size
    r = random.Random(f"{kind}{seed}")
    im = Image.new("RGB", size, (250, 248, 243) if kind == "bright" else (120, 116, 110))
    d = ImageDraw.Draw(im)
    if kind == "busy":
        for _ in range(900):
            x, y, s = r.uniform(0, w), r.uniform(0, h), r.uniform(0.01, 0.05) * w
            c = r.choice(((255, 255, 255), (12, 12, 14), (228, 196, 120), (40, 80, 130), (190, 60, 50)))
            d.rectangle((x, y, x + s, y + s * r.uniform(0.4, 2)), fill=c)
    d.ellipse((w * 0.36, h * 0.42, w * 0.64, h * 0.42 + w * 0.28), fill=(30 + seed * 9 % 60, 90, 120))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


@needs_renderer
@pytest.mark.parametrize("kind", ["bright", "busy"])
def test_the_notice_is_large_and_clear_on_any_photograph(tmp_path, kind):
    pages, meta = [], {}
    for name, (fmt, topic, platform, kw) in PIECES.items():
        ctx = _ctx(tmp_path / name)
        b = _brief(fmt, topic, platform, **kw)
        orders = [a for a in plan_assets(b, max_images=99) if a.role == "artwork"]
        media = PM.load(ctx, b, [_put(ctx, "artwork", _picture(kind, i, (a.width, a.height)), a.unit_id)
                                 for i, a in enumerate(orders)])
        cover, video = b.format_kind == "thumbnail", b.format_kind == "video"
        for u in b.units[:1] if video else b.units:
            for a in ("9:16", "16:9") if video else b.visual.aspects:
                fr = P.frame_for(b, a, thumbnail=cover)
                spec, _c, _w = P.page_spec(b, u, a, fr, thumbnail=cover, media=media, video=video,
                                           counter=f"{u.index + 1}/{len(b.units)}" if b.format_kind == "carousel" else "")
                if video:
                    spec.shot = D.Shot("a", "picture", 0.0, 3.0, head=u.headline)
                    spec.area = ED.area_for(b, [spec], fr, spec.safe, None)
                pid = f"{name}_{u.unit_id}_{a.replace(':', 'x')}"
                pages.append(R.Page(id=pid, html=H.page_html(spec), width=fr[0], height=fr[1], shots=[
                    R.Shot(id="full"), R.Shot(id="under", layers=["background", "artwork", "surface", "chart"])]))
                meta[pid] = (spec, [p for p in spec.placed if p["el"] == "artwork"])
    res = R.render_pages(pages, tmp_path / "w")
    wrong = []
    for pid, (spec, placed) in meta.items():
        m = res[pid].metrics
        (t,) = [e for e in m["elements"] if e["id"] == "disclaimer"]
        b, safe = t["box"], spec.safe
        if t["font_px"] * 1080 / spec.width < H.NOTICE_MIN_PX or not t["fit_ok"]:
            wrong.append((pid, "size", t["font_px"], t["fit_ok"]))
        if t["lines"] > 4 or (pid.startswith("short") and t["lines"] < 2):  # nor one long line across the frame
            wrong.append((pid, "lines", t["lines"]))
        if b["x"] < safe["left_px"] - 1 or b["x"] + b["w"] > spec.width - safe["right_px"] + 1 or (
                b["y"] + b["h"] > spec.height - safe["bottom_px"] + 1):
            wrong.append((pid, "outside the safe zone", b))
        low = {c["id"]: c["ratio"] for c in P.text_contrast(m, res[pid].png("under")) if c["ratio"] < 4.5}
        if low:
            wrong.append((pid, "contrast", low))
        for q in (p["subject"] for p in placed if not pid.startswith("short")):  # a still keeps it off what the picture shows
            if min(q["x"] + q["w"], b["x"] + b["w"]) - max(q["x"], b["x"]) > 2 and (
                    min(q["y"] + q["h"], b["y"] + b["h"]) - max(q["y"], b["y"]) > 2):
                wrong.append((pid, "on the subject", q))
    assert not wrong, wrong


@pytest.mark.parametrize(("px", "width", "ratio", "ok"), [
    (30.0, 1080, 7.0, True), (27.0, 1080, 7.0, False), (30.0, 1920, 7.0, False), (50.0, 1920, 7.0, True),
    (15.0, 540, 7.0, True), (30.0, 1080, 4.4, False), (60.0, 1080, 4.4, False)])
def test_a_notice_that_is_too_small_or_too_faint_blocks_the_piece(px, width, ratio, ok):
    b = _brief("social_static", "Inflation and your savings", "youtube")
    m = {"frame": [width, width], "texts": [{"id": "disclaimer", "text": b.disclaimers[0].text, "font_px": px}],
         "contrast": [{"id": "disclaimer", "ratio": ratio, "font_px": px}]}
    seen = {}
    qm.surface_checks(lambda cid, *a, **kw: seen.update({cid: a}), b, {"provider_inputs": [{}]}, "u01_1x1", m)
    _criterion, passed, severity, *_rest = seen["C-NOTICE:u01_1x1"]
    assert passed is ok and severity == "blocker"
