"""W23 security isolation and credentials lifecycle over the sandbox API (DB-backed; brand-sec23, inserted here).

An editor onboards a connector credential *reference* -> five executable steps (grant, credential status,
isolation verdict with the forced-RLS probe, containment, recovery) -> one PENDING approval; the requester
cannot approve it (SELF_APPROVAL), an independent approver can, and the connector then shows ACTIVE. A
rotation keeps privileges, a suspected leak opens an incident and, once approved, revokes the reference
(never reused). Cross-brand references, tools outside the grantee's allowlist and a publish scope are denied
and logged with no approval. A raw secret is refused at the boundary and appears in no response, execution,
event, audit or idempotency row. Nothing is applied to a vault, provider or connector.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core import rc4_projection as rp
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.redaction import scan
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-sec23"
CONN, CONN2 = f"{B}-youtube-1", f"{B}-whatsapp-1"
REF = f"vault://sandbox/{T1}/{B}/{CONN}/yt-oauth-a"
REF2 = f"vault://sandbox/{T1}/{B}/{CONN}/yt-oauth-b"
# Built at runtime (never a real credential); the test proves it is stored nowhere.
RAW = "client_secret=" + "Qe8" + "w" * 14 + "R4" + "v" * 9 + "7"
ED, APPR, BOTH = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-sec-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-sec-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-sec-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
SEC = "/sandbox/v1/security"
NOW = datetime.now(timezone.utc).replace(microsecond=0)
ISSUED = (NOW - timedelta(days=1)).strftime("%Y-%m-%dT%H:%MZ")
EXPIRES = (NOW + timedelta(days=60)).strftime("%Y-%m-%dT%H:%MZ")


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _body(**over):
    base = {"brand_id": B, "event": "onboarding", "connector_id": CONN, "credential_ref": REF,
            "grantee_role_id": "A27", "operations": ["read_metadata", "prepare_schedule"],
            "issued_at": ISSUED, "expires_at": EXPIRES,
            "description": "Onboard the sandbox YouTube connector credential reference"}
    base.update(over)
    return base


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand SEC23 (security tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "security test"})


def _post(client, headers=H, **over):
    return client.post(f"{SEC}/credential-events", headers={**headers, **_idem()}, json=_body(**over))


def _connector(client, cid=CONN):
    return next((c for c in client.get(f"{SEC}/credentials", headers=H).json()["connectors"]
                 if c["connector_id"] == cid), None)


def test_controls_are_labelled_sandbox_config(client):
    assert client.get(f"{SEC}/controls").status_code == 401
    d = client.get(f"{SEC}/controls", headers=H).json()
    assert {o["operation"] for o in d["operations"] if not o["grantable"]} == {"publish", "account_admin"}
    assert len(d["gates"]) == 5 and "verify" in d["note"] and d["rotation_max_days"] == 90


def test_onboarding_needs_an_independent_approver_then_is_active(client):
    r = _post(client, H_BOTH, retention_days=30)
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W23", out
    assert out["grant_decision"] == "PROPOSED" and out["privilege_expansion"] is True
    assert out["isolation_verdict"] == "PASS" and out["probes_passed"] == out["probes_total"] == 10  # incl. RLS
    assert out["credential_status"] == "PENDING_ACTIVATION" and out["restore_state"] == "READY_FOR_HUMAN_APPROVAL"
    assert out["applied_to_real_system"] is False and out["published"] is False and REF not in r.text
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    c = _connector(client)
    assert c["state"] == "ACTIVE" and c["ref_fingerprint"] == out["ref_fingerprint"]
    # minute-precision request timestamps are served in the console's ms-Z wire form (validateWire)
    assert c["issued_at"].endswith(":00.000Z") and c["rotation_due_at"].endswith(".000Z")
    assert wire_errors(client.get(f"{SEC}/credentials", headers=H).json()) == [] and wire_errors(out) == []
    detail = client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H).json()
    assert wire_errors({"result": detail["result"], "steps": detail["steps"]}) == []
    assert [s["role_id"] for s in out["steps"]] == [s["role_id"] for s in detail["plan"]["steps"]]
    assert c["operations"] == ["read_metadata", "prepare_schedule"] and "ROTATION_OVERDUE" not in c["flags"]
    ev = next(x for x in client.get(f"{SEC}/events", headers=H).json()["items"]
              if x["execution_id"] == out["execution_id"])
    assert ev["approval_decision"] == "GO"
    # Mission 45 (contract K11): how long data read with this access may be kept, as the requester stated it
    with client.app.state.sandbox.db.scoped(T1, B) as conn:
        k11 = [x for x in rp.records(conn, T1, B, "K11", limit=50) if "delete_after_days:30" in str(x)]
    assert len(k11) == 1
    dup = _post(client)  # the connector already has an approved credential
    assert dup.json()["status"] == "HELD" and dup.json()["grant_decision"] == "DENY"


def test_rotation_then_leak_revokes_and_reference_is_never_reused(client):
    if _connector(client) is None or _connector(client)["state"] != "ACTIVE":
        out = _post(client).json()
        _decide(client, out["approval_id"], H_APP)
    rot = _post(client, event="rotation", credential_ref=REF2, rotation_method="provider_console").json()
    assert rot["status"] == "AWAITING_APPROVAL" and rot["grant_action"] == "ROTATE", rot
    assert rot["credential_status"] == "ROTATION_PLANNED" and rot["privilege_expansion"] is False
    assert _decide(client, rot["approval_id"], H_APP).status_code == 200
    leak = _post(client, event="suspected_leak", credential_ref=None, operations=[], exposure_surfaces=["log"],
                 availability_overrides=["disable_rls"], description="Reference seen in a debug log line").json()
    assert leak["status"] == "AWAITING_APPROVAL" and leak["incident_id"] and leak["incident_severity"] == "high"
    assert leak["connector_action"] == "PAUSE" and leak["restore_state"] == "AWAITING_CONTAINMENT"
    assert leak["refused_overrides"] == ["disable_rls"]
    assert any(a["action"].startswith("revoke") and a["requires_human"] for a in leak["containment_actions"])
    assert _decide(client, leak["approval_id"], H_APP).status_code == 200
    assert _connector(client)["state"] == "REVOKED"
    again = _post(client, credential_ref=REF2).json()  # onboarding with the revoked reference
    assert again["status"] == "HELD" and any("never reused" in x for x in again["reasons"])


def test_unauthorized_attempts_are_denied_and_logged(client, admin_engine):
    cases = [(dict(connector_id=CONN2, credential_ref=f"vault://sandbox/{T1}/brand-a1/{CONN2}/x"), "cross-brand"),
             (dict(connector_id=CONN2, credential_ref=f"vault://sandbox/{T1}/{B}/{CONN2}/x",
                   tools=["publish to any platform"]), "least privilege"),
             (dict(connector_id=CONN2, credential_ref=f"vault://sandbox/{T1}/{B}/{CONN2}/x",
                   operations=["publish"]), "live publishing is OFF")]
    for over, words in cases:
        out = _post(client, **over).json()
        assert out["status"] == "HELD" and out["grant_decision"] == "DENY" and out["denied_attempt"] is True, out
        assert out["approval_id"] is None and any(words in x for x in out["reasons"]), out
        with admin_engine.connect() as c:
            n = c.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'task_id' = :e"
                               " AND event->'envelope'->>'event_type' = 'brain.step.held'"),
                          {"e": out["execution_id"]}).scalar_one()
        assert n >= 1  # deny and log


def test_the_guardian_warns_about_the_dates_of_a_decided_key_and_an_undecided_leak(client, db):
    """Mission 45, T27: read from the decided records. A plan nobody decided changes nothing; a renewal ends the alert."""
    from brain_nexus.core.guardian import access_records as AR

    cid = f"{B}-youtube-2"
    ref = f"vault://sandbox/{T1}/{B}/{cid}/yt-oauth-"

    def kinds(at: datetime) -> list[str]:
        AR.check(db, T1, at)
        with db.scoped(T1) as conn:
            rows = conn.execute(text("SELECT kind, title, detail, link FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND state='open'"
                                     " AND subject_id=:c ORDER BY kind"), {"t": T1, "s": AR.SOURCE, "c": cid}).all()
        assert "vault://" not in str(rows) and all(r[3] == "/security" for r in rows)
        return [r[0] for r in rows]

    first = _post(client, connector_id=cid, credential_ref=ref + "a").json()
    assert first["status"] == "AWAITING_APPROVAL", first
    later = NOW + timedelta(days=61)
    assert kinds(later) == []  # nobody decided: there is no key yet
    assert _decide(client, first["approval_id"], H_APP).status_code == 200
    assert kinds(NOW) == [] and kinds(NOW + timedelta(days=50)) == ["access.ends"] and kinds(later) == ["access.ended"]
    assert kinds(NOW + timedelta(days=95)) == ["access.ended", "access.old"]
    renewed = _post(client, event="rotation", connector_id=cid, credential_ref=ref + "b", issued_at=ISSUED, rotation_method="provider_console",
                    expires_at=(NOW + timedelta(days=400)).strftime("%Y-%m-%dT%H:%MZ")).json()
    assert kinds(later) == ["access.ended"]  # asked for, not decided
    assert _decide(client, renewed["approval_id"], H_APP).status_code == 200
    assert kinds(later) == []
    leak = _post(client, event="suspected_leak", connector_id=cid, credential_ref=None, operations=[], exposure_surfaces=["log"],
                 description="Reference seen in a debug log line").json()
    assert kinds(NOW) == ["access.leak"]
    assert _decide(client, leak["approval_id"], H_APP).status_code == 200
    assert kinds(later) == []  # withdrawn: no key is left that could end


def test_raw_secret_is_refused_and_stored_nowhere(client, admin_engine):
    k = _idem()
    r = client.post(f"{SEC}/credential-events", headers={**H, **k},
                    json=_body(connector_id=CONN2, description=f"here is the key {RAW}"))
    assert r.status_code == 422 and RAW not in r.text and "raw secret-like value refused" in r.text
    r2 = client.post(f"{SEC}/credential-events", headers={**H, **_idem()},
                     json=_body(connector_id=CONN2, credential_ref=RAW))
    assert r2.status_code == 422 and RAW not in r2.text
    for path in (f"{SEC}/events", f"{SEC}/credentials", "/sandbox/v1/brain/executions", "/sandbox/v1/approvals"):
        resp = client.get(path, headers=H_BOTH)
        assert RAW not in resp.text, path
    with admin_engine.connect() as c:
        for table in ("brain_executions", "brain_execution_events", "audit_log", "idempotency_keys", "approvals"):
            n = c.execute(text(f"SELECT count(*) FROM {table} t WHERE t::text LIKE :s"),
                          {"s": f"%{RAW[-12:]}%"}).scalar_one()
            assert n == 0, table
        rows = c.execute(text("SELECT result, steps FROM brain_executions WHERE brand_id=:b"), {"b": B}).all()
    assert rows and all(scan({"result": r[0], "steps": r[1]}) == [] for r in rows)  # nothing secret-like stored


def test_scope_roles_and_idempotency(client):
    assert _post(client, H1).status_code == 403  # another brand's principal
    assert client.get(f"{SEC}/credentials", headers=H1, params={"brand_id": B}).status_code == 403
    assert _post(client, H_APP).status_code == 403  # approver role cannot file
    assert _post(client, connector_id="brand-a1-youtube-1").status_code == 404
    assert client.post(f"{SEC}/credential-events", headers=H, json=_body()).json()["error_code"] == \
        "IDEMPOTENCY_KEY_REQUIRED"
    k = _idem()
    body = _body(connector_id=CONN2, credential_ref=f"vault://sandbox/{T1}/{B}/{CONN2}/wa-1")
    a = client.post(f"{SEC}/credential-events", headers={**H, **k}, json=body)
    b = client.post(f"{SEC}/credential-events", headers={**H, **k}, json=body)
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    c = client.post(f"{SEC}/credential-events", headers={**H, **k}, json={**body, "description": "something else"})
    assert c.status_code == 409
    assert client.post(f"{SEC}/credential-events", headers={**H, **_idem()},
                       json={**body, "secret_value": "x"}).status_code == 422  # no field for a secret
    assert client.post("/sandbox/v1/brain/executions", headers={**H, **_idem()},
                       json={"objective": "Credential lifecycle", "brand_id": B, "platform": "security",
                             "channel_id": "security"}).status_code == 422  # only through the typed request
