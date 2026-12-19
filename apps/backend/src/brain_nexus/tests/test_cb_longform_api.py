"""Central Brain W08 long-form YouTube video over the sandbox API (specifications only; DB-backed).

Two brands of its own (inserted here) so knowledge counts never collide with other modules:
brand-a6 holds only the 5-item synthetic seed pack (too thin for a chaptered long-form video, so the
chapter script step holds and nothing is invented); brand-a7 adds four fuller synthetic items, so the
seven steps run to a pending human approval. Also: Studio ``long_video`` labels and the calendar's
``long_video`` -> W08 mapping. Nothing is rendered, uploaded or published.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, principal

B6, B7 = "brand-a6", "brand-a7"
PUB6, PUB7 = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB6: {"actor_id": "actor-a6-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B6},
    PUB7: {"actor_id": "actor-a7-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B7},
}
H6, H7 = {"Authorization": f"Bearer {PUB6}"}, {"Authorization": f"Bearer {PUB7}"}
OBJ = "Create an educational YouTube video explaining basic risk management in forex trading"
SRC = "manual:longform-test (synthetic; not client data)"
FULLER = (  # synthetic, general educational statements: no prices, figures, predictions or signals
    ("Risk management in practice",
     "Risk management means deciding in advance how much of your account you are prepared to lose on a single "
     "trade, and writing that limit down before you open any position at all."),
    ("Placing a stop-loss",
     "A stop-loss order closes a position at a pre-set level to limit a loss. Place it where your trade idea is "
     "proven wrong, not at a distance chosen only to feel comfortable."),
    ("Leverage in practice",
     "Leverage increases both potential gains and potential losses. A small move against a highly leveraged "
     "position can remove a large share of the account in a short time."),
    ("Sizing each position",
     "Position sizing links the distance to your stop-loss with the amount you are willing to risk, so every "
     "trade risks a similar, planned share of the account balance."),
)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b6, :t, 'Brand A6 (long-form tests)'), "
                       "(:b7, :t, 'Brand A7 (long-form tests)') ON CONFLICT DO NOTHING"), {"b6": B6, "b7": B7, "t": T1})
    mem = BrandMemory(db)
    for b in (B6, B7):
        ed = principal(actor=f"editor-{b}", roles=("brand_editor",), brand=b, prop=None, human=True)
        for kind, title, content, tags in seed.ITEMS:
            mem.add_knowledge(ed, b, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
        if b == B7:
            for title, content in FULLER:
                mem.add_knowledge(ed, b, kind="knowledge", title=title, content=content, source_ref=SRC,
                                  tags=seed.FOREX_TAGS)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _run(client, brand, headers):
    r = client.post("/sandbox/v1/brain/executions", headers={**headers, **_idem()},
                    json={"objective": OBJ, "brand_id": brand, "platform": "youtube",
                          "channel_id": f"{brand}-youtube-1", "format": "long_video"})
    assert r.status_code == 202, r.text
    return r.json()


def test_thin_knowledge_holds_at_chapter_script_without_inventing(client, admin_engine):
    v = _run(client, B6, H6)
    assert v["spec_workflow_id"] == "W08" and v["status"] == "HELD", v
    assert [s["capability_id"] for s in v["steps"]] == ["C058"] and v["steps"][0]["status"] == "HELD"
    assert "nothing is invented" in v["failure"]["message"] and v["approval_id"] is None
    with admin_engine.connect() as c:  # no approval request was written for a held plan
        n = c.execute(text("SELECT count(*) FROM approvals WHERE subject_ref LIKE :s"),
                      {"s": f"brain:{v['execution_id']}%"}).scalar_one()
    assert n == 0


def test_fuller_knowledge_runs_seven_steps_to_human_approval(client):
    v = _run(client, B7, H7)
    assert v["status"] == "AWAITING_APPROVAL" and v["spec_workflow_id"] == "W08" and v["approval_id"], v
    assert [s["capability_id"] for s in v["steps"]] == ["C058", "C022", "C052", "C031", "C056", "C027", "C039"]
    assert [s["role_id"] for s in v["steps"]] == ["A15", "A18", "A19", "A21", "A20", "A28", "A22"]
    res = v["result"]
    assert res["synthetic"] is True and res["approval_level"] == "L4_qualified_human"
    assert "Not financial advice" in res["payload"] and "Chapters:\n0:00 " in res["payload"]
    media = res["media"]
    assert media["format"].startswith("long-form") and media["rendered"] is False and media["version"] == 1
    assert len(media["chapters"]) >= 3 and media["chapters"][0]["timestamp"] == "0:00"
    assert media["profile"] == "sandbox.youtube_longform.v1" and media["duration_s"] > 60
    assert all(len(h) == 64 and h in res["payload"] for h in media["assets"].values())
    qa = next(s for s in v["steps"] if s["capability_id"] == "C039")["output"]
    assert qa["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and qa["defects"] == []
    for s in v["steps"]:  # tools stay inside each step's allowlist; no publish role in the plan
        ps = next(p for p in v["plan"]["steps"] if p["step_id"] == s["step_id"])
        assert set(s["tools_used"]) <= set(ps["allowed_tools"])
    assert not any(p["role_id"] == "A29" for p in v["plan"]["steps"])


def test_studio_long_video_labels_and_calendar_maps_to_w08(client):
    body = {"brand_id": B7, "platform": "youtube", "channel_id": f"{B7}-youtube-2", "format": "long_video",
            "brief": "Topic: Forex risk management\n\n" + OBJ, "engine": "central_brain"}
    r = client.post("/sandbox/v1/content-requests", headers={**H7, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    rec = client.get(f"/sandbox/v1/content-requests/{r.json()['request_id']}", headers=H7).json()
    assert rec["spec_workflow_id"] == "W08" and rec["status"] == "APPROVAL_PENDING", rec
    assert [s["step"] for s in rec["steps"]] == ["chapter_script", "storyboard", "longform_cut", "captions_qa",
                                                  "cover_variants", "metadata_candidate", "creative_qa",
                                                  "request_approval"]
    day = (date.today() + timedelta(days=40)).isoformat()
    e = client.post("/sandbox/v1/calendar/entries", headers={**H7, **_idem()}, json={
        "brand_id": B7, "channel_id": f"{B7}-youtube-3", "planned_date": day, "slot_local": "10:00",
        "topic": "Risk management explained in depth", "category": "forex", "format": "long_video"})
    assert e.status_code == 201, e.text
    assert e.json()["format"] == "long_video" and e.json()["workflow_id"] == "W08"
    bad = client.post("/sandbox/v1/calendar/entries", headers={**H7, **_idem()}, json={
        "brand_id": B7, "channel_id": f"{B7}-whatsapp-1", "planned_date": day, "slot_local": "11:00",
        "topic": "Risk management for WhatsApp", "category": "forex", "format": "long_video"})
    assert bad.status_code == 422 and bad.json()["error_code"] == "FORMAT_UNSUPPORTED"
