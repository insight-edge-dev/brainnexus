"""Mission 40 recovery S6B over the sandbox API (DB-backed; brand-s6b-w15 / brand-s6b-w17, inserted here).

W15 (``/journeys``): each S6B variant runs all seven steps with its capability at its step. Without registry entries
every variant holds (fail closed). After an independent human approved the destination, consent and link-rule entries,
the C044 (``cta_copy_placement``) and C125 (``conversion_ingestion``) runs reach their pending independent approval and
the C126 (``attribution_privacy``) run holds PENDING_OWNER (no retention period recorded); a request without a variant
still runs C121/C122. W17 (``/analytics/attribution``, ``link_tag_validation``): without an ACTIVE link rule every tag
counts unlinked (UNATTRIBUTED, never guessed) and a tracking identifier is rejected; after an approved link rule the
tagged outcome is attributed; the default plan is unchanged. Nothing is published.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE
from brain_nexus.tests.test_cb_b6f_pipeline import DATA
from brain_nexus.tests.wire_rules import wire_errors

B15, B17 = "brand-s6b-w15", "brand-s6b-w17"
ED15, AP15, ED17, AP17 = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED15: {"actor_id": "actor-s6b-editor-15", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B15,
           "human": True},
    AP15: {"actor_id": "actor-s6b-approver-15", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B15,
           "human": True},
    ED17: {"actor_id": "actor-s6b-editor-17", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B17,
           "human": True},
    AP17: {"actor_id": "actor-s6b-approver-17", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B17,
           "human": True},
}
H15, A15, H17, A17 = ({"Authorization": f"Bearer {t}"} for t in (ED15, AP15, ED17, AP17))
URL = DATA["W15"]["ctas"][0]["url"]
BODY = {**DATA["W15"], "ctas": [{**DATA["W15"]["ctas"][0], "surface": "description", "video_format": "long"}],
        "tags": [{"cta_id": "c1", "params": ["source", "medium", "campaign"]}], "funnel_stage_order": ["s1"],
        "funnel_events": [{"stage_id": "s1", "count": 3, "source": "manual"}]}
VARIANT_STEP = {"cta_copy_placement": (3, "C044"), "conversion_ingestion": (5, "C125"),
                "attribution_privacy": (5, "C126")}
W0, W1 = "2026-12-01T00:00:00.000Z", "2026-12-08T00:00:00.000Z"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B15, B17):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand S6B (Mission 40 recovery tests)')"
                           " ON CONFLICT DO NOTHING"), {"b": b, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _approve_entry(client, reg, key, value, author, reviewer):
    e = client.post(f"/sandbox/v1/registries/{reg}/entries", headers={**author, **_idem()},
                    json={"subject_key": key, "value": value, "action": "RECORD"})
    assert e.status_code == 201, e.text
    r = client.post(f"/sandbox/v1/registries/{reg}/entries/{e.json()['entry_id']}/review",
                    headers={**reviewer, **_idem()}, json={"decision": "approve"})
    assert r.status_code == 201 and r.json()["status"] == "ACTIVE", r.text


def _journey(client, body):
    r = client.post("/sandbox/v1/journeys/runs", headers={**H15, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == [] and out["published"] is False and out["applied"] is False, out
    assert out["spec_workflow_id"] == "W15" and len(out["steps"]) == 7, out
    return out


def _no_publication(admin_engine, brand):
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": brand}).scalar_one() == 0


def test_w15_variants_over_the_api(client, admin_engine):
    for fmt, (idx, cap) in VARIANT_STEP.items():  # registries unknown: fail closed
        out = _journey(client, {**BODY, "variant": fmt})
        assert out["status"] == "HELD" and out["approval_id"] is None, out
        assert out["steps"][idx - 1]["capability_id"] == cap
    for reg, key, value in (("destination", URL, {"regulated": False}),
                            ("consent", "youtube", {"basis": "consent recorded by brand",
                                                    "purpose": "campaign measurement"}),
                            ("link_rule", "youtube", {"links_allowed": True})):
        _approve_entry(client, reg, key, value, H15, A15)
    for fmt, (idx, cap) in VARIANT_STEP.items():
        out = _journey(client, {**BODY, "variant": fmt})
        step = out["steps"][idx - 1]
        assert step["capability_id"] == cap and [s["step"] for s in out["steps"]] == list(range(1, 8))
        if cap == "C126":  # the attribution retention period is an owner decision
            assert out["status"] == "HELD" and out["failure_code"] == "PENDING_OWNER", out
            assert any("no retention period" in h for h in step["holds"])
        else:
            assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"] and step["holds"] == [], out
    refused = _journey(client, {**BODY, "variant": "cta_copy_placement",
                                "ctas": [{**BODY["ctas"][0], "label": "Hurry, last chance to read"}]})
    assert any("aggressive or pressure wording" in f for f in refused["steps"][2]["findings"])
    default = _journey(client, BODY)
    assert [s["capability_id"] for s in default["steps"]] == ["C043", "C013", "C121", "O41", "C122", "C040", "C127"]
    bad = client.post("/sandbox/v1/journeys/runs", headers={**H15, **_idem()}, json={**BODY, "variant": "ig_cta"})
    assert bad.status_code == 422
    _no_publication(admin_engine, B15)


def _ev(eid, kind="click", at="2026-12-02T10:00:00.000Z", tag="yt-short-7"):
    return {"event_id": eid, "kind": kind, "occurred_at": at, "source": "manual_evidence",
            "evidence_ref": f"manual:{eid}", "synthetic": False, "consent": "granted", "link_tag": tag,
            "origin_platform": "youtube", "content_ref": "short-7"}


def _events():
    t = uuid.uuid4().hex[:8]  # fresh ids: W17 ignores replayed event ids across runs
    return [_ev(f"c-{t}"), _ev(f"o-{t}", "verified_outcome", "2026-12-02T12:00:00.000Z"),
            _ev(f"g-{t}", tag="yt-gclid-1")]


def _attribution(client, events, **extra):
    r = client.post("/sandbox/v1/analytics/attribution", headers={**H17, **_idem()},
                    json={"window_start_at": W0, "window_end_at": W1, "events": events, **extra})
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == [] and out["spec_workflow_id"] == "W17" and out["published"] is False, out
    return out


def test_w17_link_tag_validation_over_the_api(client, admin_engine):
    unknown = _attribution(client, _events(), variant="link_tag_validation")
    assert unknown["status"] == "AWAITING_APPROVAL", unknown
    assert [c["status"] for c in unknown["report"]["attribution"]] == ["UNATTRIBUTED"]
    assert all(f.get("link_tag") in (None, "unlinked") for f in unknown["report"]["funnels"])
    log = unknown["report"]["rejection_log"]
    assert any(x["kind"] == "REJECTED" and "tracking identifier" in " ".join(x["reasons"]) for x in log), log
    default = _attribution(client, _events())  # default plan (C125 at step 1): unchanged
    assert [c["status"] for c in default["report"]["attribution"]] == ["ATTRIBUTED_TAGGED_LINK"]
    _approve_entry(client, "link_rule", "youtube", {"links_allowed": True}, H17, A17)
    ok = _attribution(client, _events(), variant="link_tag_validation")
    assert ok["status"] == "AWAITING_APPROVAL" and ok["approval_id"], ok
    assert [c["status"] for c in ok["report"]["attribution"]] == ["ATTRIBUTED_TAGGED_LINK"]
    assert any(x["kind"] == "REJECTED" for x in ok["report"]["rejection_log"])  # the click id stays refused
    bad = client.post("/sandbox/v1/analytics/metrics", headers={**H17, **_idem()},
                      json={"window_start_at": W0, "window_end_at": W1, "variant": "link_tag_validation"})
    assert bad.status_code == 422  # W16 has no variant
    _no_publication(admin_engine, B17)
