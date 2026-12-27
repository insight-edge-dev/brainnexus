"""HeyGen provider adapter (2026-12-21, office HeyGen lane, sandbox, pre-T00). Ships DISABLED.

Authority: RC4 procurement row **P06 HeyGen API, SCOPE_AFTER_APPROVAL, owner L04**: "Developer API prepaid usage;
avatar capacity only if selected/needed ... check API entitlement, consent, reuse, rights, output QA and clip unit
economics. No consumer subscription substitution." Tool tag "HeyGen pilot" on A19 C052 (YouTube long-form; the C080
Instagram / C090 Facebook tags are for platforms that are OFF/EXCLUDED). Master spec (batch F1 note): "consented avatar
only; asynchronous; reconcile a duplicate request before retry; hash the output."

API facts used here (AI-read 2026-12-21 from developers.heygen.com; NOT owner-verified; v1/v2 ended 2026-10-31).
Re-read 2026-12-21 (home lane B) against reference/create-video, reference/get-video, reference/delete-video,
docs/webhooks, docs/webhook-events, docs/error-codes, docs/usage-limits; differences fixed below are marked [B-2026-12-21]:

* base ``https://api.heygen.com``; header ``X-Api-Key`` (``x-api-key``; a Bearer token is also accepted, not used);
  errors ``{"error": {"code", "message", "param", "doc_url", "errors", "request_id"}}`` and ``X-HeyGen-Request-Id``.
* create ``POST /v3/videos`` with ``type: "avatar"``, ``avatar_id``, ``script``, ``voice_id``, ``engine: {"type": <id>}``
  (``avatar_iii | avatar_iv | avatar_v | heygen-avatar-6 | heygen-avatar-6-turbo``; omitted = Avatar IV until
  2027-01-01, then Avatar 6, so it is always sent), ``resolution`` (``720p|1080p|4k``, default 720p; **4k only for
  Avatar III digital twins / studio avatars** [B-2026-12-21]; ``2k`` appears only in the service-tier text for
  Avatar 6 -> PENDING_OWNER), ``aspect_ratio`` (``16:9 9:16 4:5 5:4 1:1 auto``), ``service_tier`` (``default``;
  ``fast`` is billed 2x and is refused here), optional ``title`` / ``callback_id`` / ``voice_settings`` /
  ``output_format`` (``mp4`` | ``webm``) / ``caption`` (``{"file_format": "srt"}``; a sidecar comes back as
  ``subtitle_url``; ``style`` would burn captions in and is never sent). Unknown body fields are rejected by HeyGen
  (``additionalProperties: false``). Response ``data.video_id`` + initial ``status`` (e.g. ``waiting``).
  Header ``Idempotency-Key`` (``^[A-Za-z0-9_:.-]{1,255}$``): a repeat within 24 h replays the original response
  (even if the body differs slightly), per endpoint; a concurrent repeat gets 409 ``request_in_progress``.
* status ``GET /v3/videos/{id}``: ``status`` in ``pending|processing|completed|failed`` (``waiting`` on create;
  ``cancelled`` is tolerated, not documented on get-video), ``video_url`` / ``thumbnail_url`` / ``gif_url`` /
  ``subtitle_url`` / ``captioned_video_url`` (presigned; expiry not documented -> re-read for a fresh URL),
  ``duration`` (seconds), ``created_at`` / ``completed_at`` (unix), ``failure_code`` / ``failure_message``.
* limits (docs/usage-limits): script <= 5,000 characters; 30 min per scene; Pay-As-You-Go 10 concurrent jobs;
  ``POST /v3/videos`` 10/s; ``GET /v3/videos/{id}`` 500/min per user + 600/min per IP; 429 ``rate_limit_exceeded``
  with ``Retry-After`` (integer seconds) and ``X-RateLimit-*``. Failed, cancelled or refused requests are not
  charged (help-center pricing article, updated 2026-12-15); ``503 render_not_started``: "nothing charged".
* cancellation: there is **no cancel endpoint**. ``DELETE /v3/videos/{id}`` "permanently deletes a video and its
  associated files"; whether it stops an in-progress render or refunds credits is not documented -> never called
  automatically (PENDING_OWNER). A locally cancelled submitted render therefore stays billable and is reconciled.
* catalog (free reads): ``GET /v3/avatars/looks`` (``avatar_type``, ``ownership``, ``limit`` <= 50, cursor ``token`` /
  ``next_token``), ``GET /v3/models/audio/voices`` (``type`` private|public, ``limit`` <= 100), ``GET /v3/users/me``
  (``billing_type`` + ``wallet.remaining_balance`` / ``wallet.currency``).

Design (reuses the single provider gateway unchanged in structure):

* ``HeyGenAdapter.execute`` is the ONLY charge-bearing call. It submits with ``Idempotency-Key`` = the gateway's
  idempotency key (so a crash-retry is replayed by HeyGen, never double-billed), polls within the gateway's bounded
  timeout, downloads the MP4 from an allow-listed https host into the adapter's ``asset_sink`` and returns a
  ``MediaAssetRef(kind=VIDEO)``. Any uncertainty after submission (timeout, cancel, download failure, a duration
  above the reserved bound) raises a ``ProviderError`` with ``charge=POSSIBLE|CONFIRMED`` and
  ``provider_request_ref=<video_id>`` -> the gateway records ``UNCERTAIN`` and never re-sends; ``HeyGenClient`` +
  ``retrieve_video`` complete the asset later and the billing approver reconciles the cost.
* ``HeyGenClient`` holds the transport and the key; its read methods never spend. They are still real network calls,
  so callers gate them (``heygen_tool.py`` refuses unless a human runs it with the catalog flag).
* Prices are configuration (``RateSnapshot`` unit ``second``) and stay PENDING_OWNER: the per-engine table is only
  shown on the signed-in dashboard (platform.heygen.com/pricing). Unknown price => the gateway refuses (COST_UNKNOWN).

Security: the key is read once from the env var NAMED in the config and kept only inside the client's header closure;
it never appears in repr, health, errors or logs. Error messages use fixed text plus sanitised codes. Download URLs
are never logged (they are bearer-like presigned URLs).
"""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import quote, urlencode, urlsplit

from brain_nexus.connectors.adapters import heygen_studio as studio
from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.lost_orders import FoundOrder
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ErrorKind,
    MediaAssetRef,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SecretRef,
    Usage,
)

PROVIDER_ID = "heygen"
API_VERSION = "v3"
SUPPORTED = frozenset({Operation.VIDEO, Operation.SPEECH})
MAX_LOOK_PAGES = 400  # of 50 looks: a safety limit of ours, not of HeyGen
ENGINES = frozenset({"avatar_iii", "avatar_iv", "avatar_v", "heygen-avatar-6", "heygen-avatar-6-turbo"})
RESOLUTIONS = frozenset({"720p", "1080p", "2k", "4k"})
_AVATAR6 = frozenset({"heygen-avatar-6", "heygen-avatar-6-turbo"})
ASPECT_RATIOS = frozenset({"16:9", "9:16", "4:5", "5:4", "1:1"})
RUNNING = frozenset({"pending", "processing", "waiting"})  # "waiting" appears in the create-response schema example
_SAFE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_IDEM = re.compile(r"^[A-Za-z0-9_:.-]{1,255}$")
_PROVIDER_ID_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
MAX_RETRY_AFTER_S = 3600.0
AUDIO_UPLOAD_MAX_BYTES = 32 * 1024 * 1024  # Mission 39 lane E: audio-to-video guide "MP3 or WAV, max 32 MB"
# [B-2026-12-21] documented codes (docs/error-codes); the two undocumented legacy names are kept as tolerated aliases
_POLICY_CODES = frozenset({"content_policy_violation", "content_policy_blocked", "avatar_not_usable",
                           "moderation_rejected", "content_moderation"})
_QUOTA_CODES = frozenset({"insufficient_credit", "usage_limit_reached", "subscription_required", "quota_exceeded",
                          "trial_limit_exceeded", "plan_upgrade_required", "workspace_payment_required"})
# provider-side consent / expiry refusals (documented 400 codes): surfaced as CONSENT_* so the job layer HOLDs
CONSENT_CODES = frozenset({"avatar_consent_required", "avatar_expired", "voice_expired"})
NOT_CHARGED_5XX = frozenset({"render_not_started"})  # documented "nothing charged"

AssetSink = Callable[[bytes, str, dict[str, Any]], MediaAssetRef]
Sleeper = Callable[[float], None]
Clock = Callable[[], float]


# ---- transport ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes


class TransportError(Exception):
    """``phase`` is ``connect`` (nothing reached the provider) or ``read`` (the request may have been processed)."""

    def __init__(self, phase: str, message: str):
        super().__init__(message)
        self.phase = phase


class Transport(Protocol):
    def request(self, method: str, url: str, *, headers: Mapping[str, str], body: bytes | None,
                connect_timeout_s: float, read_timeout_s: float, max_bytes: int) -> HttpResponse: ...


class StdlibTransport:
    """``http.client`` over TLS with system CAs; https only; never follows redirects; bounded body size."""

    def request(self, method: str, url: str, *, headers: Mapping[str, str], body: bytes | None,
                connect_timeout_s: float, read_timeout_s: float, max_bytes: int) -> HttpResponse:  # pragma: no cover
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise TransportError("connect", "only https URLs are allowed")
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=connect_timeout_s,
                                           context=ssl.create_default_context())
        try:
            try:
                conn.connect()
            except (OSError, ssl.SSLError) as e:
                raise TransportError("connect", f"connect failed ({type(e).__name__})") from None
            if conn.sock is not None:
                conn.sock.settimeout(read_timeout_s)
            try:
                conn.request(method, path, body=body, headers=dict(headers))
                resp = conn.getresponse()
                data = resp.read(max_bytes + 1)
            except (OSError, socket.timeout, http.client.HTTPException) as e:
                raise TransportError("read", f"request failed after send ({type(e).__name__})") from None
            if len(data) > max_bytes:
                raise TransportError("read", "response body above the size bound")
            return HttpResponse(resp.status, {k.lower(): v for k, v in resp.getheaders()}, data)
        finally:
            conn.close()


# ---- configuration -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class HeyGenAdapterConfig:
    """Non-secret configuration (``providers.heygen`` section of the git-ignored provider config)."""

    provider_id: str = PROVIDER_ID
    enabled: bool = False                                # ships disabled; the gateway also gates the real factory
    api_key_ref: SecretRef = field(default_factory=lambda: SecretRef(env_var="HEYGEN_API_KEY"))
    base_url: str = "https://api.heygen.com"
    connect_timeout_s: float = 5.0
    read_timeout_s: float = 30.0
    poll_interval_s: float = 10.0
    # engine id -> pinned output resolution. The owner verifies ONE rate per engine at THIS resolution; an engine not
    # listed here is refused. Empty by default (PENDING_OWNER).
    engine_resolutions: Mapping[str, str] = field(default_factory=dict)
    # Billing granularity for the cost bound (not documented publicly): 60 = assume whole-minute rounding until the
    # owner confirms otherwise from the dashboard. Used by media/video_tasks.py and by the reported usage units.
    billing_increment_s: int = 60
    max_video_bytes: int = 400 * 1024 * 1024
    # presigned download URLs: https hosts whose name equals or ends with one of these suffixes. AI-INFERRED default,
    # confirmed at owner verification; a refused host leaves the request UNCERTAIN (asset retrievable later).
    download_host_suffixes: tuple[str, ...] = ("heygen.ai", "heygen.com")
    title_prefix: str = "bn-sandbox"
    # [B-2026-12-21] ask for the SRT sidecar (``caption: {"file_format": "srt"}``). Off until the owner confirms on the
    # signed-in price table that captions add no charge (PENDING_OWNER). Captions are never burned in.
    request_captions: bool = False
    # NAME of the env var holding the webhook endpoint secret (never the value; read only by the webhook route)
    webhook_secret_env: str = "HEYGEN_WEBHOOK_SECRET"
    max_sidecar_bytes: int = 8 * 1024 * 1024


def heygen_config_from(data: Mapping[str, Any], *, provider_id: str = PROVIDER_ID) -> HeyGenAdapterConfig:
    """Build the config from ``providers.<id>`` of the provider config file (no secrets in it). Fails closed."""
    sec = (data.get("providers") or {}).get(provider_id)
    if not isinstance(sec, dict):
        raise ValueError(f"provider config has no section for {provider_id}")
    allowed = {"enabled", "api_key_env", "base_url", "connect_timeout_s", "read_timeout_s", "poll_interval_s",
               "engine_resolutions", "billing_increment_s", "max_video_bytes", "download_host_suffixes",
               "title_prefix", "request_captions", "webhook_secret_env", "_comment"}
    if set(sec) - allowed:
        raise ValueError("heygen provider section has unknown keys")
    kw: dict[str, Any] = {}
    if not isinstance(sec.get("enabled", False), bool):
        raise ValueError("enabled must be a boolean")
    kw["enabled"] = sec.get("enabled", False)
    base = sec.get("base_url") or "https://api.heygen.com"
    if urlsplit(base).scheme != "https":
        raise ValueError("base_url must be https")
    kw["base_url"] = base.rstrip("/")
    for k, lo, hi in (("connect_timeout_s", 0.5, 60), ("read_timeout_s", 1, 120), ("poll_interval_s", 1, 120)):
        if sec.get(k) is not None:
            v = sec[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f"{k} must be within {lo}..{hi}")
            kw[k] = float(v)
    er = sec.get("engine_resolutions") or {}
    if not isinstance(er, dict) or any(r not in studio.CLIP_RESOLUTIONS.get(e, RESOLUTIONS if e in ENGINES else ())
                                       for e, r in er.items()):
        raise ValueError("engine_resolutions maps documented engine ids to documented resolutions")
    if any(e in _AVATAR6 and r not in ("1080p", "2k") for e, r in er.items()):
        raise ValueError("Avatar 6 supports only 1080p or 2k")
    if any(r == "4k" and e not in ("avatar_iii", studio.HYPERFRAMES) for e, r in er.items()):
        raise ValueError("4k is documented only for Avatar III digital twins / studio avatars")  # [B-2026-12-21]
    rc = sec.get("request_captions", False)
    if not isinstance(rc, bool):
        raise ValueError("request_captions must be a boolean")
    kw["request_captions"] = rc
    ws = sec.get("webhook_secret_env")
    if ws is not None:
        if not isinstance(ws, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", ws):
            raise ValueError("webhook_secret_env must name an environment variable (the value never goes here)")
        kw["webhook_secret_env"] = ws
    kw["engine_resolutions"] = dict(er)
    inc = sec.get("billing_increment_s", 60)
    if isinstance(inc, bool) or not isinstance(inc, int) or not 1 <= inc <= 60:
        raise ValueError("billing_increment_s must be 1..60")
    kw["billing_increment_s"] = inc
    mvb = sec.get("max_video_bytes", 400 * 1024 * 1024)
    if isinstance(mvb, bool) or not isinstance(mvb, int) or not 1 <= mvb <= 2_000_000_000:
        raise ValueError("max_video_bytes out of range")
    kw["max_video_bytes"] = mvb
    hosts = sec.get("download_host_suffixes")
    if hosts is not None:
        if not isinstance(hosts, list) or not all(isinstance(h, str) and re.fullmatch(r"[a-z0-9.-]{3,253}", h)
                                                  for h in hosts):
            raise ValueError("download_host_suffixes must be a list of lower-case host names")
        kw["download_host_suffixes"] = tuple(hosts)
    if sec.get("title_prefix") is not None:
        kw["title_prefix"] = str(sec["title_prefix"])[:40]
    return HeyGenAdapterConfig(provider_id=provider_id,
                               api_key_ref=SecretRef(env_var=sec.get("api_key_env") or "HEYGEN_API_KEY"), **kw)


# ---- helpers -----------------------------------------------------------------------------------------------------
def _safe(v: Any) -> str | None:
    s = None if v is None else str(v)
    return s if s is not None and _SAFE.match(s) else None


def parse_retry_after(headers: Mapping[str, str]) -> float | None:
    raw = headers.get("retry-after")
    try:
        v = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    if v is None or math.isnan(v):
        return None
    return max(0.0, min(v, MAX_RETRY_AFTER_S)) if math.isfinite(v) else MAX_RETRY_AFTER_S


def _json(body: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _error_code(resp: HttpResponse) -> tuple[str | None, str | None]:
    err = _json(resp.body).get("error")
    code = _safe(err.get("code")) if isinstance(err, dict) else None
    ref = _safe(err.get("request_id")) if isinstance(err, dict) else None
    return code, ref or _safe(resp.headers.get("x-heygen-request-id"))


def classify_http(resp: HttpResponse, *, submitted: bool, video_id: str | None = None) -> ProviderError:
    """Map a non-2xx HeyGen answer to a redacted ``ProviderError``. ``submitted`` = a video may already exist."""
    status = resp.status
    code, req_ref = _error_code(resp)
    ref = video_id or req_ref
    tag = f"http {status}" + (f" code={code}" if code else "")
    after = ChargeStatus.POSSIBLE if submitted else ChargeStatus.NONE
    common: dict[str, Any] = {"http_status": status, "provider_request_ref": ref, "provider_code": code}
    if status == 429 or status == 402:
        if code in _QUOTA_CODES or status == 402:
            return ProviderError(ErrorKind.QUOTA_EXHAUSTED, f"heygen balance/quota exhausted ({tag})",
                                 charge=after, **common)
        return ProviderError(ErrorKind.RATE_LIMITED, f"heygen rate limited ({tag})", charge=after,
                             retry_after_s=parse_retry_after(resp.headers), **common)
    if status == 403 and code in _QUOTA_CODES:
        return ProviderError(ErrorKind.QUOTA_EXHAUSTED, f"heygen workspace payment required ({tag})", charge=after,
                             **common)
    if status in (401, 403):
        return ProviderError(ErrorKind.AUTHENTICATION, f"heygen authentication/scope refused ({tag})",
                             charge=after, **common)
    if status == 409 and code == "request_in_progress":
        # the same Idempotency-Key is already being processed: the original job may be billed -> never re-send
        return ProviderError(ErrorKind.READ_TIMEOUT, f"heygen request already in progress ({tag})",
                             charge=ChargeStatus.POSSIBLE, **common)
    if code in CONSENT_CODES:
        return ProviderError(ErrorKind.INVALID_REQUEST, f"heygen refused: avatar/voice consent or expiry ({tag})",
                             charge=ChargeStatus.NONE if not submitted else after, **common)
    if code in _POLICY_CODES or status == 451:
        return ProviderError(ErrorKind.CONTENT_POLICY, f"heygen refused content ({tag})", charge=after, **common)
    if status >= 500:
        # 504: upstream timeout, the job may have been created -> ambiguous. Other 5xx on create are safe to retry
        # ONLY because HeyGen replays an identical Idempotency-Key; still, 502/503/504 after a submit stay POSSIBLE.
        charge = ChargeStatus.POSSIBLE if (status == 504 or submitted) else ChargeStatus.NONE
        if code in NOT_CHARGED_5XX:
            charge = ChargeStatus.NONE  # [B-2026-12-21] documented: the render did not start, nothing charged
        return ProviderError(ErrorKind.SERVER_ERROR, f"heygen server error ({tag})", charge=charge,
                             retry_after_s=parse_retry_after(resp.headers), **common)
    return ProviderError(ErrorKind.INVALID_REQUEST, f"heygen rejected the request ({tag})", charge=after, **common)


def billed_seconds(duration_s: float, increment_s: int) -> int:
    """Upper-bound billable seconds for a measured duration at the configured billing granularity."""
    secs = max(1, math.ceil(duration_s))
    return math.ceil(secs / increment_s) * increment_s


def host_allowed(url: str, suffixes: tuple[str, ...]) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and bool(host) and any(host == s or host.endswith("." + s) for s in suffixes)


# ---- typed read results --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class VideoStatus:
    video_id: str
    status: str
    duration_s: float | None
    has_video_url: bool
    failure_code: str | None
    video_url: str | None = field(default=None, repr=False)  # presigned: never logged / repr'd
    # [B-2026-12-21] documented sidecars (presigned as well: never logged / repr'd)
    thumbnail_url: str | None = field(default=None, repr=False)
    subtitle_url: str | None = field(default=None, repr=False)
    completed_at: float | None = None


@dataclass(frozen=True)
class AvatarLook:
    avatar_id: str
    name: str
    avatar_type: str | None
    gender: str | None
    default_voice_id: str | None
    supported_api_engines: tuple[str, ...]
    preferred_orientation: str | None
    status: str | None
    group_id: str | None = None        # the person: several looks (clothes, room) share one group
    tags: tuple[str, ...] = ()         # HeyGen's own words about the look
    preview_image_url: str | None = None
    preview_video_url: str | None = None


@dataclass(frozen=True)
class Voice:
    voice_id: str
    name: str
    language: str | None
    gender: str | None
    mode: str | None
    status: str | None
    locale: str | None


@dataclass(frozen=True)
class Wallet:
    billing_type: str | None
    remaining_balance: float | None
    currency: str | None
    plan: str | None = None            # only for a web plan; an API wallet has none


# ---- client --------------------------------------------------------------------------------------------------------
class HeyGenClient:
    """Low-level v3 client. Read methods never spend money; ``create_video`` is called only by ``HeyGenAdapter``."""

    def __init__(self, config: HeyGenAdapterConfig, *, transport: Transport | None = None,
                 environ: Mapping[str, str] | None = None):
        self.config = config
        self._transport = transport or StdlibTransport()
        self._sleep: Sleeper = time.sleep
        env = os.environ if environ is None else environ
        key = env.get(config.api_key_ref.env_var or "") if config.api_key_ref.env_var else None
        self.configured = bool(key)
        self._headers: Callable[[], dict[str, str]] = (lambda k=key: {"X-Api-Key": k or "",
                                                                       "Accept": "application/json"})

    def __repr__(self) -> str:
        return f"HeyGenClient(base_url={self.config.base_url!r}, configured={self.configured})"

    def _call(self, method: str, path: str, *, body: dict[str, Any] | None = None, query: dict[str, Any] | None = None,
              extra_headers: Mapping[str, str] | None = None, submitted: bool, video_id: str | None = None
              ) -> dict[str, Any]:
        if not self.configured:
            raise ProviderError(ErrorKind.AUTHENTICATION, "heygen API key is not configured")
        url = self.config.base_url + path
        if query:
            url += "?" + urlencode({k: v for k, v in query.items() if v is not None})
        headers = self._headers()
        if body is not None:
            headers["Content-Type"] = "application/json"
        headers.update(extra_headers or {})
        payload = json.dumps(body, separators=(",", ":")).encode() if body is not None else None
        try:
            resp = self._transport.request(method, url, headers=headers, body=payload,
                                           connect_timeout_s=self.config.connect_timeout_s,
                                           read_timeout_s=self.config.read_timeout_s, max_bytes=4 * 1024 * 1024)
        except TransportError as e:
            if e.phase == "connect":
                raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "heygen connection failed before sending",
                                    provider_request_ref=video_id) from None
            raise ProviderError(ErrorKind.READ_TIMEOUT, "heygen timeout after the request was sent",
                                charge=ChargeStatus.POSSIBLE if (submitted or method == "POST") else ChargeStatus.NONE,
                                provider_request_ref=video_id) from None
        if not 200 <= resp.status < 300:
            raise classify_http(resp, submitted=submitted, video_id=video_id)
        obj = _json(resp.body)
        if not obj:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "heygen answered with a non-JSON body",
                                charge=ChargeStatus.POSSIBLE if submitted or method == "POST" else ChargeStatus.NONE,
                                provider_request_ref=video_id)
        return obj

    # -- charge-bearing (adapter only) --
    def create_video(self, body: dict[str, Any], idempotency_key: str, *, path: str = "/v3/videos",
                     id_field: str = "video_id") -> str:
        obj = self._call("POST", path, body=body, extra_headers={"Idempotency-Key": idempotency_key}, submitted=False)
        data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        vid = data.get(id_field) or data.get("id")
        if not isinstance(vid, str) or not _PROVIDER_ID_TOKEN.match(vid):
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "heygen create response has no video id",
                                charge=ChargeStatus.POSSIBLE)
        return vid

    def create_speech(self, body: dict[str, Any]) -> tuple[str, float]:
        """Mission 44: the finished speech as (presigned URL, seconds). Any unclear answer is a POSSIBLE charge."""
        obj = self._call("POST", "/v3/models/audio/tts", body=body, submitted=False)
        try:
            return studio.speech_answer(obj)
        except ProviderError as e:
            raise ProviderError(e.kind, e.message, charge=ChargeStatus.POSSIBLE) from None

    # -- free reads --
    def get_video(self, video_id: str, *, path: str = "/v3/videos/{id}") -> VideoStatus:
        if not _PROVIDER_ID_TOKEN.match(video_id):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "invalid video id")
        obj = self._call("GET", path.replace("{id}", quote(video_id, safe="")), submitted=True, video_id=video_id)
        d = obj.get("data") if isinstance(obj.get("data"), dict) else obj
        status = str(d.get("status") or "").lower()
        dur = d.get("duration")
        url = d.get("video_url")

        def _u(k: str) -> str | None:
            v = d.get(k)
            return v if isinstance(v, str) and v else None

        done = d.get("completed_at")
        return VideoStatus(video_id=video_id, status=status, thumbnail_url=_u("thumbnail_url"),
                           subtitle_url=_u("subtitle_url"),
                           completed_at=float(done) if isinstance(done, (int, float)) and not isinstance(done, bool)
                           and math.isfinite(done) else None,
                           duration_s=float(dur) if isinstance(dur, (int, float)) and not isinstance(dur, bool)
                           and math.isfinite(dur) and dur >= 0 else None,
                           has_video_url=isinstance(url, str) and bool(url), failure_code=_safe(d.get("failure_code")),
                           video_url=url if isinstance(url, str) and url else None)

    def download(self, url: str, *, video_id: str | None = None, accept: str = "video/mp4") -> bytes:
        if not host_allowed(url, self.config.download_host_suffixes):
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "download host is not allow-listed",
                                charge=ChargeStatus.CONFIRMED, provider_request_ref=video_id)
        try:
            resp = self._transport.request("GET", url, headers={"Accept": accept}, body=None,
                                           connect_timeout_s=self.config.connect_timeout_s,
                                           read_timeout_s=max(self.config.read_timeout_s, 60.0),
                                           max_bytes=self.config.max_video_bytes)
        except TransportError:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "video download failed",
                                charge=ChargeStatus.CONFIRMED, provider_request_ref=video_id) from None
        if resp.status != 200 or not resp.body:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, f"video download answered http {resp.status}",
                                charge=ChargeStatus.CONFIRMED, provider_request_ref=video_id)
        return resp.body

    def download_sidecar(self, url: str, *, accept: str, video_id: str | None = None) -> bytes:
        """Thumbnail / SRT sidecar (free read): same host allow-list and no-redirect transport, smaller size bound.
        Failures raise ``RESPONSE_INVALID`` with charge NONE (the render itself is not affected)."""
        if not host_allowed(url, self.config.download_host_suffixes):
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "sidecar host is not allow-listed",
                                provider_request_ref=video_id)
        try:
            resp = self._transport.request("GET", url, headers={"Accept": accept}, body=None,
                                           connect_timeout_s=self.config.connect_timeout_s,
                                           read_timeout_s=self.config.read_timeout_s,
                                           max_bytes=self.config.max_sidecar_bytes)
        except TransportError:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "sidecar download failed",
                                provider_request_ref=video_id) from None
        if resp.status != 200 or not resp.body:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, f"sidecar download answered http {resp.status}",
                                provider_request_ref=video_id)
        return resp.body

    def _paged(self, path: str, query: dict[str, Any], max_pages: int) -> list[dict[str, Any]]:
        return [x for x in self._pages(path, query, max_pages)[0] if isinstance(x, dict)]

    def _pages(self, path: str, query: dict[str, Any], max_pages: int, progress: Callable[[int, int], None] | None = None
               ) -> tuple[list[Any], bool]:
        """Every row as sent, and whether the list goes on after ``max_pages``. With ``progress`` (page, rows so far) a
        long list that a page refuses is kept as far as it was read, and counts as incomplete; a page without an answer is
        asked for again up to three times (a free read without any effect)."""
        items: list[Any] = []
        token: str | None = None
        for page in range(1, max_pages + 1):
            for turn in range(4):
                try:
                    obj = self._call("GET", path, query={**query, "token": token}, submitted=False)
                    break
                except ProviderError as e:
                    if progress is None:
                        raise
                    if e.kind not in (ErrorKind.RATE_LIMITED, ErrorKind.CONNECT_TIMEOUT, ErrorKind.READ_TIMEOUT,
                                      ErrorKind.SERVER_ERROR) or turn == 3:
                        if page == 1:
                            raise
                        return items, True
                    self._sleep(min(e.retry_after_s or (2.0, 6.0, 15.0)[turn], 60.0))
            data = obj.get("data")
            if isinstance(data, dict) and isinstance(data.get("data"), list):  # tolerate an enveloped page
                obj, data = data, data["data"]
            items.extend(data if isinstance(data, list) else [])
            if progress is not None:
                progress(page, len(items))
            nxt = obj.get("next_token")
            if not isinstance(nxt, str) or not nxt:
                return items, bool(obj.get("has_more"))  # "more", but no next page named: not the whole list
            if not obj.get("has_more"):
                return items, False
            token = nxt
        return items, True

    def list_avatar_looks(self, *, avatar_type: str | None = None, ownership: str | None = None,
                          max_pages: int = 10) -> list[AvatarLook]:
        return self.read_avatar_looks(avatar_type=avatar_type, ownership=ownership, max_pages=max_pages)[0]

    def read_avatar_looks(self, *, avatar_type: str | None = None, ownership: str | None = None,
                          max_pages: int = MAX_LOOK_PAGES, progress: Callable[[int, int], None] | None = None
                          ) -> tuple[list[AvatarLook], int, bool]:
        """(looks, rows skipped because they have no usable id, whether HeyGen has more than was read). At most 400 pages
        of 50 looks, a safety limit of ours."""
        if avatar_type not in (None, "studio_avatar", "digital_twin", "photo_avatar"):
            raise ValueError("unknown avatar_type")
        if ownership not in (None, "public", "private"):
            raise ValueError("unknown ownership")
        rows, more = self._pages("/v3/avatars/looks", {"avatar_type": avatar_type, "ownership": ownership, "limit": 50},
                                 max_pages, progress)
        out: list[AvatarLook] = []

        def link(v: Any) -> str | None:
            return v if isinstance(v, str) and len(v) <= 2000 and host_allowed(v, self.config.download_host_suffixes) else None

        for r in rows:
            aid = r.get("id") if isinstance(r, dict) else None
            if not isinstance(aid, str) or not _PROVIDER_ID_TOKEN.match(aid):
                continue
            eng, tags = r.get("supported_api_engines"), r.get("tags")
            out.append(AvatarLook(
                avatar_id=aid, name="".join(c for c in str(r.get("name") or "") if c.isprintable())[:200], avatar_type=_safe(r.get("avatar_type")),
                gender=_safe(r.get("gender")), default_voice_id=_safe(r.get("default_voice_id")),
                supported_api_engines=tuple(e for e in (eng if isinstance(eng, list) else []) if e in ENGINES),
                preferred_orientation=_safe(r.get("preferred_orientation")), status=_safe(r.get("status")),
                group_id=_safe(r.get("group_id")), tags=tuple(t for t in (tags if isinstance(tags, list) else [])
                                                              if isinstance(t, str) and t.strip()),
                preview_image_url=link(r.get("preview_image_url")), preview_video_url=link(r.get("preview_video_url"))))
        return out, len(rows) - len(out), more

    def list_voices(self, *, voice_type: str = "private", language: str | None = None,
                    max_pages: int = 10) -> list[Voice]:
        if voice_type not in ("private", "public"):
            raise ValueError("voice_type must be private or public")
        rows = self._paged("/v3/models/audio/voices", {"type": voice_type, "language": language, "limit": 100},
                           max_pages)
        return [Voice(voice_id=r["voice_id"], name=str(r.get("name") or "")[:200], language=_safe(r.get("language")),
                      gender=_safe(r.get("gender")), mode=_safe(r.get("mode")), status=_safe(r.get("status")),
                      locale=_safe(r.get("locale")))
                for r in rows if isinstance(r.get("voice_id"), str) and _PROVIDER_ID_TOKEN.match(r["voice_id"])]

    def upload_asset(self, data: bytes, mime: str, *, filename: str = "narration") -> str:
        """Mission 39 lane E: ``POST /v3/assets`` (multipart ``file``; documented types incl. mp3/wav, max 50 MB per
        the upload reference, "MP3 or WAV, max 32 MB" per the audio-to-video guide -> the lower bound is enforced).
        Whether an upload is billed is NOT documented (PENDING_OWNER): it is called only on the gated real path, after
        the video request passed every gateway gate, never by a test against a network."""
        ext = {"audio/mpeg": "mp3", "audio/wav": "wav"}.get(mime)
        if ext is None:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "only MP3 or WAV narration can be uploaded")
        if not data or len(data) > AUDIO_UPLOAD_MAX_BYTES:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "narration missing or above 32 MB")
        if not self.configured:
            raise ProviderError(ErrorKind.AUTHENTICATION, "heygen API key is not configured")
        boundary = "bn-" + hashlib.sha256(data).hexdigest()[:24]
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}.{ext}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        headers = {**self._headers(), "Content-Type": f"multipart/form-data; boundary={boundary}"}
        try:
            resp = self._transport.request("POST", self.config.base_url + "/v3/assets", headers=headers, body=body,
                                           connect_timeout_s=self.config.connect_timeout_s,
                                           read_timeout_s=self.config.read_timeout_s, max_bytes=1024 * 1024)
        except TransportError as e:
            kind = ErrorKind.CONNECT_TIMEOUT if e.phase == "connect" else ErrorKind.READ_TIMEOUT
            raise ProviderError(kind, "heygen asset upload failed") from None
        if not 200 <= resp.status < 300:
            raise classify_http(resp, submitted=False)
        obj = _json(resp.body)
        d = obj.get("data") if isinstance(obj.get("data"), dict) else obj
        aid = d.get("asset_id") or d.get("id")
        if not isinstance(aid, str) or not _PROVIDER_ID_TOKEN.match(aid):
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "heygen upload response has no asset id")
        return aid

    def wallet(self) -> Wallet:
        obj = self._call("GET", "/v3/users/me", submitted=False)
        d = obj.get("data") if isinstance(obj.get("data"), dict) else obj
        w = d.get("wallet") if isinstance(d.get("wallet"), dict) else {}
        bal = w.get("remaining_balance")
        return Wallet(billing_type=_safe(d.get("billing_type")),
                      remaining_balance=float(bal) if isinstance(bal, (int, float)) and not isinstance(bal, bool)
                      else None, currency=_safe(w.get("currency")),
                      plan=_safe((d.get("subscription") or {}).get("plan")) if isinstance(d.get("subscription"), dict)
                      else None)

    def price_estimate(self, call: str, body: dict[str, Any], duration_seconds: float | None = None
                       ) -> tuple[float, str]:
        """``POST /v3/pricing/estimate``: what a create call would cost in this account; "Nothing is charged, held or
        written" (docs/pricing-estimate.md, read 2026-12-25). It prices ``/v3/models/videos`` and ``/v3/models/avatars``,
        not ``/v3/videos`` or HyperFrames. Returns (amount, unit); one ``api_credit`` is one US dollar."""
        if call not in ("POST /v3/models/videos", "POST /v3/models/avatars"):
            raise ValueError("HeyGen does not estimate this call")
        obj = self._call("POST", "/v3/pricing/estimate", submitted=False, body={
            "type": call, "body": body, **({"duration_seconds": duration_seconds} if duration_seconds else {})})
        d = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        cost, unit = d.get("estimated_cost"), d.get("cost_unit")
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0 or \
                unit not in ("api_credit", "usd", "plan_credit"):
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "the price estimate has an unexpected shape")
        return float(cost), str(unit)


# ---- request body ----------------------------------------------------------------------------------------------------
def order_title(config: HeyGenAdapterConfig, key: str) -> str:
    """The name a film gets in the account: by it ``find_order`` finds it again."""
    return f"{config.title_prefix}-{key[-24:]}"[:120]


def build_create_body(request: ProviderRequest, config: HeyGenAdapterConfig) -> dict[str, Any]:
    """Deterministic ``POST /v3/videos`` body for an avatar VIDEO request. Raises INVALID_REQUEST (charge NONE)."""
    engine = request.model_id
    if engine not in ENGINES or engine not in config.engine_resolutions:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "engine is not configured for this adapter (PENDING_OWNER)")
    o = request.options
    aspect = o.get("aspect_ratio", "16:9")
    if aspect not in ASPECT_RATIOS:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "unsupported aspect ratio")
    if o.get("service_tier", "default") != "default":
        raise ProviderError(ErrorKind.INVALID_REQUEST, "service_tier fast (billed 2x) is not authorized")
    if o.get("audio_sha256") is not None:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "audio_sha256 must be uploaded before the body is built")
    audio = o.get("audio_asset_id")  # Mission 39 lane E: external narration (lip-sync), mutually exclusive with script
    for k in ("avatar_id",) if audio is not None else ("avatar_id", "voice_id"):
        if not isinstance(o.get(k), str) or not _PROVIDER_ID_TOKEN.match(o[k]):
            raise ProviderError(ErrorKind.INVALID_REQUEST, f"{k} missing or invalid")
    if audio is not None and (not isinstance(audio, str) or not _PROVIDER_ID_TOKEN.match(audio)):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "audio_asset_id invalid")
    script = request.input_texts[0] if len(request.input_texts) == 1 else ""
    if not script.strip() or len(script) > 5000:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "script missing or above 5,000 characters")
    body: dict[str, Any] = {
        "type": "avatar", "avatar_id": o["avatar_id"],
        **({"audio_asset_id": audio} if audio is not None else {"script": script, "voice_id": o["voice_id"]}),
        "engine": {"type": engine}, "resolution": config.engine_resolutions[engine], "aspect_ratio": aspect,
        "service_tier": "default", "output_format": "mp4",
        "title": order_title(config, request.idempotency_key),
        "callback_id": request.idempotency_key[:256],
    }
    if config.request_captions:
        body["caption"] = {"file_format": "srt"}  # sidecar only (no ``style`` => nothing burned in)
    speed = o.get("speed")
    if speed is not None and audio is not None:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "voice speed applies to HeyGen TTS only, not supplied audio")
    if speed is not None:
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 1.5:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speed must be within 0.5..1.5")
        body["voice_settings"] = {"speed": float(speed)}
    return body


def idempotency_header(key: str) -> str:
    """HeyGen accepts 1-255 chars of ``[A-Za-z0-9_:.-]``; gateway keys already match. Anything else -> refuse."""
    if not _IDEM.match(key):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "idempotency key is not a valid HeyGen Idempotency-Key")
    return key


def _is_mp4(data: bytes) -> bool:
    return len(data) >= 12 and data[4:8] == b"ftyp"


# ---- adapter ---------------------------------------------------------------------------------------------------------
class HeyGenAdapter:
    """One logical attempt per ``execute`` (submit + bounded poll + download). Never retries internally."""

    synthetic = False
    supported_operations = SUPPORTED

    def __init__(self, config: HeyGenAdapterConfig | None = None, *, client: HeyGenClient | None = None,
                 asset_sink: AssetSink | None = None, sleeper: Sleeper | None = None, clock: Clock | None = None,
                 environ: Mapping[str, str] | None = None,
                 audio_source: Callable[[str], tuple[bytes, str]] | None = None,
                 asset_store: MockAssetStore | None = None):
        self.config = config or HeyGenAdapterConfig()
        self.provider_id = self.config.provider_id
        self.client = client or HeyGenClient(self.config, environ=environ)
        self._store = (asset_store or MockAssetStore(synthetic=False, max_bytes=self.config.max_video_bytes)) \
            if asset_sink is None else None
        self._sink: AssetSink = asset_sink or self._store.sink  # type: ignore[union-attr]
        self._sleep = sleeper or time.sleep
        self._clock = clock or time.monotonic
        # Mission 39 lane E: sha256 -> (bytes, mime) of an external narration in the brand store (None = route off)
        self._audio_source = audio_source
        self.last_error_kind: str | None = None

    def __repr__(self) -> str:
        return f"HeyGenAdapter(enabled={self.config.enabled}, configured={self.client.configured})"

    @property
    def asset_reader(self) -> Callable[[MediaAssetRef], bytes] | None:
        return self._store.reader if self._store is not None else None

    def health(self) -> dict[str, Any]:
        return {"configured": self.client.configured, "enabled": self.config.enabled, "api_version": API_VERSION,
                "engines": sorted(self.config.engine_resolutions), "last_error_kind": self.last_error_kind,
                "synthetic": False}

    def find_order(self, key: str, *, operation: str, model_id: str | None, since: datetime) -> FoundOrder:
        """Mission 45: an order whose answer was lost. A free read of the list of films, by the title the order got from its key.
        Generated clips and speech get no such title: unknown. Not found proves nothing (the list may lag behind)."""
        if operation != Operation.VIDEO.value or model_id not in ENGINES or not self.config.enabled or not self.client.configured:
            return FoundOrder("unknown")
        title = order_title(self.config, key)
        rows, more = self.client._pages("/v3/videos", {"title": title, "limit": 100}, 3)
        mine = [r for r in rows if isinstance(r, dict) and r.get("title") == title and isinstance(r.get("id"), str)
                and _PROVIDER_ID_TOKEN.match(r["id"]) and isinstance(r.get("created_at"), (int, float))
                and r["created_at"] >= since.timestamp() - 300]
        if more or len(mine) != 1:
            return FoundOrder("unknown")
        v, seconds = mine[0], mine[0].get("duration")
        status = str(v.get("status") or "").lower()
        if status == "failed":  # documented: a failed film is not charged
            return FoundOrder("not_charged", v["id"])
        if status != "completed":
            return FoundOrder("open", v["id"])
        known = isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and math.isfinite(seconds) and seconds > 0
        return FoundOrder("completed", v["id"], 0, billed_seconds(float(seconds), self.config.billing_increment_s) if known else None)

    def execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        try:
            return self._execute(request, timeout_s=timeout_s, cancel=cancel)
        except ProviderError as e:
            self.last_error_kind = e.kind.value
            raise

    def _execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        if not self.config.enabled:
            raise ProviderError(ErrorKind.PROVIDER_DISABLED, "heygen adapter is disabled")
        if request.operation not in SUPPORTED:
            raise ProviderError(ErrorKind.UNSUPPORTED, f"heygen does not support {request.operation.value}")
        if not self.client.configured:
            raise ProviderError(ErrorKind.AUTHENTICATION, "heygen API key is not configured")
        if request.operation is Operation.SPEECH:
            return self._speech(request, cancel)
        bound = request.options.get("max_duration_s")
        if isinstance(bound, bool) or not isinstance(bound, int) or bound <= 0:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "max_duration_s bound missing")
        sha = request.options.get("audio_sha256")
        if sha is not None:  # Mission 39 lane E: upload the external narration, then lip-sync to it (charge NONE so far)
            if self._audio_source is None:
                raise ProviderError(ErrorKind.INVALID_REQUEST, "external audio route is not configured (no source)")
            data, mime = self._audio_source(sha)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ProviderError(ErrorKind.INVALID_REQUEST, "narration bytes do not match audio_sha256")
            opts = {k: v for k, v in request.options.items() if k != "audio_sha256"}
            opts["audio_asset_id"] = self.client.upload_asset(data, mime)
            request = request.model_copy(update={"options": opts})
        create, poll, id_field = "/v3/videos", "/v3/videos/{id}", "video_id"
        if (kind := request.options.get("clip_kind")) is not None:  # Mission 44: generated clip or our own composition
            if (why := studio.clip_problem(request)) is not None:
                raise ProviderError(ErrorKind.INVALID_REQUEST, why)
            create, poll, id_field = studio.clip_paths(kind)
            body = studio.clip_body(request, self.config.engine_resolutions.get(request.model_id or ""),
                                    project=self._project(request), title=self.config.title_prefix)
        else:
            body = build_create_body(request, self.config)
        key = idempotency_header(request.idempotency_key)
        if cancel.cancelled:
            raise ProviderError(ErrorKind.CANCELLED, "cancelled before submission")
        deadline = self._clock() + max(0.0, timeout_s)
        t0 = self._clock()
        video_id = self.client.create_video(body, key, path=create, id_field=id_field)  # from here on every failure is a POSSIBLE charge

        def uncertain(kind: ErrorKind, msg: str, charge: ChargeStatus = ChargeStatus.POSSIBLE) -> ProviderError:
            return ProviderError(kind, msg, charge=charge, provider_request_ref=video_id)

        st: VideoStatus | None = None
        while True:
            if cancel.cancelled:
                raise uncertain(ErrorKind.CANCELLED, "cancelled after submission; the render may still be billed")
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise uncertain(ErrorKind.READ_TIMEOUT, "render not finished within the bounded wait; retrieve later")
            self._sleep(min(self.config.poll_interval_s, remaining))
            try:
                st = self.client.get_video(video_id, path=poll)
            except ProviderError as e:
                if e.kind in (ErrorKind.RATE_LIMITED, ErrorKind.SERVER_ERROR, ErrorKind.CONNECT_TIMEOUT,
                              ErrorKind.READ_TIMEOUT):
                    continue  # status reads are free: keep polling until the deadline
                raise uncertain(e.kind, f"status read failed ({e.message})")
            if st.status == "completed":
                break
            if st.status == "failed":
                # documented: failed / refused requests are not charged
                kind = ErrorKind.CONTENT_POLICY if st.failure_code in _POLICY_CODES else ErrorKind.RESPONSE_INVALID
                raise ProviderError(kind, f"heygen render failed (code={st.failure_code or 'unknown'})",
                                    charge=ChargeStatus.NONE, provider_request_ref=video_id)
            if st.status == "cancelled":
                raise ProviderError(ErrorKind.CANCELLED, "heygen render was cancelled", charge=ChargeStatus.NONE,
                                    provider_request_ref=video_id)
            # pending / processing / waiting / an undocumented interim value: keep polling
        assert st is not None
        # [B-2026-12-21] video + documented sidecars (thumbnail, SRT), all host-checked, type-checked and hashed
        got = retrieve_assets(self.client, video_id, self._sink, model_id=request.model_id, status=st,
                              max_duration_s=bound)
        asset = got.video
        assert asset is not None and st.duration_s is not None
        sidecars = {"thumbnail": got.thumbnail.model_dump(mode="json") if got.thumbnail else None,
                    "captions": got.captions.model_dump(mode="json") if got.captions else None,
                    "warnings": list(got.warnings), "synthetic": False}
        billed = billed_seconds(st.duration_s, self.config.billing_increment_s)
        return ProviderResponse(
            idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
            operation=Operation.VIDEO, asset=asset, output_json=sidecars,
            usage=Usage(input_units=0, output_units=billed, cost_status="ESTIMATED"),
            provider_request_ref=video_id, latency_ms=int((self._clock() - t0) * 1000), synthetic=False)


    def _project(self, request: ProviderRequest) -> bytes | None:
        sha = request.options.get("project_sha256")
        if sha is None:
            return None
        if self._audio_source is None:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "no source for the stored composition is configured")
        data, _mime = self._audio_source(sha)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "composition bytes do not match project_sha256")
        return data

    def _speech(self, request: ProviderRequest, cancel: CancelToken) -> ProviderResponse:
        body = studio.speech_body(request)
        if cancel.cancelled:
            raise ProviderError(ErrorKind.CANCELLED, "cancelled before submission")
        t0 = self._clock()
        url, seconds = self.client.create_speech(body)
        data = self.client.download(url, accept="audio/wav, audio/*")
        if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "the speech file is not a WAV file",
                                charge=ChargeStatus.CONFIRMED)
        # the answer carries no request id: the file's own hash identifies it
        ref = "speech-" + hashlib.sha256(data).hexdigest()[:32]
        asset = self._sink(data, "audio/wav", {"duration_ms": int(round(seconds * 1000)), "provider_id": PROVIDER_ID,
                                               "model_id": request.model_id, "request_id": ref, "synthetic": False})
        return ProviderResponse(
            idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
            operation=Operation.SPEECH, asset=asset, usage=Usage(input_units=len(request.input_texts[0]),
                                                                 output_units=0, cost_status="ESTIMATED"),
            provider_request_ref=ref, latency_ms=int((self._clock() - t0) * 1000), synthetic=False)


def retrieve_video(client: HeyGenClient, video_id: str, sink: AssetSink, *, model_id: str | None) -> MediaAssetRef:
    """Complete an UNCERTAIN render later (no spend): read status, download from an allow-listed host, store, hash.
    The caller reconciles the cost through ``ProviderGateway.reconcile`` (billing approver)."""
    st = client.get_video(video_id)
    if st.status != "completed" or not st.video_url or st.duration_s is None:
        raise ProviderError(ErrorKind.RESPONSE_INVALID, f"video is not retrievable (status={st.status or 'unknown'})",
                            provider_request_ref=video_id)
    data = client.download(st.video_url, video_id=video_id)
    if not _is_mp4(data):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "downloaded file is not an MP4", provider_request_ref=video_id)
    return sink(data, "video/mp4", {"duration_ms": int(round(st.duration_s * 1000)), "provider_id": PROVIDER_ID,
                                    "model_id": model_id, "request_id": video_id, "synthetic": False})


def sniff_image(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def valid_srt(data: bytes) -> bool:
    """A minimal SRT sanity check: UTF-8 text with at least one ``-->`` cue timing line and no NUL bytes."""
    try:
        t = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    return "\x00" not in t and bool(re.search(r"\d\d:\d\d:\d\d[,.]\d{3} --> \d\d:\d\d:\d\d[,.]\d{3}", t))


@dataclass(frozen=True)
class RetrievedAssets:
    """Result of :func:`retrieve_assets` (no spend). Sidecar problems are warnings, never a failed render."""

    status: VideoStatus
    video: MediaAssetRef | None
    thumbnail: MediaAssetRef | None
    captions: MediaAssetRef | None
    warnings: tuple[str, ...]


def retrieve_assets(client: HeyGenClient, video_id: str, sink: AssetSink, *, model_id: str | None,
                    status: VideoStatus | None = None, max_duration_s: int | None = None) -> RetrievedAssets:
    """Status read + (when completed) MP4 + thumbnail + SRT sidecar, each host-checked, type-checked and hashed by
    the sink. Never creates or re-submits anything. A non-completed status returns ``video=None``."""
    st = status or client.get_video(video_id)
    if st.status != "completed":
        return RetrievedAssets(st, None, None, None, ())
    if not st.video_url or st.duration_s is None:
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "completed render lacks duration or download URL",
                            charge=ChargeStatus.CONFIRMED, provider_request_ref=video_id)
    if max_duration_s is not None and st.duration_s > max_duration_s:
        raise ProviderError(ErrorKind.BUDGET_EXCEEDED, "rendered duration exceeds the reserved bound",
                            charge=ChargeStatus.CONFIRMED, provider_request_ref=video_id)
    data = client.download(st.video_url, video_id=video_id)
    if not _is_mp4(data):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "downloaded file is not an MP4", charge=ChargeStatus.CONFIRMED,
                            provider_request_ref=video_id)
    meta = {"provider_id": PROVIDER_ID, "model_id": model_id, "request_id": video_id, "synthetic": False}
    video = sink(data, "video/mp4", {**meta, "duration_ms": int(round(st.duration_s * 1000))})
    warns: list[str] = []
    thumb = caps = None
    if st.thumbnail_url:
        try:
            tb = client.download_sidecar(st.thumbnail_url, accept="image/*", video_id=video_id)
            mime = sniff_image(tb)
            if mime is None:
                warns.append("THUMBNAIL_INVALID: not a PNG/JPEG/WebP image")
            else:
                thumb = sink(tb, mime, meta)
        except ProviderError as e:
            warns.append(f"THUMBNAIL_UNAVAILABLE: {e.message}")
    if st.subtitle_url:
        try:
            sb = client.download_sidecar(st.subtitle_url, accept="application/x-subrip, text/plain", video_id=video_id)
            if valid_srt(sb):
                caps = sink(sb, "text/srt", meta)
            else:
                warns.append("CAPTIONS_INVALID: not an SRT file")
        except ProviderError as e:
            warns.append(f"CAPTIONS_UNAVAILABLE: {e.message}")
    return RetrievedAssets(st, video, thumb, caps, tuple(warns))


__all__ = [
    "RetrievedAssets", "retrieve_assets", "sniff_image", "valid_srt", "CONSENT_CODES",
    "HeyGenAdapter", "HeyGenAdapterConfig", "HeyGenClient", "heygen_config_from", "build_create_body",
    "classify_http", "billed_seconds", "host_allowed", "retrieve_video", "HttpResponse", "Transport",
    "TransportError", "StdlibTransport", "VideoStatus", "AvatarLook", "Voice", "Wallet", "ENGINES", "RESOLUTIONS",
    "ASPECT_RATIOS", "PROVIDER_ID", "API_VERSION",
]
