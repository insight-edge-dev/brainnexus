"""Deterministic OpenAI failure classification (home lane A, 2026-12-21; sandbox, pre-T00). Pure: no SDK, no I/O.

One decision table for every failure the adapter can see, so the SDK mapping (``openai_adapter.classify_sdk_error``)
and tests share the same rules. Each decision has a *disposition*:

* ``RETRY``     - nothing was charged and a later attempt may succeed (gateway: bounded full-jitter backoff,
                  Retry-After honoured; see ``gateway_policy.backoff_delay``);
* ``NO_RETRY``  - nothing was charged, but repeating the same request cannot succeed (fix the request / credential /
                  quota first);
* ``UNCERTAIN`` - the request may have been processed and billed after it was submitted. It is **never re-sent**: the
                  gateway keeps the reservation and marks it UNCERTAIN for reconciliation with evidence.

Table (HTTP status -> kind / charge / disposition):

====================  ===================  ========  ===========  ==========================================
status / failure      kind                 charge    disposition  why
====================  ===================  ========  ===========  ==========================================
400                   INVALID_REQUEST      NONE      NO_RETRY     malformed request
400 + policy code     CONTENT_POLICY       NONE      NO_RETRY     provider refused the content
401, 403              AUTHENTICATION       NONE      NO_RETRY     key / permission / region
404                   INVALID_REQUEST      NONE      NO_RETRY     unknown model or resource
408                   READ_TIMEOUT         POSSIBLE  UNCERTAIN    the server gave up mid-request: outcome unknown
409                   INVALID_REQUEST      NONE      NO_RETRY     conflicting state; never blind-repeat
413                   INVALID_REQUEST      NONE      NO_RETRY     request too large
422                   INVALID_REQUEST      NONE      NO_RETRY     semantically invalid
429 rate limit        RATE_LIMITED         NONE      RETRY        honour Retry-After-Ms / Retry-After
429 billing codes     QUOTA_EXHAUSTED      NONE      NO_RETRY     quota / spend limit (never retried)
other 4xx             INVALID_REQUEST      NONE      NO_RETRY
500, 502, 503         SERVER_ERROR         NONE      RETRY        503 overloaded: honour Retry-After
504                   SERVER_ERROR         POSSIBLE  UNCERTAIN    upstream timed out; the work may have completed
other 5xx             SERVER_ERROR         NONE      RETRY
connect timeout       CONNECT_TIMEOUT      NONE      RETRY        never reached the provider
pool timeout          CONNECT_TIMEOUT      NONE      RETRY        never left the client
connect error/reset   CONNECT_TIMEOUT      NONE      RETRY        connection refused/reset before sending
read/write timeout    READ_TIMEOUT         POSSIBLE  UNCERTAIN    request was (partly) submitted
reset after send      READ_TIMEOUT         POSSIBLE  UNCERTAIN    connection reset / protocol error after send
====================  ===================  ========  ===========  ==========================================

Billing 429 codes and Retry-After semantics: guides/error-codes and guides/rate-limits as AI-read on 2026-12-21 by
the Final mission lane (recorded in ``config/openai_models.example.json`` ``reverification_fm2``); the home lane could
not re-read those two pages (fetch refused), so they are carried forward, not re-verified. OpenAI documents no
client idempotency header for these endpoints, so the gateway ledger is the only duplicate protection.
"""

from __future__ import annotations

import email.utils
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from brain_nexus.connectors.provider_types import RETRYABLE, ChargeStatus, ErrorKind, ProviderError

Disposition = Literal["RETRY", "NO_RETRY", "UNCERTAIN"]
TransportFailure = Literal["connect_timeout", "pool_timeout", "connect_error", "read_timeout", "write_timeout",
                           "connection_reset_after_send", "remote_protocol_error"]

MAX_RETRY_AFTER_S = 3600.0
BILLING_429_CODES = frozenset({"insufficient_quota", "credit_balance_exhausted", "project_spend_limit_exceeded",
                               "organization_spend_limit_exceeded", "api_key_spend_limit_exceeded",
                               "organization_usage_limit_exceeded"})
POLICY_CODES = frozenset({"bio_policy", "misalignment_policy_violation", "image_content_policy_violation"})
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def _safe(v: Any) -> str | None:
    s = None if v is None else str(v)
    return s if s is not None and _SAFE_TOKEN.match(s) else None


def _hget(headers: Any, name: str) -> Any:
    if headers is None:
        return None
    try:
        v = headers.get(name)
        if v is None and isinstance(headers, Mapping):
            v = next((val for k, val in headers.items() if str(k).lower() == name), None)
        return v
    except Exception:  # noqa: BLE001 - a header object that cannot be read is treated as absent
        return None


def parse_retry_after(headers: Any, *, now: float | None = None) -> float | None:
    """Seconds to wait from ``retry-after-ms`` (preferred) / ``retry-after`` (seconds or HTTP date), in [0, 3600]."""
    for name, divisor in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        raw = _hget(headers, name)
        if raw is None:
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isnan(v):
            continue
        return max(0.0, min(v / divisor, MAX_RETRY_AFTER_S)) if math.isfinite(v) else MAX_RETRY_AFTER_S
    raw = _hget(headers, "retry-after")
    if raw is None:
        return None
    try:
        tup = email.utils.parsedate_tz(str(raw))
        if tup is None:
            return None
        ref = time.time() if now is None else now
        return max(0.0, min(float(email.utils.mktime_tz(tup) - ref), MAX_RETRY_AFTER_S))
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass(frozen=True)
class ErrorDecision:
    kind: ErrorKind
    charge: ChargeStatus
    disposition: Disposition
    message: str
    retry_after_s: float | None = None
    http_status: int | None = None
    provider_code: str | None = None

    def to_error(self, provider_request_ref: str | None = None) -> ProviderError:
        return ProviderError(self.kind, self.message, charge=self.charge, retry_after_s=self.retry_after_s,
                             http_status=self.http_status, provider_request_ref=_safe(provider_request_ref),
                             provider_code=self.provider_code)


def disposition_of(err: ProviderError) -> Disposition:
    """The gateway's view of any ``ProviderError`` (consistent with ``ProviderError.retryable``)."""
    if err.kind is ErrorKind.READ_TIMEOUT or err.charge is not ChargeStatus.NONE:
        return "UNCERTAIN"
    return "RETRY" if err.kind in RETRYABLE else "NO_RETRY"


def classify_http_status(status: int, *, code: Any = None, etype: Any = None, headers: Any = None) -> ErrorDecision:
    """Decision for an HTTP error status returned by the provider (see the module table)."""
    if not isinstance(status, int) or isinstance(status, bool) or not 100 <= status <= 599:
        return ErrorDecision(ErrorKind.RESPONSE_INVALID, ChargeStatus.UNKNOWN, "UNCERTAIN", "invalid http status")
    c, t = _safe(code), _safe(etype)
    tag = f"http {status}" + (f" code={c}" if c else "")

    def d(kind: ErrorKind, msg: str, charge: ChargeStatus = ChargeStatus.NONE, retry_after: float | None = None):
        disp: Disposition = ("UNCERTAIN" if charge is not ChargeStatus.NONE or kind is ErrorKind.READ_TIMEOUT
                             else "RETRY" if kind in RETRYABLE else "NO_RETRY")
        return ErrorDecision(kind, charge, disp, f"{msg} ({tag})", retry_after, status, c or t)

    if status == 429:
        if c in BILLING_429_CODES or t in BILLING_429_CODES:
            return d(ErrorKind.QUOTA_EXHAUSTED, "quota exhausted")
        return d(ErrorKind.RATE_LIMITED, "rate limited", retry_after=parse_retry_after(headers))
    if status in (401, 403):
        return d(ErrorKind.AUTHENTICATION, "authentication/permission refused")
    if c in POLICY_CODES or (c and "content_policy" in c) or (t and "content_policy" in t):
        return d(ErrorKind.CONTENT_POLICY, "provider refused content")
    if status == 408:
        return d(ErrorKind.READ_TIMEOUT, "provider timed out the request", ChargeStatus.POSSIBLE)
    if status >= 500:
        if status == 504:
            return d(ErrorKind.SERVER_ERROR, "provider gateway timeout", ChargeStatus.POSSIBLE)
        return d(ErrorKind.SERVER_ERROR, "provider server error", retry_after=parse_retry_after(headers))
    if status == 409:
        return d(ErrorKind.INVALID_REQUEST, "request conflicts with provider state")
    if 400 <= status < 500:
        return d(ErrorKind.INVALID_REQUEST, "request rejected")
    return ErrorDecision(ErrorKind.RESPONSE_INVALID, ChargeStatus.UNKNOWN, "UNCERTAIN",
                         f"unexpected non-error status ({tag})", None, status)


_TRANSPORT: dict[str, tuple[ErrorKind, ChargeStatus, str]] = {
    "connect_timeout": (ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE, "connect timeout before the request was sent"),
    "pool_timeout": (ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE, "connection pool timeout before send"),
    "connect_error": (ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE, "connection failed before the request was sent"),
    "read_timeout": (ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, "timeout after the request was sent"),
    "write_timeout": (ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, "timeout while sending the request"),
    "connection_reset_after_send": (ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE,
                                    "connection reset after the request was sent"),
    "remote_protocol_error": (ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE,
                              "connection lost after the request was sent"),
}


def classify_transport(failure: str) -> ErrorDecision:
    kind, charge, msg = _TRANSPORT.get(failure, (ErrorKind.RESPONSE_INVALID, ChargeStatus.UNKNOWN,
                                                 "unclassified transport failure"))
    disp: Disposition = "UNCERTAIN" if charge is not ChargeStatus.NONE else "RETRY"
    return ErrorDecision(kind, charge, disp, msg)


__all__ = ["BILLING_429_CODES", "Disposition", "ErrorDecision", "MAX_RETRY_AFTER_S", "POLICY_CODES",
           "classify_http_status", "classify_transport", "disposition_of", "parse_retry_after"]
