"""W07 Creative Think Tank over the sandbox API (DB-backed; brands brand-t7a and brand-t7b, inserted here).

brand-t7a holds the synthetic seed pack (approved knowledge, tone, guideline); brand-t7b holds one knowledge
item only. A publisher asks for a session -> six executable steps -> one PENDING approval of the decision; the
requester cannot approve it (SELF_APPROVAL), an independent approver can, and the approver's identity is
recorded on the execution. A growth/compliance conflict ends in a block with no approval; too little approved
knowledge holds with MISSING_CONTEXT; another brand's knowledge item cannot be cited; another brand's principal
cannot read the sessions. No brand-memory item is written, nothing is produced or published.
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
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS, principal
from brain_nexus.tests.wire_rules import wire_errors

BA, BB = "brand-t7a", "brand-t7b"
PUB, APPR, BOTH, PUB_B = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-tt-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": BA},
    APPR: {"actor_id": "actor-tt-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    BOTH: {"actor_id": "actor-tt-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    PUB_B: {"actor_id": "actor-tt-pub-b", "roles": ["publisher"], "tenant_id": T1, "brand_id": BB},
}
H, H_APP, H_BOTH, H_B = ({"Authorization": f"Bearer {t}"} for t in (PUB, APPR, BOTH, PUB_B))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
TT = "/sandbox/v1/think-tank"
GOOD = {"title": "Stop-loss and position size series",
        "summary": "Explain how a stop-loss order and position size limit the loss on a single trade."}
BLOCKED = {"title": "Guaranteed results challenge",
           "summary": "A guaranteed system: a written trading plan and journal plus a stop-loss order on every trade."}
JOURNAL = {"title": "Trading journal habit",
           "summary": "Keep a trade journal to review decisions and avoid emotional trades."}
STATE: dict[str, str] = {}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _body(brand=BA, **over):
    base = {"brand_id": brand, "question": "Which beginner series should lead next month's plan?",
            "trigger": "material_disagreement", "perspectives": ["growth", "editorial", "brand", "evidence"],
            "options": [GOOD, BLOCKED, JOURNAL], "outcome_criteria": ["beginner questions answered"],
            "target_platform": "youtube", "target_format": "short_video"}
    base.update(over)
    return base


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'Brand T7A (think tank tests)'), "
                       "(:b, :t, 'Brand T7B (think tank tests)') ON CONFLICT DO NOTHING"), {"a": BA, "b": BB, "t": T1})
    mem = BrandMemory(db)
    ed = principal(actor=f"editor-{BA}", roles=("brand_editor",), brand=BA, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, BA, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    edb = principal(actor=f"editor-{BB}", roles=("brand_editor",), brand=BB, prop=None, human=True)
    STATE["b_item"] = str(mem.add_knowledge(edb, BB, kind="knowledge", title="Stop-loss orders",
                                            content="A stop-loss order closes a position at a pre-set level.",
                                            source_ref=seed.SOURCE_REF, tags=seed.FOREX_TAGS))
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _memory_count(admin_engine, brand: str) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b"), {"b": brand}).scalar_one()


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "think tank test"})


def test_pool_lists_existing_roles_and_gates(client):
    assert client.get(f"{TT}/pool").status_code == 401
    d = client.get(f"{TT}/pool", headers=H).json()
    assert [p["lens"] for p in d["participants"]] == ["growth", "compliance", "editorial", "audience", "brand",
                                                     "evidence"]
    assert d["max_rounds"] == 2 and d["max_participants"] == 6 and len(d["gates"]) == 6 and d["synthetic"] is True


def test_session_ends_pending_an_independent_named_human(client, admin_engine):
    before = _memory_count(admin_engine, BA)
    r = client.post(f"{TT}/sessions", headers={**H_BOTH, **_idem()}, json=_body())
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W07", out
    assert out["outcome"] == "EVIDENCE_LEADER" and out["leading_option_id"] == "opt-1" and out["votes_decide"] is False
    # option IDs are values, never wire keys: votes is a list of {option_id, votes} (console validateWire)
    assert wire_errors(out) == [] and all(set(v) == {"option_id", "votes"} for v in out["votes"])
    assert len(out["steps"]) == 6 and out["steps"][0]["role_id"] == "A03"
    assert out["review_disposition"] == "HOLD_FOR_HUMAN_APPROVAL" and out["published"] is False
    assert {o["option_id"]: o["status"] for o in out["options"]}["opt-2"] == "BLOCKED"
    assert len(out["alternatives"]) == 3 and out["rounds_used"] <= 2 and out["record_id"]
    assert {p["lens"] for p in out["participants"]} == {"growth", "compliance", "editorial", "brand", "evidence"}
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    ex = client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H).json()
    appr = [e for e in ex["events"] if e["kind"] == "approval"]
    assert appr and appr[-1]["payload"]["think_tank"]["approver_id"] == "actor-tt-approver"  # approver identity
    assert ex["result"]["kind"] == "think_tank_direction" and ex["result"]["synthetic"] is True
    listed = client.get(f"{TT}/sessions", headers=H).json()["items"]
    mine = next(x for x in listed if x["execution_id"] == out["execution_id"])
    assert mine["approval_decision"] == "GO" and mine["session_id"] == out["session_id"]
    assert _memory_count(admin_engine, BA) == before  # nothing written to brand memory


def test_growth_compliance_conflict_ends_in_block(client):
    out = client.post(f"{TT}/sessions", headers={**H, **_idem()},
                      json=_body(options=[BLOCKED], perspectives=["growth"])).json()
    assert out["status"] == "HELD" and out["outcome"] == "NO_COMPLIANT_PROPOSAL", out
    assert out["approval_id"] is None and out["decision_title"] is None and out["rounds_used"] <= 2
    assert "BLOCK" in (out["failure_message"] or "")


def test_thin_knowledge_holds_and_cross_brand_refs_are_rejected(client):
    thin = client.post(f"{TT}/sessions", headers={**H_B, **_idem()}, json=_body(brand=BB)).json()
    assert thin["status"] == "HELD" and (thin["failure_message"] or "").startswith("MISSING_CONTEXT"), thin
    assert thin["approval_id"] is None
    cross = client.post(f"{TT}/sessions", headers={**H, **_idem()},
                        json=_body(options=[{**GOOD, "knowledge_refs": [STATE["b_item"]]}, JOURNAL])).json()
    opt = next(o for o in cross["options"] if o["option_id"] == "opt-1")
    assert opt["rejected_refs"] and opt["rejected_refs"][0]["ref"] == STATE["b_item"]
    assert STATE["b_item"] not in opt["support_ids"]


def test_refusals_scope_and_idempotency(client):
    assert client.post(f"{TT}/sessions", headers={**H1, **_idem()}, json=_body()).status_code == 403
    assert client.get(f"{TT}/sessions", headers=H1, params={"brand_id": BA}).status_code == 403
    assert client.post(f"{TT}/sessions", headers={**H_APP, **_idem()}, json=_body()).status_code == 403
    assert client.post(f"{TT}/sessions", headers=H, json=_body()).json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"
    assert client.post(f"{TT}/sessions", headers={**H, **_idem()}, json=_body(max_rounds=3)).status_code == 422
    assert client.post(f"{TT}/sessions", headers={**H, **_idem()},
                       json=_body(perspectives=["astrology"])).status_code == 422
    k = _idem()
    a = client.post(f"{TT}/sessions", headers={**H, **k}, json=_body())
    b = client.post(f"{TT}/sessions", headers={**H, **k}, json=_body())
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    assert client.post(f"{TT}/sessions", headers={**H, **k}, json=_body(question="Something else?")).status_code == 409
    prohibited = client.post(f"{TT}/sessions", headers={**H, **_idem()},
                             json=_body(question="Which buy signals should we send today?")).json()
    assert prohibited["status"] == "DENIED" and prohibited["approval_id"] is None


def test_step_timeout_escalates_to_a_human_and_holds(client, db, settings, admin_engine):
    """W07 exceptions: "Timeout ... -> escalate/hold; failed agent output not silently ignored". A step that
    exceeds its timeout on every allowed attempt ends HELD (not FAILED) with an escalation recorded in the
    database (an allowed event kind), and no approval is written."""
    from brain_nexus.agents.central_brain.contracts import (ExecutionLimits, ObjectiveRequest, ThinkTankOptionIn,
                                                             ThinkTankParams)
    from brain_nexus.agents.central_brain.service import CentralBrain

    body = _body()
    params = ThinkTankParams(question=body["question"], trigger=body["trigger"],
                             perspectives=tuple(body["perspectives"]),
                             options=tuple(ThinkTankOptionIn(title=o["title"], summary=o["summary"])
                                           for o in body["options"]),
                             outcome_criteria=tuple(body["outcome_criteria"]),
                             target_platform="youtube", target_format="short_video")
    req = ObjectiveRequest(objective=f"Hold a think tank session for brand {BA}: {params.question}", brand_id=BA,
                           platform="think_tank", channel_id="think_tank", format="decision", think_tank=params)
    brain = CentralBrain(db, settings, limits=ExecutionLimits(step_timeout_s=1, max_attempts_per_step=1))
    p = principal(actor="actor-tt-pub", roles=("publisher",), brand=BA, prop=None)
    _, view = brain.submit(p, req, f"idem-{uuid.uuid4()}", "corr-tt-timeout", inject={"s1": {"sleep_s": 2.5}})
    assert view["status"] == "HELD" and view["failure"]["failure_class"] == "TIMEOUT", view["failure"]
    esc = view["failure"]["escalation"]
    assert esc["escalated_to"] == "human" and esc["automatic_retry"] is False and view["approval_id"] is None
    with admin_engine.connect() as c:
        kinds = c.execute(text("SELECT kind FROM brain_execution_events WHERE execution_id=:e"
                               " AND payload->>'event' = 'escalation'"), {"e": view["execution_id"]}).scalars().all()
    assert kinds == ["approval"]
