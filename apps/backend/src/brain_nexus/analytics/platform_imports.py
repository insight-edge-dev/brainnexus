"""Native analytics / feedback sources over recorded imports (Final mission fm-5-connectors; sandbox, pre-T00).

Implements the ``analytics.native_b8e`` protocols on top of ``platform_imports`` (migration 0021). Every stored import
is synthetic (pinned in the DB until native data access is authorized), so these sources report coverage
``SYNTHETIC`` with ``synthetic: true`` and can never satisfy a gate; with no import they report ``NONE`` (never a
fabricated zero). The latest import per channel wins; metrics are aggregated over the brand's channels of one
platform only as separate rows (no cross-platform equivalence).
"""

from __future__ import annotations

from brain_nexus.analytics.native_b8e import (NO_ACCESS, NO_FEEDBACK, FeedbackItem, FeedbackSnapshot, NativeMetric,
                                              NativeSnapshot, Platform)


class RecordedImportAnalytics:
    name = "recorded_import"

    def __init__(self, store, tenant_id: str):
        self.store, self.tenant_id = store, tenant_id

    def _latest(self, brand_id: str, platform: str, kind: str) -> list[dict]:
        seen, out = set(), []
        for r in self.store.imports(self.tenant_id, brand_id, kind=kind, limit=500):  # newest first
            if r["platform"] == platform and r["channel_id"] not in seen:
                seen.add(r["channel_id"])
                out.append(r)
        return out

    def snapshot(self, tenant_id: str, brand_id: str, platform: Platform) -> NativeSnapshot:
        if tenant_id != self.tenant_id:
            raise ValueError("another tenant")
        rows = self._latest(brand_id, platform, "analytics")
        ms = tuple(NativeMetric.model_validate({**m, "segment": m.get("segment") or r["channel_id"]})
                   for r in rows for m in r["rows"])
        return NativeSnapshot(tenant_id=tenant_id, brand_id=brand_id, platform=platform,
                              coverage="SYNTHETIC" if ms else "NONE",
                              reason="recorded synthetic import (not evidence)" if ms else NO_ACCESS, metrics=ms,
                              synthetic=True if ms else False)

    def feedback(self, tenant_id: str, brand_id: str, platform: Platform) -> FeedbackSnapshot:
        if tenant_id != self.tenant_id:
            raise ValueError("another tenant")
        rows = self._latest(brand_id, platform, "feedback")
        its = tuple(FeedbackItem.model_validate(i) for r in rows for i in r["rows"])
        return FeedbackSnapshot(tenant_id=tenant_id, brand_id=brand_id, platform=platform,
                                coverage="SYNTHETIC" if its else "NONE",
                                reason="recorded synthetic import (not evidence)" if its else NO_FEEDBACK, items=its,
                                synthetic=True if its else False)


__all__ = ["RecordedImportAnalytics"]
