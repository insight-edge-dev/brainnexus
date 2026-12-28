"""When a brand's automation should run: the local time zone and a proposal from the account's posting frequency (Mission 45).

PROPOSED, beyond RC4. ``social_accounts.posting_frequency.per_day`` is what a person said the account should post. It starts
nothing by itself: it fills the schedule form, and a person saves the schedule. The time zone of a schedule without one is
the account's, else the brand's, else the client's, else UTC. A plain "UTC" on an account is the column's default and says
nothing about where its readers are.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import ClientError, target_tenant
from brain_nexus.workflows.automation import schedule as S

FIRST, LAST = 9 * 60, 20 * 60  # the hours in which a day's posts are spread; a person changes them in the form


def local_timezone(conn: Any, tenant: str, brand: str, account_id: str | None) -> tuple[str, str]:
    """(IANA name, whose setting it is)."""
    from brain_nexus.agents.central_brain.brand_voice import settings_of

    if account_id:
        tz = conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND account_id=:a"),
                          {"t": tenant, "b": brand, "a": account_id}).scalar()
        if tz and tz != "UTC":
            return tz, "account"
    own, client = settings_of(conn, tenant, brand)
    if own.get("timezone"):
        return own["timezone"], "brand"
    if client.get("default_timezone"):
        return client["default_timezone"], "client"
    return "UTC", "default"


def times(per_day: int) -> list[str]:
    if per_day == 1:
        return ["10:00"]
    step = (LAST - FIRST) / (per_day - 1)
    mins = [int(round((FIRST + i * step) / 5) * 5) for i in range(per_day)]
    return [f"{m // 60:02d}:{m % 60:02d}" for m in mins]


def spec_for(per_day: int | None) -> tuple[str, dict[str, Any] | None, str]:
    """(kind, spec, why). No spec for an account that should not post."""
    if per_day is None:
        return "daily", {"times": times(1)}, "This account has no posting frequency; once a day is proposed."
    if per_day <= 0:
        return "daily", None, "The posting frequency of this account is 0 posts per day: no schedule is proposed."
    if per_day <= S.MAX_TIMES:
        return "daily", {"times": times(per_day)}, f"The posting frequency of this account is {per_day} per day."
    every = min((m for m in S.INTERVALS if m * per_day >= 24 * 60), default=max(S.INTERVALS))
    return "interval", {"every_minutes": every, "anchor": "00:00"}, \
        f"The posting frequency of this account is {per_day} per day: every {every} minutes comes nearest without going over it."


def propose(store: Any, p: Any, tenant_id: str | None, brand_id: str, account_id: str | None) -> dict[str, Any]:
    tid = target_tenant(p, tenant_id)
    store._author(p, tid, brand_id)
    store._account_scope(p, [account_id])
    with store.db.scoped(tid) as conn:
        if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": tid, "b": brand_id}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        freq = None
        if account_id:
            r = conn.execute(text("SELECT posting_frequency FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND account_id=:a"),
                             {"t": tid, "b": brand_id, "a": account_id}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "account not found in this brand")
            freq = (r[0] or {}).get("per_day")
        tz, whose = local_timezone(conn, tid, brand_id, account_id)
    kind, spec, why = spec_for(int(freq) if freq is not None else None)
    return {"brand_id": brand_id, "account_id": account_id, "per_day": freq, "kind": kind, "spec": spec, "timezone": tz,
            "timezone_from": whose, "reason": why}


__all__ = ["local_timezone", "propose", "spec_for", "times"]
