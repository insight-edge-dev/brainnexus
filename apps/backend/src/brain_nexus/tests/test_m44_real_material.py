"""Mission 44 (operator OP-16, beyond RC4): material as services really deliver it.

Presenter clips in both formats with the person somewhere in the frame, B-roll and motion-graphics clips with their own
length, frame rate, format and sound, very bright and very dark pictures, letter times of a speech service; and the
proof in the finished file: lips and sound together, and an inspection a person can judge the file with. All media are
plain local fixtures (``m44_media``), never real AI output; no provider is called.
"""

from __future__ import annotations

import io
import json

import pytest

from brain_nexus.media.creative import avsync as AV
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import head as HD
from brain_nexus.media.creative import inspect_file as I
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import speech as SP
from brain_nexus.media.creative.asset_plan import CLIP_S, plan_assets
from brain_nexus.media.render import engine
from brain_nexus.tests import m44_media as M
from brain_nexus.tests.test_m41_lc_produce import BR, T, _ctx
from brain_nexus.tests.test_m44_media_quality import SUBJECTS, _brief, _own_faults, _put, _report

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="FFmpeg is needed")
needs_render = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                  reason="Node.js with Playwright/Chromium and FFmpeg are needed")
WORDS = "One short sentence that is long enough to see a mouth move, and then another one follows here."


# ---- what the services say --------------------------------------------------------------------------------------------
def _letters(text, step=0.05):
    return {"characters": list(text), "character_start_times_seconds": [round(i * step, 3) for i in range(len(text))],
            "character_end_times_seconds": [round((i + 1) * step, 3) for i in range(len(text))]}


def test_letter_times_become_the_words_of_the_script():
    text = "Save ₹5,000 a month.  महंगाई 6% है।"
    got = SP.from_alignment({"alignment": _letters(text), "normalized_alignment": _letters("Save five thousand rupees")})
    assert [w for w, _a, _z in got] == text.split()
    assert got[1] == ("₹5,000", 250, 550)
    words, agree = SP.from_provider(text, list(got))
    assert agree == 1.0 and [w.text for w in words] == text.split()
    assert SP.from_alignment({}) == () == SP.from_alignment({"alignment": {"characters": ["a"]}})


# ---- clips in the plan ------------------------------------------------------------------------------------------------
def test_clips_are_ordered_only_when_asked_for_and_are_never_required():
    b = _brief("faceless_short", "Inflation and your savings", "youtube", units=4)
    assert not [n for n in plan_assets(b, max_images=9) if n.role == "b_roll"]
    got = [n for n in plan_assets(b, max_images=9, max_clips=2) if n.role == "b_roll"]
    assert len(got) == 2 and all(not n.required and n.max_seconds == CLIP_S and n.need_id == f"roll:{n.unit_id}" for n in got)
    assert all("no text" in n.text for n in got)


def _say(u, wps=2.6):
    return D.estimated(B.timed_text(u, True), len(B.timed_text(u, True).split()) / wps)


@pytest.mark.parametrize("clip_s", (2.0, 5.0, 30.0))
def test_a_clip_is_shown_once_and_never_longer_than_it_is(clip_s):
    b = _brief("faceless_short", "Inflation and your savings", "youtube", units=4)
    for u in b.units:
        say = _say(u)
        length = say[-1].end_s + 0.4
        shots = D.direct(u, length, say, D.Has(picture=True, clip_s=clip_s))
        mine = [s for s in shots if s.kind == "clip"]
        ends = [s.from_s + min(clip_s, s.seconds) for s in mine]
        assert all(s.seconds <= (clip_s - s.from_s) * D.SLOWER + 0.01 for s in mine), (clip_s, shots)
        assert all(b_.from_s >= e - 0.01 for b_, e in zip(mine[1:], ends, strict=False))
        assert mine, (u.role, [s.kind for s in shots])  # what was ordered is shown
        assert shots[0].start_s == 0 and abs(shots[-1].end_s - length) < 0.01
        assert all(abs(x.end_s - y.start_s) < 0.01 for x, y in zip(shots, shots[1:], strict=False))


# ---- the head, wherever it is ------------------------------------------------------------------------------------------
@needs_ffmpeg
@pytest.mark.parametrize("size,at", (((540, 960), 0.5), ((540, 960), 0.4), ((1280, 720), 0.34), ((1280, 720), 0.66)))
def test_the_head_is_measured_and_stays_whole_in_every_framing(tmp_path, size, at):
    wav, _ = M.speech(WORDS, seed=1)
    p = tmp_path / "p.mp4"
    p.write_bytes(M.head(wav, tmp_path / "fx", size=size, at=at, close=False))
    h = HD.find(p, tmp_path)
    assert h.how != "assumed" and abs(h.cx - at) < 0.05, h
    q = min(size[0], size[1] * 0.6) * 0.27  # half the head as it was drawn
    top, chin = (size[1] * 0.33 - q * 0.75) / size[1], (size[1] * 0.33 + q * 0.65) / size[1]
    assert h.y < top + 0.05 and h.chin > chin - 0.06, (h, top, chin)
    for frame in ((1080, 1920), (1920, 1080)):
        for close in (False, True):
            x, y, w, k = HD.view(h, size, frame, close=close)
            assert x <= h.x and x + w >= h.x + h.w and y <= max(0.0, h.y) and y + k >= h.chin, (frame, close)


# ---- lips and sound -----------------------------------------------------------------------------------------------------
@needs_ffmpeg
def test_a_shift_of_sound_or_picture_is_found_in_the_file(tmp_path):
    wav, _ = M.speech(WORDS, seed=1)
    clip, final = tmp_path / "clip.mp4", tmp_path / "final.mp4"
    clip.write_bytes(M.head(wav, tmp_path / "fx", close=False))
    h = HD.find(clip, tmp_path)
    v = HD.view(h, (540, 960), (1080, 1920))
    f = HD.on_page(h, v, (0, 0, 1080, 1920))
    face = (f["x"] / 1080, f["y"] / 1920, f["w"] / 1080, f["h"] / 1920)
    for late, picture in ((0, 0), (160, 0), (0, 100), (200, 200)):
        engine.run_ffmpeg(["-y", "-i", clip.name, "-filter_complex",
                           f"color=c=gray:s=540x960:r=30:d={2 + picture / 1000}[g];[0:v]trim=start=1:end=5,setpts=PTS-STARTPTS,fps=30,"
                           f"crop=iw*{v[2]}:ih*{v[3]}:iw*{v[0]}:ih*{v[1]},scale=540:960,setsar=1[c];[g][c]concat=n=2:v=1[v];"
                           f"[0:a]atrim=start=1:end=5,asetpts=PTS-STARTPTS,aresample=48000,adelay={2000 + late}:all=1[s];"
                           "anoisesrc=a=0.004:r=48000:d=6[n];[s][n]amix=inputs=2:normalize=0,aresample=48000[a]", "-map", "[v]", "-map", "[a]",
                           "-c:v", engine.h264_encoder(), "-c:a", "aac", final.name], cwd=tmp_path)
        got = AV.measure(clip, final, tmp_path, clip_from_s=1.0, final_from_s=2.0, length_s=3.6, view=v, face=face)
        assert abs(got["sound_ms"] - late) <= 12 and abs(got["picture_ms"] - picture) <= 34, got
        assert AV.verdict([got])[0] is (abs(late - picture) <= AV.LIMIT_MS)
    still = AV.verdict([{"lips_ms": None}])
    assert still[0] is False and "watch it" in still[1]


# ---- one piece from such material -----------------------------------------------------------------------------------------
def _moving(tmp, name, png, *, seconds, fps, size, loud=False):
    """A picture that drifts, as a clip; ``loud``: with a tone of its own, which must not be heard."""
    (tmp / f"{name}.png").write_bytes(png)
    snd = ["-f", "lavfi", "-i", f"sine=frequency=880:duration={seconds}"] if loud else []
    engine.run_ffmpeg(["-y", "-loop", "1", "-framerate", str(fps), "-t", str(seconds), "-i", f"{name}.png", *snd, "-vf",
                       f"crop=iw*0.8:ih*0.8:iw*0.2*t/{seconds}:ih*0.1,scale={size[0]}:{size[1]},format=yuv420p", "-c:v",
                       engine.h264_encoder(), *(["-c:a", "aac", "-shortest"] if loud else []), f"{name}.mp4"], cwd=tmp)
    return (tmp / f"{name}.mp4").read_bytes()


def _light(png, how):
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    im = im.point(lambda v: 200 + v * 55 // 255) if how == "bright" else im.point(lambda v: v * 50 // 255)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    """A hybrid Short: a landscape presenter off the middle, a short landscape B-roll clip with its own loud sound, a
    square motion-graphics clip, one nearly white and one nearly black picture, and letter times for the voice."""
    tmp = tmp_path_factory.mktemp("mixed")
    ctx = _ctx(tmp)
    b = _brief("hybrid_short", "Inflation and your savings", "youtube", units=4)
    told = [u for u in b.units if not u.presenter]
    given = []
    for i, n in enumerate(x for x in plan_assets(b, max_images=99) if x.role == "artwork"):
        png = M.photo(i + 1, (1024, 1536), subject=SUBJECTS[i % 4], base=0.45 if "upper third" in n.text else 0.84)
        given.append(_put(ctx, "artwork", _light(png, ("bright", "dark")[i % 2]) if i < 2 else png, n.unit_id))
    for i, u in enumerate(b.units):
        wav, words = M.speech(B.timed_text(u, True), seed=i + 1)
        if u.presenter:
            given.append(_put(ctx, "presenter", M.head(wav, tmp / "fx", name=u.unit_id, size=(1280, 720), at=0.4, close=False),
                              u.unit_id))
        else:
            given.append(_put(ctx, "narration", wav, u.unit_id, words=tuple(words)))
    given.append(_put(ctx, "b_roll", _moving(tmp, "roll", M.photo(21, (1536, 1024), subject="plant"), seconds=2.6, fps=25,
                                             size=(1280, 720), loud=True), told[0].unit_id))
    given.append(_put(ctx, "motion", _moving(tmp, "graphic", M.photo(22, (1024, 1024), subject="blocks"), seconds=6, fps=50,
                                             size=(1080, 1080)), told[-1].unit_id))
    res = P.produce_brief(ctx, b, provider_inputs=given, scale=2)
    sha = next(a["asset_sha256"] for a in res["assets"] if a["role"] == "video")
    (tmp / "good.mp4").write_bytes(ctx.store.get(T, BR, sha))
    return b, res, ctx, tmp


def _shots(res):
    return [(sc["unit_id"], s) for sc in res["video"]["scenes"] for s in sc["shots"]]


@needs_render
def test_a_piece_from_mixed_material_has_no_fault_of_its_own(mixed):
    b, res, _ctx_, _tmp = mixed
    rep = _report(b, res)
    assert _own_faults(rep) == {"T-SCALE"}, [  # half size: a preview
        (d.check_id, d.detail) for d in rep.blocking_defects]
    kinds = {s["kind"] for _u, s in _shots(res)}
    assert {"clip", "motion"} <= kinds and kinds & D.FACE
    assert all(s["clip_frozen_ms"] <= 400 for _u, s in _shots(res))
    heads = [s["head"] for _u, s in _shots(res) if s["head"]]
    assert heads and all(h["how"] == "motion" for h in heads)


@needs_render
def test_lips_and_sound_are_together_in_the_finished_file_and_a_shift_blocks(mixed):
    b, res, ctx, tmp = mixed
    lips = res["video"]["lip_sync"]
    assert len(lips) == sum(u.presenter for u in b.units)
    assert all(x["lips_ms"] is not None and abs(x["lips_ms"]) <= AV.LIMIT_MS for x in lips), lips
    assert next(c for c in _report(b, res).checks if c.check_id == "T-LIPSYNC").passed
    good, late = tmp / "good.mp4", tmp / "late.mp4"
    engine.run_ffmpeg(["-y", "-i", good.name, "-af", "adelay=200:all=1", "-c:v", "copy", "-c:a", "aac", late.name], cwd=tmp)
    found = ED.lip_sync(ctx, late, res["video"]["scenes"], tmp)
    assert all(150 <= x["lips_ms"] <= 250 for x in found), found
    bad = {**res, "video": {**res["video"], "lip_sync": found}}
    assert "T-LIPSYNC" in {d.check_id for d in _report(b, bad).blocking_defects}


@needs_render
def test_the_sound_of_a_clip_is_not_heard(mixed):
    _b, res, _c, tmp = mixed
    at = next(s["start_ms"] for _u, s in _shots(res) if s["kind"] == "clip") / 1000

    def level(name, where):
        err = engine.run_ffmpeg(["-loglevel", "info", "-ss", f"{where[0]}", "-t", f"{where[1]}", "-i", name, "-vn", "-af",
                                 "bandpass=f=880:width_type=h:w=12,volumedetect", "-f", "null", "-"], cwd=tmp)
        return float(err.split("mean_volume:")[1].split("dB")[0])
    assert level("good.mp4", (at, 1.5)) < level("roll.mp4", (0, 1.5)) - 12


# ---- the inspection -----------------------------------------------------------------------------------------------------
@needs_render
def test_the_inspection_shows_every_second_and_names_what_is_wrong(mixed):
    _b, res, _c, tmp = mixed
    good = tmp / "good.mp4"
    r = I.inspect(good, tmp / "look", production=res)
    assert not [p for p in r["problems"] if p["what"] not in ("still", "variety")], r["problems"]
    assert r["speech_share"] > 0.5 and r["captions"] and r["human_review"] == "REQUIRED"
    assert all((tmp / "look" / n).stat().st_size > 5000 for n in r["look_at"])
    assert json.loads((tmp / "look" / "report.json").read_text(encoding="utf-8"))["duration_ms"] == r["duration_ms"]
    # black picture, silence, and the captions of another cut
    engine.run_ffmpeg(["-y", "-i", good.name, "-vf", "drawbox=c=black:t=fill:enable='between(t,3,4.5)'", "-af",
                       "volume=0:enable='between(t,6,9)'", "-c:v", engine.h264_encoder(), "-c:a", "aac", "bad.mp4"], cwd=tmp)
    late = "\n\n".join(f"{i}\n{_clock(a + 900)} --> {_clock(z + 900)}\n{t}" for i, (a, z, t) in enumerate(
        I.read_srt(res["video"]["srt"]), 1))
    bad = I.inspect(tmp / "bad.mp4", tmp / "look2", production=res, srt=late)
    what = {p["what"]: p for p in bad["problems"]}
    assert {"black", "silence", "caption"} <= set(what), what
    assert abs(what["black"]["at_ms"] - 3000) < 200


def _clock(ms):
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def test_the_command_refuses_a_file_without_a_picture(tmp_path):
    if engine.ffmpeg_path() is None:
        pytest.skip("FFmpeg is needed")
    p = tmp_path / "a.wav"
    p.write_bytes(M.speech("Only a voice.", seed=1)[0])
    with pytest.raises(ValueError, match="no picture"):
        I.inspect(p, tmp_path / "out")
