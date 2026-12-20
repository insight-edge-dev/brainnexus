"""Central Brain V1 over the sandbox API (/sandbox/v1/brain/* and Studio ``engine=central_brain``).

Uses brand-a2 so it never collides with the brand-a1 knowledge/version assertions in test_cb_execution.
Covers: registry status ladder is honest (65 registered, only tested pairs executable), auth required,
idempotent submit (202 → 200 replay → 409 conflict), cross-brand / cross-tenant denial, list/get isolation,
Studio opt-in path ending in a pending human approval, and the approval decision recorded in brand memory;
W09 YouTube Shorts (7 executable steps, manifest-only media) ending in a pending human approval.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B1, B2, P_B2, T1, TOKEN_TABLE, TOKENS, principal

PUB2 = secrets.token_urlsafe(32)
APP2 = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB2: {"actor_id": "actor-a2-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B2,
           "property_id": P_B2},
    APP2: {"actor_id": "actor-a2-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B2,
           "property_id": None},
}
H2 = {"Authorization": f"Bearer {PUB2}"}            # T1 / B2 / P_B2
H2_APP = {"Authorization": f"Bearer {APP2}"}        # T1 / B2 approver (human reviewer, not the author)
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}       # T1 / B1
H_T2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}  # T2 / B3
CH2 = f"{B2}-whatsapp-1"
YT2 = f"{B2}-youtube-1"
YT_OBJ = "Create an educational YouTube short explaining basic risk management in forex trading"
OBJ = "Create educational WhatsApp content explaining basic risk management in forex trading"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _body(**over):
    base = {"objective": OBJ, "brand_id": B2, "property_id": P_B2, "platform": "whatsapp", "channel_id": CH2}
    base.update(over)
    return base


@pytest.fixture(scope="module")
def client(db, settings):
    mem = BrandMemory(db)
    ed = principal(actor="editor-a2", roles=("brand_editor",), brand=B2, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, B2, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def test_registry_endpoint_reports_honest_status(client):
    assert client.get("/sandbox/v1/brain/registry").status_code == 401
    r = client.get("/sandbox/v1/brain/registry", headers=H2)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["llm_reasoning"] is False and b["routing"] == "deterministic_rules_v1" and b["synthetic"] is True
    assert len(b["agents"]) == 65 and len(b["registry_sha256"]) == 64
    executable = sorted(a["role_id"] for a in b["agents"] if a["status"] == "EXECUTABLE")
    # W12 + W09 + W05 + W14 (A29 prepare-only); W26 adds A41 A46 A48; W04 adds A09 A38 (W10/W20/W08 add none);
    # W21 adds A40 A50 A51 A52 A53 A54; W23 adds A44 A45 A47; W22 adds A61 A62 A63 A64 A65 (A45 also has W22);
    # W07 adds A55 (A44 also has W07); batch 2: A16 (W06/W11 fact-check), W01 A01 A02, W19 A37, W11 A17 A24 A25
    # (W06 and W24 add capabilities or variants only); Batch 4 lane E: W02 adds A05, W03 adds A06 A08 A11
    # Batch 6 lane F: W13 adds A23 A26, W15 adds A33 A34
    assert executable == ["A01", "A02", "A03", "A04", "A05", "A06", "A07", "A08", "A09", "A10", "A11", "A12", "A13", "A14", "A15", "A16", "A17", "A18",
                          "A19", "A20", "A21", "A22", "A23", "A24", "A25", "A26", "A27", "A28", "A29", "A30", "A31", "A33", "A34", "A35", "A36", "A37",
                          "A38", "A39", "A40", "A41",
                          "A42", "A43", "A44", "A45", "A46", "A47", "A48", "A49", "A50", "A51", "A52", "A53", "A54",
                          "A55", "A56", "A57", "A58", "A59", "A60",  # Batch 7 lane D: A49 A56-A60 (W21 reviews)
                          "A61", "A62", "A63", "A64", "A65"]
    assert all(a["status"] == "REGISTERED" for a in b["agents"] if a["role_id"] not in executable)
    assert b["agents"][0]["status"] == "EXECUTABLE"  # executable first


def test_submit_idempotent_and_awaits_human_approval(client):
    h = {**H2, **_idem(), "X-Correlation-ID": "corr-brain-api-1"}
    r1 = client.post("/sandbox/v1/brain/executions", headers=h, json=_body())
    assert r1.status_code == 202, r1.text
    v = r1.json()
    assert v["status"] == "AWAITING_APPROVAL" and v["approval_id"] and v["synthetic"] is True
    assert v["spec_workflow_id"] == "W12" and v["correlation_id"] == "corr-brain-api-1"
    assert [s["capability_id"] for s in v["steps"]] == ["C018", "C096", "C036", "C034"]
    assert seed.ITEMS and "Not financial advice" in v["result"]["payload"]

    r2 = client.post("/sandbox/v1/brain/executions", headers=h, json=_body())
    assert r2.status_code == 200 and r2.json()["execution_id"] == v["execution_id"]
    assert len(r2.json()["steps"]) == 4  # replay never re-runs steps
    r3 = client.post("/sandbox/v1/brain/executions", headers=h, json=_body(objective=OBJ + " for beginners"))
    assert r3.status_code == 409 and r3.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    r4 = client.post("/sandbox/v1/brain/executions", headers=H2, json=_body())
    assert r4.status_code == 400 and r4.json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"

    lst = client.get("/sandbox/v1/brain/executions", headers=H2).json()
    assert v["execution_id"] in [i["execution_id"] for i in lst["items"]]
    got = client.get(f"/sandbox/v1/brain/executions/{v['execution_id']}", headers=H2)
    assert got.status_code == 200 and got.json()["events"]


def test_scope_isolation(client):
    r = client.post("/sandbox/v1/brain/executions", headers={**H1, **_idem()}, json=_body())  # B1 actor, B2 body
    assert r.status_code == 403
    r = client.post("/sandbox/v1/brain/executions", headers={**H_T2, **_idem()}, json=_body())
    assert r.status_code == 403
    r = client.post("/sandbox/v1/brain/executions", headers={**H2, **_idem()}, json={**_body(), "extra": 1})
    assert r.status_code == 422
    own = client.post("/sandbox/v1/brain/executions", headers={**H2, **_idem()}, json=_body()).json()
    for h in (H1, H_T2):
        assert client.get(f"/sandbox/v1/brain/executions/{own['execution_id']}", headers=h).status_code == 404
        items = client.get("/sandbox/v1/brain/executions", headers=h).json()["items"]
        assert own["execution_id"] not in [i["execution_id"] for i in items]
    assert client.get("/sandbox/v1/brain/executions/not-a-uuid", headers=H2).status_code == 404


def test_signal_request_denied_without_steps(client):
    r = client.post("/sandbox/v1/brain/executions", headers={**H2, **_idem()},
                    json=_body(objective="Send a buy signal for EURUSD with entry and target"))
    assert r.status_code == 202
    v = r.json()
    assert v["status"] == "DENIED" and v["steps"] == [] and v["approval_id"] is None


def test_studio_central_brain_path_and_approval_feedback(client, admin_engine):
    body = {"brand_id": B2, "property_id": P_B2, "platform": "whatsapp", "channel_id": CH2,
            "brief": "Topic: Forex risk management\n\n" + OBJ, "format": "text", "engine": "central_brain"}
    r = client.post("/sandbox/v1/content-requests", headers={**H2, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    created = r.json()
    assert created["status"] == "APPROVAL_PENDING"
    rec = client.get(f"/sandbox/v1/content-requests/{created['request_id']}", headers=H2).json()
    assert rec["engine"] == "central_brain" and rec["brain_execution_id"]
    names = [s["step"] for s in rec["steps"]]
    assert names[:5] == ["editorial_brief", "generate_draft", "adapt_for_channel", "claims_and_compliance",
                         "request_approval"]
    assert {s["status"] for s in rec["steps"][5:]} <= {"NOT_REACHED", "BLOCKED_BY_POLICY"}
    assert rec["approval"]["status"] == "PENDING" and rec["draft"]
    assert rec["claim_check"]["status"] == "HOLD_FOR_HUMAN_APPROVAL"

    appr = rec["approval"]
    r = client.post(f"/sandbox/v1/approvals/{appr['approval_id']}/decision", headers={**H2_APP, **_idem()},
                    json={"decision": "reject", "asset_hash": appr["asset_hash"], "note": "tighten the intro"})
    assert r.status_code == 200, r.text
    ex = client.get(f"/sandbox/v1/brain/executions/{rec['brain_execution_id']}", headers=H2).json()
    approval_events = [e for e in ex["events"] if e["kind"] == "approval"]
    assert len(approval_events) == 1 and approval_events[0]["payload"]["decision"] == "REJECTED"
    with admin_engine.connect() as c:
        fb = c.execute(text("SELECT content, created_by FROM memory_items WHERE item_id=:i"),
                       {"i": uuid.UUID(approval_events[0]["payload"]["feedback_item_id"])}).one()
    assert "tighten the intro" in fb[0] and fb[1] == "actor-a2-approver"


def test_studio_default_engine_unchanged(client):
    body = {"brand_id": B2, "property_id": P_B2, "platform": "whatsapp", "channel_id": CH2,
            "brief": "Short synthetic brief for the sandbox workflow.", "format": "text"}
    r = client.post("/sandbox/v1/content-requests", headers={**H2, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    rec = client.get(f"/sandbox/v1/content-requests/{r.json()['request_id']}", headers=H2).json()
    assert rec["engine"] == "sandbox_workflow" and rec["brain_execution_id"] is None


def test_youtube_short_runs_w09_and_awaits_human_approval(client):
    r = client.post("/sandbox/v1/brain/executions", headers={**H2, **_idem()},
                    json=_body(objective=YT_OBJ, platform="youtube", channel_id=YT2))
    assert r.status_code == 202, r.text
    v = r.json()
    assert v["status"] == "AWAITING_APPROVAL" and v["spec_workflow_id"] == "W09" and v["approval_id"]
    assert [s["capability_id"] for s in v["steps"]] == ["C021", "C022", "C051", "C031", "C056", "C027", "C039"]
    assert all(s["status"] in ("DRAFT", "COMPLETED", "NEEDS_REVIEW") for s in v["steps"])
    assert sum(s["timeout_s"] * s["max_attempts"] for s in v["plan"]["steps"]) <= v["plan"]["limits"]["total_timeout_s"]
    res = v["result"]
    assert "Not financial advice" in res["payload"] and res["synthetic"] is True
    assert res["approval_level"] == "L4_qualified_human"
    media = res["media"]
    assert media["rendered"] is False and media["shots"] >= 3 and media["caption_cues"] >= media["shots"]
    assert set(media["assets"]) == {"storyboard", "render_manifest", "captions", "cover"}
    assert all(len(h) == 64 and h in res["payload"] for h in media["assets"].values())
    qa = next(s for s in v["steps"] if s["capability_id"] == "C039")["output"]
    assert qa["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and qa["asset_sha256"] == res["payload_sha256"]
    assert qa["defects"] == []
    # no step used a tool outside its plan allowlist, and no publish role exists in this plan
    for s in v["steps"]:
        ps = next(p for p in v["plan"]["steps"] if p["step_id"] == s["step_id"])
        assert set(s["tools_used"]) <= set(ps["allowed_tools"])
    assert not any(p["role_id"] == "A29" for p in v["plan"]["steps"])


def test_studio_youtube_central_brain_short(client):
    body = {"brand_id": B2, "property_id": P_B2, "platform": "youtube", "channel_id": YT2,
            "brief": "Topic: Forex risk management\n\n" + YT_OBJ, "format": "short_video", "engine": "central_brain"}
    r = client.post("/sandbox/v1/content-requests", headers={**H2, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    rec = client.get(f"/sandbox/v1/content-requests/{r.json()['request_id']}", headers=H2).json()
    assert rec["status"] == "APPROVAL_PENDING" and rec["engine"] == "central_brain"
    assert [s["step"] for s in rec["steps"]] == ["short_script", "storyboard", "shorts_cut", "captions_qa",
                                                  "cover_variants", "metadata_candidate", "creative_qa",
                                                  "request_approval"]
    assert rec["claim_check"]["status"] == "HOLD_FOR_HUMAN_APPROVAL"
    assert rec["approval"]["status"] == "PENDING" and len(rec["approval"]["asset_hash"]) == 64
    assert "for youtube" in rec["optimization_proposal"]["summary"]
    assert rec["spec_workflow_id"] == "W09" and rec["media"]["rendered"] is False and rec["media"]["srt"]


def test_youtube_off_scope_channel_refused(client):
    r = client.post("/sandbox/v1/brain/executions", headers={**H2, **_idem()},
                    json=_body(objective=YT_OBJ, platform="youtube", channel_id=f"{B2}-youtube-9"))
    v = r.json()
    assert r.status_code == 202 and v["status"] == "DENIED" and v["steps"] == []
