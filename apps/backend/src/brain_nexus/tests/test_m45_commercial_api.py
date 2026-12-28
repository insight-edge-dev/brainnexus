"""Mission 45: the commercial functions over the API (throwaway database; every client, price and figure is an example).

Who may do what on every address, a client's credits from the start of a piece to its end, a suspended client, signed payment
events, an application to become a client, and a client's data taken along and deleted. Always with a second client beside it."""

from __future__ import annotations

import io
import json
import secrets
import threading
import time
import uuid
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from brain_nexus.config.settings import OWNER_ROLE
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import privacy
from brain_nexus.core.commercial.costs import Orders
from brain_nexus.core.commercial.payments import SECRET_ENV, StandInGateway
from brain_nexus.core.contracts import Scope
from brain_nexus.scenarios import inprocess
from brain_nexus.workflows.automation.execution import runner_executor
from brain_nexus.workflows.automation.runner_identity import RUNNER_ROLES
from brain_nexus.workflows.automation.store import AutomationStore

OP, A, B = "platform-operator", "m45cx", "m45cy"
M = 1_000_000
CHARGES = {"whatsapp": 3 * M, "static": 6 * M, "carousel": 9 * M, "shorts": 30 * M, "longform": 90 * M}
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "padmin2", "bot")}
TABLE: dict[str, dict] = {
    TOK["padmin"]: {"actor_id": "m45cx-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["padmin2"]: {"actor_id": "m45cx-padmin2", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["bot"]: {"actor_id": "m45cx-bot", "roles": ["platform_admin"], "tenant_id": OP}}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"], "human": True},
                      "author": {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": f"{_cid}-one", "property_id": f"{_cid}-prop"},
                      "editor": {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": f"{_cid}-one"},
                      "pat": {"roles": ["brand_editor", "publisher"], "human": True, "rostered": True},  # works with chosen brands
                      "kim": {"roles": ["sandbox_approver"], "human": True, "rostered": True},  # and one who decides about one property
                      "approver": {"roles": ["sandbox_approver"], "human": True, "brand_id": f"{_cid}-one"},
                      "viewer": {"roles": ["client_viewer"], "human": True, "brand_id": f"{_cid}-one"}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, **_spec}
X, MY, CLIENTS = "/sandbox/v1/platform/commercial", "/sandbox/v1", "/sandbox/v1/platform/clients"
SECRET = secrets.token_urlsafe(32)
WHY = {"reason": "an example of this test"}
NAMED = {"person_name": "Example Person", **WHY}


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}", "Idempotency-Key": f"m45cx-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:600]
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45cx-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m45cx-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m45cx-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    mp.setenv(SECRET_ENV, SECRET)
    for flag in ("BN_PAYMENTS_ENABLED", "BN_SELF_SERVICE_SIGNUP"):
        mp.delenv(flag, raising=False)
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c, db, settings):
    """Two clients with an account and an active automation each; an example price and a plan with example terms."""
    ok(c.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={"plan_id": "m45cx-plan", "name": "Example plan", "limits": {
        "max_brands": 2, "max_accounts": 4, "max_automations": 3, "max_concurrent_runs": 5}, "expected_version": None}))
    ok(c.post(f"{X}/plans/m45cx-plan/terms", headers=H("padmin"), json={**NAMED, "status": "EXAMPLE", "expected_version": 0, "terms": {
        "price_month_paisa": 70_000, "credits_month_microcredits": 60 * M, "credits_year_microcredits": 700 * M, "trial_days": 5,
        "trial_microcredits": 10 * M, "grace_days": 4, "pipelines": ["whatsapp", "static"]}}), 201)
    prices = ok(c.get(f"{X}/prices", headers=H("padmin")))["items"]
    ok(c.post(f"{X}/prices", headers=H("padmin"), json={**NAMED, "status": "EXAMPLE", "expected_version": max([x["version"] for x in prices], default=0),
                                                        "credit_price_micropaisa": 900 * M, "charges": {**CHARGES, "picture": 2 * M}}), 201)
    n = max([x["version"] for x in prices], default=0) + 1
    for kind, ref in (("PLAN_TERMS", "m45cx-plan:1"), ("CREDIT_PRICE", str(n))):
        said = {**NAMED, "kind": kind, "ref": ref, "outcome": "APPROVED"}
        no(c.post(f"{X}/second-person", headers=H("padmin"), json=said), 403, "SELF_APPROVAL")
        assert ok(c.post(f"{X}/second-person", headers=H("padmin2"), json=said), 201)["state"] == "approved"
    out = {}
    for cid in (A, B):
        cr = ok(c.post(CLIENTS, headers=H("padmin"), json={"tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "plan_id": "m45cx-plan",
                                                           "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        ok(c.post(f"{CLIENTS}/{cid}/status", headers=H("padmin"), json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        inprocess.seed_brand(settings, db, tenant_id=cid, brand_id=f"{cid}-one", property_id=f"{cid}-prop")
        acc = ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
            "brand_id": f"{cid}-one", "platform": "whatsapp", "handle": f"{cid}-wa", "display_name": f"{cid} wa", "timezone": "UTC",
            "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{cid}/wa"}), 201)
        a = ok(c.post("/sandbox/v1/automations", headers=H(f"{cid}:editor"), json={
            "brand_id": f"{cid}-one", "name": "M45", "template_id": "whatsapp_educational",
            "settings": {"account_ids": [acc["account_id"]], "topic_rotation": ["Leverage explained slowly", "Position sizing in calm markets"]}}), 201)
        ok(c.post(f"/sandbox/v1/automations/{a['automation_id']}/versions/1/validate", headers=H(f"{cid}:editor")))
        ap = ok(c.post(f"/sandbox/v1/automations/{a['automation_id']}/versions/1/approve", headers=H(f"{cid}:approver"), json={"note": "synthetic review"}))
        ok(c.post(f"/sandbox/v1/automations/{a['automation_id']}/status", headers=H(f"{cid}:editor"), json={"status": "active", "expected_version": ap["version"]}))
        out[cid] = a["automation_id"]
    return out


def sub(c, cid: str) -> dict:
    return ok(c.get(f"{X}/clients/{cid}/subscription", headers=H("padmin")))["subscription"]


def act(c, cid: str, action: str, **over) -> dict:
    return ok(c.post(f"{X}/clients/{cid}/subscription/action", headers=H("padmin"), json={**WHY, "action": action, "expected_version": sub(c, cid)["version"],
                                                                                         **over}))["subscription"]


def wallet(c, cid: str) -> tuple[int | None, int | None, int | None]:
    w = ok(c.get(f"{X}/clients/{cid}/credits", headers=H("padmin")))
    assert w["balanced"] in (True, None)
    return w["available_microcredits"], w["held_microcredits"], w["used_microcredits"]


def queue(c, world, cid: str) -> dict:
    """A run of the automation is queued; nothing carries it out."""
    svc = c.app.state.sandbox
    p = Principal(actor_id=f"{cid}-author", roles=frozenset({"brand_editor", "publisher"}), human=True,
                  scope=Scope(tenant_id=cid, brand_id=f"{cid}-one", property_id=None))
    run, new = AutomationStore(svc.db, svc.settings).start_run(p, cid, world[cid], {"trigger": "manual"}, f"m45cx-{uuid.uuid4()}", None)
    assert new
    return run


def finish(db, cid: str, run: dict, status: str, code: str | None = None) -> None:
    with db.scoped(cid, f"{cid}-one") as conn:
        conn.execute(text("UPDATE automation_runs SET status=:s, error_code=:e, finished_at=now() WHERE run_id=CAST(:r AS uuid)"),
                     {"s": status, "e": code, "r": run["run_id"]})


# ---- who may do what --------------------------------------------------------------------------------------------------------------
T, U = "{tenant_id}", str(uuid.uuid4())
DAY = date.today().isoformat()
BODY = {
    ("POST", "/clients/{tenant_id}/orders/{request_id}/cancel"): WHY,
    ("POST", "/rates"): {"provider_id": "openai", "meter": "requests", "unit": "request", "rate_per_unit": "1", "currency": "USD",
                         "effective_from": f"{DAY}T00:00:00Z", "source_ref": "example", "example": True, "expected_version": 0},
    ("POST", "/exchange-rates"): {"from_currency": "USD", "rate": "60", "as_of": f"{DAY}T00:00:00Z", "source_ref": "example", "example": True},
    ("POST", "/shared-costs"): {**WHY, "name": "Example", "category": "other", "amount_micro": 5, "currency": "USD", "period_start": DAY, "period_end": DAY,
                                "basis": "NOT_SHARED_YET", "source_ref": "example", "example": True},
    ("POST", "/supplier-invoices"): {"provider_id": "openai", "invoice_id": "I-1", "revision": 1, "currency": "USD", "period_start": DAY, "period_end": DAY,
                                     "example": True, "lines": [{"line_id": "1", "meter": "requests", "amount": "1"}]},
    ("POST", "/supplier-invoices/compare"): {"provider_id": "openai", "invoice_id": "I-1"},
    ("POST", "/billing-cases/{case_id}"): {**NAMED, "outcome": "EXPLAINED"},
    ("POST", "/second-person"): {**NAMED, "kind": "CREDIT_PRICE", "ref": "1", "outcome": "APPROVED"},
    ("POST", "/prices"): {**NAMED, "expected_version": 0, "credit_price_micropaisa": 1, "charges": CHARGES},
    ("POST", "/plans/{plan_id}/terms"): {**NAMED, "status": "EXAMPLE", "expected_version": 0, "terms": {"credits_month_microcredits": 1, "credits_year_microcredits": 1}},
    ("POST", "/clients/{tenant_id}/subscription"): {**WHY, "plan_id": "m45cx-plan", "billing_period": "month"},
    ("POST", "/clients/{tenant_id}/work-exception"): {**WHY, "valid_until": f"{date.today() + timedelta(days=5)}T00:00:00Z"},
    ("POST", "/clients/{tenant_id}/work-exception/withdraw"): WHY,
    ("POST", "/clients/{tenant_id}/subscription/plan"): {**WHY, "plan_id": "m45cx-plan", "billing_period": "month", "when": "now", "expected_version": 0},
    ("POST", "/clients/{tenant_id}/subscription/action"): {**WHY, "action": "suspend", "expected_version": 0},
    ("POST", "/clients/{tenant_id}/subscription/add-ons"): {**WHY, "add_on_id": "more", "expected_version": 0},
    ("POST", "/clients/{tenant_id}/credits/give"): {**WHY, "microcredits": 1, "kind": "manual"},
    ("POST", "/clients/{tenant_id}/credits/correct"): {**WHY, "microcredits": 1},
    ("POST", "/clients/{tenant_id}/credits/{hold_id}/refund"): {**WHY, "microcredits": 1},
    ("POST", "/clients/{tenant_id}/credits/{hold_id}/release"): WHY,
    ("PUT", "/clients/{tenant_id}/brand-limits/{brand_id}"): {**WHY, "month_microcredits": 1, "expected_version": 0},
    ("PUT", "/clients/{tenant_id}/invoices/{invoice_id}/tax"): {"tax_note": "example"},
    ("POST", "/clients/{tenant_id}/invoices/{invoice_id}/issue"): None,
    ("POST", "/clients/{tenant_id}/invoices/{invoice_id}/discard"): WHY,
    ("POST", "/clients/{tenant_id}/invoices/{invoice_id}/credit-note"): {**WHY, "net_paisa": 1},
    ("POST", "/clients/{tenant_id}/invoices/{invoice_id}/payment"): None,
    ("POST", "/clients/{tenant_id}/invoices/{invoice_id}/payment/answer"): {"answer": "payment.succeeded"},
    ("POST", "/clients/{tenant_id}/deletion/{request_id}"): {**WHY, "approve": True},
    ("POST", "/clients/{tenant_id}/deletion/{request_id}/carry-out"): {"confirm": A},
    ("POST", "/clients/{tenant_id}/deletion/{request_id}/files-lost"): NAMED,
    ("POST", "/clients/{tenant_id}/legal-holds"): NAMED,
    ("POST", "/applications/{request_id}"): {**NAMED, "approve": False},
    ("POST", "/messages/{tenant_id}/{target_id}"): {**NAMED, "outcome": "allow"},
}


def test_every_address_of_the_operator_refuses_everybody_else(c, world):
    seen, done = set(), 0
    for path, ops in c.app.openapi()["paths"].items():
        if not path.startswith(X):
            continue
        for method in ops:
            key = (method.upper(), path.removeprefix(X))
            assert key[0] == "GET" or key in BODY, f"a new address without a test of its refusals: {key}"
            seen.add(key)
            url = path.replace(T, A).replace("{plan_id}", "m45cx-plan")
            for name in ("request_id", "case_id", "hold_id", "invoice_id", "target_id"):
                url = url.replace("{" + name + "}", U)
            body = {} if key[0] == "GET" else {"json": BODY[key]}
            for who in (f"{A}:admin", f"{A}:author", f"{A}:viewer", f"{B}:admin", "bot"):
                r = c.request(key[0], url, headers=H(who), **body)
                assert r.status_code == 403, (key, who, r.status_code, r.text[:200])
                done += 1
            assert c.request(key[0], url, **body).status_code == 401, key
    assert set(BODY) <= seen and done >= 5 * 40
    assert sub(c, A) is None and wallet(c, A) == (None, None, None)  # nothing of all this left a trace


def test_a_clients_own_pages_show_only_its_own(c, world):
    for url in ("/my-plan", "/my-plan/brand-limits", "/my-plan/invoices", "/my-data", "/my-data/support-log"):
        no(c.get(MY + url, headers=H("padmin")), 403, "CLIENT_ONLY")
        assert c.get(MY + url).status_code == 401
        ok(c.get(MY + url, headers=H(f"{A}:admin")))
        if url not in ("/my-plan", "/my-plan/brand-limits"):
            for who in ("viewer", "author"):  # documents and data belong to the client's administrator
                no(c.get(MY + url, headers=H(f"{A}:{who}")), 403, "CLIENT_ADMIN_REQUIRED")
    for who in ("viewer", "author"):
        assert ok(c.get(f"{MY}/my-plan", headers=H(f"{A}:{who}")))["sees_documents"] is False
        assert ok(c.get(f"{MY}/my-plan/brand-limits", headers=H(f"{A}:{who}")))["may_change"] is False
        no(c.put(f"{MY}/my-plan/brand-limits/{A}-one", headers=H(f"{A}:{who}"), json={**WHY, "month_microcredits": 1, "expected_version": 0}), 403, "FORBIDDEN")
        no(c.post(f"{MY}/my-data/export", headers=H(f"{A}:{who}"), json={}), 403, "CLIENT_ADMIN_REQUIRED")
        no(c.post(f"{MY}/my-data/deletion", headers=H(f"{A}:{who}"), json=WHY), 403, "CLIENT_ADMIN_REQUIRED")


# ---- a client's credits from the start to the end ------------------------------------------------------------------------------------
def test_a_piece_holds_its_credits_and_gives_them_back_or_uses_them(c, world, db):
    s = ok(c.post(f"{X}/clients/{A}/subscription", headers=H("padmin"), json={**WHY, "plan_id": "m45cx-plan", "billing_period": "month"}), 201)["subscription"]
    assert s["state"] == "active" and wallet(c, A) == (60 * M, 0, 0)
    no(c.post(f"{X}/clients/{A}/subscription", headers=H("padmin"), json={**WHY, "plan_id": "m45cx-plan", "billing_period": "month"}), 409, "SUBSCRIPTION_EXISTS")
    run = queue(c, world, A)
    assert wallet(c, A) == (57 * M, 3 * M, 0)
    hold = ok(c.get(f"{X}/clients/{A}/credits", headers=H("padmin")))["holds"][0]
    no(c.post(f"{X}/clients/{A}/credits/{hold['reservation_id']}/release", headers=H("padmin"), json=WHY), 409, "WORK_GOES_ON")
    no(c.post(f"{X}/clients/{B}/credits/{hold['reservation_id']}/release", headers=H("padmin"), json=WHY), 404, "NOT_FOUND")
    finish(db, A, run, "failed", "PROVIDER_FAILED")
    assert wallet(c, A) == (60 * M, 0, 0)  # a piece that was not delivered costs nothing
    run = queue(c, world, A)
    finish(db, A, run, "succeeded")
    assert wallet(c, A) == (57 * M, 0, 3 * M)
    hold = next(h for h in ok(c.get(f"{X}/clients/{A}/credits", headers=H("padmin")))["holds"] if h["state"] == "SETTLED")
    url, key = f"{X}/clients/{A}/credits/{hold['reservation_id']}/refund", H("padmin")
    ok(c.post(url, headers=key, json={**WHY, "microcredits": 2 * M}))
    ok(c.post(url, headers=key, json={**WHY, "microcredits": 2 * M}))  # the same click again
    assert wallet(c, A) == (59 * M, 0, 1 * M)
    no(c.post(url, headers=H("padmin"), json={**WHY, "microcredits": 2 * M}), 409, "REFUND_TOO_LARGE")
    assert c.post(url, headers={"Authorization": f"Bearer {TOK['padmin']}"}, json={**WHY, "microcredits": 1}).status_code == 400  # no key
    assert wallet(c, B) == (None, None, None)
    mine = ok(c.get(f"{MY}/my-plan", headers=H(f"{A}:viewer")))
    assert (mine["credits"]["available_microcredits"], mine["subscription"]["price_paisa"], mine["credit_price"]) == (59 * M, None, None)
    whole = ok(c.get(f"{MY}/my-plan", headers=H(f"{A}:admin")))
    assert mine["own_brands_only"] and not whole["own_brands_only"]
    assert {e["brand_id"] for e in mine["credits"]["entries"]} == {f"{A}-one"} and None in {e["brand_id"] for e in whole["credits"]["entries"]}
    said = json.dumps(ok(c.get(f"{MY}/my-plan", headers=H(f"{A}:admin")))).lower()
    assert not [w for w in ("basis", "spread", "margin", "supplier", "usd", B) if w in said]


def test_a_person_with_chosen_brands_reads_only_their_pieces_and_no_total_of_the_client(c, world):
    team = f"{MY}/clients/{A}/team"
    ok(c.post(f"{MY}/clients/{A}/brands", headers=H(f"{A}:admin"), json={"brand_id": f"{A}-two", "name": "Two"}), 201)
    ok(c.post(team, headers=H(f"{A}:admin"), json={"actor_id": f"{A}-pat", "display_name": "Pat", "roles": ["brand_editor", "publisher"], "choose_access": True}), 201)
    no(c.get(f"{MY}/my-plan", headers=H(f"{A}:pat")), 403, "ACCESS_NONE")

    def give(*brands: str) -> dict:
        v = ok(c.get(f"{team}/{A}-pat/access", headers=H(f"{A}:admin")))["version"]
        ok(c.put(f"{team}/{A}-pat/access", headers=H(f"{A}:admin"), json={"expected_version": v, "reason": "agreed with the client",
                                                                            "grants": [{"brand_id": b, "role": "editor"} for b in brands]}))
        return ok(c.get(f"{MY}/my-plan", headers=H(f"{A}:pat")))

    before = wallet(c, A)
    for brands, seen in ((("two",), set()), (("one",), {f"{A}-one"}), (("one", "two"), {f"{A}-one"})):
        got = give(*(f"{A}-{b}" for b in brands))
        w = got["credits"]
        assert w["exists"] and got["own_brands_only"] and {e["brand_id"] for e in w["entries"]} == {h["used_by_brand_id"] for h in w["holds"]} == seen, brands
        assert {w[k] for k in ("available_microcredits", "held_microcredits", "used_microcredits", "used_this_period_microcredits")} == {None}
        assert not got["sees_documents"] and got["credit_price"] is None and {x["in_use"] for x in got["limits"]} == {None}
        assert got["subscription"]["works"] and got["subscription"]["charges"]["whatsapp"] == 3 * M  # what a piece needs is known before a start
        no(c.get(f"{MY}/my-plan/invoices", headers=H(f"{A}:pat")), 403, "CLIENT_ADMIN_REQUIRED")
    # /credits: the client's wallet, not test credits; the entries of the asked brand, and no total of the client
    names = ("granted_microcredits", "available_microcredits", "reserved_microcredits", "consumed_microcredits")
    for brand in ("one", "two"):
        at = {"params": {"brand_id": f"{A}-{brand}"}}
        whole, own = (ok(c.get(f"{MY}/credits/wallet", headers=H(f"{A}:{who}"), **at)) for who in ("admin", "pat"))
        assert whole["wallet_of"] == own["wallet_of"] == "client" and whole["wallet_exists"] and own["wallet_exists"]
        assert (whole["available_microcredits"], whole["reserved_microcredits"], whole["consumed_microcredits"]) == before
        assert {own[k] for k in names} == {None} and own["work"] == whole["work"]
        whole, own = (ok(c.get(f"{MY}/credits/reconciliation", headers=H(f"{A}:{who}"), **at)) for who in ("admin", "pat"))
        assert whole["state"] == "BALANCED" and whole["sums"] and (own["state"], own["sums"], own["discrepancies"]) == ("NOT_SHOWN", {}, [])
        lines = [ok(c.get(f"{MY}/credits/ledger", headers=H(f"{A}:{who}"), **at))["items"] for who in ("admin", "pat")]
        assert lines[0] == lines[1] and bool(lines[1]) == (brand == "one")
    give(f"{A}-two")
    for path in ("wallet", "reconciliation", "ledger", "price-book"):
        assert c.get(f"{MY}/credits/{path}", headers=H(f"{A}:pat"), params={"brand_id": f"{A}-one"}).status_code in (403, 404), path
    assert wallet(c, A) == before  # reading changed nothing


def test_a_person_with_chosen_brands_holds_credits_of_the_client_and_one_property_opens_none(c, world, admin_engine):
    """After the test above: the person exists. A run writes the wallet of the client, never test credits."""
    team, one, two = f"{MY}/clients/{A}/team", f"{A}-one", f"{A}-two"
    names = ("granted_microcredits", "available_microcredits", "reserved_microcredits", "consumed_microcredits")

    def give(*grants: dict) -> None:
        v = ok(c.get(f"{team}/{A}-pat/access", headers=H(f"{A}:admin")))["version"]
        ok(c.put(f"{team}/{A}-pat/access", headers=H(f"{A}:admin"), json={"expected_version": v, "reason": "agreed with the client", "grants": list(grants)}))

    def run(who: str, brand: str, *ops: dict, header: str | None = None):
        return c.post(f"{MY}/credits/runs", headers={**H(f"{A}:{who}"), **({"X-BN-Brand": header} if header else {})}, json={"brand_id": brand, "operations": list(ops)})

    def balances(v: Any) -> list[Any]:
        if isinstance(v, dict):
            return [x for k, x in v.items() if k in names] + [y for x in v.values() for y in balances(x)]
        return [y for x in v for y in balances(x)] if isinstance(v, list) else []

    give({"brand_id": one, "role": "editor"}, {"brand_id": two, "role": "editor"})
    free, held, used = before = wallet(c, A)
    hold = {"op": "reserve", "op_key": "pat-print", "unit": "picture", "quantity": 2}
    no(run("pat", one, hold), 422, "BRAND_REQUIRED")  # two brands are open: the page names the one it shows
    no(run("pat", two, hold, header=one), 403, "SCOPE_DENIED")
    assert wallet(c, A) == before
    got = ok(run("pat", one, hold, header=one), 202)
    assert got["wallet_of"] == "client" and [x["decision"] for x in got["ledger_results"] if x["op_key"] == "pat-print"] == ["RESERVED"], got
    assert wallet(c, A) == (free - 4 * M, held + 4 * M, used)
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM credit_wallets WHERE tenant_id=:t AND brand_id IS NOT NULL"), {"t": A}).scalar_one() == 0
    # the record keeps the balances; the person of chosen brands is not told, somebody of the whole client is
    at = f"{MY}/brain/executions/{got['execution_id']}"
    mine, whole = (ok(c.get(at, headers={**H(f"{A}:{who}"), "X-BN-Brand": one})) for who in ("pat", "admin"))
    assert balances(whole) and None not in balances(whole) and set(balances(mine)) == {None}
    assert got["reconciliation_state"] is None and {k: x for k, x in mine["result"].items() if k.startswith("reconciliation")} == {"reconciliation_after": None}
    listed = {who: next(x for x in ok(c.get(f"{MY}/credits/runs", headers=H(f"{A}:{who}"), params={"brand_id": one}))["items"] if x["execution_id"] == got["execution_id"])
              for who in ("pat", "admin")}
    assert listed["pat"]["reconciliation_state"] is None and listed["admin"]["reconciliation_state"] == "BALANCED"
    # not needed: a second person says so too, and everything comes back
    back = ok(run("pat", one, {"op": "release", "op_key": "pat-print.end", "reservation_op_key": "pat-print"}, header=one), 202)
    assert wallet(c, A) == (free - 4 * M, held + 4 * M, used)  # nothing before the second person
    a = next(x for x in ok(c.get(f"{MY}/approvals", headers=H(f"{A}:approver")))["items"] if x["approval_id"] == back["approval_id"])
    ok(c.post(f"{MY}/approvals/{a['approval_id']}/decision", headers=H(f"{A}:approver"), json={"decision": "approve", "asset_hash": a["asset_hash"], "note": "an example"}))
    assert wallet(c, A) == before
    # access to one property of the brand opens none of its credits; the editor of the brand still reads
    reads = ("wallet", "ledger", "reconciliation")
    for path in reads:
        ok(c.get(f"{MY}/credits/{path}", headers=H(f"{A}:pat"), params={"brand_id": one}))
    ok(c.post(team, headers=H(f"{A}:admin"), json={"actor_id": f"{A}-kim", "display_name": "Kim", "roles": ["sandbox_approver"], "choose_access": True}), 201)
    for grant, code in (({"brand_id": one, "role": "approver"}, 200), ({"brand_id": one, "property_id": f"{A}-prop", "role": "approver"}, 403)):
        v = ok(c.get(f"{team}/{A}-kim/access", headers=H(f"{A}:admin")))["version"]
        ok(c.put(f"{team}/{A}-kim/access", headers=H(f"{A}:admin"), json={"expected_version": v, "reason": "agreed with the client", "grants": [grant]}))
        for path in reads:
            r = c.get(f"{MY}/credits/{path}", headers=H(f"{A}:kim"), params={"brand_id": one})
            assert r.status_code == code and (code == 200 or r.json()["error_code"] == "SCOPE_DENIED"), (path, r.text)
    give({"brand_id": two, "role": "editor"})


def test_the_stored_grant_of_a_person_names_its_brands_its_end_and_what_happens_with_later_brands(c, world, db, admin_engine):
    from brain_nexus.core import rc4_projection as rp

    ok(c.post(f"{MY}/clients/{B}/team", headers=H(f"{B}:admin"), json={"actor_id": f"{B}-lee", "display_name": "Lee", "roles": ["brand_editor"], "choose_access": True}), 201)
    with admin_engine.begin() as conn:  # people sign in with a stored grant; the test keys of this module have none
        for who, brand in ((f"{B}-lee", None), (f"{B}-alone", f"{B}-one")):
            user = conn.execute(text("INSERT INTO users (issuer, subject) VALUES ('m45cx-test', :s) RETURNING user_id"), {"s": who}).scalar_one()
            conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, human, created_by) VALUES"
                              " (:u, :t, :b, :a, ARRAY['brand_editor'], 'internal', true, 'm45-test')"), {"u": user, "t": B, "b": brand, "a": who})

    def stored(who: str) -> tuple[dict, dict]:
        with db.scoped(B) as conn:
            rec = next(r for r in rp.records(conn, B, None, "K22", limit=100) if r["fields"]["payload"]["principal_ref"]["actor_id"] == who)
        return rec["fields"]["payload"], rec["not_known"]

    has, unknown = stored(f"{B}-lee")
    assert has["brand_ids"] == [] and has["future_brands"] is False and has["expires_at"] is None and "no end date" in unknown["expires_at"]
    team, end = f"{MY}/clients/{B}/team/{B}-lee/access", (date.today() + timedelta(days=30)).isoformat() + "T00:00:00+00:00"
    ok(c.put(team, headers=H(f"{B}:admin"), json={
        "expected_version": ok(c.get(team, headers=H(f"{B}:admin")))["version"], "reason": "agreed with the client", "access_expires_at": end,
        "include_new_brands": True, "include_role": "viewer", "grants": [{"brand_id": f"{B}-one", "role": "editor"}]}))
    has, unknown = stored(f"{B}-lee")
    assert has["brand_ids"] == [f"{B}-one"] and has["future_brands"] is True and has["expires_at"].startswith(end[:10])
    assert has["future_policy_ref"].startswith(f"team-entry:{B}-lee@v") and not {"expires_at", "future_policy_ref"} & set(unknown)
    has, unknown = stored(f"{B}-alone")  # in no team list: said, not guessed
    assert has["brand_ids"] == [f"{B}-one"] and has["future_brands"] is False and "not in the client's team list" in unknown["future_policy_ref"]


def test_a_piece_whose_words_a_person_edits_is_paid_once_and_a_stopped_one_is_given_back(c, world, db, settings):
    """The edited version replaces the first one (Mission 45, CONTROL): it goes on with the same reservation, by hand and from an automation."""
    who = f"{A}:editor"  # of the brand, not of one property: the automation works for another one

    def begin(day: int, topic: str) -> str:
        run = ok(c.post("/sandbox/v1/production/runs", headers=H(who), json={
            "brand_id": f"{A}-one", "property_id": f"{A}-prop", "pipeline": "whatsapp", "topic": topic,
            "planned_date": (date.today() + timedelta(days=day)).isoformat()}), 202)
        assert run["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"]) for s in run["stages"] if s["status"] not in ("PASS", "WAITING")]
        return f"pr-{run['run_id']}"

    def edit(cid: str, version: int, title: str) -> int:
        """Taken over by a person and edited; the number of the takeover."""
        fence = ok(c.post(f"{MY}/work/pieces/{cid}/take", headers=H(who), json={"expected_version": version, "reason": "the wording needs a person"}))["fence"]
        ok(c.post(f"{MY}/work/pieces/{cid}/edit", headers=H(who), json={
            "fence": fence, "expected_version": version, "title": title, "text": "Write the plan down before you begin.", "call_to_action": "Save this note.",
            "note": "made it shorter"}))
        return fence

    def back(cid: str, fence: int, outcome: str) -> None:
        ok(c.post(f"{MY}/work/pieces/{cid}/hand-back", headers=H(who), json={"fence": fence, "outcome": outcome, "note": "read it to the end"}))

    def approve(cid: str) -> None:
        it = ok(c.get(f"{MY}/content/items/{cid}", headers=H(who)))
        got = ok(c.post(f"{MY}/content/items/{cid}/approve", headers=H(f"{A}:approver"), json={
            "asset_hash": it["approval"]["asset_hash"], "content_version": it["approval"]["content_version"], "expected_version": it["versions_count"]}))
        assert got["approval_decision"] == "GO"

    free, held, used = wallet(c, A)
    assert held == 0
    cid = begin(120, "Leverage limits for forex beginners")
    assert wallet(c, A) == (free - 3 * M, 3 * M, used)
    back(cid, edit(cid, 1, "A calmer title"), "go_on")
    back(cid, edit(cid, 2, "An even calmer title"), "go_on")
    assert wallet(c, A) == (free - 3 * M, 3 * M, used)  # two edits: still one reservation, neither given back nor doubled
    approve(cid)
    assert wallet(c, A) == (free - 3 * M, 0, used + 3 * M)
    edited = cid

    cid = begin(121, "Stop loss placement for forex beginners")
    stopped = cid
    back(cid, edit(cid, 1, "A calmer title"), "stop")
    assert wallet(c, A) == (free - 3 * M, 0, used + 3 * M)  # stopped by a person: given back

    with db.scoped(A) as conn:  # what the first version cost was spent on the piece that the edited version became
        got = Orders._pieces(conn, A, [edited[3:], stopped[3:]])
    assert (got[edited[3:]]["delivered"], got[edited[3:]]["title"]) == (True, "An even calmer title") and got[stopped[3:]]["delivered"] is False

    run = queue(c, world, A)
    runner = Principal(actor_id=f"automation-runner:{A}-one", roles=RUNNER_ROLES, human=False, scope=Scope(tenant_id=A, brand_id=f"{A}-one", property_id=None))
    with runner_executor(c.app.state.sandbox, c.app, runner, "m45cx") as ex:
        made = AutomationStore(db, settings).execute(runner, A, run["run_id"], ex)
    assert made["status"] == "awaiting_approval", (made["status"], made["error_code"])
    cid = f"ar-{run['run_id']}"
    back(cid, edit(cid, 1, "The title of a person"), "go_on")
    assert wallet(c, A) == (free - 6 * M, 3 * M, used + 3 * M)  # the run of the automation ended, the piece did not
    approve(cid)
    assert wallet(c, A) == (free - 6 * M, 0, used + 6 * M)


def test_a_piece_started_by_hand_pays_too_and_a_suspended_client_starts_nothing(c, world, db, admin_engine):
    def start(cid, pipeline="whatsapp", key=None, **more):
        return c.post("/sandbox/v1/production/runs", headers={**H(f"{cid}:author"), **({"Idempotency-Key": key} if key else {})}, json={
            "brand_id": f"{cid}-one", "property_id": f"{cid}-prop", "pipeline": pipeline, "planned_date": (date.today() + timedelta(days=90)).isoformat(),
            **more})

    def runs(cid) -> int:
        with admin_engine.connect() as conn:
            return conn.execute(text("SELECT count(*) FROM brain_executions WHERE tenant_id=:t"), {"t": cid}).scalar_one()

    def decide(run: dict, decision: str) -> None:
        aid = run["waiting_for"]["approval_id"]
        with admin_engine.connect() as conn:
            sha = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=CAST(:a AS uuid)"), {"a": aid}).scalar_one()
        ok(c.post(f"/sandbox/v1/approvals/{aid}/decision", headers={**H(f"{A}:approver"), "Idempotency-Key": f"dec-{uuid.uuid4()}"},
                  json={"decision": decision, "asset_hash": sha, "note": "test"}))

    free, _, used = wallet(c, A)
    key = f"m45cx-{uuid.uuid4()}"
    made = ok(start(A, key=key), 202)
    assert made["run_status"] == "AWAITING_APPROVAL", made["run_status"]
    assert wallet(c, A) == (free - 3 * M, 3 * M, used)  # held until a person has decided
    assert ok(start(A, key=key), 200)["run_id"] == made["run_id"] and wallet(c, A) == (free - 3 * M, 3 * M, used)  # asked again: one piece
    decide(made, "approve")
    assert wallet(c, A) == (free - 3 * M, 0, used + 3 * M)  # approved: used, once, also when the piece goes on afterwards
    ok(c.post(f"/sandbox/v1/production/runs/{made['run_id']}/advance", headers=H(f"{A}:author"), json={}))
    assert wallet(c, A) == (free - 3 * M, 0, used + 3 * M)
    stopped = ok(start(A), 202)  # the same subject again: held before anything is made, so nothing is used
    assert stopped["run_status"] == "COMPLETED_WITH_HOLDS" and wallet(c, A) == (free - 3 * M, 0, used + 3 * M), stopped["run_status"]
    other = ok(start(A, topic="Position sizing basics for forex beginners", slot_local="15:00"), 202)
    assert other["run_status"] == "AWAITING_APPROVAL", [(s["name"], s["status"], s.get("error")) for s in other["stages"] if s["status"] not in ("PASS", "WAITING")]
    assert wallet(c, A) == (free - 6 * M, 3 * M, used + 3 * M)
    decide(other, "reject")
    assert wallet(c, A) == (free - 3 * M, 0, used + 3 * M)  # rejected: given back
    n = runs(A)
    no(start(A, "carousel"), 403, "PLAN_KIND_NOT_INCLUDED")
    act(c, A, "suspend")
    no(start(A), 403, "SUBSCRIPTION_SUSPENDED")
    r = c.post(f"/sandbox/v1/automations/{world[A]}/runs", headers=H(f"{A}:editor"), json={"trigger": "manual"})
    no(r, 403, "SUBSCRIPTION_SUSPENDED")
    assert runs(A) == n and wallet(c, A) == (free - 3 * M, 0, used + 3 * M)
    assert start(B).status_code == 202 and wallet(c, B) == (None, None, None)  # another client works on under its recorded exception
    act(c, A, "restore")
    act(c, A, "end_now")
    no(start(A), 403, "SUBSCRIPTION_ENDED")
    assert ok(c.get(f"{MY}/my-plan", headers=H(f"{A}:admin")))["subscription"]["state"] == "expired"  # what was made stays readable
    act(c, A, "go_on")
    assert start(A).status_code == 202


# ---- events of a payment gateway ---------------------------------------------------------------------------------------------------------
def test_the_address_for_payments_is_closed_and_then_takes_only_signed_events(c, world, monkeypatch, db):
    ok(c.post(f"{X}/clients/{B}/subscription", headers=H("padmin"), json={**WHY, "plan_id": "m45cx-plan", "billing_period": "month", "payment_needed": True}), 201)
    no(c.post(f"/sandbox/v1/automations/{world[B]}/runs", headers=H(f"{B}:editor"), json={"trigger": "manual"}), 403, "SUBSCRIPTION_NOT_STARTED")
    inv = ok(c.get(f"{X}/clients/{B}/invoices", headers=H("padmin")))["items"][0]
    assert ok(c.get(f"{MY}/my-plan/invoices", headers=H(f"{B}:admin")))["items"] == []  # a draft is not shown to the client
    no(c.get(f"{MY}/my-plan/invoices/{inv['invoice_id']}", headers=H(f"{B}:admin")), 404, "NOT_FOUND")
    inv = ok(c.post(f"{X}/clients/{B}/invoices/{inv['invoice_id']}/issue", headers=H("padmin")))["items"][0]
    assert inv["simulated"] and inv["tax_paisa"] is None and inv["payment"] == "open"  # nobody decided a tax: none is invented
    no(c.get(f"{MY}/my-plan/invoices/{inv['invoice_id']}", headers=H(f"{A}:admin")), 404, "NOT_FOUND")
    ok(c.get(f"{MY}/my-plan/invoices/{inv['invoice_id']}", headers=H(f"{B}:admin")))
    ok(c.post(f"{X}/clients/{B}/invoices/{inv['invoice_id']}/payment", headers=H("padmin")), 201)
    with db.scoped(B) as conn:
        ref = conn.execute(text("SELECT gateway_ref FROM payment_intents WHERE tenant_id=:t"), {"t": B}).scalar_one()
    gate, url = StandInGateway(SECRET), f"{MY}/payments/webhook/stand-in/{B}"

    def send(body: bytes, signature: str | None, to=url):
        return c.post(to, content=body, headers={"BN-Payment-Signature": signature} if signature else {})

    now = time.time()
    event = gate.event("payment.succeeded", ref, inv["amount_due_paisa"], "INR", now)
    no(send(event, gate.sign(event, now)), 404, "NOT_FOUND")  # switched off
    monkeypatch.setenv("BN_PAYMENTS_ENABLED", "1")
    no(send(event, gate.sign(event, now), f"{MY}/payments/webhook/other/{B}"), 404, "NOT_FOUND")
    with monkeypatch.context() as mp:
        mp.delenv(SECRET_ENV)
        no(send(event, gate.sign(event, now)), 503, "WEBHOOK_SECRET_NOT_CONFIGURED")
    for signature in (None, "t=1,v1=00", StandInGateway("k" * 40).sign(event, now), gate.sign(event, now - 3600)):
        no(send(event, signature), 401, "SIGNATURE_INVALID")
    less = gate.event("payment.succeeded", ref, inv["amount_due_paisa"] - 1, "INR", now)
    assert ok(send(less, gate.sign(less, now))) == {"outcome": "AMOUNT_DIFFERS", "acted": False}
    assert sub(c, B)["state"] == "draft" and wallet(c, B)[0] in (None, 0)
    card = event.replace(b'"payment": {', b'"payment": {"card_number": "0", ')
    no(send(card, gate.sign(card, now)), 400, "CARD_DATA_REFUSED")
    assert ok(send(event, gate.sign(event, now))) == {"outcome": "ACCEPTED", "acted": True}
    assert sub(c, B)["state"] == "active" and wallet(c, B) == (60 * M, 0, 0)
    assert ok(send(event, gate.sign(event, now))) == {"outcome": "DUPLICATE", "acted": False}
    assert wallet(c, B) == (60 * M, 0, 0)
    assert ok(c.get(f"{MY}/my-plan/invoices", headers=H(f"{B}:admin")))["items"][0]["payment"] == "paid"


# ---- an application to become a client ------------------------------------------------------------------------------------------------------
def application(tag: str, **over) -> dict:
    return {"company": f"Example Works {tag}", "contact_name": "Example Person", "contact_email": f"{tag}@example.com", "brand_name": f"Brand {tag}",
            "about": "An invented company for this test.", "language": "en", "timezone": "UTC", "platforms": ["instagram"], "words_to_use": ["clear"],
            "words_to_avoid": ["guaranteed"], "proof": "We answer from the address of the account.", "agreed": True, **over}


def test_somebody_applies_and_only_a_person_makes_a_client_of_it(c, world, monkeypatch, admin_engine):
    monkeypatch.delenv("BN_SELF_SERVICE_SIGNUP", raising=False)
    assert ok(c.get(f"{MY}/sign-up")) == {"open": False, "plans": []}
    no(c.post(f"{MY}/sign-up", json=application("closed")), 404, "NOT_FOUND")
    monkeypatch.setenv("BN_SELF_SERVICE_SIGNUP", "1")
    offer = next(p for p in ok(c.get(f"{MY}/sign-up"))["plans"] if p["plan_id"] == "m45cx-plan")
    assert offer["price_month_paisa"] is None  # an example price is not shown as a price
    no(c.post(f"{MY}/sign-up", json=application("no", agreed=False)), 422, "AGREEMENT_NEEDED")
    one, two = (ok(c.post(f"{MY}/sign-up", json=application(t)), 201) for t in ("first", "second"))
    no(c.post(f"{MY}/sign-up", json=application("first")), 409, "APPLICATION_EXISTS")
    no(c.post(f"{MY}/sign-up/state", json={"request_id": one["request_id"], "secret": two["secret"]}), 404, "NOT_FOUND")
    assert ok(c.post(f"{MY}/sign-up/state", json={"request_id": one["request_id"], "secret": one["secret"]}))["state"] == "waiting"
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM tenants WHERE tenant_id LIKE 'example-works%'")).scalar_one() == 0  # nothing was made
    url = f"{X}/applications/{one['request_id']}"
    item = next(i for i in ok(c.get(f"{X}/applications", headers=H("padmin")))["items"] if i["request_id"] == one["request_id"])
    yes = {**NAMED, "approve": True, "client_id": item["suggested_client_id"]}
    no(c.post(url, headers=H("padmin"), json=yes), 422, "PROOF_NEEDED")
    done = ok(c.post(url, headers=H("padmin"), json={**yes, "accounts_proved": True}))
    assert done["invitation"]["client_id"] == yes["client_id"] and done["invitation"]["token"]
    no(c.post(url, headers=H("padmin"), json={**yes, "accounts_proved": True}), 409, "ALREADY_DECIDED")
    new = ok(c.get(f"/sandbox/v1/clients/{yes['client_id']}", headers=H("padmin")))
    assert new["status"] == "onboarding"
    with admin_engine.connect() as conn:
        voice = conn.execute(text("SELECT settings->>'brand_voice' FROM brands WHERE tenant_id=:t"), {"t": yes["client_id"]}).scalar_one()
        assert voice == "Use these words: clear. Never use: guaranteed."
        listed = conn.execute(text("SELECT settings->'words' FROM brands WHERE tenant_id=:t"), {"t": yes["client_id"]}).scalar_one()
        assert listed == [{"word": "guaranteed", "use": "never"}, {"word": "clear", "use": "write"}]
        assert conn.execute(text("SELECT count(*) FROM credit_wallets WHERE tenant_id=:t"), {"t": yes["client_id"]}).scalar_one() == 0
    ok(c.post(f"{X}/applications/{two['request_id']}", headers=H("padmin"), json={**NAMED, "approve": False}))
    with admin_engine.connect() as conn:  # who was refused is forgotten
        assert conn.execute(text("SELECT contact_name, contact_email FROM signup_requests WHERE request_id=CAST(:r AS uuid)"), {"r": two["request_id"]}).one() == (None, None)
    look = ok(c.post(f"{MY}/sign-up/state", json={"request_id": two["request_id"], "secret": two["secret"]}))
    assert (look["state"], look["reason"]) == ("refused", NAMED["reason"])


# ---- a client's data ----------------------------------------------------------------------------------------------------------------------------
def test_a_client_takes_its_data_along_without_secrets_or_costs(c, world, admin_engine):
    r = c.post(f"{MY}/my-data/export", headers=H(f"{A}:admin"), json={"with_files": True})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip", r.text[:300]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert set(manifest["files"]) == set(z.namelist()) - {"manifest.json"} and manifest["client"] == A
        rows = {n: json.loads(z.read(n)) for n in z.namelist() if n.endswith(".json") and n != "manifest.json"}
        everything = b"".join(z.read(n) for n in z.namelist() if n.endswith(".json")).decode()
    assert {b["brand_id"] for b in rows["data/brands.json"]} == {f"{A}-one", f"{A}-two"} and rows["data/automations.json"] and rows["data/memory.json"]
    assert rows["data/credits.json"] and "vault://" not in everything and f"{B}-one" not in everything and "microcredits_cost" not in everything
    last = ok(c.get(f"{MY}/my-data", headers=H(f"{A}:admin")))["requests"][0]
    assert (last["kind"], last["state"]) == ("EXPORT", "done") and last["result"]["sha256"] == r.headers["x-content-sha256"]
    log = ok(c.get(f"{MY}/my-data/support-log", headers=H(f"{A}:admin")))["items"]
    assert any(not x["read_only"] for x in log)  # what the platform's people changed for this client


def test_a_look_is_no_change_and_many_looks_never_hide_a_change(c, world, db, settings):
    from brain_nexus.core.clients import ClientStore
    from brain_nexus.core.commercial.privacy import Privacy

    by = Principal(actor_id="m45cx-padmin", roles=frozenset({"platform_admin"}), human=True, scope=Scope(tenant_id=OP, brand_id=None, property_id=None))
    for what in ("platform.content.media_accessed", "platform.content.viewed", "platform.client_page.read", "client.knowledge.asked"):
        ClientStore(db, settings)._audit_platform_read(by, what, {"client": A})
    log = ok(c.get(f"{MY}/my-data/support-log", headers=H(f"{A}:admin")))
    assert [x["what"] for x in log["items"][:4]] == ["asked your knowledge a question", "read a page of your organization", "content viewed", "opened a file of a piece"]
    assert all(x["read_only"] for x in log["items"][:4]) and log["limit"] == 100
    own = Principal(actor_id=f"{A}-admin", roles=frozenset({"tenant_admin"}), human=True, scope=Scope(tenant_id=A, brand_id=None, property_id=None))
    few = Privacy(db, settings).support_log(own, limit=1)["items"]
    assert [x["read_only"] for x in few] == [True, False]  # the newest look, and the newest change although it is older


def test_every_file_of_the_export_is_named_with_its_licence(c, world, admin_engine):
    """What the client gave is always handed out; material of somebody else only with a licence that is cleared today."""
    import os

    from brain_nexus.media.rights import Provenance
    from brain_nexus.media.store import LocalAssetStore

    store, sha = LocalAssetStore(os.environ["BN_MEDIA_STORE_DIR"]), {}
    for n, (name, source, decision, days) in enumerate((("own", "manual_upload", None, None), ("theirs", "third_party", None, None), ("cleared", "third_party", "CLEARED", 9),
                                                        ("ended", "third_party", "CLEARED", -1), ("taken back", "third_party", "REVOKED", None))):
        prov = Provenance(source=source)
        png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes([0, 0, 0, 1 + n, 0, 0, 0, 1, 8, 2, 0, 0, 0])
        sha[name], aid = store.put(A, f"{A}-one", png, prov, label=name).sha256, uuid.uuid4()
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))  # one licence has ended since it was cleared
            conn.execute(text("INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, label, source, license_status,"
                              " synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (:a, :t, :b, :s, 'local', 'k', :z,"
                              " 'image/png', :n, :src, 'UNKNOWN', false, CAST(:p AS jsonb), 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
                         {"a": aid, "t": A, "b": f"{A}-one", "s": sha[name], "z": len(png), "n": name, "src": source, "p": prov.model_dump_json()})
            if decision:
                conn.execute(text("INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses, evidence_ref, licensor, expires_at,"
                                  " created_at, reason, decided_by, actor_human) VALUES (:d, :a, :t, :b, :s, :dec, :u, :e, 'Example owner', now() + make_interval(days => :x), now() - interval '20 days', 'example', 'y',"
                                  " true)"), {"d": uuid.uuid4(), "a": aid, "t": A, "b": f"{A}-one", "s": sha[name], "dec": decision, "x": days,
                                              "u": ["whatsapp", "youtube"] if decision == "CLEARED" else [], "e": "vault:rights/1" if decision == "CLEARED" else None})
    for with_files in (True, False):
        r = c.post(f"{MY}/my-data/export", headers=H(f"{A}:admin"), json={"with_files": with_files})
        assert r.status_code == 200, r.text[:300]
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            media, manifest, names = json.loads(z.read("data/media.json")), json.loads(z.read("manifest.json")), set(z.namelist())
        got = {x["label"]: x for x in media if x["label"] in sha}
        assert {k: x["licence_today"]["cleared"] for k, x in got.items()} == {"own": False, "theirs": False, "cleared": True, "ended": False, "taken back": False}
        assert all(x["licence_today"]["why_not"] for k, x in got.items() if k != "cleared") and got["cleared"]["licence_today"]["until"]
        assert {k for k, x in got.items() if x["file"]} == ({"own", "cleared"} if with_files else set())
        assert all(x["file"] in names for x in got.values() if x["file"]) and all(bool(x["file"]) != bool(x["why_not_included"]) for x in got.values())
        assert {x["label"] for x in manifest["files_without_a_cleared_licence"]} >= {"own", "theirs", "ended", "taken back"}
        assert not any(sha[k][:24] in n for n in names for k in ("theirs", "ended", "taken back"))
        if with_files:
            assert "3 of somebody else without a cleared licence" in manifest["media_not_included"]["why"]


def test_a_deletion_needs_another_person_time_and_no_hold_and_then_leaves_nothing(c, world, admin_engine, monkeypatch, tmp_path):
    monkeypatch.setenv(privacy.STORE_ENV, str(tmp_path))
    monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "runs"))
    files = [tmp_path / A / f"{A}-one" / f"{i}.bin" for i in range(3)]
    with admin_engine.begin() as conn:  # one of them is on record
        sha = "ab" * 32
        files[0] = tmp_path / A / f"{A}-one" / "objects" / sha[:2] / sha
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, label, source, license_status,"
                          " synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (:a, :t, :b, :s, 'local', 'k', 1,"
                          " 'image/png', 'kept', 'manual_upload', 'UNKNOWN', false, '{}', 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
                     {"a": uuid.uuid4(), "t": A, "b": f"{A}-one", "s": sha})
    for f in (*files, tmp_path / B / "theirs.bin"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    with admin_engine.begin() as conn:  # and one production of the client wrote into its folder
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        run = conn.execute(text("UPDATE brain_executions SET objective = objective || '{\"kind\": \"production_run_b9c\"}', result = '{\"state\": {\"pass\": {\"n\": 1, \"open\": false}}}' WHERE"
                                " execution_id = (SELECT execution_id FROM brain_executions WHERE tenant_id = :t ORDER BY 1 LIMIT 1) RETURNING execution_id::text"), {"t": A}).scalar_one()
    (tmp_path / "runs" / run).mkdir(parents=True)
    (tmp_path / "runs" / run / "notes.txt").write_text("x")
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")  # the text stays waiting; nobody works on it while it is erased
    library = ("knowledge_entries", "knowledge_entry_versions", "knowledge_feed_jobs", "client_intelligence_items")
    for cid in (A, B):
        ok(c.post(f"/sandbox/v1/clients/{cid}/library", headers=H(f"{cid}:admin"), json={"text": f"The library of {cid}.", "title": "Kept", "ai_use": "allowed"}), 202)

    def left(cid: str) -> dict[str, int]:
        with admin_engine.connect() as conn:
            return {t: conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": cid}).scalar_one()
                    for t in ("automations", "memory_items", "brain_executions", "content_index", "social_accounts", "audit_log", "credit_ledger_entries", *library)}

    def mine(cid: str) -> dict:
        return next(x for x in ok(c.get(f"{X}/client-data", headers=H("padmin")))["items"] if x["tenant_id"] == cid)

    def everything() -> dict[str, dict[str, int]]:
        """Every table a deletion erases, as the rules name them today, counted past row security: client -> table -> rows."""
        with admin_engine.connect() as conn:
            erased = conn.execute(text("SELECT table_name FROM privacy_rules JOIN information_schema.columns c USING (table_name) WHERE rule='ERASE' AND"
                                       " c.table_schema='public' AND c.column_name='tenant_id'")).scalars().all()
            assert len(erased) > 60
            found: dict[str, dict[str, int]] = {A: {}, B: {}}
            for t in erased:
                for cid, n in conn.execute(text(f"SELECT tenant_id, count(*) FROM {t} WHERE tenant_id IN (:a, :b) GROUP BY 1"), {"a": A, "b": B}).all():
                    found[cid][t] = n
        return found

    other = left(B)
    ok(c.post(f"{MY}/my-data/deletion", headers=H(f"{A}:admin"), json=WHY), 201)
    no(c.post(f"{MY}/my-data/deletion", headers=H(f"{A}:admin"), json=WHY), 409, "REQUEST_EXISTS")
    rid = mine(A)["requests"][0]["request_id"]
    no(c.post(f"{MY}/my-data/deletion/{rid}/withdraw", headers=H(f"{B}:admin")), 404, "NOT_FOUND")
    ok(c.post(f"{MY}/my-data/deletion/{rid}/withdraw", headers=H(f"{A}:admin")))
    ok(c.post(f"{MY}/my-data/deletion", headers=H(f"{A}:admin"), json=WHY), 201)
    rid = next(r for r in mine(A)["requests"] if r["state"] == "requested")["request_id"]
    url = f"{X}/clients/{A}/deletion/{rid}"
    no(c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": A}), 409, "NOT_APPROVED")
    no(c.post(f"{X}/clients/{B}/deletion/{rid}", headers=H("padmin"), json={**WHY, "approve": True}), 404, "NOT_FOUND")
    assert c.post(url, headers=H("padmin"), json={**WHY, "approve": True, "waiting_days": 1}).status_code == 422
    ok(c.post(url, headers=H("padmin"), json={**WHY, "approve": True, "waiting_days": 7}))
    ok(c.post(f"{X}/clients/{A}/legal-holds", headers=H("padmin"), json=NAMED), 201)
    codes = {p["code"] for p in ok(c.get(url, headers=H("padmin")))["problems"]}
    assert codes == {"STILL_WAITING", "LEGAL_HOLD", "CLIENT_NOT_ARCHIVED"}
    no(c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": A}), 409, "STILL_WAITING")
    for status in ("suspended", "archived"):
        v = ok(c.get(f"/sandbox/v1/clients/{A}", headers=H("padmin")))["version"]
        ok(c.post(f"{CLIENTS}/{A}/status", headers=H("padmin"), json={"status": status, "reason": "the client leaves", "expected_version": v}))
    with admin_engine.begin() as conn:  # the days pass
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE privacy_requests SET not_before=now() - interval '1 minute' WHERE request_id=CAST(:r AS uuid)"), {"r": rid})
    no(c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": A}), 409, "LEGAL_HOLD")
    ok(c.post(f"{X}/clients/{A}/legal-holds", headers=H("padmin"), json={**NAMED, "lifts": mine(A)["holds"][0]["entry_id"]}), 201)
    no(c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": B}), 422, "CONFIRMATION_DIFFERS")
    before = left(A)
    assert before["automations"] and before["memory_items"] and before["brain_executions"] and before["knowledge_entries"] and before["knowledge_entry_versions"]
    pv = ok(c.get(url, headers=H("padmin")))
    assert pv["problems"] == [] and pv["rows"] > 0 and pv["undecided"] == {}
    full = everything()
    assert pv["tables"] == full[A] and len(full[A]) > 10  # what the deletion sees is what is there
    with admin_engine.begin() as conn:  # a table of a later migration that nobody opened to the deletion: said, not passed over
        conn.execute(text("DROP POLICY privacy_erase_takes ON knowledge_entries"))
    try:
        said = ok(c.get(url, headers=H("padmin")))["problems"]
        assert [x["code"] for x in said] == ["DATA_OUT_OF_REACH"] and "knowledge_entries" in said[0]["text"]
        no(c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": A}), 409, "DATA_OUT_OF_REACH")
        assert everything()[A]["knowledge_entries"] == full[A]["knowledge_entries"]  # refused before the first record
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text(f'SET LOCAL ROLE "{OWNER_ROLE}"'))
            conn.execute(text("DROP POLICY IF EXISTS privacy_erase_sees ON knowledge_entries"))
            assert conn.execute(text("SELECT privacy_reach()")).scalar_one() == 1
    with admin_engine.connect() as conn:  # while the deletion of A runs, as the role it runs as: no record of B can go, whoever names it
        conn.execute(text(f'SET LOCAL ROLE "{OWNER_ROLE}"'))
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', '', true), set_config('app.privacy_erase', 'on', true)"), {"t": A})
        for t in full[B]:
            assert conn.execute(text(f"DELETE FROM {t} WHERE tenant_id=:b"), {"b": B}).rowcount == 0, t
        conn.rollback()
    this = lambda: next(r for r in mine(A)["requests"] if r["request_id"] == rid)  # noqa: E731
    carry = lambda: c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": A})  # noqa: E731

    # tables nobody thought of: one without a rule whose rows the application is not shown, one to be erased that names no client
    with admin_engine.begin() as conn:
        conn.execute(text("CREATE TABLE m45cx_no_rule (tenant_id text)"))
        conn.execute(text("CREATE TABLE m45cx_no_client (x text)"))
        conn.execute(text("INSERT INTO m45cx_no_rule VALUES (:t)"), {"t": A})
        conn.execute(text("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('m45cx_no_client', 'ERASE', 'of this test')"))
    try:
        got = ok(c.get(url, headers=H("padmin")))
        assert {x["code"]: x["text"].rsplit(" ", 1)[-1] for x in got["problems"]} == {"DATA_NOT_CLASSIFIED": "m45cx_no_rule", "DATA_OUT_OF_REACH": "m45cx_no_client"}
        no(carry(), 409, "DATA_NOT_CLASSIFIED")
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM privacy_rules WHERE table_name = 'm45cx_no_client'"))
            conn.execute(text("DROP TABLE m45cx_no_rule, m45cx_no_client"))

    # the storage is not there at the very first try: files are on record, so nothing begins, and the request stays open
    # (no folder, no name of it, or an empty one because its volume is not mounted)
    assert full[A]["media_assets"]
    (tmp_path / "empty").mkdir()
    for gone in (str(tmp_path / "not there"), None, str(tmp_path / "empty")):
        with monkeypatch.context() as m:
            m.setenv(privacy.STORE_ENV, gone) if gone else m.delenv(privacy.STORE_ENV)
            assert [x["code"] for x in ok(c.get(url, headers=H("padmin")))["problems"]] == ["FILES_NOT_REACHED"]
            no(carry(), 503, "FILES_NOT_REACHED")
        assert everything()[A] == full[A] and all(f.exists() for f in files) and (this()["state"], this()["result"]) == ("approved", None)

    # the media are there, the folder of the runs is not: it is named, and nothing begins
    for gone in ("not there", "empty"):
        with monkeypatch.context() as m:
            m.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / gone))
            got = ok(c.get(url, headers=H("padmin")))
            assert [x["place"] for x in got["missing"]] == ["folders of production runs"] and "folders of production runs" in got["problems"][0]["text"]
            no(carry(), 503, "FILES_NOT_REACHED")
        assert everything()[A] == full[A] and this()["result"] is None

    # really lost: one person says it, another one confirms it, and only then it goes on; the files are "not found", not "erased"
    lost = lambda who: c.post(f"{url}/files-lost", headers=H(who), json=NAMED)  # noqa: E731
    no(lost("padmin"), 409, "NOTHING_MISSING")
    so_far: list[dict[str, Any]] = []

    def written_down(self, conn, p, tenant, rid, proof):
        so_far.append(proof)
        raise ClientError(503, "BROKEN_OFF", "of this test")

    with monkeypatch.context() as m:
        m.setenv(privacy.STORE_ENV, str(tmp_path / "empty"))
        ok(lost("padmin"))
        got = ok(c.get(url, headers=H("padmin")))
        assert got["loss_stated"]["by"] == "m45cx-padmin" and not got["loss_confirmed"] and [x["records"] for x in got["missing"]] == [full[A]["media_assets"]]
        no(carry(), 503, "FILES_NOT_REACHED")
        no(lost("padmin"), 403, "SELF_APPROVAL")
        ok(lost("padmin2"))
        no(lost("padmin"), 409, "ALREADY_DECIDED")
        got = ok(c.get(url, headers=H("padmin")))
        assert got["problems"] == [] and got["loss_confirmed"]
        m.setattr(privacy.Privacy, "_not_finished", written_down)
        no(carry(), 503, "BROKEN_OFF")
        m.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "empty"))  # another place is missing as well: nobody said that
        no(carry(), 503, "FILES_NOT_REACHED")
    (proof,) = so_far
    media = next(x for x in proof["places"] if x["place"] == "media files")
    assert (media["records"], media["found"], media["not_found"]) == (full[A]["media_assets"], 0, full[A]["media_assets"]) and media["bytes_not_found"] > 0
    assert proof["files_not_found"] >= media["not_found"] and proof["files_erased"] == 0
    (said,) = proof["loss"]
    assert (said["places"], said["stated"]["by"], said["confirmed"]["by"]) == (["media files"], "m45cx-padmin", "m45cx-padmin2") and said["stated"]["reason"]
    marker = tmp_path / privacy.MARKER
    assert not marker.exists() and not (tmp_path / "empty" / privacy.MARKER).exists()  # an empty folder never becomes the storage of the client
    assert everything()[A] == full[A] and all(f.exists() for f in files) and this()["result"] is None

    # asked for once and allowed; then, before the first file and the first record, something forbids it: files AND records stay whole
    def sql(statement: str) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text(statement), {"t": A, "r": rid})

    def right_after_the_look(do) -> Any:
        real, looks = privacy.Privacy._problems, []

        def problems(self, *a):
            found = real(self, *a)
            looks.append(found)
            if len(looks) == 1:
                assert found == []
                do()
            return found

        with monkeypatch.context() as m:
            m.setattr(privacy.Privacy, "_problems", problems)
            try:
                return carry()
            finally:
                assert all(f.exists() for f in files), "a file is gone although the deletion was forbidden before the first one"

    hold = lambda: ok(c.post(f"{X}/clients/{A}/legal-holds", headers=H("padmin"), json=NAMED), 201)  # noqa: E731
    lift = lambda: ok(c.post(f"{X}/clients/{A}/legal-holds", headers=H("padmin"), json={**NAMED, "lifts": mine(A)["holds"][0]["entry_id"]}), 201)  # noqa: E731
    asked, of = "UPDATE privacy_requests SET state='{}' WHERE request_id=CAST(:r AS uuid) AND tenant_id=:t", "UPDATE tenants SET status='{}' WHERE tenant_id=:t AND :r <> ''"
    for do, back, code in ((hold, lift, "LEGAL_HOLD"),
                           (lambda: sql(asked.format("withdrawn")), lambda: sql(asked.format("approved")), "NOT_APPROVED"),
                           (lambda: sql(of.format("active")), lambda: sql(of.format("archived")), "CLIENT_NOT_ARCHIVED")):
        got = right_after_the_look(do)
        no(got, 409, code)
        assert everything()[A] == full[A], code
        back()

    # a hold that comes when the records are being erased waits for them; the files, which go last, it still saves
    answers: list[Any] = []

    def held_meanwhile(real, self, *a, **k):
        if not answers:
            answers.append(threading.Thread(target=lambda: answers.append(c.post(f"{X}/clients/{A}/legal-holds", headers=H("padmin"), json=NAMED))))
            answers[0].start()
            answers[0].join(1.5)
            assert answers[0].is_alive() and len(answers) == 1  # it waits
        return real(self, *a, **k)

    def break_off(*_a, **_k):
        raise ClientError(503, "BROKEN_OFF", "of this test")

    def patched(name: str, do, *, call: int = 1) -> Any:
        real, n = getattr(privacy.Privacy, name), []

        def stand_in(self, *a, **k):
            n.append(1)
            return do(real, self, *a, **k) if len(n) == call else real(self, *a, **k)

        with monkeypatch.context() as m:
            m.setattr(privacy.Privacy, name, stand_in)
            return carry()

    try:
        with admin_engine.begin() as conn:  # something nobody thought of still needs a record of the client
            conn.execute(text("CREATE TABLE m45cx_holds_on (item_id uuid REFERENCES memory_items (item_id))"))
            conn.execute(text("INSERT INTO m45cx_holds_on SELECT item_id FROM memory_items WHERE tenant_id=:t AND supersedes IS NULL"
                              " ORDER BY item_id LIMIT 1"), {"t": A})
        no(patched("_kept", break_off), 503, "BROKEN_OFF")  # before the records are gone for good: nothing is gone
        assert all(f.exists() for f in files) and everything()[A]["memory_items"] == full[A]["memory_items"] and this()["result"] is None
        monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "empty"))  # the runs are lost, as two people say, and the deletion begins
        ok(lost("padmin"))
        ok(lost("padmin2"))
        for tries in (1, 2):  # not done, says what is left, and can be carried out again; no file goes before the last record
            ok(carry())
            r = this()
            assert (r["state"], r["done_at"], r["result"]["finished"], r["result"]["left"], r["result"]["tries"]) == ("approved", None, False, {"memory_items": 1}, tries), r["result"]
            assert all(f.exists() for f in files) and (r["result"]["files_erased"], r["result"]["files_left"] >= len(files)) == (0, True)
        sql(of.format("active"))  # it has begun: nobody takes it back any more
        no(c.post(f"{MY}/my-data/deletion/{rid}/withdraw", headers=H(f"{A}:admin")), 409, "ALREADY_BEGUN")
        sql(of.format("archived"))
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS m45cx_holds_on"))

    no(patched("_kept", held_meanwhile), 409, "LEGAL_HOLD")
    answers[0].join(30)
    assert len(answers) == 2 and answers[1].status_code == 201 and everything()[A] == {} and all(f.exists() for f in files)
    lift()
    with monkeypatch.context() as m:  # the volume goes away between the records and the files, and leaves an empty folder: not erased by anybody
        m.setenv(privacy.STORE_ENV, str(tmp_path / "empty"))
        no(carry(), 503, "FILES_NOT_REACHED")
    assert this()["state"] == "approved" and this()["result"]["files_erased"] == 0 and all(f.exists() for f in files)
    assert marker.read_text()  # files of the client were found here: now the storage carries an id

    def runs_are_back(real, self, *a, **k):
        monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "runs"))
        return real(self, *a, **k)

    without = this()["result"]
    lost_runs = next(x for x in without["places"] if x["place"] == "folders of production runs")
    assert (lost_runs["found"], lost_runs["not_found"]) == (0, lost_runs["records"])
    no(patched("_erase_files", runs_are_back), 503, "FILES_NOT_REACHED")  # never finished over files that came back after the records went
    assert (tmp_path / "runs" / run / "notes.txt").exists() and this()["result"]["files_erased"] == 0
    no(patched("_erase_files", break_off), 503, "BROKEN_OFF")  # after the records and before the files: it says so and can be finished
    r, waiting = this(), this()["result"]["files_left"]
    assert (r["state"], r["result"]["finished"], r["result"]["left"], r["result"]["files_erased"]) == ("approved", False, {}, 0) and waiting >= len(files)
    assert (r["result"]["files_not_found"], waiting) == (without["files_not_found"] - 1, without["files_left"] + 1)  # found again: not lost any more
    assert all(f.exists() for f in files)
    with monkeypatch.context() as m:  # another storage with one file of the client stands in its place: the others are not lost before two people say so
        (tmp_path / "copy" / A).mkdir(parents=True)
        (tmp_path / "copy" / A / "one.bin").write_bytes(b"1")
        m.setenv(privacy.STORE_ENV, str(tmp_path / "copy"))
        no(carry(), 503, "FILES_NOT_REACHED")
        assert this()["result"] == r["result"] and (tmp_path / "copy" / A / "one.bin").exists()
        ok(lost("padmin"))
        no(carry(), 503, "FILES_NOT_REACHED")
        ok(lost("padmin2"))
        no(patched("_erase_files", break_off), 503, "BROKEN_OFF")
        part = this()["result"]
        missed = part["files_not_found"] - r["result"]["files_not_found"]
        assert missed >= len(files) - 1 and part["files_left"] + missed == waiting and part["files_erased"] == 0
    monkeypatch.setenv(privacy.STORE_ENV, str(tmp_path / "not there"))  # a storage that is not there is not an erased one
    no(carry(), 503, "FILES_NOT_REACHED")
    monkeypatch.setenv(privacy.STORE_ENV, str(tmp_path))
    with monkeypatch.context() as m:  # one file is in use: the others are gone, and exactly their number is on record
        real_rmtree = privacy.shutil.rmtree

        def all_but_one(folder, **k):
            if Path(folder) != tmp_path / A:
                return real_rmtree(folder, **k)
            for f in files[1:]:
                f.unlink(missing_ok=True)

        m.setattr(privacy.shutil, "rmtree", all_but_one)
        no(carry(), 503, "FILES_IN_USE")
        marker.write_text("the id of a copy")  # another id, but the files of the client are there: nobody can call them lost, and they are erased
        no(lost("padmin"), 409, "NOTHING_MISSING")
        marker.unlink()
        no(lost("padmin"), 409, "NOTHING_MISSING")
        no(carry(), 503, "FILES_IN_USE")
    new_id = marker.read_text()
    r = this()
    assert files[0].exists() and (r["state"], r["result"]["files_left"], r["result"]["files_erased"]) == ("approved", 1, waiting - 1), r["result"]
    never = r["result"]["files_not_found"]  # records of the fixture without a file
    with monkeypatch.context() as m:  # it breaks off half-way and comes back as an empty folder, or as another storage: the last file is not erased by that
        m.setenv(privacy.STORE_ENV, str(tmp_path / "empty"))
        for foreign in (None, "the id of another storage"):
            if foreign:
                (tmp_path / "empty" / privacy.MARKER).write_text(foreign)
            no(carry(), 503, "FILES_NOT_REACHED")
            r = this()
            assert (r["state"], r["result"]["files_left"], r["result"]["files_erased"]) == ("approved", 1, waiting - 1), r["result"]
        # and if it never comes back, two people can say so here too: that file is not found, the others were erased
        ok(lost("padmin"))
        no(lost("padmin"), 403, "SELF_APPROVAL")
        no(carry(), 503, "FILES_NOT_REACHED")
        ok(lost("padmin2"))
        no(patched("_kept", break_off, call=2), 503, "BROKEN_OFF")
        r = this()["result"]
        assert (r["files_left"], r["files_erased"], r["files_not_found"]) == (0, waiting - 1, never + 1) and [x["places"] for x in r["loss"]] == [["folders of production runs"], ["media files"], ["media files"]]
        sql(of.format("active"))
        (theirs,) = [x for x in ok(c.get(f"{MY}/my-data", headers=H(f"{A}:admin")))["requests"] if x["request_id"] == rid]
        sql(of.format("archived"))
        assert theirs["result"]["files_not_found"] == never + 1 and not {"loss", "erased_in", "lost_in"} & set(theirs["result"])
    with monkeypatch.context() as m:  # it does come back and goes away once more: what was said about the first time does not count for this one
        m.setattr(privacy.shutil, "rmtree", lambda *_a, **_k: None)
        no(carry(), 503, "FILES_IN_USE")
        assert (this()["result"]["files_left"], this()["result"]["files_not_found"]) == (1, never)
        m.setenv(privacy.STORE_ENV, str(tmp_path / "empty"))
        no(carry(), 503, "FILES_NOT_REACHED")
    # what is there is erased like the others
    no(patched("_kept", break_off, call=2), 503, "BROKEN_OFF")  # after the last file and before the end
    r = this()
    assert not (tmp_path / A).exists() and (tmp_path / B / "theirs.bin").exists()
    assert (r["state"], r["result"]["files_left"], r["result"]["files_erased"]) == ("approved", 0, waiting), r["result"]
    second: list[Any] = []

    def two_at_once(real, self, *a, **k):
        second.append(carry())
        return real(self, *a, **k)

    first = patched("_erase_records", two_at_once)  # two people at once: one does it, the other is told
    ok(first)
    no(second[0], 409, "ALREADY_RUNNING")
    no(carry(), 409, "NOT_APPROVED")
    done = this()
    assert (done["result"]["files_erased"], done["result"]["files_left"]) == (waiting, 0)  # of all tries together
    places = {x["place"]: x for x in done["result"]["places"]}  # every place is named, with what was there
    assert places["media files"]["found"] >= 1 and places["folders of production runs"]["found"] == 1
    assert done["result"]["files_not_found"] == never and len(done["result"]["loss"]) == 3 and not {"erased_in", "lost_in"} & set(done["result"])
    assert marker.read_text() == new_id  # the storage keeps its id for the other clients
    assert (done["result"]["finished"], done["result"]["left"]) == (True, {}) and done["result"]["tries"] > 3 and done["result"]["rows_erased"] >= before["memory_items"]
    kept = {k["what"]: k["records"] for k in done["result"]["kept"]}
    assert any(w.startswith("accounts:") for w in kept) and any(w.startswith("proof of who did what") for w in kept) and all(kept.values())  # named with the reason
    assert done["state"] == "done" and done["result"]["rows_erased"] > 0 and done["result"]["not_reached"]
    now = everything()
    assert now[A] == {} and now[B] == full[B]  # every table with the rule, and nothing of the other client
    after = left(A)
    assert not {t: after[t] for t in library if after[t]} and not set(done["result"]["left"]) & set(library), done["result"]  # with all versions and files
    assert after["memory_items"] == 0 and after["content_index"] == 0 and after["audit_log"] >= before["audit_log"], after
    assert after["credit_ledger_entries"] == before["credit_ledger_entries"]  # the books stay, as the rules say
    assert {t: n for t, n in left(B).items() if t != "audit_log"} == {t: n for t, n in other.items() if t != "audit_log"}
    assert c.post(f"{url}/carry-out", headers=H("padmin"), json={"confirm": A}).status_code == 409
    no(c.post(f"{X}/clients/{A}/legal-holds", headers=H("padmin"), json=NAMED), 409, "NOTHING_TO_HOLD")
    with admin_engine.connect() as conn:  # every protection of the tables is on again
        assert conn.execute(text("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled = 'D'")).scalar_one() == 0
