"""Mission 45: the way to the four starts that belong to the platform's own organization, from the brand to the decision (throwaway DB).

A continuity check (W27), a check of what runs out (W28), a change of an access key (W23) and a simulated comparison. The platform
administrator adds the brand and invites people, and starts nothing alone: a publisher or a brand editor of that organization starts,
another person approves. Nobody of a client gets any of it, and a client's record is still only read."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import TOKEN_TABLE
from brain_nexus.tests.test_guardian_api import RECEIPT, healthy  # noqa: F401

V1, OP, TN = "/sandbox/v1", operator_tenant(), "tenant-m45-own"
B, CB = f"own-{secrets.token_hex(4)}", f"client-{secrets.token_hex(4)}"
WHO = {"admin": (OP, ["platform_admin"], None), "publisher": (OP, ["publisher"], None), "approver": (OP, ["sandbox_approver"], None),
       "client": (TN, ["publisher", "brand_editor"], CB), "client_admin": (TN, ["tenant_admin"], None)}
TOK = {k: secrets.token_urlsafe(32) for k in WHO}
TABLE = {**TOKEN_TABLE, **{TOK[k]: {"actor_id": f"m45-own-{k}", "roles": r, "tenant_id": t, "human": True, **({"brand_id": b} if b else {})}
                           for k, (t, r, b) in WHO.items()}}


def h(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"own-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def api(db, settings, admin_engine):
    ClientStore(db, settings).ensure_operator()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Tenant M45 own') ON CONFLICT DO NOTHING"), {"t": TN})
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand of a client')"), {"b": CB, "t": TN})
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))
    # the brand is added over the same interface as the page of the organization uses it, and by nobody else
    body = {"brand_id": B, "name": "Platform brand"}
    assert c.post(f"{V1}/clients/{OP}/brands", headers=h("client_admin"), json=body).status_code == 403
    r = c.post(f"{V1}/clients/{OP}/brands", headers=h("admin"), json=body)
    assert r.status_code == 201, r.text
    assert B in [x["brand_id"] for x in c.get(f"{V1}/clients/{OP}", headers=h("admin")).json()["brands"]]
    return c


STARTS = {
    "continuity/checks": {"restore_receipt": RECEIPT},
    "lifecycle/checks": {"assets": [{"asset_id": "dom", "kind": "domain", "status_observed": "expired"}]},
    "security/credential-events": {
        "event": "onboarding", "connector_id": f"{B}-youtube-1", "credential_ref": f"vault://sandbox/{OP}/{B}/{B}-youtube-1/oauth-a",
        "grantee_role_id": "A27", "operations": ["read_metadata"], "description": "A key of the platform's own connection"},
}


@pytest.mark.parametrize("path", sorted(STARTS))
def test_the_platforms_people_start_it_for_their_own_brand_and_another_one_approves(api, healthy, path):  # noqa: F811
    body = {"brand_id": B, **STARTS[path]}
    for who in ("admin", "approver"):  # who only administers or only approves does not start
        r = api.post(f"{V1}/{path}", headers=h(who), json=body)
        assert (r.status_code, r.json()["error_code"]) == (403, "FORBIDDEN"), r.text
    r = api.post(f"{V1}/{path}", headers=h("publisher"), json=body)
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL", out
    a = next(x for x in api.get(f"{V1}/approvals", headers=h("approver")).json()["items"] if x["approval_id"] == out["approval_id"])
    decide = {"decision": "approve", "asset_hash": a["asset_hash"], "note": "read"}
    url = f"{V1}/approvals/{out['approval_id']}/decision"
    assert api.post(url, headers=h("publisher"), json=decide).status_code == 403  # not one's own start
    assert api.post(url, headers=h("client_admin"), json=decide).status_code in (403, 404)
    r = api.post(url, headers=h("approver"), json=decide)
    assert r.status_code == 200, r.text
    listed = path.split("/")[0] + ("/events" if path.startswith("security") else "/runs")
    row = next(x for x in api.get(f"{V1}/{listed}", headers=h("publisher"), params={"brand_id": B}).json()["items"]
               if x["execution_id"] == out["execution_id"])
    assert row["approval_decision"] == "GO"


@pytest.mark.parametrize("path", ["benchmark/runs", "continuity/checks", "lifecycle/checks"])  # W23: test_m45_credential_for_client.py
def test_a_client_is_only_read_and_its_people_do_not_reach_the_platforms_brand(api, path):
    body = {"brand_id": CB, **(STARTS.get(path) or {"stage": "smoke", "mode": "mock"})}
    for who in ("admin", "publisher"):  # naming the client opens nothing
        r = api.post(f"{V1}/{path}", headers=h(who), params={"tenant_id": TN, "brand_id": CB}, json=body)
        assert (r.status_code, r.json()["error_code"]) == (403, "CLIENT_READ_ONLY" if who == "admin" else "SCOPE_DENIED"), r.text
    r = api.post(f"{V1}/{path}", headers=h("client"), json={**body, "brand_id": B})
    assert r.status_code in (403, 404), r.text


def test_a_simulated_comparison_runs_for_the_own_brand_and_not_for_who_only_administers(api, db, settings, tmp_path, monkeypatch):
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR", "BN_MEDIA_SCRATCH_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "absent.json"))
    monkeypatch.setenv("BN_PROVIDER_PIPELINES", str(tmp_path / "absent-too.json"))
    body = {"brand_id": B, "stage": "smoke", "mode": "mock", "deliverables": ["D01"], "samples": False, "scale": 4}
    with inprocess.build_client(settings, db, TABLE) as c:
        r = c.post(f"{V1}/benchmark/runs", headers=h("admin"), json=body)
        assert (r.status_code, r.json()["error_code"]) == (403, "FORBIDDEN"), r.text
        r = c.post(f"{V1}/benchmark/runs", headers=h("publisher"), json=body)
        assert r.status_code == 202, r.text
        run = r.json()
        assert run["brand_id"] == B and run["synthetic"] is True and run["status"] == "PREPARED", run
        # a brand without knowledge yet: the piece is there, or it names what stopped it; never silently nothing
        assert [d["deliverable_id"] for d in run["deliverables"]] == ["D01"]
        assert all(d["assets"] or d["error_code"] or d["message"] for d in run["deliverables"]), run["deliverables"]
        assert [x["run_id"] for x in c.get(f"{V1}/benchmark/runs", headers=h("publisher")).json()["items"]] == [run["run_id"]]


def test_the_two_people_are_invited_by_the_administrator(api):
    for role in ("publisher", "sandbox_approver"):
        name = f"m45-invited-{role.replace('_', '-')}"
        r = api.post(f"{V1}/clients/{OP}/invitations", headers=h("admin"),
                     json={"actor_id": name, "display_name": f"Person {role}", "roles": [role], "email": f"{name}@example.invalid"})
        assert r.status_code == 201, r.text
        assert r.json()["roles"] == [role]
    r = api.post(f"{V1}/clients/{OP}/invitations", headers=h("client_admin"),
                 json={"actor_id": "m45-other", "display_name": "Other", "roles": ["publisher"], "email": "other@example.invalid"})
    assert r.status_code == 403, r.text
