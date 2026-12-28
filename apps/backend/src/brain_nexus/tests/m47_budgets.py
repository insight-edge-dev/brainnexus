"""The page of the budgets with invented people, for the Mission 47 tests: no key, no provider, no money. A limit is always counted from what the
shared throwaway database already holds, so the tests do not depend on each other."""

from __future__ import annotations

import secrets
import uuid
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.human_session import AGENT_MARKERS
from brain_nexus.media import client_spending as CS
from brain_nexus.scenarios import inprocess

PAGE = "/sandbox/v1/spending-budgets"
ADMIN = "Olga Owner"


def clear(admin_engine: Any) -> None:
    with admin_engine.begin() as c:  # what no code of the application can do
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("spending_budget_waits", "spending_budget_notices", "spending_budgets"):
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM guardian_alert_events WHERE alert_id IN (SELECT alert_id FROM guardian_alerts WHERE source = 'budget')"))
        c.execute(text("DELETE FROM guardian_alerts WHERE source = 'budget'"))


def usd(micro: int) -> str:
    return f"{micro / 1_000_000:.6f}"


def budgets_page(monkeypatch: Any, db: Any, settings: Any, **people: dict[str, Any]) -> Any:
    from brain_nexus.core.clients import ClientStore

    for k in AGENT_MARKERS:
        monkeypatch.delenv(k, raising=False)
    op = operator_tenant()
    ClientStore(db, settings).ensure_operator()
    who = {"admin": {"actor_id": "olga@bn.test", "roles": ["platform_admin"], "tenant_id": op},
           "bot": {"actor_id": "bot@bn.test", "roles": ["platform_admin"], "tenant_id": op, "human": False},
           "checker": {"actor_id": "chris@bn.test", "roles": ["release_reviewer"], "tenant_id": op}, **people}
    tok = {k: secrets.token_urlsafe(32) for k in who}
    http = inprocess.build_client(settings, db, {tok[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in who.items()})

    def code() -> str:  # a new one each time: the fixture of a paid client clears the earlier ones
        return CS.new_code(db, op, "olga@bn.test", ADMIN)[0]

    def call(k: str, method: str, path: str = "", body: dict[str, Any] | None = None, status: int = 200) -> Any:
        r = http.request(method, PAGE + path, headers={"Authorization": f"Bearer {tok[k]}", "Idempotency-Key": uuid.uuid4().hex},
                         **({"json": body} if body is not None else {}))
        assert r.status_code == status, (r.status_code, r.text[:1500])
        return r.json()

    def find(scope: str = "global", period: str = "month", **target: Any) -> dict[str, Any] | None:
        return next((b for b in call("admin", "GET")["budgets"] if b["scope"] == scope and b["period"] == period and all(
            b[{"brand_id": "client_brand_id"}.get(k, k)] == v for k, v in target.items())), None)

    def put(scope: str = "global", most: int = 1_000_000, period: str = "month", status: int = 201, *, k: str = "admin", version: int | None = None,
            **kw: Any) -> Any:
        target = {x: kw.pop(x) for x in ("provider_id", "client_id", "brand_id", "automation_id", "workflow_kind") if x in kw}
        if version is None:
            version = (find(scope, period, **target) or {"version": 0})["version"]
        return call(k, "POST", "", {"scope": scope, **target, "period": period, "max_microcredits": most, "version": version, "reason": "a test budget",
                                    "full_name": ADMIN, "confirmation": usd(most), "code": code(), **kw}, status)

    def step(what: str, b: dict[str, Any], status: int = 201, *, k: str = "admin", **kw: Any) -> Any:
        body = {"reason": "a test"} if what == "pause" else {"reason": "a test", "full_name": ADMIN, "confirmation": what.upper(), "code": code()}
        return call(k, "POST", f"/{b['seq']}/{what}", {**body, **kw}, status)

    def used(period: str = "month", provider: str | None = None, held: bool = False) -> int:
        t = next(x for x in call("admin", "GET")["totals"] if x["period"] == period)
        s = next(x for x in t["providers"] if x["id"] == provider) if provider else t
        return sum(s[f"{x}_microcredits"] for x in ("spent", "reserved", "unclear", *(("held",) if held else ())))

    return SimpleNamespace(call=call, put=put, step=step, find=find, used=used, http=http)


def order(engine: Any, tenant: str, brand: str, amount: int, provider: str = "openai") -> str:
    """A real order that no client pays for, as an evaluation on a staging server writes it."""
    rid = str(uuid.uuid4())
    with engine.begin() as c:
        c.execute(text("INSERT INTO spend_reservations (reservation_id, tenant_id, brand_id, provider_id, idempotency_key, amount_microcredits, synthetic, state)"
                       " VALUES (:r, :t, :b, :p, :k, :a, false, 'RESERVED')"), {"r": rid, "t": tenant, "b": brand, "p": provider, "k": f"m47-{rid}", "a": amount})
    return rid


__all__ = ["ADMIN", "PAGE", "budgets_page", "clear", "order", "usd"]
