"""Pictures and clips by ElevenLabs: the second engine behind the same gateway (Mission 45, V4C04; PROPOSED, sandbox, pre-T00).

It takes the place of the usual maker of pictures (OpenAI) or of moving scenes (HeyGen) when that one is away and a person
decides so (``media.provider_hold``). **It is off as shipped**: no route names a model for it, no price is confirmed and no client
may choose it. All three are decisions of a person; without them the gateway refuses before anything is reserved or sent.

Read from the public documentation on 2026-12-27 (elevenlabs.io/docs/api-reference/flows; not owner-verified, never called):

* ``POST /v1/flows/image`` and ``POST /v1/flows/video`` with ``model_id``, ``prompt``, ``aspect_ratio``, ``resolution`` and for a clip
  ``duration_secs`` and ``generate_audio`` answer ``{"id", "status": "pending"}``. Unknown fields are refused.
* ``GET`` of the same path with the id answers ``pending | generating | completed | failed``; ``completed`` carries ``content_url``
  (signed, about an hour) and ``content_mime_type``. "Failed generations are not charged."
* it needs the Pro plan or a higher one, else ``402``; it is charged in credits, whose number depends on model and settings and is
  not published for each. No header against a double order is documented, so an unclear answer is never sent again.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from brain_nexus.connectors.adapters.heygen_adapter import host_allowed, sniff_image
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ErrorKind,
    MediaAssetRef,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    Usage,
)

# models of other makers than the first engines: an outage of OpenAI also stops a GPT picture that is ordered here
PICTURE_MODELS = frozenset({"gemini-3-pro-image", "gemini-3.1-flash-image"})
CLIP_MODELS = frozenset({"bytedance-seedance-v2.5", "bytedance-seedance-v2", "bytedance-seedance-v2-fast"})
PICTURE_ASPECT = {"1024x1024": "1:1", "1024x1536": "2:3", "1536x1024": "3:2"}  # the sizes a picture has a confirmed ceiling for
PICTURE_RESOLUTION = {"low": "1K", "medium": "1K", "high": "2K"}
CLIP_ASPECTS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
CLIP_RESOLUTION = "720p"     # one resolution, so that one confirmed price a second is enough
CLIP_SECONDS = (5, 15)       # our bound; the documentation names no longest clip, a refusal there costs nothing
PROMPT_CHARS = 5000
HOSTS = ("storage.googleapis.com", "elevenlabs.io")  # the documented example of ``content_url``, and their own
FIRST_WAIT_S, LONGEST_WAIT_S = 3.0, 30.0
MAX_BYTES = 200 * 1024 * 1024
_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_KEEP_ASKING = frozenset({ErrorKind.RATE_LIMITED, ErrorKind.SERVER_ERROR, ErrorKind.CONNECT_TIMEOUT, ErrorKind.READ_TIMEOUT})


def _words(r: ProviderRequest) -> str:
    return "\n".join([*r.input_texts, *(p.text or "" for m in r.messages for p in m.parts if p.kind == "text")]).strip()


def problem(r: ProviderRequest) -> str | None:
    """Shape of a picture or clip for this engine; the gateway asks before it reserves anything."""
    if not 0 < len(_words(r)) <= PROMPT_CHARS or any(p.kind != "text" for m in r.messages for p in m.parts):
        return f"a picture or clip carries one description of 1..{PROMPT_CHARS} characters"
    o = r.options
    if r.operation is Operation.IMAGE:
        if o.get("size") not in PICTURE_ASPECT or o.get("quality") not in PICTURE_RESOLUTION or o.get("n", 1) != 1:
            return "a picture needs one of the three standard sizes, a named quality and is ordered one at a time"
        return None
    if o.get("clip_kind") != "generated":
        return "this engine makes generated scenes only: no presenter and no composition"
    s, bound = o.get("seconds"), o.get("max_duration_s")
    if any(isinstance(x, bool) or not isinstance(x, int) for x in (s, bound)) or bound < s or not CLIP_SECONDS[0] <= s <= CLIP_SECONDS[1]:
        return f"a generated clip runs {CLIP_SECONDS[0]}..{CLIP_SECONDS[1]} whole seconds, within its bound"
    return None if o.get("aspect_ratio") in CLIP_ASPECTS else "unsupported aspect ratio for a generated clip"


def body(r: ProviderRequest) -> tuple[str, dict[str, Any]]:
    """(path, documented body). Raises ``INVALID_REQUEST``; nothing was sent then."""
    if (why := problem(r)) is not None:
        raise ProviderError(ErrorKind.INVALID_REQUEST, why)
    picture = r.operation is Operation.IMAGE
    if r.model_id not in (PICTURE_MODELS if picture else CLIP_MODELS):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "this model is not one the product orders here (PENDING_OWNER)")
    o, out = r.options, {"model_id": r.model_id, "prompt": _words(r)}
    if picture:
        return "/v1/flows/image", {**out, "aspect_ratio": PICTURE_ASPECT[o["size"]], "resolution": PICTURE_RESOLUTION[o["quality"]]}
    # the piece has a sound of its own
    return "/v1/flows/video", {**out, "aspect_ratio": o["aspect_ratio"], "resolution": CLIP_RESOLUTION, "duration_secs": o["seconds"], "generate_audio": False}


def _json(data: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        obj = None
    return obj if isinstance(obj, dict) else {}


def _file(client: Any, url: str, gen: str) -> bytes:
    """The finished file, without the key: the address is signed. It is paid already, whatever happens here."""
    from brain_nexus.connectors.adapters.heygen_adapter import TransportError

    def paid(kind: ErrorKind, why: str) -> ProviderError:
        return ProviderError(kind, why, charge=ChargeStatus.CONFIRMED, provider_request_ref=gen)

    if not host_allowed(url, HOSTS):
        raise paid(ErrorKind.RESPONSE_INVALID, "the finished file lies at an address that is not known")
    try:
        got = client._transport.request("GET", url, headers={"Accept": "image/*, video/mp4"}, body=None, connect_timeout_s=client.config.connect_timeout_s,
                                        read_timeout_s=client.config.read_timeout_s, max_bytes=MAX_BYTES)
    except TransportError:
        raise paid(ErrorKind.READ_TIMEOUT, "the finished file could not be loaded") from None
    if got.status != 200 or not got.body:
        raise paid(ErrorKind.RESPONSE_INVALID, f"the finished file could not be loaded (http {got.status})")
    return got.body


def execute(client: Any, r: ProviderRequest, sink: Callable[[bytes, str, dict[str, Any]], MediaAssetRef], *, timeout_s: float, cancel: CancelToken,
            synthetic: bool, clock: Callable[[], float], sleep: Callable[[float], None] = time.sleep) -> ProviderResponse:
    """One order: send, ask until it is finished or the time is over, load, check, store. Never sent twice."""
    from brain_nexus.media.inspect import inspect_bytes

    path, sent = body(r)
    if cancel.cancelled:
        raise ProviderError(ErrorKind.CANCELLED, "cancelled before send")
    t0 = clock()
    end, wait = t0 + max(0.0, timeout_s), FIRST_WAIT_S
    gen = _json(client._send("POST", path, body=sent, accept="application/json", max_bytes=1024 * 1024, charge_bearing=True).body).get("id")
    if not isinstance(gen, str) or not _ID.match(gen):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "elevenlabs took the order without an id", charge=ChargeStatus.POSSIBLE)

    def unclear(kind: ErrorKind, why: str) -> ProviderError:
        return ProviderError(kind, why, charge=ChargeStatus.POSSIBLE, provider_request_ref=gen)

    while True:
        if cancel.cancelled:
            raise unclear(ErrorKind.CANCELLED, "cancelled after the order; it may still be billed")
        if (left := end - clock()) <= 0:
            raise unclear(ErrorKind.READ_TIMEOUT, "not finished within the allowed time; it can be read later by its id")
        sleep(min(wait, left))
        wait = min(wait * 2, LONGEST_WAIT_S)
        try:
            now = _json(client._send("GET", f"{path}/{gen}", body=None, accept="application/json", max_bytes=1024 * 1024, charge_bearing=False).body)
        except ProviderError as e:
            if e.kind in _KEEP_ASKING:
                continue  # asking is free
            raise unclear(e.kind, f"the state of the order could not be read ({e.message})") from None
        if now.get("status") == "completed":
            break
        if now.get("status") == "failed":  # documented: not charged
            why = str(now.get("failure_reason") or "unknown")
            raise ProviderError(ErrorKind.CONTENT_POLICY if why == "moderated" else ErrorKind.QUOTA_EXHAUSTED if why == "charging_failed" else ErrorKind.RESPONSE_INVALID,
                                f"elevenlabs could not make it ({why if _ID.match(why) else 'unknown'})", charge=ChargeStatus.NONE, provider_request_ref=gen)
    data = _file(client, str(now.get("content_url") or ""), gen)
    picture = r.operation is Operation.IMAGE
    mime = sniff_image(data) if picture else "video/mp4" if data[4:8] == b"ftyp" else None
    if mime is None:
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "the finished file is not the kind that was ordered", charge=ChargeStatus.CONFIRMED, provider_request_ref=gen)
    ms = None if picture else inspect_bytes(data).duration_ms
    units = 1
    if not picture:
        if not ms:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "the length of the finished clip cannot be read", charge=ChargeStatus.CONFIRMED, provider_request_ref=gen)
        units = max(int(r.options["seconds"]), -(-ms // 1000))
        if units > int(r.options["max_duration_s"]):
            raise ProviderError(ErrorKind.BUDGET_EXCEEDED, "the clip is longer than what was reserved", charge=ChargeStatus.CONFIRMED, provider_request_ref=gen)
    asset = sink(data, mime, {"duration_ms": ms, "provider_id": r.provider_id, "model_id": r.model_id, "request_id": gen, "synthetic": synthetic})
    return ProviderResponse(idempotency_key=r.idempotency_key, provider_id=r.provider_id, model_id=r.model_id, operation=r.operation, asset=asset,
                            output_json={"resolution": sent["resolution"], "synthetic": synthetic}, usage=Usage(input_units=0, output_units=units, cost_status="ESTIMATED"),
                            provider_request_ref=gen, latency_ms=int((clock() - t0) * 1000), synthetic=synthetic)


__all__ = ["CLIP_MODELS", "CLIP_SECONDS", "PICTURE_ASPECT", "PICTURE_MODELS", "body", "execute", "problem"]
