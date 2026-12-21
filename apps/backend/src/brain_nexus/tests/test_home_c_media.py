"""Home lane C (2026-12-21): chunked voiceover (G2) and provider-image composition into the delivery frame (G1/G3).

Pure tests: no Postgres, Temporal, network or provider. The "provider" answers are hand-built fakes through a fake
gateway (test fixtures only, never evidence): speech is a locally generated tone sunk into the adapter's in-memory
``MockAssetStore(synthetic=False)``; the image is a locally drawn PNG stored with provider provenance.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import Operation, ProviderResponse, Usage
from brain_nexus.media import provider_assets as pa
from brain_nexus.media import provider_tasks as pt
from brain_nexus.media import subtitles
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import engine, production, production_b9
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.store import LocalAssetStore

AS_OF = "2026-12-21T00:00:00Z"
T, B = "t-home-c", "brand-home-c"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
LONG = [subtitles.ScriptSegment(text=f"Part {i}. " + "Saving a fixed amount each month builds a habit. " * 9)
        for i in range(1, 7)]  # 6 segments of ~460 chars => ~2,800 chars in total


def _ctx(tmp_path: Path, **kw) -> P.RenderContext:
    return P.RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=B, as_of=AS_OF,
                           workdir=tmp_path / "work", **kw)


class _SpeechGateway:
    """Fake gateway: every SPEECH request gets a NON-synthetic WAV tone (length ~ script) from a fake provider."""

    def __init__(self) -> None:
        self.sink = MockAssetStore(synthetic=False)
        self.requests: list = []

    def execute(self, principal, scope, request):  # noqa: ARG002
        self.requests.append(request)
        n = len(self.requests)
        ms = 800 + 2 * len(request.input_texts[0])
        wav = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=ms, frequency_hz=220 + 20 * n, level_dbfs=-14.0))
        ref = self.sink.sink(wav, "audio/wav", {"provider_id": "openai", "model_id": "test-speech-model",
                                                "request_id": f"req_speech_{n:02d}", "synthetic": False})
        resp = ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai",
                                model_id="test-speech-model", operation=Operation.SPEECH, asset=ref, usage=Usage(),
                                synthetic=False)
        return SimpleNamespace(decision=SimpleNamespace(value="ALLOW"), reason="fake", error=None, response=resp)


def test_long_mock_script_is_split_into_speech_tasks_within_the_limit(tmp_path):
    total = len(" ".join(s.text for s in LONG))
    assert total > pt.MAX_REALTIME_SCRIPT_CHARS
    b = production.prepare_voiceover(_ctx(tmp_path), segments=LONG, workflow_id=None, task_id="vo-long")
    chunks = b.checks["speech_chunks"]
    assert b.checks["chunked"] is True and len(chunks) == len(b.provider_tasks) >= 2
    assert all(c["chars"] <= pt.MAX_REALTIME_SCRIPT_CHARS for c in chunks)
    assert sorted(i for c in chunks for i in c["segment_indices"]) == list(range(len(LONG)))
    assert all(t["decision"] == "NOT_SENT" and t["synthetic"] for t in b.provider_tasks)  # no gateway: never sent
    assert b.checks["voice_generated"] is False and b.checks["placeholder"] is True
    short = production.prepare_voiceover(_ctx(tmp_path / "s"), segments=LONG[:1], workflow_id=None, task_id="vo-s")
    assert short.checks["chunked"] is False and len(short.provider_tasks) == 1  # unchanged for short scripts


def test_real_provider_chunks_are_held_for_the_voice_not_for_length(tmp_path):
    gw = _SpeechGateway()
    ctx = _ctx(tmp_path, gateway=gw, principal=SimpleNamespace(scope=None))
    b = production.prepare_voiceover(ctx, segments=LONG, workflow_id=None, task_id="vo-real", provider_id="openai")
    assert gw.requests == []  # no approved voice: HELD before any request is built
    assert all(t["decision"] == "HOLD" and "VOICE_PENDING_OWNER" in t["reason"] for t in b.provider_tasks)
    assert not any("SCRIPT_TOO_LONG" in str(t.get("reason")) for t in b.provider_tasks)


@needs_ffmpeg
def test_chunked_provider_speech_is_concatenated_with_retimed_cues(tmp_path):
    gw = _SpeechGateway()
    ctx = _ctx(tmp_path, gateway=gw, principal=SimpleNamespace(scope=None), asset_reader=gw.sink.reader)
    b = production.prepare_voiceover(ctx, segments=LONG, workflow_id="W08", task_id="vo-cat")
    n = len(gw.requests)
    assert n >= 2 and all(len(r.input_texts[0]) <= pt.MAX_REALTIME_SCRIPT_CHARS for r in gw.requests)
    assert b.status == "RENDERED" and b.synthetic is False and b.checks["chunked"] and b.checks["voice_generated"]
    roles = {a.role: a for a in b.assets}
    voice = roles["voiceover"]
    chunk_wavs = [a for a in b.assets if a.role.startswith("voiceover_chunk_")]
    assert len(chunk_wavs) == n and voice.provenance["source"] == "provider_generated"
    assert voice.provenance["derived_from"] == [a.asset_sha256 for a in chunk_wavs]
    assert abs(voice.duration_ms - sum(a.duration_ms for a in chunk_wavs)) <= 5 * n
    assert voice.publish_status == "BLOCKED" and voice.rights["status"] == "BLOCKED"
    srt = ctx.store.get(T, B, roles["srt"].asset_sha256).decode()
    cues, errs = subtitles.parse_subtitles(srt, "srt")
    assert not errs and cues[0].start_ms == 0 and cues[-1].end_ms <= voice.duration_ms
    assert all(a.end_ms <= c.start_ms for a, c in zip(cues, cues[1:], strict=False))
    # each chunk's first cue starts where the previous chunks' measured audio ended
    starts = {c.start_ms for c in cues}
    offset = 0
    for a in chunk_wavs[:-1]:
        offset += a.duration_ms
        assert offset in starts
    assert b.checks["subtitle_sync"]["in_sync"] and [r.capability_id for r in b.capability_runs] == ["C029"]


def test_concat_refuses_mismatched_wav_parameters():
    a = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=200))
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 800)
    with pytest.raises(ValueError):
        production.concat_wavs([a, buf.getvalue()])
    assert production.concat_wavs([a, a])[:4] == b"RIFF"


def _provider_png(w: int, h: int) -> bytes:
    out = io.BytesIO()
    im = Image.new("RGB", (w, h), "#2A6F97")
    im.paste(Image.new("RGB", (w // 2, h // 2), "#F4A261"), (w // 4, h // 4))
    im.save(out, format="PNG")
    return out.getvalue()


@pytest.mark.parametrize("variant,frame", [("1:1", (1080, 1080)), ("9:16", (1080, 1920)), ("16:9", (1280, 720))])
def test_provider_size_image_is_composed_into_the_delivery_frame(tmp_path, variant, frame):
    ctx = _ctx(tmp_path)
    size = pt.provider_image_size(*frame)
    png = _provider_png(*size)
    ref = pa.ProviderRef(provider_id="openai", model_id="test-image-model", request_ref="req_img_1")
    rec = ctx.store.put(T, B, png, pa.provider_provenance(ref), label="fake provider image (test fixture)")
    b = production_b9.compose_thumbnail(ctx, headline="Compound interest", variant=variant,
                                        base_sha256=rec.sha256, image_format="png")
    assert b.status in ("RENDERED", "RENDERED_WITH_ISSUES") and len(b.assets) == 1
    a = b.assets[0]
    assert (a.width, a.height) == frame != size
    assert a.provenance["derived_from"] == [rec.sha256] and a.publish_status == "BLOCKED"
    assert b.checks["base_image"]["provider_generated"] is True and b.checks["dimensions_match"]
    data = ctx.store.get(T, B, a.asset_sha256)
    assert hashlib.sha256(data).hexdigest() == a.asset_sha256
    assert Image.open(io.BytesIO(data)).size == frame
