"""Shared provider interfaces (batch 5; owned by the main session; lanes implement against this, never redefine it).

One typed contract between three layers:

* the **gateway** (``provider_gateway.py``, lane A): authorization, budget, retries, circuit breaker, concurrency,
  idempotency, audit, reconciliation. The ONLY code allowed to call an adapter.
* the **adapters** (``connectors/adapters/*``, lane B): one per provider; translate ``ProviderRequest`` into a provider
  API call and the provider answer into ``ProviderResponse``; classify every failure as a ``ProviderError``. Adapters
  never retry, never reserve budget and never read secrets other than through ``SecretRef``.
* the **Central Brain** (lane C): builds ``ProviderRequest`` objects from typed model tasks and consumes
  ``ProviderResponse`` (never a raw SDK object).

Nothing here makes a network call or authorizes spend. Model ids and prices are configuration (``ModelRoute``,
``RateSnapshot``): unknown is ``None`` and an unknown price makes a real request inadmissible (fail closed).
Binary media never travels in these objects: only ``MediaAssetRef`` (a checksum + storage reference).
"""

from __future__ import annotations

import enum
import threading
from typing import Annotated, Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"


class Operation(str, enum.Enum):
    """What a request asks for. An adapter declares the subset it really supports."""

    TEXT = "text"                    # free text generation
    STRUCTURED = "structured"        # JSON output validated against ``ProviderRequest.json_schema``
    REASONING = "reasoning"          # text/structured with a reasoning-capable model (bounded effort)
    EMBEDDING = "embedding"          # vector(s) for input text
    IMAGE = "image"                  # image generation -> MediaAssetRef
    SPEECH = "speech"                # text-to-speech -> MediaAssetRef
    # 2026-12-21 (office, HeyGen lane): asynchronous avatar/presenter video -> MediaAssetRef(kind=VIDEO). Priced per
    # second of output (RateSnapshot.unit "second"); the request carries the script in ``input_texts`` and a
    # conservative ``options["max_duration_s"]`` bound computed by ``media/video_tasks.py`` (never caller-trusted).
    VIDEO = "video"
    # Multimodal *input* (images as context) is expressed with ContentPart(kind="image_ref") on TEXT/STRUCTURED.


class Complexity(str, enum.Enum):
    """Routing hint from the task; the router maps it to a configured model (never hardcoded here)."""

    SIMPLE = "simple"
    STANDARD = "standard"
    COMPLEX = "complex"


class MediaKind(str, enum.Enum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"


class MediaAssetRef(BaseModel):
    """Reference to a stored asset. The bytes live in object storage; workflow histories carry only this."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    asset_id: Annotated[str, Field(pattern=_ID)]
    kind: MediaKind
    mime_type: Annotated[str, Field(pattern=r"^[a-z]+/[a-z0-9.+-]{1,64}$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    byte_size: Annotated[int, Field(ge=0, le=2_000_000_000)]
    # Mission 41 lane B: cloudinary://<resource_type>/<delivery_type>/<public_id> for an asset held in Cloudinary
    storage_ref: Annotated[str, Field(pattern=r"^(s3|mock|cloudinary)://[A-Za-z0-9._/-]{1,512}$")]
    width: Annotated[int, Field(ge=1, le=16384)] | None = None
    height: Annotated[int, Field(ge=1, le=16384)] | None = None
    duration_ms: Annotated[int, Field(ge=0, le=86_400_000)] | None = None
    provider_id: str | None = None
    model_id: str | None = None
    request_id: str | None = None
    synthetic: bool


class ContentPart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["text", "image_ref"]
    text: str | None = None
    asset: MediaAssetRef | None = None

    @field_validator("asset")
    @classmethod
    def _image_only(cls, v: MediaAssetRef | None) -> MediaAssetRef | None:
        if v is not None and v.kind is not MediaKind.IMAGE:
            raise ValueError("image_ref parts carry an IMAGE asset")
        return v


class Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["system", "developer", "user"]
    parts: Annotated[tuple[ContentPart, ...], Field(min_length=1, max_length=32)]
    trusted: bool  # False for any text derived from untrusted input (quarantined, never instructions)


class ProviderRequest(BaseModel):
    """One logical provider call. ``idempotency_key`` is stable across retries of the same logical call."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    idempotency_key: Annotated[str, Field(min_length=8, max_length=200)]
    correlation_id: Annotated[str, Field(min_length=1, max_length=200)]
    tenant_id: str
    brand_id: str | None
    provider_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    operation: Operation
    complexity: Complexity = Complexity.STANDARD
    model_id: str | None = None           # resolved by the router; None until routed
    messages: tuple[Message, ...] = ()
    input_texts: tuple[str, ...] = ()     # EMBEDDING / SPEECH input
    json_schema: dict[str, Any] | None = None
    schema_name: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")] | None = None
    max_output_units: Annotated[int, Field(ge=1, le=200_000)] = 1024
    timeout_s: Annotated[float, Field(gt=0, le=600)] | None = None
    options: dict[str, Any] = Field(default_factory=dict)  # e.g. image size, voice; adapter validates
    run_id: str | None = None             # per-run budget key (Central Brain execution id)


class Usage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    input_units: int | None = None   # tokens / characters / images, per RateSnapshot.unit
    output_units: int | None = None
    cost_microcredits: int | None = None   # None = UNKNOWN (never 0 by default)
    cost_status: Literal["KNOWN", "ESTIMATED", "UNKNOWN"] = "UNKNOWN"
    # Batch 8 lane A: provider-reported detail. Both are SUBSETS of the totals above (OpenAI Responses usage:
    # ``input_tokens_details.cached_tokens`` is part of ``input_tokens``; ``output_tokens_details.reasoning_tokens``
    # is part of ``output_tokens`` and is billed as output). ``None`` = not reported.
    cached_input_units: Annotated[int, Field(ge=0)] | None = None
    cache_write_units: Annotated[int, Field(ge=0)] | None = None   # ``input_tokens_details.cache_write_tokens``
    reasoning_units: Annotated[int, Field(ge=0)] | None = None
    # Final mission fm-2-ai: audio output tokens (Realtime ``response.usage.output_token_details.audio_tokens``), a
    # SUBSET of ``output_units`` billed at ``RateSnapshot.audio_output_microcredits_per_unit``. ``None`` = not reported.
    audio_output_units: Annotated[int, Field(ge=0)] | None = None


class ProviderResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    idempotency_key: str
    provider_id: str
    model_id: str | None
    operation: Operation
    output_text: str | None = None
    output_json: dict[str, Any] | None = None
    embeddings: tuple[tuple[float, ...], ...] | None = None
    asset: MediaAssetRef | None = None
    usage: Usage
    provider_request_ref: str | None = None  # provider-side id for reconciliation (never a secret)
    latency_ms: int | None = None
    served_model: str | None = None  # the model the answer names itself; None: the provider does not say it
    synthetic: bool


class ErrorKind(str, enum.Enum):
    CONNECT_TIMEOUT = "connect_timeout"      # request never reached the provider: retryable, no charge
    READ_TIMEOUT = "read_timeout"            # request may have been processed: UNCERTAIN charge, never blind-retry
    RATE_LIMITED = "rate_limited"            # 429 with/without Retry-After: retryable after delay
    QUOTA_EXHAUSTED = "quota_exhausted"      # 429 insufficient quota / billing: NOT retryable
    AUTHENTICATION = "authentication"        # 401/403: NOT retryable
    INVALID_REQUEST = "invalid_request"      # 400/404/422: NOT retryable
    CONTENT_POLICY = "content_policy"        # provider refused content: NOT retryable
    SERVER_ERROR = "server_error"            # 5xx: retryable; charge POSSIBLE only if stated by the provider
    RESPONSE_INVALID = "response_invalid"    # provider answered but output failed validation
    UNSUPPORTED = "unsupported"              # operation not supported by this adapter
    CANCELLED = "cancelled"
    CIRCUIT_OPEN = "circuit_open"
    CONCURRENCY_LIMIT = "concurrency_limit"
    BUDGET_EXCEEDED = "budget_exceeded"
    PROVIDER_DISABLED = "provider_disabled"
    NOT_AUTHORIZED = "not_authorized"


class ChargeStatus(str, enum.Enum):
    NONE = "NONE"
    POSSIBLE = "POSSIBLE"
    CONFIRMED = "CONFIRMED"
    UNKNOWN = "UNKNOWN"


RETRYABLE = frozenset({ErrorKind.CONNECT_TIMEOUT, ErrorKind.RATE_LIMITED, ErrorKind.SERVER_ERROR})


class ProviderError(Exception):
    """Structured, redacted failure. ``message`` must never contain a secret or raw provider payload."""

    def __init__(self, kind: ErrorKind, message: str, *, charge: ChargeStatus = ChargeStatus.NONE,
                 retry_after_s: float | None = None, http_status: int | None = None,
                 provider_request_ref: str | None = None, provider_code: str | None = None):
        super().__init__(f"{kind.value}: {message}")
        self.kind = kind
        self.message = message
        self.charge = charge
        self.retry_after_s = retry_after_s
        self.http_status = http_status
        self.provider_request_ref = provider_request_ref
        self.provider_code = provider_code  # the provider's own error code (a short token), when it sent one

    @property
    def retryable(self) -> bool:
        # An uncertain charge is never retryable, whatever the kind.
        return self.kind in RETRYABLE and self.charge in (ChargeStatus.NONE,)


class CancelToken:
    """Cooperative cancellation shared by gateway and adapter (thread-safe)."""

    def __init__(self) -> None:
        self._ev = threading.Event()

    def cancel(self) -> None:
        self._ev.set()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()


class SecretRef(BaseModel):
    """Where a secret lives. Only the *name* of an environment variable or a vault reference; never the value."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    env_var: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")] | None = None
    vault_ref: str | None = None


class ModelRoute(BaseModel):
    """Configured mapping (provider, operation, complexity) -> model id. Loaded from local config, never hardcoded."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str
    operation: Operation
    complexity: Complexity
    model_id: str | None   # None = PENDING_OWNER: requests for this route are refused
    verified_at: str | None = None  # when a human checked the model id against provider docs


class RateSnapshot(BaseModel):
    """Versioned price per unit for one (provider, model). ``None`` rates = UNKNOWN -> real request refused."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_id: str
    model_id: str
    version: str
    unit: Literal["token", "1k_tokens", "image", "character", "second"]
    input_microcredits_per_unit: int | None
    output_microcredits_per_unit: int | None
    # Batch 9 lane 1: AI_DOCS_READ = generated from AI-read official docs; never admissible (owner verification pending)
    source: Literal["SYNTHETIC", "OWNER_VERIFIED", "PENDING_OWNER", "AI_DOCS_READ"]
    # Batch 8 lane A: optional discounted rate for provider-cached input units. ``None`` = cached input is costed at
    # the full input rate (an upper bound, never an under-estimate). Reasoning units are billed at the output rate.
    cached_input_microcredits_per_unit: int | None = None
    cache_write_microcredits_per_unit: int | None = None  # prompt-cache writes; None + reported writes = UNKNOWN cost
    # Final mission fm-2-ai (all optional, owner-verified with the rate; None = not configured => fail closed):
    # * audio output price (Realtime speech: audio output tokens cost more than text output tokens). A SPEECH request
    #   with a token-unit rate is estimable ONLY when this is set (the estimate uses max(output, audio_output)).
    # * upper bound of provider tokens per INPUT image (multimodal input) at the adapter's configured ``image_detail``;
    #   a request with image parts is estimable only when this is set.
    audio_output_microcredits_per_unit: int | None = None
    image_input_max_units_per_image: int | None = None


@runtime_checkable
class ProviderAdapter(Protocol):
    """Implemented by every adapter (mock or real). Called ONLY by the gateway."""

    provider_id: str
    synthetic: bool
    supported_operations: frozenset[Operation]

    def execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        """One attempt. Raise ProviderError (classified) on any failure; never retry internally."""
        ...

    def health(self) -> dict[str, Any]:
        """Static/self-reported state only (configured, enabled, last error kind). Never makes a paid call."""
        ...
