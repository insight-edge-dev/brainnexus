"""W26 policy and rights changes over the sandbox API (/sandbox/v1/policy/*), DB-backed.

Uses its own brand (brand-a4, inserted here) so the policies it writes never affect other modules.
Flow: approved + schedule-prepared WhatsApp draft and a pending one -> policy change (prohibited phrase
in the approved draft, YouTube disabled, a source licence expired) -> approval REVOKED, entry held,
prepared schedule cancelled, licensed knowledge retracted, the rest kept -> enforcement afterwards
(revoked approval cannot be decided, entry cannot be scheduled, YouTube drafting denied, a redraft with
the phrase is blocked by review) -> human confirms; entitlement requests held; override refused;
reject = append a revert; idempotency; isolation; append-only tables; audit chain; nothing published.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.app import create_app
from brain_nexus.core import audit
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import T1, T2, TOKEN_TABLE, TOKENS, principal

B4 = "brand-a4"
LICENSED = "licensed:test-feed-2026"
PUB = secrets.token_urlsafe(32)
APPR = secrets.token_urlsafe(32)
BOTH = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-pol-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B4},
    APPR: {"actor_id": "actor-pol-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B4},
    BOTH: {"actor_id": "actor-pol-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B4},
}
H = {"Authorization": f"Bearer {PUB}"}
H_APP = {"Authorization": f"Bearer {APPR}"}
H_BOTH = {"Authorization": f"Bearer {BOTH}"}
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / B1
H_T2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}  # T2 / B3
CAL, POL = "/sandbox/v1/calendar", "/sandbox/v1/policy"
START = date.today() + timedelta(days=5)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand A4 (policy tests)') ON CONFLICT DO NOTHING"),
                  {"b": B4, "t": T1})
    mem = BrandMemory(db)
    ed = principal(actor="editor-a4", roles=("brand_editor",), brand=B4, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, B4, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    lic = mem.add_knowledge(ed, B4, kind="knowledge", title="Licensed market note",
                            content="A licensed third-party note about session hours.", source_ref=LICENSED,
                            tags=("licensed-feed-only",))
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))
    c.licensed_item_id = str(lic)  # type: ignore[attr-defined]
    return c


def _entry(client, channel: str, day: date, topic: str, fmt: str = "text_post") -> dict:
    r = client.post(f"{CAL}/entries", headers={**H, **_idem()}, json={
        "brand_id": B4, "channel_id": channel, "planned_date": day.isoformat(), "slot_local": "10:00",
        "topic": topic, "category": "forex", "format": fmt})
    assert r.status_code == 201, r.text
    return r.json()


def _generate(client, entry_id: str) -> dict:
    r = client.post(f"{CAL}/entries/{entry_id}/generate", headers={**H, **_idem()})
    assert r.status_code == 202, r.text
    return r.json()


def _approval(client, approval_id: str, headers=H_APP) -> dict:
    return next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
                if i["approval_id"] == approval_id)


def _decide(client, approval_id: str, decision: str = "approve", headers=H_APP):
    a = _approval(client, approval_id, headers)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "policy test"})


def _payload(client, execution_id: str) -> str:
    return client.get(f"/sandbox/v1/brain/executions/{execution_id}", headers=H).json()["result"]["payload"]


def _phrase_only_in(a: str, b: str) -> str:
    """A three-word phrase of ``a`` that ``b`` does not contain (deterministic: the first one)."""
    words = [w.strip(".,:;!?*_()") for w in a.split()]
    for i in range(len(words) - 2):
        p = " ".join(words[i:i + 3])
        if len(p) > 12 and all(x.isalpha() for x in p.replace(" ", "").replace("-", "")) \
                and p.lower() in a.lower() and p.lower() not in b.lower():
            return p
    raise AssertionError("no distinguishing phrase")


def _change(client, rules, headers=H, **over):
    body = {"brand_id": B4, "kind": "platform_rule", "summary": "Platform rule update", "source_ref":
            "manual:policy-test", "rules": rules, **over}
    r = client.post(f"{POL}/changes", headers={**headers, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    return r.json()


def test_policy_change_revokes_holds_cancels_retracts_and_is_enforced(client, admin_engine, settings, db):
    # an approved, schedule-prepared draft and a pending one
    e1 = _entry(client, f"{B4}-whatsapp-1", START, "Risk management for forex beginners")
    g1 = _generate(client, e1["entry_id"])["execution"]
    assert g1["status"] == "AWAITING_APPROVAL", g1
    assert _decide(client, g1["approval_id"]).status_code == 200
    r = client.post(f"{CAL}/entries/{e1['entry_id']}/schedule", headers={**H, **_idem()})
    assert r.status_code == 202 and r.json()["execution"]["status"] == "PREPARED", r.text
    intent_id = r.json()["execution"]["intent_id"]
    e2 = _entry(client, f"{B4}-whatsapp-2", START + timedelta(days=1), "Stop loss orders explained")
    g2 = _generate(client, e2["entry_id"])["execution"]
    assert g2["status"] == "AWAITING_APPROVAL", g2
    phrase = _phrase_only_in(_payload(client, g1["execution_id"]), _payload(client, g2["execution_id"]))

    assert client.get(POL, headers=H).json()["current"] is None  # no brand policy yet
    out = _change(client, [{"rule": "prohibited_phrase", "value": phrase},
                           {"rule": "platform_disabled", "platform": "youtube"},
                           {"rule": "license_expired", "value": LICENSED}], kind="license_expiry")
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W26", out
    assert out["version"] == 1 and out["published"] is False
    assert out["revoked_approval_ids"] == [g1["approval_id"]]
    assert out["held_entry_ids"] == [e1["entry_id"]] and out["cancelled_intent_ids"] == [intent_id]
    assert out["retracted_item_ids"] == [client.licensed_item_id] and out["kept_count"] >= 1
    full = client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H).json()
    assert [s["capability_id"] for s in full["steps"]] == ["C046", "C034", "O41", "O46", "C040", "C035"]
    assert [s["role_id"] for s in full["steps"]] == ["A42", "A43", "A41", "A46", "A29", "A48"]
    assert full["steps"][4]["tools_used"] == ["idempotency store"]

    state = client.get(POL, headers=H).json()
    assert state["current"]["version"] == 1 and state["disabled_platforms"] == ["youtube"]
    assert state["current"]["policy_sha256"] == out["policy_sha256"]
    imp = client.get(f"{POL}/impacts", headers=H, params={"policy_id": out["policy_id"]}).json()["items"]
    assert {(i["subject_kind"], i["action"]) for i in imp} >= {("approval", "REVOKED"), ("calendar_entry", "HELD"),
                                                              ("schedule_intent", "CANCELLED"),
                                                              ("memory_item", "RETRACTED")}
    with admin_engine.connect() as c:
        a = c.execute(text("SELECT decision, revoked_by_policy, revoked_reason FROM approvals WHERE approval_id=:a"),
                      {"a": uuid.UUID(g1["approval_id"])}).one()
        assert a[0] == "REVOKED" and str(a[1]) == out["policy_id"] and "policy v1" in a[2]
        assert c.execute(text("SELECT state FROM schedule_intents WHERE intent_id=:i"),
                         {"i": uuid.UUID(intent_id)}).scalar_one() == "CANCELLED"
        assert c.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"),
                         {"a": uuid.UUID(g2["approval_id"])}).scalar_one() == "PENDING"  # kept
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"),
                         {"b": B4}).scalar_one() == 0
    assert client.get(f"{CAL}/entries/{e1['entry_id']}", headers=H).json()["entry"]["status"] == "REJECTED"
    assert _approval(client, g1["approval_id"])["hold_reason"] == "REVOKED_BY_POLICY"

    # enforcement afterwards
    r = _decide(client, g1["approval_id"])
    assert r.status_code == 409 and r.json()["error_code"] == "APPROVAL_REVOKED"
    r = client.post(f"{CAL}/entries/{e1['entry_id']}/schedule", headers={**H, **_idem()})
    assert r.status_code == 409 and r.json()["error_code"] == "NOT_APPROVED"
    yt = _entry(client, f"{B4}-youtube-1", START + timedelta(days=2), "Spread basics explained", "short_video")
    gy = _generate(client, yt["entry_id"])["execution"]
    assert gy["status"] == "DENIED" and gy["failure_code"] == "PLATFORM_DISABLED_BY_POLICY", gy
    redraft = _generate(client, e1["entry_id"])["execution"]  # same knowledge -> same phrase -> blocked
    assert redraft["status"] == "HELD" and "brand policy prohibits" in (redraft["failure_message"] or ""), redraft
    reader = principal(actor="reader-a4", roles=("agent",), brand=B4, prop=None)
    ids = {str(k["item_id"]) for k in BrandMemory(db).knowledge(reader, B4, ("knowledge",), (), 500)}
    assert ids and client.licensed_item_id not in ids  # retracted: never retrieved as current

    # the human confirms the version (the requester may not)
    r = _decide(client, out["approval_id"])
    assert r.status_code == 200 and r.json()["decision"] == "GO"
    with admin_engine.connect() as c:
        rows = [dict(x) for x in c.execute(text(
            "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log WHERE tenant_id=:t"
            " ORDER BY chain_index"), {"t": T1}).mappings()]
    assert audit.verify_chain_keys(rows, {settings.audit_key_id: settings.audit_hmac_key})[0]
    assert any(x["event"]["envelope"]["event_type"] == "policy.version_applied" for x in rows)


def test_policy_holds_entitlements_refuses_override_and_reverts(client):
    held = _change(client, [{"rule": "platform_enabled", "platform": "youtube"}])
    assert held["status"] == "HELD" and "entitlement" in (held["failure_message"] or ""), held
    unknown = _change(client, [{"rule": "other", "value": "a new rule nobody classified"}])
    assert unknown["status"] == "HELD" and "unknown rule" in (unknown["failure_message"] or "")
    before = client.get(POL, headers=H).json()["current"]
    v = (before or {}).get("version", 0)

    over = _change(client, [{"rule": "required_disclosure", "platform": "whatsapp",
                             "value": "Educational content only."}], headers=H_BOTH, override_veto=True,
                   kind="manual_review")
    assert over["status"] == "AWAITING_APPROVAL" and over["override_requested"] and over["override_refused"]
    assert over["version"] == v + 1
    r = _decide(client, over["approval_id"], headers=H_BOTH)  # the requester cannot confirm its own change
    assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL"
    r = _decide(client, over["approval_id"], decision="reject")
    assert r.status_code == 200
    state = client.get(POL, headers=H).json()
    assert state["current"]["version"] == v + 2 and "revert" in state["current"]["summary"]
    assert {x["rule_id"] for x in state["current"]["rules"]} == {x["rule_id"] for x in (before or {}).get("rules", [])}
    assert [x["version"] for x in state["versions"]][:3] == [v + 2, v + 1, v]


def test_policy_api_validation_idempotency_and_isolation(client):
    body = {"brand_id": B4, "kind": "platform_rule", "summary": "Same change", "source_ref": "manual:x",
            "rules": [{"rule": "prohibited_phrase", "value": "zz unique phrase zz"}]}
    key = {"Idempotency-Key": f"idem-{uuid.uuid4()}"}
    a = client.post(f"{POL}/changes", headers={**H, **key}, json=body)
    b = client.post(f"{POL}/changes", headers={**H, **key}, json=body)
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    c = client.post(f"{POL}/changes", headers={**H, **key}, json={**body, "summary": "Different"})
    assert c.status_code == 409
    assert client.post(f"{POL}/changes", headers=H, json=body).status_code == 400  # no Idempotency-Key
    bad = client.post(f"{POL}/changes", headers={**H, **_idem()},
                      json={**body, "rules": [{"rule": "platform_disabled"}]})  # needs a platform
    assert bad.status_code == 422
    assert client.post(f"{POL}/changes", headers={**H_APP, **_idem()}, json=body).status_code == 403  # role
    assert client.get(POL, headers={}).status_code == 401
    for h in (H1, H_T2):  # another brand / another tenant
        r = client.get(POL, headers=h, params={"brand_id": B4})
        assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
        assert client.post(f"{POL}/changes", headers={**h, **_idem()}, json=body).status_code == 403


def test_policy_tables_are_append_only_and_tenant_scoped(admin_engine, db):
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM policy_versions WHERE brand_id=:b"), {"b": B4}).scalar_one()
    assert n >= 1
    for stmt in ("UPDATE policy_versions SET summary='x'", "DELETE FROM policy_impacts"):
        with pytest.raises(DBAPIError):
            with admin_engine.begin() as c:
                c.execute(text(stmt))
    with db.scoped(T2, None) as conn:  # forced RLS: the other tenant sees nothing
        assert conn.execute(text("SELECT count(*) FROM policy_versions")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM policy_impacts")).scalar_one() == 0
