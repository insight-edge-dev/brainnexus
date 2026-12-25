"""Rights and provenance for media assets (Batch 6 lane D, sandbox, pre-T00).

Every asset carries a ``Provenance`` record: where it came from and its licence status. Rights are never inferred or
fabricated: a status other than ``CLEARED`` with evidence blocks publication. ``UNKNOWN`` (the default) is
``BLOCKED``; ``SYNTHETIC`` sandbox assets are never publishable either (synthetic cannot satisfy a gate).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SourceKind = Literal["manual_upload", "provider_generated", "sandbox_rendered", "brand_template", "third_party",
                     "synthetic"]
LicenseStatus = Literal["CLEARED", "PENDING", "UNKNOWN", "EXPIRED", "RESTRICTED", "SYNTHETIC"]
# in ``derived_from`` of a finished file that shows a required sentence in a wording nobody has approved yet
DRAFT_WORDING_MARK = "ref:draft-wording"
_EVIDENCE = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,200}$"


class Provenance(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source: SourceKind
    license_status: LicenseStatus = "UNKNOWN"
    license_evidence_ref: str | None = Field(default=None, pattern=_EVIDENCE)  # registry/document reference only
    licensor: str | None = Field(default=None, max_length=200)
    expires_at: str | None = None  # ISO-8601 UTC
    territories: tuple[str, ...] = ()
    uses: tuple[str, ...] = ()  # e.g. "youtube", "instagram"
    provider_id: str | None = None
    request_id: str | None = None
    derived_from: tuple[str, ...] = ()  # content hashes of parent assets
    recorded_by: str | None = None
    synthetic: bool = False


class RightsDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    asset_sha256: str
    publishable: bool
    status: Literal["CLEARED", "BLOCKED"]
    reasons: tuple[str, ...]


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def rights_decision(sha256: str, prov: Provenance | None, *, use: str, as_of: str) -> RightsDecision:
    """Deterministic publish gate for one asset and one use. Anything not provably cleared is BLOCKED."""
    reasons: list[str] = []
    if prov is None:
        reasons.append("no provenance record (licence UNKNOWN)")
    else:
        if prov.synthetic or prov.source == "synthetic" or prov.license_status == "SYNTHETIC":
            reasons.append("synthetic sandbox asset: never publishable")
        if prov.license_status != "CLEARED":
            reasons.append(f"licence status {prov.license_status}")
        elif not prov.license_evidence_ref:
            reasons.append("CLEARED without licence evidence reference")
        if prov.license_status == "CLEARED" and prov.uses and use not in prov.uses:
            reasons.append(f"licence does not cover use {use!r}")
        if prov.license_status == "CLEARED" and not prov.uses:
            reasons.append("licence uses not recorded")
        if prov.expires_at is not None:
            exp, now = _parse(prov.expires_at), _parse(as_of)
            if exp is None or now is None:
                reasons.append("licence expiry unreadable")
            elif exp <= now:
                reasons.append("licence expired")
        if prov.source == "provider_generated" and not (prov.provider_id and prov.request_id):
            reasons.append("provider-generated asset without provider and request id")
    return RightsDecision(asset_sha256=sha256, publishable=not reasons, status="BLOCKED" if reasons else "CLEARED",
                          reasons=tuple(reasons))


__all__ = ["DRAFT_WORDING_MARK", "LicenseStatus", "Provenance", "RightsDecision", "SourceKind", "rights_decision"]
