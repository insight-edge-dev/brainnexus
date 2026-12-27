"""Requests the API refused because they went past what a person may reach (Mission 45, O46; migration 0085; sandbox, pre-T00).

The middleware of the sign-in puts an empty ``Asker`` beside each request, ``SandboxService.principal`` writes the person into it,
and after a refusal ``Refusals.record`` counts it: per person, client aimed at and quarter of an hour. The Guardian warns when one
person keeps reaching for somebody else's data. A refusal is never changed by this: when the count cannot be written, the answer
stays the refusal and the log says so.

Not seen here: an address with the id of a record that is not visible to the person answers "not found", not "refused".
"""

from __future__ import annotations

import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientStore, is_platform_admin, operator_tenant, row
from brain_nexus.core.guardian import alerts as AL

LOG = logging.getLogger("brain_nexus.access")
SOURCE = "refused_request"
PAGE = "/platform/guardian/connections"
# the request aimed at a client, brand, property or account outside the person's own
OUTSIDE = frozenset({"SCOPE_DENIED", "ACCOUNT_SCOPE_DENIED", "RLS_DENIED", "PLATFORM_SCOPE_REQUIRED", "TEAM_SCOPE_MISMATCH"})
# a right the person does not have
POWER = frozenset({"FORBIDDEN", "PLATFORM_ADMIN_REQUIRED", "PLATFORM_ONLY", "CLIENT_ADMIN_REQUIRED", "ADMIN_SCOPE_REQUIRED",
                   "ROLE_REQUIRED", "PROPERTY_ACCESS_ONLY", "CLIENT_READ_ONLY", "SELF_ESCALATION", "PROPERTY_ROLE_NOT_ALLOWED"})
WARN, ACT = 5, 25  # refusals for one person in one quarter of an hour (PROPOSED)
LOOK_BACK = timedelta(hours=24)
_IDENT = re.compile(r"[a-z0-9][a-z0-9_-]{1,62}")
_CLIENT = re.compile(r"/clients/([^/]+)")


@dataclass
class Asker:
    person: Principal | None = None


ASKER: ContextVar[Asker | None] = ContextVar("bn_access_asker", default=None)


def note_person(p: Principal) -> None:
    if (a := ASKER.get()) is not None:
        a.person = p


def named_client(path: str, query: Any) -> str | None:
    m = _CLIENT.search(path)
    name = m.group(1) if m else query.get("tenant_id")
    return name if name and _IDENT.fullmatch(name) else None


def sort_of(p: Principal, code: str, named: str | None) -> str | None:
    """None: an ordinary refusal of the work itself (a switch is off, a second person is needed), not of the person."""
    if code not in OUTSIDE and code not in POWER:
        return None
    if named is not None and named != p.scope.tenant_id and not is_platform_admin(p):
        return "outside"
    return "outside" if code in OUTSIDE else "power"


class Refusals:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def record(self, p: Principal, code: str, route: str, named: str | None, now: datetime | None = None) -> bool:
        sort = sort_of(p, code, named)
        if sort is None:
            return False
        at = now or datetime.now(timezone.utc)
        quarter = datetime.fromtimestamp(int(at.timestamp()) // 900 * 900, tz=timezone.utc)
        try:
            aimed = named or (p.scope.tenant_id if sort == "outside" else "")
            if named is not None and named != p.scope.tenant_id:
                with self.db.scoped(named) as conn:  # invented names never make a row of their own
                    if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": named}).first() is None:
                        aimed = ""
            op = operator_tenant()
            with self.db.scoped(op) as conn:
                self.store.ensure_operator_in(conn)
                conn.execute(text(
                    "INSERT INTO access_refusals AS r (tenant_id, person_tenant, actor_id, aimed_client, sort, quarter, last_code, last_route,"
                    " first_at, last_at) VALUES (:t, :pt, :a, :c, :s, :q, :code, :route, :at, :at) ON CONFLICT (tenant_id, person_tenant,"
                    " actor_id, aimed_client, sort, quarter) DO UPDATE SET refused = r.refused + 1, last_code = excluded.last_code,"
                    " last_route = excluded.last_route, last_at = greatest(r.last_at, excluded.last_at)"),
                    {"t": op, "pt": p.scope.tenant_id, "a": p.actor_id[:200], "c": aimed, "s": sort, "q": quarter, "code": code[:80],
                     "route": route[:300], "at": at})
            return True
        except Exception as e:  # noqa: BLE001 - the refusal stands; only the count is missing, and the log says so
            LOG.error("a refused request could not be recorded", extra={"event": "access_refusal_not_recorded", "error": type(e).__name__})
            return False

    def list(self, hours: int = 24, now: datetime | None = None) -> list[dict[str, Any]]:
        at = now or datetime.now(timezone.utc)
        with self.db.scoped(operator_tenant()) as conn:
            return [row(r) for r in conn.execute(text(
                "SELECT person_tenant, actor_id, aimed_client, sort, sum(refused)::integer AS refused, max(refused) AS most_in_a_quarter,"
                " min(first_at) AS first_at, max(last_at) AS last_at, (array_agg(last_code ORDER BY last_at DESC))[1] AS code,"
                " (array_agg(last_route ORDER BY last_at DESC))[1] AS route FROM access_refusals WHERE tenant_id=:t AND last_at > :s"
                " GROUP BY person_tenant, actor_id, aimed_client, sort ORDER BY max(last_at) DESC LIMIT 200"),
                {"t": operator_tenant(), "s": at - timedelta(hours=hours)}).mappings()]

    def check(self, now: datetime | None = None) -> int:
        """One alert per person whose requests for somebody else's data were refused again and again in one quarter of an hour."""
        at, op = now or datetime.now(timezone.utc), operator_tenant()
        with self.db.scoped(op) as conn:
            found = []
            for r in conn.execute(text(
                    "SELECT person_tenant, actor_id, max(n) AS most, sum(n)::integer AS total, max(last_at) AS last_at,"
                    " max(clients) AS clients FROM (SELECT person_tenant, actor_id, quarter, sum(refused) AS n, max(last_at) AS last_at,"
                    " string_agg(DISTINCT nullif(aimed_client, ''), ', ') AS clients FROM access_refusals WHERE tenant_id=:t AND sort='outside'"
                    " AND last_at > :s GROUP BY person_tenant, actor_id, quarter) q GROUP BY person_tenant, actor_id HAVING max(n) >= :w"
                    " ORDER BY 1, 2"), {"t": op, "s": at - LOOK_BACK, "w": WARN}).mappings():
                found.append(AL.Finding(
                    SOURCE, "refused.repeated", f"refused:{r['person_tenant']}:{r['actor_id']}", "critical" if r["most"] >= ACT else "warning",
                    f"{r['actor_id']} asked again and again for data of others",
                    f"{r['total']} requests were refused in the last 24 hours, up to {r['most']} in 15 minutes. Person of:"
                    f" {r['person_tenant']}. Aimed at: {(r['clients'] or 'no known client')[:300]}. Nothing was shown.",
                    "Ask the person. If it was not them, end their sessions and withdraw their access.", PAGE, "person", r["actor_id"]))
            AL.settle(conn, op, SOURCE, found, how="no repeated refusals in the last 24 hours")
        return len(found)


__all__ = ["ACT", "ASKER", "Asker", "OUTSIDE", "POWER", "Refusals", "SOURCE", "WARN", "named_client", "note_person", "sort_of"]
