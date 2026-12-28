"""Requests the API refused because they went past what a person may reach (Mission 45, O46; migration 0085; sandbox, pre-T00).

The middleware of the sign-in puts an empty ``Asker`` beside each request, ``SandboxService.principal`` writes the person into it,
and after a refusal ``Refusals.record`` counts it: per person, client aimed at and quarter of an hour. The Guardian warns when one
person keeps reaching for somebody else's data. A refusal is never changed by this: when the count cannot be written, the answer
stays the refusal and the log says so.

"Not found" is the answer for the id of a record of another client, too. After such an answer ``not_found`` looks, away from the
request, whose the id is (``foreign_ids``) and counts it when it belongs to another client; an id that is nobody's counts nowhere.
A client that is named only in the content of a request is named here as if it stood in the address.

Not seen here: a record of another brand of the person's own client; a content larger than 64 KB.
"""

from __future__ import annotations

import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core import audit
from brain_nexus.core.authz import WHOLE_BRAND, Principal
from brain_nexus.core.clients import ClientStore, is_platform_admin, operator_tenant, row
from brain_nexus.core.contracts import EventStatus
from brain_nexus.core.foreign_ids import ForeignIds, client_in, ids_of
from brain_nexus.core.guardian import alerts as AL

LOG = logging.getLogger("brain_nexus.access")
SOURCE = "refused_request"
PAGE = "/platform/guardian/connections"
# the request aimed at a client, brand, property or account outside the person's own
OUTSIDE = frozenset({"SCOPE_DENIED", "ACCOUNT_SCOPE_DENIED", "RLS_DENIED", "PLATFORM_SCOPE_REQUIRED", "TEAM_SCOPE_MISMATCH"})
# a right the person does not have
POWER = frozenset({"FORBIDDEN", "PLATFORM_ADMIN_REQUIRED", "PLATFORM_ONLY", "CLIENT_ADMIN_REQUIRED", "ADMIN_SCOPE_REQUIRED",
                   "ROLE_REQUIRED", "PROPERTY_ACCESS_ONLY", "CLIENT_READ_ONLY", "SELF_ESCALATION", "PROPERTY_ROLE_NOT_ALLOWED"})
NOT_FOUND = "NOT_FOUND"  # only for a record that another client holds
BACKLOG = 500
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


def named_client(path: str, query: Any, body: Any = None) -> str | None:
    m = _CLIENT.search(path)
    name = m.group(1) if m else query.get("tenant_id") or client_in(body)
    return name if name and _IDENT.fullmatch(name) else None


def sort_of(p: Principal, code: str, named: str | None) -> str | None:
    """None: an ordinary refusal of the work itself (a switch is off, a second person is needed), not of the person."""
    if code == NOT_FOUND:
        return "outside" if named is not None and named != p.scope.tenant_id and not is_platform_admin(p) else None
    if code not in OUTSIDE and code not in POWER:
        return None
    if named is not None and named != p.scope.tenant_id and not is_platform_admin(p):
        return "outside"
    return "outside" if code in OUTSIDE else "power"


class Refusals:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store, self.ids = db, settings, ClientStore(db, settings), ForeignIds(db)
        # one at a time, away from the request: how long an answer takes says nothing about whose the id is
        self._later = ThreadPoolExecutor(1, "bn-foreign-ids")

    def not_found(self, p: Principal, route: str, named: str | None, *places: Any) -> bool:
        """Called for every "not found"; True: it will be looked at. Never waits and never raises."""
        if is_platform_admin(p):
            return False
        uuids, words = ids_of(*places)
        if not (uuids or words) and named in (None, p.scope.tenant_id):
            return False
        if self._later._work_queue.qsize() >= BACKLOG:
            LOG.warning("too many unknown ids at once; not all were looked at", extra={"event": "foreign_ids_backlog"})
            return False
        self._later.submit(self._look, p, route, named, uuids, words)
        return True

    def _look(self, p: Principal, route: str, named: str | None, uuids: list[str], words: list[str]) -> None:
        try:
            others = [t for t in self.store.tenant_ids() if t != p.scope.tenant_id]
            whose = named if named in others else self.ids.owner(p.scope.tenant_id, others, uuids, words)
            if whose is not None:
                self.record(p, NOT_FOUND, route, whose)
        except Exception as e:  # noqa: BLE001 - the person has the answer; only the count is missing, and the log says so
            LOG.error("an unknown id could not be looked at", extra={"event": "foreign_ids_failed", "error": type(e).__name__})

    def looked(self) -> None:
        """Waits until everything asked so far was looked at (tests)."""
        self._later.submit(lambda: None).result(60)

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

    def not_theirs(self, p: Principal, route: str, why: str = WHOLE_BRAND) -> bool:
        """Mission 46: somebody limited to one property asked for something that acts on the whole brand or on another property. Nothing
        changed; the audit chain of the client says who asked for what."""
        kind = "whole_brand" if why == WHOLE_BRAND else "other_property"
        try:
            env = audit.audit_envelope(
                tenant_id=p.scope.tenant_id, brand_id=p.scope.brand_id, property_id=p.scope.property_id, actor_id=p.actor_id,
                event_type=f"access.{kind}_refused", task_id=route[:200], correlation_id=str(uuid.uuid4()),
                idempotency_key=f"{kind}-refused:{uuid.uuid4()}", payload_ref=f"access:{kind}", status=EventStatus.rejected)
            with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
                audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env,
                             {"route": route[:300], "error_code": "SCOPE_DENIED", "property_id": p.scope.property_id})
            return True
        except Exception as e:  # noqa: BLE001 - the refusal stands; the log says that its record is missing
            LOG.error("a refused request for the brand or another property could not be recorded", extra={"event": "refusal_not_recorded", "error": type(e).__name__})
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
