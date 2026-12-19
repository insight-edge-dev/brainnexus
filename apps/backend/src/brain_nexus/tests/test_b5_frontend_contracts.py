"""Batch 5 lane D: small, additive backend contract changes the console needs (DB-backed; brand-b5d, inserted here).

- The analytics run summary names the deciding approver (``approver_id`` + ``approver_kind``, from the approvals
  table) once a run's approval is decided, and nothing while it is pending or for a HELD run (never the requester).
- ``GET /sandbox/v1/usage/controls`` has a typed response model (``UsageControlsOut``); the real spend cap is 0.
- ``CreditLedgerOut.reservations`` is a typed row list (``CreditReservationOut``, mirroring ``reservation_fact``).
Synthetic test credits only; nothing is billed, published or sent to a provider.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.sandbox import models as m
from brain_nexus.tests.conftest import T1, TOKEN_TABLE
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-b5d"
ED, APPR, BOTH, FOUNDER = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-b5d-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-b5d-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-b5d-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1, "brand_id": B},
    FOUNDER: {"actor_id": "actor-b5d-founder", "roles": ["founder"], "tenant_id": T1, "brand_id": B},
}
H_ED, H_APP, H_BOTH, H_F = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH, FOUNDER))
W0, W1 = "2026-12-01T00:00:00.000Z", "2026-12-08T00:00:00.000Z"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B5D (lane D contract tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _obs(oid: str) -> dict:
    return {"observation_id": oid, "platform": "whatsapp", "channel_id": f"{B}-whatsapp-1", "metric": "views",
            "value": 12.0, "unit": "count", "measure_class": "native", "window_start_at": W0, "window_end_at": W1,
            "observed_at": "2026-12-09T00:00:00.000Z", "source": "synthetic", "evidence_ref": f"synthetic:{oid}",
            "synthetic": True, "missing_reason": None}


def _metrics(client, headers, observations):
    r = client.post("/sandbox/v1/analytics/metrics", headers={**headers, **_idem()},
                    json={"window_start_at": W0, "window_end_at": W1, "observations": observations})
    assert r.status_code == 202, r.text
    return r.json()


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "lane D contract test"})


def _row(client, execution_id: str) -> dict:
    listed = client.get("/sandbox/v1/analytics/runs", headers=H_ED, params={"workflow": "W16"}).json()
    assert wire_errors(listed) == []
    return next(i for i in listed["items"] if i["execution_id"] == execution_id)


def test_analytics_summary_names_the_deciding_approver_only_once_decided(client):
    out = _metrics(client, H_BOTH, [_obs(f"b5d-{uuid.uuid4().hex[:8]}")])
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"], out
    # a fresh submission and a pending run carry no approver
    assert out["approver_id"] is None and out["approver_kind"] is None
    pending = _row(client, out["execution_id"])
    assert pending["approval_decision"] == "PENDING" and pending["approver_id"] is None
    assert pending["approver_kind"] is None
    # the requester cannot decide (approval separation unchanged); an independent approver can
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _row(client, out["execution_id"])["approver_id"] is None
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    decided = _row(client, out["execution_id"])
    assert decided["approval_decision"] == "GO"
    assert decided["approver_id"] == "actor-b5d-approver" and decided["approver_id"] != "actor-b5d-both"
    assert decided["approver_kind"] == "SANDBOX_SYNTHETIC"
    assert decided["applied"] is False and decided["published"] is False and decided["synthetic"] is True


def test_rejected_run_names_the_approver_and_held_run_has_none(client):
    out = _metrics(client, H_ED, [_obs(f"b5r-{uuid.uuid4().hex[:8]}")])
    assert _decide(client, out["approval_id"], H_APP, decision="reject").status_code == 200
    row = _row(client, out["execution_id"])
    assert row["approval_decision"] == "REJECTED" and row["approver_id"] == "actor-b5d-approver"
    held = _metrics(client, H_ED, [])
    assert held["status"] == "HELD" and held["approval_id"] is None
    row = _row(client, held["execution_id"])
    assert row["approver_id"] is None and row["approver_kind"] is None


def test_usage_controls_are_typed_and_the_cap_is_zero(client):
    assert client.get("/sandbox/v1/usage/controls").status_code == 401
    r = client.get("/sandbox/v1/usage/controls", headers=H_ED)
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d) == set(m.UsageControlsOut.model_fields)
    assert d["real_spend_cap_microcredits"] == 0 and d["unknown"] == "UNKNOWN" and d["synthetic"] is True
    assert len(d["gates"]) == 5 and d["billing_owner_role"] == "billing_owner"
    schema = client.get("/openapi.json").json()
    ref = schema["paths"]["/sandbox/v1/usage/controls"]["get"]["responses"]["200"]["content"]["application/json"]
    assert ref["schema"]["$ref"].endswith("/UsageControlsOut")


def test_credit_ledger_reservations_are_typed_rows(client):
    t = uuid.uuid4().hex[:10]
    r = client.post("/sandbox/v1/credits/runs", headers={**H_F, **_idem()},
                    json={"trigger": "authorized_request", "operations": [
                        {"op": "grant", "op_key": f"g-{t}", "amount_microcredits": 1000},
                        {"op": "reserve", "op_key": f"r-{t}", "amount_microcredits": 300,
                         "usage_record_id": f"usage-{t}"}]})
    assert r.status_code == 202, r.text
    led = client.get("/sandbox/v1/credits/ledger", headers=H_F)
    assert led.status_code == 200, led.text
    body = led.json()
    assert wire_errors(body) == []
    rows = body["reservations"]
    assert rows, body
    for row in rows:
        assert set(row) == set(m.CreditReservationOut.model_fields)
        assert isinstance(row["amount_microcredits"], int) and row["synthetic"] is True
    mine = next(x for x in rows if x["usage_record_id"] == f"usage-{t}")
    assert mine["state"] == "RESERVED" and mine["amount_microcredits"] == 300
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    items = schema["CreditLedgerOut"]["properties"]["reservations"]["items"]
    assert items["$ref"].endswith("/CreditReservationOut")
