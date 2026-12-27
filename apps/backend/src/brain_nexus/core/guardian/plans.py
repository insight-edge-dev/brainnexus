"""The plan each provider account has, and whether it still allows our orders (Mission 45, V4C08; sandbox, pre-T00). Migration 0107.

A person states the plan with a proof, or the provider's own answer names it (ElevenLabs, when its balance is read). Another plan than
the one on record, or the same plan with other conditions, makes the orders of this provider wait: the gateway refuses them before
anything is reserved. They go on after a person looked in the account and recorded that the new plan includes what we order and allows
commercial use. A "no" keeps them waiting. The first plan on record is no change. Nothing here orders, buys or changes a plan.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors.client_spend import NAMES
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin, row
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.redaction import redact

SOURCE, LINK = "provider_plan", "/platform/guardian/providers"
PROVIDERS = ("openai", "elevenlabs", "heygen")


def waits(conn: Connection, provider: str) -> bool:
    """The question of the gateway, under the claim of any client."""
    return bool(conn.execute(text("SELECT waits FROM provider_plan_waits WHERE provider_id=:p"), {"p": provider}).scalar())


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _newest(conn: Connection, provider: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The plan on record and the last test of it."""
    a = {"t": operator_tenant(), "p": provider}
    plan = conn.execute(text("SELECT * FROM provider_plan_records WHERE tenant_id=:t AND provider_id=:p AND kind='plan' ORDER BY seq DESC"
                             " LIMIT 1"), a).mappings().first()
    test = None if plan is None else conn.execute(text(
        "SELECT * FROM provider_plan_records WHERE tenant_id=:t AND of_record=:r ORDER BY seq DESC LIMIT 1"),
        {**a, "r": plan["record_id"]}).mappings().first()
    return (None if plan is None else dict(plan)), (None if test is None else dict(test))


def state_of(plan: dict[str, Any] | None, test: dict[str, Any] | None) -> str:
    if plan is None:
        return "not_recorded"
    if test is not None:
        return "tested" if test["orders_included"] and test["commercial_use"] else "refused"
    return "changed" if plan["changed"] else "recorded"


def _finding(provider: str, state: str, plan: dict[str, Any] | None) -> AL.Finding | None:
    if state not in ("changed", "refused") or plan is None:
        return None
    name = NAMES.get(provider, provider)
    title = f"The plan at {name} changed: its orders wait" if state == "changed" else f"The plan at {name} does not allow our orders"
    return AL.Finding(SOURCE, f"provider_plan.{state}", f"provider-plan:{provider}", "critical", title,
                      f"Plan now: {plan['plan']}. No order goes to {name} until the right was tested. Other providers go on.",
                      "Look in the account whether this plan includes what we order and allows commercial use, then record what you found.",
                      LINK, "provider", provider, None, state)


def _apply(conn: Connection, provider: str) -> str:
    """Bring the wait and the alert in line with the records of this transaction."""
    op, (plan, test) = operator_tenant(), _newest(conn, provider)
    state = state_of(plan, test)
    conn.execute(text(
        "INSERT INTO provider_plan_waits (provider_id, tenant_id, waits) VALUES (:p, :t, :w) ON CONFLICT (provider_id) DO UPDATE SET"
        " waits=excluded.waits, since=CASE WHEN provider_plan_waits.waits = excluded.waits THEN provider_plan_waits.since ELSE"
        " clock_timestamp() END"), {"p": provider, "t": op, "w": state in ("changed", "refused")})
    f = _finding(provider, state, plan)
    if f is None:
        AL.resolve(conn, op, f"provider-plan:{provider}", "the right was tested for the new plan")
    else:
        AL.raise_alert(conn, op, f)
    return state


def _lock(conn: Connection, provider: str) -> None:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('provider-plan:' || :p))"), {"p": provider})


def _add(conn: Connection, provider: str, plan: str, source: str, changed: bool, proof: str, person: str | None, actor: str) -> None:
    conn.execute(text(
        "INSERT INTO provider_plan_records (tenant_id, provider_id, kind, plan, source, changed, proof, person_name, recorded_by) VALUES"
        " (:t, :p, 'plan', :n, :s, :c, :pr, :pn, :by)"),
        {"t": operator_tenant(), "p": provider, "n": " ".join(plan.split())[:120], "s": source, "c": changed, "pr": proof, "pn": person,
         "by": actor[:200]})


def seen(conn: Connection, provider: str, plan: str | None, actor: str) -> bool:
    """The provider's own answer named this plan. True: it is another one than before. The caller has the operator's claim and stores
    the reading itself afterwards."""
    if not plan or not plan.strip():
        return False
    _lock(conn, provider)
    now, _ = _newest(conn, provider)
    before = now["plan"] if now else conn.execute(text(
        "SELECT plan FROM provider_credit_readings WHERE tenant_id=:t AND provider_id=:p AND plan IS NOT NULL ORDER BY read_at DESC LIMIT 1"),
        {"t": operator_tenant(), "p": provider}).scalar()
    changed = before is not None and not _same(before, plan)
    if now is not None and not changed:
        return False
    _add(conn, provider, plan, "provider", changed, "the answer of the provider about its account", None, actor)
    _apply(conn, provider)
    return changed


class Plans:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def _person(self, p: Principal, provider: str, *texts: str) -> None:
        require_platform_admin(p)
        if provider not in PROVIDERS:
            raise ClientError(404, "NOT_FOUND", "this provider is not in use")
        if any(redact(t) != t for t in texts):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a key or a password")
        self.store.ensure_operator()

    def state_plan(self, p: Principal, provider: str, *, plan: str, other_conditions: bool, person_name: str, proof: str) -> dict[str, Any]:
        self._person(p, provider, plan, person_name, proof)
        with self.db.scoped(operator_tenant()) as conn:
            _lock(conn, provider)
            now, _ = _newest(conn, provider)
            if now is not None and _same(now["plan"], plan) and not other_conditions:
                raise ClientError(409, "PLAN_UNCHANGED", "this plan is on record already; say so if only its conditions changed")
            _add(conn, provider, plan, "person", now is not None, proof.strip(), person_name.strip(), p.actor_id)
            state = _apply(conn, provider)
            self.store._audit(conn, operator_tenant(), p.actor_id, "guardian.plan_stated", provider,
                              {"plan": " ".join(plan.split()), "changed": now is not None, "state": state})
            return self._view(conn, provider)

    def test(self, p: Principal, provider: str, *, record_id: str, orders_included: bool, commercial_use: bool, person_name: str,
             proof: str) -> dict[str, Any]:
        """What a person found in the account about the plan they read on the page."""
        self._person(p, provider, person_name, proof)
        with self.db.scoped(operator_tenant()) as conn:
            _lock(conn, provider)
            now, _ = _newest(conn, provider)
            if now is None:
                raise ClientError(409, "NO_PLAN", "record the plan first")
            if str(now["record_id"]) != record_id:
                raise ClientError(409, "VERSION_CONFLICT", "the plan changed since you opened this page; look again")
            conn.execute(text(
                "INSERT INTO provider_plan_records (tenant_id, provider_id, kind, source, of_record, orders_included, commercial_use, proof,"
                " person_name, recorded_by) VALUES (:t, :p, 'test', 'person', :r, :o, :c, :pr, :pn, :by)"),
                {"t": operator_tenant(), "p": provider, "r": uuid.UUID(record_id), "o": orders_included, "c": commercial_use,
                 "pr": proof.strip(), "pn": person_name.strip(), "by": p.actor_id})
            state = _apply(conn, provider)
            self.store._audit(conn, operator_tenant(), p.actor_id, "guardian.plan_tested", provider,
                              {"record_id": record_id, "orders_included": orders_included, "commercial_use": commercial_use, "state": state})
            return self._view(conn, provider)

    @staticmethod
    def _view(conn: Connection, provider: str) -> dict[str, Any]:
        plan, test = _newest(conn, provider)
        past = conn.execute(text("SELECT * FROM provider_plan_records WHERE tenant_id=:t AND provider_id=:p ORDER BY seq DESC LIMIT 20"),
                            {"t": operator_tenant(), "p": provider}).mappings()
        return {"provider_id": provider, "state": state_of(plan, test), "orders_wait": waits(conn, provider),
                "plan": plan["plan"] if plan else None, "record_id": str(plan["record_id"]) if plan else None,
                "history": [{k: v for k, v in row(r).items() if k not in ("seq", "tenant_id", "provider_id", "of_record")} for r in past]}

    def read(self) -> list[dict[str, Any]]:
        with self.db.scoped(operator_tenant()) as conn:
            return [self._view(conn, x) for x in PROVIDERS]

    def check(self) -> int:
        op = operator_tenant()
        self.store.ensure_operator()
        with self.db.scoped(op) as conn:
            found = [f for x in PROVIDERS if (n := _newest(conn, x)) and (f := _finding(x, state_of(*n), n[0]))]
            AL.settle(conn, op, SOURCE, found, how="the right was tested for the new plan")
        return len(found)


__all__ = ["PROVIDERS", "Plans", "SOURCE", "seen", "state_of", "waits"]
