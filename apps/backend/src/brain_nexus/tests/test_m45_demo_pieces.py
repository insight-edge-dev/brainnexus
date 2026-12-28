"""What the demo automations showed on 28 December: a piece about leverage was held as if it were not about leverage, its
hashtags were "#explained #simply", and a clearly readable number was reported as unreadable."""

from __future__ import annotations

import math

import pytest

from brain_nexus.agents.central_brain import production_design as pd
from brain_nexus.agents.central_brain import skills_video as v
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import shots as SH
from brain_nexus.tests.test_cb_video_skills import _rt, _script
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
