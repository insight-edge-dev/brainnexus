"""How much each brand of a client stores (Mission 45): counted from the file records, offered as a basis for sharing a cost.

The size is what is stored NOW, not what was stored during an earlier period, so the moment of measuring goes with it. Files
that were removed for good are not counted; a file still waiting for its removal is. Each brand is read in its own scope.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from brain_nexus.core.contracts import format_utc
from brain_nexus.media.library import _BASE, _STATE

MOST = 200  # brands one W29 run can share a cost between


def measure(db: Any, tenant: str) -> dict[str, Any]:
    """Files and bytes of every brand of the client that is not archived."""
    with db.scoped(tenant, None) as conn:
        brands = conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY brand_id"),
                              {"t": tenant}).all()
    out = []
    for b, name in brands:
        with db.scoped(tenant, b) as conn:
            n, size = conn.execute(text(f"SELECT count(*), coalesce(sum(x.byte_size), 0) {_BASE} WHERE {_STATE} <> 'PURGED'"),
                                   {"t": tenant, "b": b}).one()
        out.append({"brand_id": b, "brand_name": name, "files": int(n), "bytes": int(size)})
    total = sum(x["bytes"] for x in out)
    for x in out:
        x["share_percent"] = round(100 * x["bytes"] / total, 2) if total else None
    return {"measured_at": format_utc(datetime.now(UTC)), "total_bytes": total, "brands": out}


def weights(measured: dict[str, Any]) -> list[dict[str, str]]:
    """The measured sizes as W29 weights, in thousands of bytes. A brand that stores nothing carries nothing."""
    return [{"brand_id": x["brand_id"], "weight": f"{x['bytes'] // 1000}.{x['bytes'] % 1000:03d}"}
            for x in measured["brands"] if x["bytes"]]


__all__ = ["MOST", "measure", "weights"]
