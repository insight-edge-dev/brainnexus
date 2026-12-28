"""W29 universal usage metering and cost DNA over the sandbox API (DB-backed; brand-use29, inserted here).

Append-only intake: a request+meter line is deduplicated (identical repeat = no-op, different body = 409),
failed usage is recorded, an untraced line and real (non-synthetic) spend are refused (spend cap 0), a
reservation must exist. Rate cards are versioned (a version is never rewritten), invoice duplicates are ignored
and corrections keep the old entry. A run executes five steps and ends PENDING an independent human (the
requester cannot approve); invoice discrepancies are OPEN escalations for the billing owner. Another brand
cannot see the lines; the tables grant SELECT, INSERT only and refuse UPDATE/DELETE.
"""

from __future__ import annotations

import re
import secrets
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.test_m41_lb_cloudinary_store import png
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-use29"
ED, APPR, BOTH, WHOLE, BILL, BILL_B = (secrets.token_urlsafe(32) for _ in range(6))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-use-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-use-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    WHOLE: {"actor_id": "actor-use-whole", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": None, "human": True},
    BOTH: {"actor_id": "actor-use-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
}
for _t, _b in ((BILL, None), (BILL_B, B)):  # what the suppliers cost is not for everybody (Mission 46)
    TABLE[_t] = {"actor_id": f"actor-use-billing-{_b}", "roles": ["billing_approver"], "tenant_id": T1, "brand_id": _b, "human": True}
H, H_APP, H_BOTH, H_WHOLE, H_BILL, H_BILL_B = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH, WHOLE, BILL, BILL_B))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
U = "/sandbox/v1/usage"
EXE = "77777777-7777-4777-8777-777777777777"
TABLES = ("usage_records", "usage_rate_cards", "usage_fx_records", "usage_invoice_entries", "usage_escalations")


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand USE29 (usage tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _line(req: str, **over):
    base = {"provider_id": "mock", "request_id": req, "line_id": "l1", "meter": "units", "unit": "unit",
            "quantity": "100", "outcome": "SUCCEEDED", "execution_id": EXE, "task_id": "task-29",
            "asset_sha256": "b" * 64, "source": "SYNTHETIC", "synthetic": True,
            "occurred_at": "2026-12-10T10:00:00.000Z"}
    base.update(over)
    return base


def _post(client, path, body, headers=H):
    return client.post(f"{U}{path}", headers={**headers, **_idem()}, json=body)


def _priced(client, run: dict, headers) -> dict:
    """The same run as a person reads it who may see what the suppliers cost; whoever started it got no amount."""
    assert run["total_inr"] is None and run["shares"] == [] and all(e["invoiced"] is None and e["metered"] is None for e in run["escalations"])
    r = client.get(f"{U}/runs", headers=headers, params={"brand_id": B})
    return next(x for x in r.json()["items"] if x["execution_id"] == run["execution_id"])


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "usage test"})


def test_controls(client):
    assert client.get(f"{U}/controls").status_code == 401
    d = client.get(f"{U}/controls", headers=H).json()
    assert d["real_spend_cap_microcredits"] == 0 and d["unknown"] == "UNKNOWN" and len(d["gates"]) == 5
    assert d["billing_owner_role"] == "billing_owner"


def test_usage_lines_dedup_failed_recorded_and_real_spend_denied(client, admin_engine):
    req = f"req-{uuid.uuid4().hex[:8]}"
    r1 = _post(client, "/records", _line(req))
    assert r1.status_code == 201, r1.text
    out = r1.json()
    assert out["duplicate"] is False and out["usage_record_id"].startswith("ur-") and not wire_errors(out)
    r2 = _post(client, "/records", _line(req))
    assert r2.status_code == 200 and r2.json()["duplicate"] is True
    assert r2.json()["usage_record_id"] == out["usage_record_id"]
    assert _post(client, "/records", _line(req, quantity="101")).json()["error_code"] == "USAGE_CONFLICT"
    # Mission 45 (contract K19): the account the order was placed with, a reference; a key is no reference
    acc = _post(client, "/records", _line(f"{req}-a", provider_account_ref="account:main"))
    assert acc.status_code == 201 and acc.json()["provider_account_ref"] == "account:main", acc.text
    assert _post(client, "/records", _line(f"{req}-b", provider_account_ref="two words")).status_code == 422
    failed = _post(client, "/records", _line(f"{req}-f", outcome="FAILED", quantity="3"))
    assert failed.status_code == 201 and failed.json()["outcome"] == "FAILED"
    unknown = _post(client, "/records", _line(f"{req}-u", quantity=None))
    assert unknown.status_code == 201 and unknown.json()["quantity"] == "UNKNOWN"  # never 0
    assert _post(client, "/records", _line(f"{req}-t", execution_id=None, task_id=None)).json()["error_code"] == \
        "TRACE_REQUIRED"
    real = _post(client, "/records", _line(f"{req}-r", source="RECORDED_EXPORT", synthetic=False, quantity="5"))
    assert real.status_code == 409 and real.json()["error_code"] == "REAL_SPEND_DENIED"
    res = _post(client, "/records", _line(f"{req}-x", reservation_id=str(uuid.uuid4())))
    assert res.json()["error_code"] == "RESERVATION_MISMATCH"
    with admin_engine.begin() as c:
        n = c.execute(text("SELECT count(*) FROM usage_records WHERE tenant_id=:t AND request_id LIKE :r"),
                      {"t": T1, "r": f"{req}%"}).scalar_one()
        denied = c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                                " event->'envelope'->>'event_type' = 'usage.record.denied'"), {"t": T1}).scalar_one()
    assert n == 4 and denied >= 1  # the line, the one with its account, the failed and the unknown line; denial audited
    listed = client.get(f"{U}/records", headers=H).json()
    assert not wire_errors(listed) and any(i["usage_record_id"] == out["usage_record_id"] for i in listed["items"])
    other = client.get(f"{U}/records", headers=H1).json()["items"]
    assert all(i["usage_record_id"] != out["usage_record_id"] for i in other)  # another brand never sees it


def test_rate_versions_append_only_and_invoice_corrections(client):
    rc = {"rate_card_id": "rc-mock-29", "provider_id": "mock", "meter": "units", "unit": "unit", "version": 1,
          "rate_per_unit": "0.002", "currency": "USD", "effective_from": "2026-12-01T00:00:00.000Z",
          "source": "SYNTHETIC", "source_ref": "synthetic fixture rc-mock-29 v1", "synthetic": True}
    assert _post(client, "/rate-cards", rc).status_code in (200, 201)
    assert _post(client, "/rate-cards", rc).json()["duplicate"] is True
    assert _post(client, "/rate-cards", {**rc, "rate_per_unit": "0.003"}).json()["error_code"] == "RATE_VERSION_EXISTS"
    v2 = _post(client, "/rate-cards", {**rc, "version": 2, "rate_per_unit": "0.004",
                                       "effective_from": "2026-12-20T00:00:00.000Z", "source_ref": "fixture v2"})
    assert v2.status_code in (200, 201) and v2.json()["version"] == 2
    versions = [x for x in client.get(f"{U}/rate-cards", headers=H).json()["items"] if x["rate_card_id"] == "rc-mock-29"]
    assert [v["version"] for v in versions] == [1, 2] and versions[0]["rate_per_unit"].startswith("0.002")
    fx = {"from_currency": "USD", "rate": "83.5", "as_of": "2026-12-01T00:00:00.000Z", "source": "SYNTHETIC",
          "source_ref": "synthetic FX fixture"}
    assert _post(client, "/fx-records", fx).status_code in (200, 201)
    inv = {"provider_id": "mock", "invoice_id": f"inv-{uuid.uuid4().hex[:6]}", "line_id": "1", "revision": 1,
           "meter": "units", "quantity": "100", "amount": "0.9", "currency": "USD",
           "period_start": "2026-12-01T00:00:00.000Z", "period_end": "2026-12-31T00:00:00.000Z", "source": "SYNTHETIC"}
    first = _post(client, "/invoices", inv)
    assert first.status_code == 201 and not wire_errors(first.json())
    assert _post(client, "/invoices", inv).json()["duplicate"] is True  # duplicate invoice ignored
    assert _post(client, "/invoices", {**inv, "amount": "0.8"}).json()["error_code"] == "INVOICE_REVISION_EXISTS"
    corr = _post(client, "/invoices", {**inv, "revision": 2, "amount": "0.95"})
    assert corr.status_code == 201 and corr.json()["entry_id"] != first.json()["entry_id"]  # old entry kept


def test_run_ends_pending_independent_human_and_escalates_discrepancy(client, admin_engine):
    r = client.post(f"{U}/runs", headers={**H_BOTH, **_idem()},
                    json={"period_start": "2026-12-01T00:00:00.000Z", "period_end": "2026-12-31T00:00:00.000Z",
                          "trace_execution_id": EXE})
    assert r.status_code == 202, r.text
    out = r.json()
    assert not wire_errors(out)
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W29", out
    assert out["failed_lines"] >= 1 and out["unique_lines"] >= 3 and _priced(client, out, H_BILL)["total_inr"] == "UNKNOWN"  # unknown line
    assert out["spend_committed"] is False and out["published"] is False and out["synthetic"] is True
    assert out["escalations"] and all(e["owner_role"] == "billing_owner" and e["status"] == "OPEN"
                                      for e in out["escalations"])
    with admin_engine.begin() as c:
        n = c.execute(text("SELECT count(*) FROM usage_escalations WHERE tenant_id=:t AND execution_id=CAST(:e AS uuid)"),
                      {"t": T1, "e": out["execution_id"]}).scalar_one()
    assert n == len(out["escalations"])
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    runs = client.get(f"{U}/runs", headers=H).json()
    assert not wire_errors(runs) and any(x["execution_id"] == out["execution_id"] for x in runs["items"])
    assert client.post(f"{U}/runs", headers={**H1, **_idem()}, json={
        "brand_id": B, "period_start": "2026-12-01T00:00:00.000Z",
        "period_end": "2026-12-31T00:00:00.000Z"}).json()["error_code"] == "SCOPE_DENIED"


def _stored(db, tmp_path, brand: str, w: int) -> int:
    """A stored file of a brand (a synthetic picture), kept and registered the way an upload is; its size in bytes."""
    data = png(f"stored-{brand}-{uuid.uuid4()}", w, w)
    st = LocalAssetStore(tmp_path / "store")
    sha = st.put(T1, brand, data, Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True), label="stored size").sha256
    mj.register_outputs(db, st, T1, brand, [sha], actor_id="actor-use-editor", actor_human=True, roles=None)
    return len(data)


def test_a_shared_cost_is_shared_by_what_each_brand_stores(client, db, admin_engine, tmp_path):
    b2, day = f"brand-use29-{uuid.uuid4().hex[:6]}", "2026-10-1"  # a month of its own: only the lines made here
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Second brand (stored size)')"), {"b": b2, "t": T1})
    before = {x["brand_id"]: x["bytes"] for x in client.get(f"{U}/basis/stored-size", headers=H_WHOLE).json()["brands"]}
    assert before[b2] == 0
    first, second = _stored(db, tmp_path, B, 60), _stored(db, tmp_path, b2, 20)
    seen = client.get(f"{U}/basis/stored-size", headers=H_WHOLE)
    assert seen.status_code == 200 and not wire_errors(seen.json())
    size = {x["brand_id"]: x["bytes"] for x in seen.json()["brands"]}
    assert size[B] == before[B] + first and size[b2] == second and seen.json()["total_bytes"] == sum(size.values())
    mark = f"shared-{uuid.uuid4().hex[:6]}"  # the shared line belongs to no brand and names none
    rc = {"rate_card_id": f"rc-{mark}", "provider_id": f"mock-{mark}", "meter": "units", "unit": "unit", "version": 1, "rate_per_unit": "2",
          "currency": "INR", "effective_from": "2026-10-01T00:00:00.000Z", "source": "SYNTHETIC", "source_ref": "stored size fixture", "synthetic": True}
    assert _post(client, "/rate-cards", rc).status_code == 201
    line = _line(f"req-{mark}", provider_id=f"mock-{mark}", quantity="50", execution_id=None, asset_sha256=None, occurred_at=f"{day}0T10:00:00.000Z")
    shared = _post(client, "/records", line, H_WHOLE)
    assert shared.status_code == 201 and shared.json()["brand_id"] is None, shared.text
    month = {"brand_id": B, "period_start": f"{day}0T00:00:00.000Z", "period_end": f"{day}1T00:00:00.000Z"}
    both = _post(client, "/runs", {**month, "basis_from": "stored_size", "allocation_basis": [{"brand_id": B, "weight": "1"}]}, H_WHOLE)
    assert both.status_code == 422  # a typed weight beside the measured size
    for path in ("get", "post"):  # one brand never sees what the others store
        r = client.get(f"{U}/basis/stored-size", headers=H) if path == "get" else _post(client, "/runs", {**month, "basis_from": "stored_size"})
        assert (r.status_code, r.json()["error_code"]) == (403, "SCOPE_DENIED")
    made = _post(client, "/runs", {**month, "basis_from": "stored_size"}, H_WHOLE)
    assert made.status_code == 202, made.text
    out = made.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["allocation_decision"] == "ALLOCATED" and out["allocation_balanced"] is True, out
    assert out["allocation_basis_from"] == "stored_size" and out["allocation_basis_measured_at"]
    share = {x["brand_id"]: Decimal(x["share_inr"]) for x in _priced(client, out, H_BILL)["shares"]}
    assert sum(share.values()) == Decimal("100") and set(share) == {b for b, n in size.items() if n}  # nothing stored, nothing carried
    whole = sum(size.values())  # every share is the exact part of the cost, to the last kept digit (six places of a rupee)
    assert {b: abs(v - Decimal(100) * size[b] / whole) < Decimal("0.000001") for b, v in share.items()} == dict.fromkeys(share, True)
    # the same record, read by a person of one brand: the other brands' sizes and shares are not in it, wherever it is read
    mine = _priced(client, out, H_BILL_B)
    assert [x["brand_id"] for x in mine["shares"]] == [B] and mine["others_redacted"] is True
    full = client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H)
    assert full.status_code == 200 and b2 not in full.text
    assert not re.findall(r" INR(?! conversion)|share_inr|rate_per_unit", full.text)  # "rate and INR conversion" is the name of a step
    assert b2 in client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H_BILL).text
    typed = _post(client, "/runs", {**month, "allocation_basis": [{"brand_id": B, "weight": "1"}]}, H_WHOLE).json()
    assert typed["allocation_basis_from"] == "supplied" and typed["allocation_basis_measured_at"] is None


@pytest.mark.parametrize("table", TABLES)
def test_usage_tables_are_append_only_and_rls_forced(db, admin_engine, settings, table):
    with admin_engine.begin() as c:
        privs = {r[0] for r in c.execute(text(
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE table_name=:t AND grantee=:g"),
            {"t": table, "g": settings.db.app_role}).all()}
        forced = c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname=:t"),
                           {"t": table}).scalar_one()
    assert privs == {"SELECT", "INSERT"} and forced is True
    for stmt in (f"UPDATE {table} SET tenant_id = tenant_id", f"DELETE FROM {table}"):
        with pytest.raises(ProgrammingError) as ei:
            with db.scoped(T1) as c:
                c.execute(text(stmt))
        assert "permission denied" in str(ei.value)
