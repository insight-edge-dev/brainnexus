"""Mission 41 Lane G: fixes for the three-client journey findings (operator-approved beyond RC4; sandbox, pre-T00).

Findings of ``docs/sandbox/evidence/m41_three_client_journey.md`` fixed here (each section names its finding):

* 12 (RC4 R16-02 separation of duties): the person who requested an intelligence brief can neither review nor reject
  it (403 ``SELF_APPROVAL``, by actor id and by human); a brief without a recorded requester fails closed (409
  ``REQUESTER_UNKNOWN``); every refusal is audited.
* 9: research analysis and brief generation of a suspended or archived client are refused like collection (403
  ``CLIENT_SUSPENDED`` / ``CLIENT_ARCHIVED``) and write nothing; the other clients are unaffected.
* 11: a production run's calendar category comes from the record (the brand's niche, else the client's single
  authorized subtree), never a hard-coded "forex": a home-workouts brand's run is planned, classified and drafted as
  home-workouts content (no finance frame, no finance disclaimer); nothing on record or an ambiguous record HOLDs the
  run with an honest code before any calendar entry is written.
* 7: one action turns an independently approved (GO) W16 metric report or W18 optimization proposal of the caller's
  own brand into a Learning Center strategy proposal that cites the execution, its decision and the knowledge
  references recorded for its lineage (server-built, never from the request); one proposal per execution (a repeat
  answers 200 with it); another client's or brand's execution answers 404 like an unknown id; other workflows, reports
  without a GO and reports without usable evidence are refused. It stays a proposal (synthetic evaluation, independent
  approval; nothing applies by itself).
* 10: the research fixture collector and normalizer follow the category on record: a real estate or home workouts
  brand collects synthetic items in its own hand-written vocabulary (no finance topics, tags or disclaimer); a
  category no hand-written vocabulary covers (sourdough baking) collects synthetic items built from its own taxonomy
  names and keywords, never finance; several authorized categories that need different vocabularies, with no brand
  niche, are refused (``FIXTURE_CATEGORY_AMBIGUOUS``), never guessed; real collectors stay disabled
  (``COLLECTOR_DISABLED``); personal finance output is unchanged.
* 3: promotion consent / withdraw on another client's (or an unknown) promotion id answers 404 ``NOT_FOUND`` like
  any record outside the caller's scope (no existence oracle); the caller's own closed promotions keep the state
  machine's 409 ``INVALID_STATE``.

Synthetic clients are created through the platform API (never SQL). SQL here reads evidence only, except the one
documented setup step that recreates a brief generated before requesters were recorded. Mock providers only: nothing
leaves the machine.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_package import build_package
from brain_nexus.sandbox.intelligence_models import BriefRequest
from brain_nexus.sandbox.intelligence_service import IntelligenceService
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.scenarios import demo, inprocess
from brain_nexus.scenarios import runner as R
from brain_nexus.scenarios.api import Identity
from brain_nexus.tests import m41ld_support as S

W = S.world("m41lg", 3)
A, B, CS = W.clients  # A, B: owners and "the other client"; CS: suspended, reactivated, then archived (finding 9)
P, CL, IH = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/intelligence"


def _add(key: str, spec: dict) -> None:
    t = secrets.token_urlsafe(32)
    W.tok[key] = t
    W.table[t] = spec


for _t in W.clients:
    _b = f"{_t}-one"
    _add(f"{_b}:reviewer", {"actor_id": f"{_b}-reviewer", "roles": ["brand_editor"], "tenant_id": _t, "brand_id": _b,
                            "human": True})
    _add(f"{_b}:pub", {"actor_id": f"{_b}-pub", "roles": ["publisher"], "tenant_id": _t, "brand_id": _b})
    _add(f"{_b}:writer", {"actor_id": f"{_b}-writer", "roles": ["viewer"], "tenant_id": _t, "brand_id": _b,
                          "human": True})


def h(key: str, idem: bool = False) -> dict[str, str]:
    return W.h(key, idem=idem)


def _ok(r, code: int = 200) -> Any:
    assert r.status_code == code, f"{r.status_code} {r.text[:1500]}"
    return r.json()


def _err(r, status: int, code: str) -> dict:
    assert r.status_code == status and r.json().get("error_code") == code, f"{r.status_code} {r.text[:800]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m41lg")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": str(root / "runs"), STORE_ENV: str(root / "store"),
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json")}.items():
        mp.setenv(k, v)
    for k in ("BN_TEMPORAL_DISPATCH", "BN_AUTOMATION_TEMPORAL_SYNC", "BN_KNOWLEDGE_TEMPORAL_SYNC",
              "BN_RESEARCH_TEMPORAL_SYNC", "BN_MEDIA_STORE_BACKEND"):
        mp.delenv(k, raising=False)  # in-process: no Temporal Schedule is created by this module
    with inprocess.build_client(settings, db, W.table) as client:
        client.store_root = root / "store"
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c):
    nodes = S.seed(c, W)
    S.onboard(c, W)
    return {"nodes": nodes}


def _audit(admin_engine, event_type: str, ref: str) -> list[dict]:
    with admin_engine.connect() as conn:
        return [r[0] for r in conn.execute(text(
            "SELECT event FROM audit_log WHERE event->'envelope'->>'event_type'=:e"
            " AND event->'detail'->>'brief_id'=:b ORDER BY tenant_id, chain_index"), {"e": event_type, "b": ref})]


def _brief(c, key: str, brand: str, brief_id: str) -> dict:
    got = [x for x in _ok(c.get(f"{IH}/briefs", headers=h(key), params={"brand_id": brand, "limit": 100}))
           if x["brief_id"] == brief_id]
    assert len(got) == 1, got
    return got[0]


def _generate(c, key: str, brand: str, title: str, brief_type: str = "daily") -> dict:
    return _ok(c.post(f"{IH}/briefs/generate", headers=h(key), params={"brand_id": brand},
                      json={"brief_type": brief_type, "title": title}), 201)


def _status(c, tenant: str, to: str, reason: str) -> dict:
    cur = _ok(c.get(f"{CL}/{tenant}", headers=h("padmin1")))
    return _ok(c.post(f"{P}/clients/{tenant}/status", headers=h("padmin1"),
                      json={"status": to, "reason": reason, "expected_version": cur["version"]}))


# ---- finding 12: brief review has separation of duties (RC4 R16-02) --------------------------------------------------
def test_12_the_requester_of_a_brief_can_neither_review_nor_reject_it(c, world, admin_engine):
    b = f"{A}-one"
    hb = {"brand_id": b}
    requester = W.spec(f"{b}:editor")["actor_id"]
    brief = _generate(c, f"{b}:editor", b, "LG daily brief (self-review drill)")
    assert brief["status"] == "generated" and brief["requested_by"] == requester, brief
    for decision in ("reviewed", "rejected"):
        r = c.post(f"{IH}/briefs/{brief['brief_id']}/review", headers=h(f"{b}:editor"), params=hb,
                   json={"decision": decision, "note": "my own brief"})
        _err(r, 403, "SELF_APPROVAL")
    now = _brief(c, f"{b}:editor", b, brief["brief_id"])
    assert now["status"] == "generated" and now["reviewed_by"] is None and now["reviewed_at"] is None, now
    refused = _audit(admin_engine, "intelligence.brief_review_refused", brief["brief_id"])
    assert [(e["envelope"]["status"], e["envelope"]["actor_id"], e["detail"]["requested_decision"],
             e["detail"]["error_code"], e["detail"]["status_unchanged"]) for e in refused] == [
        ("rejected", requester, "reviewed", "SELF_APPROVAL", "generated"),
        ("rejected", requester, "rejected", "SELF_APPROVAL", "generated")], refused
    assert all(e["envelope"]["tenant_id"] == A and e["detail"]["requirement"] == "R16-02" for e in refused)
    assert _audit(admin_engine, "intelligence.brief_reviewed", brief["brief_id"]) == []


def test_12_a_distinct_reviewer_with_write_permission_reviews_it_and_the_review_is_audited(c, world, admin_engine):
    b = f"{A}-one"
    hb = {"brand_id": b}
    brief = _generate(c, f"{b}:editor", b, "LG daily brief (independent review)")
    bid = brief["brief_id"]
    # no write permission, or not a person: refused before separation of duties is even considered
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:viewer"), params=hb, json={"decision": "reviewed"}),
         403, "FORBIDDEN")
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:pub"), params=hb, json={"decision": "reviewed"}),
         403, "HUMAN_REVIEW_REQUIRED")
    rev = _ok(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:reviewer"), params=hb,
                     json={"decision": "reviewed", "note": "independent review (synthetic)"}))
    reviewer = W.spec(f"{b}:reviewer")["actor_id"]
    assert (rev["status"], rev["reviewed_by"], rev["requested_by"]) == (
        "reviewed", reviewer, W.spec(f"{b}:editor")["actor_id"]), rev
    assert rev["reviewed_at"]
    ok = _audit(admin_engine, "intelligence.brief_reviewed", bid)
    assert len(ok) == 1 and ok[0]["envelope"]["status"] == "accepted" and ok[0]["envelope"]["actor_id"] == reviewer
    assert ok[0]["detail"] == {"brief_id": bid, "decision": "reviewed",
                               "requested_by": W.spec(f"{b}:editor")["actor_id"],
                               "separation_of_duties": "OK"}, ok[0]["detail"]
    # a decided brief is not decided twice, and the requester still cannot touch it
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:reviewer"), params=hb, json={"decision": "rejected"}),
         409, "BRIEF_NOT_REVIEWABLE")
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:editor"), params=hb, json={"decision": "rejected"}),
         403, "SELF_APPROVAL")
    assert _brief(c, f"{b}:editor", b, bid)["status"] == "reviewed"
    # a rejection by a distinct reviewer archives the brief
    other = _generate(c, f"{b}:editor", b, "LG daily brief (independent rejection)")
    rej = _ok(c.post(f"{IH}/briefs/{other['brief_id']}/review", headers=h(f"{b}:reviewer"), params=hb,
                     json={"decision": "rejected", "note": "independent rejection (synthetic)"}))
    assert (rej["status"], rej["reviewed_by"]) == ("archived", reviewer), rej


def test_12_a_reviewer_from_another_client_is_refused_and_learns_nothing(c, world, admin_engine):
    b = f"{A}-one"
    brief = _generate(c, f"{b}:editor", b, "LG daily brief (cross-client drill)")
    bid = brief["brief_id"]
    for key in (f"{B}-one:editor", f"{B}:admin1"):
        # addressed through the owner's brand: the scope check refuses (403) before any read
        r = c.post(f"{IH}/briefs/{bid}/review", headers=h(key), params={"brand_id": b}, json={"decision": "reviewed"})
        assert r.status_code == 403, r.text
        assert bid not in r.text and A not in r.text, r.text
    # addressed through the other client's own brand: the brief does not exist there (404, same as a random id)
    r = c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{B}-one:editor"), params={"brand_id": f"{B}-one"},
               json={"decision": "reviewed"})
    rnd = c.post(f"{IH}/briefs/{uuid.uuid4()}/review", headers=h(f"{B}-one:editor"), params={"brand_id": f"{B}-one"},
                 json={"decision": "reviewed"})
    assert (r.status_code, r.json()["error_code"]) == (rnd.status_code, rnd.json()["error_code"]) == (404, "NOT_FOUND")
    assert r.json()["message"] == rnd.json()["message"]
    assert _brief(c, f"{b}:editor", b, bid)["status"] == "generated"
    assert _audit(admin_engine, "intelligence.brief_reviewed", bid) == []


def test_12_the_same_person_under_another_actor_id_cannot_review_their_own_brief(db, settings, world, admin_engine):
    """One human = one IdP user (``core.approval_decision.human_key``): a second actor id of the requester's user is
    still the requester; a different user reviews."""
    svc = IntelligenceService(db, settings)
    b = f"{A}-one"
    user, other_user = str(uuid.uuid4()), str(uuid.uuid4())
    out = svc.generate_brief(W.p(f"{b}:editor", user_id=user), b,
                             BriefRequest(brief_type="weekly", title="LG weekly brief (one human, two actor ids)"))
    bid = str(out["brief_id"])
    with pytest.raises(SandboxError) as e:
        svc.review_brief(W.p(f"{b}:reviewer", user_id=user), b, bid, "reviewed", "same person, other actor id")
    assert (e.value.status, e.value.error_code) == (403, "SELF_APPROVAL")
    got = svc.review_brief(W.p(f"{b}:reviewer", user_id=other_user), b, bid, "reviewed", "a different person")
    assert got["status"] == "reviewed" and got["reviewed_by"] == W.spec(f"{b}:reviewer")["actor_id"]
    refused = _audit(admin_engine, "intelligence.brief_review_refused", bid)
    assert [x["detail"]["error_code"] for x in refused] == ["SELF_APPROVAL"]


def test_12_a_brief_without_a_recorded_requester_fails_closed(c, world, admin_engine):
    """A brief generated before requesters were recorded (Mission 40 PA briefs carry ``generated_by``; earlier ones
    do not) cannot show an independent review: 409 ``REQUESTER_UNKNOWN``, audited, nothing changes. The setup removes
    the requester from a fresh brief (the only write SQL of this module) to recreate such a row."""
    b = f"{A}-one"
    hb = {"brand_id": b}
    bid = _generate(c, f"{b}:editor", b, "LG daily brief (legacy, no requester)")["brief_id"]
    with admin_engine.begin() as conn:
        n = conn.execute(text("UPDATE intelligence_briefs SET metadata = metadata - 'generated_by' - "
                              "'generated_by_user' WHERE brief_id=:i AND tenant_id=:t"), {"i": bid, "t": A}).rowcount
    assert n == 1
    legacy = _brief(c, f"{b}:reviewer", b, bid)
    assert legacy["requested_by"] is None and legacy["status"] == "generated"
    for key in (f"{b}:reviewer", f"{b}:editor"):
        _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(key), params=hb, json={"decision": "reviewed"}),
             409, "REQUESTER_UNKNOWN")
    assert _brief(c, f"{b}:reviewer", b, bid)["status"] == "generated"
    refused = _audit(admin_engine, "intelligence.brief_review_refused", bid)
    assert [(x["envelope"]["status"], x["detail"]["error_code"]) for x in refused] == [
        ("rejected", "REQUESTER_UNKNOWN"), ("rejected", "REQUESTER_UNKNOWN")]
    # the remedy works: a new brief records its requester and is independently reviewable
    fresh = _generate(c, f"{b}:editor", b, "LG daily brief (regenerated)")
    assert _ok(c.post(f"{IH}/briefs/{fresh['brief_id']}/review", headers=h(f"{b}:reviewer"), params=hb,
                      json={"decision": "reviewed"}))["status"] == "reviewed"


# ---- finding 9: analysis and briefs of a suspended or archived client are refused like collection --------------------
def _research_counts(admin_engine, tenant: str) -> dict[str, int]:
    with admin_engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": tenant}).scalar_one()
                for t in ("intelligence_briefs", "trend_signals")}


def _analysis(c, key: str, brand: str):
    return c.post(f"{IH}/analysis/run", headers=h(key), params={"brand_id": brand}, json={"window_days": 7})


def test_09_a_suspended_client_cannot_run_analysis_or_generate_briefs_and_the_others_can(c, world, admin_engine):
    b = f"{CS}-one"
    _ok(_analysis(c, f"{b}:editor", b))  # active: the client's own analysis runs
    _generate(c, f"{b}:editor", b, "LG brief before the suspension")
    _status(c, CS, "suspended", "Mission 41 LG finding 9 drill")
    before = _research_counts(admin_engine, CS)
    _err(_analysis(c, f"{b}:editor", b), 403, "CLIENT_SUSPENDED")
    for bt in ("daily", "weekly"):
        _err(c.post(f"{IH}/briefs/generate", headers=h(f"{b}:editor"), params={"brand_id": b},
                    json={"brief_type": bt, "title": "LG brief while suspended"}), 403, "CLIENT_SUSPENDED")
    assert _research_counts(admin_engine, CS) == before  # nothing was written
    # the other clients are unaffected
    for t in (A, B):
        _ok(_analysis(c, f"{t}-one:editor", f"{t}-one"))
        _generate(c, f"{t}-one:editor", f"{t}-one", "LG brief while another client is suspended")
    # reads stay available to the suspended client (its data is not deleted)
    assert _ok(c.get(f"{IH}/briefs", headers=h(f"{b}:editor"), params={"brand_id": b}))
    # reactivation restores new work
    _status(c, CS, "active", "Mission 41 LG finding 9 drill: reactivated")
    _ok(_analysis(c, f"{b}:editor", b))
    _generate(c, f"{b}:editor", b, "LG brief after reactivation")


def test_09_an_archived_client_cannot_run_analysis_or_generate_briefs(c, world, admin_engine):
    b = f"{CS}-one"
    _status(c, CS, "suspended", "Mission 41 LG finding 9 drill: before archive")
    _status(c, CS, "archived", "Mission 41 LG finding 9 drill: archived")
    before = _research_counts(admin_engine, CS)
    _err(_analysis(c, f"{b}:editor", b), 403, "CLIENT_ARCHIVED")
    _err(c.post(f"{IH}/briefs/generate", headers=h(f"{b}:editor"), params={"brand_id": b},
                json={"brief_type": "daily", "title": "LG brief while archived"}), 403, "CLIENT_ARCHIVED")
    assert _research_counts(admin_engine, CS) == before
    # archive is terminal: the client never becomes active again
    cur = _ok(c.get(f"{CL}/{CS}", headers=h("padmin1")))
    _err(c.post(f"{P}/clients/{CS}/status", headers=h("padmin1"),
                json={"status": "active", "reason": "try to resume", "expected_version": cur["version"]}),
         409, "INVALID_TRANSITION")
    _ok(_analysis(c, f"{A}-one:editor", f"{A}-one"))


# ---- finding 11: the production run's calendar category comes from the record, never "forex" ------------------------
HW_TOPIC = "Bodyweight squat basics for home workouts"
HW_FACTS = (
    ("Warming up at home", "A short warm-up of easy movement such as marching on the spot raises body temperature "
                           "and prepares the joints before a home workout session."),
    ("The bodyweight squat", "A bodyweight squat keeps the feet about hip-width apart, the chest up and the knees "
                             "tracking over the toes while the hips move back and down."),
    ("Progressing safely", "Progress in home workouts by adding a few repetitions or a slower tempo each week rather "
                           "than jumping straight to much harder variations."),
    ("Rest between sessions", "Rest days let muscles recover; many beginner home workout plans alternate training "
                              "days with lighter activity days."))


def _brand_memory(c, b: str, topic: str) -> None:
    """Approved brand knowledge for the topic (W06 grounds its draft in it), reviewed by an independent human."""
    for i, (title, content) in enumerate(HW_FACTS):
        _ok(c.post("/sandbox/v1/knowledge/items", headers=h(f"{b}:editor"), json={
            "brand_id": b, "kind": "knowledge", "title": title, "content": content,
            "source_ref": f"synthetic:m41lg:{b}#{i}", "topic": topic}), 201)
        doc = _ok(c.post("/sandbox/v1/knowledge/documents", headers=h(f"{b}:writer"), json={
            "brand_id": b, "title": title, "content": content, "source_ref": f"synthetic:m41lg:{b}:doc#{i}",
            "domain": "general", "topic": topic}), 201)
        for chunk in doc["chunk_ids"]:
            _ok(c.post(f"/sandbox/v1/knowledge/chunks/{chunk}/review", headers=h(f"{b}:reviewer"),
                       json={"brand_id": b, "decision": "APPROVED", "note": "independent synthetic review"}))


def _production(c, b: str, topic: str, days: int) -> tuple[dict, dict[str, dict]]:
    r = c.post("/sandbox/v1/production/runs", headers=h(f"{b}:editor", idem=True), json={
        "brand_id": b, "pipeline": "whatsapp", "topic": topic,
        "planned_date": (date.today() + timedelta(days=days)).isoformat()})
    assert r.status_code == 202, r.text
    v = r.json()
    return v, {s["key"]: s for s in v["stages"]}


def _entries(c, b: str, topic: str) -> list[dict]:
    items = _ok(c.get("/sandbox/v1/calendar/entries", headers=h(f"{b}:editor"), params={
        "brand_id": b, "channel_id": f"{b}-whatsapp-1", "include_inactive": "true", "limit": 100}))["items"]
    return [e for e in items if e["topic"] == topic]


def test_11_a_home_workouts_brand_is_planned_and_drafted_in_its_own_category(c, world):
    nodes, b = world["nodes"], f"{A}-one"
    root, niche = nodes[S.FITNESS]["node_id"], nodes[S.HOME_WORKOUTS]["node_id"]
    _ok(c.post(f"{P}/clients/{A}/taxonomy", headers=h("padmin1"),
               json={"node_id": root, "reason": "Mission 41 LG finding 11: home workouts client"}), 201)
    _ok(c.put(f"{CL}/{A}/brands/{b}/niches", headers=h(f"{A}:admin1"),
              json={"node_ids": [niche], "primary_node_id": niche}))
    _brand_memory(c, b, HW_TOPIC)
    v, st = _production(c, b, HW_TOPIC, 240)
    assert v["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"][:160]) for s in v["stages"]]
    plan = st["agent_delegation"]
    assert plan["status"] == "PASS", plan["reason"]
    cat = plan["evidence"]["category"]
    assert (cat["value"], cat["source"], cat["node_id"], cat["is_primary"]) == ("home-workouts", "brand_niche", niche,
                                                                                True), cat
    assert "'home-workouts' (brand_niche)" in plan["reason"]
    # the calendar entry records the brand's own category, and nothing calls it finance
    [entry] = _entries(c, b, HW_TOPIC)
    assert (entry["category"], entry["financial"]) == ("home-workouts", False), entry
    # the Central Brain's objective names it; its deterministic intent rules classify the run as non-financial
    ex = _ok(c.get(f"/sandbox/v1/brain/executions/{plan['provenance']['execution_id']}", headers=h(f"{b}:editor")))
    objective = ex["objective"]["objective"]
    assert "Category: home-workouts." in objective and "forex" not in objective.lower(), objective
    assert ex["intent"]["domain"] == "general" and plan["evidence"]["financial"] is False, ex["intent"]
    assert ex["plan"]["approval"]["risk"] == "STANDARD", ex["plan"]["approval"]
    # the draft is not forced into a finance frame (no finance disclaimer) and the stage records that honestly
    payload = ex["result"]["payload"]
    assert R.DISCLAIMER not in payload, payload
    script = st["script_generation"]
    assert script["status"] == "PASS", script["reason"]
    assert (script["evidence"]["financial"], script["evidence"]["finance_disclaimer_present"]) == (False, False)
    # the deterministic content policy applies the finance-only rules by the same classification: compliance passes,
    # and no stage of the run failed (the general rules still apply: see test_11_the_disclaimer_follows_...)
    comp = st["compliance"]
    assert (comp["status"], comp["evidence"]["financial"]) == ("PASS", False), comp["reason"]
    assert not any(f["severity"] == "BLOCK" for f in comp["evidence"]["policy_findings"]), comp["evidence"]
    assert not [(k, s["reason"][:160]) for k, s in st.items() if s["status"] == "FAILED"]


def test_11_no_category_on_record_holds_the_run_before_anything_is_written(c, world):
    nodes, b = world["nodes"], f"{B}-one"
    topic = "Rest days for home workouts"
    # nothing on record: the brand has no niche and the client no authorized taxonomy
    v, st = _production(c, b, topic, 241)
    plan = st["agent_delegation"]
    assert plan["status"] == "HELD" and plan["reason"].startswith("CATEGORY_NOT_ON_RECORD:"), plan["reason"]
    assert plan["evidence"]["category"]["brand_id"] == b and "forex" not in plan["reason"]
    assert v["run_status"] != "AWAITING_APPROVAL" and st["script_generation"]["status"] == "BLOCKED"
    assert _entries(c, b, topic) == []  # held before the calendar entry was written
    # one authorized subtree and no brand niche: the client's authorization is the category
    _ok(c.post(f"{P}/clients/{B}/taxonomy", headers=h("padmin1"),
               json={"node_id": nodes[S.FITNESS]["node_id"], "reason": "Mission 41 LG finding 11"}), 201)
    _brand_memory(c, b, topic)
    v, st = _production(c, b, topic, 242)
    cat = st["agent_delegation"]["evidence"]["category"]
    assert (cat["value"], cat["source"], cat["node_id"]) == ("health-fitness", "client_taxonomy",
                                                            nodes[S.FITNESS]["node_id"]), cat
    [entry] = _entries(c, b, topic)
    assert entry["category"] == "health-fitness" and entry["financial"] is False, entry
    # a second authorized subtree and still no brand niche: ambiguous, held honestly (never a guess)
    _ok(c.post(f"{P}/clients/{B}/taxonomy", headers=h("padmin1"),
               json={"node_id": nodes[S.BAKING]["node_id"], "reason": "Mission 41 LG finding 11"}), 201)
    other = "Warming up before a home workout"
    v, st = _production(c, b, other, 243)
    plan = st["agent_delegation"]
    assert plan["status"] == "HELD" and plan["reason"].startswith("CATEGORY_AMBIGUOUS:"), plan["reason"]
    assert _entries(c, b, other) == []


class _Api:
    """A canned API for the category resolver's unit checks (no database, no network)."""

    def __init__(self, routes: dict[str, tuple[int, Any]]):
        self.routes, self.calls = routes, []

    def get(self, path: str, who: Any, params: dict | None = None) -> tuple[int, Any]:
        self.calls.append(path)
        return self.routes[path]


NICHES, TAX = "/sandbox/v1/clients/t1/brands/br/niches", "/sandbox/v1/clients/t1/taxonomy"


def _runner(routes: dict, tmp: Path) -> R.ScenarioRunner:
    return R.ScenarioRunner(_Api(routes), author=Identity("a", "x" * 8), approver=Identity("b", "y" * 8),
                            brand_id="br", property_id=None, out_dir=tmp)


def _sel(slug: str, *, primary: bool = False, usable: bool = True) -> dict:
    return {"node_id": f"n-{slug}", "is_primary": primary, "usable": usable,
            "node": {"node_id": f"n-{slug}", "slug": slug, "level": "niche", "path_label": slug}}


def _auth(*slugs: str) -> tuple[int, dict]:
    return 200, {"authorizations": [{"authorization_id": f"a-{x}", "node_id": f"n-{x}", "effective_status": "active",
                                     "path_label": x} for x in slugs],
                 "nodes": [{"node_id": f"n-{x}", "slug": x, "level": "category", "path_label": x} for x in slugs]}


def test_11_the_category_resolver_prefers_the_brand_niche_and_never_guesses(tmp_path):
    st = {"tenant_id": "t1"}
    r = _runner({NICHES: (200, {"selections": [_sel("first"), _sel("primary-one", primary=True)]})}, tmp_path)
    got = r._category(st)
    assert (got["value"], got["source"], got["is_primary"]) == ("primary-one", "brand_niche", True)
    assert r._category(st) is got and r.api.calls == [NICHES]  # cached: read once per run
    # an unusable niche is skipped; a single authorized subtree is the category
    r = _runner({NICHES: (200, {"selections": [_sel("gone", usable=False)]}), TAX: _auth("health-fitness")},
                tmp_path)
    got = r._category(st)
    assert (got["value"], got["source"], got["unusable_niches"]) == ("health-fitness", "client_taxonomy", 1)
    # a slug longer than the entry's 40 characters is cut without a dangling hyphen
    long = "small-business-accounting-software-for-freelancers"
    r = _runner({NICHES: (200, {"selections": [_sel(long, primary=True)]})}, tmp_path)
    v = r._category(st)["value"]
    assert len(v) <= R.CATEGORY_MAX and not v.endswith("-") and long.startswith(v)
    for routes, code in (({NICHES: (200, {"selections": []}), TAX: _auth()}, R.CATEGORY_NOT_ON_RECORD),
                         ({NICHES: (200, {"selections": []}), TAX: _auth("finance", "baking")}, R.CATEGORY_AMBIGUOUS),
                         ({NICHES: (403, {"error_code": "SCOPE_DENIED"})}, R.CATEGORY_UNREADABLE),
                         ({NICHES: (200, {"selections": []}), TAX: (404, {"error_code": "NOT_FOUND"})},
                          R.CATEGORY_UNREADABLE)):
        with pytest.raises(R._Held) as e:
            _runner(routes, tmp_path)._category(st)
        assert e.value.reason.startswith(code + ":") and "forex" not in e.value.reason, e.value.reason
        assert e.value.evidence["category"]["brand_id"] == "br"


def test_11_only_an_explicit_demo_config_category_is_a_fallback(tmp_path):
    cfg = demo.load_config(demo.EXAMPLE_CONFIG)
    assert "category" in cfg.model_fields_set  # the example config declares its synthetic brand's category
    nothing = {NICHES: (200, {"selections": []}), TAX: _auth()}
    run = demo.DemoRunner(_Api(nothing), cfg=cfg, author=Identity("a", "x" * 8), approver=Identity("b", "y" * 8),
                          out_dir=tmp_path)
    run.brand_id = "br"
    got = run._category({"tenant_id": "t1"})
    assert (got["value"], got["source"]) == (cfg.category, "demo_config")
    # the taxonomy record still wins over the config; an ambiguous record is never overridden by it
    run = demo.DemoRunner(_Api({NICHES: (200, {"selections": []}), TAX: _auth("health-fitness")}), cfg=cfg,
                          author=Identity("a", "x" * 8), approver=Identity("b", "y" * 8), out_dir=tmp_path)
    run.brand_id = "br"
    assert run._category({"tenant_id": "t1"})["source"] == "client_taxonomy"
    run = demo.DemoRunner(_Api({NICHES: (200, {"selections": []}), TAX: _auth("a1", "a2")}), cfg=cfg,
                          author=Identity("a", "x" * 8), approver=Identity("b", "y" * 8), out_dir=tmp_path)
    run.brand_id = "br"
    with pytest.raises(R._Held, match=R.CATEGORY_AMBIGUOUS):
        run._category({"tenant_id": "t1"})
    # a config that does not declare a category gets none (the field default is not a declaration)
    raw = cfg.model_dump(by_alias=True, exclude={"category"})
    bare = demo.DemoBrand.model_validate(raw)
    run = demo.DemoRunner(_Api(nothing), cfg=bare, author=Identity("a", "x" * 8), approver=Identity("b", "y" * 8),
                          out_dir=tmp_path)
    run.brand_id = "br"
    with pytest.raises(R._Held, match=R.CATEGORY_NOT_ON_RECORD):
        run._category({"tenant_id": "t1"})


def test_11_the_disclaimer_follows_the_runs_own_classification():
    assert R.is_financial({"intent": {"domain": "finance.forex"}}) is True
    assert R.is_financial({"intent": {"domain": "general"}}) is False
    assert R.is_financial({}) is True and R.is_financial(None) is True  # unknown keeps the disclaimer
    text_ = "Squat with your chest up and knees over your toes."
    fin = build_package("whatsapp", title="t", text=text_, files=[])
    assert "disclaimer" in fin["missing"]  # financial (the default): still required, unchanged
    gen = build_package("whatsapp", title="t", text=text_, files=[], financial=False)
    item = next(i for i in gen["items"] if i["key"] == "disclaimer")
    assert item["required"] is False and "disclaimer" not in gen["missing"], item
    # the stage-10 content policy (and the presenter script gate) follow it too: only the finance-only rules move
    from brain_nexus.scenarios import claims_adapter

    def blocks(t: str, **kw) -> list[str]:
        return sorted(f["rule"] for f in claims_adapter.policy_findings(t, **kw) if f["severity"] == "BLOCK")

    assert blocks(text_) == ["finance_disclaimer_required"]  # the default is financial (fail closed), unchanged
    assert blocks(text_, financial=False) == []
    cta = "Open an account and start trading today."
    assert blocks(cta) == ["finance_disclaimer_required", "no_guaranteed_outcomes", "no_regulated_cta"]
    assert blocks(cta, financial=False) == ["no_guaranteed_outcomes"]
    # the general rules never depend on the classification
    assert blocks("This routine guarantees results in a week.", financial=False) == ["no_guaranteed_outcomes"]
    assert blocks("Daily buy signal for EURUSD now.", financial=False) == ["no_actionable_signals"]


# ---- finding 7: an approved W16 / W18 result seeds a Learning Center proposal that cites it -------------------------
LP = "/sandbox/v1/learning/proposals"
DAY0 = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
MIX = {"squat_basics": 0.5, "rest_days": 0.3, "other": 0.2}


def _z(days_ago: int) -> str:
    return (DAY0 - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _observations(b: str, start: str, end: str, *, synthetic: bool = True, missing: bool = False) -> list[dict]:
    """Test observations (the throwaway database only): explicitly synthetic, or test exports labelled as such."""
    t = uuid.uuid4().hex[:8]
    src = ({"source": "synthetic", "evidence_ref": f"synthetic:m41lg:{t}", "synthetic": True} if synthetic else
           {"source": "recorded_export", "evidence_ref": f"export:m41lg-test-fixture-{t}", "synthetic": False})
    return [{"observation_id": f"o-lg-{t}-{m}", "platform": "whatsapp", "channel_id": f"{b}-whatsapp-1", "metric": m,
             "value": None if missing else v, "unit": "count", "measure_class": "native", "window_start_at": start,
             "window_end_at": end, "observed_at": _z(1), **src,
             "missing_reason": "no export for this window (test)" if missing else None}
            for m, v in (("views", 140.0), ("shares", 7.0))]


def _analytics(c, b: str, path: str, **body) -> dict:
    r = c.post(f"/sandbox/v1/analytics/{path}", headers=h(f"{b}:editor", idem=True), json={"brand_id": b, **body})
    assert r.status_code == 202, r.text
    return r.json()


def _w16(c, b: str, start: str | None = None, end: str | None = None, **kw) -> dict:
    start, end = start or _z(9), end or _z(2)
    return _analytics(c, b, "metrics", window_start_at=start, window_end_at=end,
                      observations=_observations(b, start, end, **kw))


def _go(c, who: str, approval_id: str) -> dict:
    item = next(i for i in _ok(c.get("/sandbox/v1/approvals", headers=h(who)))["items"]
                if i["approval_id"] == approval_id)
    out = _ok(c.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers=h(who, idem=True), json={
        "decision": "approve", "asset_hash": item["asset_hash"], "note": "Mission 41 LG independent approver"}))
    assert out["decision"] == "GO", out
    return out


def _seed(c, key: str, b: str, eid: str, *, mix: dict | None = None, tenant: str | None = None, **extra):
    return c.post(f"{LP}/from-execution", headers=h(key), json={
        "tenant_id": tenant or b.rsplit("-", 1)[0], "brand_id": b, "execution_id": eid,
        "topic_mix": mix or MIX, **extra})


def test_7_an_approved_w16_report_seeds_one_proposal_that_cites_it(c, world, admin_engine):
    b = f"{A}-two"
    w = _w16(c, b)
    assert (w["spec_workflow_id"], w["status"]) == ("W16", "AWAITING_APPROVAL") and w["approval_id"], w
    eid = w["execution_id"]
    # not yet decided by its independent approver: it cannot seed anything
    _err(_seed(c, f"{b}:editor", b, eid), 409, "SOURCE_NOT_APPROVED")
    _go(c, f"{A}:approver", w["approval_id"])
    _err(_seed(c, f"{b}:viewer", b, eid), 403, "FORBIDDEN")  # the client portal never proposes learning
    p = _ok(_seed(c, f"{b}:editor", b, eid, cadence_per_week=3, note="lean into squat basics"), 201)
    src = p["payload"]["source"]
    assert (p["status"], p["kind"], p["target_key"], p["brand_id"]) == ("PROPOSED", "strategy", "strategy:topic_mix", b)
    assert (p["auto_apply"], p["fine_tuning"], p["counts_as_evidence"]) == (False, False, False), p
    assert p["payload"]["topic_mix"] == MIX and p["payload"]["cadence_per_week"] == 3, p["payload"]
    assert (src["execution_id"], src["workflow"], src["result_kind"], src["verdict"]) == (
        eid, "W16", "metric_report", "SYNTHETIC_ONLY"), src
    assert src["evidence_synthetic_only"] is True and src["result_synthetic"] is True
    assert src["approval"] == {"approval_id": w["approval_id"], "decision": "GO",
                               "approver_id": W.spec(f"{A}:approver")["actor_id"]}, src["approval"]
    assert (src["window_start_at"], src["window_end_at"]) == (_z(9), _z(2))
    assert src["source_execution_ids"] == [] and src["measured_content_execution_ids"] == []
    with admin_engine.connect() as conn:  # the citation is the recorded truth for this execution
        n_refs = conn.execute(text("SELECT count(*) FROM knowledge_references WHERE execution_id = :e"),
                              {"e": uuid.UUID(eid)}).scalar_one()
        created = [r[0] for r in conn.execute(text(
            "SELECT event->'detail' FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type'"
            " = 'learning.proposal_created' AND event->'envelope'->>'task_id' = :p"), {"t": A, "p": p["proposal_id"]})]
    assert src["knowledge_references_total"] == n_refs == len(src["knowledge_references"])
    assert sum(src["knowledge_reference_counts"].values()) == n_refs
    assert [(d["source_execution_id"], d["source_workflow"]) for d in created] == [(eid, "W16")], created
    assert eid in p["rationale"] and "synthetic observations only" in p["rationale"], p["rationale"]
    assert "never evidence" in p["rationale"] and "Proposer's note: lean into squat basics" in p["rationale"]
    # a repeat (another body, another proposer of the brand) returns the same proposal: one per execution
    again = _seed(c, f"{A}:admin1", b, eid, mix={"rest_days": 1.0})
    assert again.status_code == 200, again.text
    assert again.json()["proposal_id"] == p["proposal_id"] and again.json()["payload"] == p["payload"]
    listed = _ok(c.get(LP, headers=h(f"{b}:editor"), params={"brand_id": b}))["proposals"]
    assert [x["proposal_id"] for x in listed if (x["payload"].get("source") or {}).get("execution_id") == eid] == [
        p["proposal_id"]]
    # it is a proposal only: the synthetic evaluation and an independent human approval still apply
    scope = {"scope_level": "brand", "tenant_id": A, "brand_id": b}
    ev = _ok(c.post(f"{LP}/{p['proposal_id']}/evaluate", headers=h(f"{b}:editor"), json=scope))
    assert ev["status"] == "EVALUATED" and ev["evaluation"]["passed"] is True and ev["counts_as_evidence"] is False
    _err(c.post(f"{LP}/{p['proposal_id']}/approve", headers=h(f"{b}:editor"), json=scope), 403, "APPROVER_REQUIRED")
    ap = _ok(c.post(f"{LP}/{p['proposal_id']}/approve", headers=h(f"{A}:approver"), json=scope))
    assert ap["status"] == "APPROVED" and ap["approved_by"] == W.spec(f"{A}:approver")["actor_id"]  # not ACTIVE


def test_7_another_clients_or_brands_execution_is_absent_and_other_results_are_refused(c, world):
    b = f"{A}-two"
    w = _w16(c, b)
    _go(c, f"{A}:approver", w["approval_id"])
    eid = w["execution_id"]
    def same(r) -> tuple:
        body = _err(r, 404, "NOT_FOUND")
        return body["error_code"], body["message"], body.get("details")

    unknown = same(_seed(c, f"{b}:editor", b, str(uuid.uuid4())))
    for key, brand in ((f"{A}-one:editor", f"{A}-one"),  # another brand of the same client
                       (f"{A}:admin1", f"{A}-one"),  # a tenant-wide member addressing another brand
                       (f"{B}-one:editor", f"{B}-one")):  # another client
        assert same(_seed(c, key, brand, eid)) == unknown, key  # the same answer as an unknown id: nothing leaks
    _err(_seed(c, f"{B}-one:editor", b, eid, tenant=A), 403, "SCOPE_DENIED")  # no reach into another client
    # only W16 / W18: a W17 attribution report is not a seed
    w17 = _analytics(c, b, "attribution", window_start_at=_z(9), window_end_at=_z(2), events=[{
        "event_id": f"e-lg-{uuid.uuid4().hex[:8]}", "kind": "click", "occurred_at": _z(5), "source": "synthetic",
        "evidence_ref": "synthetic:m41lg:event", "synthetic": True, "consent": "granted"}])
    assert w17["spec_workflow_id"] == "W17", w17
    _err(_seed(c, f"{b}:editor", b, w17["execution_id"]), 422, "NOT_CONVERTIBLE")
    # a W16 without a usable report (insufficient evidence: HELD, no approval) is not a seed either
    held = _w16(c, b, missing=True)
    assert held["status"] == "HELD" and held["approval_id"] is None, held
    _err(_seed(c, f"{b}:editor", b, held["execution_id"]), 409, "NOT_CONVERTIBLE")
    # the citation is the server's: a request cannot carry one, and a plain proposal drops a forged one
    r = c.post(f"{LP}/from-execution", headers=h(f"{b}:editor"), json={
        "tenant_id": A, "brand_id": b, "execution_id": eid, "topic_mix": MIX, "source": {"execution_id": eid}})
    assert r.status_code == 422, r.text
    forged = _ok(c.post(LP, headers=h(f"{b}:editor"), json={
        "scope_level": "brand", "tenant_id": A, "brand_id": b, "kind": "strategy", "target_key": "strategy:lg-forged",
        "payload": {"topic_mix": MIX, "source": {"execution_id": eid, "workflow": "W16"}},
        "rationale": "Mission 41 LG: a forged citation is dropped"}), 201)
    assert "source" not in forged["payload"], forged["payload"]
    ok = _ok(_seed(c, f"{b}:editor", b, eid), 201)  # the forged proposal never counted as citing it
    assert ok["proposal_id"] != forged["proposal_id"] and ok["payload"]["source"]["execution_id"] == eid


def test_7_an_approved_w18_proposal_seeds_a_proposal_that_cites_its_source_reports(c, world):
    b = f"{A}-two"
    prev = _w16(c, b, _z(16), _z(9), synthetic=False)  # W18 diagnoses recorded facts only (test exports here)
    cur = _w16(c, b, _z(9), _z(2), synthetic=False)
    for src in (prev, cur):
        assert src["status"] == "AWAITING_APPROVAL", src
        _go(c, f"{A}:approver", src["approval_id"])
    w18 = _analytics(c, b, "optimizations", source_execution_ids=[cur["execution_id"], prev["execution_id"]])
    assert (w18["spec_workflow_id"], w18["status"]) == ("W18", "AWAITING_APPROVAL"), w18
    _err(_seed(c, f"{b}:editor", b, w18["execution_id"]), 409, "SOURCE_NOT_APPROVED")
    _go(c, f"{A}:approver", w18["approval_id"])
    p = _ok(_seed(c, f"{b}:editor", b, w18["execution_id"]), 201)
    src = p["payload"]["source"]
    assert (src["workflow"], src["result_kind"], src["verdict"]) == ("W18", "optimization_proposal", "COMPARABLE"), src
    assert src["source_execution_ids"] == [cur["execution_id"], prev["execution_id"]], src
    assert src["evidence_synthetic_only"] is False and src["result_synthetic"] is True  # a sandbox result
    assert "from its approved source report(s); a sandbox result, never evidence" in p["rationale"], p["rationale"]


# ---- finding 10: the research fixture and normalizer follow the brand's category (synthetic only) --------------------
# the journey's real estate branch (the seed has none): the same nodes, so whichever module runs first creates them
RE_BRANCH = (("industry", "real-estate", "Real Estate", ["property", "housing"]),
             ("category", "residential-property", "Residential property", ["homes", "residential"]),
             ("subcategory", "home-buying", "Home buying", ["buying a home", "mortgage"]),
             ("niche", "first-time-home-buyers", "First-time home buyers",
              ["down payment", "mortgage pre-approval", "closing costs", "home inspection"]))
RE_ROOT, RE_NICHE = "real-estate", "real-estate/residential-property/home-buying/first-time-home-buyers"


def _real_estate(c) -> dict[str, dict]:
    nodes = S.nodes_by_path(c, W)
    parent, path = None, ""
    for level, slug, name, kw in RE_BRANCH:
        path = f"{path}/{slug}" if path else slug
        if path not in nodes:
            nodes[path] = _ok(c.post(f"{P}/taxonomy/nodes", headers=h("padmin1"), json={
                "level": level, "slug": slug, "name": name, "parent_id": parent, "keywords": kw}), 201)
        parent = nodes[path]["node_id"]
    return nodes


def _authorize(c, tenant: str, node_id: str) -> None:
    r = c.post(f"{P}/clients/{tenant}/taxonomy", headers=h("padmin1"),
               json={"node_id": node_id, "reason": "Mission 41 LG finding 10"})
    assert r.status_code in (200, 201), r.text  # 200: already authorized (idempotent)


def _niche(c, tenant: str, brand: str, node_id: str) -> None:
    sel = _ok(c.put(f"{CL}/{tenant}/brands/{brand}/niches", headers=h(f"{tenant}:admin1"),
                    json={"node_ids": [node_id], "primary_node_id": node_id}))
    assert [(s["node_id"], s["usable"]) for s in sel["selections"]] == [(node_id, True)], sel["selections"]


def _research_source(c, b: str, **body) -> dict:
    return _ok(c.post(f"{IH}/sources", headers=h(f"{b}:editor"), params={"brand_id": b}, json={"ai_use": "allowed",
        "source_type": "rss_feed", "name": f"LG research feed {uuid.uuid4().hex[:8]} (synthetic)",
        "permission_basis": "licensed", **body}), 201)


def _collect(c, b: str, sid: str, **body) -> dict:
    return _ok(c.post(f"{IH}/sources/{sid}/collect", headers=h(f"{b}:editor"), params={"brand_id": b},
                      json=body or {"mode": "backfill", "days": 14}))


def _research_items(c, b: str, sid: str) -> list[dict]:
    return _ok(c.get(f"{IH}/items", headers=h(f"{b}:editor"),
                     params={"brand_id": b, "source_id": sid, "limit": 200}))


def _node(nid: str, parent: str | None, slug: str, name: str, keywords: list[str]) -> dict:
    return {"node_id": nid, "parent_id": parent, "slug": slug, "name": name, "keywords": keywords, "status": "active"}


# the seed's sourdough lineage (core/data/taxonomy_seed_sandbox.json), as the node index holds it, plus two other roots
SOURDOUGH_INDEX = {n["node_id"]: n for n in (
    _node("fb", None, "food-beverage", "Food & Beverage", ["food", "cooking", "recipes"]),
    _node("hc", "fb", "home-cooking", "Home cooking", ["recipes", "kitchen"]),
    _node("bk", "hc", "baking", "Baking", ["bread", "oven"]),
    _node("sd", "bk", "sourdough-baking", "Sourdough baking", ["starter", "hydration", "proofing"]),
    _node("fi", None, "finance", "Finance", ["money", "investing", "markets"]),
    _node("tr", "fi", "trading", "Trading", ["trading", "market structure"]),
    _node("pf", "fi", "personal-finance", "Personal finance", ["budget", "savings"]),
    _node("ed", None, "education", "Education", ["learning", "teaching", "study"]),
    _node("xx", None, "unnamed", "—", ["!!!"]),
)}
SOURDOUGH_TOPICS = ["kw_sourdough_baking", "kw_starter", "kw_hydration", "kw_proofing", "kw_baking", "kw_bread",
                    "kw_oven", "kw_home_cooking"]  # nearest node first, at most MAX_TAXONOMY_TOPICS


def test_10_each_vocabulary_is_synthetic_and_category_correct_and_finance_is_unchanged():
    from brain_nexus.sandbox import intelligence_collect as C

    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    finance = {t.slug for t in C.TOPICS}
    # a category no hand-written vocabulary covers: its own names and keywords on record, nearest node first
    tv = C.taxonomy_vocabulary(SOURDOUGH_INDEX, "sd")
    assert (tv.key, [t.slug for t in tv.topics]) == (C.TAXONOMY_VOCABULARY, SOURDOUGH_TOPICS)
    assert [C.topic_label(t.slug) for t in tv.topics[:2]] == ["Sourdough baking", "Starter"]
    assert all("synthetic" in t.fact and "no real fact" in t.fact for t in tv.topics)  # nothing domain-specific claimed
    for st in ("rss_feed", "website", "youtube_channel", "whatsapp_channel", "social_account", "api_endpoint"):
        sid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"m41lg/{st}"))
        base = C.SourceView(source_id=sid, source_type=st, name="LG", url=None, collector="fixture")
        explicit = C.SourceView(source_id=sid, source_type=st, name="LG", url=None, collector="fixture",
                                vocabulary=C.DEFAULT_VOCABULARY)
        got = C.FixtureCollector().fetch(base, {}, now - timedelta(days=30), now)
        assert got == C.FixtureCollector().fetch(explicit, {}, now - timedelta(days=30), now)  # the default
        for vocab in ("real_estate", "home_workouts", tv):
            v = C.resolve_vocabulary(vocab)
            own = {t.slug for t in v.topics}
            view = C.SourceView(source_id=sid, source_type=st, name="LG", url=None, collector="fixture",
                                vocabulary=vocab)
            entries = C.FixtureCollector().fetch(view, {}, now - timedelta(days=30), now)
            assert entries and all(e.synthetic for e in entries)
            assert [e.position for e in entries] == [e.position for e in got]  # same cadence, other content
            ok = [n for n in (C.normalize(st, e, collected_at=now, vocabulary=vocab) for e in entries)
                  if isinstance(n, C.Normalized)]
            assert ok and all(n.extracted["synthetic"] is True and n.extracted["topic_vocabulary"] == v.key
                              for n in ok)
            assert all(n.extracted["topics"] and set(n.extracted["topics"]) <= own for n in ok if not n.quarantined)
            assert not any(set(n.tags) & finance for n in ok), v.key
            assert not any(C.DISCLAIMER in n.content for n in ok), v.key  # no finance disclaimer outside finance
    # the category on record picks a hand-written vocabulary from the niche up; none covers running or baking
    assert C.vocabulary_for_path(["home-workouts", "strength-training", "fitness", "health-fitness"]) == "home_workouts"
    assert C.vocabulary_for_path(RE_NICHE.split("/")[::-1]) == "real_estate"
    assert C.vocabulary_for_path(["forex-education-beginners", "forex", "trading", "finance"]) == C.DEFAULT_VOCABULARY
    assert C.vocabulary_for_path(["couch-to-5k", "running", "fitness", "health-fitness"]) is None
    assert C.vocabulary_for_path(S.SOURDOUGH.split("/")[::-1]) is None
    # the decision (pure): the brand's niche, else the client's single subtree; nothing on record keeps the default
    vocab, basis = C.choose_vocabulary(SOURDOUGH_INDEX, ["sd"], ["ed"])  # the niche wins over the authorizations
    assert (vocab.key, [t.slug for t in vocab.topics]) == (C.TAXONOMY_VOCABULARY, SOURDOUGH_TOPICS)
    assert basis == {"key": C.TAXONOMY_VOCABULARY, "basis": "brand_niche", "node_id": "sd", "path": S.SOURDOUGH}
    vocab, basis = C.choose_vocabulary(SOURDOUGH_INDEX, [], ["bk"])
    assert [t.slug for t in vocab.topics][:3] == ["kw_baking", "kw_bread", "kw_oven"]
    assert (basis["key"], basis["basis"], basis["node_id"], basis["path"]) == (
        C.TAXONOMY_VOCABULARY, "client_taxonomy", "bk", S.BAKING)
    assert C.choose_vocabulary(SOURDOUGH_INDEX, [], []) == (C.DEFAULT_VOCABULARY, {
        "key": C.DEFAULT_VOCABULARY, "basis": "default_no_category_on_record", "node_id": None, "path": None})
    # two subtrees under one hand-written vocabulary: that one; subtrees that need different ones: refused, no guess
    assert C.choose_vocabulary(SOURDOUGH_INDEX, [], ["tr", "pf"])[0] == C.DEFAULT_VOCABULARY
    for roots in (["bk", "tr"], ["bk", "ed"], ["bk", "sd"]):
        vocab, basis = C.choose_vocabulary(SOURDOUGH_INDEX, [], roots)
        assert (vocab, basis["code"], basis["key"]) == (None, C.FIXTURE_CATEGORY_AMBIGUOUS, None), roots
    # a category whose names and keywords give no usable topic: refused (nothing invented)
    vocab, basis = C.choose_vocabulary(SOURDOUGH_INDEX, ["xx"], [])
    assert (vocab, basis["code"]) == (None, C.FIXTURE_CATEGORY_UNSUPPORTED) and "manual source" in basis["message"]
    unsupported = C.SourceView(source_id="s", source_type="rss_feed", name="LG", url=None, collector="fixture",
                               vocabulary=None,
                               vocabulary_basis={"code": C.FIXTURE_CATEGORY_AMBIGUOUS, "message": "m"})
    with pytest.raises(C.CollectorError) as e:
        C.FixtureCollector().fetch(unsupported, {}, now - timedelta(days=2), now)
    assert e.value.code == C.FIXTURE_CATEGORY_AMBIGUOUS


def test_10_a_non_finance_clients_research_run_collects_category_correct_synthetic_items(c, world, admin_engine):
    from brain_nexus.sandbox import intelligence_collect as C

    nodes = _real_estate(c)
    _authorize(c, A, nodes[RE_ROOT]["node_id"])
    _authorize(c, A, world["nodes"][S.FITNESS]["node_id"])
    cases = ((f"{A}-two", nodes[RE_NICHE]["node_id"], "real_estate", RE_NICHE),
             (f"{A}-one", world["nodes"][S.HOME_WORKOUTS]["node_id"], "home_workouts", S.HOME_WORKOUTS))
    for b, niche, key, path in cases:
        _niche(c, A, b, niche)
        own = {t.slug for t in C.VOCABULARIES[key].topics}
        src = _research_source(c, b)
        assert (src["collector"], src["synthetic"]) == ("fixture", True), src
        run = _collect(c, b, src["source_id"])
        assert (run["status"], run["synthetic"], run["error_code"]) == ("completed", True, None), run
        assert run["detail"]["topic_vocabulary"] == {"key": key, "basis": "brand_niche", "node_id": niche,
                                                     "path": path}, run["detail"]
        items = _research_items(c, b, src["source_id"])
        assert items and len(items) == run["new_count"] + run["quarantined_count"], (len(items), run)
        live = [i for i in items if i["processing_status"] != "quarantined"]
        assert live and all(i["synthetic"] is True for i in items)
        assert all(i["extracted_data"]["topic_vocabulary"] == key for i in items)
        assert all(i["extracted_data"]["topics"] and set(i["extracted_data"]["topics"]) <= own for i in live), key
        assert not any(set(i["tags"] or []) & {t.slug for t in C.TOPICS} for i in items), key
        assert all(C.VOCABULARIES[key].disclaimer in (i["content"] or "") for i in live
                   if i["item_type"] not in ("metric",)), key
        trends = _ok(c.get(f"{IH}/analysis/trends", headers=h(f"{b}:editor"),
                           params={"brand_id": b, "window_days": 7}))
        assert trends["topics"] and {t["topic"] for t in trends["topics"]} <= own, trends["topics"]
    # real collectors stay disabled whatever the category: the fetch is refused before any I/O
    off = _research_source(c, f"{A}-two", collector="rss")
    run = _collect(c, f"{A}-two", off["source_id"])
    assert (run["status"], run["error_code"]) == ("failed", "COLLECTOR_DISABLED"), run


def test_10_a_category_without_a_hand_written_vocabulary_collects_from_its_own_taxonomy_keywords(c, world,
                                                                                                 admin_engine):
    from brain_nexus.sandbox import intelligence_collect as C

    b, niche = f"{B}-two", world["nodes"][S.SOURDOUGH]["node_id"]
    _authorize(c, B, world["nodes"][S.BAKING]["node_id"])
    _niche(c, B, b, niche)
    src = _research_source(c, b)
    run = _collect(c, b, src["source_id"])
    assert (run["status"], run["synthetic"], run["error_code"]) == ("completed", True, None), run
    assert run["detail"]["topic_vocabulary"] == {"key": C.TAXONOMY_VOCABULARY, "basis": "brand_niche",
                                                 "node_id": niche, "path": S.SOURDOUGH}, run["detail"]
    own = set(SOURDOUGH_TOPICS)  # the seed's own names and keywords of the sourdough lineage
    items = _research_items(c, b, src["source_id"])
    assert items and len(items) == run["new_count"] + run["quarantined_count"], (len(items), run)
    live = [i for i in items if i["processing_status"] != "quarantined"]
    assert live and all(i["synthetic"] is True for i in items)
    assert all(i["extracted_data"]["topic_vocabulary"] == C.TAXONOMY_VOCABULARY for i in items)
    assert all(i["extracted_data"]["topics"] and set(i["extracted_data"]["topics"]) <= own for i in live)
    assert not any(set(i["tags"] or []) & {t.slug for t in C.TOPICS} for i in items)  # never finance
    assert not any(C.DISCLAIMER in (i["content"] or "") for i in items)
    assert all(C.TAXONOMY_DISCLAIMER in (i["content"] or "") for i in live if i["item_type"] not in ("metric",))
    trends = _ok(c.get(f"{IH}/analysis/trends", headers=h(f"{b}:editor"), params={"brand_id": b, "window_days": 7}))
    assert trends["topics"] and {t["topic"] for t in trends["topics"]} <= own, trends["topics"]
    assert all(t["label"] == C.topic_label(t["topic"]) for t in trends["topics"]), trends["topics"]
    # a manual import in that category is labelled with the same keyword topics; its own tags stay as given
    manual = _research_source(c, b, source_type="manual_entry", permission_basis=None)
    m = _collect(c, b, manual["source_id"], mode="manual", entries=[{
        "title": "Feeding a sourdough starter", "content": "A starter is fed flour and water on a schedule.",
        "tags": ["levain"], "synthetic": True}])
    assert (m["status"], m["new_count"]) == ("completed", 1), m
    assert m["detail"]["topic_vocabulary"]["key"] == C.TAXONOMY_VOCABULARY
    [item] = _research_items(c, b, manual["source_id"])
    assert (item["extracted_data"]["topics"], item["extracted_data"]["topic_vocabulary"]) == (
        ["kw_starter"], C.TAXONOMY_VOCABULARY), item["extracted_data"]
    assert item["tags"] == ["levain", "kw_starter"], item["tags"]
    # several authorized categories that need different vocabularies, and no niche on the brand: refused, no guess
    _authorize(c, B, world["nodes"]["education"]["node_id"])
    amb = _research_source(c, f"{B}-one")
    r = _collect(c, f"{B}-one", amb["source_id"])
    assert (r["status"], r["error_code"], r["new_count"]) == ("failed", C.FIXTURE_CATEGORY_AMBIGUOUS, 0), r
    assert "niche" in r["error_detail"], r["error_detail"]
    assert _research_items(c, f"{B}-one", amb["source_id"]) == []
    with admin_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM research_raw_evidence WHERE source_id = :s"),
                         {"s": uuid.UUID(amb["source_id"])}).scalar_one()
    assert n == 0  # nothing was fetched or stored


# ---- finding 3: promotion consent / withdraw on another client's id is absent (404); own ids keep the state machine --
FIT_NOTE = ("Members say a ten-minute bodyweight circuit before work is the routine they keep; a short warm-up makes "
            "starting easier. (synthetic test note)")


def _promotion(c, tenant: str, node_id: str, title: str) -> str:
    item = _ok(c.post(f"{CL}/{tenant}/client-intelligence", headers=h(f"{tenant}:admin1"), json={"ai_use": "allowed",
        "title": title, "content": FIT_NOTE, "node_id": node_id, "source_label": "LG synthetic member survey",
        "synthetic": True}), 201)
    _ok(c.post(f"{CL}/{tenant}/client-intelligence/{item['item_id']}/review", headers=h(f"{tenant}:admin2"),
               json={"decision": "approve", "note": "independent synthetic review"}))
    pr = _ok(c.post(f"{CL}/{tenant}/promotions", headers=h(f"{tenant}:admin1"),
                    json={"client_item_id": item["item_id"], "node_id": node_id}), 201)
    assert pr["status"] == "proposed", pr
    return pr["promotion_id"]


def _promotion_events(admin_engine, pid: str) -> list[str]:
    with admin_engine.connect() as conn:
        return [r[0] for r in conn.execute(text(
            "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE event->'detail'->>'promotion_id' = :p"
            " ORDER BY tenant_id, chain_index"), {"p": pid})]


def test_3_another_clients_promotion_id_is_absent_and_own_promotions_keep_the_state_machine(c, world, admin_engine):
    node = world["nodes"][S.HOME_WORKOUTS]["node_id"]  # inside A's authorized fitness subtree (finding 11 above)
    a_pid = _promotion(c, A, node, "LG finding 3 member note")
    consent = {"statement": "We consent to sharing this synthetic note."}

    def absent(r) -> tuple:
        body = _err(r, 404, "NOT_FOUND")
        assert a_pid not in r.text, r.text
        return body["error_code"], body["message"], body.get("details")

    # B's admin addressing A's promotion through B's own scope: absent, exactly like an id that names nothing
    for verb, body in (("consent", consent), ("withdraw", None)):
        unknown = absent(c.post(f"{CL}/{B}/promotions/{uuid.uuid4()}/{verb}", headers=h(f"{B}:admin1"), json=body))
        assert absent(c.post(f"{CL}/{B}/promotions/{a_pid}/{verb}", headers=h(f"{B}:admin1"), json=body)) == unknown
        # and an unknown id in A's own scope is absent too (no longer a 409 "state" answer)
        assert absent(c.post(f"{CL}/{A}/promotions/{uuid.uuid4()}/{verb}", headers=h(f"{A}:admin2"),
                             json=body)) == unknown
        # A's path stays out of B's reach (unchanged refusal)
        _err(c.post(f"{CL}/{A}/promotions/{a_pid}/{verb}", headers=h(f"{B}:admin1"), json=body), 403, "SCOPE_DENIED")
    mine = next(x for x in _ok(c.get(f"{CL}/{A}/promotions", headers=h(f"{A}:admin1")))["promotions"]
                if x["promotion_id"] == a_pid)
    assert (mine["status"], mine["consent_by"]) == ("proposed", None), mine  # nothing was touched
    assert _promotion_events(admin_engine, a_pid) == ["client.knowledge.promotion_proposed"]
    # A's own promotion: the state machine is unchanged (one consent, then 409 INVALID_STATE for a closed state)
    assert _ok(c.post(f"{CL}/{A}/promotions/{a_pid}/consent", headers=h(f"{A}:admin2"), json=consent))["status"] == \
        "consented"
    _err(c.post(f"{CL}/{A}/promotions/{a_pid}/consent", headers=h(f"{A}:admin2"), json=consent), 409, "INVALID_STATE")
    assert _ok(c.post(f"{CL}/{A}/promotions/{a_pid}/withdraw", headers=h(f"{A}:admin1")))["status"] == "withdrawn"
    for verb, body in (("withdraw", None), ("consent", consent)):
        e = _err(c.post(f"{CL}/{A}/promotions/{a_pid}/{verb}", headers=h(f"{A}:admin1"), json=body), 409,
                 "INVALID_STATE")
        assert e["message"] == {"withdraw": "no open promotion with this id",
                                "consent": "no proposed promotion with this id"}[verb], e
    assert _promotion_events(admin_engine, a_pid) == ["client.knowledge.promotion_proposed",
                                                      "client.knowledge.promotion_consented",
                                                      "client.knowledge.promotion_withdrawn"]
