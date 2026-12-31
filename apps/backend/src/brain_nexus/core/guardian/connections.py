"""Connections of accounts that stopped working or whose renewal failed (Mission 45, T27; sandbox, pre-T00).

Read from the records of the publishing connections. The publishing engine already holds the posts of such an account and of
no other (``check_account`` before every request); this says so to a person. Nothing here reads or shows a token.

A limit of the platform (too many requests, the quota of the day) stops the posts of one account the same way: the engine waits and
asks every permission again before the next try. ``on_limit`` warns in the moment it happens; the check closes the alert when no post
waits for the limit any more.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.guardian import alerts as AL

SOURCE = "connection"
LIMITS = ("RATE_LIMITED", "RATE_LIMITED_LOCAL", "QUOTA_EXCEEDED", "QUOTA_EXHAUSTED")


def limited(conn: Connection, tenant: str) -> list[dict[str, Any]]:
    """Accounts whose posts a limit of the platform holds back. A post that was given up counts until the account published again."""
    return [dict(r) for r in conn.execute(text(
        "SELECT j.account_id, j.brand_id, j.platform, s.display_name, count(*) FILTER (WHERE j.state = 'FAILED_RETRYABLE') AS again,"
        " count(*) FILTER (WHERE j.state = 'HELD') AS held, count(*) FILTER (WHERE j.state = 'FAILED_TERMINAL') AS given_up,"
        " min(j.next_attempt_at) FILTER (WHERE j.state = 'FAILED_RETRYABLE') AS next_at FROM publication_jobs j JOIN social_accounts s ON"
        " s.account_id = j.account_id AND s.tenant_id = j.tenant_id WHERE j.tenant_id=:t AND j.last_code = ANY(:c) AND (j.state IN"
        " ('FAILED_RETRYABLE', 'HELD') OR (j.state = 'FAILED_TERMINAL' AND NOT EXISTS (SELECT 1 FROM publication_jobs o WHERE"
        " o.tenant_id = j.tenant_id AND o.account_id = j.account_id AND o.state = 'PUBLISHED' AND o.updated_at > j.updated_at)))"
        " GROUP BY 1, 2, 3, 4 ORDER BY 4"), {"t": tenant, "c": list(LIMITS)}).mappings()]


def _limit_finding(x: dict[str, Any]) -> AL.Finding:
    person = bool(x["held"] or x["given_up"])
    said = [f"{x['again']} post(s) wait and are sent again by themselves, the first after {x['next_at']:%Y-%m-%d %H:%M} UTC."
            if x["again"] and x["next_at"] else "", f"{x['held']} post(s) are held." if x["held"] else "",
            f"{x['given_up']} post(s) were given up after several tries." if x["given_up"] else "", "Other accounts go on."]
    return AL.Finding(SOURCE, "connection.limit", f"connection:limit:{x['account_id']}", "critical" if person else "warning",
                      f"{x['display_name']} on {x['platform'].capitalize()}: the platform's limit stops its posts", " ".join(s for s in said if s),
                      "Look at the posts and start them again when the limit has ended, or plan fewer." if person else
                      "Nothing yet. Plan fewer posts for this account if it happens again.", "/platform/guardian/connections", "account",
                      x["account_id"], x["brand_id"])


def on_limit(conn: Connection, tenant: str, account_id: str) -> None:
    """The engine met a limit in this transaction: a person hears of it now, not at the next check."""
    for x in limited(conn, tenant):
        if x["account_id"] == account_id:
            AL.raise_alert(conn, tenant, _limit_finding(x))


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
            "SELECT c.account_id, c.brand_id, c.platform, c.status, c.last_health_code, c.last_checked_at, c.connected_at, c.synthetic, LEAST(c.token_expires_at, c.data_access_expires_at) AS ends_at, s.display_name"
            " FROM channel_connections c JOIN social_accounts s ON s.account_id = c.account_id AND s.tenant_id = c.tenant_id WHERE c.tenant_id=:t AND c.status <> 'revoked'"
            " ORDER BY s.display_name"), {"t": tenant}).mappings():  # Telegram and Facebook (Mission 48, PROPOSED)
        lost = r["status"] == "needs_reauth"
        out.append({"platform": r["platform"], "account_id": r["account_id"], "brand_id": r["brand_id"], "name": r["display_name"],
                    "state": "critical" if lost else "ok", "posts_wait": lost,
                    "text": "The platform does not confirm the access or the right to post. A person must look at it and connect the account again." if lost else "Connected.",
                    "code": r["last_health_code"], "renewed_at": r["last_checked_at"].isoformat() if r["last_checked_at"] else None,
                    "since": r["connected_at"].isoformat(), "test_connection": bool(r["synthetic"]),
                    "ends_at": r["ends_at"].isoformat() if r["ends_at"] else None})  # Facebook names one; ``ends_soon`` warns before it
    for r in conn.execute(text(
            "SELECT g.account_id, g.brand_id, g.connection_state, g.enforcement_code, g.enforcement_until, g.updated_at, g.synthetic,"
            " s.display_name FROM whatsapp_gateway_accounts g JOIN social_accounts s ON s.account_id = g.account_id AND"
            " s.tenant_id = g.tenant_id WHERE g.tenant_id=:t AND g.mode = 'experimental' ORDER BY s.display_name"),
            {"t": tenant}).mappings():
        st, stopped = r["connection_state"], r["enforcement_code"] is not None and (
            r["enforcement_until"] is None or r["enforcement_until"] > datetime.now(timezone.utc))
        lost = st in ("disconnected", "revoked")
        out.append({"platform": "whatsapp", "account_id": r["account_id"], "brand_id": r["brand_id"], "name": r["display_name"],
                    "state": "critical" if stopped or lost else "ok" if st == "connected" else "unknown",
                    "posts_wait": stopped or st != "connected",
                    "text": "WhatsApp limited this account. Posts are given to a person." if stopped else
                    "The connection is lost. Posts are given to a person until it is connected again." if lost else
                    "Connected." if st == "connected" else "Not connected yet.",
                    "code": r["enforcement_code"], "renewed_at": None, "since": r["updated_at"].isoformat(),
                    "test_connection": bool(r["synthetic"]), "ends_at": None})
    held = {x["account_id"]: _limit_finding(x) for x in limited(conn, tenant)}
    for a in out:
        if a["state"] == "ok" and (f := held.get(a["account_id"])) is not None:
            a.update(state=f.severity, posts_wait=True, limit=True, text=f"The limit of the platform is reached. {f.detail}")
    return out


def check(db: Any, tenant: str) -> int:
    from brain_nexus.publishing.facebook.connections import end_choices

    with db.scoped(tenant) as conn:
        end_choices(conn, tenant, datetime.now(timezone.utc))  # the access of a person who signed in at Facebook and chose no Page
        found = [AL.Finding(SOURCE, f"connection.{x['platform']}", f"connection:{x['account_id']}", x["state"],
                            f"{x['name']} on {x['platform'].capitalize()}: the connection needs a person"
                            if x["state"] == "critical" else f"{x['name']}: the last renewal of the connection failed",
                            x["text"] + " Other accounts go on.", "Connect the account again on the page of accounts."
                            if x["state"] == "critical" else "Nothing yet. Connect the account again if this does not end by itself.",
                            "/platform/guardian/connections", "account", x["account_id"], x["brand_id"])
                 for x in read(conn, tenant) if x["state"] in ("warning", "critical") and not x.get("limit")]
        found += [_limit_finding(x) for x in limited(conn, tenant)]
        AL.settle(conn, tenant, SOURCE, found, how="the account works again")
    return len(found)


__all__ = ["LIMITS", "check", "limited", "on_limit", "read"]
