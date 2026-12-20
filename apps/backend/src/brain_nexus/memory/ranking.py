"""Context ranking for memory retrieval (batch 6 lane H). Deterministic, DB-free, shared by retrieval and evaluation.

score = 0.55*relevance + 0.15*recency + 0.20*approval + 0.10*trust, where
  relevance = 1 - cosine distance, clamped to [0, 1]; candidates with relevance <= MIN_RELEVANCE are dropped
  recency   = 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)
  approval  = APPROVED 1.0 · NOT_REQUIRED 0.6 · PENDING 0.3 (REJECTED is never a candidate)
  trust     = origin human 1.0 · system 0.8 · model 0.5
Excluded before ranking (never candidates): quarantined/untrusted, revoked, expired, rejected, other brand/property.
The weights are sandbox defaults (no owner-approved tuning exists); they are data here, not policy.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

WEIGHTS = {"relevance": 0.55, "recency": 0.15, "approval": 0.20, "trust": 0.10}
APPROVAL_WEIGHT = {"APPROVED": 1.0, "NOT_REQUIRED": 0.6, "PENDING": 0.3}
ORIGIN_TRUST = {"human": 1.0, "system": 0.8, "model": 0.5}
RECENCY_HALF_LIFE_DAYS = 30.0
MIN_RELEVANCE = 0.05


def verification(approval: str) -> str:
    """VERIFIED only after an approval (a human approval: model output can never self-approve)."""
    return "VERIFIED" if approval == "APPROVED" else "UNVERIFIED"


def rank(candidates: list[dict[str, Any]], now: datetime, k: int) -> list[dict[str, Any]]:
    """``candidates`` carry ``distance``, ``created_at``, ``approval``, ``origin``. Returns top ``k`` with
    ``score`` and a ``ranking`` breakdown; ties break on chunk id for determinism."""
    out = []
    for c in candidates:
        if c.get("approval") not in APPROVAL_WEIGHT:
            continue
        rel = max(0.0, min(1.0, 1.0 - float(c["distance"])))
        if rel <= MIN_RELEVANCE:
            continue
        age_days = max(0.0, (now - c["created_at"]).total_seconds() / 86400.0)
        parts = {"relevance": rel, "recency": 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS),
                 "approval": APPROVAL_WEIGHT[c["approval"]], "trust": ORIGIN_TRUST.get(c["origin"], 0.0)}
        score = sum(WEIGHTS[n] * v for n, v in parts.items())
        out.append({**c, "score": round(score, 6), "ranking": {n: round(v, 6) for n, v in parts.items()}})
    out.sort(key=lambda r: (-r["score"], str(r.get("chunk_id", ""))))
    return out[:k]
