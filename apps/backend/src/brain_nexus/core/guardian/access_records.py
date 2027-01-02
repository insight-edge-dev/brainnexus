"""Access keys whose recorded end or renewal date comes near, and possible leaks nobody decided on (Mission 45, T27; sandbox, pre-T00).

Read from the decided records of the security run (W23) of one client: only what a second person approved counts as the present
key. Names a connection and a date, never the place of a key and never a key. Nothing is changed at a provider.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import ends_soon

SOURCE = "access_record"
PAGE = "/security"


def _records(conn: Any, tenant: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Every record of the client, by brand and connection. All of them: a forgotten old one is what this looks for."""
    from brain_nexus.agents.central_brain.security_pipeline import history_from_rows

    rows = [dict(r) for r in conn.execute(text(
        "SELECT e.execution_id, e.brand_id, e.result, e.approval_id, e.created_at, a.decision FROM brain_executions e LEFT JOIN approvals a"
        " ON a.approval_id = e.approval_id AND a.tenant_id = e.tenant_id WHERE e.tenant_id=:t AND e.spec_workflow_id='W23' AND"
        " e.approval_id IS NOT NULL ORDER BY e.created_at"), {"t": tenant}).mappings()]
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        for h in history_from_rows([r], {str(r["approval_id"]): r["decision"] or "PENDING"}):
            out.setdefault((r["brand_id"], h["connector_id"]), []).append(h)
    return out


def _date(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _findings(brand: str, name: str, history: list[dict[str, Any]], now: datetime) -> list[AL.Finding]:
    from brain_nexus.agents.central_brain.skills_security import EXPIRY_WARNING_DAYS, ROTATION_MAX_DAYS, credential_state

    def say(kind: str, severity: str, title: str, detail: str, step: str, level: str | None = None) -> AL.Finding:
        return AL.Finding(SOURCE, f"access.{kind}", f"access:{kind}:{brand}:{name}", severity, title, detail, step, PAGE,
                          "connection", name, brand, level)

    out, cur = [], credential_state(history)["current"]
    if any(h["event"] == "suspected_leak" and h["decision"] == "PENDING" for h in history):
        out.append(say("leak", "critical", f"{name}: a possible leak waits for a decision",
                       "The key stays in use until a second person decides.", "Open Approvals and decide on the plan."))
    if cur is None:
        return out
    end, issued = _date(cur.get("expires_at")), _date(cur.get("issued_at"))
    if end and end <= now:
        out.append(say("ended", "critical", f"{name}: the access key ended", f"It ended on {end:%d %b %Y}.",
                       "Renew it at the provider and record the renewal."))
    elif end and end - now <= timedelta(days=EXPIRY_WARNING_DAYS):
        out.append(say("ends", "warning", f"{name}: the access key ends soon", f"It ends on {end:%d %b %Y}.",
                       "Renew it at the provider and record the renewal.", ends_soon.step(end, now, issued)))
    if issued and now > issued + timedelta(days=ROTATION_MAX_DAYS):
        out.append(say("old", "warning", f"{name}: the access key is due for renewal", f"It is in use since {issued:%d %b %Y}.",
                       "Renew it at the provider and record the renewal."))
    return out


def check(db: Any, tenant: str, now: datetime | None = None) -> int:
    at = now or datetime.now(timezone.utc)
    with db.scoped(tenant) as conn:
        found = [f for (brand, name), h in _records(conn, tenant).items() for f in _findings(brand, name, h, at)]
        AL.settle(conn, tenant, SOURCE, found, how="the record says it is renewed or decided")
    return len(found)


__all__ = ["SOURCE", "check"]
