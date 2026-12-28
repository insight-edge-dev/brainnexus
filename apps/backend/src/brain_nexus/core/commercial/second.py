"""A second named person for what the platform's money is counted with (T30, T32, T34, T37; migration 0089).

A new price of a credit, new terms of a plan, a supplier's rate, an exchange rate and a shared cost with its split wait until another
platform administrator approves them; until then the entry of before goes on. Who is "another person" is decided where every decision of
two people asks it: ``core.separation.is_same_person`` (two accounts of one person are one person). The database refuses the author too.
Entries from before 0089 need nobody: they keep the state they had.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial.common import audit_row, words
from brain_nexus.core.notifications import notify
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person, own_accounts

# kind: table, its reference in SQL (over the alias e), what versions belong together (an older one is decided first), its name for a person
KINDS: dict[str, tuple[str, str, str | None, str]] = {
    "CREDIT_PRICE": ("credit_price_versions", "e.version::text", "true", "a new price of a credit"),
    "PLAN_TERMS": ("plan_terms", "e.plan_id || ':' || e.version", "o.plan_id = e.plan_id", "new terms of a plan"),
    "SUPPLIER_RATE": ("usage_rate_cards", "e.provider_id || ':' || e.meter || ':' || e.version",
                      "o.provider_id = e.provider_id AND o.meter = e.meter", "a new rate of a supplier"),
    "EXCHANGE_RATE": ("usage_fx_records", "e.fx_id", None, "a new exchange rate"),
    "SHARED_COST": ("shared_costs", "e.cost_id::text", None, "a shared cost and its split"),
}
_OF_TABLE = {t: k for k, (t, *_) in KINDS.items()}


def _decision(kind: str, alias: str = "e") -> str:
    ref = KINDS[kind][1].replace("e.", f"{alias}.")
    return f"SELECT d.* FROM price_decisions d WHERE d.tenant_id = {alias}.tenant_id AND d.kind = '{kind}' AND d.ref = {ref}"


def counts(kind: str, alias: str = "e") -> str:
    """SQL: this entry counts."""
    return f"(NOT {alias}.needs_second OR EXISTS ({_decision(kind, alias)} AND d.outcome = 'APPROVED'))"


def approved(kind: str, alias: str = "e") -> str:
    """SQL: a second person approved this entry. Stricter than ``counts``: an entry of before 0089, which nobody approved, does not pass."""
    return f"EXISTS ({_decision(kind, alias)} AND d.outcome = 'APPROVED')"


def table_counts(table: str) -> str | None:
    """The same for a table that ``orders.evidence`` reads; ``None``: its entries need no second person."""
    return counts(_OF_TABLE[table]) if table in _OF_TABLE else None


def states(conn: Connection, kind: str, p: Principal) -> dict[str, dict[str, Any]]:
    """Every entry's state by its reference. ``own``: the person who looks entered it and so can never decide."""
    table, ref = KINDS[kind][:2]
    rows = conn.execute(text(
        f"SELECT {ref} AS ref, e.needs_second, e.recorded_by, d.outcome, d.person_name, d.reason, d.decided_by, d.decided_at FROM {table} e"
        f" LEFT JOIN LATERAL ({_decision(kind)}) d ON true WHERE e.tenant_id = :o"), {"o": operator_tenant()}).mappings().all()
    mine = own_accounts(conn, operator_tenant(), p, {r["recorded_by"] for r in rows})
    return {r["ref"]: {"kind": kind, "ref": r["ref"], "state": "not_needed" if not r["needs_second"] else
                       {"APPROVED": "approved", "REFUSED": "refused"}.get(r["outcome"], "waiting"), "own": r["recorded_by"] in mine,
                       **{k: v for k, v in row(r).items() if k in ("person_name", "reason", "decided_by", "decided_at")}}
            for r in rows}


def ask(conn: Connection, kind: str, ref: str, who: str) -> None:
    """Tell the administrators that an entry waits. In the transaction of the entry."""
    notify(conn, operator_tenant(), "commercial.second_person", "warning", "A second person has to approve an entry",
           f"{who} entered {KINDS[kind][3]}. It does not count before another administrator approves it.", "price_decision", f"{kind}:{ref}"[:120],
           dedup_key=f"second:{kind}:{ref}"[:200])


class SecondPerson:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def decide(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        name, why, op, kind = words(b["person_name"], "name", 3, 120), words(b["reason"], "reason", 5), operator_tenant(), b["kind"]
        table, ref, line, what = KINDS[kind]
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-second-person'))"))
            e = conn.execute(text(f"SELECT e.needs_second, e.recorded_by, EXISTS ({_decision(kind)}) AS decided FROM {table} e WHERE e.tenant_id=:o"
                                  f" AND {ref} = :r"), {"o": op, "r": b["ref"]}).mappings().first()
            if e is None:
                raise ClientError(404, "NOT_FOUND", "there is no such entry")
            if not e["needs_second"] or e["decided"]:
                raise ClientError(409, "ALREADY_DECIDED", "this entry does not wait for a second person")
            if is_same_person(conn, op, p, e["recorded_by"]):
                raise ClientError(403, SELF_APPROVAL, "somebody else than the person who entered it must decide")
            if line and conn.execute(text(
                    f"SELECT 1 FROM {table} e JOIN {table} o ON o.tenant_id = e.tenant_id AND {line} AND o.version < e.version WHERE e.tenant_id=:o"
                    f" AND {ref} = :r AND o.needs_second AND NOT EXISTS ({_decision(kind, 'o')}) LIMIT 1"), {"o": op, "r": b["ref"]}).first():
                raise ClientError(409, "OLDER_FIRST", "an older version still waits; decide about that one first")
            conn.execute(text("INSERT INTO price_decisions (tenant_id, kind, ref, outcome, person_name, reason, decided_by) VALUES"
                              " (:o, :k, :r, :x, :n, :w, :a)"),
                         {"o": op, "k": kind, "r": b["ref"], "x": b["outcome"], "n": name, "w": why, "a": p.actor_id})
            audit_row(conn, self.settings, op, p.actor_id, "commercial.second_person_decided", f"{kind.lower()}:{b['ref']}"[:200],
                      {"what": what, "outcome": b["outcome"], "person": name, "reason": why, "entered_by": e["recorded_by"]})
            return states(conn, kind, p)[b["ref"]]


__all__ = ["KINDS", "SecondPerson", "approved", "ask", "counts", "states", "table_counts"]
