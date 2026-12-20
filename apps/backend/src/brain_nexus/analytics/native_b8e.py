"""Native analytics and audience-feedback source interfaces (sandbox, pre-T00, batch 8 lane E).

Typed interfaces only. No implementation here talks to a platform: live publishing is OFF and no platform analytics
or feedback API access is authorized, so the defaults report coverage ``NONE`` ("If unsupported or permission
absent, mark unavailable; never fabricate a zero", RC4 ``capabilities[].metric``). ``Synthetic*`` sources hold
fixture rows only; every value they return is ``synthetic: true`` and never satisfies a gate. A real source is a
later implementation of the same protocol behind an authorization, and ``RealPlatformAnalytics`` refuses until then.

Scope: a snapshot is always for one (tenant, brand, platform); a fixture from another tenant or brand is refused.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Platform = Literal["youtube", "whatsapp"]  # enabled planning platforms only (Instagram/Facebook/X/Telegram disabled)
Coverage = Literal["NONE", "SYNTHETIC", "AUTHORIZED"]
S = Annotated[str, Field(min_length=1, max_length=300)]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NativeMetric(_M):
    metric: S  # platform metric name as exposed (e.g. "impressions", "followers")
    value: float | None  # None = exposed field without a value (UNKNOWN, never zero)
    segment: S | None = None  # e.g. YouTube format "short" | "long" | "live" | "community"
    definition: S  # the platform's own definition / window
    synthetic: bool


class NativeSnapshot(_M):
    tenant_id: S
    brand_id: S
    platform: Platform
    coverage: Coverage
    reason: S
    metrics: tuple[NativeMetric, ...] = ()
    synthetic: bool


class NativeAnalyticsRefused(RuntimeError):
    pass


class NativeAnalyticsSource(Protocol):
    name: str

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> NativeSnapshot: ...


NO_ACCESS = ("no authorized native analytics connector: live publishing is OFF and platform analytics access is not "
             "authorized; every metric is unavailable")


class DisabledNativeAnalytics:
    """The default: coverage NONE, nothing fetched."""

    name = "disabled"

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> NativeSnapshot:
        return NativeSnapshot(tenant_id=tenant_id, brand_id=brand_id, platform=platform, coverage="NONE",
                              reason=NO_ACCESS, synthetic=False)


class RealPlatformAnalytics:
    """Placeholder for an authorized platform analytics connector: refuses until separately authorized."""

    name = "real"

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> NativeSnapshot:
        raise NativeAnalyticsRefused("real platform analytics are disabled (no authorization; no platform call made)")


class SyntheticNativeAnalytics:
    """Test fixtures only. Every metric must be marked synthetic; another tenant/brand is refused."""

    name = "synthetic"

    def __init__(self, tenant_id: str, brand_id: str, metrics: dict[str, tuple[NativeMetric, ...]]):
        if any(not m.synthetic for ms in metrics.values() for m in ms):
            raise ValueError("a synthetic analytics fixture holds synthetic metrics only")
        self.tenant_id, self.brand_id, self.metrics = tenant_id, brand_id, metrics

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> NativeSnapshot:
        if (tenant_id, brand_id) != (self.tenant_id, self.brand_id):
            raise NativeAnalyticsRefused("analytics fixture belongs to another tenant/brand")
        ms = self.metrics.get(platform, ())
        return NativeSnapshot(tenant_id=tenant_id, brand_id=brand_id, platform=platform,
                              coverage="SYNTHETIC" if ms else "NONE",
                              reason="synthetic fixture (not evidence)" if ms else NO_ACCESS, metrics=ms,
                              synthetic=True)


# ---- audience feedback -------------------------------------------------------------------------------------------
class FeedbackItem(_M):
    kind: Literal["question", "feedback", "poll_response", "community_note"]
    text: Annotated[str, Field(min_length=1, max_length=1000)]
    count: int = Field(ge=1)  # aggregate count; never an individual profile
    synthetic: bool


class FeedbackSnapshot(_M):
    tenant_id: S
    brand_id: S
    platform: Platform
    coverage: Coverage
    reason: S
    items: tuple[FeedbackItem, ...] = ()
    synthetic: bool


class FeedbackSource(Protocol):
    name: str

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> FeedbackSnapshot: ...


NO_FEEDBACK = ("no authorized feedback ingestion: nothing is published (live publishing OFF) and no platform comment "
               "or poll access is authorized; feedback is unavailable")


class DisabledFeedbackSource:
    name = "disabled"

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> FeedbackSnapshot:
        return FeedbackSnapshot(tenant_id=tenant_id, brand_id=brand_id, platform=platform, coverage="NONE",
                                reason=NO_FEEDBACK, synthetic=False)


class SyntheticFeedbackSource:
    name = "synthetic"

    def __init__(self, tenant_id: str, brand_id: str, items: dict[str, tuple[FeedbackItem, ...]]):
        if any(not i.synthetic for its in items.values() for i in its):
            raise ValueError("a synthetic feedback fixture holds synthetic items only")
        self.tenant_id, self.brand_id, self.items = tenant_id, brand_id, items

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> FeedbackSnapshot:
        if (tenant_id, brand_id) != (self.tenant_id, self.brand_id):
            raise NativeAnalyticsRefused("feedback fixture belongs to another tenant/brand")
        its = self.items.get(platform, ())
        return FeedbackSnapshot(tenant_id=tenant_id, brand_id=brand_id, platform=platform,
                                coverage="SYNTHETIC" if its else "NONE",
                                reason="synthetic fixture (not evidence)" if its else NO_FEEDBACK, items=its,
                                synthetic=True)


_PII = (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), re.compile(r"\+?\d[\d\s().-]{7,}\d"), re.compile(r"@\w{2,}"),
        re.compile(r"https?://\S+"))


def anonymize(text: str) -> tuple[str, int]:
    """Remove e-mail addresses, phone numbers, @handles and links; returns (text, removed count)."""
    n = 0
    for rx in _PII:
        text, k = rx.subn("[removed]", text)
        n += k
    return text, n


__all__ = ["NativeMetric", "NativeSnapshot", "NativeAnalyticsSource", "DisabledNativeAnalytics",
           "RealPlatformAnalytics", "SyntheticNativeAnalytics", "NativeAnalyticsRefused", "FeedbackItem",
           "FeedbackSnapshot", "FeedbackSource", "DisabledFeedbackSource", "SyntheticFeedbackSource", "anonymize"]
