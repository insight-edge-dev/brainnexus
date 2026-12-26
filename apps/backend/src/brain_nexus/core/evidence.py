"""Gate evidence validation (PROTOTYPE): fail closed on synthetic evidence.

Leaf policy quoted in ADR-0017 §3.5: ``syntheticEvidence: REFERENCE_ONLY_NEVER_AUTHORIZES_PRODUCTION``.
Reference synthetic markers (docs/spec_analysis/batch_E2_tests_fixtures_logs.md F1/F2) are all
normalised to "synthetic" and rejected: ``MOCK-`` ref prefix, ``VERIFIED_SYNTHETIC_ONLY``,
``SYNTHETIC_SANDBOX_ONLY``, ``"SYNTHETIC TEST ONLY"``, ``synthetic: true`` and any value containing
``synthetic`` (e.g. ``synthetic-receipt``, which a reference test wrongly accepts).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

from brain_nexus.core.contracts import EvidenceReceipt


def _as_dict(r: Any) -> dict:
    if isinstance(r, BaseModel):
        return r.model_dump(mode="json")
    if isinstance(r, Mapping):
        return dict(r)
    raise TypeError("evidence must be a mapping or a contract model")


def _strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, Mapping):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def is_synthetic(receipt: EvidenceReceipt | Mapping[str, Any]) -> bool:
    d = _as_dict(receipt)
    if d.get("synthetic") is not False:  # missing or truthy -> synthetic (fail closed)
        return True
    if d.get("source") != "PRIVATE_ACTUAL":
        return True
    for s in _strings(d):
        if s.upper().startswith("MOCK-") or "SYNTHETIC" in s.upper():
            return True
    return False


def expired(receipt: EvidenceReceipt | Mapping[str, Any] | None, now: datetime | None = None) -> bool:
    """A kept receipt counts until the end it names, also when nothing else about it is known. An end that nobody can read has
    passed."""
    end = _as_dict(receipt).get("expires_at") if receipt else None
    if end is None:
        return False
    try:
        at = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
        return at <= (now or datetime.now(timezone.utc))
    except (ValueError, TypeError):
        return True


def validate_gate_evidence(receipts: Iterable[EvidenceReceipt | Mapping[str, Any]]) -> tuple[bool, str]:
    items = list(receipts)
    if not items:
        return False, "EVIDENCE_REQUIRED"
    if any(is_synthetic(r) for r in items):
        return False, "SYNTHETIC_EVIDENCE"
    if any(expired(r) for r in items):
        return False, "EVIDENCE_EXPIRED"
    return True, "ok"
