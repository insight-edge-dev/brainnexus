"""Mission 44: 64 agents have code, 55 are in a workflow, and the monitor says both. The nine others can be asked for
advice on a finished run (sandbox only): the advice is recorded beside the run and changes nothing in it."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import execution_audit as ea
from brain_nexus.agents.central_brain import supporting_requests as sr
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.app import create_app
from brain_nexus.config.routing_proposals import ENV_VAR
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.test_cb_b6f_pipeline import DATA
from brain_nexus.tests.test_fm1_supporting import _ctx
from brain_nexus.tests.test_prompt_api import _body
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-m44ag"
ED, CL = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE,
         ED: {"actor_id": "actor-m44ag-ed", "roles": ["brand_editor", "publisher"], "tenant_id": T1, "brand_id": B},
         CL: {"actor_id": "actor-m44ag-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B}}
H, H_CL = {"Authorization": f"Bearer {ED}"}, {"Authorization": f"Bearer {CL}"}
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # another brand
MON = "/sandbox/v1/brain-monitor"
NINE = {"A07", "A30", "A31", "A49", "A56", "A57", "A58", "A59", "A60"}


def _k(h, key=None):
    return {**h, "Idempotency-Key": key or f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M44 agents') ON CONFLICT DO NOTHING"), {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _get(client, eid):
    r = client.get(f"/sandbox/v1/brain/executions/{eid}", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def _ask(client, eid, role, cap, headers=H, key=None, brand=B):
    return client.post(f"{MON}/executions/{eid}/supporting-runs", headers=_k(headers, key),
                       json={"brand_id": brand, "role_id": role, "capability_id": cap})


def test_the_nine_have_code_but_no_default_path_and_can_be_asked():
    reg = default_registry()
    handlers = {r for r, _, _ in reg.variants}
    by_path = {a for a, v in ea.audit(reg)["agents"].items() if v["state"] == "EXECUTABLE"}
    assert (len(reg.agents), len(handlers), len(by_path)) == (65, 64, 55)
    assert handlers - by_path == NINE and set(reg.agents) - handlers == {"A32"}
    assert sr.roles_on_request(reg, {"BN_ENV": "development"}) == NINE
    assert sr.roles_on_request(reg, {"BN_ENV": "staging"}) == sr.roles_on_request(reg, {"BN_ENV": "production"}) == set()
    off = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, frozenset({"A07"}))
    assert sr.roles_on_request(off, {}) == NINE - {"A07"}  # the kill switch holds
    # title packaging applies to a YouTube schedule only
    prop = sr.on_request()[("A30", "C055", "W14")]
    assert sr._inputs(prop, "A30", "C055", _ctx(["whatsapp"]), {}) is None
    got = sr.run_supporting(reg, "A30", "C055", "W14", sr._inputs(prop, "A30", "C055", _ctx(["youtube"]), {}))
    assert got["status"] == "NEEDS_REVIEW" and got["output"]["applied"] is False


def test_the_monitor_shows_both_numbers_and_says_what_they_mean(client):
    o = client.get(f"{MON}/overview", headers=H).json()
    assert wire_errors(o) == []
    n = o["counts"]
    assert (n["registered"], n["with_handler"], n["executable"], n["on_request_only"]) == (65, 64, 55, 9)
    assert set(o["definitions"]) == {"registered", "with_handler", "executable", "on_request_only", "recently_active"}
    assert {a["role_id"] for a in o["agents"] if a["on_request"]} == NINE
    assert [a["role_id"] for a in o["agents"] if not a["has_handler"]] == ["A32"]


def test_a_supporting_agent_advises_on_a_finished_run_and_changes_nothing(client, monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    w21 = client.post("/sandbox/v1/prompts/optimizations", headers=_k(H), json=_body(brand_id=B))
    assert w21.status_code == 202, w21.text
    eid = w21.json()["execution_id"]
    before = _get(client, eid)
    for role, cap in (("A49", "O49"), ("A56", "O56")):
        r = _ask(client, eid, role, cap, key=f"ask-{role}")
        assert r.status_code == 201, r.text
        out = r.json()
        assert wire_errors(out) == [] and out["run_status"] == "COMPLETED" and out["output"]["approves"] is False
        assert (out["proposal_status"], out["advisory"], out["execution_status"]) == ("PROPOSED", True, before["status"])
        again = _ask(client, eid, role, cap, key=f"ask-{role}")
        assert again.status_code == 200 and again.json() == out
    after = _get(client, eid)
    asked = [e for e in after["events"] if (e["payload"] or {}).get("on_request")]
    assert [(e["kind"], e["role_id"], e["step_id"]) for e in asked] == [("routing", "A49", "s2"), ("routing", "A56", "s2")]
    assert {k: v for k, v in after.items() if k not in ("events", "updated_at")} == \
        {k: v for k, v in before.items() if k not in ("events", "updated_at")}  # plan, steps, approval and status

    w15 = client.post("/sandbox/v1/journeys/runs", headers=_k(H), json={**DATA["W15"], "brand_id": B})
    assert w15.status_code == 202, w15.text
    said = [_ask(client, w15.json()["execution_id"], "A31", c) for c in ("C061", "C095")]
    assert {x.status_code for x in said} <= {201, 409} and 201 in {x.status_code for x in said}, [x.text for x in said]

    # refused: client, another brand, a role that does not support this workflow, outside the domain, key reuse
    assert _ask(client, eid, "A49", "O49", headers=H_CL).status_code == 403
    assert _ask(client, eid, "A49", "O49", headers=H1).json()["error_code"] == "SCOPE_DENIED"
    assert _ask(client, eid, "A30", "C055").json()["error_code"] == "WRONG_WORKFLOW"
    assert _ask(client, eid, "A58", "O58").json()["error_code"] == "SOURCE_NOT_USABLE"
    assert _ask(client, eid, "A56", "O56", key="ask-A49").json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    assert _ask(client, str(uuid.uuid4()), "A49", "O49").status_code == 404
    monkeypatch.setenv("BN_ENV", "staging")
    assert _ask(client, eid, "A49", "O49").json()["error_code"] == "PROPOSAL_DISABLED"
