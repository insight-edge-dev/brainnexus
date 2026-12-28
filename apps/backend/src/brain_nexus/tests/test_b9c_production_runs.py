"""Batch 9 lane 3: Central Brain content-production runs end to end (DB-backed; disposable DB + throwaway Temporal via
``./dev.sh test backend``; brand-b9c inserted here).

The five pipelines (WhatsApp W06, Shorts W09, long-form W08, static W10, carousel W10) each run 19 stages as ONE
backend capability (``POST /sandbox/v1/production/runs``) in mock mode: research -> opportunities -> topic ->
strategy -> registry plan + generation -> memory -> claims (all UNVERIFIED) -> evidence matching -> compliance ->
creative direction -> gateway image task (mock reference) -> gateway speech task (video only) -> local render ->
evaluation, then the run WAITS for an independent approver (never decided by the run; the requester is refused
SELF_APPROVAL), resumes into W14 (NOT_PUBLISHED), WAITS for recorded observations, W16 (independently decided), and
W18 HELD on synthetic evidence. Idempotency, scope, requester-only advance and the real-mode fail-closed path are
checked; the database shows no publication, no real provider request and only synthetic mock reservations.
Artifacts go to ``tmp_path`` (``BN_PRODUCTION_RUNS_DIR``).
"""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.scenarios.runner import SCENARIOS
from brain_nexus.tests.conftest import T1

B, P = "brand-b9c", "prop-b9c-std"
PIPES = ["whatsapp", "shorts", "longform", "static", "carousel"]
AI_STAGES = (2, 3, 4, 8, 10, 11, 15)


def _iso(d: date) -> str:
    return f"{d.isoformat()}T00:00:00.000Z"


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("b9c-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("b9c-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("b9c-cfg") / "absent.json"))
    pr = inprocess.principals(T1, B, P, "t9c")
    other = secrets.token_urlsafe(32)
    pr.table[other] = {"actor_id": "b9c-other-brand", "roles": ["publisher", "brand_editor"], "tenant_id": T1,
                       "brand_id": "brand-b9c-other", "property_id": None}
    whole = secrets.token_urlsafe(32)
    pr.table[whole] = {"actor_id": "b9c-whole-brand", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": B,
                       "property_id": None}
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    with inprocess.build_client(settings, db, pr.table) as c:
        yield {"c": c, "pr": pr, "other": other, "whole": whole}
    mp.undo()


def _h(tok: str, idem: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {tok}"}
    if idem:
        h["Idempotency-Key"] = idem
    return h


def _obs(key: str, platform: str) -> list[dict]:
    t = date.today()
    return [{"observation_id": f"o-b9c-{key}-{m}-{uuid.uuid4().hex[:6]}", "platform": platform, "metric": m,
             "value": v, "unit": "count", "measure_class": "native", "window_start_at": _iso(t - timedelta(days=8)),
             "window_end_at": _iso(t - timedelta(days=1)), "observed_at": _iso(t), "source": "synthetic",
             "evidence_ref": f"synthetic:b9c:{key}:{m}", "synthetic": True} for m, v in (("views", 90.0),
                                                                                     ("shares", 4.0))]


def _decide(c, tok: str, approval_id: str) -> tuple[int, dict]:
    items = c.get("/sandbox/v1/approvals", headers=_h(tok)).json()["items"]
    item = next(i for i in items if i["approval_id"] == approval_id)
    r = c.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers=_h(tok, f"dec-{uuid.uuid4()}"),
               json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "B9-3 synthetic approver"})
    return r.status_code, r.json()


@pytest.fixture(scope="module")
def runs(env):
    c, pr = env["c"], env["pr"]
    a, ap = pr.author.token, pr.approver.token
    out: dict[str, dict] = {}
    for i, key in enumerate(PIPES):
        body = {"brand_id": B, "property_id": P, "pipeline": key,
                "planned_date": (date.today() + timedelta(days=160 + i)).isoformat()}
        r = c.post("/sandbox/v1/production/runs", headers=_h(a, f"b9c-{key}"), json=body)
        assert r.status_code == 202, r.text
        first = r.json()
        rid = first["run_id"]
        rec = {"first": first, "body": body, "replay": c.post("/sandbox/v1/production/runs",
                                                              headers=_h(a, f"b9c-{key}"), json=body)}
        aid = first["waiting_for"]["approval_id"] if first["waiting_for"] else None
        rec["early_advance"] = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(a), json={}).json()
        if aid:
            rec["self"] = _decide(c, a, aid)
            rec["go"] = _decide(c, ap, aid)
        rec["approver_advance"] = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(ap), json={})
        rec["after_approval"] = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(a), json={}).json()
        plat = SCENARIOS[key].platform
        rec["after_obs"] = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(a),
                                  json={"observations": _obs(key, plat)}).json()
        wf = rec["after_obs"].get("waiting_for") or {}
        if wf.get("approval_id"):
            rec["w16_go"] = _decide(c, ap, wf["approval_id"])
        rec["final"] = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(a), json={}).json()
        rec["get"] = c.get(f"/sandbox/v1/production/runs/{rid}", headers=_h(a)).json()
        out[key] = rec
    return out


def _st(view: dict) -> dict[int, dict]:
    return {s["index"]: s for s in view["stages"]}


def test_orders_are_never_moved_to_another_scope():
    from brain_nexus.agents.central_brain.production_b9c import _within
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    row = {"tenant_id": T1, "brand_id": B, "property_id": P}
    who = lambda t, b, p: Principal(actor_id="a", roles=frozenset({"publisher"}), scope=Scope(tenant_id=t, brand_id=b, property_id=p))  # noqa: E731
    for given in ((T1, B, None), (T1, None, None), (T1, B, P)):
        s = _within(who(*given), row).scope
        assert (s.tenant_id, s.brand_id, s.property_id) == (T1, B, P)
    for foreign in (("another-client", B, P), ("another-client", None, None), (T1, "another-brand", None), (T1, B, "another-property")):
        p = who(*foreign)
        assert _within(p, row) is p


@pytest.mark.parametrize("key", PIPES)
def test_first_pass_runs_fifteen_stages_then_waits_for_an_independent_approver(runs, key):
    v = runs[key]["first"]
    st = _st(v)
    assert len(st) == 19 and v["pipeline"] == key and v["workflow_id"] == SCENARIOS[key].workflow_id
    assert v["run_status"] == "AWAITING_APPROVAL" and v["status"] == "RUNNING", {i: (s["status"], s["reason"])
                                                                                  for i, s in st.items()}
    failed = {i: s["reason"] for i, s in st.items() if s["status"] == "FAILED"}
    assert not failed, failed
    must_pass = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15]
    bad = [(i, st[i]["status"], st[i]["reason"][:300]) for i in must_pass if st[i]["status"] != "PASS"]
    assert not bad, str(bad)
    assert st[13]["status"] == ("PASS" if key in ("shorts", "longform") else "NOT_APPLICABLE"), st[13]["reason"]
    assert st[14]["status"] in ("PASS", "HELD") and st[14]["media"], st[14]["reason"]
    assert st[16]["status"] == "WAITING" and "AWAITING_INDEPENDENT_APPROVAL" in st[16]["reason"]
    assert all(st[i]["status"] == "PENDING" for i in (17, 18, 19))
    assert v["published"] is False and v["real_spend_authorized"] is False and v["synthetic"] is True


@pytest.mark.parametrize("key", PIPES)
def test_provenance_is_honest(runs, key):
    st = _st(runs[key]["first"])
    for i in AI_STAGES:
        p = st[i]["provenance"]
        # the mock adapter answers synthetically; when its answer is not schema-valid the task's deterministic
        # fallback is the output (labelled deterministic). Either way: synthetic, never AI output.
        assert p["kind"] in ("mock", "deterministic") and p["synthetic"] is True and p["ai_generated"] is False, (i, p)
        assert p["provider_attempted"] == "mock" and p["reservation"]["provider_id"] == "mock", (i, p)
        assert p["requests"] and all(r["synthetic"] and r["provider_id"] == "mock" for r in p["requests"]), (i, p)
    assert st[6]["provenance"]["kind"] == "mock" and st[6]["provenance"]["ai_generated"] is False
    assert st[1]["provenance"]["kind"] == "deterministic" and st[5]["provenance"]["kind"] == "deterministic"
    assert st[12]["provenance"]["kind"] == "mock" and st[12]["evidence"]["asset_is_mock"] is True
    assert st[12]["evidence"]["provider_generated_pixels"] is False
    assert st[8]["evidence"]["all_unverified"] is True
    assert st[9]["provenance"]["verdict_source"] == "deterministic"
    assert "VERIFIED" not in st[9]["evidence"]["verdicts"]
    ai = runs[key]["first"]["ai"]
    assert ai["requested_mode"] == "mock" and ai["effective_mode"] == "mock" and ai["real_spent_microcredits"] == 0


@pytest.mark.parametrize("key", PIPES)
def test_approval_is_independent_and_the_run_completes_with_honest_holds(runs, key):
    r = runs[key]
    assert r["replay"].status_code == 200 and r["replay"].json()["run_id"] == r["first"]["run_id"]
    assert r["early_advance"]["run_status"] == "AWAITING_APPROVAL"  # nothing moves before the decision
    assert r["self"][0] in (403, 409) and r["self"][1]["error_code"] in ("SELF_APPROVAL", "FORBIDDEN")
    assert r["go"][0] == 200 and r["go"][1]["decision"] == "GO" and r["go"][1]["approver_kind"] == "SANDBOX_SYNTHETIC"
    assert r["approver_advance"].status_code == 403 and r["approver_advance"].json()["error_code"] == "NOT_RUN_REQUESTER"
    st = _st(r["after_approval"])
    assert st[16]["status"] == "PASS" and st[16]["evidence"]["decided_by_this_run"] is False
    assert st[17]["status"] == "PASS" and st[17]["evidence"]["publish_state"] == "NOT_PUBLISHED"
    assert "A29" in st[17]["evidence"]["blocked_by_policy"]
    assert st[18]["status"] == "WAITING" and r["after_approval"]["run_status"] == "AWAITING_EVIDENCE"
    assert r["after_obs"]["run_status"] == "AWAITING_REVIEW"
    assert r["w16_go"][0] == 200
    fin = r["final"]
    st = _st(fin)
    assert st[18]["status"] == "PASS" and st[18]["evidence"]["verdict"] == "SYNTHETIC_ONLY"
    assert st[19]["status"] == "HELD" and "synthetic" in st[19]["reason"].lower()
    assert fin["run_status"] == "COMPLETED_WITH_HOLDS" and fin["status"] == "PREPARED"
    assert fin["invariants"]["publishing"]["passed"] is True and fin["invariants"]["spending"]["passed"] is True
    assert r["get"]["run_status"] == "COMPLETED_WITH_HOLDS"


def test_finished_run_cannot_advance_and_list_shows_runs(runs, env):
    c, a = env["c"], env["pr"].author.token
    rid = runs["static"]["first"]["run_id"]
    r = c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=_h(a), json={})
    assert r.status_code == 409 and r.json()["error_code"] == "RUN_FINISHED"
    items = c.get("/sandbox/v1/production/runs", headers=_h(a)).json()["items"]
    assert {i["run_id"] for i in items} >= {runs[k]["first"]["run_id"] for k in PIPES}
    assert c.get("/sandbox/v1/production/stages", headers=_h(a)).json()["stages"][15]["key"] == "approval"


def test_idempotency_conflict_scope_and_auth(runs, env):
    c, a, o = env["c"], env["pr"].author.token, env["other"]
    body = {**runs["static"]["body"], "topic": "A different topic for the same key"}
    r = c.post("/sandbox/v1/production/runs", headers=_h(a, "b9c-static"), json=body)
    assert r.status_code == 409 and r.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    assert c.post("/sandbox/v1/production/runs", headers=_h(a), json=body).status_code == 400
    rid = runs["static"]["first"]["run_id"]
    assert c.get(f"/sandbox/v1/production/runs/{rid}", headers=_h(o)).status_code == 404
    r = c.post("/sandbox/v1/production/runs", headers=_h(o, "b9c-x"), json=runs["static"]["body"])
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    assert c.get("/sandbox/v1/production/runs").status_code == 401


def test_a_planned_topic_holds_and_an_unset_date_takes_the_next_free_slot(runs, env):
    """Batch 9 integration: a long-lived sandbox already holds earlier runs' calendar entries."""
    c, a = env["c"], env["pr"].author.token
    by_key = lambda v: {s["key"]: s for s in v["stages"]}  # noqa: E731
    # the fixture's whatsapp run planned the default topic on this channel: a second run holds, nothing is cancelled
    v = c.post("/sandbox/v1/production/runs", headers=_h(a, "b9c-dup-topic"),
               json={"brand_id": B, "property_id": P, "pipeline": "whatsapp"}).json()
    st = by_key(v)
    assert st["agent_delegation"]["status"] == "HELD", st["agent_delegation"]
    assert st["agent_delegation"]["reason"].startswith("TOPIC_ALREADY_PLANNED"), st["agent_delegation"]
    assert v["run_status"] == "COMPLETED_WITH_HOLDS" and not v["waiting_for"], v["run_status"]
    assert "FAILED" not in {s["status"] for s in v["stages"]}
    # two new topics, no requested date: the second run takes the next free date for the same slot
    dates = []
    for n, topic in enumerate(("Stop loss placement for forex beginners", "Leverage limits for forex beginners")):
        v = c.post("/sandbox/v1/production/runs", headers=_h(a, f"b9c-free-{n}"),
                   json={"brand_id": B, "property_id": P, "pipeline": "whatsapp", "topic": topic}).json()
        st = by_key(v)
        assert st["agent_delegation"]["status"] == "PASS", st["agent_delegation"]
        dates.append(st["agent_delegation"]["evidence"]["planned_date"])
    assert dates[0] != dates[1], dates


def test_real_mode_fails_closed_without_any_provider_request(env, admin_engine):
    c, a = env["c"], env["pr"].author.token
    body = {"brand_id": B, "property_id": P, "pipeline": "static", "ai_mode": "real", "max_microcredits": 5000,
            "topic": "Position sizing basics for forex beginners", "slot_local": "15:00",
            "planned_date": (date.today() + timedelta(days=170)).isoformat()}
    v = c.post("/sandbox/v1/production/runs", headers=_h(a, "b9c-real"), json=body).json()
    codes = {x["code"] for x in v["ai"]["real_gate_refusals"]}
    assert v["ai"]["effective_mode"] == "deterministic" and "TEST_ENVIRONMENT" in codes, v["ai"]
    st = _st(v)
    # Mission 44: a real run whose words no model may write stops at its script. It never goes on with sample words, and
    # nothing of it waits for an approval.
    assert v["run_status"] == "COMPLETED_WITH_HOLDS", [(i, s["status"], s["reason"][:200]) for i, s in st.items()]
    assert st[6]["status"] == "BLOCKED" and st[6]["reason"].startswith("REAL_SCRIPT_MISSING"), st[6]
    assert "TEST_ENVIRONMENT" in st[6]["reason"]
    # the look into the brand's memory (7) runs beside the script (STAGE_WAITS), orders nothing and may be done before it stops
    assert st[7]["status"] in ("BLOCKED", "PASS", "HELD"), st[7]
    assert {s["status"] for i, s in st.items() if i > 7} == {"BLOCKED"}, {i: s["status"] for i, s in st.items()}
    for i in AI_STAGES:
        p = st[i]["provenance"] or {}
        assert p.get("kind") in (None, "deterministic") and not p.get("requests") and p.get("reservation") is None, (i, p)
        if i < 6 and p.get("fallback_reason"):
            assert p["fallback_reason"].startswith("REAL_GATES_CLOSED"), p
    with admin_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND NOT synthetic"), {"b": B}).scalar_one()
    assert n == 0


def test_database_confirms_no_publication_no_real_request_no_real_spend(runs, admin_engine):
    with admin_engine.connect() as c:
        q = lambda s: c.execute(text(s), {"b": B}).scalar_one()  # noqa: E731
        assert q("SELECT count(*) FROM publish_records WHERE brand_id=:b") == 0
        assert q("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND provider_id<>'mock'") == 0
        assert q("SELECT count(*) FROM spend_reservations WHERE brand_id=:b AND (provider_id<>'mock' OR NOT synthetic)") == 0
        assert q("SELECT count(*) FROM schedule_intents WHERE brand_id=:b AND publish_state<>'NOT_PUBLISHED'") == 0
        assert q("SELECT count(*) FROM approvals WHERE brand_id=:b AND decision='GO' AND (approver_human"
                 " OR approver_kind<>'SANDBOX_SYNTHETIC' OR approver_id=author_id)") == 0
        assert q("SELECT count(*) FROM brain_executions WHERE brand_id=:b AND objective->>'kind'="
                 "'production_run_b9c'") >= 5
        assert q("SELECT count(*) FROM brain_execution_events e JOIN brain_executions x USING (execution_id)"
                 " WHERE x.brand_id=:b AND e.kind='step' AND e.payload ? 'production_stage'") >= 5 * 19


def test_a_sign_in_for_the_whole_brand_makes_a_piece_of_one_property(env):
    """Mission 45: the gateway wants the exact scope; the orders are narrowed to the piece's property."""
    r = env["c"].post("/sandbox/v1/production/runs", headers=_h(env["whole"], "b9c-whole-brand"), json={
        "brand_id": B, "property_id": P, "pipeline": "whatsapp", "topic": "Keeping a trading journal as a beginner",
        "planned_date": (date.today() + timedelta(days=190)).isoformat()})
    assert r.status_code == 202, r.text
    v = r.json()
    assert "SCOPE_MISMATCH" not in r.text and v["run_status"] == "AWAITING_APPROVAL", [
        (s["key"], s["status"], s["reason"]) for s in v["stages"] if s["status"] not in ("PASS", "NOT_APPLICABLE")]
    assert all(_st(v)[i]["status"] == "PASS" for i in (2, 3, 4, 8, 10, 11))
