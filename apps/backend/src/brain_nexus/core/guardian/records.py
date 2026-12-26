"""What the two evidence runs of the Guardian (W27, W28) look at, read from the stored records of one client and brand
(Mission 45; sandbox, pre-T00). Nobody types these facts: errors of the AI services from the orders, incidents, renewals,
the last check of every approved link, the connected accounts, waiting work and automations that did not start.

A run says it as it is. What no record knows (the receipt of a restore made by hand, a second way for a service) stays out, so
the run treats it as not known; balances belong to the platform and are never shown to a client's run. Reads only.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

from brain_nexus.core.contracts import format_utc
from brain_nexus.core.guardian import connections, inventory
from brain_nexus.core.guardian.capacity import Capacity
from brain_nexus.core.guardian.destinations import last_checks

DAYS = 7
_ASSET = {"domain": "domain", "certificate": "certificate", "provider_subscription": "subscription", "credential": "api_access",
          "sign_in_grant": "account"}
_LINK = {"CERTIFICATE_INVALID": "invalid_certificate", "DNS_FAILED": "dns_failure"}


def _ts(v: datetime | str) -> str:
    return format_utc((datetime.fromisoformat(v) if isinstance(v, str) else v).astimezone(timezone.utc))


def _errors(conn: Any, tenant: str, brand: str, now: datetime) -> list[dict[str, Any]]:
    """Orders that failed since the last order of the same service that worked. Stand-ins never count."""
    return [{"event_id": str(r["request_id"]), "provider_id": r["provider_id"], "lane_id": r["provider_id"], "kind": r["error_kind"],
             "charge": r["charge_status"], "http_status": r["http_status"],
             "retry_after_s": None if r["retry_after_s"] is None else min(float(r["retry_after_s"]), 86400.0),
             "idempotency_key": str(r["request_id"]), "observed_at": _ts(r["updated_at"])}
            for r in conn.execute(text(
                "SELECT * FROM provider_requests e WHERE e.tenant_id=:t AND (e.brand_id IS NULL OR e.brand_id=:b) AND NOT e.synthetic AND e.error_kind IS NOT"
                " NULL AND e.state <> 'SUCCEEDED' AND e.updated_at > :s AND NOT EXISTS (SELECT 1 FROM provider_requests w WHERE"
                " w.tenant_id=:t AND w.provider_id = e.provider_id AND NOT w.synthetic AND w.state='SUCCEEDED' AND w.updated_at >"
                " e.updated_at) ORDER BY e.updated_at DESC LIMIT 100"),
                {"t": tenant, "b": brand, "s": now - timedelta(days=DAYS)}).mappings()]


def _incidents(conn: Any, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Open ones; contained when the work it touches is stopped, or the repair is recorded and waits for the second person."""
    return [{"incident_id": str(r["incident_id"]), "kind": "other", "severity": "P0" if r["severity"] == "critical" else "P2",
             "contained": r["pause_ref"] is not None or r["state"] == "repaired"}
            for r in conn.execute(text(
                "SELECT incident_id, severity, state, pause_ref FROM guardian_incidents WHERE tenant_id=:t AND (brand_id IS NULL OR"
                " brand_id=:b) AND state <> 'closed' ORDER BY opened_at DESC LIMIT 20"), {"t": tenant, "b": brand}).mappings()]


def _assets(conn: Any, tenant: str, brand: str, day: date) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute(text("SELECT * FROM guardian_assets WHERE tenant_id=:t AND (brand_id IS NULL OR brand_id=:b) AND retired_at"
                               " IS NULL ORDER BY ends_on NULLS LAST, name LIMIT 100"), {"t": tenant, "b": brand}).mappings():
        a = dict(r)
        st, _ = inventory.status_of(a, day)
        end = a["ends_on"]
        out.append({"asset_id": str(a["asset_id"]), "kind": _ASSET.get(a["kind"], "other"), "owner_role": a["owner_name"][:60],
                    "expires_at": None if end is None else format_utc(datetime.combine(end, time(23, 59, 59), timezone.utc)),
                    "status_observed": "expired" if st == "ran_out" else "unknown" if st == "unknown" else "active"})
    return out


def _links(conn: Any, tenant: str, brand: str) -> list[dict[str, Any]]:
    out = []
    for c in list(last_checks(conn, tenant, brand).values())[:100]:
        ident = f"{(urlsplit(c['url']).hostname or 'link')[:60]}-{hashlib.sha256(c['url'].encode()).hexdigest()[:10]}"
        result = ("ok" if c["result"] == "healthy" else "unknown" if c["result"] == "not_checked" else
                  _LINK.get(c["code"], "unreachable"))
        out.append({"endpoint_id": ident, "check": "http", "result": result, "observed_at": _ts(c["checked_at"]),
                    "certificate_expires_at": _ts(c["certificate_ends_at"]) if c["certificate_ends_at"] else None,
                    "cta_destination": True, "method": "synthetic" if c["stand_in"] else "measured"})
    return out


def _connected(conn: Any, tenant: str, brand: str) -> list[dict[str, Any]]:
    """A connection has no subscription, and only its name is given: the grant itself is never read here."""
    return [{"credential_id": x["account_id"], "lane_id": x["platform"], "secret_ref": f"vault:connection/{x['account_id']}",
             "status": {"ok": "active", "warning": "active", "critical": "expired"}.get(x["state"], "unknown"),
             "subscription_status": "not_needed", "synthetic": x["test_connection"]}
            for x in connections.read(conn, tenant) if x["brand_id"] == brand][:50]


def _work(conn: Any, tenant: str, brand: str, missed: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Waiting runs as a real number, and every automation that should have started as a missing value: never as a zero."""
    waiting, running, places = conn.execute(text(
        "SELECT count(*) FILTER (WHERE status='queued' AND brand_id=:b), count(*) FILTER (WHERE status='running'), (SELECT"
        " max_concurrent_runs FROM client_entitlements WHERE tenant_id=:t) FROM automation_runs WHERE tenant_id=:t AND status IN"
        " ('queued', 'running')"), {"t": tenant, "b": brand}).one()
    out = [{"metric_id": "waiting-runs", "lane_id": "automation", "value": float(waiting), "observed_at": format_utc(now),
            "max_age_minutes": 60, "queue_depth": running, "capacity_limit": max(1, int(places or 2))}]
    out += [{"metric_id": f"missed-{m['schedule_id']}", "lane_id": "automation", "value": None, "observed_at": _ts(m["last_due_at"]),
             "max_age_minutes": 60} for m in missed if m["brand_id"] == brand]
    return out[:100]


def read(db: Any, settings: Any, workflow: str, tenant: str, brand: str, now: datetime | None = None) -> dict[str, Any]:
    """The observations of one run, in the shape the run takes."""
    at = now or datetime.now(timezone.utc)
    missed = Capacity(db, settings).missed(tenant, at) if workflow == "W28" else []
    with db.scoped(tenant) as conn:
        if workflow == "W27":
            events = _errors(conn, tenant, brand, at)
            return {"provider_events": events, "security_incidents": _incidents(conn, tenant, brand),
                    "lanes": [{"lane_id": p, "provider_id": p} for p in sorted({e["provider_id"] for e in events})][:30]}
        return {"assets": _assets(conn, tenant, brand, at.date()), "endpoints": _links(conn, tenant, brand),
                "credentials": _connected(conn, tenant, brand), "capacity": _work(conn, tenant, brand, missed, at)}


__all__ = ["DAYS", "read"]
