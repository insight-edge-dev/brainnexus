"""Who pays when three agents look at a release (Mission 47, PROPOSED ADR-0080): the platform itself, from a budget of its Super Admin.

A release belongs to no client, so the platform has an account of its own in the same books as every client: its organization, one entry ``BRAND`` that never
makes content, a monthly budget and a standing approval for exactly these looks. Every rule about money is the one clients have (``media.client_spending``,
``connectors.client_spend``): the ceilings of the installation, the budgets of the Super Admin, a reservation before each request, the emergency stop. Nothing
here raises a limit, and without the approval no request is sent: the agents give no answer and the release waits for a person.

* ``allow``  a named Super Admin says how much in a month and how much for one release. It counts until somebody ends it.
* ``Purse``  the money of one look: it is set aside before the first request, the requests are in the name of the person who allowed it, and what is left is free again.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ExecutionStatus
from brain_nexus.agents.central_brain.store import BrainStore
from brain_nexus.connectors import client_spend as cs
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin
from brain_nexus.core.contracts import Scope
from brain_nexus.media.client_spending import ClientSpending

BRAND, AUTOMATION, PROVIDER = "platform-release-reviews", "release-reviews", "openai"
MOST = 3_000_000  # microcredits for one look of the three agents together, also when somebody allows more


class _Books(ClientSpending):
    """The books of the clients, for the one standing approval that belongs to no automation of a client."""

    def _automation(self, t: str, b: str, automation_id: str) -> None:
        if (t, b, automation_id) != (operator_tenant(), BRAND, AUTOMATION):
            super()._automation(t, b, automation_id)


class ReleaseMoney:
    def __init__(self, db: Any, settings: Any, gateway: Any = None):
        self.db, self.settings = db, settings
        self.books = _Books(SimpleNamespace(db=db, settings=settings), gateway)

    def _lines(self, p: Principal) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
        """(the overview, the monthly budget, the standing approval), each the newest line or None."""
        ClientStore(self.db, self.settings).ensure_operator()
        o = self.books.overview(p, operator_tenant())
        return (o, next((x for x in o["budgets"] if x["brand_id"] == BRAND and x["provider_id"] == PROVIDER), None),
                next((x for x in o["standing"] if x["automation_id"] == AUTOMATION), None))

    def view(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        o, month, each = self._lines(p)
        states = {x["state"] if x else "missing" for x in (month, each)}
        on = states == {"in_force"}
        state = "allowed" if on else "ended" if "ended" in states else "missing" if "missing" in states else "waits"
        used = sum(month[k] for k in ("spent_microcredits", "reserved_microcredits", "unclear_microcredits", "held_microcredits")) if month else 0
        return {"state": state, "ready": on and o["open"], "closed_because": o["closed_because"]["detail"] if o["closed_because"] else None,
                "month_microcredits": month["max_microcredits"] if month and state != "ended" else None,
                "release_microcredits": min(MOST, each["per_run_max_microcredits"]) if each and state != "ended" else None, "used_microcredits": used,
                "most_microcredits": MOST, "person_name": each["human_name"] if each else None, "since": each["created_at"] if each else None,
                "code_needed": o["code_needed"], "command": o["command"]}

    def allow(self, p: Principal, *, month_microcredits: int, release_microcredits: int, full_name: str, reason: str, code: str | None = None) -> dict[str, Any]:
        require_platform_admin(p)
        op = operator_tenant()
        if release_microcredits > MOST:
            raise ClientError(422, "RELEASE_MONEY_TOO_MUCH", "one look at a release needs less than this")
        ClientStore(self.db, self.settings).ensure_operator()
        with self.db.scoped(op) as conn:  # archived: no content is ever made for it, it only names this account
            conn.execute(text("INSERT INTO brands (brand_id, tenant_id, name, status) VALUES (:b, :t, 'AI reviews of releases', 'archived') ON CONFLICT (brand_id) DO NOTHING"),
                         {"b": BRAND, "t": op})
        with self.db.scoped(op) as conn:
            whole = cs.ceilings(conn, self.settings, self.books.gateway().provider_config_sha256)["total"]
        same = {"per_run_max_microcredits": release_microcredits, "full_name": full_name, "reason": reason, "code": code}
        self.books.allow(p, op, brand_id=BRAND, provider_id=PROVIDER, period="month", max_microcredits=month_microcredits, **same)
        # no second total: the month and the ceiling of the whole installation are the limits
        self.books.allow(p, op, brand_id=BRAND, automation_id=AUTOMATION, period="total", max_microcredits=whole, **same)
        return self.view(p)

    def end(self, p: Principal, *, reason: str) -> dict[str, Any]:
        """Works at once and always. An answer that is on its way is still booked."""
        require_platform_admin(p)
        for x in self._lines(p)[1:]:
            if x and x["state"] != "ended":
                self.books.end(p, operator_tenant(), x["seq"], reason=reason)
        return self.view(p)


@dataclass
class Purse:
    """The money of one look at one release. It is opened by the first request that needs it."""

    db: Any
    settings: Any
    about: str                                  # the release that is looked at
    run: str | None = field(default=None, init=False)
    _got: tuple[Any, Principal, int] | None = field(default=None, init=False)

    def open(self, gateway: Any) -> tuple[Any, Principal, int]:
        """(the gateway bound to this money, the person in whose name it orders, the most for one agent); refused with the reason in words."""
        if self._got is not None:
            return self._got
        op, config = operator_tenant(), gateway.provider_config_sha256
        with self.db.scoped(op, BRAND) as conn:
            if (no := cs.closed(gateway._env(), self.settings, conn, config)) is not None:
                raise ClientError(503, "MODEL_NOT_OPEN", cs.details([no]))
            most = conn.execute(text("SELECT CASE WHEN kind = 'APPROVE' THEN per_run_max_microcredits END FROM client_spend_approvals WHERE tenant_id = :t AND brand_id = :b"
                                     " AND automation_id = :a ORDER BY seq DESC LIMIT 1"), {"t": op, "b": BRAND, "a": AUTOMATION}).scalar()
        if most is None:
            raise ClientError(503, "RELEASE_MONEY_MISSING", "nobody has allowed money for these looks: AI Governance Center, Money for these looks")
        most, key = min(int(most), MOST), f"release-review:{uuid.uuid4()}"
        books = BrainStore(self.db, self.settings)
        made, _ = books.create(tenant_id=op, brand_id=BRAND, property_id=None, actor_id="agent:release-review", correlation_id=key, idempotency_key=key,
                               request_sha256=hashlib.sha256(self.about.encode()).hexdigest(), objective={"kind": "release_review", "ai_mode": "real", "release": self.about})
        run = str(made["execution_id"])
        with self.db.scoped(op, BRAND) as conn:
            why = cs.open_run(conn, self.settings, run, actor_id="agent:release-review", attestation="STANDING_APPROVAL", planned={PROVIDER: most}, config_sha256=config,
                              automation_id=AUTOMATION)
            who = (cs.paid_run(conn, run) or {}).get("started_by")
        if why:
            books.transition(op, BRAND, run, ExecutionStatus.HELD, reason=f"nothing was ordered: {cs.details(why)}"[:400])
            raise ClientError(503, "RELEASE_MONEY_MISSING", cs.details(why)[:300])
        self.run = run
        books.transition(op, BRAND, run, ExecutionStatus.PLANNED, reason="the money for the three agents is set aside")
        books.transition(op, BRAND, run, ExecutionStatus.RUNNING, reason="the agents look at the release")
        person = Principal(actor_id=str(who), roles=frozenset({"publisher"}), human=True, scope=Scope(tenant_id=op, brand_id=BRAND, property_id=None))
        self._got = cs.for_run(gateway, run), person, most // 3
        return self._got

    def orders(self) -> int:
        """Requests this look has set money aside for so far, answered or not."""
        if self.run is None:
            return 0
        with self.db.scoped(operator_tenant(), BRAND) as conn:
            return int(conn.execute(text("SELECT count(*) FROM client_spend_ledger WHERE execution_id = CAST(:r AS uuid) AND kind = 'reserve'"), {"r": self.run}).scalar_one())

    def close(self) -> None:
        """Nothing more is ordered; what was not used is free again."""
        if self.run is not None:
            cs.end_run(self.db, operator_tenant(), BRAND, self.run)
            BrainStore(self.db, self.settings).transition(operator_tenant(), BRAND, self.run, ExecutionStatus.PREPARED, reason="the agents have looked")
            self.run = self._got = None


__all__ = ["AUTOMATION", "BRAND", "MOST", "PROVIDER", "Purse", "ReleaseMoney"]
