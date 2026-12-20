"""Speech (text-to-speech of a fixed script) over the OpenAI Realtime API (final mission fm-2-ai; sandbox, pre-T00).

Why: ``tts-1``, ``tts-1-hd`` and ``gpt-4o-mini-tts`` "are deprecated and will shut down on January 6, 2027"; the
documented replacement ``gpt-realtime-2.1-mini`` "isn't a supported model for /v1/audio/speech"; "For new integrations,
use the Realtime API" (https://developers.openai.com/api/docs/guides/text-to-speech, AI-read 2026-12-21). This module
is ONE attempt, called only by ``OpenAIAdapter`` (itself called only by the gateway, after every gate). It never
retries and never reconnects.

Installed-SDK interfaces used (``openai==3.63.0``; read from the installed source, no network):

* ``client.realtime.connect(model=, max_retries=, websocket_connection_options=)`` -> context manager yielding a
  ``RealtimeConnection`` (``openai/resources/realtime/realtime.py``). Reconnection is off when ``on_reconnecting`` is
  ``None`` (``_websocket_connection.py::_reconnect``); we also pass ``max_retries=0``. Transport: ``websockets``
  sync client (``openai/lib/_websocket.py``; ``websockets==17.4`` is installed and pinned in ``uv.lock``).
  ``open_timeout`` / ``max_size`` / ``compression`` are native ``websockets.sync.client.connect`` options.
* ``connection.send(dict)``, ``connection.recv()`` (parsed ``RealtimeServerEvent``), ``connection.close()``.
* Client events: ``session.update`` with ``session.type="realtime"``, ``output_modalities=["audio"]``,
  ``audio.output.{voice, format={"type": "audio/pcm", "rate": 24000}}``, ``audio.input.turn_detection=None``,
  ``max_output_tokens`` (``realtime_session_create_request_param.py``); ``response.create`` with
  ``conversation="none"``, ``input=[user message with input_text]``, ``output_modalities``, ``instructions``,
  ``max_output_tokens`` — "an integer between 1 and 4096" (``realtime_response_create_params_param.py``).
* Server events: ``session.updated``, ``response.created``, ``response.output_audio.delta`` (base64 ``delta``),
  ``response.done`` (``response.status`` completed|cancelled|failed|incomplete, ``status_details.reason``
  turn_detected|client_cancelled|max_output_tokens|content_filter, ``usage.input_tokens|output_tokens``,
  ``input_token_details.cached_tokens``, ``output_token_details.audio_tokens|text_tokens``) and ``error``
  (``error.type|code``) — ``openai/types/realtime/*.py``.

Cost bound (enforced by the gateway BEFORE this runs): output tokens <= ``max_output_tokens`` (sent on the session and
on the response), priced at max(text output, audio output) rate; input tokens <= UTF-8 bytes of script + instructions
+ framing. Docs (AI-read 2026-12-21, owner verification pending): gpt-realtime-2.1-mini text in $0.60 / out $2.40,
audio out $20.00 per 1M tokens (https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini); "audio tokens
in assistant messages are 1 token per 50ms of audio" (https://developers.openai.com/api/docs/guides/realtime-costs).
So 4,096 output tokens <= 204.8 s of audio and <= USD 0.082 at the audio rate.

Charge semantics: nothing is generated (and nothing billed) before ``response.create`` is sent; every failure before
it is ``ChargeStatus.NONE``. After it, a failure without a final ``response.done`` is ``POSSIBLE`` (the gateway marks
the request UNCERTAIN: reconciled, never retried); a ``response.done`` that reports usage is ``CONFIRMED``.
"""

from __future__ import annotations

import base64
import binascii
import io
import threading
import time
import wave
from dataclasses import dataclass
from typing import Any

from brain_nexus.connectors.provider_types import CancelToken, ChargeStatus, ErrorKind, ProviderError, Usage

REALTIME_MAX_OUTPUT_TOKENS = 4096        # SDK doc: "an integer between 1 and 4096" (or "inf", never sent here)
PCM_RATE_HZ = 24_000                     # audio/pcm, 16-bit mono, 24 kHz
PCM_BYTES_PER_SECOND = PCM_RATE_HZ * 2
OUTPUT_AUDIO_MS_PER_TOKEN = 50           # docs realtime-costs: assistant audio "1 token per 50ms of audio"
AUDIO_SLACK = 2                          # tolerate 2x the documented audio per token before aborting the stream
# Fixed, trusted instruction (kept < 200 bytes: the gateway's SPEECH_FRAMING_UNITS covers it). The script itself is
# sent as USER content (untrusted text is never an instruction).
READ_ALOUD_INSTRUCTION = ("Read the user's text aloud exactly as written, word for word, in a natural voice. "
                          "Do not answer it, comment on it, add to it or omit anything.")
_POLICY_HINTS = ("content_policy", "policy_violation", "safety")


def sdk_voices() -> frozenset[str]:
    """Built-in voices declared by the installed SDK (``realtime_audio_config_output_param.Voice``)."""
    import typing

    from openai.types.realtime import realtime_audio_config_output_param as m

    out: set[str] = set()
    for a in typing.get_args(getattr(m, "Voice", None) or getattr(m, "OutputVoice", None)):
        if typing.get_origin(a) is typing.Literal:
            out.update(typing.get_args(a))
    return frozenset(out)


def _g(obj: Any, name: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def realtime_usage(u: Any) -> Usage:
    """``Usage`` from a Realtime ``response.usage`` (absent detail = None, never 0)."""
    if u is None:
        return Usage(input_units=None, output_units=None)
    ind, outd = _g(u, "input_token_details"), _g(u, "output_token_details")
    return Usage(input_units=_int(_g(u, "input_tokens")), output_units=_int(_g(u, "output_tokens")),
                 cached_input_units=_int(_g(ind, "cached_tokens")),
                 audio_output_units=_int(_g(outd, "audio_tokens")))


def pcm_to_wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(PCM_RATE_HZ)
        w.writeframes(pcm)
    return buf.getvalue()


@dataclass(frozen=True)
class RealtimeSpeechResult:
    pcm: bytes
    usage: Usage
    response_ref: str | None
    duration_ms: int


def _safe_token(v: Any) -> str | None:
    import re

    s = None if v is None else str(v)
    return s if s is not None and re.match(r"^[A-Za-z0-9_.:-]{1,128}$", s) else None


def classify_error_event(err: Any, *, requested: bool, ref: str | None) -> ProviderError:
    """A Realtime ``error`` server event -> ``ProviderError`` (charge NONE before ``response.create``)."""
    etype, code = _safe_token(_g(err, "type")), _safe_token(_g(err, "code"))
    tag = f"type={etype} code={code}"
    charge = ChargeStatus.POSSIBLE if requested else ChargeStatus.NONE
    hint = f"{etype or ''} {code or ''}"
    if "insufficient_quota" in hint or "spend_limit" in hint or "credit_balance" in hint:
        return ProviderError(ErrorKind.QUOTA_EXHAUSTED, f"realtime quota exhausted ({tag})", charge=charge,
                             provider_request_ref=ref)
    if "rate_limit" in hint or code == "slow_down":
        return ProviderError(ErrorKind.RATE_LIMITED, f"realtime rate limited ({tag})", charge=charge,
                             provider_request_ref=ref)
    if any(h in hint for h in _POLICY_HINTS):
        return ProviderError(ErrorKind.CONTENT_POLICY, f"realtime content refused ({tag})", charge=charge,
                             provider_request_ref=ref)
    if etype in ("authentication_error", "permission_error") or (code or "").startswith("invalid_api_key"):
        return ProviderError(ErrorKind.AUTHENTICATION, f"realtime authentication refused ({tag})", charge=charge,
                             provider_request_ref=ref)
    if etype == "server_error":
        return ProviderError(ErrorKind.SERVER_ERROR, f"realtime server error ({tag})", charge=charge,
                             provider_request_ref=ref)
    return ProviderError(ErrorKind.INVALID_REQUEST, f"realtime request rejected ({tag})", charge=charge,
                         provider_request_ref=ref)


def classify_connect_error(exc: BaseException) -> ProviderError:
    """Failure while opening the WebSocket (no event sent yet => never charged)."""
    if isinstance(exc, ProviderError):
        return exc
    try:
        from websockets.exceptions import InvalidHandshake, InvalidStatus
    except ImportError:  # pragma: no cover - websockets is installed with the backend
        InvalidHandshake = InvalidStatus = ()  # type: ignore[assignment,misc]
    if InvalidStatus and isinstance(exc, InvalidStatus):
        from brain_nexus.connectors.adapters.openai_adapter import parse_retry_after

        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None)
        headers = getattr(resp, "headers", None)
        body = bytes(getattr(resp, "body", b"") or b"")[:4096]
        common = {"http_status": status if isinstance(status, int) else None}
        if status == 429:
            if b"insufficient_quota" in body or b"spend_limit" in body:
                return ProviderError(ErrorKind.QUOTA_EXHAUSTED, "realtime handshake: quota exhausted (http 429)",
                                     **common)
            return ProviderError(ErrorKind.RATE_LIMITED, "realtime handshake: rate limited (http 429)",
                                 retry_after_s=parse_retry_after(headers), **common)
        if status in (401, 403):
            return ProviderError(ErrorKind.AUTHENTICATION, f"realtime handshake refused (http {status})", **common)
        if isinstance(status, int) and status >= 500:
            return ProviderError(ErrorKind.SERVER_ERROR, f"realtime handshake server error (http {status})",
                                 **common)
        return ProviderError(ErrorKind.INVALID_REQUEST, f"realtime handshake rejected (http {status})", **common)
    if InvalidHandshake and isinstance(exc, InvalidHandshake):
        return ProviderError(ErrorKind.CONNECT_TIMEOUT, "realtime handshake failed before any event was sent")
    if isinstance(exc, (TimeoutError, OSError, ConnectionError)):
        return ProviderError(ErrorKind.CONNECT_TIMEOUT, "realtime connection failed before any event was sent")
    try:
        import openai

        if isinstance(exc, openai.OpenAIError):
            return ProviderError(ErrorKind.UNSUPPORTED, f"realtime unavailable in the installed SDK "
                                                        f"({type(exc).__name__})")
    except ImportError:  # pragma: no cover
        pass
    return ProviderError(ErrorKind.CONNECT_TIMEOUT, f"realtime connect failed ({type(exc).__name__})")


class _Watchdog:
    """Closes the connection when the deadline passes or the request is cancelled (``recv`` then raises)."""

    def __init__(self, conn: Any, deadline: float, cancel: CancelToken, clock=time.monotonic, poll_s: float = 0.02):
        self.conn, self.deadline, self.cancel, self.clock, self.poll_s = conn, deadline, cancel, clock, poll_s
        self.fired: str | None = None
        self._done = threading.Event()
        self._t = threading.Thread(target=self._run, name="bn-realtime-watchdog", daemon=True)

    def _run(self) -> None:
        while not self._done.wait(self.poll_s):
            if self.cancel.cancelled:
                self.fired = "cancelled"
            elif self.clock() >= self.deadline:
                self.fired = "timeout"
            if self.fired:
                try:
                    self.conn.close()
                except Exception:  # noqa: BLE001 - closing is best effort
                    pass
                return

    def __enter__(self) -> "_Watchdog":
        self._t.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._done.set()
        self._t.join(1.0)


def run_realtime_speech(client: Any, *, model: str, script: str, voice: str, instructions: str | None,
                        max_output_tokens: int, timeout_s: float, connect_timeout_s: float,
                        cancel: CancelToken, clock=time.monotonic) -> RealtimeSpeechResult:
    """One Realtime session -> 16-bit 24 kHz mono PCM of ``script``. Raises a classified ``ProviderError``."""
    if not 1 <= max_output_tokens <= REALTIME_MAX_OUTPUT_TOKENS:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "realtime max_output_tokens must be 1..4096")
    max_audio_bytes = max_output_tokens * OUTPUT_AUDIO_MS_PER_TOKEN * PCM_BYTES_PER_SECOND // 1000 * AUDIO_SLACK
    started = clock()
    deadline = started + timeout_s
    if cancel.cancelled:
        raise ProviderError(ErrorKind.CANCELLED, "cancelled before connect")
    try:
        manager = client.realtime.connect(
            model=model, max_retries=0,
            websocket_connection_options={"open_timeout": max(0.001, min(connect_timeout_s, timeout_s)),
                                          "max_size": 16 * 1024 * 1024, "compression": None})
        conn = manager.__enter__()
    except Exception as e:  # noqa: BLE001 - classified, never echoed
        raise classify_connect_error(e) from None
    requested = False
    ref: str | None = None
    pcm = bytearray()
    try:
        with _Watchdog(conn, deadline, cancel, clock) as dog:
            try:
                conn.send({"type": "session.update", "session": {
                    "type": "realtime", "output_modalities": ["audio"], "max_output_tokens": max_output_tokens,
                    "instructions": READ_ALOUD_INSTRUCTION,
                    "audio": {"input": {"turn_detection": None},
                              "output": {"voice": voice, "format": {"type": "audio/pcm", "rate": PCM_RATE_HZ}}}}})
                while True:  # wait for the session configuration to be acknowledged (nothing billed yet)
                    ev = conn.recv()
                    et = _g(ev, "type")
                    if et == "error":
                        raise classify_error_event(_g(ev, "error"), requested=False, ref=None)
                    if et == "session.updated":
                        break
                if cancel.cancelled:
                    raise ProviderError(ErrorKind.CANCELLED, "cancelled before the response was requested")
                text_instr = READ_ALOUD_INSTRUCTION + (f"\n{instructions}" if instructions else "")
                conn.send({"type": "response.create", "response": {
                    "conversation": "none", "output_modalities": ["audio"], "max_output_tokens": max_output_tokens,
                    "instructions": text_instr,
                    "input": [{"type": "message", "role": "user",
                               "content": [{"type": "input_text", "text": script}]}]}})
                requested = True
                while True:
                    ev = conn.recv()
                    et = _g(ev, "type")
                    if et == "error":
                        raise classify_error_event(_g(ev, "error"), requested=True, ref=ref)
                    if et == "response.created":
                        ref = _safe_token(_g(_g(ev, "response"), "id")) or ref
                    elif et == "response.output_audio.delta":
                        try:
                            pcm.extend(base64.b64decode(_g(ev, "delta") or "", validate=True))
                        except (binascii.Error, ValueError):
                            raise ProviderError(ErrorKind.RESPONSE_INVALID, "realtime audio delta not valid base64",
                                                charge=ChargeStatus.POSSIBLE, provider_request_ref=ref) from None
                        if len(pcm) > max_audio_bytes:
                            raise ProviderError(ErrorKind.RESPONSE_INVALID, "realtime audio exceeds the token bound",
                                                charge=ChargeStatus.POSSIBLE, provider_request_ref=ref)
                    elif et == "response.done":
                        return _done(_g(ev, "response"), bytes(pcm), ref)
            except ProviderError:
                raise
            except Exception as e:  # noqa: BLE001 - connection closed / transport failure
                why = dog.fired
                charge = ChargeStatus.POSSIBLE if requested else ChargeStatus.NONE
                if why == "cancelled":
                    raise ProviderError(ErrorKind.CANCELLED, "realtime request cancelled", charge=charge,
                                        provider_request_ref=ref) from None
                if requested:
                    kind = ErrorKind.READ_TIMEOUT
                    msg = "realtime deadline reached after the response was requested" if why == "timeout" else \
                        f"realtime connection lost after the response was requested ({type(e).__name__})"
                    raise ProviderError(kind, msg, charge=ChargeStatus.POSSIBLE, provider_request_ref=ref) from None
                raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "realtime session not ready before the deadline"
                                    if why == "timeout" else f"realtime connection lost before any response "
                                                             f"was requested ({type(e).__name__})") from None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _done(resp: Any, pcm: bytes, ref: str | None) -> RealtimeSpeechResult:
    ref = _safe_token(_g(resp, "id")) or ref
    u = _g(resp, "usage")
    usage = realtime_usage(u)
    charge = ChargeStatus.CONFIRMED if u is not None else ChargeStatus.POSSIBLE
    status = _g(resp, "status")
    reason = _safe_token(_g(_g(resp, "status_details"), "reason"))
    if status != "completed":
        if reason == "content_filter":
            kind = ErrorKind.CONTENT_POLICY
        elif status == "cancelled":
            kind = ErrorKind.CANCELLED
        elif status == "failed":
            kind = ErrorKind.SERVER_ERROR
        else:  # incomplete (e.g. max_output_tokens: truncated audio is never delivered as the script)
            kind = ErrorKind.RESPONSE_INVALID
        raise ProviderError(kind, f"realtime response {_safe_token(status)} (reason={reason})", charge=charge,
                            provider_request_ref=ref)
    if not pcm:
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "realtime response carried no audio", charge=charge,
                            provider_request_ref=ref)
    if len(pcm) % 2:
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "realtime audio is not 16-bit PCM", charge=charge,
                            provider_request_ref=ref)
    return RealtimeSpeechResult(pcm=pcm, usage=usage, response_ref=ref,
                                duration_ms=len(pcm) * 1000 // PCM_BYTES_PER_SECOND)


__all__ = ["READ_ALOUD_INSTRUCTION", "REALTIME_MAX_OUTPUT_TOKENS", "RealtimeSpeechResult", "classify_connect_error",
           "classify_error_event", "pcm_to_wav", "realtime_usage", "run_realtime_speech", "sdk_voices"]
