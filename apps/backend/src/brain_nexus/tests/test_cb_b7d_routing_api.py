"""Batch 7 lane D: the PROPOSED, default-OFF W21 domain prompt-review routing over the sandbox API (DB-backed;
brand-b7d, inserted here). With BN_ROUTING_PROPOSALS unset a W21 run records no supporting event; with the proposal
enabled, A49 and the in-domain specialist (A56 for the A14 target) each record one advisory ``routing`` event after
step 2, and the run's status, approval and output are exactly as without it. Nothing is published or approved."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.config.routing_proposals import ENV_VAR
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE
from brain_nexus.tests.test_prompt_api import _body

BD = "brand-b7d"
PUB, OTHER = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE,
         PUB: {"actor_id": "actor-b7d-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": BD},
         OTHER: {"actor_id": "actor-b7d-other", "roles": ["publisher"], "tenant_id": T1, "brand_id": "brand-a1"}}
H, H_OTHER = {"Authorization": f"Bearer {PUB}"}, {"Authorization": f"Bearer {OTHER}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B7D (routing tests)') ON CONFLICT DO NOTHING"),
                  {"b": BD, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _run(client):
    r = client.post("/sandbox/v1/prompts/optimizations", headers={**H, "Idempotency-Key": f"idem-{uuid.uuid4()}"},
                    json=_body(brand_id=BD))
    assert r.status_code == 202, r.text
    out = r.json()
    ex = client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H)
    assert ex.status_code == 200, ex.text
    return out, ex.json()


def _support(ex):
    return [e for e in ex["events"] if e["kind"] == "routing" and "routing_proposal" in (e["payload"] or {})]


def test_w21_domain_review_proposal_is_off_by_default_and_advisory_when_on(client, monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    off, ex_off = _run(client)
    assert off["status"] == "AWAITING_APPROVAL" and _support(ex_off) == []
    monkeypatch.setenv(ENV_VAR, "RP-W21-DOMAIN-PROMPT-REVIEW")
    on, ex_on = _run(client)
    # advisory only: same terminal status, recommendation, governance hold and pointer as without the proposal
    for k in ("status", "recommendation", "governance_decision", "active_pointer_moved", "published"):
        assert on[k] == off[k], k
    ev = _support(ex_on)
    assert [(e["role_id"], e["capability_id"], e["step_id"]) for e in ev] == [("A49", "O49", "s2"),
                                                                              ("A56", "O56", "s2")]
    for e in ev:
        p = e["payload"]
        assert p["proposal_status"] == "PROPOSED" and p["advisory"] is True
        run = p["supporting_run"]
        assert run["status"] == "COMPLETED" and run["synthetic"] is True and run["evidence"]["synthetic"] is True
        assert run["output"]["approves"] is False and run["output"]["activation"] == "NONE"
    # the step views are the plan's six owner steps only (no supporting role becomes a plan step)
    assert [s["role_id"] for s in ex_on["steps"]] == ["A50", "A51", "A52", "A53", "A54", "A40"]
    # another brand cannot read the execution or its supporting events
    assert client.get(f"/sandbox/v1/brain/executions/{on['execution_id']}", headers=H_OTHER).status_code in (403, 404)
