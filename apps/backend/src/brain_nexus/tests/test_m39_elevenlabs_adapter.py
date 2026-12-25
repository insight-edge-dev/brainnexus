"""Mission 39 lane E: ElevenLabs adapter, narration tasks, voice consent, cache policy, provider pipeline selection and
the HeyGen external-audio route. DB-free; no network (scripted in-process transport only); no key; no spend."""

from __future__ import annotations

import io
import json
import socket
import sys
import wave
from datetime import date, timedelta
from pathlib import Path

import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.adapters import elevenlabs_adapter as el
from brain_nexus.connectors.adapters.heygen_adapter import (HeyGenAdapter, HeyGenAdapterConfig, HeyGenClient,
                                                             HttpResponse, TransportError, build_create_body)
from brain_nexus.connectors.provider_types import (CancelToken, ChargeStatus, ErrorKind, MediaKind, Operation,
                                                   ProviderError, ProviderRequest)
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import provider_tasks as pt
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_tasks as vo

FAKE_KEY = "el-" + "Zq9" * 12  # key-shaped, not a real key
ENV = {"ELEVENLABS_API_KEY": FAKE_KEY}
EN, HI = "testVoiceEn", "testVoiceHi"
TODAY = date(2026, 12, 22)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(self, *a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def wav_bytes(ms: int = 400, rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x10\x00\xf0\xff" * (rate * ms // 2000))
    return buf.getvalue()


class MockElevenLabsTransport:
    """Mock ElevenLabs: answers TTS with a small valid WAV + ``character-cost`` / ``request-id`` headers."""

    def __init__(self, script=None, audio: bytes | None = None, cost_header=True):
        self.script = list(script or [])
        self.audio = audio if audio is not None else wav_bytes()
        self.cost_header = cost_header
        self.calls: list[dict] = []

    def request(self, method, url, *, headers, body, connect_timeout_s, read_timeout_s, max_bytes):
        self.calls.append({"method": method, "url": url, "headers": dict(headers),
                           "body": json.loads(body) if body else None})
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            if isinstance(step, HttpResponse):
                return step
        text = json.loads(body)["text"] if body else ""
        h = {"request-id": f"req{len(self.calls):04d}"}
        if self.cost_header:
            h["character-cost"] = str(len(text))
        return HttpResponse(200, h, self.audio)


def cfg(**kw):
    base = {"enabled": True, "output_format": "wav_22050", "voice_ids": {"en": EN, "hi": HI}}
    base.update(kw)
    return el.elevenlabs_config_from({"providers": {"elevenlabs": base}}, environ={})


def adapter(transport, **kw):
    c = cfg(**kw)
    return el.ElevenLabsAdapter(c, client=el.ElevenLabsClient(c, transport=transport, environ=ENV)), c


def sreq(text="Diversification spreads risk. Education only.", voice=EN, language="en", **opts):
    return ProviderRequest(idempotency_key="media:speech:" + "a" * 40, correlation_id="c1", tenant_id="t1",
                           brand_id="b1", provider_id="elevenlabs", operation=Operation.SPEECH,
                           model_id="eleven_multilingual_v2", input_texts=(text,), max_output_units=len(text),
                           options={"voice_id": voice, "language": language, "output_format": "wav_22050", **opts})


def consent(voice=EN, **kw):
    base = dict(voice_id=voice, consent_ref="consent-test-only", subject="provider_library", recorded_by="Owner Name",
                brands=("b1",), languages=("en", "hi"), allowed_uses=("narration", "presenter_audio"),
                expires_on=TODAY + timedelta(days=30))
    base.update(kw)
    return {voice: vo.VoiceConsent(**base)}


# ---- configuration ---------------------------------------------------------------------------------------------------
def test_defaults_env_overrides_and_fail_closed_config():
    d = el.elevenlabs_config_from(None, environ={})
    assert (d.enabled, d.model_id, dict(d.voice_ids)) == (False, "eleven_multilingual_v2", {})  # no voice is built in
    assert d.char_limit() == 5000 and d.languages_for() == {"en", "hi"}
    o = el.elevenlabs_config_from(None, environ={"ELEVENLABS_VOICE_ID_EN": "voiceEnX", "ELEVENLABS_VOICE_ID_HI":
                                                 "voiceHiY", "ELEVENLABS_MODEL_ID": "eleven_flash_v2_5"})
    assert o.voice_ids == {"en": "voiceEnX", "hi": "voiceHiY"} and o.model_id == "eleven_flash_v2_5"
    assert o.languages_for() == {"en", "hi"}  # documented (read 2026-12-25); price and activation are still the owner's
    assert o.languages_for("eleven_multilingual_v1") == frozenset()  # nothing read about this one
    for bad in ({"base_url": "https://evil.example"}, {"output_format": "pcm_16000"},
                {"output_format": "wav_44100"}, {"max_chars_per_request": 20_000}, {"unknown": 1},
                {"pronunciation_locators": [{"pronunciation_dictionary_id": "d"}] * 4},
                {"api_key_env": "lower-case"}):
        with pytest.raises(ValueError):
            el.elevenlabs_config_from({"providers": {"elevenlabs": bad}}, environ={})
    ok = el.elevenlabs_config_from({"providers": {"elevenlabs": {"output_format": "wav_44100",
                                                                 "tier_formats_confirmed": True}}}, environ={})
    assert ok.output_format == "wav_44100"


def test_request_body_follows_the_documented_shape():
    c = cfg(pronunciation_locators=[{"pronunciation_dictionary_id": "dictA", "version_id": "v1"}])
    path, body, fmt = el.build_tts(sreq(voice_settings={"stability": 0.4, "speed": 1.1}, seed=7), c)
    assert path == f"/v1/text-to-speech/{EN}?output_format=wav_22050" and fmt == "wav_22050"
    assert body["model_id"] == "eleven_multilingual_v2" and "language_code" not in body  # unsupported for v2
    assert body["voice_settings"] == {"stability": 0.4, "speed": 1.1} and body["seed"] == 7
    assert body["pronunciation_dictionary_locators"] == [{"pronunciation_dictionary_id": "dictA", "version_id": "v1"}]
    for bad in (dict(voice_settings={"stability": 2}), dict(voice_settings={"pitch": 1}), dict(seed=-1),
                dict(output_format="opus_48000_64")):
        with pytest.raises(ProviderError) as e:
            el.build_tts(sreq(**bad), c)
        assert e.value.kind is ErrorKind.INVALID_REQUEST and e.value.charge is ChargeStatus.NONE
    with pytest.raises(ProviderError):
        el.build_tts(sreq(text="x" * 5001), c)  # segment limit
    with pytest.raises(ProviderError):
        el.build_tts(sreq(language="fr"), c)    # language not verified for the model


# ---- adapter ---------------------------------------------------------------------------------------------------------
def test_disabled_adapter_refuses_without_any_call():
    t = MockElevenLabsTransport()
    a, _ = adapter(t, enabled=False)
    with pytest.raises(ProviderError) as e:
        a.execute(sreq(), timeout_s=10, cancel=CancelToken())
    assert e.value.kind is ErrorKind.PROVIDER_DISABLED and t.calls == []
    no_key = el.ElevenLabsAdapter(cfg(), client=el.ElevenLabsClient(cfg(), transport=t, environ={}))
    with pytest.raises(ProviderError) as e:
        no_key.execute(sreq(), timeout_s=10, cancel=CancelToken())
    assert e.value.kind is ErrorKind.AUTHENTICATION and t.calls == []


def test_success_returns_audio_with_character_accounting_and_no_secret_leak():
    t = MockElevenLabsTransport()
    a, _ = adapter(t)
    r = sreq()
    resp = a.execute(r, timeout_s=10, cancel=CancelToken())
    assert resp.asset.kind is MediaKind.AUDIO and resp.asset.mime_type == "audio/wav" and resp.synthetic is False
    assert resp.usage.input_units == len(r.input_texts[0]) and resp.usage.output_units == 0
    assert resp.provider_request_ref == "req0001" and resp.asset.duration_ms and resp.asset.duration_ms > 300
    assert a.asset_reader(resp.asset) == t.audio
    call = t.calls[0]
    assert call["method"] == "POST" and call["headers"]["xi-api-key"] == FAKE_KEY
    assert FAKE_KEY not in repr(a) + repr(a.client) + json.dumps(a.health())
    # no character-cost header => usage UNKNOWN (the gateway keeps the reserved estimate, never 0)
    t2 = MockElevenLabsTransport(cost_header=False)
    a2, _ = adapter(t2)
    u = a2.execute(r, timeout_s=10, cancel=CancelToken()).usage
    assert (u.input_units, u.output_units) == (None, None)


def test_format_validation_rejects_bad_audio_as_a_confirmed_charge():
    for audio in (b"", b"<html>not audio</html>", b"ID3" + b"\x00" * 50, b"RIFF\x00\x00\x00\x00WAVEjunk"):
        a, _ = adapter(MockElevenLabsTransport(audio=audio))
        with pytest.raises(ProviderError) as e:
            a.execute(sreq(), timeout_s=10, cancel=CancelToken())
        assert e.value.kind is ErrorKind.RESPONSE_INVALID and e.value.charge is ChargeStatus.CONFIRMED
    assert el.audio_problem(wav_bytes(), "wav_22050", max_bytes=10_000_000) is None
    assert el.audio_problem(wav_bytes(), "mp3_44100_128", max_bytes=10_000_000) is not None


def test_error_decision_table_uncertain_is_never_retryable():
    cases = [
        (TransportError("connect", "x"), ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE, True),
        (TransportError("read", "x"), ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, False),
        (HttpResponse(500, {}, b"{}"), ErrorKind.SERVER_ERROR, ChargeStatus.POSSIBLE, False),
        (HttpResponse(429, {"retry-after": "3"}, b"{}"), ErrorKind.RATE_LIMITED, ChargeStatus.NONE, True),
        (HttpResponse(401, {}, b"{}"), ErrorKind.AUTHENTICATION, ChargeStatus.NONE, False),
        (HttpResponse(422, {}, b'{"detail": [{"msg": "x"}]}'), ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, False),
        (HttpResponse(400, {}, b'{"detail": {"status": "quota_exceeded"}}'), ErrorKind.QUOTA_EXHAUSTED,
         ChargeStatus.NONE, False),
    ]
    for step, kind, charge, retryable in cases:
        a, _ = adapter(MockElevenLabsTransport(script=[step]))
        with pytest.raises(ProviderError) as e:
            a.execute(sreq(), timeout_s=10, cancel=CancelToken())
        assert (e.value.kind, e.value.charge, e.value.retryable) == (kind, charge, retryable), step


# ---- voice selection, consent, segmentation, keys ---------------------------------------------------------------------
def test_hindi_vs_english_voice_selection_and_brand_override():
    c = cfg()
    assert vo.select_voice("en", voice_ids=c.voice_ids) == (EN, "language_default")
    assert vo.select_voice("hi-IN", voice_ids=c.voice_ids) == (HI, "language_default")
    assert vo.select_voice("hi", voice_ids=c.voice_ids, brand_voices={"hi": "brandHiVoice"}) == \
        ("brandHiVoice", "brand_override")
    assert vo.select_voice("en", voice_ids=c.voice_ids, brand_voices={"hi": "x"}, explicit="reqVoice") == \
        ("reqVoice", "request")
    assert vo.select_voice("fr", voice_ids=c.voice_ids) == (None, "none")
    cons = {**consent(EN), **consent(HI)}
    en = vo.prepare_narration(vo.NarrationTask(task_id="n1", script="Hello there."), tenant_id="t1", brand_id="b1",
                              correlation_id="c", config=c, consents=cons, as_of=TODAY)
    hi = vo.prepare_narration(vo.NarrationTask(task_id="n1", script="नमस्ते, यह शिक्षा है।", language="hi"),
                              tenant_id="t1", brand_id="b1", correlation_id="c", config=c, consents=cons, as_of=TODAY)
    assert en[0].request.options["voice_id"] == EN and hi[0].request.options["voice_id"] == HI
    br = vo.prepare_narration(vo.NarrationTask(task_id="n1", script="Hello there."), tenant_id="t1", brand_id="b1",
                              correlation_id="c", config=c, consents={**cons, **consent("brandEnVoice")},
                              brand_voices={"en": "brandEnVoice"}, as_of=TODAY)
    assert br[0].request.options["voice_id"] == "brandEnVoice" and br[0].request.options["voice_source"] == \
        "brand_override"


@pytest.mark.parametrize("override,code", [
    (None, "VOICE_CONSENT_MISSING"), ({"revoked_on": TODAY, "revoked_reason": "subject withdrew"},
                                      "VOICE_CONSENT_REVOKED"),
    ({"expires_on": TODAY - timedelta(days=1)}, "VOICE_CONSENT_EXPIRED"), ({"brands": ("other",)},
                                                                         "VOICE_CONSENT_BRAND"),
    ({"languages": ("hi",)}, "VOICE_CONSENT_LANGUAGE"), ({"allowed_uses": ("presenter_audio",)},
                                                          "VOICE_USE_NOT_COVERED"),
    ({"recorded_by": "claude-agent"}, "VOICE_CONSENT_RECORDER")])
def test_consent_missing_revoked_expired_or_out_of_scope_is_held(override, code):
    cons = {} if override is None else consent(EN, **override)
    out = vo.prepare_narration(vo.NarrationTask(task_id="n1", script="Hello there."), tenant_id="t1", brand_id="b1",
                               correlation_id="c", config=cfg(), consents=cons, as_of=TODAY)
    assert len(out) == 1 and out[0].status == "HELD" and out[0].request is None and out[0].reason.startswith(code)


def test_consent_registry_refuses_ai_recorders_and_duplicates(tmp_path):
    p = tmp_path / "v.json"
    row = {"voice_id": EN, "consent_ref": "c-1", "subject": "self", "recorded_by": "Owner Name", "brands": ["b1"],
           "languages": ["en"], "expires_on": "2027-01-31"}
    p.write_text(json.dumps({"voices": [row]}), encoding="utf-8")
    assert set(vo.load_consents(p)) == {EN}
    p.write_text(json.dumps({"voices": [row, row]}), encoding="utf-8")
    with pytest.raises(ValueError):
        vo.load_consents(p)
    p.write_text(json.dumps({"voices": [{**row, "recorded_by": "AI assistant"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        vo.load_consents(p)
    assert vo.load_consents_safe(p) == {} and vo.load_consents(tmp_path / "absent.json") == {}


def test_segmentation_character_accounting_and_billable_key():
    script = " ".join(f"Sentence number {i} explains a careful idea." for i in range(400))
    segs = vo.segment_script([script], max_chars=5000)
    assert len(segs) >= 3 and all(len(s) <= 5000 for s in segs) and " ".join(segs) == " ".join(script.split())
    with pytest.raises(ValueError):
        vo.segment_script([script], max_chars=10_001)
    c = cfg()
    preps = vo.prepare_narration(vo.NarrationTask(task_id="long", script=script[:10_000]), tenant_id="t1",
                                 brand_id="b1", correlation_id="c", config=c, consents=consent(), as_of=TODAY)
    assert len(preps) >= 2 and all(p.status == "PREPARED" for p in preps)
    total = sum(len(p.request.input_texts[0]) for p in preps)
    assert total <= 10_000 and preps[0].task_id.endswith("-s01")
    # the gateway's per-character estimate is exactly the characters sent
    rate = __import__("brain_nexus.connectors.provider_types", fromlist=["RateSnapshot"]).RateSnapshot(
        provider_id="elevenlabs", model_id="eleven_multilingual_v2", version="t", unit="character",
        input_microcredits_per_unit=80, output_microcredits_per_unit=0, source="OWNER_VERIFIED")
    assert gp.estimate_cost(preps[0].request, rate) == 80 * len(preps[0].request.input_texts[0])
    # the key is per billable audio, not per task: same text/voice/model/settings => same key
    a = vo.prepare_narration(vo.NarrationTask(task_id="t-a", script="Same words."), tenant_id="t1", brand_id="b1",
                             correlation_id="c", config=c, consents=consent(), as_of=TODAY)[0]
    b = vo.prepare_narration(vo.NarrationTask(task_id="t-b", script="Same words."), tenant_id="t1", brand_id="b1",
                             correlation_id="c", config=c, consents=consent(), as_of=TODAY)[0]
    v = vo.prepare_narration(vo.NarrationTask(task_id="t-b", script="Same words.", variant=1), tenant_id="t1",
                             brand_id="b1", correlation_id="c", config=c, consents=consent(), as_of=TODAY)[0]
    other_brand = vo.billable_key("t1", "b2", text="Same words.", voice_id=EN, model_id=c.model_id, settings={})
    assert a.request.idempotency_key == b.request.idempotency_key != v.request.idempotency_key
    assert other_brand != vo.billable_key("t1", "b1", text="Same words.", voice_id=EN, model_id=c.model_id,
                                          settings={})
    assert vo.estimate_duration_s(1400)["typical_s"] == 100.0


def test_chunk_script_ceiling_is_opt_in():
    with pytest.raises(ValueError):
        pt.chunk_script(["x"], max_chars=2001)  # the Realtime default is unchanged
    assert pt.chunk_script(["y" * 6000], max_chars=5000, ceiling=pt.MAX_SEGMENT_CHARS)[0].chars == 5000


# ---- cache policy ------------------------------------------------------------------------------------------------------
def test_cache_index_is_scoped_and_reuse_respects_consent_and_rights(tmp_path):
    from brain_nexus.media.provider_assets import ProviderRef, provider_provenance
    from brain_nexus.media.rights import Provenance
    from brain_nexus.media.store import LocalAssetStore

    store = LocalAssetStore(tmp_path / "store")
    data = wav_bytes()
    rec = store.put("t1", "b1", data, provider_provenance(ProviderRef(provider_id="elevenlabs",
                                                                      model_id="eleven_multilingual_v2",
                                                                      request_ref="req0001")))
    cache = vo.VoiceCache(tmp_path / "cache")
    r = sreq()
    entry = vo.cache_entry(r.idempotency_key, sha256=rec.sha256, mime="audio/wav", duration_ms=400, request=r,
                           model_id="eleven_multilingual_v2", provider_request_ref="req0001", synthetic=False)
    cache.put("t1", "b1", entry)
    assert cache.get("t1", "b1", r.idempotency_key) == entry and cache.get("t1", "b2", r.idempotency_key) is None
    with pytest.raises(ValueError):
        cache.get("../t1", "b1", r.idempotency_key)
    args = dict(store=store, tenant_id="t1", brand_id="b1", brand_language_use=("en", "narration"), as_of=TODAY)
    assert vo.reuse_problem(entry, consents=consent(), **args) is None
    assert vo.reuse_problem(entry, consents=consent(revoked_on=TODAY), **args).startswith("VOICE_CONSENT_REVOKED")
    restricted = store.put("t1", "b1", wav_bytes(500), Provenance(source="provider_generated",
                                                                  license_status="RESTRICTED",
                                                                  provider_id="elevenlabs", request_id="r2"))
    assert vo.reuse_problem(entry.model_copy(update={"asset_sha256": restricted.sha256}), consents=consent(),
                            **args).startswith("CACHE_RIGHTS")
    assert vo.reuse_problem(entry.model_copy(update={"asset_sha256": "0" * 64}), consents=consent(),
                            **args).startswith("CACHE_ASSET_MISSING")
    cache.put("t1", "b1", entry.model_copy(update={"billable_key": "k2", "synthetic": True}))
    assert cache.get("t1", "b1", "k2") is None  # synthetic is never cached
    assert cache.evict("t1", "b1", r.idempotency_key) and cache.get("t1", "b1", r.idempotency_key) is None


def test_probe_audio_decodes_with_ffmpeg_or_reports_unavailable(tmp_path):
    from brain_nexus.media.render.engine import ffmpeg_path

    ok = vo.probe_audio(wav_bytes(), "audio/wav", tmp_path / "p1")
    assert ok["ok"] is True and (ok["renderer"] is False or ok["duration_ms"] > 300)
    bad = vo.probe_audio(b"ID3" + b"\x00" * 64, "audio/wav", tmp_path / "p2")
    assert bad["ok"] is False
    if ffmpeg_path() is not None:
        assert vo.probe_audio(b"ID3" + b"\x00" * 64, "audio/mpeg", tmp_path / "p3")["ok"] is False


# ---- provider pipeline selection ---------------------------------------------------------------------------------------
def test_pipeline_selection_per_brand_and_automation_and_mock_mode(tmp_path):
    reg = pp.PipelineRegistry.model_validate({
        "default": {"narration": "openai"},
        "brands": {"b1": {"narration": "elevenlabs", "presenter_audio": "assembly", "voices": {"hi": "brandHi"}}},
        "automations": {"b1": {"auto-7": {"presenter_audio": "external_audio_lipsync", "voices": {"en": "autoEn"}}}}})
    assert pp.resolve("b0", registry=reg).narration == "openai"
    b = pp.resolve("b1", registry=reg)
    assert (b.narration, b.presenter_audio, b.lip_sync(), b.voices) == ("elevenlabs", "assembly", False,
                                                                        {"hi": "brandHi"})
    a = pp.resolve("b1", "auto-7", registry=reg)
    assert a.presenter_audio == "external_audio_lipsync" and a.lip_sync() and a.voices == {"hi": "brandHi",
                                                                                            "en": "autoEn"}
    m = a.for_mode("mock")
    assert (m.text, m.narration, m.presenter) == ("mock", "mock", "mock")
    with pytest.raises(ValueError):  # lip-sync to external audio needs elevenlabs narration
        pp.resolve("b1", "x", registry=pp.PipelineRegistry.model_validate(
            {"brands": {"b1": {"narration": "openai", "presenter_audio": "external_audio_lipsync"}}}))
    p = tmp_path / "pipes.json"
    p.write_text(json.dumps({"_comment": "x", "brands": {"b1": {"narration": "elevenlabs"}}}), encoding="utf-8")
    assert pp.load_registry(p).brands["b1"].narration == "elevenlabs"
    assert pp.load_registry(tmp_path / "none.json") == pp.PipelineRegistry()


# ---- HeyGen external audio (documented v3 audio_asset_id route; mock only) --------------------------------------------
ENGINE = "heygen-avatar-6-turbo"
HCFG = HeyGenAdapterConfig(enabled=True, engine_resolutions={ENGINE: "1080p"})


def vreq(**opts):
    base = {"avatar_id": "look_abc", "aspect_ratio": "16:9", "max_duration_s": 60}
    base.update(opts)
    return ProviderRequest(idempotency_key="media:video:" + "b" * 40, correlation_id="c", tenant_id="t1",
                           brand_id="b1", provider_id="heygen", operation=Operation.VIDEO, model_id=ENGINE,
                           input_texts=("Transcript of the narration.",), max_output_units=60, options=base)


def test_heygen_body_uses_audio_asset_id_instead_of_script_and_voice():
    body = build_create_body(vreq(audio_asset_id="asset_1"), HCFG)
    assert body["audio_asset_id"] == "asset_1" and "script" not in body and "voice_id" not in body
    assert gp.video_request_problem(vreq(audio_asset_id="asset_1")) is None
    assert gp.video_request_problem(vreq()) is not None  # neither audio nor voice
    assert gp.video_request_problem(vreq(audio_asset_id="a", audio_sha256="f" * 64)) is not None
    with pytest.raises(ProviderError):
        build_create_body(vreq(audio_asset_id="asset_1", speed=1.1), HCFG)
    with pytest.raises(ProviderError):
        build_create_body(vreq(audio_sha256="f" * 64), HCFG)  # must be uploaded first
    classic = build_create_body(vreq(voice_id="voice_xyz"), HCFG)
    assert classic["script"] and classic["voice_id"] == "voice_xyz" and "audio_asset_id" not in classic


class UploadTransport:
    def __init__(self):
        self.calls = []

    def request(self, method, url, *, headers, body, connect_timeout_s, read_timeout_s, max_bytes):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        if url.endswith("/v3/assets"):
            return HttpResponse(200, {}, json.dumps({"data": {"asset_id": "asset_up1", "url": "x"}}).encode())
        if method == "POST" and url.endswith("/v3/videos"):
            return HttpResponse(200, {}, json.dumps({"data": {"video_id": "v9", "status": "pending"}}).encode())
        raise TransportError("read", "stop after create")  # the poll: an unfinished render (uncertain)


def test_heygen_adapter_uploads_the_narration_then_lip_syncs_it():
    audio = wav_bytes()
    import hashlib

    sha = hashlib.sha256(audio).hexdigest()
    t = UploadTransport()
    clk = {"t": 0.0}
    a = HeyGenAdapter(HCFG, client=HeyGenClient(HCFG, transport=t, environ={"HEYGEN_API_KEY": "hg-" + "Q" * 30}),
                      sleeper=lambda s: clk.update(t=clk["t"] + s), clock=lambda: clk["t"],
                      audio_source=lambda s: (audio, "audio/wav"))
    with pytest.raises(ProviderError) as e:
        a.execute(vreq(audio_sha256=sha), timeout_s=5, cancel=CancelToken())
    assert e.value.charge is not ChargeStatus.NONE and e.value.provider_request_ref == "v9"
    up, create = t.calls[0], t.calls[1]
    assert up["url"].endswith("/v3/assets") and up["headers"]["Content-Type"].startswith("multipart/form-data")
    assert b'name="file"' in up["body"] and audio in up["body"]
    sent = json.loads(create["body"])
    assert sent["audio_asset_id"] == "asset_up1" and "script" not in sent
    # bytes that do not match the requested hash are refused before anything is sent
    t2 = UploadTransport()
    a2 = HeyGenAdapter(HCFG, client=HeyGenClient(HCFG, transport=t2, environ={"HEYGEN_API_KEY": "hg-" + "Q" * 30}),
                       audio_source=lambda s: (b"other", "audio/wav"))
    with pytest.raises(ProviderError) as e:
        a2.execute(vreq(audio_sha256=sha), timeout_s=5, cancel=CancelToken())
    assert e.value.charge is ChargeStatus.NONE and t2.calls == []


def test_avatar_task_with_external_audio_needs_both_consents_and_bounds_by_audio():
    av = {"look_abc": vt.AvatarConsent(avatar_id="look_abc", consent_ref="consent-test-only", subject="self",
                                       recorded_by="Owner Name", brands=("b1",), voice_ids=("heygenVoice",),
                                       expires_on=TODAY + timedelta(days=30))}
    task = vt.AvatarVideoTask(task_id="seg-1", script="Transcript.", avatar_id="look_abc", voice_id=EN,
                              audio_sha256="c" * 64, audio_duration_ms=42_300, audio_provider="elevenlabs")
    common = dict(tenant_id="t1", brand_id="b1", correlation_id="c", provider_id="heygen", consents=av, as_of=TODAY)
    held = vt.prepare_avatar_video(task, voice_consents={}, **common)
    assert held.status == "HELD" and held.reason.startswith("VOICE_CONSENT_MISSING")
    ok = vt.prepare_avatar_video(task, voice_consents=consent(EN), **common)
    assert ok.status == "PREPARED", ok.reason
    o = ok.request.options
    assert o["audio_sha256"] == "c" * 64 and "voice_id" not in o and o["max_duration_s"] == 60  # 43+3 s -> 60
    assert gp.request_problem(ok.request) is None
    classic = vt.AvatarVideoTask(task_id="seg-1", script="Transcript.", avatar_id="look_abc", voice_id="heygenVoice")
    assert vt.billable_key("t1", "b1", "heygen", classic) != ok.request.idempotency_key
    assert vt.prepare_avatar_video(task.model_copy(update={"audio_duration_ms": None}), voice_consents=consent(EN),
                                   **common).reason.startswith("AUDIO_DURATION_UNKNOWN")


# ---- readiness tooling ---------------------------------------------------------------------------------------------------
def _tool():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    import elevenlabs_tool

    return elevenlabs_tool


def test_readiness_is_not_ready_without_key_and_lists_owner_steps():
    tool = _tool()
    out = tool.readiness({"ELEVENLABS_VOICE_ID_EN": EN, "ELEVENLABS_VOICE_ID_HI": HI}, data=None, consents={},
                         voice_check_done=False, db_codes=None)
    assert out["ready"] is False and out["network_calls"] == 0
    for code in ("CREDENTIAL_ABSENT", "PURCHASE_PENDING", "VOICE_CONSENT_MISSING", "RATE_PENDING_OWNER",
                 "ROUTE_PENDING_OWNER", "VOICE_CHECK_PENDING", "REAL_EXECUTION_DISABLED"):
        assert code in out["missing"], code
    assert out["voices"] == {"en": EN, "hi": HI} and FAKE_KEY not in json.dumps(out)
    merged, changed = tool.merge_section({"providers": {}, "routes": [], "rates": []}, force=False)
    assert changed and merged["providers"]["elevenlabs"]["enabled"] is False
    assert all(r["model_id"] is None for r in merged["routes"] if r["provider_id"] == "elevenlabs")
    assert merged["rates"][0]["source"] == "PENDING_OWNER" and merged["rates"][0]["input_microcredits_per_unit"] is None
    from brain_nexus.connectors import model_routing as mr

    mr.routes_from(merged), mr.rates_from(merged)
    est = tool.estimate(12_000, language="hi", usd_per_1k=0.08, data=merged, env={})
    assert est["requests"] == 3 and est["configured_rate"] is None and est["planning_rate"]["usd"] == 0.96
    assert tool.merge_section(merged, force=False)[1] is False


def test_voice_and_model_checks_are_pure_verdicts():
    v = el.VoiceInfo(voice_id=EN, name="n", category="premade",
                     verified_languages=(("en", "eleven_multilingual_v2"),))
    assert el.voice_check(v, language="en", model_id="eleven_multilingual_v2") == []
    assert el.voice_check(v, language="hi", model_id="eleven_multilingual_v2")
    models = [el.ModelInfo("eleven_multilingual_v2", True, ("en", "hi"), 10_000, 1.0)]
    assert el.model_check(models, model_id="eleven_multilingual_v2", languages=["en", "hi"]) == []
    assert el.model_check(models, model_id="eleven_v3", languages=["en"])[0].startswith("MODEL_NOT_LISTED")
    assert el.model_check([el.ModelInfo("eleven_multilingual_v2", True, ("en",), 10_000, 1.0)],
                          model_id="eleven_multilingual_v2", languages=["hi"])
