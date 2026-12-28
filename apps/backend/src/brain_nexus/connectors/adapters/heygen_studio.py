"""HeyGen beyond avatars: generated clips, HyperFrames renders and native speech (Mission 44, operator OP-11, beyond RC4).

Pure request builders and answer readers; ``HeyGenAdapter`` sends them. Read from the public documentation on 2026-12-25
(not owner-verified, never called):

* **HeyGen Video 1** ``POST /v3/models/videos`` ``{"model": "heygen-video-1", "mode": "text_to_video", "prompt",
  "prompt_enhancement", "resolution", "duration", "aspect_ratio"}``; poll ``GET /v3/models/videos/{video_id}``. Duration
  5..30 s; above 15 s every second uses a dearer "long-video rate" (not published), and 1080p / 2k cost three times the
  768p rate, so one request here is at most 15 s at the pinned resolution.
* **HyperFrames** ``POST /v3/hyperframes/renders`` renders OUR HTML project, frame by frame ("same input, identical
  output"); nothing interprets a prompt. Poll ``GET /v3/hyperframes/renders/{render_id}``: ``queued | rendering |
  completed | failed``. ``strict_variables`` makes an undeclared or wrongly typed value fail the render uncharged.
* **HeyGen speech** ``POST /v3/models/audio/tts`` ``{"voice_id", "text", "model", "language"}`` answers
  ``{"audio_url", "duration"}`` at once; WAV unless ``output_format`` is given; at most 10,000 characters.

All three accept ``Idempotency-Key`` or answer immediately; the speech page names no such header, so an unclear speech
answer is UNCERTAIN and never sent again. Video Agent, translation, lipsync and clipping have documented endpoints too;
``CAPABILITIES`` says why they are not used.
"""

from __future__ import annotations

import base64
import math
import re
from typing import Any

from brain_nexus.connectors.provider_types import ErrorKind, ProviderError, ProviderRequest

VIDEO_1 = "heygen-video-1"
HYPERFRAMES = "hyperframes-render"  # our name for the product in routes and rates; HyperFrames has no model id to send
VOICE_1 = "heygen-voice-1"
CLIP_KINDS = {"generated": VIDEO_1, "composition": HYPERFRAMES}
CLIP_RESOLUTIONS = {VIDEO_1: ("480p", "768p", "1080p", "2k"), HYPERFRAMES: ("1080p", "4k")}
VIDEO_1_ASPECTS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
FRAME_ASPECTS = ("16:9", "9:16", "1:1", "4:5")
VIDEO_1_SECONDS = (5, 15)            # documented 5..30; above 15 s an unpublished dearer rate applies
VIDEO_1_PROMPT = 5000                # documented 16,000 (another page says 32,000); the gateway's text bound is lower
MAX_PROJECT_BYTES = 4 * 1024 * 1024  # sent inline; HeyGen's own inline limit is not published
MAX_VARIABLES = 60
SPEECH_CHARS = 5000                  # documented 10,000
SPEECH_LANGUAGES = ("en", "hi")
_VAR = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")

# what the documentation offers, and what this product does with it (shown to the Super Admin)
CAPABILITIES: tuple[dict[str, str], ...] = (
    {"key": "avatar_6", "name": "Avatar 6", "status": "used", "note": "premium presenter"},
    {"key": "avatar_iii", "name": "Avatar 3", "status": "used", "note": "economical presenter"},
    {"key": "video_1", "name": "HeyGen Video 1", "status": "used", "note": "generated background scenes"},
    {"key": "hyperframes", "name": "HyperFrames", "status": "used",
     "note": "motion graphics from our own page; every figure must be in the approved evidence"},
    {"key": "voice_1", "name": "HeyGen Voice 1", "status": "optional", "note": "narration when a brand chooses it"},
    {"key": "lipsync", "name": "Lipsync", "status": "not_used",
     "note": "documented API; new speech on a finished clip. Useful later for a second language of the same clip"},
    {"key": "video_agent", "name": "Video Agent", "status": "not_used",
     "note": "documented API; it writes words and scenes itself, so approved copy and evidence could not be kept"},
    {"key": "translation", "name": "Video translation", "status": "not_used",
     "note": "documented API; the translated words would skip our review. Hindi pieces are written in Hindi instead"},
    {"key": "clipping", "name": "AI clipping", "status": "not_used",
     "note": "documented API; it cuts existing long videos. Not useful until approved long videos exist"},
)


def _bad(why: str) -> ProviderError:
    return ProviderError(ErrorKind.INVALID_REQUEST, why)


def clip_problem(r: ProviderRequest) -> str | None:
    """Shape of a clip that is not an avatar (``options.clip_kind``); called by the gateway before it reserves."""
    o = r.options
    kind = o.get("clip_kind")
    if kind not in CLIP_KINDS:
        return "options.clip_kind must be generated or composition"
    if len(r.input_texts) != 1 or not r.input_texts[0].strip() or len(r.input_texts[0]) > VIDEO_1_PROMPT or r.messages:
        return f"a clip carries exactly one description of 1..{VIDEO_1_PROMPT} characters in input_texts"
    s, bound = o.get("seconds"), o.get("max_duration_s")
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in (s, bound)) or bound < s:
        return "options.seconds and options.max_duration_s (not below it) are required whole seconds"
    if kind == "generated":
        lo, hi = VIDEO_1_SECONDS
        if not lo <= s <= hi:
            return f"a generated clip runs {lo}..{hi} seconds"
        if o.get("aspect_ratio") not in VIDEO_1_ASPECTS:
            return "unsupported aspect ratio for a generated clip"
        return None
    if s > 120:
        return "a composition runs at most 120 seconds"
    if o.get("aspect_ratio") not in FRAME_ASPECTS:
        return "unsupported aspect ratio for a composition"
    if not isinstance(o.get("project_sha256"), str) or not _SHA.match(o["project_sha256"]):
        return "options.project_sha256 (the stored composition) is required"
    v = o.get("variables")
    if not isinstance(v, dict) or len(v) > MAX_VARIABLES or any(
            not _VAR.match(str(k)) or not isinstance(x, str) or len(x) > 500 for k, x in v.items()):
        return "options.variables must map names to text"
    return None


def clip_body(r: ProviderRequest, resolution: str | None, *, project: bytes | None, title: str) -> dict[str, Any]:
    """The documented request body. ``resolution`` is the pinned one the owner verified a price for."""
    if (why := clip_problem(r)) is not None:
        raise _bad(why)
    o = r.options
    model = CLIP_KINDS[o["clip_kind"]]
    if r.model_id != model or resolution not in CLIP_RESOLUTIONS[model]:
        raise _bad(f"{model} is not configured for this adapter (PENDING_OWNER)")
    if o["clip_kind"] == "generated":
        body: dict[str, Any] = {"model": VIDEO_1, "mode": "text_to_video", "prompt": r.input_texts[0],
                                "prompt_enhancement": "quality", "resolution": resolution, "duration": o["seconds"],
                                "aspect_ratio": o["aspect_ratio"], "callback_id": r.idempotency_key[:256]}
        if isinstance(o.get("seed"), int) and not isinstance(o["seed"], bool) and 0 <= o["seed"] < 2 ** 32:
            body["seed"] = o["seed"]
        return body
    if not project or len(project) > MAX_PROJECT_BYTES or project[:4] != b"PK\x03\x04":
        raise _bad("the composition project is missing, too large or not a ZIP file")
    return {"project": {"type": "base64", "media_type": "application/zip",
                        "data": base64.b64encode(project).decode("ascii")},
            "fps": 30, "quality": "high", "format": "mp4", "resolution": resolution, "aspect_ratio": o["aspect_ratio"],
            "composition": "index.html", "variables": dict(o["variables"]), "strict_variables": True,
            "title": title[:500], "callback_id": r.idempotency_key[:256]}


def clip_paths(kind: str) -> tuple[str, str, str]:
    """(create path, poll path, name of the id in the answer)."""
    if kind == "generated":
        return "/v3/models/videos", "/v3/models/videos/{id}", "video_id"
    return "/v3/hyperframes/renders", "/v3/hyperframes/renders/{id}", "render_id"


def speech_problem(r: ProviderRequest) -> str | None:
    t = r.input_texts[0] if len(r.input_texts) == 1 else ""
    if not t.strip() or len(t) > SPEECH_CHARS:
        return f"speech carries exactly one text of 1..{SPEECH_CHARS} characters"
    if str(r.options.get("language") or "").split("-")[0] not in SPEECH_LANGUAGES:
        return "speech language must be en or hi"
    v = r.options.get("voice_id")
    return None if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", v) else "options.voice_id is required"


def speech_body(r: ProviderRequest) -> dict[str, Any]:
    if (why := speech_problem(r)) is not None:
        raise _bad(why)
    if r.model_id != VOICE_1:
        raise _bad("the HeyGen speech model is not configured (PENDING_OWNER)")
    return {"voice_id": r.options["voice_id"], "text": r.input_texts[0], "model": VOICE_1,
            "language": str(r.options["language"]).split("-")[0]}


def speech_answer(obj: dict[str, Any]) -> tuple[str, float]:
    d = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    url, dur = d.get("audio_url"), d.get("duration")
    if not isinstance(url, str) or not url or isinstance(dur, bool) or not isinstance(dur, (int, float)) \
            or not math.isfinite(dur) or dur <= 0:
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "heygen speech answer has no audio or duration")
    return url, float(dur)


__all__ = ["CAPABILITIES", "CLIP_KINDS", "CLIP_RESOLUTIONS", "HYPERFRAMES", "MAX_PROJECT_BYTES", "SPEECH_CHARS",
           "VIDEO_1", "VIDEO_1_SECONDS", "VOICE_1", "clip_body", "clip_paths", "clip_problem",
           "speech_answer", "speech_body", "speech_problem"]
