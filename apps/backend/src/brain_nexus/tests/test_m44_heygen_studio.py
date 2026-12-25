"""Mission 44 (operator OP-11, beyond RC4): HeyGen Video 1, HyperFrames and HeyGen speech against the documented request
and answer shapes (documentation read 2026-12-25). Scripted in-process transport: no network, no key, no spend.

A pass proves that we send and read what the documentation describes. It does not prove that HeyGen accepts it."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile

import pytest
from pydantic import ValidationError

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.adapters import heygen_studio as st
from brain_nexus.connectors.adapters.heygen_adapter import HeyGenAdapter, HeyGenClient, HttpResponse, heygen_config_from
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, MediaKind, Operation, ProviderRequest
from brain_nexus.media import clip_tasks as ct
from brain_nexus.tests.media_b6_fixtures import wav_bytes
from brain_nexus.tests.test_heygen_adapter import (  # noqa: F401 - fixture
    DL, DOWNLOAD, ENV, MP4, Clock, FakeTransport, _no_network, config, err, expect, ok, run)

PINS = {st.VIDEO_1: "768p", st.HYPERFRAMES: "1080p"}
ABOUT = {"tenant_id": "t1", "brand_id": "b1", "correlation_id": "c1", "run_id": "gen-x"}
STORY = ct.MotionStory(title="What a loss really costs", source="Source: approved dataset, 2026-12-01",
                       disclaimer="For education only. Not investment advice.",
                       evidence=("A loss of 50% needs a gain of 100% to recover. Dataset of 2026-12-01.",),
                       scenes=(ct.MotionScene(heading="You lose half", figure="50%", text="The account is cut in two."),
                               ct.MotionScene(heading="You must double it", figure="100%"),
                               ct.MotionScene(heading="Protect the capital first")))


def motion(**kw) -> ct.ClipNeed:
    return ct.ClipNeed(**{"need_id": "motion:loss", "role": "motion", "text": "Loss and recovery", "seconds": 30,
                          "story": STORY, "language": "en", **kw})


def roll(**kw) -> ct.ClipNeed:
    return ct.ClipNeed(**{"need_id": "roll:desk", "role": "b_roll", "text": "A quiet desk at sunrise, slow push in",
                          "seconds": 15, **kw})


def adapter(routes, *, source=None, pins=PINS):
    clk, t = Clock(), FakeTransport(routes)
    c = config(engine_resolutions=pins, billing_increment_s=1)
    return HeyGenAdapter(c, client=HeyGenClient(c, transport=t, environ=ENV), sleeper=clk.sleep, clock=clk,
                         audio_source=source), t


def request(n: ct.ClipNeed, model: str) -> tuple[ProviderRequest, ct.Composition | None]:
    p, comp = ct.prepare_clip(n, increment=1, **ABOUT)
    assert p.status == "PREPARED", p.reason
    return p.request.model_copy(update={"model_id": model}), comp


def finished(name: str, seconds: float) -> HttpResponse:
    return ok({"data": {name: "job1", "status": "completed", "video_url": DL, "duration": seconds}})


# ---- HeyGen Video 1 --------------------------------------------------------------------------------------------------
def test_a_generated_scene_is_ordered_as_documented_and_read_by_its_id():
    r, _ = request(roll(), st.VIDEO_1)
    assert gp.video_request_problem(r) is None and r.max_output_units == 16
    a, t = adapter({("POST", "/v3/models/videos"): [ok({"data": {"video_id": "job1", "status": "pending"}})],
                    ("GET", "/v3/models/videos/job1"): [ok({"data": {"id": "job1", "status": "processing"}}),
                                                        finished("id", 15.04)],
                    ("GET", "files2.heygen.ai"): [DOWNLOAD]})
    out = run(a, r)
    post = [c for c in t.calls if c["method"] == "POST"]
    assert len(post) == 1 and post[0]["url"].endswith("/v3/models/videos")
    assert post[0]["headers"]["Idempotency-Key"] == r.idempotency_key
    b = post[0]["body"]
    assert {k: b[k] for k in ("model", "mode", "resolution", "duration", "aspect_ratio", "prompt_enhancement")} == {
        "model": "heygen-video-1", "mode": "text_to_video", "resolution": "768p", "duration": 15, "aspect_ratio": "9:16",
        "prompt_enhancement": "quality"}
    assert "No text, no numbers, no logos" in b["prompt"] and set(b) <= {
        "model", "mode", "prompt", "prompt_enhancement", "resolution", "duration", "aspect_ratio", "callback_id", "seed"}
    assert out.asset.kind is MediaKind.VIDEO and out.asset.model_id == "heygen-video-1" and out.usage.output_units == 16
    assert out.provider_request_ref == "job1" and not out.synthetic


def test_scene_length_and_resolution_are_bounded_before_anything_is_sent():
    assert ct.prepare_clip(roll(seconds=20), increment=1, **ABOUT)[0].reason.startswith("CLIP_LENGTH")
    r, _ = request(roll(), st.VIDEO_1)
    long = r.model_copy(update={"options": {**r.options, "seconds": 30, "max_duration_s": 31}})  # the dearer long rate
    assert "5..15" in gp.video_request_problem(long)
    a, t = adapter({}, pins={})
    expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, r)     # no owner-verified resolution
    a, t2 = adapter({})
    expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, long)
    assert t.calls == t2.calls == []
    with pytest.raises(ValueError):
        heygen_config_from({"providers": {"heygen": {"enabled": True, "engine_resolutions": {st.VIDEO_1: "4k"}}}})


def test_failures_of_a_generated_scene_keep_the_charge_rules():
    r, _ = request(roll(), st.VIDEO_1)
    made = ok({"data": {"video_id": "job1", "status": "pending"}})
    a, _t = adapter({("POST", "/v3/models/videos"): [made], ("GET", "/v3/models/videos/job1"): [
        ok({"data": {"id": "job1", "status": "failed", "failure_code": "content_policy_violation"}})]})
    expect(a, ErrorKind.CONTENT_POLICY, ChargeStatus.NONE, r)
    a, t = adapter({("POST", "/v3/models/videos"): [made],
                    ("GET", "/v3/models/videos/job1"): [ok({"data": {"id": "job1", "status": "processing"}})]})
    e = expect(a, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, r, timeout=60.0)
    assert e.provider_request_ref == "job1" and sum(c["method"] == "POST" for c in t.calls) == 1
    a, _t = adapter({("POST", "/v3/models/videos"): [made], ("GET", "/v3/models/videos/job1"): [finished("id", 29.0)],
                     ("GET", "files2.heygen.ai"): [DOWNLOAD]})
    expect(a, ErrorKind.BUDGET_EXCEEDED, ChargeStatus.CONFIRMED, r)   # longer than reserved
    a, _t = adapter({("POST", "/v3/models/videos"): [err(402, "insufficient_credit")]})
    assert expect(a, ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE, r).retryable is False


# ---- HyperFrames -----------------------------------------------------------------------------------------------------
def test_our_own_page_is_rendered_with_typed_values():
    r, comp = request(motion(), st.HYPERFRAMES)
    assert gp.video_request_problem(r) is None and r.options["project_sha256"] == comp.sha256
    a, t = adapter({("POST", "/v3/hyperframes/renders"): [ok({"data": {"render_id": "job1", "status": "queued"}})],
                    ("GET", "/v3/hyperframes/renders/job1"): [ok({"data": {"render_id": "job1", "status": "rendering"}}),
                                                              finished("render_id", 30.0)],
                    ("GET", "files2.heygen.ai"): [DOWNLOAD]}, source=lambda sha: (comp.data, "application/zip"))
    out = run(a, r)
    b = next(c for c in t.calls if c["method"] == "POST")["body"]
    assert base64.b64decode(b["project"]["data"]) == comp.data and b["project"]["media_type"] == "application/zip"
    assert b["strict_variables"] is True and b["variables"]["figure_0"] == "50%" and b["variables"]["title"] == STORY.title
    assert (b["resolution"], b["fps"], b["aspect_ratio"], b["format"], b["composition"]) == (
        "1080p", 30, "9:16", "mp4", "index.html")
    assert "hyperframes-render" not in json.dumps({k: v for k, v in b.items() if k != "project"})  # our name, not theirs
    assert out.usage.output_units == 30 and out.asset.sha256 == hashlib.sha256(MP4).hexdigest()
    # other bytes than the checked project are never sent
    a, t = adapter({}, source=lambda sha: (comp.data + b"x", "application/zip"))
    expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, r)
    assert t.calls == []


def test_the_page_is_the_same_for_the_same_story_and_follows_the_format():
    one = ct.composition(STORY, aspect_ratio="9:16", seconds=30, accent="#27C2A0")
    assert one == ct.composition(STORY, aspect_ratio="9:16", seconds=30, accent="#27C2A0")
    assert one.sha256 != ct.composition(STORY, aspect_ratio="16:9", seconds=30, accent="#27C2A0").sha256
    z = zipfile.ZipFile(io.BytesIO(one.data))
    page = z.read("index.html").decode("utf-8")
    low = page.lower()
    for never in ("<script", "http://", "https://", "date.now", "math.random", "fetch(", "settimeout", "base64,", "javascript:"):
        assert never not in low, never
    assert 'data-composition-id="main"' in page and 'data-width="1080"' in page and 'data-duration="30"' in page
    # the scenes follow each other without a hole and end with the clip
    cut = [(float(a), float(d)) for a, d in re.findall(r'<section[^>]*data-start="([\d.]+)" data-duration="([\d.]+)"', page)]
    assert cut[0][0] == 0 and all(abs(a + d - b) < .011 for (a, d), (b, _e) in zip(cut, cut[1:]))
    assert abs(sum(cut[-1]) - 30) < .011
    assert all(n in page for n in ("50%", "100%", "Not investment advice", STORY.source))
    assert len([n for n in z.namelist() if n.endswith(".woff2")]) >= 1
    # words are data, never markup
    bad = STORY.model_copy(update={"title": '<script>alert(1)</script>"x'})
    page = zipfile.ZipFile(io.BytesIO(ct.composition(bad, aspect_ratio="1:1", seconds=10, accent="#27C2A0").data)
                           ).read("index.html").decode()
    assert "<script" not in page


def test_a_figure_that_is_not_in_the_evidence_stops_the_clip():
    wrong = STORY.model_copy(update={"scenes": (ct.MotionScene(heading="You lose half", figure="55%"), *STORY.scenes[1:])})
    p, comp = ct.prepare_clip(motion(story=wrong), increment=1, **ABOUT)
    assert p.status == "HELD" and "FIGURE_WITHOUT_EVIDENCE" in p.reason and "55%" in p.reason and comp is None
    text = STORY.model_copy(update={"scenes": (*STORY.scenes, ct.MotionScene(heading="After 7 bad days"))})
    assert ct.unproved(text) == ["7"]
    unit = STORY.model_copy(update={"scenes": (ct.MotionScene(heading="Half", figure="₹50"), STORY.scenes[1])})
    assert ct.unproved(unit) == ["₹50"]                                 # the number is known, its unit is not
    assert ct.numbers("₹1,20,000 और ५० %") == {"120000", "50"}
    with pytest.raises(ValidationError):                                # a figure names its source
        ct.MotionStory(title="No source", scenes=STORY.scenes, evidence=STORY.evidence)
    hindi = STORY.model_copy(update={"title": "नुकसान की असली कीमत"})
    assert "FONT_MISSING" in ct.prepare_clip(motion(story=hindi, language="hi"), increment=1, **ABOUT)[0].reason


def test_the_key_follows_the_content_and_not_the_billing_step():
    a, b = ct.prepare_clip(motion(), increment=1, **ABOUT)[0], ct.prepare_clip(motion(), increment=60, **ABOUT)[0]
    assert a.request.idempotency_key == b.request.idempotency_key
    assert (a.request.max_output_units, b.request.max_output_units) == (31, 60)
    assert ct.prepare_clip(motion(), increment=1, variant=1, **ABOUT)[0].request.idempotency_key != a.request.idempotency_key


# ---- HeyGen speech ---------------------------------------------------------------------------------------------------
def say(**kw) -> ProviderRequest:
    return ProviderRequest(**{**dict(
        idempotency_key="media:speech:" + "b" * 40, correlation_id="c", tenant_id="t1", brand_id="b1", provider_id="heygen",
        operation=Operation.SPEECH, model_id=st.VOICE_1, input_texts=("पहले नुकसान तय करें।",), max_output_units=20,
        options={"voice_id": "v_1", "language": "hi"}), **kw})


def test_speech_is_answered_at_once_and_an_unclear_answer_is_never_free():
    wav = wav_bytes(2.0)
    url = "https://files2.heygen.ai/speech/a.wav?s=1"
    a, t = adapter({("POST", "/v3/models/audio/tts"): [ok({"data": {"audio_url": url, "duration": 2.0}})],
                    ("GET", "files2.heygen.ai"): [HttpResponse(200, {}, wav)]})
    out = run(a, say())
    assert t.calls[0]["body"] == {"voice_id": "v_1", "text": "पहले नुकसान तय करें।", "model": "heygen-voice-1", "language": "hi"}
    assert out.asset.kind is MediaKind.AUDIO and out.asset.duration_ms == 2000 and out.usage.input_units == 20
    a, _t = adapter({("POST", "/v3/models/audio/tts"): [ok({"data": {"status": "?"}})]})
    expect(a, ErrorKind.RESPONSE_INVALID, ChargeStatus.POSSIBLE, say())
    for bad in ({"options": {"voice_id": "v_1", "language": "fr"}}, {"options": {"language": "hi"}},
                {"input_texts": ("x" * 5001,)}):
        assert st.speech_problem(say(**bad)) is not None
        a, t = adapter({})
        expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, say(**bad))
        assert t.calls == []


def test_every_heygen_product_has_an_honest_place():
    by = {c["key"]: c["status"] for c in st.CAPABILITIES}
    assert by["video_1"] == by["hyperframes"] == by["avatar_6"] == by["avatar_iii"] == "used" and by["voice_1"] == "optional"
    assert {k for k, s in by.items() if s == "not_used"} == {"lipsync", "video_agent", "translation", "clipping"}
