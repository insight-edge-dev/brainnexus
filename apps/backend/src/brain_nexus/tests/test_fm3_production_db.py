"""Final mission lane fm-3-brain: production runs on the real stack (DB-backed; disposable DB + throwaway Temporal via
``./dev.sh test backend``; brand-fm3 inserted here). Mock mode only; no network, no secret, no real provider.

* the mock intelligence stages now produce validated mock output (``kind = mock``, ``answer_source =
  mock_synthetic_template``) instead of a silent deterministic fallback; still synthetic, never AI output;
* stages 1 and 5 carry the advisory research plan, goal decomposition and agent selection, and the deterministic
  registry admission of the proposal (the executed plan is unchanged by the model);
* the typed ``activity`` says what the run is doing (stage, roles, required independent approval, holds, budget,
  origins, model authority) and stays snake_case;
* ``POST /runs/{id}/recovery`` (W24): refused while the run is open, requester-only, Idempotency-Key required; after an
  independent rejection the HELD run's generation execution is handed to the existing W24 endpoint (a proposal
  pending a named human; nothing retried or published).
"""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.wire_rules import wire_errors

B, P = "brand-fm3", "prop-fm3-std"
MOCK_STAGES = (2, 3, 4, 8, 10, 11, 15)


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("fm3-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("fm3-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("fm3-cfg") / "absent.json"))
    pr = inprocess.principals(T1, B, P, "tfm3")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    with inprocess.build_client(settings, db, pr.table) as c:
        yield {"c": c, "pr": pr, "admin": admin_engine}
    mp.undo()


def _h(tok: str, idem: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {tok}"}
    if idem:
        h["Idempotency-Key"] = idem
    return h


@pytest.fixture(scope="module")
def run(env):
    c, a = env["c"], env["pr"].author.token
    body = {"brand_id": B, "property_id": P, "pipeline": "whatsapp",
            "planned_date": (date.today() + timedelta(days=200)).isoformat()}
    r = c.post("/sandbox/v1/production/runs", headers=_h(a, "fm3-whatsapp"), json=body)
    assert r.status_code == 202, r.text
    return r.json()


def _st(view: dict) -> dict[int, dict]:
    return {s["index"]: s for s in view["stages"]}


def test_mock_stages_are_validated_mock_output_not_silent_fallback(run):
    st = _st(run)
    for i in MOCK_STAGES:
        p = st[i]["provenance"]
        assert st[i]["status"] == "PASS", (i, st[i]["reason"])
        assert p["kind"] == "mock" and p["origin"] == "mock_provider", (i, p.get("fallback_reason"))
        assert p["answer_source"] == "mock_synthetic_template" and p["fallback_used"] is False
        assert p["synthetic"] is True and p["ai_generated"] is False and p["model_id"] == "mock"
    assert st[7]["provenance"]["origin"] == "human_approved_knowledge"
    assert "duplicate_detection" in st[7]["evidence"]


def test_research_decomposition_selection_and_registry_admission(run):
    st = _st(run)
    adv1 = st[1]["provenance"]["advisory_tasks"]
    assert [a["task_kind"] for a in adv1] == ["brain_research_plan"] and adv1[0]["kind"] == "mock"
    p5 = st[5]["provenance"]
    assert p5["kind"] == "deterministic" and p5["planner"].startswith("deterministic registry plan")
    assert [a["task_kind"] for a in p5["advisory_tasks"]] == ["brain_decomposition", "brain_agent_selection"]
    ev = st[5]["evidence"]
    assert ev["delegation_admission"]["decided_by"] == "deterministic_registry_policy"
    assert ev["coordination"]["plan_changed_by_model"] is False and ev["plan_steps"]
    assert all(i["decision"] in ("ALLOW", "DENY") for i in ev["delegation_admission"]["items"])


def test_activity_reports_what_the_run_is_doing(run):
    a = run["activity"]
    assert a["phase"] == "waiting_for_human" and a["current_stage"]["key"] == "approval"
    assert a["required_action"]["kind"] == "independent_approval"
    assert a["required_action"]["approval_id"] == run["waiting_for"]["approval_id"]
    assert a["workflow_id"] == "W06" and a["workflow_execution_id"]
    assert a["budget"]["mock_requests"] >= len(MOCK_STAGES) and a["budget"]["real_requests"] == 0
    assert a["budget"]["real_spent_microcredits"] == 0 and a["budget"]["real_spend_authorized"] is False
    assert a["model_authority"] == {"can_approve": False, "can_publish": False, "can_authorize_spend": False,
                                    "can_change_scope": False, "guard_findings": a["model_authority"]["guard_findings"]}
    assert a["ai_generated_stages"] == 0 and a["recovery_endpoint"] is None
    assert {c["kind"] for c in a["origin_counts"]} >= {"mock_provider", "deterministic", "human_approved_knowledge"}
    assert wire_errors(a) == []


def test_recovery_is_refused_while_open_requester_only_and_needs_a_key(env, run):
    c, pr = env["c"], env["pr"]
    rid = run["run_id"]
    r = c.post(f"/sandbox/v1/production/runs/{rid}/recovery", headers=_h(pr.author.token), json={})
    assert r.status_code == 400 and r.json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"
    r = c.post(f"/sandbox/v1/production/runs/{rid}/recovery", headers=_h(pr.approver.token, "k1"), json={})
    assert r.status_code == 403 and r.json()["error_code"] == "NOT_RUN_REQUESTER"
    r = c.post(f"/sandbox/v1/production/runs/{rid}/recovery", headers=_h(pr.author.token, "k2"), json={})
    assert r.status_code == 409 and r.json()["error_code"] == "RUN_NOT_RECOVERABLE"


def test_rejected_run_holds_and_hands_its_generation_run_to_w24(env, run):
    c, pr = env["c"], env["pr"]
    a, ap = pr.author.token, pr.approver.token
    aid, rid = run["waiting_for"]["approval_id"], run["run_id"]
    item = next(i for i in c.get("/sandbox/v1/approvals", headers=_h(ap)).json()["items"]
                if i["approval_id"] == aid)
    r = c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(ap, f"dec-{uuid.uuid4()}"),
               json={"decision": "reject", "asset_hash": item["asset_hash"], "note": "fm3 synthetic rejection"})
    assert r.status_code in (200, 201), r.text
    v = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(a), json={}).json()
    assert v["status"] == "HELD" and v["run_status"] == "REJECTED", (v["status"], v["run_status"])
    act = v["activity"]
    assert act["phase"] == "finished" and act["recovery_endpoint"] == f"POST /sandbox/v1/production/runs/{rid}/recovery"
    assert any(h["stage_key"] == "approval" for h in act["holds"])
    r = c.post(f"/sandbox/v1/production/runs/{rid}/recovery", headers=_h(a, "fm3-rec-1"),
               json={"trigger": "worker_failure", "note": "fm3 recovery assessment"})
    body = r.json()
    # the existing W24 endpoint decides; a refusal there is passed through unchanged (never hidden)
    assert r.status_code in (202, 409), r.text
    if r.status_code == 202:
        assert body["run_id"] == rid and body["decided_by_this_run"] is False
        assert body["subject_execution_id"] == run["activity"]["workflow_execution_id"]
        assert body["recovery"]["subject_execution_id"] == body["subject_execution_id"]
        assert body["recovery"]["spec_workflow_id"] == "W24"
        again = c.post(f"/sandbox/v1/production/runs/{rid}/recovery", headers=_h(a, "fm3-rec-2"),
                       json={"trigger": "worker_failure"})
        # W24 claims only a FAILED/HELD subject: a claimed failure refuses a duplicate (409); an unclaimable subject
        # (e.g. a rejected generation run) gets its own refused W24 run. Either way nothing is retried or published.
        assert again.status_code in (202, 409), again.text
        if again.status_code == 409:
            assert again.json()["error_code"] == "RECOVERY_ALREADY_CLAIMED"
        else:
            assert again.json()["recovery"]["execution_id"] != body["recovery"]["execution_id"]
            assert again.json()["recovery"]["spec_workflow_id"] == "W24"
    with env["admin"].connect() as conn:
        q = lambda s: conn.execute(text(s), {"b": B}).scalar_one()  # noqa: E731
        assert q("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND provider_id<>'mock'") == 0
        assert q("SELECT count(*) FROM publish_records WHERE brand_id=:b") == 0


def test_real_mode_is_fail_closed_and_visible_in_activity(env):
    c, a = env["c"], env["pr"].author.token
    body = {"brand_id": B, "property_id": P, "pipeline": "static", "ai_mode": "real", "max_microcredits": 1000,
            "topic": "Position sizing basics for beginners",
            "planned_date": (date.today() + timedelta(days=230)).isoformat()}
    r = c.post("/sandbox/v1/production/runs", headers=_h(a, f"fm3-real-{secrets.token_hex(4)}"), json=body)
    assert r.status_code == 202, r.text
    v = r.json()
    act = v["activity"]
    assert act["ai_mode"]["requested_mode"] == "real" and act["ai_mode"]["effective_mode"] == "deterministic"
    assert "TEST_ENVIRONMENT" in act["ai_mode"]["real_gate_refusals"]
    assert act["budget"]["real_requests"] == 0 and act["ai_generated_stages"] == 0
    for s in v["stages"]:
        assert s["provenance"].get("kind") != "real" and s["provenance"].get("origin") != "real_provider"
