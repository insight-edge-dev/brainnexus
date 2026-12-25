"""The provider requests of a production run (Mission 44, beyond RC4; sandbox, pre-T00). Read-only, operators only.

One row per order: what it was for, which provider, engine and model, why that engine was chosen and what was passed over
(``provider_request_links``), whether it succeeded (the run's own record), and what was reserved and spent (the metered
``staging_usage_records``). A cost that nobody has confirmed is ``None`` ("not reported"), never zero.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.core.redaction import redact

_ITEM = {"READY": "completed", "FAILED": "failed", "UNCERTAIN": "held", "NOT_SENT": "skipped", "RENDERING": "running"}
_USAGE = {"RESERVED": "running", "SETTLED": "completed", "RECONCILED": "completed", "CORRECTION": "completed",
          "UNCERTAIN": "held", "RELEASED": "failed"}
_WHY = {"UNCERTAIN": "The provider gave no clear answer. The amount stays reserved until a person has checked it.",
        "RELEASED": "The request did not succeed and nothing was charged."}


def _items(result: Any) -> dict[str, dict[str, Any]]:
    """The run's own record of what it ordered, by need."""
    for s in (result or {}).get("stages") or []:
        real = ((s.get("evidence") or {}).get("design") or {}).get("real_media") if isinstance(s.get("evidence"), dict) else None
        if isinstance(real, dict):
            return {str(i.get("need_id")): i for i in real.get("items") or [] if isinstance(i, dict)}
    return {}


def of_run(conn: Any, tenant: str, brand: str, run_id: str, result: Any = None) -> list[dict[str, Any]]:
    """Every order of this run, oldest first. ``conn`` is in the scope of the tenant and brand."""
    rows = [dict(r) for r in conn.execute(text(
        "SELECT request_key, provider_id, need_id, role, (array_agg(route ORDER BY seq))[1] AS route,"
        " min(created_at) AS ordered_at, max(asset_sha256) AS asset_sha256 FROM provider_request_links"
        " WHERE tenant_id = :t AND brand_id = :b AND execution_id = :e"
        " GROUP BY request_key, provider_id, need_id, role ORDER BY min(seq) LIMIT 200"),
        {"t": tenant, "b": brand, "e": run_id}).mappings()]
    if not rows:
        return []
    items, used = _items(result), {}
    for u in conn.execute(text(
            "SELECT request_key, kind, model_id, estimate_microcredits, input_units, output_units, cost_microcredits,"
            " cost_status, synthetic, created_at FROM staging_usage_records WHERE tenant_id = :t AND request_key = ANY(:k)"
            " ORDER BY seq"), {"t": tenant, "k": [r["request_key"] for r in rows]}).mappings():
        used.setdefault(u["request_key"], []).append(u)
    return [_request(r, used.get(r["request_key"]) or [], items.get(r["need_id"]) or {}) for r in rows]


def _request(r: dict[str, Any], used: list[Any], item: dict[str, Any]) -> dict[str, Any]:
    last = used[-1] if used else None
    kind = last["kind"] if last else None
    if item.get("status") in _ITEM:
        state = _ITEM[item["status"]]
    else:
        state = _USAGE.get(kind or "", "completed" if r["asset_sha256"] else "queued")
    cost = next((u["cost_microcredits"] for u in reversed(used) if u["cost_microcredits"] is not None), None)
    route = r["route"] or {}
    return {"need_id": r["need_id"], "role": r["role"], "provider": r["provider_id"],
            "model": item.get("model_id") or next((u["model_id"] for u in reversed(used) if u["model_id"]), None),
            "engine": route.get("engine"), "state": state,
            "reasons": [_text(x) for x in route.get("reasons") or []][:8],
            "passed_over": [{"engine": _text(x.get("engine") or "", 60), "reason": _text(x.get("reason") or "", 200)}
                            for x in route.get("passed_over") or [] if isinstance(x, dict)][:8],
            "note": _text(item.get("reason") or "", 300) or _WHY.get(kind or ""),
            "reserved_microcredits": next((u["estimate_microcredits"] for u in used if u["kind"] == "RESERVED"), None),
            "cost_microcredits": 0 if kind == "RELEASED" else cost,
            "cost_status": "KNOWN" if kind == "RELEASED" else next(
                (u["cost_status"] for u in reversed(used) if u["cost_status"]), None),
            "units": next((u["output_units"] or u["input_units"] for u in reversed(used)
                           if u["output_units"] or u["input_units"]), None),
            "real": any(not u["synthetic"] for u in used), "asset_sha256": r["asset_sha256"],
            "started_at": _iso(r["ordered_at"]),
            "finished_at": _iso(last["created_at"]) if last is not None and kind != "RESERVED" else None}


def _text(v: Any, n: int = 300) -> str:
    return redact(str(v))[:n]


def _iso(v: Any) -> str | None:
    from brain_nexus.core.contracts import format_utc

    return format_utc(v) if v is not None else None


__all__ = ["of_run"]
