"""Mission 43: a PROPOSED annex over the sandbox API (DB-backed; brand-a2): OFF by default; when
switched on, a finished W03 research run gives a finished W05 portfolio run one advisory record and changes nothing
else about it."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.app import create_app
from brain_nexus.config.routing_proposals import ENV_VAR
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B2, P_B2, T1, TOKEN_TABLE, TOKENS, principal
from brain_nexus.tests.test_research_api import sig, src
from brain_nexus.tests.wire_rules import wire_errors

ED, ALL, CL = (secrets.token_urlsafe(32) for _ in range(3))
TABLE = {**TOKEN_TABLE,
         ED: {"actor_id": "actor-m43an-ed", "roles": ["brand_editor", "publisher"], "tenant_id": T1, "brand_id": B2,
              "property_id": P_B2},
         ALL: {"actor_id": "actor-m43an-all", "roles": ["brand_editor", "publisher"], "tenant_id": T1, "brand_id": B2},
         CL: {"actor_id": "actor-m43an-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B2}}
H, H_CL = {"Authorization": f"Bearer {ED}"}, {"Authorization": f"Bearer {CL}"}
H_ALL = {"Authorization": f"Bearer {ALL}"}  # the whole brand
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / another brand
BASE = "/sandbox/v1/brain/proposed-annexes"
ONE, LEDGER = "RA-A11-C007-W05", "RA-A08-C008-W05"


def _k(h, key=None):
    return {**h, "Idempotency-Key": key or f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.connect() as c:
        have = c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'"), {"b": B2}
                         ).scalar_one()
    if not have:
        ed = principal(actor="editor-a2", roles=("brand_editor",), brand=B2, prop=None, human=True)
        for kind, title, content, tags in seed.ITEMS:
            BrandMemory(db).add_knowledge(ed, B2, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF,
                                          tags=tags)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


@pytest.fixture(scope="module")
def runs(client):
    """(W05 portfolio execution, W03 research execution) of one brand, both finished."""
    r = client.post("/sandbox/v1/calendar/plan", headers=_k(H), json={
        "brand_id": B2, "property_id": P_B2, "start_date": (date.today() + timedelta(days=83)).isoformat(),
        "horizon_days": 2, "channel_ids": [f"{B2}-whatsapp-1"], "research_inputs": []})
    assert r.status_code == 202, r.text
    s = client.post("/sandbox/v1/research/signals", headers=_k(H), json={
        "sources": [src(), src("s-news", category="news")], "signals": [sig(f"m43{uuid.uuid4().hex[:6]}")]})
    assert s.status_code == 202, s.text
    assert (r.json()["spec_workflow_id"], s.json()["spec_workflow_id"]) == ("W05", "W03")
    return r.json()["execution_id"], s.json()["execution_id"]


def _get(client, eid):
    r = client.get(f"/sandbox/v1/brain/executions/{eid}", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def _run(client, runs, pid=ONE, headers=H, key=None, **over):
    return client.post(f"{BASE}/{pid}/runs", headers=_k(headers, key), json={
        "brand_id": B2, "target_execution_id": runs[0], "source_execution_id": runs[1], **over})


def test_an_annex_is_off_by_default_and_advisory_when_on(client, runs, monkeypatch, admin_engine):
    monkeypatch.delenv(ENV_VAR, raising=False)
    listed = client.get(BASE, headers=H).json()
    assert wire_errors(listed) == [] and len(listed["annexes"]) == 25
    assert {(a["enabled"], a["status"]) for a in listed["annexes"]} == {(False, "PROPOSED")}
    r = _run(client, runs)
    assert (r.status_code, r.json()["error_code"]) == (409, "PROPOSAL_DISABLED")
    before = [_get(client, e) for e in runs]
    assert not [e for e in before[0]["events"] if "proposed_annex" in (e["payload"] or {})]

    monkeypatch.setenv(ENV_VAR, ONE)
    r = _run(client, runs, key="annex-1")
    assert r.status_code == 201, r.text
    out = r.json()
    assert wire_errors(out) == []
    assert (out["advisory"], out["proposal_status"], out["synthetic"]) == (True, "PROPOSED", True)
    assert out["run_status"] in ("COMPLETED", "NEEDS_REVIEW") and out["output"]
    again = _run(client, runs, key="annex-1")
    assert again.status_code == 200 and again.json() == out  # one record per key

    after = [_get(client, e) for e in runs]
    assert after[1] == before[1]  # the source run is only read
    ev = [e for e in after[0]["events"] if "proposed_annex" in (e["payload"] or {})]
    assert len(ev) == 1 and (ev[0]["kind"], ev[0]["role_id"], ev[0]["capability_id"]) == ("routing", "A11", "C007")
    assert ev[0]["payload"]["source_execution_id"] == runs[1]
    assert {k: v for k, v in after[0].items() if k not in ("events", "updated_at")} == \
        {k: v for k, v in before[0].items() if k not in ("events", "updated_at")}  # no plan, step, approval or status
    assert after[0]["events"][:len(before[0]["events"])] == before[0]["events"]


def test_an_annex_checks_scope_role_and_both_executions(client, runs, monkeypatch):
    monkeypatch.setenv(ENV_VAR, f"{ONE},{LEDGER}")

    def refused(status, code, r):
        assert (r.status_code, r.json()["error_code"]) == (status, code), r.text

    assert _run(client, runs, headers=H_CL).status_code == 403
    refused(403, "SCOPE_DENIED", _run(client, runs, headers=H1))
    refused(404, "NOT_FOUND", _run(client, runs, pid="RA-A42-C037-W04"))  # not placeable: no such annex
    refused(409, "PROPOSAL_DISABLED", _run(client, runs, pid="RA-A11-C015-W05"))
    refused(409, "WRONG_WORKFLOW", _run(client, (runs[1], runs[1])))
    refused(409, "WRONG_WORKFLOW", _run(client, (runs[0], runs[0])))
    refused(404, "NOT_FOUND", _run(client, (runs[0], str(uuid.uuid4()))))
    refused(422, "VALIDATION_FAILED", _run(client, runs, source_execution_id=None))
    assert _run(client, runs, pid=LEDGER, key="annex-2").status_code == 201
    refused(409, "IDEMPOTENCY_CONFLICT", _run(client, runs, key="annex-2"))  # the key belongs to the other annex
    monkeypatch.setenv("BN_ENV", "staging")
    refused(409, "PROPOSAL_DISABLED", _run(client, runs))


@pytest.fixture
def style(db, admin_engine):
    """The approved colours of the brand, for this test only: other tests count the notes of this brand."""
    kind, title, content, tags = seed.VISUAL_ITEMS[0]
    ed = principal(actor="editor-a2", roles=("brand_editor",), brand=B2, prop=None, human=True)

    def add() -> None:
        BrandMemory(db).add_knowledge(ed, B2, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    yield add
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM memory_items WHERE brand_id=:b AND title=:t"), {"b": B2, "t": title})


def test_scenes_and_a_look_are_put_beside_a_finished_piece_and_a_decision(client, monkeypatch, style):
    """Mission 46 (C022 for W06, C023 for W07): PROPOSED, only when switched on, and the run stays exactly as it was."""
    scenes, look = "RA-A18-C022-W06", "RA-A18-C023-W07"
    e = client.post("/sandbox/v1/calendar/entries", headers=_k(H), json={
        "brand_id": B2, "property_id": P_B2, "channel_id": f"{B2}-whatsapp-3", "category": "education",
        "planned_date": (date.today() + timedelta(days=87)).isoformat(), "slot_local": "07:45",
        "topic": "Forex risk management basics as scenes"})
    assert e.status_code == 201, e.text
    r = client.post("/sandbox/v1/pipeline/runs", headers=_k(H), json={"brand_id": B2, "entry_id": e.json()["entry_id"]})
    assert r.status_code == 202 and r.json()["final"]["status"] == "AWAITING_APPROVAL", r.text
    piece, text_hash = r.json()["final"]["execution_id"], r.json()["final"]["asset_sha256"]
    good = {"title": "Stop-loss and position size series",
            "summary": "Explain how a stop-loss order and position size limit the loss on a single trade."}
    journal = {"title": "Trading journal habit", "summary": "Keep a trade journal to review decisions and avoid emotional trades."}
    ask_team = lambda who=H_ALL: client.post("/sandbox/v1/think-tank/sessions", headers=_k(who), json={  # noqa: E731
        "brand_id": B2, "question": "Which beginner series should lead next month's plan?", "trigger": "material_disagreement",
        "perspectives": ["growth", "editorial", "brand", "evidence"], "options": [good, journal],
        "outcome_criteria": ["beginner questions answered"], "target_platform": "youtube", "target_format": "short_video"})
    assert ask_team(H).status_code == 403  # a question about the whole brand is not for somebody of one property
    bare = ask_team()
    style()
    t = ask_team()
    assert (bare.status_code, t.status_code) == (202, 202), t.text
    decision = t.json()["execution_id"]

    monkeypatch.delenv(ENV_VAR, raising=False)

    def ask(pid, target, key, headers=H, **body):
        return client.post(f"{BASE}/{pid}/runs", headers=_k(headers, key), json={"brand_id": B2, "target_execution_id": target, **body})

    for pid, target in ((scenes, piece), (look, decision)):
        off = ask(pid, target, "off")
        assert (off.status_code, off.json()["error_code"]) == (409, "PROPOSAL_DISABLED")
    monkeypatch.setenv(ENV_VAR, f"{scenes},{look}")
    r = ask(look, bare.json()["execution_id"], "m46-bare").json()  # decided before the brand had approved colours: none are made up
    assert (r["run_status"], r["output"]) == ("HELD", None) and "no approved colour" in r["reason"]
    before = {x: _get(client, x) for x in (piece, decision)}
    for pid, target in ((scenes, piece), (look, decision)):
        first = ask(pid, target, "m46")
        assert first.status_code == 201, first.text
        out = first.json()
        assert wire_errors(out) == [] and (out["run_status"], out["proposal_status"]) == ("NEEDS_REVIEW", "PROPOSED"), out
        assert out["output"]["plain"] and all(out["output"]["checks"].values())
        again = ask(pid, target, "m46")
        assert again.status_code == 200 and again.json() == out  # asked twice, recorded once
        after = _get(client, target)
        same = [k for k in after if k not in ("events", "updated_at")]
        assert {k: after[k] for k in same} == {k: before[target][k] for k in same}
        assert len(after["events"]) == len(before[target]["events"]) + 1
        if pid == scenes:
            assert out["output"]["asset_sha256"] == text_hash and out["output"]["scenes"][0]["part"] == "title"
        else:
            assert out["output"]["palette"]["primary"] == "#0B3C5D" and out["output"]["formats"][0]["format"] == "short_video"
        assert ask(pid, target, "m46-client", H_CL).status_code == 403
        assert ask(pid, target, "m46-other", H1).json()["error_code"] == "SCOPE_DENIED"
        monkeypatch.setenv("BN_ENV", "production")
        assert ask(pid, target, "m46-live").json()["error_code"] == "PROPOSAL_DISABLED"
        monkeypatch.setenv("BN_ENV", "test")
    wrong = ask(scenes, decision, "m46-wrong")
    assert (wrong.status_code, wrong.json()["error_code"]) == (409, "WRONG_WORKFLOW")
