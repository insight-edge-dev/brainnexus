"""Configurable media retention + expiry sweep (Batch 9 lane 4, sandbox, pre-T00). No migration needed:
``media_assets.retention_days`` / ``expires_at`` already exist (0016).

* Policy source: ``BN_MEDIA_RETENTION_FILE`` (JSON, outside Git)::

      {"default": {"synthetic_days": 30, "provider_generated_days": 90, "other_days": 90,
                   "auto_request_purge_synthetic": false},
       "tenants": {"<tenant_id>": {"synthetic_days": 14, ...}}}

  Missing file / tenant => the sandbox defaults below (``source: SANDBOX_DEFAULT``; production retention is
  PENDING_OWNER). Every value is bounded 1..3650 days; an invalid file is refused (defaults apply, error reported).
* ``sweep`` marks due ACTIVE assets EXPIRED (system actor, as the 0016 guard allows) and, only when the tenant policy
  says so, requests purge for **synthetic** expired assets. Non-synthetic assets are listed as needing a human purge
  request. Nothing is ever physically deleted here: a physical purge needs a separate human purge approval (owner
  operation, PENDING) - ``physical_delete`` is always ``NEVER_BY_CODE``.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

RETENTION_FILE_ENV = "BN_MEDIA_RETENTION_FILE"


class RetentionPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    synthetic_days: int = Field(default=30, ge=1, le=3650)
    provider_generated_days: int = Field(default=90, ge=1, le=3650)
    other_days: int = Field(default=90, ge=1, le=3650)
    auto_request_purge_synthetic: bool = False
    source: Literal["SANDBOX_DEFAULT", "CONFIG_FILE"] = "SANDBOX_DEFAULT"

    def days_for(self, *, synthetic: bool, source: str) -> int:
        if synthetic:
            return self.synthetic_days
        return self.provider_generated_days if source == "provider_generated" else self.other_days


def load_policy(tenant_id: str) -> tuple[RetentionPolicy, list[str]]:
    path = os.environ.get(RETENTION_FILE_ENV)
    if not path:
        return RetentionPolicy(), []
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("not an object")
        merged = {**(raw.get("default") or {}), **((raw.get("tenants") or {}).get(tenant_id) or {})}
        merged.pop("source", None)
        return RetentionPolicy(**merged, source="CONFIG_FILE"), []
    except (OSError, ValueError, ValidationError, TypeError) as e:
        return RetentionPolicy(), [f"{RETENTION_FILE_ENV} refused ({type(e).__name__}); sandbox defaults apply"]


def sweep(registry: Any, tenant_id: str, brand_id: str, *, now: datetime | None = None,
          actor_id: str = "system:media-retention") -> dict[str, Any]:
    """Expire due assets; optionally request purge of synthetic expired assets. Never deletes bytes."""
    now = now or datetime.now(timezone.utc)
    pol, errs = load_policy(tenant_id)
    expired = registry.expire_due(tenant_id, brand_id, actor_id=actor_id, now=now)
    purge_requested, needs_human = [], []
    for a in registry.list(tenant_id, brand_id, limit=500):
        if a["state"] != "EXPIRED":
            continue
        if a["synthetic"] and pol.auto_request_purge_synthetic:
            registry.transition(tenant_id, brand_id, a["sha256"], "request_purge", actor_id=actor_id,
                                actor_human=False, reason="retention policy: synthetic asset expired")
            purge_requested.append(a["sha256"])
        elif not a["synthetic"]:
            needs_human.append(a["sha256"])
    return {"expired": expired, "purge_requested": purge_requested, "purge_needs_human_request": needs_human,
            "policy": pol.model_dump(), "policy_errors": errs, "physical_delete": "NEVER_BY_CODE",
            "physical_purge": "OWNER_OPERATION_PENDING_HUMAN_APPROVAL", "synthetic": True}


__all__ = ["RETENTION_FILE_ENV", "RetentionPolicy", "load_policy", "sweep"]
