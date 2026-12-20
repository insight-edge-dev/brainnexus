"""Batch 7 lane E over the sandbox API (DB-backed; brand-b7e, inserted here): consent / destination / link-rule
registries, their connection to W15 (/journeys), and W25 (/launch-readiness) on the live catalog.

Registries: human author + a different human approver; client, non-human and self review refused; append-only and
forced RLS; synthetic fixtures never count; a revocation applies at once. W15: unknown -> HELD; recorded + approved
destination, consent and link rule -> it reaches its pending independent approval (nothing published); revoked ->
HELD again. W25: every step runs, the run ends HELD, steps 6/7 never record a GO or enable a canary.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.publishing.registries.fixtures import seed_synthetic
from brain_nexus.publishing.registries.store import RegistryStore
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, principal
from brain_nexus.tests.test_b7e_w25 import W25
from brain_nexus.tests.test_cb_b6f_pipeline import DATA
from brain_nexus.tests.wire_rules import wire_errors

B, B_OTHER = "brand-b7e", "brand-b7e-other"
ED, APPR, BOT, CLIENT, ED2, OTHER = (secrets.token_urlsafe(32) for _ in range(6))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-b7e-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B, "human": True},
    ED2: {"actor_id": "actor-b7e-editor2", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
          "brand_id": B, "human": True},
    APPR: {"actor_id": "actor-b7e-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B,
           "human": True},
    BOT: {"actor_id": "actor-b7e-bot", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-b7e-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B,
             "human": True},
    OTHER: {"actor_id": "actor-b7e-other", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
            "brand_id": B_OTHER, "human": True},
}
H, H_APP, H_BOT, H_CL, H_ED2, H_OTHER = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOT, CLIENT, ED2, OTHER))
URL = DATA["W15"]["ctas"][0]["url"]
PLAT = DATA["W15"]["target_platform"]


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B, B_OTHER):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B7E (lane E tests)') ON CONFLICT DO NOTHING"),
                      {"b": b, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _record(client, reg, key, value, headers=H, action="RECORD"):
    return client.post(f"/sandbox/v1/registries/{reg}/entries", headers={**headers, **_idem()},
                       json={"subject_key": key, "value": value, "action": action})


def _review(client, reg, entry_id, headers=H_APP, decision="approve"):
    return client.post(f"/sandbox/v1/registries/{reg}/entries/{entry_id}/review", headers={**headers, **_idem()},
                       json={"decision": decision})


def _journey(client):
    r = client.post("/sandbox/v1/journeys/runs", headers={**H, **_idem()}, json=DATA["W15"])
    assert r.status_code == 202, r.text
    return r.json()


def test_registry_entry_needs_human_author_and_independent_review(client):
    r = _record(client, "link_rule", "telegram", {"links_allowed": False})
    assert r.status_code == 201, r.text
    e = r.json()
    assert wire_errors(e) == [] and e["status"] == "PENDING_REVIEW" and e["published"] is False
    assert _review(client, "link_rule", e["entry_id"], headers=H).status_code == 403  # no approver role
    assert _review(client, "link_rule", e["entry_id"], headers=H_ED2).status_code == 201  # different human
    assert _record(client, "link_rule", "x", {"links_allowed": True}, headers=H_BOT).status_code == 403  # not human
    assert _record(client, "link_rule", "x", {"links_allowed": True}, headers=H_CL).status_code == 403  # client
    own = _record(client, "link_rule", "x", {"links_allowed": True}, headers=H_ED2).json()
    r = _review(client, "link_rule", own["entry_id"], headers=H_ED2)  # author reviewing its own entry
    assert r.status_code == 409 and r.json()["error_code"] == "SELF_REVIEW", r.text
    assert _review(client, "link_rule", e["entry_id"], headers=H_APP).status_code == 409  # already decided


def test_registry_validation_and_idempotency(client):
    assert _record(client, "destination", "http://own.example/x", {}).status_code == 422  # https only
    assert _record(client, "consent", "youtube", {"basis": "ok"}).status_code == 422  # purpose missing
    assert _record(client, "link_rule", "youtube", {"links_allowed": True, "extra": 1}).status_code == 422
    assert _record(client, "nope", "youtube", {}).status_code == 422  # unknown registry (path literal)
    key = {"Idempotency-Key": f"idem-{uuid.uuid4()}"}
    body = {"subject_key": "whatsapp", "value": {"links_allowed": True}}
    a = client.post("/sandbox/v1/registries/link_rule/entries", headers={**H, **key}, json=body)
    b = client.post("/sandbox/v1/registries/link_rule/entries", headers={**H, **key}, json=body)
    assert a.status_code == b.status_code == 201 and a.json()["entry_id"] == b.json()["entry_id"]
    c = client.post("/sandbox/v1/registries/link_rule/entries", headers={**H, **key},
                    json={**body, "value": {"links_allowed": False}})
    assert c.status_code == 409
    assert client.post("/sandbox/v1/registries/link_rule/entries", headers=H, json=body).status_code == 400


def test_registry_is_append_only_and_brand_scoped(client, db, admin_engine):
    e = _record(client, "consent", "brand-scope-check", {"basis": "consent", "purpose": "scope test"}).json()
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as conn:
            conn.execute(text("UPDATE registry_entries SET note='x' WHERE entry_id=:e"), {"e": e["entry_id"]})
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as c:  # even the owner cannot rewrite history (trigger)
            c.execute(text("DELETE FROM registry_entries WHERE entry_id=:e"), {"e": e["entry_id"]})
    other = client.get("/sandbox/v1/registries/consent/entries", headers=H_OTHER).json()["items"]
    assert all(i["entry_id"] != e["entry_id"] for i in other)
    with admin_engine.begin() as c:
        forced = c.execute(text("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class"
                                " WHERE relname IN ('registry_entries','registry_reviews')")).scalar()
    assert forced is True


def test_synthetic_fixture_never_counts(db):
    st = RegistryStore(db)
    p = principal(actor="actor-b7e-fixture", roles=("brand_editor",), tenant=T1, brand=B, prop=None)
    rows = seed_synthetic(st, p, B, [("link_rule", "facebook", {"links_allowed": True})])
    assert rows[0]["synthetic"] is True and rows[0]["review"]["decision"] == "APPROVED"
    assert st.resolve(T1, B, "link_rule", ["facebook"]) == {}
    hist = st.history(T1, B, "link_rule", "facebook")
    assert hist[0]["status"] == "SYNTHETIC_NOT_COUNTED"


def test_w15_unknown_holds_then_approved_registry_reaches_approval_then_revocation_holds(client):
    first = _journey(client)
    assert first["status"] == "HELD" and first["failure_code"] == "HUMAN_GATE_HELD", first
    ids = []
    for reg, key, value in (("destination", URL, {"regulated": False}),
                            ("consent", PLAT, {"basis": "consent recorded by brand", "purpose": "campaign measurement"}),
                            ("link_rule", PLAT, {"links_allowed": True})):
        e = _record(client, reg, key, value).json()
        assert _record(client, reg, key, value).status_code == 201  # recorded, never reviewed: pending
        ids.append((reg, e["entry_id"]))
    held = _journey(client)  # pending (unreviewed) entries never count: still HELD
    assert held["status"] == "HELD"
    for reg, key, value in (("destination", URL, {"regulated": False}),
                            ("consent", PLAT, {"basis": "consent recorded by brand", "purpose": "campaign measurement"}),
                            ("link_rule", PLAT, {"links_allowed": True})):
        e = _record(client, reg, key, value).json()
        assert _review(client, reg, e["entry_id"]).json()["status"] == "ACTIVE"
    ok = _journey(client)
    assert ok["status"] == "AWAITING_APPROVAL" and ok["approval_id"], ok
    assert ok["published"] is False and ok["applied"] is False
    step6 = next(s for s in ok["steps"] if s["step"] == 6)
    assert step6["holds"] == []
    r = _record(client, "link_rule", PLAT, {}, action="REVOKE")
    assert r.status_code == 201 and r.json()["status"] == "REVOCATION"
    again = _journey(client)
    assert again["status"] == "HELD" and any("link rules unknown" in h for h in again["holds"]), again


def test_w25_run_on_live_catalog_ends_held(client):
    r = client.post("/sandbox/v1/launch-readiness/runs", headers={**H, **_idem()}, json=W25)
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == []
    assert out["spec_workflow_id"] == "W25" and len(out["steps"]) == 7 and out["approval_id"] is None
    assert out["status"] == "HELD" and out["failure_code"] in ("HUMAN_GATE_HELD", "P0_OPEN")
    assert out["gates_pending"] == ["T19", "T47", "T50", "T51"] and out["acceptance_evidence"] is False
    s = {x["step"]: x for x in out["steps"]}
    assert not any("unavailable" in h for h in s[2]["holds"]), s[2]  # the live catalog was read
    assert s[7]["status"] == "BLOCKED" and s[6]["status"] == "HELD"
    assert client.post("/sandbox/v1/launch-readiness/runs", headers={**H_CL, **_idem()}, json=W25).status_code == 403
    row = next(i for i in client.get("/sandbox/v1/launch-readiness/runs", headers=H).json()["items"]
               if i["execution_id"] == out["execution_id"])
    assert row["status"] == "HELD"
