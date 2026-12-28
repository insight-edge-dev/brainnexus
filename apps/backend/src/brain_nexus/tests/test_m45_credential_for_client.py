"""Mission 45: an administrator of the platform records the change of an access key (W23) for one brand of one client (throwaway DB).

It is kept with the client under the administrator's name and noted in both audit chains. An approver of that client decides, never the
person who recorded it, also not with a second account in the client's team. Nobody else can name a client."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.tests.conftest import TOKEN_TABLE

V1, OP, X = "/sandbox/v1", operator_tenant(), secrets.token_hex(4)
A, Z, B, BZ = f"tenant-w23a-{X}", f"tenant-w23z-{X}", f"brand-w23a-{X}", f"brand-w23z-{X}"
WHO = {"admin": (OP, ["platform_admin"], None), "platform_publisher": (OP, ["publisher"], None), "editor": (A, ["publisher", "brand_editor"], B),
       "approver": (A, ["sandbox_approver"], B), "second_account": (A, ["sandbox_approver"], B), "other": (Z, ["publisher", "sandbox_approver"], BZ)}
TOK = {k: secrets.token_urlsafe(32) for k in WHO}
TABLE = {**TOKEN_TABLE, **{TOK[k]: {"actor_id": f"w23-{k}-{X}", "roles": r, "tenant_id": t, "human": True, **({"brand_id": b} if b else {})}
                           for k, (t, r, b) in WHO.items()}}
URL = f"{V1}/security/credential-events"
CHAIN = "SELECT event FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'='platform.credential_event_recorded'"


def h(who: str, key: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": key or f"w23-{uuid.uuid4()}"}


def body(**over) -> dict:
    return {"brand_id": B, "event": "onboarding", "connector_id": f"{B}-youtube-1", "grantee_role_id": "A27", "operations": ["read_metadata"],
            "credential_ref": f"vault://sandbox/{A}/{B}/{B}-youtube-1/oauth-a", "description": "The key of this client's channel", **over}


@pytest.fixture(scope="module")
def api(db, settings, admin_engine):
    ClientStore(db, settings).ensure_operator()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Tenant W23 A'), (:z, 'Tenant W23 Z')"), {"a": A, "z": Z})
        c.execute(text("INSERT INTO brands VALUES (:b, :a, 'Brand W23 A'), (:y, :z, 'Brand W23 Z')"), {"b": B, "a": A, "y": BZ, "z": Z})
        one = c.execute(text("INSERT INTO users (issuer, subject) VALUES ('https://idp.example.invalid', :s) RETURNING user_id"),
                        {"s": f"w23-{X}"}).scalar_one()
        for t, who, roles in ((OP, "admin", ["platform_admin"]), (A, "second_account", ["sandbox_approver"])):  # one person, two accounts
            c.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, human, created_by) VALUES"
                           " (:u, :t, :n, :r, 'internal', true, 'test')"), {"u": one, "t": t, "n": f"w23-{who}-{X}", "r": roles})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def chain(db, tenant: str) -> list[str]:
    with db.scoped(tenant) as conn:
        return [json.dumps(e) for e in conn.execute(text(CHAIN), {"t": tenant}).scalars()]


def test_the_administrator_records_it_and_the_clients_approver_decides(api, db):
    q, key = {"tenant_id": A, "brand_id": B}, f"w23-{uuid.uuid4()}"
    before = len(chain(db, OP))
    r = api.post(URL, headers=h("admin", key), params=q, json=body())
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["applied_to_real_system"] is False and out["credential_status"] == "PENDING_ACTIVATION", out
    assert api.post(URL, headers=h("admin", key), params=q, json=body()).json()["execution_id"] == out["execution_id"]  # sent twice: one record
    for tenant, n in ((A, 0), (OP, before)):  # one line in both chains, and it names the person and the record
        lines = chain(db, tenant)
        assert len(lines) == n + 1 and f"w23-admin-{X}" in lines[-1] and out["execution_id"] in lines[-1], lines
    with db.scoped(A, B) as conn:
        assert conn.execute(text("SELECT actor_id FROM brain_executions WHERE execution_id=:e"), {"e": out["execution_id"]}).scalar() == f"w23-admin-{X}"
    a = next(x for x in api.get(f"{V1}/approvals", headers=h("approver")).json()["items"] if x["approval_id"] == out["approval_id"])
    decide, url = {"decision": "approve", "asset_hash": a["asset_hash"], "note": "read"}, f"{V1}/approvals/{out['approval_id']}/decision"
    assert api.post(url, headers=h("admin"), json=decide).status_code in (403, 404)
    assert api.post(url, headers=h("other"), json=decide).status_code in (403, 404)
    r = api.post(url, headers=h("second_account"), json=decide)  # the same person under the name of the client's team
    assert (r.status_code, r.json()["error_code"]) == (409, "SELF_APPROVAL"), r.text
    with db.scoped(A, B) as conn:  # and the list does not offer it to them
        row, me = AD.load(conn, out["approval_id"]), AD.human_key(conn, A, f"w23-second_account-{X}")
        assert me and me.startswith("user:") and {me, f"actor:w23-admin-{X}"} <= AD.forbidden_keys(conn, row, None)
        assert AD._forbidden_all(conn, A, [row])[out["approval_id"]] == AD.forbidden_keys(conn, row, None)
        assert conn.execute(text("SELECT current_setting('app.tenant_id')||'/'||current_setting('app.brand_id')")).scalar() == f"{A}/{B}"
    assert api.post(url, headers=h("approver"), json=decide).status_code == 200
    seen = api.get(f"{V1}/security/credentials", headers=h("admin"), params=q).json()["connectors"]
    assert [(x["connector_id"], x["state"]) for x in seen] == [(f"{B}-youtube-1", "ACTIVE")]
    assert api.get(f"{V1}/security/events", headers=h("editor")).json()["items"][0]["approval_decision"] == "GO"


@pytest.mark.parametrize("who,tenant,brand,status,code", [
    ("platform_publisher", A, B, 403, "SCOPE_DENIED"), ("other", A, B, 403, "SCOPE_DENIED"), ("editor", Z, BZ, 403, "SCOPE_DENIED"),
    ("admin", A, BZ, 404, "NOT_FOUND"), ("admin", "tenant-nobody", B, 404, "NOT_FOUND"), ("admin", None, B, 403, "FORBIDDEN"), ("admin", OP, B, 403, "FORBIDDEN")])
def test_nobody_else_names_a_client_and_only_its_own_brand(api, db, who, tenant, brand, status, code):
    before = len(chain(db, OP)), len(chain(db, A))
    r = api.post(URL, headers=h(who), params={"tenant_id": tenant} if tenant else {}, json=body(brand_id=brand))
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text
    assert (len(chain(db, OP)), len(chain(db, A))) == before


def test_the_address_and_the_record_name_the_same_brand_and_the_clients_own_people_work_as_before(api):
    r = api.post(URL, headers=h("admin"), params={"tenant_id": A, "brand_id": "another"}, json=body())
    assert (r.status_code, r.json()["error_code"]) == (422, "VALIDATION_FAILED"), r.text
    r = api.post(URL, headers=h("editor"), json=body(connector_id=f"{B}-youtube-2", credential_ref=f"vault://sandbox/{A}/{B}/{B}-youtube-2/oauth-a"))
    assert r.status_code == 202, r.text
