"""Must-test: unauthorized actor denied (API layer) + idempotent task submission."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.tests.conftest import B1, P_STD, T1, TOKENS
from brain_nexus.tests.test_contracts import envelope


@pytest.fixture(scope="module")
def client(db, settings):
    return TestClient(create_app(settings=settings, db=db))


def _count(admin_engine) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM tasks")).scalar_one()


def _env(**over):
    return envelope(idempotency_key=f"idem-{uuid.uuid4()}", **over)


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["live_side_effects"] is False


@pytest.mark.parametrize("header", [None, "", "Bearer", "Basic abc", "Bearer not-a-known-token-xxxxxxxxxx",
                                    "bearer " + "x" * 40])
def test_unauthenticated_denied_and_nothing_written(client, admin_engine, header):
    before = _count(admin_engine)
    headers = {"Authorization": header} if header is not None else {}
    r = client.post("/v501/tasks", json=_env(), headers=headers)
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHENTICATED"
    assert _count(admin_engine) == before


def test_foreign_tenant_scope_claim_denied(client, admin_engine):
    before = _count(admin_engine)
    r = client.post("/v501/tasks", json=_env(tenant_id="tenant-b"),
                    headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert r.status_code == 403 and r.json()["code"] == "SCOPE_MISMATCH"
    assert _count(admin_engine) == before


def test_other_brand_or_wildcard_claim_denied(client):
    for over in ({"brand_id": "brand-a2", "property_id": None}, {"brand_id": "*", "property_id": None},
                 {"property_id": None}):
        r = client.post("/v501/tasks", json=_env(**over), headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
        assert r.status_code == 403, over


def test_actor_mismatch_denied(client):
    r = client.post("/v501/tasks", json=_env(actor_id="someone-else"),
                    headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert r.status_code == 403 and r.json()["code"] == "ACTOR_MISMATCH"


def test_invalid_contract_rejected_400(client):
    bad = _env()
    bad["extra"] = 1
    r = client.post("/v501/tasks", json=bad, headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert r.status_code == 400 and r.json()["code"] == "VALIDATION_FAILED"


def test_accept_duplicate_and_conflict(client, admin_engine):
    h = {"Authorization": f"Bearer {TOKENS['publisher']}"}
    e = _env()
    assert e["tenant_id"] == T1 and e["brand_id"] == B1 and e["property_id"] == P_STD
    r1 = client.post("/v501/tasks", json=e, headers=h)
    assert r1.status_code == 202 and r1.json()["status"] == "accepted"
    before = _count(admin_engine)
    r2 = client.post("/v501/tasks", json=e, headers=h)
    assert r2.status_code == 200 and r2.json()["status"] == "duplicate"
    assert r2.json()["record_id"] == r1.json()["record_id"]
    assert _count(admin_engine) == before
    r3 = client.post("/v501/tasks", json={**e, "payload_ref": "payload://other"}, headers=h)
    assert r3.status_code == 409 and r3.json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert r1.json()["record_id"] != e["task_id"]  # server task id is opaque, not the client id
