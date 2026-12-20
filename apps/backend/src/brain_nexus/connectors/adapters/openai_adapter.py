"""OpenAI provider adapter (batch 5 lane B; P02 CORE_AFTER_APPROVAL, owner L02-B). Ships DISABLED.

Implements ``ProviderAdapter`` (``connectors/provider_types.py``) on the official ``openai`` Python SDK, pinned
``openai==3.63.0``. Every interface used below was verified in the *installed* SDK source (no network docs):

* client: ``openai.OpenAI(api_key=, max_retries=, timeout=, base_url=, http_client=)`` — ``openai/_client.py``
  (``OpenAI.__init__``); ``max_retries=0`` disables the SDK's own retry loop (``openai/_base_client.py``,
  ``SyncAPIClient.request``), because the gateway owns retries. Transport is ``httpx2`` (``openai/_httpx2.py``).
* text / structured / reasoning / multimodal input: ``client.responses.create(model=, input=, max_output_tokens=,
  store=, reasoning=, text=, timeout=)`` — ``openai/resources/responses/responses.py`` (``Responses.create``);
  ``Response.output_text`` / ``.usage.input_tokens|output_tokens`` / ``.status`` / ``.incomplete_details`` / ``.error``
  — ``openai/types/responses/response.py``, ``response_usage.py``, ``response_error.py``.
  Structured outputs: ``text={"format": {"type": "json_schema", "name", "schema", "strict"}}`` —
  ``openai/types/responses/response_format_text_json_schema_config_param.py``.
  Reasoning effort: ``reasoning={"effort": ...}`` with values from ``openai/types/shared/reasoning_effort.py``.
  Image input parts: ``{"type": "input_image", "image_url": "data:<mime>;base64,...", "detail": ...}`` —
  ``openai/types/responses/response_input_image_param.py``; text parts ``{"type": "input_text", "text"}`` —
  ``response_input_text_param.py``; refusals ``{"type": "refusal"}`` — ``response_output_refusal.py``.
* embeddings: ``client.embeddings.create(input=, model=, encoding_format="float", dimensions=)`` —
  ``openai/resources/embeddings.py``; ``CreateEmbeddingResponse.data[].embedding``, ``.usage.prompt_tokens`` —
  ``openai/types/create_embedding_response.py``.
* image generation: ``client.images.generate(prompt=, model=, n=, size=, quality=, output_format=, response_format=)``
  — ``openai/resources/images.py``; ``ImagesResponse.data[].b64_json`` / ``.usage`` — ``openai/types/images_response.py``,
  ``openai/types/image.py``.
* speech: ``client.audio.speech.create(input=, model=, voice=, response_format=, instructions=, speed=)`` returning
  ``HttpxBinaryResponseContent`` (``.content``, ``.response.headers``) — ``openai/resources/audio/speech.py``,
  ``openai/_legacy_response.py``.
* errors: ``APIConnectionError``, ``APITimeoutError`` (``__cause__`` is the ``httpx2`` timeout class),
  ``APIStatusError`` (``.status_code``, ``.request_id`` from ``x-request-id``, ``.code``, ``.type``, ``.response``),
  ``RateLimitError``, ``AuthenticationError``, ``PermissionDeniedError``, ``BadRequestError``, ``NotFoundError``,
  ``UnprocessableEntityError``, ``InternalServerError``, ``APIResponseValidationError`` — ``openai/_exceptions.py``.
  Retry-After formats (``retry-after-ms``, ``retry-after`` seconds or HTTP date) as parsed by
  ``SyncAPIClient._parse_retry_after_header`` in ``openai/_base_client.py``.
* request id: ``BaseModel._request_id`` (``openai/_models.py``), ``x-request-id`` header.

Not used / not supported here: video (the SDK has ``resources/videos.py`` but the shared contract has no video
operation and nothing is approved — always ``UNSUPPORTED``), streaming, background mode, tools, files, batches.
Provider-side idempotency: the ``OpenAI`` client sets no idempotency header (``_idempotency_header`` is ``None`` in
``_base_client.py``), so duplicate suppression is the gateway's ledger, and an uncertain charge is never re-sent.

Security: the API key is read once at construction from the environment variable named by ``SecretRef.env_var`` and
handed to the client factory; the adapter never logs it, never stores it in its own attributes, and its ``repr`` /
errors / health never contain it. Error messages are built from fixed text plus sanitised status/code values, never
from provider payloads. Model ids come only from the router (``model_routing.py``); none is hardcoded here.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import email.utils
import json
import math
import os
import re
import time
import typing
from dataclasses import dataclass, field
from typing import Any, Callable

from brain_nexus.connectors import json_subset
from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    Complexity,
    ErrorKind,
    MediaAssetRef,
    MediaKind,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SecretRef,
    Usage,
)

AssetSink = Callable[[bytes, str, dict[str, Any]], MediaAssetRef]
AssetReader = Callable[[MediaAssetRef], bytes]
ClientFactory = Callable[..., Any]

SUPPORTED = frozenset(
    {Operation.TEXT, Operation.STRUCTURED, Operation.REASONING, Operation.EMBEDDING, Operation.IMAGE, Operation.SPEECH}
)
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
MAX_RETRY_AFTER_S = 3600.0

# Values accepted by the installed SDK's type literals (read from the SDK, not invented).
def _literal_values(alias: Any) -> frozenset[str]:
    out: set[str] = set()
    for a in typing.get_args(alias):
        if typing.get_origin(a) is typing.Literal:
            out.update(typing.get_args(a))
        elif isinstance(a, str):
            out.add(a)
    return frozenset(out)


def _sdk_literals() -> dict[str, frozenset[str]]:
    from openai.types.shared.reasoning_effort import ReasoningEffort

    return {"reasoning_effort": _literal_values(ReasoningEffort)}


_SPEECH_MIME = {"mp3": "audio/mpeg", "opus": "audio/opus", "aac": "audio/aac", "flac": "audio/flac",
                "wav": "audio/wav", "pcm": "audio/pcm"}
_IMAGE_MIME = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
_EFFORT_BY_COMPLEXITY = {Complexity.SIMPLE: "low", Complexity.STANDARD: "medium", Complexity.COMPLEX: "high"}
# Final mission fm-2-ai: 429 billing / spend-limit codes (guides/error-codes, AI-read 2026-12-21: "For billing-related
# errors, inspect error.code ... The broader error.type can still be insufficient_quota"). Never retryable.
_BILLING_429_CODES = frozenset({"insufficient_quota", "credit_balance_exhausted", "project_spend_limit_exceeded",
                                "organization_spend_limit_exceeded", "api_key_spend_limit_exceeded",
                                "organization_usage_limit_exceeded"})
# Error codes the installed SDK itself declares as policy refusals (openai/types/responses/response_error.py).
_POLICY_CODES = frozenset({"bio_policy", "misalignment_policy_violation", "image_content_policy_violation"})


@dataclass(frozen=True)
class OpenAIAdapterConfig:
    """Adapter configuration. Everything here is non-secret; the key is referenced by env-var *name* only."""

    provider_id: str = "openai"
    enabled: bool = False                      # ships disabled; the gateway additionally gates real factories
    api_key_ref: SecretRef = field(default_factory=lambda: SecretRef(env_var="OPENAI_API_KEY"))
    base_url: str | None = None                # None = SDK default endpoint
    default_timeout_s: float = 30.0
    connect_timeout_s: float = 5.0
    store_responses: bool = False              # Responses API ``store``; off = provider does not retain the response
    image_response_format: str | None = "b64_json"   # None if the configured image model rejects the parameter
    image_detail: str = "auto"                 # input_image ``detail``
    max_asset_bytes: int = 20 * 1024 * 1024    # multimodal input size bound
    # Batch 8 lane A: model id -> reasoning effort sent on TEXT/STRUCTURED requests (None = parameter omitted).
    text_reasoning_effort: dict[str, str] | None = None
    # Final mission fm-2-ai: SPEECH. Models listed here are served over the Realtime API (WebSocket; see
    # ``openai_realtime_speech.py``). Every other speech model would use the legacy ``/v1/audio/speech`` endpoint,
    # which is OFF unless ``legacy_speech_enabled`` (its only models are deprecated: shutdown 2027-01-06).
    realtime_speech_models: tuple[str, ...] = ()
    legacy_speech_enabled: bool = False
    realtime_max_script_chars: int = 2000      # ~2,000 chars fits 4,096 audio tokens (204.8 s) with margin


def _default_client_factory(**kwargs: Any) -> Any:  # pragma: no cover - only reachable in an approved real run
    import openai

    return openai.OpenAI(**kwargs)


def _safe(value: Any) -> str | None:
    s = None if value is None else str(value)
    return s if s is not None and _SAFE_TOKEN.match(s) else None


def parse_retry_after(headers: Any) -> float | None:
    """Seconds to wait from ``retry-after-ms`` / ``retry-after`` (seconds or HTTP date); clamped to [0, 3600]."""
    if headers is None:
        return None
    for name, divisor in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        raw = headers.get(name)
        if raw is None:
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isnan(v):
            continue
        return max(0.0, min(v / divisor, MAX_RETRY_AFTER_S)) if math.isfinite(v) else MAX_RETRY_AFTER_S
    raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        tup = email.utils.parsedate_tz(raw)
        if tup is None:
            return None
        return max(0.0, min(float(email.utils.mktime_tz(tup) - time.time()), MAX_RETRY_AFTER_S))
    except (TypeError, ValueError, OverflowError):
        return None


def classify_sdk_error(exc: BaseException) -> ProviderError:
    """Map an ``openai`` SDK exception to a redacted ``ProviderError`` (kind + charge status)."""
    import httpx2
    import openai

    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, openai.APITimeoutError):
        cause = exc.__cause__
        if isinstance(cause, (httpx2.ConnectTimeout, httpx2.PoolTimeout)):
            return ProviderError(ErrorKind.CONNECT_TIMEOUT, "connect timeout before the request was sent")
        # read/write timeout: the request may have reached the provider and be billed -> never blind-retry
        return ProviderError(ErrorKind.READ_TIMEOUT, "timeout after the request was sent", charge=ChargeStatus.POSSIBLE)
    if isinstance(exc, openai.APIConnectionError):
        if isinstance(exc.__cause__, httpx2.ConnectError):
            return ProviderError(ErrorKind.CONNECT_TIMEOUT, "connection failed before the request was sent")
        return ProviderError(ErrorKind.READ_TIMEOUT, "connection lost after the request was sent",
                             charge=ChargeStatus.POSSIBLE)
    if isinstance(exc, openai.APIResponseValidationError):
        return ProviderError(ErrorKind.RESPONSE_INVALID, "provider response failed SDK validation",
                             charge=ChargeStatus.POSSIBLE, http_status=exc.status_code)
    if isinstance(exc, openai.APIStatusError):
        status = exc.status_code
        code = _safe(getattr(exc, "code", None))
        etype = _safe(getattr(exc, "type", None))
        ref = _safe(exc.request_id)
        tag = f"http {status}" + (f" code={code}" if code else "")
        common = {"http_status": status, "provider_request_ref": ref}
        if status == 429:
            if code in _BILLING_429_CODES or etype in _BILLING_429_CODES:
                return ProviderError(ErrorKind.QUOTA_EXHAUSTED, f"quota exhausted ({tag})", **common)
            return ProviderError(ErrorKind.RATE_LIMITED, f"rate limited ({tag})",
                                 retry_after_s=parse_retry_after(exc.response.headers), **common)
        if status in (401, 403):
            return ProviderError(ErrorKind.AUTHENTICATION, f"authentication/permission refused ({tag})", **common)
        if code in _POLICY_CODES or (code and "content_policy" in code) or (etype and "content_policy" in etype):
            return ProviderError(ErrorKind.CONTENT_POLICY, f"provider refused content ({tag})", **common)
        if status >= 500:
            # 504: an upstream gateway timed out and the work may have completed -> ambiguous charge
            charge = ChargeStatus.POSSIBLE if status == 504 else ChargeStatus.NONE
            # Final mission fm-2-ai: 503 server_is_overloaded -> honour Retry-After-Ms / Retry-After (error-codes guide)
            return ProviderError(ErrorKind.SERVER_ERROR, f"provider server error ({tag})", charge=charge,
                                 retry_after_s=parse_retry_after(exc.response.headers), **common)
        return ProviderError(ErrorKind.INVALID_REQUEST, f"request rejected ({tag})", **common)
    if isinstance(exc, openai.OpenAIError):
        return ProviderError(ErrorKind.RESPONSE_INVALID, f"sdk error {type(exc).__name__}", charge=ChargeStatus.UNKNOWN)
    return ProviderError(ErrorKind.RESPONSE_INVALID, f"unexpected adapter failure {type(exc).__name__}",
                         charge=ChargeStatus.UNKNOWN)


class OpenAIAdapter:
    """One attempt per ``execute``; never retries (SDK built with ``max_retries=0``)."""

    synthetic = False
    supported_operations = SUPPORTED

    def __init__(self, config: OpenAIAdapterConfig | None = None, *, client_factory: ClientFactory | None = None,
                 asset_sink: AssetSink | None = None, asset_reader: AssetReader | None = None):
        self.config = config or OpenAIAdapterConfig()
        self.provider_id = self.config.provider_id
        store = MockAssetStore(synthetic=False) if asset_sink is None or asset_reader is None else None
        self._sink: AssetSink = asset_sink or store.sink  # type: ignore[union-attr]
        self._reader: AssetReader = asset_reader or store.reader  # type: ignore[union-attr]
        self._literals = _sdk_literals()
        self._last_error_kind: str | None = None
        self._client: Any = None
        self._configured = False
        ref = self.config.api_key_ref
        if self.config.enabled and ref.env_var:
            key = os.environ.get(ref.env_var) or ""
            if key:
                self._configured = True
                import httpx2

                kwargs: dict[str, Any] = {
                    "api_key": key,
                    "admin_api_key": "",  # explicit: never fall back to OPENAI_ADMIN_KEY from the environment
                    "max_retries": 0,
                    "timeout": httpx2.Timeout(self.config.default_timeout_s, connect=self.config.connect_timeout_s),
                }
                if self.config.base_url:
                    kwargs["base_url"] = self.config.base_url
                self._client = (client_factory or _default_client_factory)(**kwargs)
            del key

    # ---- redaction ------------------------------------------------------------------------------------------------
    def __repr__(self) -> str:
        return (f"OpenAIAdapter(provider_id={self.provider_id!r}, enabled={self.config.enabled}, "
                f"configured={self._configured})")

    __str__ = __repr__

    def __getstate__(self) -> dict[str, Any]:
        raise TypeError("OpenAIAdapter is not serialisable (holds a credentialed client)")

    # ---- protocol -------------------------------------------------------------------------------------------------
    def health(self) -> dict[str, Any]:
        """Static self-report; no network call."""
        return {
            "provider_id": self.provider_id,
            "kind": "real",
            "enabled": self.config.enabled,
            "configured": self._configured,
            "credential_ref": "env" if self.config.api_key_ref.env_var else ("vault" if self.config.api_key_ref.vault_ref else None),
            "supported_operations": sorted(o.value for o in self.supported_operations),
            "last_error_kind": self._last_error_kind,
            "sdk_max_retries": 0,
            "synthetic": False,
        }

    def execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        try:
            return self._execute(request, timeout_s=timeout_s, cancel=cancel)
        except ProviderError as e:
            self._last_error_kind = e.kind.value
            raise
        except Exception as e:  # noqa: BLE001 - every failure is classified, none escapes raw
            err = classify_sdk_error(e)
            self._last_error_kind = err.kind.value
            raise err from None

    # ---- internals ------------------------------------------------------------------------------------------------
    def _execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        op = request.operation
        if op not in self.supported_operations or str(request.options.get("output_media_kind", "")).lower() == "video":
            raise ProviderError(ErrorKind.UNSUPPORTED, f"operation not supported by openai adapter: {getattr(op, 'value', op)}")
        if request.provider_id != self.provider_id:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "request routed to a different provider")
        if not self.config.enabled:
            raise ProviderError(ErrorKind.PROVIDER_DISABLED, "openai adapter disabled")
        if not self._configured or self._client is None:
            raise ProviderError(ErrorKind.PROVIDER_DISABLED, "openai credential reference not configured")
        if not request.model_id:
            raise ProviderError(ErrorKind.NOT_AUTHORIZED, "model not routed (route PENDING_OWNER)")
        if not (0 < timeout_s <= 600):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "timeout out of range")
        import httpx2

        timeout = httpx2.Timeout(timeout_s, connect=min(self.config.connect_timeout_s, timeout_s))
        # Build (and validate) everything before the cancellation check, so nothing can fail after send but parsing.
        if op in (Operation.TEXT, Operation.STRUCTURED, Operation.REASONING):
            call, finish = self._prepare_responses(request, timeout)
        elif op is Operation.EMBEDDING:
            call, finish = self._prepare_embedding(request, timeout)
        elif op is Operation.IMAGE:
            call, finish = self._prepare_image(request, timeout)
        elif request.model_id in self.config.realtime_speech_models:  # Final mission fm-2-ai
            call, finish = self._prepare_realtime_speech(request, timeout_s, cancel)
        else:
            if not self.config.legacy_speech_enabled:
                raise ProviderError(ErrorKind.UNSUPPORTED, "legacy /v1/audio/speech is disabled (its models are "
                                    "deprecated); configure the model under realtime_speech_models")
            call, finish = self._prepare_speech(request, timeout)
        if cancel.cancelled:
            raise ProviderError(ErrorKind.CANCELLED, "cancelled before send")
        started = time.monotonic()
        raw = call()  # the single network attempt (SDK max_retries=0)
        latency_ms = int((time.monotonic() - started) * 1000)
        return finish(raw, latency_ms)

    # text / structured / reasoning --------------------------------------------------------------------------------
    def _input_messages(self, request: ProviderRequest) -> list[dict[str, Any]]:
        if not request.messages:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "messages required")
        out = []
        for m in request.messages:
            if not m.trusted and m.role != "user":
                # untrusted text is quarantined: it may be context, never instructions
                raise ProviderError(ErrorKind.INVALID_REQUEST, "untrusted content cannot carry the system/developer role")
            parts: list[dict[str, Any]] = []
            for p in m.parts:
                if p.kind == "text":
                    if p.text is None:
                        raise ProviderError(ErrorKind.INVALID_REQUEST, "text part without text")
                    parts.append({"type": "input_text", "text": p.text})
                else:
                    parts.append(self._image_part(p.asset))
            out.append({"role": m.role, "content": parts})
        return out

    def _image_part(self, asset: MediaAssetRef | None) -> dict[str, Any]:
        if asset is None or asset.kind is not MediaKind.IMAGE or asset.mime_type not in _IMAGE_MIME.values():
            raise ProviderError(ErrorKind.UNSUPPORTED, "image input must be a png/jpeg/webp/gif IMAGE asset")
        if asset.byte_size > self.config.max_asset_bytes:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "image input too large")
        try:
            data = self._reader(asset)
        except Exception:  # noqa: BLE001 - reader failures are never echoed
            raise ProviderError(ErrorKind.INVALID_REQUEST, "image input asset unavailable or checksum mismatch") from None

        if hashlib.sha256(data).hexdigest() != asset.sha256:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "image input checksum mismatch")
        url = f"data:{asset.mime_type};base64,{base64.b64encode(data).decode('ascii')}"
        return {"type": "input_image", "image_url": url, "detail": self.config.image_detail}

    def _prepare_responses(self, request: ProviderRequest, timeout: Any):
        kwargs: dict[str, Any] = {
            "model": request.model_id,
            "input": self._input_messages(request),
            "max_output_tokens": request.max_output_units,
            "store": self.config.store_responses,
            "timeout": timeout,
        }
        structured = request.operation is Operation.STRUCTURED or (
            request.operation is Operation.REASONING and request.json_schema is not None)
        if structured:
            if not request.json_schema:
                raise ProviderError(ErrorKind.INVALID_REQUEST, "structured output requires json_schema")
            try:
                json_subset.check_schema(request.json_schema)
            except json_subset.SchemaUnsupported as e:
                raise ProviderError(ErrorKind.INVALID_REQUEST, f"json_schema not supported: {e}") from None
            kwargs["text"] = {"format": {"type": "json_schema", "name": request.schema_name or "bn_output",
                                         "schema": request.json_schema, "strict": True}}
        if request.operation is Operation.REASONING:
            effort = request.options.get("reasoning_effort", _EFFORT_BY_COMPLEXITY[request.complexity])
            if effort not in self._literals["reasoning_effort"]:
                raise ProviderError(ErrorKind.INVALID_REQUEST, "reasoning_effort not accepted by the installed SDK")
            kwargs["reasoning"] = {"effort": effort}
        else:
            # Batch 8 lane A: current text models reason by default (gpt-6-luna default effort "medium", docs) and
            # reasoning tokens count against max_output_tokens: a small TEXT/STRUCTURED budget can end "incomplete"
            # before any visible output. The owner configures a per-model effort (e.g. "none") for these operations.
            effort = request.options.get("reasoning_effort") or (self.config.text_reasoning_effort or {}).get(
                request.model_id or "")
            if effort is not None:
                if effort not in self._literals["reasoning_effort"]:
                    raise ProviderError(ErrorKind.INVALID_REQUEST, "reasoning_effort not accepted by the installed SDK")
                kwargs["reasoning"] = {"effort": effort}

        def call():
            return self._client.responses.create(**kwargs)

        def finish(resp: Any, latency_ms: int) -> ProviderResponse:
            ref = _safe(getattr(resp, "_request_id", None)) or _safe(getattr(resp, "id", None))
            u = getattr(resp, "usage", None)
            usage = responses_usage(u)
            charge = ChargeStatus.CONFIRMED if u is not None else ChargeStatus.POSSIBLE
            status = getattr(resp, "status", None)
            err = getattr(resp, "error", None)
            if err is not None or status == "failed":
                code = _safe(getattr(err, "code", None))
                kind = ErrorKind.CONTENT_POLICY if code in _POLICY_CODES else ErrorKind.SERVER_ERROR
                raise ProviderError(kind, f"provider response failed (code={code})", charge=charge,
                                    provider_request_ref=ref)
            if status == "incomplete":
                reason = _safe(getattr(getattr(resp, "incomplete_details", None), "reason", None))
                kind = ErrorKind.CONTENT_POLICY if reason == "content_filter" else ErrorKind.RESPONSE_INVALID
                raise ProviderError(kind, f"provider response incomplete (reason={reason})", charge=charge,
                                    provider_request_ref=ref)
            if status not in (None, "completed"):
                raise ProviderError(ErrorKind.RESPONSE_INVALID, f"unexpected response status {_safe(status)}",
                                    charge=charge, provider_request_ref=ref)
            for item in getattr(resp, "output", None) or []:
                for c in getattr(item, "content", None) or []:
                    if getattr(c, "type", None) == "refusal":
                        raise ProviderError(ErrorKind.CONTENT_POLICY, "model refused the request", charge=charge,
                                            provider_request_ref=ref)
            text = resp.output_text
            output_json = None
            if structured:
                try:
                    output_json = json.loads(text)
                    if not isinstance(output_json, dict):
                        raise ValueError("top level must be an object")
                    json_subset.validate(output_json, request.json_schema)
                except (ValueError, json_subset.SchemaViolation) as e:
                    rule = e.rule if isinstance(e, json_subset.SchemaViolation) else "not a JSON object"
                    path = e.path if isinstance(e, json_subset.SchemaViolation) else ""
                    raise ProviderError(ErrorKind.RESPONSE_INVALID, f"structured output invalid at {path or '/'}: {rule}",
                                        charge=charge, provider_request_ref=ref) from None
            return ProviderResponse(
                idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
                operation=request.operation, output_text=None if structured else text, output_json=output_json,
                usage=usage, provider_request_ref=ref, latency_ms=latency_ms, synthetic=False)

        return call, finish

    # embeddings ---------------------------------------------------------------------------------------------------
    def _prepare_embedding(self, request: ProviderRequest, timeout: Any):
        texts = list(request.input_texts)
        if not texts or any(not t for t in texts) or len(texts) > 2048:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "embedding needs 1..2048 non-empty input_texts")
        kwargs: dict[str, Any] = {"model": request.model_id, "input": texts, "encoding_format": "float",
                                  "timeout": timeout}
        dims = request.options.get("dimensions")
        if dims is not None:
            if not isinstance(dims, int) or isinstance(dims, bool) or dims < 1:
                raise ProviderError(ErrorKind.INVALID_REQUEST, "dimensions must be a positive integer")
            kwargs["dimensions"] = dims

        def call():
            return self._client.embeddings.create(**kwargs)

        def finish(resp: Any, latency_ms: int) -> ProviderResponse:
            ref = _safe(getattr(resp, "_request_id", None))
            data = list(getattr(resp, "data", None) or [])
            u = getattr(resp, "usage", None)
            usage = Usage(input_units=getattr(u, "prompt_tokens", None), output_units=0)
            if len(data) != len(texts):
                raise ProviderError(ErrorKind.RESPONSE_INVALID, "embedding count mismatch",
                                    charge=ChargeStatus.CONFIRMED, provider_request_ref=ref)
            vectors = []
            for d in sorted(data, key=lambda d: getattr(d, "index", 0)):
                vec = getattr(d, "embedding", None)
                if not isinstance(vec, list) or not vec or not all(
                        isinstance(x, (int, float)) and math.isfinite(x) for x in vec):
                    raise ProviderError(ErrorKind.RESPONSE_INVALID, "embedding vector invalid",
                                        charge=ChargeStatus.CONFIRMED, provider_request_ref=ref)
                if dims is not None and len(vec) != dims:
                    raise ProviderError(ErrorKind.RESPONSE_INVALID, "embedding dimension mismatch",
                                        charge=ChargeStatus.CONFIRMED, provider_request_ref=ref)
                vectors.append(tuple(float(x) for x in vec))
            return ProviderResponse(
                idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
                operation=request.operation, embeddings=tuple(vectors), usage=usage, provider_request_ref=ref,
                latency_ms=latency_ms, synthetic=False)

        return call, finish

    # images -------------------------------------------------------------------------------------------------------
    def _prompt_text(self, request: ProviderRequest) -> str:
        if any(p.kind != "text" for m in request.messages for p in m.parts):
            raise ProviderError(ErrorKind.UNSUPPORTED, "image generation takes a text prompt only (no image edit)")
        if any(not m.trusted for m in request.messages if m.role != "user"):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "untrusted content cannot carry the system/developer role")
        text = "\n".join(p.text or "" for m in request.messages for p in m.parts).strip()
        if not text:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "image prompt required")
        return text

    def _prepare_image(self, request: ProviderRequest, timeout: Any):
        prompt = self._prompt_text(request)
        fmt = request.options.get("output_format", "png")
        if fmt not in _IMAGE_MIME:
            raise ProviderError(ErrorKind.UNSUPPORTED, "image output_format must be png/jpeg/webp/gif")
        kwargs: dict[str, Any] = {"model": request.model_id, "prompt": prompt, "n": 1, "timeout": timeout}
        if "output_format" in request.options:
            kwargs["output_format"] = fmt
        if self.config.image_response_format:
            kwargs["response_format"] = self.config.image_response_format
        for opt in ("size", "quality"):
            v = request.options.get(opt)
            if v is not None:
                if not isinstance(v, str) or not _SAFE_TOKEN.match(v):
                    raise ProviderError(ErrorKind.INVALID_REQUEST, f"invalid image {opt}")
                kwargs[opt] = v

        def call():
            return self._client.images.generate(**kwargs)

        def finish(resp: Any, latency_ms: int) -> ProviderResponse:
            ref = _safe(getattr(resp, "_request_id", None))
            data = list(getattr(resp, "data", None) or [])
            b64 = getattr(data[0], "b64_json", None) if len(data) == 1 else None
            if not b64:
                # A URL-only answer would need a second (unapproved) download request: refuse instead.
                raise ProviderError(ErrorKind.RESPONSE_INVALID, "image response carried no inline image data",
                                    charge=ChargeStatus.CONFIRMED, provider_request_ref=ref)
            try:
                blob = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                raise ProviderError(ErrorKind.RESPONSE_INVALID, "image data not valid base64",
                                    charge=ChargeStatus.CONFIRMED, provider_request_ref=ref) from None
            out_fmt = getattr(resp, "output_format", None) or fmt
            mime = _IMAGE_MIME.get(out_fmt, _IMAGE_MIME[fmt])
            u = getattr(resp, "usage", None)
            usage = (Usage(input_units=getattr(u, "input_tokens", None), output_units=getattr(u, "output_tokens", None))
                     if u is not None else Usage(input_units=None, output_units=1))
            asset = self._sink(blob, mime, {"provider_id": self.provider_id, "model_id": request.model_id,
                                            "request_id": ref, "synthetic": False})
            del blob
            return ProviderResponse(
                idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
                operation=request.operation, asset=asset, usage=usage, provider_request_ref=ref,
                latency_ms=latency_ms, synthetic=False)

        return call, finish

    # speech -------------------------------------------------------------------------------------------------------
    def _prepare_speech(self, request: ProviderRequest, timeout: Any):
        if len(request.input_texts) != 1 or not request.input_texts[0]:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speech needs exactly one non-empty input_text")
        text = request.input_texts[0]
        if len(text) > 4096:  # documented SDK bound (openai/types/audio/speech_create_params.py)
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speech input exceeds 4096 characters")
        voice = request.options.get("voice")
        if not isinstance(voice, str) or not _SAFE_TOKEN.match(voice):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speech requires an explicit configured voice option")
        fmt = request.options.get("response_format", "mp3")
        if fmt not in _SPEECH_MIME:
            raise ProviderError(ErrorKind.UNSUPPORTED, "speech response_format not supported")
        kwargs: dict[str, Any] = {"model": request.model_id, "input": text, "voice": voice, "response_format": fmt,
                                  "timeout": timeout}
        instr = request.options.get("instructions")
        if instr is not None:
            if not isinstance(instr, str):
                raise ProviderError(ErrorKind.INVALID_REQUEST, "instructions must be text")
            kwargs["instructions"] = instr

        def call():
            return self._client.audio.speech.create(**kwargs)

        def finish(resp: Any, latency_ms: int) -> ProviderResponse:
            http = getattr(resp, "response", None)
            ref = _safe(http.headers.get("x-request-id")) if http is not None else None
            blob = resp.content
            if not isinstance(blob, (bytes, bytearray)) or not blob:
                raise ProviderError(ErrorKind.RESPONSE_INVALID, "speech response empty",
                                    charge=ChargeStatus.CONFIRMED, provider_request_ref=ref)
            asset = self._sink(bytes(blob), _SPEECH_MIME[fmt], {"provider_id": self.provider_id,
                                                               "model_id": request.model_id, "request_id": ref,
                                                               "synthetic": False})
            del blob
            return ProviderResponse(
                idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
                operation=request.operation, asset=asset, usage=Usage(input_units=len(text), output_units=None),
                provider_request_ref=ref, latency_ms=latency_ms, synthetic=False)

        return call, finish


    # speech over the Realtime API (final mission fm-2-ai) ------------------------------------------------------------
    def _prepare_realtime_speech(self, request: ProviderRequest, timeout_s: float, cancel: CancelToken):
        from brain_nexus.connectors.adapters import openai_realtime_speech as rt

        if len(request.input_texts) != 1 or not request.input_texts[0].strip():
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speech needs exactly one non-empty input_text")
        text = request.input_texts[0]
        if len(text) > self.config.realtime_max_script_chars:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speech script too long for one bounded realtime response "
                                                           "(split it)")
        voice = request.options.get("voice")
        if not isinstance(voice, str) or voice not in rt.sdk_voices():
            raise ProviderError(ErrorKind.INVALID_REQUEST, "speech requires an explicit built-in realtime voice")
        fmt = request.options.get("response_format", "wav")
        if fmt != "wav":
            raise ProviderError(ErrorKind.UNSUPPORTED, "realtime speech produces wav (16-bit 24 kHz mono) only")
        if not 1 <= request.max_output_units <= rt.REALTIME_MAX_OUTPUT_TOKENS:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "realtime speech max_output_units must be 1..4096")
        instr = request.options.get("instructions")
        if instr is not None and (not isinstance(instr, str) or len(instr) > 500):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "instructions must be text of at most 500 characters")
        model = request.model_id or ""

        def call():
            return rt.run_realtime_speech(self._client, model=model, script=text, voice=voice, instructions=instr,
                                          max_output_tokens=request.max_output_units, timeout_s=timeout_s,
                                          connect_timeout_s=self.config.connect_timeout_s, cancel=cancel)

        def finish(res: Any, latency_ms: int) -> ProviderResponse:
            wav = rt.pcm_to_wav(res.pcm)
            asset = self._sink(wav, "audio/wav", {"provider_id": self.provider_id, "model_id": request.model_id,
                                                  "request_id": res.response_ref, "duration_ms": res.duration_ms,
                                                  "synthetic": False})
            del wav
            return ProviderResponse(
                idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=request.model_id,
                operation=request.operation, asset=asset, usage=res.usage, provider_request_ref=res.response_ref,
                latency_ms=latency_ms, synthetic=False)

        return call, finish


def adapter_config_from(data: dict[str, Any], *, provider_id: str = "openai") -> OpenAIAdapterConfig:
    """Build the adapter config from the ``providers.<id>`` section of the provider config file (no secrets in it)."""
    sec = (data.get("providers") or {}).get(provider_id)
    if not isinstance(sec, dict):
        raise ValueError(f"provider config has no section for {provider_id}")
    allowed = {"enabled", "api_key_env", "base_url", "default_timeout_s", "connect_timeout_s", "store_responses",
               "image_response_format", "image_detail", "text_reasoning_effort",
               "realtime_speech_models", "legacy_speech_enabled", "realtime_max_script_chars"}  # + fm-2-ai
    if set(sec) - allowed:
        raise ValueError("provider config section has unknown keys")
    kw: dict[str, Any] = {k: sec[k] for k in sec if k != "api_key_env" and sec[k] is not None}
    # Batch 7 lane A: an explicit null omits ``response_format`` (for image models that reject the parameter).
    if "image_response_format" in sec and sec["image_response_format"] is None:
        kw["image_response_format"] = None
    if not isinstance(kw.get("enabled", False), bool):
        raise ValueError("enabled must be a boolean")
    tre = kw.get("text_reasoning_effort")
    if tre is not None and (not isinstance(tre, dict) or not all(
            isinstance(k, str) and k and isinstance(v, str) and v for k, v in tre.items())):
        raise ValueError("text_reasoning_effort must map model ids to effort strings")
    rsm = kw.get("realtime_speech_models")
    if rsm is not None:
        if not isinstance(rsm, list) or not all(isinstance(m, str) and m for m in rsm):
            raise ValueError("realtime_speech_models must be a list of model ids")
        kw["realtime_speech_models"] = tuple(rsm)
    if not isinstance(kw.get("legacy_speech_enabled", False), bool):
        raise ValueError("legacy_speech_enabled must be a boolean")
    mx = kw.get("realtime_max_script_chars", 2000)
    if not isinstance(mx, int) or isinstance(mx, bool) or not 1 <= mx <= 5000:
        raise ValueError("realtime_max_script_chars must be 1..5000")
    return OpenAIAdapterConfig(provider_id=provider_id, api_key_ref=SecretRef(env_var=sec.get("api_key_env") or "OPENAI_API_KEY"),
                               **kw)


# =====================================================================================================================
# Batch 8 lane A: usage mapping with cached-input, cache-write and reasoning detail
# =====================================================================================================================
def _int_or_none(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def responses_usage(u: Any) -> Usage:
    """``Usage`` from an SDK ``ResponseUsage`` (``openai/types/responses/response_usage.py`` in openai==3.63.0:
    ``input_tokens``, ``input_tokens_details.cached_tokens|cache_write_tokens``, ``output_tokens``,
    ``output_tokens_details.reasoning_tokens``). Absent detail = ``None`` (not 0)."""
    if u is None:
        return Usage(input_units=None, output_units=None)
    ind, outd = getattr(u, "input_tokens_details", None), getattr(u, "output_tokens_details", None)
    return Usage(input_units=_int_or_none(getattr(u, "input_tokens", None)),
                 output_units=_int_or_none(getattr(u, "output_tokens", None)),
                 cached_input_units=_int_or_none(getattr(ind, "cached_tokens", None)),
                 cache_write_units=_int_or_none(getattr(ind, "cache_write_tokens", None)),
                 reasoning_units=_int_or_none(getattr(outd, "reasoning_tokens", None)))
