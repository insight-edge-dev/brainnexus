"""A client whose team can allow and start paid pieces, for the Mission 45 tests. Every provider is a stand-in of ``m44_real``
at its network edge: no key, no provider, no money. The code is written where a terminal would show it."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta
from typing import Any

from brain_nexus.agents.central_brain import production_b9c_handover as HO
from brain_nexus.core.human_session import AGENT_MARKERS
from brain_nexus.media import client_spending as CS
from brain_nexus.media.benchmark import pieces as P
from brain_nexus.media.benchmark import real as R
from brain_nexus.scenarios import inprocess

URL = "/sandbox/v1/client-spending"
_DAYS = iter(range(1, 300))
NAMES = {"boss": "Bela Biller", "maker": "Maya Maker", "second": "Sam Second"}


def paid_client(client: Any, monkeypatch: Any, db: Any, settings: Any, tag: str) -> Any:
    """``client``: the fixture of ``test_m44_generation_worker_db``, without the owner's development authorization."""
    x = client(tag, allowed=False)
    for k in AGENT_MARKERS:  # this suite may itself run in an AI or CI session; that case has a test of its own
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BN_CLIENT_SPENDING_ENABLED", "1")
    monkeypatch.setattr(HO, "hand_over", lambda _row: "recorded")
    who = {"boss": (["billing_approver"], None), "maker": (["publisher", "brand_editor"], x.b),
           "second": (["brand_editor"], x.b), "reader": (["compliance"], x.b), "brand_boss": (["billing_approver"], x.b),
           "approver": (["sandbox_approver"], x.b)}
    tok = {k: secrets.token_urlsafe(32) for k in who}
    http = inprocess.build_client(settings, db, {tok[k]: {
        "actor_id": f"{k}-{x.tn}", "roles": roles, "tenant_id": x.tn, "brand_id": b, "property_id": None, "human": True}
        for k, (roles, b) in who.items()})
    codes = {k: CS.new_code(db, x.tn, f"{k}-{x.tn}", n)[0] for k, n in NAMES.items()}

    def call(k: str, method: str, path: str, body: dict[str, Any] | None = None, status: int = 200, key: str | None = None) -> Any:
        r = http.request(method, path, headers={"Authorization": f"Bearer {tok[k]}", "Idempotency-Key": key or uuid.uuid4().hex},
                         **({"json": body} if body is not None else {}))
        assert r.status_code == status, (r.status_code, r.text[:1500])
        return r.json()

    def allow(provider: str = "openai", most: int = 1_000_000, run: int | None = None, status: int = 201, k: str = "boss", **kw: Any) -> Any:
        body = {"provider_id": provider, "period": "month", "max_microcredits": most, "per_run_max_microcredits": run or most,
                "days": 30, "full_name": NAMES["boss"], "reason": "test budget", "code": codes.get(k, codes["boss"]), **kw}
        return call(k, "POST", f"{URL}/budgets", body, status)

    def standing(automation: str, most: int = 1_000_000, status: int = 201, **kw: Any) -> Any:
        return call("boss", "POST", f"{URL}/standing", {
            "automation_id": automation, "brand_id": x.b, "max_microcredits": most, "per_run_max_microcredits": most, "days": 30,
            "full_name": NAMES["boss"], "reason": "test standing", "code": codes["boss"], **kw}, status)

    def piece(pid: str = "D01", **kw: Any) -> dict[str, Any]:
        day = date(2027, 5, 1) + timedelta(days=next(_DAYS))
        b = R.request(P.BY_ID[pid], brand=x.b, property_id=None, planned_date=str(day), prices={}, increment_s=1)
        return {**{k: v for k, v in b.items() if k not in ("ai_mode", "ai_scope", "max_microcredits")}, **kw}

    def offer(body: dict[str, Any], k: str = "maker") -> Any:
        return call(k, "POST", f"{URL}/offer", body)

    def start(body: dict[str, Any] | None = None, *, k: str = "maker", status: int = 202, key: str | None = None, **kw: Any) -> Any:
        body = body or piece()
        most = kw.pop("max_microcredits", None) or offer(body, k)["max_microcredits"]
        return call(k, "POST", f"{URL}/runs", {**body, "confirm": True, "max_microcredits": most, "code": codes.get(k), **kw},
                    status, key)

    x.http, x.app, x.svc = http, http.app, http.app.state.sandbox
    x.call, x.allow, x.standing, x.piece, x.offer, x.pay, x.codes = call, allow, standing, piece, offer, start, codes
    x.http_head = lambda k: f"Bearer {tok[k]}"
    x.see = lambda k="boss": call(k, "GET", URL)
    x.get_run = lambda rid: call("maker", "GET", f"/sandbox/v1/production/runs/{rid}")
    x.work = lambda rid: HO.execute(x.svc, x.app, x.tn, x.b, rid, generation=True)
    x.missing = lambda o: {m["code"] for m in o["missing"]}
    return x


PAGE = "/sandbox/v1/generation-activation"
PEOPLE = {"owner": ("platform_admin", "Olga Owner"), "reviewer": ("financial_reviewer", "Rita Reviewer"), "admin": ("platform_admin", "Adam Admin"),
          "checker": ("release_reviewer", "Chris Checker"), "robot": ("financial_reviewer", "Robo Robot")}


def server_people(monkeypatch: Any, db: Any, settings: Any) -> Any:
    """The page of the two people (``core.generation_activation``) with invented people of the platform. ``open(...)`` does both halves."""
    from types import SimpleNamespace

    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.core.generation_activation import CHECKS

    for k in AGENT_MARKERS:
        monkeypatch.delenv(k, raising=False)
    tok = {k: secrets.token_urlsafe(32) for k in PEOPLE}
    http = inprocess.build_client(settings, db, {tok[k]: {
        "actor_id": f"{k}@bn.test", "roles": [role], "tenant_id": operator_tenant(), "brand_id": None, "property_id": None, "human": k != "robot"}
        for k, (role, _n) in PEOPLE.items()})

    def call(k: str, method: str, path: str = "", body: dict[str, Any] | None = None, status: int = 200) -> Any:
        r = http.request(method, PAGE + path, headers={"Authorization": f"Bearer {tok[k]}"}, **({"json": body} if body is not None else {}))
        assert r.status_code == status, (r.status_code, r.text[:1500])
        return r.json()

    def approve(k: str = "owner", status: int = 201, *, openai: int = 30_000_000, elevenlabs: int = 20_000_000, heygen: int = 25_000_000,
                total: int = 60_000_000, **kw: Any) -> Any:
        return call(k, "POST", "/approve", {
            "openai_microcredits": openai, "elevenlabs_microcredits": elevenlabs, "heygen_microcredits": heygen, "total_microcredits": total,
            "days": 30, "config_sha256": call("owner", "GET")["config_sha256"], "full_name": PEOPLE[k][1], "accept": True, **kw}, status)

    def confirm(k: str = "reviewer", status: int = 201, **kw: Any) -> Any:
        waiting = call("owner", "GET")["waiting"] or {"seq": 1}
        return call(k, "POST", "/confirm", {"approval_seq": waiting["seq"], "checks": [i for i, _t in CHECKS], "full_name": PEOPLE[k][1],
                                            "accept": True, **kw}, status)

    def both(**kw: Any) -> Any:
        approve(**kw)
        return confirm()

    return SimpleNamespace(call=call, approve=approve, confirm=confirm, open=both, http=http, head=lambda k: {"Authorization": f"Bearer {tok[k]}"},
                           end=lambda k="owner", reason="the test is over", status=201: call(k, "POST", "/end", {"reason": reason}, status),
                           see=lambda k="owner": call(k, "GET"), missing=lambda: {m["code"] for m in call("owner", "GET")["missing"]})


__all__ = ["NAMES", "PAGE", "PEOPLE", "URL", "paid_client", "server_people"]
