"""Mission 44 (operator OP-11/OP-16, beyond RC4): finished pieces from provider media, and a quality check that cannot
pass a visibly broken one.

Pieces are made from local test pictures, recordings and talking-head clips (``m44_media``: test fixtures, never real AI
output, no provider is called) and carry the mark of a test fixture. Two pieces (``design``, ``film``) are recorded as a
provider's answer instead, in a temporary folder only: the path of a real production, with its disclosure and its rights,
has to be tested too. The good versions must have no defect; then each kind of damage is done to them and has to block,
whatever the average score says.
"""

from __future__ import annotations

import copy
import hashlib
import io
import re
import uuid

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import qc, repair
from brain_nexus.media.creative import qc_media as qm
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative.asset_plan import plan_assets
from brain_nexus.media.render import engine
from brain_nexus.media.rights import Provenance
from brain_nexus.tests import m44_media as M
from brain_nexus.tests.m44_copy import HINDI
from brain_nexus.tests.test_m41_lc_produce import BR, T, _ctx

pytestmark = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                reason="Node.js with Playwright/Chromium and FFmpeg are needed")
PROVIDER = {"artwork": "openai", "narration": "elevenlabs", "presenter": "heygen"}
SUBJECTS = ("jar", "blocks", "plant", "umbrella")


def _brief(fmt, topic, platform, **kw):
    return B.build_batch(tenant_id=T, brand_id=BR, seed="m44", requests=[
        B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)]).briefs[0]


def _put(ctx, role, data, unit=None, *, as_provider=False, **kw):
    rid = hashlib.sha256(data).hexdigest()[:32]
    who = PROVIDER[role] if as_provider else f"fixture_{role}"
    p = Provenance(source="provider_generated", provider_id=who, request_id=rid) if as_provider else Provenance(
        source="synthetic", license_status="SYNTHETIC", synthetic=True, provider_id=who, request_id=rid)
    rec = ctx.store.put(T, BR, data, p, label=M.FIXTURE)
    return PM.ProviderInput(role=role, unit_id=unit, asset_sha256=rec.sha256, provider_id=who,
                            provider_request_id=rid, receipt=str(uuid.uuid4()), **kw)


def _pictures(ctx, b, **kw):
    """One test picture per unit, in the format and with the subject where the asset plan orders it."""
    out = []
    for i, n in enumerate(x for x in plan_assets(b, max_images=99) if x.role == "artwork"):
        q = n.width / n.height
        size = (1536, 1024) if q > 1.25 else (1024, 1536) if q < 0.8 else (1024, 1024)
        cx = 0.76 if "in the right third" in n.text and size[0] >= size[1] else 0.5
        out.append(_put(ctx, "artwork", M.photo(i + 1, size, subject=SUBJECTS[i % 4], bright=i % 3 == 2, cx=cx,
                                                base=0.45 if "upper third" in n.text else 0.84), n.unit_id,
                        **kw))
    return out


@pytest.fixture(scope="module")
def design(tmp_path_factory):
    ctx = _ctx(tmp_path_factory.mktemp("design"))
    b = _brief("carousel", "Diversification basics", "whatsapp", units=4)
    return b, P.produce_brief(ctx, b, provider_inputs=_pictures(ctx, b, as_provider=True), require_real=True)


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """A hybrid short: presenter, narrated scenes, pictures. One narration comes with the provider's word times."""
    tmp = tmp_path_factory.mktemp("film")
    ctx = _ctx(tmp)
    b = _brief("hybrid_short", "Inflation and your savings", "youtube", units=4)
    given = _pictures(ctx, b, as_provider=True)
    with_times = None
    for i, u in enumerate(b.units):
        wav, words = M.speech(B.timed_text(u, True), seed=i + 1)
        if u.presenter:
            given.append(_put(ctx, "presenter", M.head(wav, tmp / "fx", name=u.unit_id, close=False), u.unit_id,
                              as_provider=True))
        elif with_times is None:
            with_times = u.unit_id
            given.append(_put(ctx, "narration", wav, u.unit_id, as_provider=True, words=tuple(words)))
        else:
            given.append(_put(ctx, "narration", wav, u.unit_id, as_provider=True))
    return b, P.produce_brief(ctx, b, provider_inputs=given, scale=2, require_real=True), with_times, ctx


def _report(b, production, **kw):
    return qc.evaluate(b, production, tenant_id=T, brand_id=BR, **kw)


def _ids(defects):
    return {d.check_id.split(":")[0] for d in defects}


OF_A_FIXTURE = {"V-PLACEHOLDER", "P-PRESENTER"}  # every piece made from test fixtures has these


def _own_faults(rep):
    """The defects of the layout itself in a piece made from test fixtures."""
    return {x for x in _ids(rep.blocking_defects)} - OF_A_FIXTURE


def _marked(png):
    """The red strip of a test fixture lies over the upper edge."""
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    return all(p[0] > 150 and p[1] < 70 and p[2] < 70 for p in (im.getpixel((x, 2)) for x in (3, im.width // 2, im.width - 4)))


# ---- test fixtures and real mode --------------------------------------------------------------------------------------
def test_a_piece_from_test_fixtures_says_so_in_the_picture_and_never_claims_to_be_ai(tmp_path):
    ctx = _ctx(tmp_path)
    b = _brief("social_static", "Inflation and your savings", "whatsapp")
    given = _pictures(ctx, b)
    res = P.produce_brief(ctx, b, provider_inputs=given)
    page = res["pages"][0]
    assert _marked(ctx.store.get(T, BR, page["asset_sha256"]))
    assert res["fixture"] and res["synthetic"] and res["ai_disclosure"] is None and res["require_real"] is False
    assert all(a["synthetic"] for a in res["assets"]) and res["artwork"]["gateway"]["decision"] == "TEST_FIXTURE"
    shown = qc.rendered_text(page["metrics"])
    assert "AI" not in shown.replace("AIM", "") and "Test fixture" in shown
    rep = _report(b, res)
    assert not {c.check_id.split(":")[0] for c in rep.checks} & {"C-AI-LABEL", "C-AI-CAPTION"} and rep.synthetic
    # never beside real media, never through the door of the API
    real = _put(ctx, "artwork", M.photo(9), None, as_provider=True)
    with pytest.raises(P.CreativeProductionError, match="FIXTURE_MIXED"):
        P.produce_brief(ctx, b, provider_inputs=[real, *given])
    rec = ctx.store.head(T, BR, given[0].asset_sha256)
    with pytest.raises(PM.ProviderMediaRefused, match="NOT_PROVIDER_MEDIA"):
        PM.check_provenance(rec, "artwork")
    with pytest.raises(PM.ProviderMediaRefused, match="NOT_PROVIDER_MEDIA"):  # a fixture's name on "real" media
        PM.check_provenance(rec.model_copy(update={"provenance": rec.provenance.model_copy(update={
            "source": "provider_generated", "synthetic": False})}), "artwork", fixtures=True)


def _refused(ctx, b, given, **kw):
    with pytest.raises(P.CreativeProductionError) as e:
        P.produce_brief(ctx, b, provider_inputs=given, require_real=True, **kw)
    assert e.value.code == "REAL_ASSET_MISSING"
    return {(m["kind"], m["unit_id"]): m for m in e.value.details["missing"]}


def test_real_mode_names_every_missing_asset_and_renders_nothing(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(P.R, "render_pages", lambda *a, **k: pytest.fail("rendered"))
    monkeypatch.setattr(P, "render_video", lambda *a, **k: pytest.fail("rendered"))
    b = _brief("hybrid_short", "Inflation and your savings", "youtube", units=4)
    needs = plan_assets(b, max_images=99)
    gaps = _refused(ctx, b, None)
    assert set(gaps) == {(n.role, n.unit_id) for n in needs}
    assert all(gaps[(n.role, n.unit_id)]["need_id"] == n.need_id for n in needs)
    # one real picture for a piece that orders one per scene: the others would show it again
    wav, _ = M.speech("One short sentence.", seed=1)
    pics = _pictures(ctx, b, as_provider=True)
    gaps = _refused(ctx, b, pics[:1])
    assert ("artwork", pics[0].unit_id) not in gaps
    assert "shown again" in gaps[("artwork", pics[1].unit_id)]["reason"]
    gaps = _refused(ctx, b, _pictures(ctx, b))
    assert all("test fixture" in m["reason"] for k, m in gaps.items() if k[0] == "artwork")
    said = next(u.unit_id for u in b.units if not u.presenter)
    mock = ctx.store.put(T, BR, wav, Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True,
                                                provider_id="mock", request_id="m"), label="mock")
    gaps = _refused(ctx, b, [PM.ProviderInput(role="narration", unit_id=said, asset_sha256=mock.sha256, provider_id="mock",
                                              provider_request_id="m", receipt=str(uuid.uuid4()))])
    assert set(gaps) == {("narration", said)}
    whole = _put(ctx, "artwork", M.photo(7), None, as_provider=True)
    assert "shown again" in _refused(ctx, b, [whole])[("artwork", pics[0].unit_id)]["reason"]
    assert not list(ctx.store.root.rglob("*manifest*")) if hasattr(ctx.store, "root") else True


def test_real_mode_refuses_to_build_on_a_draft(tmp_path):
    ctx = _ctx(tmp_path)
    b = _brief("social_static", "Inflation and your savings", "whatsapp")
    draft = P.produce_brief(ctx, b, scale=4)
    assert draft["synthetic"] and not draft["fixture"]
    pics = _pictures(ctx, b, as_provider=True)
    pid = draft["pages"][0]["page_id"]
    gaps = _refused(ctx, b, pics, reuse={pid: draft["pages"][0]["layers"]}, only_layers={pid: ["typography"]})
    assert "stored layers of a draft" in gaps[("artwork", pid.split("_")[0])]["reason"]
    gaps = _refused(ctx, b, pics, video_repair={"prior_manifest_sha256": draft["manifest_sha256"]})
    assert "stand-ins" in gaps[("broll", None)]["reason"]


# ---- the good pieces -------------------------------------------------------------------------------------------------
def test_a_design_with_its_own_pictures_has_no_defect_and_waits_only_for_the_rights(design):
    b, res = design
    rep = _report(b, res)
    assert rep.blocking_defects == (), rep.blocking_defects
    assert _ids(rep.awaiting_decision) == {"R-MANIFEST", "R-ARTWORK"} and rep.verdict == "HELD"
    assert rep.score == rep.rubric_score > qc.PASS_SCORE
    units = res["artwork"]["units"]
    assert [u["source"] for u in units] == ["own"] * 4 and len({u["asset_sha256"] for u in units}) == 4
    for pg in res["pages"]:
        assert pg["metrics"]["photo"][0]["subject_seen"] >= 0.75 and pg["metrics"]["contrast"]


def test_a_video_follows_its_speech_and_its_captions_follow_the_words(film):
    b, res, with_times, ctx = film
    v = res["video"]
    rep = _report(b, res)
    assert _ids(rep.blocking_defects) == {"T-SCALE"}, rep.blocking_defects  # half size: a preview
    shots = [s for sc in v["scenes"] for s in sc["shots"]]
    # what was watched in the finished file agrees with the plan: a new picture every few seconds
    assert abs(v["watched"]["pictures"] - len(shots)) <= 2 and v["watched"]["repeats"] == []
    assert 1500 <= v["watched"]["mean_shot_ms"] <= 4000 and v["watched"]["longest_still_ms"] <= 6000
    assert shots[0]["start_ms"] == 0 and all(abs(a["end_ms"] - z["start_ms"]) <= 40 for a, z in zip(shots, shots[1:], strict=False))
    src = v["audio"]["provider_voice"]["sources"]
    assert {s["unit_id"]: s["timing"] for s in src}[with_times] == "provider_word_timings"
    assert {s["timing"] for s in src} == {"provider_word_timings", "measured_pauses"}
    assert v["caption_timing"] == "measured_pauses+provider_word_timings"
    for sc, s in zip(v["scenes"], src, strict=True):
        assert sc["duration_ms"] >= s["duration_ms"]  # no scene cuts its speaker off ...
        assert sc["duration_ms"] - s["duration_ms"] < 2500  # ... and none waits in silence
        assert sc["start_ms"] <= s["words"][0][1] and s["words"][-1][2] <= sc["start_ms"] + sc["duration_ms"]
    assert qm.caption_drift(v["srt"], src)[0] <= qm.MAX_DRIFT_MS
    loud = v["validation"]["loudness"]
    assert loud["within_target"] and loud["true_peak_dbtp"] <= -1.0
    talk = [s for s in v["scenes"] if s["presenter"]]
    assert {s["presenter_shown"] for s in talk} == {"two_framings"}
    faces = [s for sc in talk for s in sc["shots"] if s["kind"] in ("wide", "close")]
    assert {s["kind"] for s in faces} == {"wide", "close"} and len(faces) < sum(len(sc["shots"]) for sc in talk)  # cutaways
    assert all(s["picture_motion"] for s in shots if s["kind"] in ("picture", "detail", "fact"))
    # the first frame is the still a feed shows: its line stands there already, as it does a moment later
    from brain_nexus.media.render import video as rvideo
    from PIL import Image

    box = next(t["box"] for t in shots[0]["metrics"]["texts"] if t["id"] == "headline")
    (ctx.workdir / "first.mp4").write_bytes(ctx.store.get(T, BR, v["primary_sha256"]))
    still = [Image.open(rvideo.poster_frame(ctx.workdir / "first.mp4", at_ms=ms, out_name=f"first_{ms}.png")).convert("L").crop(
        (box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"])) for ms in (0, 600)]
    ink = [sum(im.histogram()[200:]) / (im.width * im.height) for im in still]
    assert ink[0] > 0.05 and abs(ink[0] - ink[1]) < 0.04, ink
    assert any(s["line_said_ms"] for s in shots)  # a line shown in full while it is spoken has no caption on top
    assert res["synthetic"] is False and v["presenter"]["synthetic"] is False
    told = res["ai_disclosure"]
    assert told["on_screen"] == "AI-generated presenter and voice" and "not a real person" in told["caption"]
    assert all(told["on_screen"] in qc.rendered_text(s["metrics"]) for s in shots)
    assert told["caption"].encode() in ctx.store.get(T, BR, v["primary_sha256"])  # it travels with the file


def test_a_repair_of_the_captions_uses_the_measured_words_again(film):
    b, res, _w, ctx = film
    given = [PM.ProviderInput.model_validate(i) for i in res["provider_inputs"]]
    again = P.produce_brief(ctx, b, provider_inputs=given, video_repair={
        "components": ["subtitle"], "prior_manifest_sha256": res["manifest_sha256"], "min_cue_ms": 1400})
    assert again["video"]["srt"] == res["video"]["srt"] and again["video"]["joined_sha256"] == res["video"]["joined_sha256"]


def test_hindi_slides_are_shaped_from_a_licensed_font_and_stay_in_their_boxes(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    b = _brief("carousel", "SIP की समझ", "whatsapp", units=4, language="hi", copy_override=HINDI)
    given = _pictures(ctx, b)
    monkeypatch.setattr(lang, "_wording", lambda: {"hi": {}})
    rep = _report(b, P.produce_brief(ctx, b, provider_inputs=given))
    # without any Hindi wording of the required sentence: English is not mixed in silently, the piece waits
    assert [(d.check_id, d.needs) for d in rep.blocking_defects if d.check_id not in OF_A_FIXTURE] == [
        ("C-WORDING", "decision")], rep.blocking_defects
    assert rep.verdict == "HELD"
    held = next(c for c in rep.checks if c.check_id == "C-WORDING")
    assert not held.passed and "WORDING_MISSING" in held.detail and "Not financial advice" in held.detail
    # with an approved entry (made up for this test) the piece shows it and the hold is gone
    english = next(d.text for d in b.disclaimers if d.kind == "finance")
    monkeypatch.setattr(lang, "_wording", lambda: {"hi": {english: {
        "text": "परीक्षण वाक्य", "approved_by": "test", "approved_at": "2026-12-25"}}})
    res = P.produce_brief(ctx, b, provider_inputs=given)
    rep = _report(b, res)
    assert not _own_faults(rep), rep.blocking_defects
    assert all("परीक्षण वाक्य" in qc.rendered_text(p["metrics"]) for p in res["pages"])
    by = {c.check_id.split(":")[0]: c for c in rep.checks}
    assert by["P-GLYPHS"].passed and by["L-LANGUAGE"].passed and by["V-FIT"].passed


def test_a_long_video_has_named_chapters_that_follow_the_speech(tmp_path):
    ctx = _ctx(tmp_path)
    b = _brief("longform_education", "Diversification basics", "youtube", units=7)
    given = _pictures(ctx, b) + [_put(ctx, "narration", M.speech(B.timed_text(u, True), seed=i + 1)[0], u.unit_id)
                                 for i, u in enumerate(b.units)]
    res = P.produce_brief(ctx, b, provider_inputs=given, scale=4)
    v = res["video"]
    assert _own_faults(_report(b, res)) <= {"T-SCALE"}
    ch = v["chapters"]
    assert len(ch) >= 3 and ch[0]["start_ms"] == 0 and ch[-1]["end_ms"] == v["duration_ms"]
    assert all(c["end_ms"] - c["start_ms"] >= 10_000 for c in ch)
    starts = {s["start_ms"] for s in v["scenes"]}
    assert all(c["start_ms"] in starts for c in ch)
    (tmp_path / "v.mp4").write_bytes(ctx.store.get(T, BR, v["primary_sha256"]))
    engine.run_ffmpeg(["-y", "-i", "v.mp4", "-f", "ffmetadata", "meta.txt"], cwd=tmp_path)
    written = (tmp_path / "meta.txt").read_text(encoding="utf-8")
    assert written.count("[CHAPTER]") == len(ch) and f"title={ch[1]['title']}" in written
    # C058: every jump of the description lands where the finished file itself marks the chapter, under the same name
    from brain_nexus.agents.central_brain.production_design import chapters

    told = chapters(b.model_dump(mode="json"), v)
    in_file = [int(at) // int(unit) for unit, at in re.findall(r"^TIMEBASE=1/(\d+)\nSTART=(\d+)", written, re.M)]
    assert len(in_file) == len(ch) and [at for at, _ in told] == in_file
    assert [t for _, t in told][1:] == [c["title"] for c in ch][1:]


@pytest.mark.parametrize("look", ["framed", "full"])
def test_a_landscape_presenter_fits_a_vertical_video(tmp_path, look):
    """Presenter services deliver stock presenters as 16:9: framed above the words, or cropped to the whole frame."""
    ctx = _ctx(tmp_path)
    b = _brief("presenter_short", "How an emergency fund protects a family", "youtube", units=3)
    given = _pictures(ctx, b)
    for i, u in enumerate(b.units):
        wav, words = M.speech(B.timed_text(u, True), seed=i + 1)
        given.append(_put(ctx, "presenter", M.head(wav, tmp_path / "fx", name=u.unit_id, size=(1280, 720), close=False,
                                                   at=0.36), u.unit_id) if u.presenter else
                     _put(ctx, "narration", wav, u.unit_id, words=words))
    ov = {u.unit_id: {"presenter_look": look} for u in b.units} if look == "full" else None
    res = P.produce_brief(ctx, b, provider_inputs=given, scale=2, overrides=ov)
    scenes = res["video"]["scenes"]
    assert {s["presenter_shown"] for s in scenes if s["presenter"]} == {"two_framings"}
    rep = _report(b, res)
    assert _own_faults(rep) == {"T-SCALE"} and rep.score <= qc.BLOCKED_SCORE, rep.blocking_defects
    assert "V-PLACEHOLDER" in _ids(rep.blocking_defects) and any(d.check_id == "V-FLAT-DRAWING" for d in rep.advice)
    for s in scenes:
        assert _marked(ctx.store.get(T, BR, s["keyframe_sha256"]))
        assert s["metrics"]["fills_frame"] and not s["metrics"]["presenter_overlap"]


def test_a_drawn_cover_fits_whatever_its_line_and_is_readable_on_a_phone(tmp_path):
    from dataclasses import replace

    from brain_nexus.media.creative import html as H

    pages, meta = [], {}
    for topic in ("sip compounding", "inflation", "expense ratio", "goal planning"):
        b = _brief("faceless_short", topic, "youtube")
        for aspect in ("9:16", "16:9"):
            fr = P.frame_for(b, aspect, thumbnail=True)
            spec, _c, _w = P.page_spec(b, b.units[0], aspect, fr, thumbnail=True)
            for line in ("Small start", "Understanding systematic investment plans",
                         "How first-time investors can think about risk before choosing where to put long-term savings",
                         "\u20b95,000 a month for 20 years grows to \u20b938.28 lakh"):
                s = replace(spec, headline=line, highlight="", placed=[])
                pid = f"p{len(pages):02d}"
                pages.append(R.Page(id=pid, html=H.page_html(s), width=fr[0], height=fr[1], shots=[R.Shot(id="full")]))
                meta[pid] = (line, aspect, s, fr)
    res = R.render_pages(pages, tmp_path)
    for pid, (line, aspect, s, fr) in meta.items():
        m = P._metrics_summary(res[pid].metrics, None, s.safe, fr)
        assert all(x["fit_ok"] for x in m["fit_boxes"]) and not m["clipped"] and not m["outside_safe"], (line, aspect, m["clipped"])
        if aspect == "9:16":
            assert all(t["font_px"] / 3 >= qm.PHONE_FINE_PX for t in m["texts"] if t["text"].strip()), (line, m["texts"])
        else:
            assert all(t["font_px"] * 360 / fr[0] >= qm.PHONE_COVER_PX for t in m["texts"] if t["text"].strip()), (line, m["texts"])


@pytest.mark.parametrize("bright", [False, True])
@pytest.mark.parametrize("subject", SUBJECTS)
def test_the_subject_is_found_before_a_bright_wall_and_no_movement_cuts_it(subject, bright):
    from brain_nexus.media.creative import motion as MO

    for size, cx in (((1536, 1024), 0.76), ((1024, 1536), 0.5)):
        x, y, w, h = PM.Artwork.load(M.photo(3, size, subject=subject, bright=bright, cx=cx)).focus
        assert w <= 0.66 and x + w >= cx and x <= cx and y >= 0.2, (x, y, w, h)
    flat = 1 - 1 / MO.ZOOM
    for box in ((0.3, 0.3, 0.4, 0.4), (0.62, 0.3, 0.38, 0.6), (0.0, 0.2, 0.5, 0.6), (0.2, 0.03, 0.6, 0.93)):
        kinds = set()
        for i in range(5):
            kind, (ax, ay) = MO.movement(box, i)
            kinds.add(kind)
            corners = {"push_in": [(flat * ax, flat * ay)], "pull_out": [(flat * ax, flat * ay)],
                       "drift_right": [(0.0, flat / 2), (flat, flat / 2)], "drift_left": [(flat, flat / 2), (0.0, flat / 2)],
                       "rise": [(flat / 2, flat), (flat / 2, 0.0)]}[kind]
            for ox, oy in corners:  # the part of the box that is seen where the movement is closest
                assert ox <= box[0] + 0.015 and ox + 1 - flat >= box[0] + box[2] - 0.015, (box, kind)
                assert oy <= box[1] + 0.015 and oy + 1 - flat >= box[1] + box[3] - 0.015, (box, kind)
        assert len(kinds) >= 2  # not the same movement in every scene


def test_the_calculation_note_stays_while_a_presenter_speaks():
    from dataclasses import replace

    from brain_nexus.media.creative import html as H
    from brain_nexus.media.creative import photo as PH

    b = _brief("presenter_short", "Why a SIP rewards starting early", "youtube")
    fr = P.frame_for(b, "9:16")
    spec, _c, _w = P.page_spec(b, b.units[0], "9:16", fr, video=True)
    note = "Illustrative calculation at an assumed 10% a year."
    for cut in (True, False):
        s = replace(spec, cut=cut, source_line=note, placed=[], presenter={"x": 0, "y": 0, "w": fr[0], "h": fr[1]})
        page = PH.presenter_full(s, H._zones(s))
        assert page.count(note) == 1 and page.index(note) > page.index('data-fit-box="footer"') > page.rfind("data-step=")


def _edit(folder, name, shots):
    """A small silent video of still pictures: (picture, seconds)."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, (im, s) in enumerate(shots):
        im.save(folder / f"{name}{i}.png")
        lines += [f"file '{name}{i}.png'", f"duration {s}"]
    (folder / f"{name}.txt").write_text("\n".join([*lines, f"file '{name}{len(shots) - 1}.png'"]))
    engine.run_ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", f"{name}.txt", "-vf", "fps=25,format=yuv420p", "-t",
                       str(sum(s for _i, s in shots)), "-c:v", "libx264", f"{name}.mp4"], cwd=folder)
    return folder / f"{name}.mp4"


def test_the_finished_video_is_watched_for_repetition(tmp_path):
    from PIL import Image, ImageDraw

    from brain_nexus.media.creative import watch as W

    size = (360, 640)

    def pic(i, words=0):
        im = Image.open(io.BytesIO(M.photo(i, (720, 1280), subject=SUBJECTS[i % 4], bright=i % 2 == 0))).convert(
            "RGB").resize(size)
        for k in range(words):
            ImageDraw.Draw(im).rectangle((40, 420 + 30 * k, 320 - 25 * k, 440 + 30 * k), fill="white")
        return im

    def scenes(lengths, layouts, presenter=()):
        t, out = 0, []
        for i, (s, lay) in enumerate(zip(lengths, layouts, strict=True)):
            out.append({"scene_id": f"s{i}", "start_ms": t, "duration_ms": s * 1000, "rendered_layout": lay,
                        "presenter": i in presenter})
            t += s * 1000
        return out

    def broken(video, sc, long=False):
        return {p for p, ok, _t in W.verdict(W.watch(video, size, sc, tmp_path), long=long) if not ok}
    good = _edit(tmp_path, "good", [(pic(i), 3) for i in (1, 3, 8, 2, 5, 4)])  # six that really differ
    assert broken(good, scenes([3] * 6, "abcabc")) == set()
    # one and the same picture for twenty seconds, only its words change
    same = _edit(tmp_path, "same", [(pic(1, w), 5) for w in (1, 2, 3, 4)])
    assert broken(same, scenes([5] * 4, "aaaa", presenter=(0, 1, 2, 3))) == {"still", "framing", "layout"}
    # a scene that shows an earlier picture again
    again = _edit(tmp_path, "again", [(pic(i), 4) for i in (1, 2, 3, 1)])
    assert broken(again, scenes([4] * 4, "abcd")) == {"framing", "scenes"} - (
        {"framing"} if 8 / 16 <= W.LIMITS["short"]["framing"] else set())
    seen = W.watch(good, size, scenes([3] * 6, "abcabc"), tmp_path)
    assert seen["pictures"] == 6 and all(abs(c - 3000 * (i + 1)) <= 500 for i, c in enumerate(seen["changes_ms"]))


# ---- broken on purpose -----------------------------------------------------------------------------------------------
def _pg(res):
    return res["pages"][1]["metrics"]


def _text(m, i, words):
    next(t for t in m["texts"] if t["id"] == i)["text"] = words


def _contrast(r):
    next(c for c in _pg(r)["contrast"] if c["id"] == "headline")["ratio"] = 1.9


def _fine_contrast(r):
    next(c for c in _pg(r)["contrast"] if c["id"] == "disclaimer")["ratio"] = 3.4


def _twin(r):
    a, b = r["artwork"]["units"][:2]
    b["dhash"] = a["dhash"]


def _stand_in(r):
    r["artwork"].update(used_in_render=False, stand_in="own drawing")


DESIGN_DAMAGE = {
    "text overflow": ("V-FIT", lambda r: _pg(r)["fit_boxes"][0].update(fit_ok=False)),
    "text over text": ("V-COLLIDE", lambda r: _pg(r)["collisions"].append(["headline", "body"])),
    "cut off text": ("V-CLIP", lambda r: _pg(r)["clipped"].append("headline")),
    "a word over two lines": ("V-WORD", lambda r: _pg(r).update(torn=["command?"])),
    "text out of frame": ("P-FRAME", lambda r: _pg(r)["outside_frame"].append("headline")),
    "unreadable headline": ("V-CONTRAST", _contrast),
    "unreadable small print": ("V-CONTRAST", _fine_contrast),
    "beheaded subject": ("V-SUBJECT", lambda r: _pg(r)["photo"][0].update(subject_seen=0.3)),
    "words over the subject": ("V-ON-SUBJECT", lambda r: _pg(r).update(on_subject=[{"id": "headline", "share": 0.4}])),
    "one word on an empty page": ("V-THIN", lambda r: _pg(r).update(beside_picture=0.12)),
    "struck through words": ("S-STRIKE", lambda r: _pg(r).update(struck=["myth"])),
    "empty picture": ("V-BLANK", lambda r: r["artwork"]["units"][2].update(detail=0.01)),
    "same picture twice": ("V-DUPLICATE", _twin),
    "stand-in shown as final": ("P-STANDIN", _stand_in),
    "wrong figure": ("F-NUMBERS", lambda r: _text(_pg(r), "headline", "Returns of 37% every year")),
    "wrong language": ("L-LANGUAGE", lambda r: _text(_pg(r), "headline", "अपना पैसा अलग-अलग जगह रखें")),
    "AI media not disclosed": ("C-AI-LABEL", lambda r: _text(_pg(r), "badge", "")),
    "no AI line for the caption": ("C-AI-CAPTION", lambda r: r.update(ai_disclosure=None))}


def test_the_fine_print_is_readable_on_a_drawn_ground_and_a_drawn_draft_never_passes(tmp_path):
    """Drawn scenes, no provider media: the closing page puts the disclaimer on the picture's own ground."""
    b = _brief("carousel", "Diversification basics", "whatsapp", units=4)
    res = P.produce_brief(_ctx(tmp_path), b)
    rep = _report(b, res)
    assert not [c.detail for c in rep.checks if c.check_id.startswith("V-CONTRAST") and not c.passed]
    hold = next(d for d in rep.blocking_defects if d.check_id == "V-PLACEHOLDER")
    assert "stand-in artwork" in hold.detail and hold.needs == "new_asset"
    assert rep.verdict == "HELD" and rep.score <= qc.BLOCKED_SCORE < rep.rubric_score


@pytest.mark.parametrize("damage", DESIGN_DAMAGE)
def test_one_broken_slide_blocks_the_whole_design(design, damage):
    b, good = design
    check, breaks = DESIGN_DAMAGE[damage]
    res = copy.deepcopy(good)
    # with the rights decided, nothing but the defect itself can stop the piece
    res["rights"].update(not_cleared=[], inputs=[{**i, "cleared": True} for i in res["rights"]["inputs"]])
    assert _report(b, copy.deepcopy(res)).verdict == "QC_PASSED_PENDING_HUMAN_REVIEW"
    breaks(res)
    rep = _report(b, res)
    assert check in _ids(rep.blocking_defects), (damage, rep.blocking_defects)
    assert rep.verdict in ("HELD", "REPAIR_REQUIRED")
    assert rep.rubric_score > qc.PASS_SCORE - 25  # the average alone would hardly notice ...
    assert rep.score <= qc.BLOCKED_SCORE < rep.pass_score  # ... the shown score does


def _voice(r):
    return r["video"]["audio"]["provider_voice"]


def _mute(r):
    r["video"]["audio"].update(provider_voice=None, voice=None)


def _tones(r):
    r["video"]["audio"].update(provider_voice=None, voice="SYNTHETIC narration guide", voice_synthetic=True)


def _drift(r):
    for s in _voice(r)["sources"][1:]:
        s["words"] = [[w, a + 700, z + 700] for w, a, z in s["words"]]


def _badge(r, **change):
    next(t for t in r["video"]["scenes"][1]["shots"][0]["metrics"]["texts"] if t["id"] == "badge").update(change)


def _scene(r):
    return next(s for s in r["video"]["scenes"] if s["presenter"])["shots"][0]


def _photo_shot(r):
    return next(s for sc in r["video"]["scenes"] for s in sc["shots"] if s["kind"] == "picture" and s["metrics"]["photo"])


def _scene_text(r, i):
    return next(t for t in _scene(r)["metrics"]["texts"] if t["id"] == i)


def _shot_with_caption(r):
    return next(s for sc in r["video"]["scenes"] for s in sc["shots"] if not s["captions_muted"])


def _under_captions(r, what):
    band, s = r["video"]["caption_band"], _shot_with_caption(r)
    w, h = s["metrics"]["frame"]
    if what == "chart":
        s["metrics"]["charts"] = [{"x": 40, "y": band["y"] - 200, "w": w - 80, "h": 260}]
    else:
        s["sync"] = {"face": [0.3, (band["y"] - 200) / h, 0.4, 260 / h]}


FILM_DAMAGE = {
    "captions on the chart": ({"S-CAPTION-COVER"}, lambda r: _under_captions(r, "chart")),
    "captions on the face": ({"S-CAPTION-COVER"}, lambda r: _under_captions(r, "face")),
    "AI voice not named on screen": ({"C-AI-LABEL"}, lambda r: _badge(r, text="Includes AI-generated media")),
    "AI line too small to read": ({"C-AI-LABEL"}, lambda r: _badge(r, font_px=7.0)),
    "AI line missing in the file": ({"C-AI-CAPTION"}, lambda r: r["video"].update(file_comment=None)),
    "no narration": ({"P-NARRATION"}, _mute),
    "timing tones shown as final": ({"P-STANDIN", "P-NARRATION"}, _tones),
    "a silent scene": ({"P-NARRATION-GAPS"}, lambda r: _voice(r)["sources"].pop(1)),
    "captions late": ({"T-CAPTION-DRIFT"}, _drift),
    "other words in the captions": ({"T-CAPTION-DRIFT"}, lambda r: r["video"].update(
        srt=r["video"]["srt"].replace("inflation", "deflation"))),
    "no captions": ({"T-CAPTION-DRIFT"}, lambda r: r["video"].update(srt="", cues=0)),
    "mock presenter": ({"P-PRESENTER", "P-STANDIN"}, lambda r: r["video"]["presenter"].update(
        provider_id="mock", synthetic=True)),
    "words too small for a phone": ({"V-PHONE-SIZE"}, lambda r: _scene_text(r, "disclaimer").update(font_px=9.0)),
    "a dead block under the content": ({"V-DEAD-BLOCK"}, lambda r: _scene(r)["metrics"].update(fills_frame=False)),
    "the headline stays on the presenter": ({"V-FACE"}, lambda r: _scene(r).update(words_on_presenter_ms=9000)),
    "a ghost face over the picture": ({"V-GHOST"}, lambda r: _scene(r).update(cut_fade_ms=500)),
    "words over the subject": ({"V-ON-SUBJECT"}, lambda r: _photo_shot(r)["metrics"].update(
        on_subject=[{"id": "headline", "share": 0.4}])),
    "one picture for eleven seconds": ({"V-REPETITION"}, lambda r: r["video"]["watched"].update(longest_still_ms=11500)),
    "a video nobody watched": ({"V-REPETITION"}, lambda r: r["video"].pop("watched")),
    "too loud": ({"T-LOUDNESS"}, lambda r: r["video"]["validation"]["loudness"].update(within_target=False))}


@pytest.mark.parametrize("damage", FILM_DAMAGE)
def test_one_broken_part_blocks_the_whole_video(film, damage):
    b, good, _w, _c = film
    checks, breaks = FILM_DAMAGE[damage]
    res = copy.deepcopy(good)
    breaks(res)
    rep = _report(b, res)
    assert checks <= _ids(rep.blocking_defects), (damage, rep.blocking_defects)
    assert rep.verdict == "HELD" and rep.score <= qc.BLOCKED_SCORE


def test_a_spoken_figure_without_evidence_and_the_wrong_spoken_language_block(film):
    b, res, _w, _c = film
    u = b.units[2]
    for words, check in (("This fund returned 41% last year.", "F-SPOKEN"), (HINDI.key_message, "L-SPOKEN")):
        other = b.model_copy(update={"units": (*b.units[:2], u.model_copy(update={"narration": words}), *b.units[3:])})
        assert check in _ids(_report(other, res).blocking_defects)


def test_older_reports_keep_their_digest(design):
    b, res = design
    rep = _report(b, res)
    old = rep.model_dump(mode="json", exclude=qc._SINCE_V2 | {"report_sha256"}) | {"rubric_version": "op16.v1"}
    want = hashlib.sha256(qc.json.dumps(old, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert qc.report_digest(qc.CreativeQcReport.model_validate(old)) == want


# ---- external review -------------------------------------------------------------------------------------------------
class Eye:
    name, synthetic = "test-reviewer", True

    def __init__(self, *findings, error=None):
        self.findings, self.error = findings, error

    def review(self, brief, production):
        if self.error:
            raise self.error
        return self.findings


def test_an_external_review_can_only_add_defects(design):
    b, good = design
    clear = copy.deepcopy(good)
    clear["rights"].update(not_cleared=[], inputs=[{**i, "cleared": True} for i in clear["rights"]["inputs"]])
    fine = _report(b, clear, reviewer=Eye())
    assert fine.verdict == "QC_PASSED_PENDING_HUMAN_REVIEW" and fine.external_review.findings == 0
    odd = qm.ReviewFinding(target=clear["pages"][0]["page_id"], severity="major", component="artwork",
                           detail="the jar has two lids")
    seen = _report(b, clear, reviewer=Eye(odd))
    assert seen.verdict == "HELD" and seen.score <= qc.BLOCKED_SCORE and seen.blocking_defects[0].needs == "new_asset"
    broken = copy.deepcopy(clear)
    _contrast(broken)
    assert _report(b, broken, reviewer=Eye()).verdict != "QC_PASSED_PENDING_HUMAN_REVIEW"  # praise clears nothing
    lost = _report(b, clear, reviewer=Eye(error=RuntimeError("offline")))
    assert lost.external_review.status == "failed" and lost.verdict == fine.verdict
    with pytest.raises(ValueError):
        qm.ReviewFinding(severity="info", component="artwork", detail="lovely")


# ---- repair that would cost money ------------------------------------------------------------------------------------
def test_a_repair_asks_for_a_new_asset_instead_of_buying_it(design, film):
    b, good = design
    res = copy.deepcopy(good)
    for i in (1, 2, 3):
        res["artwork"]["units"][i]["detail"] = 0.0
        res["artwork"]["units"][i]["asset_sha256"] = str(i) * 64
    rep = _report(b, res)
    asks, refused = repair.asset_requests(b, res, rep)
    assert len(asks) == 2 and asks[0].status == "REQUESTED_NOT_AUTHORIZED"  # three are empty, two may be asked for
    assert refused == (f"V-BLANK:{b.units[3].unit_id}",)
    assert asks[0].need.role == "artwork" and asks[0].need.unit_id == b.units[1].unit_id
    assert asks[0].need.need_id == f"art:{b.units[1].unit_id}_r1" and "empty field" in asks[0].need.text
    assert repair.asset_requests(b, res, rep, prior_requests=repair.MAX_NEW_ASSETS)[0] == ()
    assert repair.asset_requests(b, {**res, "provider_inputs": []}, rep) == ((), ())  # a draft is no repair
    # another view of the same picture is free: it is tried before a new one is asked for
    dim = copy.deepcopy(good)
    _contrast(dim)
    r2 = _report(b, dim)
    cid = next(d.check_id for d in r2.blocking_defects)
    assert repair.asset_requests(b, dim, r2) == ((), ())
    plan = repair.plan(b, dim, r2, attempt=1, history=[])
    off = plan.render["overrides"]
    assert off[b.units[1].unit_id] == {"words_off": True} and plan.strategy == "component"  # the words leave the picture first
    then = repair.plan(b, dim, r2, attempt=2, history=[{"actions": [{"checks": [cid]}]}], overrides=off)
    assert then.render["overrides"][b.units[1].unit_id]["art_seed"] == 2  # ... then another view of it
    assert repair.asset_requests(b, dim, r2, history=[{"actions": [{"checks": [cid]}]}])[0][0].checks == (cid,)
    # one scene without its voice: exactly that recording, with the same words
    fb, fres, _w, _c = film
    mute = copy.deepcopy(fres)
    gone = _voice(mute)["sources"].pop(1)["unit_id"]
    (ask,), none = repair.asset_requests(fb, mute, _report(fb, mute))
    assert (ask.need.role, ask.need.unit_id, none) == ("narration", gone, ())
    assert ask.need.text == B.timed_text(next(u for u in fb.units if u.unit_id == gone), True)


def test_the_repair_run_stops_with_the_request_and_sends_nothing(design):
    b, good = design
    res = copy.deepcopy(good)
    res["rights"].update(not_cleared=[], inputs=[{**i, "cleared": True} for i in res["rights"]["inputs"]])
    _contrast(res)
    tries = []
    out = repair.run(b, res, _report(b, res), evaluate=lambda p, n: _report(b, p, attempt=n),
                     render=lambda kw, n: tries.append(kw) or res)  # no view of this picture helps
    assert len(tries) == repair.MAX_ATTEMPTS and out.final.verdict == "HELD"
    assert len(out.asset_requests) == 1 and out.max_new_assets == 2
    assert out.final.reasons[-1].startswith("NEW_ASSET_NEEDED: 1 new provider asset(s) requested, not generated")
