"""Canonical contract models (PROTOTYPE) per PROPOSED ADR-0016.

* RFC 3339 UTC timestamps, ``Z`` suffix, exactly millisecond precision.
* snake_case, ``extra="forbid"`` (unknown keys reject).
* One ``Scope`` shape ``{tenant_id, brand_id|null, property_id|null}``; property => brand.
* ``generation`` 1 <= g <= 2**63-1; ``expected_generation`` >= 0 for configure CAS.

K01 field list verified against ``TEAM_REQUIREMENTS_TREE_RC3.json#/contracts[0]/fields``
and the machine schema ``openapi.json#/components/schemas/event`` (adds required-nullable
``brand_id``). Scope fields in any payload are a *claim*; authority comes from authn.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
    model_validator,
)

SCHEMA_VERSION = "0.1.0-proto"
MAX_GENERATION = 2**63 - 1

_RFC3339_MS_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
RFC3339_PATTERN = _RFC3339_MS_Z.pattern


def _parse_utc(v: Any) -> datetime:
    if isinstance(v, bool) or isinstance(v, (int, float)):
        # Epoch numbers are only accepted through a boundary adapter (ADR-0016 C-01).
        raise ValueError("numeric epoch not accepted on the canonical wire")
    if isinstance(v, datetime):
        if v.tzinfo is None or v.utcoffset() != timedelta(0):
            raise ValueError("datetime must be timezone-aware UTC")
        if v.microsecond % 1000:
            raise ValueError("sub-millisecond precision rejected")
        return v.astimezone(timezone.utc)
    if isinstance(v, str):
        if not _RFC3339_MS_Z.match(v):
            raise ValueError("timestamp must be RFC 3339 UTC 'YYYY-MM-DDTHH:MM:SS.mmmZ'")
        return datetime.strptime(v, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    raise ValueError("timestamp must be an RFC 3339 UTC string")


def format_utc(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def utc_now_ms() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=(now.microsecond // 1000) * 1000)


UtcTimestamp = Annotated[
    datetime,
    BeforeValidator(_parse_utc),
    PlainSerializer(format_utc, return_type=str, when_used="always"),
    WithJsonSchema({"type": "string", "format": "date-time", "pattern": RFC3339_PATTERN}),
]



def _answer_time(v: Any) -> Any:
    """A stored time carries microseconds (and, inside JSON, an ISO text): cut to the milliseconds of the wire format."""
    if isinstance(v, str) and not _RFC3339_MS_Z.match(v):
        v = datetime.fromisoformat(v)
    if isinstance(v, datetime) and v.tzinfo is not None:
        v = v.astimezone(timezone.utc)
        v = v.replace(microsecond=v.microsecond // 1000 * 1000)
    return _parse_utc(v)


# For answers only: a request still has to send the exact wire format (``UtcTimestamp``).
AnswerTimestamp = Annotated[
    datetime,
    BeforeValidator(_answer_time),
    PlainSerializer(format_utc, return_type=str, when_used="always"),
    WithJsonSchema({"type": "string", "format": "date-time", "pattern": RFC3339_PATTERN}),
]

NonEmpty = Annotated[str, Field(min_length=1, max_length=256)]
SemVer = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")]
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Generation = Annotated[int, Field(ge=1, le=MAX_GENERATION, strict=True)]
ExpectedGeneration = Annotated[int, Field(ge=0, le=MAX_GENERATION, strict=True)]


class CanonicalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


def _check_scope_shape(brand_id: str | None, property_id: str | None) -> None:
    if property_id is not None and brand_id is None:
        raise ValueError("invalid scope: property_id set while brand_id is null")


class Scope(CanonicalModel):
    """Canonical scope. All three keys are required; brand/property are nullable."""

    tenant_id: NonEmpty
    brand_id: NonEmpty | None
    property_id: NonEmpty | None

    @model_validator(mode="after")
    def _shape(self) -> "Scope":
        _check_scope_shape(self.brand_id, self.property_id)
        return self


class Route(CanonicalModel):
    scope: Scope
    platform: NonEmpty
    account_id: NonEmpty
    format: NonEmpty


class Provenance(BaseModel):
    """K01 provenance. Reference machine schema requires source_id + permission_ref and
    allows additional properties; the prototype keeps that (documented deviation from
    extra=forbid)."""

    model_config = ConfigDict(extra="allow", frozen=True)
    source_id: NonEmpty
    permission_ref: NonEmpty


class EventStatus(str, Enum):
    accepted = "accepted"
    rejected = "rejected"
    duplicate = "duplicate"


def _event_type(v: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", v):
        raise ValueError("event_type must be a dotted lowercase name, e.g. task.submitted")
    return v


class K01Envelope(CanonicalModel):
    """K01 canonical event envelope (all fields required; nullable ones are required-nullable)."""

    event_id: UUID
    event_type: Annotated[str, AfterValidator(_event_type)]
    schema_version: SemVer
    tenant_id: NonEmpty
    brand_id: NonEmpty | None
    niche_id: NonEmpty | None
    property_id: NonEmpty | None
    task_id: NonEmpty
    correlation_id: NonEmpty
    causation_id: NonEmpty | None
    actor_id: NonEmpty
    occurred_at: UtcTimestamp
    received_at: UtcTimestamp
    idempotency_key: NonEmpty
    payload_ref: NonEmpty
    provenance: Provenance
    status: EventStatus
    trace_id: NonEmpty

    @model_validator(mode="after")
    def _invariants(self) -> "K01Envelope":
        _check_scope_shape(self.brand_id, self.property_id)
        if self.occurred_at > self.received_at:
            raise ValueError("occurred_at must be <= received_at")
        return self

    def scope_claim(self) -> Scope:
        return Scope(tenant_id=self.tenant_id, brand_id=self.brand_id, property_id=self.property_id)


class AckStatus(str, Enum):
    accepted = "accepted"
    duplicate = "duplicate"
    held = "held"


class Ack(CanonicalModel):
    """Typed ack (field set from legacy AckV41, per ADR-0016 C-13)."""

    record_id: NonEmpty
    status: AckStatus
    trace_id: NonEmpty
    schema_version: SemVer = SCHEMA_VERSION


class ErrorCode(str, Enum):
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    SCOPE_MISMATCH = "SCOPE_MISMATCH"
    ACTOR_MISMATCH = "ACTOR_MISMATCH"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    NOT_FOUND = "NOT_FOUND"


class Error(CanonicalModel):
    """Typed error (field set from legacy ErrorV41, per ADR-0016 C-13)."""

    code: ErrorCode
    message: str
    trace_id: NonEmpty
    retryable: bool = False


class Decision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    HOLD = "HOLD"


class EvidenceSource(str, Enum):
    PRIVATE_ACTUAL = "PRIVATE_ACTUAL"
    SYNTHETIC = "SYNTHETIC"


class EvidenceReceipt(CanonicalModel):
    receipt_id: NonEmpty
    kind: NonEmpty
    source: EvidenceSource
    synthetic: bool
    observed_at: UtcTimestamp
    digest: Sha256Hex
    expires_at: UtcTimestamp | None = None  # Mission 45: after this the receipt proves nothing


class PublishMode(str, Enum):
    sandbox = "sandbox"  # mock delivery; synthetic receipt; never a real publication
    live = "live"  # real publication; globally OFF


class PublishRequest(CanonicalModel):
    route: Route
    asset_sha256: Sha256Hex
    idempotency_key: NonEmpty
    config_generation: Generation
    mode: PublishMode
    author_id: NonEmpty
    approval_id: UUID | None = None
    evidence: tuple[EvidenceReceipt, ...] = ()
    destinations: tuple[NonEmpty, ...] = ()  # every link of the words (Mission 45)


class ConfigureRouteRequest(CanonicalModel):
    """Configure CAS input: expected_generation >= 0 (0 = no prior config)."""

    route: Route
    expected_generation: ExpectedGeneration


class ProviderResult(CanonicalModel):
    provider_id: NonEmpty
    output: str
    synthetic: bool
    provider_account_ref: NonEmpty
    units: Annotated[int, Field(ge=0)]
    reservation_id: UUID


EXPORTED_MODELS: dict[str, type[BaseModel]] = {
    "k01_envelope": K01Envelope,
    "scope": Scope,
    "route": Route,
    "ack": Ack,
    "error": Error,
    "evidence_receipt": EvidenceReceipt,
    "publish_request": PublishRequest,
    "configure_route_request": ConfigureRouteRequest,
    "provider_result": ProviderResult,
}

