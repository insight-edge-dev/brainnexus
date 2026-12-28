"""What the demo automations showed on 28 December: a piece about leverage was held as if it were not about leverage, its
hashtags were "#explained #simply", a clearly readable number was reported as unreadable, a price fell so quietly that its
picture stood still, and a practice piece was held because a real piece had once stored the same drawing."""

from __future__ import annotations

import io
import math
import re
from types import SimpleNamespace

import pytest
from PIL import Image

from brain_nexus.agents.central_brain import production_design as pd
from brain_nexus.agents.central_brain import skills_video as v
from brain_nexus.media.composer.produce import _Out, rights_manifest
from brain_nexus.media.creative import diagrams as DIA
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import qc_media as QM
from brain_nexus.media.creative import shots as SH
from brain_nexus.media.creative.palette import derive_palette
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.test_cb_video_skills import _rt, _script
from brain_nexus.tests.test_m44_category_look import brief
from brain_nexus.tests.test_m44_diagrams import SIDES, _own
from brain_nexus.tests.test_m44_media_quality import _brief

LEVERAGE = "Leverage increases both potential gains and potential losses in forex trading."
STOP = "A stop-loss order closes a position at a level chosen before."


@pytest.mark.parametrize(("topic", "said", "covered"), [
    ("Leverage explained simply", [LEVERAGE, STOP], True),
    ("Leverage explained simply", [STOP, "It is explained simply in this lesson."], False),
    ("Understanding stop-loss levels", [STOP], True),
    ("Understanding stop-loss levels", [LEVERAGE], False),
    ("Trading journal explained", [LEVERAGE, "Explained in plain words."], True),  # "trading" is one of its two words
    ("Position size and margin calls", [STOP], False),
    ("Explained simply", [LEVERAGE], False)])
def test_how_a_topic_is_told_never_decides_whether_the_script_is_about_it(topic, said, covered):
    assert pd._covers(topic, said) is covered


@pytest.mark.parametrize(("topic", "tags"), [
    ("Leverage explained simply", ("#leverage",)), ("Rest between sessions", ("#rest", "#sessions")),
    ("Explained simply", ("#explained", "#simply"))])
def test_hashtags_name_the_subject(topic, tags):
    r = v.youtube_metadata(_rt("C027"), v.MetadataInput(
        title=topic, topic=topic, keywords=("explained", "between"), beats=_script().output.beats, financial=True,
        format_limit_chars=5000, max_rounds=2, assets={k: "a" * 64 for k in v.ASSET_KEYS}))
    assert r.output.hashtags == tags and r.output.checks["hashtags_relevant"] and r.output.checks["hashtag_count_ok"]


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
def test_the_number_of_a_point_stands_wholly_on_its_disc_and_is_measured_there(tmp_path):
    b = _brief("faceless_short", "Inflation and your savings", "youtube", units=3)
    u, pages, specs = b.units[1], [], {}
    for aspect in ("9:16", "16:9"):
        for n in (1, 3, 10):
            fr = P.frame_for(b, aspect)
            spec, _c, _w = P.page_spec(b, u, aspect, fr, video=True)
            spec.shot = D.Shot("c", "type", 0.0, 3.0, head="Write the limit down before you begin.", label="A limit first", n=n)
            spec.area = ED.area_for(b, [spec], fr, spec.safe, None)
            pid = f"n{n}_{aspect.replace(':', 'x')}"
            specs[pid] = spec
            pages.append(R.Page(id=pid, html=H.page_html(spec), width=fr[0], height=fr[1], shots=[
                R.Shot(id="full"), R.Shot(id="under", layers=["background", "artwork", "surface", "chart"])]))
    res = R.render_pages(pages, tmp_path / "w")
    for pid, spec in specs.items():
        (box,) = [e["box"] for e in res[pid].metrics["elements"] if e["id"].startswith("pnum_")]
        assert math.hypot(box["w"] / 2, box["h"] / 2) <= 54 * SH._u(spec), (pid, box)
        (ratio,) = [c["ratio"] for c in P.text_contrast(res[pid].metrics, res[pid].png("under")) if c["id"].startswith("pnum_")]
        assert ratio >= 4.5, (pid, ratio)


# ---- a picture that is explained keeps moving -------------------------------------------------------------------------
BRAND = {"primary": "#17385B", "secondary": "#3E7CB1", "accent": "#D09A3A", "background": "#FFFFFF", "text": "#1F2933"}


MEASURED = SIDES


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
@pytest.mark.parametrize("kind", MEASURED)
def test_a_drawn_picture_keeps_moving_in_every_shot_of_its_scene(tmp_path, kind):
    """The real pages of a Short: one scene of 14 s in three shots, measured as the finished film is measured."""
    b, fps, frames = brief(fmt="faceless_short", units=5), 30, 141
    key, own = _own(kind)
    how = SimpleNamespace(category_key="forex", of=lambda _u: SimpleNamespace(diagram=key, params=own))
    fr, takes, specs = P.frame_for(b, "9:16"), [], []
    for j in range(3):
        part = tuple(round(D.STARTS_AT + (1 - D.STARTS_AT) * x / 3, 4) for x in (j, j + 1))
        shot = D.Shot("abc"[j], "diagram", 0.0, 4.7, head=b.units[1].headline if j == 0 else "", graphic=True, look=j, part=part)
        takes.append(ED.Take(b.units[1], shot, j * frames, (j + 1) * frames, 0.0, ()))
        specs.append(ED.spec_of(b, takes[-1], "9:16", fr, media=PM.ProviderMedia(), overrides={}, counter="", wide_clip=False,
                                last=False, direction=how, mood="dark")[0])
    pages, used, stands = [], [], []
    for j, (t, s) in enumerate(zip(takes, specs, strict=True)):
        s.area = ED.area_for(b, specs, fr, s.safe, None)
        steps = ED._progress(t, fps, s.chart_svg)
        n = len(steps)
        used.append([*range(0, n - 1, ED.STANDS_STEP), n - 1])  # the pictures that the measurement compares
        pages.append(R.Page(f"s{j}", H.page_html(s), *fr, [R.Shot(f"c_{k:03d}", layers=["chart"], transparent=True, progress=steps[k])
                                                           for k in used[-1]]))
    res = R.render_pages(pages, tmp_path / "w")
    for j, t in enumerate(takes):
        folder = tmp_path / f"s{j}"
        folder.mkdir()
        for k in used[j]:
            (folder / f"c_{k:03d}.png").write_bytes(res[f"s{j}"].png(f"c_{k:03d}"))
        stands.append(round(1000 * ED._stands(folder, t, fps, [], built=used[j][-1] + 1)))
    assert max(stands) <= QM.STANDS_MS, stands


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
@pytest.mark.parametrize("dark", [True, False])
def test_the_falling_price_moves_for_as_long_as_it_is_explained(tmp_path, dark):
    """The scene of the demo piece: its first shot of 4.7 s showed the first part of the picture and stood still for 2.8 s."""
    seconds, fps = 4.733, 30
    pal = derive_palette(BRAND, "brand_dark" if dark else "brand_light")
    svg = DIA.render("candles_stop", pal, 960, 560, unit_px=1.0, dark=dark, params={"side": "order"}, language="en").svg
    page = (f"<!DOCTYPE html><html><head><meta charset=utf-8><style>*{{margin:0}} .chart{{position:absolute;left:60px;top:590px}} .chart svg{{display:block}}"
            f"</style></head><body><div class=chart data-layer=chart>{svg}</div><script>{H._SCRIPT}</script></body></html>")
    end = D.STARTS_AT + (1 - D.STARTS_AT) * seconds / 12.867
    steps = DIA.paced(svg, D.STARTS_AT, end, seconds, round(seconds * ED.DIAGRAM_FPS))
    res = R.render_pages([R.Page("p", page, 1080, 1920, [R.Shot(f"c_{k:03d}", layers=["chart"], transparent=True, progress=q)
                                                         for k, q in enumerate(steps)])], tmp_path / "w")
    for k in range(len(steps)):
        (tmp_path / f"c_{k:03d}.png").write_bytes(res["p"].png(f"c_{k:03d}"))
    stands = ED._stands(tmp_path, SimpleNamespace(frames=round(seconds * fps)), fps, [], built=len(steps))
    assert stands * 1000 <= QM.STANDS_MS, stands


def test_the_larger_position_is_as_large_as_the_number_on_it_at_every_moment():
    """The number ran ahead of its block: 9,286 stood on a block that was less than half grown."""
    svg = DIA.render("leverage", derive_palette(BRAND, "brand_dark"), 936, 900, unit_px=1.0, dark=True, params=None, language="en").svg
    head, per = map(float, re.search(r"scale\(calc\(sqrt\(clamp\(0,([\d.]+) \+ var\(--p,1\)\*([\d.]+),1\)\)\)\)", svg).groups())
    a, b = map(float, re.search(r'data-in="ps" data-even="1" data-anim="count" [^>]*data-at="(-?[\d.]+)" data-end="(-?[\d.]+)"', svg).groups())
    for p in (0.0, 0.1, 0.2, 0.3, 1.0):
        assert min(1, head + per * p) == pytest.approx(min(1, (p - a) / (b - a)), abs=0.01)  # the share of the area, the share of the number


# ---- where a file comes from, in the piece that uses it ---------------------------------------------------------------
def _png(shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 32), (shade, 40, 60)).save(out, "PNG")
    return out.getvalue()


def _piece(store: LocalAssetStore, synthetic: bool, brand: str = "b1") -> _Out:
    return _Out(SimpleNamespace(store=store, tenant_id="t1", brand_id=brand, recorded_by="editor"), synthetic, ())


def _record(out: _Out) -> dict:
    (rec,) = rights_manifest(out, as_of="2026-12-28T00:00:00.000Z", use="youtube")["records"]
    return rec


def test_a_practice_piece_that_draws_the_same_picture_as_a_real_one_is_still_practice(tmp_path):
    store, data = LocalAssetStore(tmp_path), _png(10)
    real, practice = _piece(store, False), _piece(store, True)
    first = real.put("layer:background", data, label="real")
    second = practice.put("layer:background", data, label="practice")
    assert first["asset_sha256"] == second["asset_sha256"] and (first["synthetic"], second["synthetic"]) == (False, True)
    assert _record(practice)["synthetic"] and _record(practice)["first_stored_as"] == "sandbox_rendered"
    assert not _record(practice)["decision"]["publishable"]
    # the real piece and the stored record are what they were
    assert not _record(real)["synthetic"] and _record(real)["first_stored_as"] is None
    assert not store.head("t1", "b1", first["asset_sha256"]).provenance.synthetic


@pytest.mark.parametrize("source", ["provider_generated", "manual_upload", "third_party", "brand_template"])
def test_a_practice_piece_never_hides_that_a_file_came_from_somebody_else(tmp_path, source):
    store, data = LocalAssetStore(tmp_path), _png(20)
    store.put("t1", "b1", data, Provenance(source=source, license_status="UNKNOWN"))
    practice = _piece(store, True)
    assert practice.put("layer:background", data, label="practice")["synthetic"] is False
    assert _record(practice)["source"] == source and not _record(practice)["synthetic"]


def test_practice_never_becomes_real_because_a_real_piece_draws_it_again(tmp_path):
    store, data = LocalAssetStore(tmp_path), _png(30)
    _piece(store, True).put("layer:background", data, label="practice")
    real = _piece(store, False)
    assert real.put("layer:background", data, label="real")["synthetic"] is True
    assert _record(real)["synthetic"] and not _record(real)["decision"]["publishable"]
