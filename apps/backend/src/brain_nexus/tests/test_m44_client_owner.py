"""Mission 44, D-22: the client's own administrator (tenant-wide) works in each brand of that client: Intelligence Hub, Brand
Memory, cockpit and credits. Never in another client's brand, and never with our supplier costs."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests import m41ld_support as S

V = "/sandbox/v1"
READS = ("/intelligence/dashboard", "/intelligence/sources", "/intelligence/freshness", "/intelligence/competitors",
         "/knowledge", "/memory/feedback", "/memory/learning", "/memory/proposals", "/memory/jobs", "/cockpit/snapshot",
         "/credits/wallet", "/credits/ledger", "/credits/reconciliation", "/credits/price-book")


@pytest.fixture(scope="module")
def env(db, settings):
    w = S.world("m44own")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    return c, w


@pytest.mark.parametrize("path", READS)
def test_an_owner_reads_every_own_brand_and_no_other(env, path):
    c, w = env
    a, b = w.clients
    for brand in (f"{a}-one", f"{a}-two"):
        r = c.get(V + path, headers=w.h(f"{a}:admin1"), params={"brand_id": brand})
        assert r.status_code == 200, (path, r.text)
    got = [c.get(V + path, headers=w.h(f"{a}:admin1"), params={"brand_id": x}) for x in (f"{b}-one", "nobody-has-this")]
    assert got[0].status_code in (403, 404) and [r.status_code for r in got] == [got[0].status_code] * 2
    assert got[0].json()["message"] == got[1].json()["message"]  # it does not say which of the two exists
    assert c.get(V + path, headers=w.h(f"{a}:admin1")).status_code == 422  # which brand?
    # everybody else keeps the rule they had: one brand, their own
    assert c.get(V + path, headers=w.h(f"{a}-one:editor"), params={"brand_id": f"{a}-two"}).status_code == 403


def test_an_owner_adds_a_competitor_and_a_source(env):
    c, w = env
    a, b = w.clients
    h, brand = w.h(f"{a}:admin1"), f"{a}-one"
    r = c.post(f"{V}/intelligence/competitors", headers=h, params={"brand_id": brand}, json={"name": "Example School"})
    assert r.status_code in (200, 201), r.text
    r = c.post(f"{V}/intelligence/sources", headers=h, params={"brand_id": brand}, json={
        "name": "Own site", "source_type": "website", "permission_basis": "own_property",
        "url": "https://example.com/"})
    assert r.status_code in (200, 201), r.text
    seen = c.get(f"{V}/intelligence/competitors", headers=w.h(f"{a}-one:editor"), params={"brand_id": brand}).json()
    assert "Example School" in str(seen)
    assert "Example School" not in c.get(f"{V}/intelligence/competitors", headers=h, params={"brand_id": f"{a}-two"}).text
    assert c.post(f"{V}/intelligence/competitors", headers=h, params={"brand_id": f"{b}-one"},
                  json={"name": "X"}).status_code == 403


def test_the_price_book_an_owner_sees_is_the_client_one(env):
    c, w = env
    a = w.clients[0]
    got = c.get(f"{V}/credits/price-book", headers=w.h(f"{a}:admin1"), params={"brand_id": f"{a}-one"}).json()
    assert got["audience"] == "client" and "supplier_cost" not in str(got["items"])
    r = c.post(f"{V}/credits/runs", headers={**w.h(f"{a}:admin1"), "Idempotency-Key": "k" * 12}, json={
        "brand_id": f"{a}-one", "trigger": "authorized_request", "operations": [{"op": "grant", "operation_key": "g1",
                                                                                 "amount_microcredits": 1}]})
    assert r.status_code in (403, 422)


def test_the_presenter_readiness_of_the_platform_needs_no_brand_and_a_clients_does(env):
    """D-29: the platform's readiness page asks for the installation; whoever works for a client names the brand."""
    c, w = env
    a, b = w.clients
    path = f"{V}/creative/video/presenter/readiness"
    r = c.get(path, headers=w.h("padmin1"))
    assert r.status_code == 200, r.text
    assert r.json()["real_execution_enabled"] is False and r.json()["blockers"]
    assert not [e for e in r.json()["consents"] if e["covers_brand"]]  # no brand asked: no consent is said to cover it
    asked = c.get(path, headers=w.h(f"{a}:admin1"))
    assert asked.status_code == 422, asked.text
    assert c.get(path, headers=w.h(f"{a}-one:editor"), params={"brand_id": f"{b}-one"}).status_code == 403
