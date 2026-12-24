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

ED, CL = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE,
         ED: {"actor_id": "actor-m43an-ed", "roles": ["brand_editor", "publisher"], "tenant_id": T1, "brand_id": B2,
              "property_id": P_B2},
         CL: {"actor_id": "actor-m43an-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B2}}
H, H_CL = {"Authorization": f"Bearer {ED}"}, {"Authorization": f"Bearer {CL}"}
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
    assert wire_errors(listed) == [] and len(listed["annexes"]) == 23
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
