"""Provider-generated media ingestion: image and speech results -> stored, provenance-tagged assets
(Batch 9 lane 4, sandbox, pre-T00).

Nothing here calls a provider. Inputs are what the single provider gateway already returned:

* ``decode_image_response``  the OpenAI Images API response shape (``ImagesResponse``: ``data[]`` items with
  ``b64_json`` or ``url``, optional ``output_format`` / ``size`` / ``usage``). GPT image models always return base64;
  a URL item is fetched ONLY through an injected, separately authorized ``fetcher`` and only from an allow-listed https
  host (default: none => ``IMAGE_URL_FETCH_NOT_AUTHORIZED``). Bytes are strictly base64-decoded, sniffed, opened with
  Pillow (decompression-bomb bound) and size-checked.
* ``ingest_gateway_asset``   a ``MediaAssetRef`` from a non-synthetic ``ProviderResponse`` + the adapter's
  ``asset_reader``: the bytes are re-hashed against the reference before anything is stored.
* ``ingest_provider_speech`` speech bytes (mp3/wav/flac/aac/opus) -> the original + a decoded 48 kHz stereo WAV,
  duration measured from the decoded audio, script cues re-timed to that measured duration, sync report.

Every stored asset carries ``Provenance(source="provider_generated", license_status="UNKNOWN", synthetic=False,
provider_id, request_id)`` and the model id in ``recorded_by`` and the label. Rights stay UNKNOWN => publish BLOCKED
until a human rights decision; code never clears them. Missing provider/model/request ids => refused
(``PROVENANCE_INCOMPLETE``), so an anonymous blob can never be labelled provider-generated. Synthetic (mock) responses
are refused here: a mock is never presented as provider output.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media import subtitles
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.rights import Provenance, rights_decision

MAX_PROVIDER_IMAGE_BYTES = 25 * 1024 * 1024
MAX_PROVIDER_AUDIO_BYTES = 50 * 1024 * 1024
MAX_PROVIDER_VIDEO_BYTES = 400 * 1024 * 1024  # HeyGen presenter clips (2026-12-21); within inspect bound
MAX_IMAGE_PIXELS = 4096 * 4096
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_SPEECH_MIME = {"audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/flac": "flac",
                "audio/aac": "aac", "audio/opus": "opus", "audio/ogg": "ogg"}


class ProviderMediaError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ProviderRef(BaseModel):
    """Who produced the bytes. All three ids are required (fail closed)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    model_id: str = Field(min_length=1, max_length=120)
    request_ref: str = Field(min_length=1, max_length=200)

    def check(self) -> None:
        if self.provider_id == "mock" or not _ID.match(self.model_id) or not _ID.match(self.request_ref):
            raise ProviderMediaError("PROVENANCE_INCOMPLETE",
                                     "provider-generated media needs a real provider id, model id and request ref")


def provider_provenance(ref: ProviderRef, *, derived_from: tuple[str, ...] = ()) -> Provenance:
    ref.check()
    return Provenance(source="provider_generated", license_status="UNKNOWN", synthetic=False,
                      provider_id=ref.provider_id, request_id=ref.request_ref, derived_from=derived_from,
                      recorded_by=f"provider_ingest:{ref.provider_id}/{ref.model_id}"[:200])


def provider_label(kind: str, ref: ProviderRef) -> str:
    return (f"PROVIDER-GENERATED {kind} ({ref.provider_id}/{ref.model_id}, request {ref.request_ref}); "
            "rights UNKNOWN until a human rights decision")[:200]


class IngestedAsset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: str
    sha256: str
    mime_type: str
    byte_size: int
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    label: str
    provider_generated: Literal[True] = True
    synthetic: Literal[False] = False
    provider_id: str
    model_id: str
    request_ref: str
    source_field: Literal["b64_json", "url", "gateway_asset", "speech_bytes", "decoded_wav"]
    provenance: dict[str, Any]
    rights: dict[str, Any]
    publish_status: Literal["BLOCKED"] = "BLOCKED"
    warnings: tuple[str, ...] = ()


def _rights(sha: str, prov: Provenance, as_of: str) -> dict[str, Any]:
    d = rights_decision(sha, prov, use="any", as_of=as_of)
    assert not d.publishable  # UNKNOWN licence is never publishable (defence in depth)
    return d.model_dump(mode="json")


# ---- images ------------------------------------------------------------------------------------------------------
def _field(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, Mapping) else getattr(obj, name, None)


def validate_image_bytes(data: bytes, *, declared_format: str | None = None) -> tuple[bytes, str, int, int, list[str]]:
    """Return (bytes, mime, width, height, warnings). WebP is re-encoded losslessly to PNG (the store inspects PNG/JPEG
    only). Raises ProviderMediaError for anything that is not a sane raster image."""
    from PIL import Image

    if not data or len(data) > MAX_PROVIDER_IMAGE_BYTES:
        raise ProviderMediaError("IMAGE_INVALID", "image bytes missing or above the size bound")
    warnings: list[str] = []
    is_webp = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    info = inspect_bytes(data)
    if not is_webp and (info.kind != "image" or info.format not in ("png", "jpeg")):
        raise ProviderMediaError("IMAGE_INVALID", f"not a PNG/JPEG/WebP raster image (sniffed {info.format})")
    old = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            w, h = im.size
            if is_webp:
                buf = io.BytesIO()
                im.save(buf, format="PNG", optimize=False)
                data = buf.getvalue()
                warnings.append("webp re-encoded losslessly to PNG for storage")
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError) as e:
        raise ProviderMediaError("IMAGE_INVALID", f"image failed to decode: {type(e).__name__}") from None
    finally:
        Image.MAX_IMAGE_PIXELS = old
    fmt = "png" if is_webp else info.format
    if declared_format and declared_format.lower() not in (fmt, "jpg" if fmt == "jpeg" else fmt) and not (
            is_webp and declared_format.lower() == "webp"):
        warnings.append(f"declared output_format {declared_format!r} differs from the bytes ({fmt})")
    return data, f"image/{fmt}", w, h, warnings


def decode_image_response(response: Any, *, fetcher: Callable[[str], bytes] | None = None,
                          allowed_url_hosts: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Decode an Images API response into validated image payloads (``bytes``, ``mime``, dims, ``source_field``)."""
    items = list(_field(response, "data") or [])
    if not items:
        raise ProviderMediaError("IMAGE_RESPONSE_EMPTY", "image response carried no data items")
    if len(items) > 10:
        raise ProviderMediaError("IMAGE_RESPONSE_INVALID", "more image items than the API allows (n <= 10)")
    declared = _field(response, "output_format")
    size = _field(response, "size")
    out = []
    for i, it in enumerate(items):
        b64, url = _field(it, "b64_json"), _field(it, "url")
        if b64:
            try:
                raw = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError, TypeError):
                raise ProviderMediaError("IMAGE_RESPONSE_INVALID", f"item {i}: b64_json is not valid base64") from None
            src: Literal["b64_json", "url"] = "b64_json"
        elif url:
            u = urlsplit(str(url))
            if fetcher is None or u.scheme != "https" or (u.hostname or "") not in allowed_url_hosts:
                raise ProviderMediaError("IMAGE_URL_FETCH_NOT_AUTHORIZED",
                                         f"item {i}: URL result needs an authorized fetcher and an allow-listed https "
                                         "host (no download is made otherwise)")
            raw = fetcher(str(url))
            src = "url"
        else:
            raise ProviderMediaError("IMAGE_RESPONSE_INVALID", f"item {i}: neither b64_json nor url")
        data, mime, w, h, warns = validate_image_bytes(raw, declared_format=declared)
        if isinstance(size, str) and re.fullmatch(r"\d+x\d+", size) and size != f"{w}x{h}":
            warns.append(f"declared size {size} differs from the decoded {w}x{h}")
        rp = _field(it, "revised_prompt")
        out.append({"bytes": data, "mime": mime, "width": w, "height": h, "source_field": src, "warnings": warns,
                    "revised_prompt_sha256": hashlib.sha256(str(rp).encode()).hexdigest() if rp else None})
    return out


def ingest_image_response(store: Any, tenant_id: str, brand_id: str, response: Any, ref: ProviderRef, *, as_of: str,
                          fetcher: Callable[[str], bytes] | None = None,
                          allowed_url_hosts: frozenset[str] = frozenset(),
                          synthetic_response: bool = False) -> list[IngestedAsset]:
    if synthetic_response:
        raise ProviderMediaError("SYNTHETIC_NOT_PROVIDER", "a synthetic/mock response is never stored as provider output")
    ref.check()
    out = []
    for i, d in enumerate(decode_image_response(response, fetcher=fetcher, allowed_url_hosts=allowed_url_hosts)):
        prov = provider_provenance(ref)
        label = provider_label("image", ref)
        rec = store.put(tenant_id, brand_id, d["bytes"], prov, label=label)
        out.append(IngestedAsset(role=f"provider_image_{i + 1}", sha256=rec.sha256, mime_type=d["mime"],
                                 byte_size=rec.byte_size, width=d["width"], height=d["height"], label=label,
                                 provider_id=ref.provider_id, model_id=ref.model_id, request_ref=ref.request_ref,
                                 source_field=d["source_field"], provenance=rec.provenance.model_dump(mode="json"),
                                 rights=_rights(rec.sha256, rec.provenance, as_of), warnings=tuple(d["warnings"])))
    return out


def ingest_gateway_asset(store: Any, tenant_id: str, brand_id: str, asset: Any, reader: Callable[[Any], bytes], *,
                         as_of: str, role: str = "provider_asset") -> IngestedAsset:
    """Copy a non-synthetic gateway ``MediaAssetRef`` into the brand store after re-verifying its hash and size."""
    if getattr(asset, "synthetic", True):
        raise ProviderMediaError("SYNTHETIC_NOT_PROVIDER", "a synthetic/mock asset is never stored as provider output")
    ref = ProviderRef(provider_id=str(asset.provider_id or "x-missing"), model_id=str(asset.model_id or "-"),
                      request_ref=str(asset.request_id or "-"))
    if not (asset.provider_id and asset.model_id and asset.request_id):
        raise ProviderMediaError("PROVENANCE_INCOMPLETE", "gateway asset lacks provider, model or request id")
    ref.check()
    data = reader(asset)
    if hashlib.sha256(data).hexdigest() != asset.sha256 or len(data) != asset.byte_size:
        raise ProviderMediaError("ASSET_HASH_MISMATCH", "gateway asset bytes do not match the reference")
    warns: list[str] = []
    w = h = dur = None
    mime = asset.mime_type
    if mime.startswith("image/"):
        data, mime, w, h, warns = validate_image_bytes(data)
        src: Literal["gateway_asset"] = "gateway_asset"
    elif mime == "video/mp4":  # 2026-12-21 HeyGen lane: provider avatar video (Operation.VIDEO)
        src = "gateway_asset"
        if len(data) > MAX_PROVIDER_VIDEO_BYTES:
            raise ProviderMediaError("VIDEO_INVALID", "video above the size bound")
        info = inspect_bytes(data)
        if info.format != "mp4" or info.kind != "video" or info.problems:
            raise ProviderMediaError("VIDEO_INVALID", "provider video is not a readable MP4 with a video track")
        w, h = info.width, info.height
        if asset.duration_ms and info.duration_ms and abs(info.duration_ms - asset.duration_ms) > 1500:
            warns.append("container duration differs from the provider-reported duration by more than 1.5 s")
    elif not mime.startswith("audio/"):
        raise ProviderMediaError("UNSUPPORTED_MEDIA", f"{mime} is not an image, audio or MP4 video asset")
    else:
        src = "gateway_asset"
        if len(data) > MAX_PROVIDER_AUDIO_BYTES:
            raise ProviderMediaError("AUDIO_INVALID", "audio above the size bound")
    prov = provider_provenance(ref)
    label = provider_label("image" if mime.startswith("image/") else "video" if mime.startswith("video/") else "audio",
                           ref)
    rec = store.put(tenant_id, brand_id, data, prov, label=label)
    dur = rec.info.duration_ms
    return IngestedAsset(role=role, sha256=rec.sha256, mime_type=mime, byte_size=rec.byte_size, width=w, height=h,
                         duration_ms=dur, label=label, provider_id=ref.provider_id, model_id=ref.model_id,
                         request_ref=ref.request_ref, source_field=src,
                         provenance=rec.provenance.model_dump(mode="json"),
                         rights=_rights(rec.sha256, rec.provenance, as_of), warnings=tuple(warns))


# ---- speech ------------------------------------------------------------------------------------------------------
def _sniff_audio(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0 and data[1] & 0x06):
        return "mp3"
    if data[:4] == b"fLaC":
        return "flac"
    if data[:4] == b"OggS":
        return "ogg"
    if len(data) > 1 and data[0] == 0xFF and data[1] & 0xF6 == 0xF0:
        return "aac"
    return None


def retime_cues(segments: list[subtitles.ScriptSegment], measured_ms: int) -> list[subtitles.Cue]:
    """Script cues re-synchronized to the measured speech duration.

    With planned segment timings the whole plan is scaled linearly to the measured length; without them each segment
    gets a share of the measured duration proportional to its word count. Deterministic; no speech recognition.
    """
    if measured_ms <= 0 or not segments:
        return []
    planned = subtitles.cues_from_script(segments)
    if all(s.start_ms is not None and s.end_ms is not None for s in segments):
        total = max(c.end_ms for c in planned) or 1
        k = measured_ms / total
        return [c.model_copy(update={"start_ms": round(c.start_ms * k), "end_ms": min(measured_ms, round(c.end_ms * k))})
                for c in planned]
    words = [max(1, len(s.text.split())) for s in segments]
    tw, t, segs = sum(words), 0, []
    for i, (s, n) in enumerate(zip(segments, words, strict=True)):
        end = measured_ms if i == len(segments) - 1 else t + round(measured_ms * n / tw)
        segs.append(subtitles.ScriptSegment(text=s.text, start_ms=t, end_ms=end))
        t = end
    return subtitles.cues_from_script(segs)


class SpeechIngest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["INGESTED", "RENDERER_UNAVAILABLE"]
    reason: str
    original: IngestedAsset
    wav: IngestedAsset | None = None
    measured_duration_ms: int | None = None
    cues: tuple[subtitles.Cue, ...] = ()
    srt: str | None = None
    vtt: str | None = None
    sync: dict[str, Any] | None = None
    voice_generated: bool
    provider_generated: Literal[True] = True
    synthetic: Literal[False] = False


def ingest_provider_speech(store: Any, tenant_id: str, brand_id: str, audio: bytes, mime: str, ref: ProviderRef, *,
                           segments: list[subtitles.ScriptSegment], as_of: str, workdir: Path,
                           language: str = "en", synthetic_response: bool = False) -> SpeechIngest:
    """Store provider speech, decode to WAV, measure, and re-time the script cues to the measured duration."""
    from brain_nexus.media.render.engine import RendererUnavailable, RenderError, ffmpeg_path, run_ffmpeg

    if synthetic_response:
        raise ProviderMediaError("SYNTHETIC_NOT_PROVIDER", "a mock speech result is never stored as a voice")
    ref.check()
    if not audio or len(audio) > MAX_PROVIDER_AUDIO_BYTES:
        raise ProviderMediaError("AUDIO_INVALID", "speech bytes missing or above the size bound")
    fmt = _sniff_audio(audio)
    want = _SPEECH_MIME.get(mime)
    if fmt is None or want is None or (want != fmt and not (want == "opus" and fmt == "ogg")):
        raise ProviderMediaError("AUDIO_INVALID", f"speech bytes ({fmt}) do not match the declared {mime}")
    label = provider_label("speech", ref)
    rec = store.put(tenant_id, brand_id, audio, provider_provenance(ref), label=label)
    original = IngestedAsset(role="voiceover_provider_original", sha256=rec.sha256, mime_type=mime,
                             byte_size=rec.byte_size, duration_ms=rec.info.duration_ms, label=label,
                             provider_id=ref.provider_id, model_id=ref.model_id, request_ref=ref.request_ref,
                             source_field="speech_bytes", provenance=rec.provenance.model_dump(mode="json"),
                             rights=_rights(rec.sha256, rec.provenance, as_of))
    if ffmpeg_path() is None:
        return SpeechIngest(status="RENDERER_UNAVAILABLE", reason="RENDERER_UNAVAILABLE: speech stored, not decoded",
                            original=original, voice_generated=True)
    workdir.mkdir(parents=True, exist_ok=True)
    src = workdir / f"speech.{fmt}"
    src.write_bytes(audio)
    try:
        run_ffmpeg(["-y", "-i", src.name, "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", "-map_metadata",
                    "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact", "voice.wav"], cwd=workdir)
    except RendererUnavailable as e:
        return SpeechIngest(status="RENDERER_UNAVAILABLE", reason=f"RENDERER_UNAVAILABLE: {e}"[:300],
                            original=original, voice_generated=True)
    except RenderError as e:
        raise ProviderMediaError("AUDIO_INVALID", f"speech failed to decode: {str(e)[:200]}") from None
    wav = (workdir / "voice.wav").read_bytes()
    winfo = inspect_bytes(wav)
    measured = winfo.duration_ms
    if not measured:
        raise ProviderMediaError("AUDIO_INVALID", "decoded speech has no measurable duration")
    wprov = provider_provenance(ref, derived_from=(rec.sha256,))
    wlabel = provider_label("speech (decoded WAV)", ref)
    wrec = store.put(tenant_id, brand_id, wav, wprov, label=wlabel)
    wav_a = IngestedAsset(role="voiceover", sha256=wrec.sha256, mime_type="audio/wav", byte_size=wrec.byte_size,
                          duration_ms=measured, label=wlabel, provider_id=ref.provider_id, model_id=ref.model_id,
                          request_ref=ref.request_ref, source_field="decoded_wav",
                          provenance=wrec.provenance.model_dump(mode="json"),
                          rights=_rights(wrec.sha256, wrec.provenance, as_of))
    cues = retime_cues(segments, measured)
    from brain_nexus.media.render.production import subtitle_sync_report

    sync = subtitle_sync_report(cues, media_duration_ms=measured) if cues else None
    return SpeechIngest(status="INGESTED", reason=f"provider speech decoded; measured {measured} ms; cues re-timed",
                        original=original, wav=wav_a, measured_duration_ms=measured, cues=tuple(cues),
                        srt=subtitles.render_srt(cues) if cues else None,
                        vtt=subtitles.render_vtt(cues, language=language) if cues else None, sync=sync,
                        voice_generated=True)


__all__ = ["IngestedAsset", "MAX_PROVIDER_AUDIO_BYTES", "MAX_PROVIDER_IMAGE_BYTES", "ProviderMediaError",
           "ProviderRef", "SpeechIngest", "decode_image_response", "ingest_gateway_asset", "ingest_image_response",
           "ingest_provider_speech", "provider_label", "provider_provenance", "retime_cues", "validate_image_bytes"]
