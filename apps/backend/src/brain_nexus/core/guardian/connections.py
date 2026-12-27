"""Connections of accounts that stopped working or whose renewal failed (Mission 45, T27; sandbox, pre-T00).

Read from the records of the publishing connections. The publishing engine already holds the posts of such an account and of
no other (``check_account`` before every request); this says so to a person. Nothing here reads or shows a token.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.guardian import alerts as AL

SOURCE = "connection"


def read(conn: Connection, tenant: str) -> list[dict[str, Any]]:
    """Every connected account of one client, with a plain state. Under the client's own claim."""
    out = []
    for r in conn.execute(text(
            "SELECT c.account_id, c.brand_id, c.status, c.last_health_code, c.last_refresh_at, c.connected_at, c.synthetic,"
            " s.display_name, s.status AS account_status FROM youtube_connections c JOIN social_accounts s ON s.account_id ="
            " c.account_id AND s.tenant_id = c.tenant_id WHERE c.tenant_id=:t AND c.status <> 'revoked' ORDER BY s.display_name"),
            {"t": tenant}).mappings():
        code = r["last_health_code"] or ""
        lost = r["status"] == "needs_reauth"
        failed = not lost and code.startswith("REFRESH_") and code != "REFRESH_OK"
        out.append({"platform": "youtube", "account_id": r["account_id"], "brand_id": r["brand_id"], "name": r["display_name"],
                    "state": "critical" if lost else "warning" if failed else "ok", "posts_wait": lost,
                    "text": "The permission ended. A person must connect the account again." if lost else
                    "The last renewal of the permission failed. It is tried again." if failed else "Connected.",
                    "code": code or None, "renewed_at": r["last_refresh_at"].isoformat() if r["last_refresh_at"] else None,
                    "since": r["connected_at"].isoformat(), "test_connection": bool(r["synthetic"]),
                    # Google does not say how long a permission lasts: said as it is, not guessed
                    "ends_at": None})
    for r in conn.execute(text(
            "SELECT g.account_id, g.brand_id, g.connection_state, g.enforcement_code, g.enforcement_until, g.updated_at, g.synthetic,"
            " s.display_name FROM whatsapp_gateway_accounts g JOIN social_accounts s ON s.account_id = g.account_id AND"
            " s.tenant_id = g.tenant_id WHERE g.tenant_id=:t AND g.mode = 'experimental' ORDER BY s.display_name"),
            {"t": tenant}).mappings():
        st, limited = r["connection_state"], r["enforcement_code"] is not None and (
            r["enforcement_until"] is None or r["enforcement_until"] > datetime.now(timezone.utc))
        lost = st in ("disconnected", "revoked")
        out.append({"platform": "whatsapp", "account_id": r["account_id"], "brand_id": r["brand_id"], "name": r["display_name"],
                    "state": "critical" if limited or lost else "ok" if st == "connected" else "unknown",
                    "posts_wait": limited or st != "connected",
                    "text": "WhatsApp limited this account. Posts are given to a person." if limited else
                    "The connection is lost. Posts are given to a person until it is connected again." if lost else
                    "Connected." if st == "connected" else "Not connected yet.",
                    "code": r["enforcement_code"], "renewed_at": None, "since": r["updated_at"].isoformat(),
                    "test_connection": bool(r["synthetic"]), "ends_at": None})
    return out


def check(db: Any, tenant: str) -> int:
    with db.scoped(tenant) as conn:
        found = [AL.Finding(SOURCE, f"connection.{x['platform']}", f"connection:{x['account_id']}", x["state"],
                            f"{x['name']} on {x['platform'].capitalize()}: the connection needs a person"
                            if x["state"] == "critical" else f"{x['name']}: the last renewal of the connection failed",
                            x["text"] + " Other accounts go on.", "Connect the account again on the page of accounts."
                            if x["state"] == "critical" else "Nothing yet. Connect the account again if this does not end by itself.",
                            "/platform/guardian/connections", "account", x["account_id"], x["brand_id"])
                 for x in read(conn, tenant) if x["state"] in ("warning", "critical")]
        AL.settle(conn, tenant, SOURCE, found, how="the account is connected again")
    return len(found)


__all__ = ["check", "read"]
