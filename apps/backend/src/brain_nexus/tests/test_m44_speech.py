"""Mission 44 (operator OP-11, beyond RC4): when words are spoken, and the captions made from it.

The recordings are locally made test fixtures (``m44_media``), never provider output.
"""

from __future__ import annotations

import pytest

from brain_nexus.media import subtitles
from brain_nexus.media.creative import qc_media as qm
from brain_nexus.media.creative import speech as SP
from brain_nexus.media.creative.language import visible_len
from brain_nexus.tests import m44_media as M
from brain_nexus.tests.m44_copy import HINDI

EN = ("Prices rise a little every year. Over twenty years, that adds up: the same money buys less. "
      "A balance can stay the same, while what it buys falls. Plan for what your money needs to buy.")
HI = f"{HINDI.hook} {HINDI.key_message} {HINDI.points[0]} {HINDI.takeaway}"


@pytest.mark.parametrize("text", [EN, HI], ids=["english", "hindi"])
def test_words_are_found_from_the_pauses_of_a_recording(tmp_path, text):
    wav, truth = M.speech(text, seed=3)
    p = tmp_path / "s.wav"
    p.write_bytes(wav)
    heard = SP.listen(p)
    assert not heard.silent and heard.pauses
    got = SP.align(text, heard)
    assert [w.text for w in got] == text.split()
    off = sorted(abs(a.start_ms - b[1]) for a, b in zip(got, truth, strict=True))
    assert off[len(off) // 2] <= 120 and off[-1] <= 450, off[-5:]
    starts = [i for i, w in enumerate(text.split()) if i == 0 or text.split()[i - 1][-1] in ".?!।"]
    assert max(abs(got[i].start_ms - truth[i][1]) for i in starts) <= 60  # sentence starts carry the captions


def test_a_silent_recording_is_noticed(tmp_path):
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\0\0" * 48000)
    p = tmp_path / "q.wav"
    p.write_bytes(buf.getvalue())
    assert SP.listen(p).silent


def test_provider_times_win_and_disagreement_is_measured():
    text = "Prices rise a little every year."
    given = [("Prices", 100, 400), ("rise", 420, 600), ("a", 610, 640), ("lit", 650, 700), ("tle", 700, 800),
             ("every", 820, 1000), ("year.", 1010, 1300)]  # the provider split a word
    words, agreement = SP.from_provider(text, given)
    assert [w.text for w in words] == text.split() and agreement == 1.0
    assert (words[3].start_ms, words[3].end_ms) == (650, 800)
    _w, other = SP.from_provider("Completely different words were said here today", given)
    assert other < 0.5


@pytest.mark.parametrize("text", [EN, HI], ids=["english", "hindi"])
def test_captions_follow_the_words_and_stay_readable(text):
    _wav, truth = M.speech(text, seed=5)
    cues = subtitles.cues_from_words(truth)
    assert " ".join(" ".join(c.lines) for c in cues) == text
    starts = {t[1] for t in truth}
    for a, b in zip(cues, [*cues[1:], None], strict=True):
        assert a.start_ms in starts and len(a.lines) <= 2
        assert all(visible_len(x) <= 42 for x in a.lines)
        assert b is None or a.end_ms <= b.start_ms
        assert not any(w[-1] in ".?!।" for w in " ".join(a.lines).split()[:-1])  # one sentence per cue
    srt = subtitles.render_srt(cues)
    assert qm.caption_drift(srt, [{"words": truth}]) == (0, "")


@pytest.mark.parametrize("wps", [2.5, 2.6])
def test_captions_of_fast_speech_borrow_time_and_stay_with_the_voice(wps):
    """A line spoken faster than it can be read gets the pause beside it or a moment from its neighbour."""
    text = ("Myth: Owning more funds means you are diversified. Fact: Funds that hold the same stocks move together; real "
            "diversification means different kinds of assets. Overlap concentrates risk even across many funds.")
    _wav, truth = M.speech(text, seed=5, wps=wps)
    cues = subtitles.cues_from_words(truth)
    assert not [e for e in subtitles.validate_cues(cues) if "reading speed" in e or "overlaps" in e]
    drift, trouble = qm.caption_drift(subtitles.render_srt(cues), [{"words": truth}])
    assert drift <= subtitles.HOLD_MS <= qm.MAX_DRIFT_MS and not trouble


def test_caption_drift_and_changed_words_are_seen():
    _wav, truth = M.speech(EN, seed=5)
    cues = subtitles.cues_from_words(truth)
    late = subtitles.render_srt([c.model_copy(update={"start_ms": c.start_ms + 900, "end_ms": c.end_ms + 900}) for c in cues])
    assert qm.caption_drift(late, [{"words": truth}])[0] == 900
    assert "differ" in qm.caption_drift(subtitles.render_srt(cues).replace("twenty", "thirty"), [{"words": truth}])[1]
    assert "no caption" in qm.caption_drift(subtitles.render_srt(cues[:-1]), [{"words": truth}])[1]


@pytest.mark.parametrize("frame", [(1080, 1920), (1920, 1080)], ids=["short", "wide"])
def test_burned_in_captions_never_join_two_sentences(frame):
    from brain_nexus.media.composer import captions

    _wav, truth = M.speech(EN, seed=5)
    band = captions.band(frame, {"top_px": 60, "bottom_px": 60, "left_px": 60, "right_px": 60})
    parts = captions.split(subtitles.cues_from_words(truth), band, captions.font_for("b"), timed=truth)
    assert " ".join(" ".join(p.lines) for p in parts) == EN
    for p in parts:
        words = " ".join(p.lines).split()
        assert not any(w[-1] in ".?!" for w in words[:-1])
        assert p.start_ms in {t[1] for t in truth}  # it appears with its first word
    assert all(a.end_ms <= b.start_ms for a, b in zip(parts, parts[1:], strict=False))


@pytest.mark.parametrize("face", [(224, 172, 140), (196, 142, 108), (141, 85, 54), (92, 58, 40)])
@pytest.mark.parametrize("room", [(40, 60, 58), (235, 230, 222), (200, 170, 130), (20, 22, 30)])
def test_a_low_head_is_moved_up_whatever_the_face_and_the_room(face, room):
    """A mouth behind the words is the first thing a viewer notices. The hair may be as dark as the room."""
    import io

    from PIL import Image, ImageDraw

    from brain_nexus.media.creative import motion as MO

    for top in (0.05, 0.2, 0.3):
        im = Image.new("RGB", (540, 960), room)
        d, y = ImageDraw.Draw(im), top * 960
        d.ellipse((170, y, 370, y + 260), fill=(30, 22, 20))
        d.ellipse((185, y + 55, 355, y + 300), fill=face)
        d.rectangle((60, y + 340, 480, 960), fill=(38, 58, 92))
        b = io.BytesIO()
        im.save(b, "PNG")
        want = max(0.0, min(0.12, (top - MO.HEAD_TOP) / (1 - top)))
        assert abs(MO.head_lift(b.getvalue()) - want) <= 0.035
    wide = io.BytesIO()
    Image.new("RGB", (960, 540), room).save(wide, "PNG")
    assert MO.head_lift(wide.getvalue()) == 0.0


@pytest.mark.parametrize("language,line", [("en", "Start with an amount you can keep"),
                                           ("hi", "पहले लक्ष्य और समय तय करें")])
def test_captions_are_drawn_at_the_size_that_was_measured(tmp_path, language, line):
    """The renderer sizes a font by its own line metrics: Hindi captions once came out at two thirds of their size."""
    import io
    import subprocess

    from PIL import Image, ImageFont

    from brain_nexus.media.composer import captions as cap
    from brain_nexus.media.render import engine

    exe = engine.ffmpeg_path()
    if exe is None:
        pytest.skip("FFmpeg is needed")
    font = cap.font_for(None, language)
    b = cap.Band(x=40, y=400, w=1000, h=152, font_px=46, lines=2, reserve_px=0)
    want = ImageFont.truetype(io.BytesIO(font.data), 46).getlength(line)
    (tmp_path / "fonts").mkdir()
    (tmp_path / "fonts" / font.file).write_bytes(font.data)
    doc = cap.ass([cap.Part(0, 2000, (line, line), round(want))], b, (1080, 960), font)
    (tmp_path / "s.ass").write_text(doc, encoding="utf-8")
    subprocess.run([exe, "-v", "error", "-f", "lavfi", "-i", "color=black:s=1080x960:d=1", "-vf",
                    "subtitles=s.ass:fontsdir=fonts", "-frames:v", "1", "f.png"], cwd=tmp_path, check=True, timeout=60)
    im = Image.open(tmp_path / "f.png").convert("L").point(lambda v: 255 if v > 170 else 0)
    x0, y0, x1, y1 = im.getbbox()
    # joined Devanagari letters are narrower than the single ones Pillow adds up without a shaping engine: the panel
    # may be a little too wide, never too narrow
    assert -want * (0.1 if language == "hi" else 0.04) <= (x1 - x0) - want <= want * 0.02
    assert b.y <= y0 and y1 <= b.y + b.h  # both lines stay inside the strip ...
    assert abs((y0 + y1) / 2 - (b.y + b.h / 2)) <= 8  # ... and stand in its middle


@pytest.mark.parametrize("at", [0.25, 0.5, 0.72])
def test_a_wide_presenter_clip_is_cut_around_the_face(tmp_path, at):
    """A 16:9 clip shown in a vertical frame: the part that is kept has the face in its middle third."""
    from brain_nexus.media.creative import motion as MO
    from brain_nexus.media.render import engine, video

    if engine.ffmpeg_path() is None:
        pytest.skip("FFmpeg is needed")
    p = tmp_path / "wide.mp4"
    p.write_bytes(M.head(None, tmp_path, size=(1280, 720), seconds=0.6, close=False, at=at))
    frame = video.poster_frame(p, at_ms=200, out_name="wide.png").read_bytes()
    assert abs(MO.face_centre(frame) - at) < 0.05
    x, y, w, h = MO.wide_view(frame, 1080, 1920)
    assert x >= 0 and y >= 0 and x + w <= 1.0001 and y + h <= 1.0001
    assert 1 / 3 < (at - x) / w < 2 / 3


@pytest.mark.parametrize("said", [
    (("Fit the pot to the balcony:", 0, 1570), ("The distance to the wall and the size of the pot together determine whether the planned garden gets enough light in autumn.", 2020, 8690)),
    (("The balcony and the planned herb garden are two different places.", 0, 3010), ("Save this for later.", 3440, 4370))], ids=["two parts", "two sentences"])
def test_a_passage_spoken_fast_can_still_be_read(said):
    """Too fast for one cue, not for the passage: its words are parted anew and a cue takes a moment from its neighbours."""
    words = []
    for text, a, b in said:
        t, per = 500.0 + a, (b - a) / len(text)
        for w in text.split():
            words.append((w, round(t), round(t + per * len(w))))
            t += per * (len(w) + 1)
    got = subtitles.cues_from_words(words)
    assert not [e for e in subtitles.validate_cues(got) if "reading speed" in e or "overlaps" in e], got
    assert " ".join(x for c in got for x in c.lines) == " ".join(t for t, _a, _b in said)
    assert not any(w[-1] == "." for c in got for w in " ".join(c.lines).split()[:-1])  # one sentence per cue
    assert all(min(abs(c.start_ms - w[1]) for w in words) <= subtitles.HOLD_MS for c in got)


# (letters, mark, start, end) of a passage as it was measured
FULL_SCENE = [(5, "", 0, 392), (4, "", 393, 720), (2, "", 720, 916), (8, ":", 916, 1570), (3, "", 2020, 2216), (8, "", 2217, 2658), (2, "", 2658, 2805),
              (3, "", 2805, 3001), (4, "", 3001, 3246), (3, "", 3247, 3442), (3, "", 3443, 3638), (4, "", 3639, 3884), (2, "", 3884, 4031), (3, "", 4031, 4227),
              (5, "", 4227, 4521), (8, "", 4522, 4963), (9, "", 4963, 5453), (7, "", 5454, 5845), (3, "", 5846, 6042), (7, "", 6042, 6434), (4, "", 6434, 6679),
              (4, "", 6680, 6924), (3, "", 6925, 7121), (6, "", 7121, 7464), (8, "", 7464, 7905), (6, "", 7906, 8249), (7, ".", 8249, 8690)]


def test_captions_of_a_full_scene_stay_inside_it_and_can_still_be_read():
    words = [("x" * n + mark, 15454 + a, 15454 + b) for n, mark, a, b in FULL_SCENE]
    got = subtitles.cues_from_words(words, (15234, 24567))
    assert not subtitles.validate_cues(got) and got[0].start_ms >= 15234 and got[-1].end_ms <= 24567
    assert all(min(abs(c.start_ms - w[1]) for w in words) <= subtitles.HOLD_MS for c in got)
    assert subtitles.cues_from_words(words[-1:], (24000, 24200))[0].end_ms <= 24200  # too little time is no reason to leave the scene
