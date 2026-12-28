"""Mission 45: an approved strategy says who does what for which goal until when, and by which number it is judged. Throwaway database,
everything synthetic. A plan with a gap says so; a stop of the work and a conflict are named with where they were seen; the platform's
administrator sees all steps in one order and approves none."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.content_strategy import _sha
from brain_nexus.scenarios import inprocess

OP, A, B = "platform-operator", "m45ps", "m45pt"
TOK = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45ps-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
for _cid in (A, B):
    for _k, _r in {"admin": ["tenant_admin"], "writer": ["brand_editor"], "judge": ["sandbox_approver"], "reader": ["client_viewer"]}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "roles": _r, "tenant_id": _cid, "human": True}
URL, ONE, TWO = "/sandbox/v1/content-strategy", f"{A}-one", f"{A}-two"
GOALS = ["More people bake at home", "More questions reach the shop"]
PLAN = {"goals": GOALS, "audience": "People who bake for the first time", "pillars": [{"name": "Bread dough", "share": 100}],
        "channels": [{"platform": "youtube", "formats": ["youtube_short"], "posts_per_week": 3}], "languages": ["en"]}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45ps-{uuid.uuid4()}"}


def day(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def step(title: str, due: int, owner: str = "writer", goal: str = GOALS[0], **over) -> dict:
    return {"title": title, "goal": goal, "owner": f"{A}-{owner}", "due": day(due), "metric": "views", "target": 100, **over}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid in (A, B):
            cr = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 5,
                "brands": [{"brand_id": f"{cid}-{n}", "name": n.title()} for n in ("one", "two")]}), 201)
            ok(client.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                           json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
            for n, roles in (("writer", ["brand_editor"]), ("judge", ["sandbox_approver"]), ("helper", ["publisher"])):
                ok(client.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={
                    "actor_id": f"{cid}-{n}", "display_name": n.title(), "roles": roles}), 201)
        yield client


def draft(c, brand: str = ONE, **over):
    return c.put(f"{URL}/draft", headers=H("writer"), json={"brand_id": brand, "strategy": {**PLAN, **over}})


def approve(c, brand: str = ONE, **over) -> dict:
    v = ok(draft(c, brand, **over))
    ok(c.post(f"{URL}/{v['strategy_id']}/submit", headers=H("writer"), json={"brand_id": brand}))
    return ok(c.post(f"{URL}/{v['strategy_id']}/decision", headers=H("judge"), json={"brand_id": brand, "approve": True}))


def view(c, brand: str = ONE, who: str = "writer") -> dict:
    return ok(c.get(URL, headers=H(who), params={"brand_id": brand}))


def test_a_step_needs_a_goal_a_person_of_the_team_a_day_and_a_number(c):
    s = step("Film the first loaf", 5)
    for bad in ({**s, "goal": "Another goal"}, {**s, "due": None}, {k: v for k, v in s.items() if k != "metric"}, {k: v for k, v in s.items() if k != "owner"}):
        assert draft(c, steps=[bad]).status_code == 422
    assert draft(c, steps=[s, {**s, "due": day(6)}]).status_code == 422  # one name, two steps
    no(draft(c, steps=[{**s, "owner": "nobody-here"}]), 409, "PERSON_NOT_AVAILABLE")
    no(draft(c, steps=[{**s, "owner": f"{B}-writer"}]), 409, "PERSON_NOT_AVAILABLE")  # a person of another client
    v = ok(draft(c, steps=[{**s, "target": None}]))
    assert v["gaps"] == [f"Nobody does anything for the goal \u201c{GOALS[1]}\u201d yet.", "Nobody has written what the plan assumes.",
                         "\u201cFilm the first loaf\u201d is measured without a target."]
    assert view(c)["next_steps"] == []  # a draft is no plan


def test_a_step_outside_the_days_of_the_version_is_not_sent_for_approval(c):
    v = ok(c.put(f"{URL}/draft", headers=H("writer"), json={"brand_id": ONE, "valid_to": day(10), "strategy": {**PLAN, "steps": [step("Too late", 11)]}}))
    e = c.post(f"{URL}/{v['strategy_id']}/submit", headers=H("writer"), json={"brand_id": ONE})
    no(e, 409, "STRATEGY_INCOMPLETE")  # a goal nobody works for and assumptions nobody wrote: no person is asked to approve that
    assert e.json()["details"]["gaps"] == [f"Nobody does anything for the goal \u201c{GOALS[1]}\u201d yet.", "Nobody has written what the plan assumes."]
    v = ok(c.put(f"{URL}/draft", headers=H("writer"), json={"brand_id": ONE, "valid_to": day(10), "strategy": {
        **PLAN, "steps": [step("Too late", 11), step("Answer the questions", 5, goal=GOALS[1])], "assumptions": ["None."]}}))
    no(c.post(f"{URL}/{v['strategy_id']}/submit", headers=H("writer"), json={"brand_id": ONE}), 409, "STEP_OUTSIDE")
    assert view(c)["versions"][0]["status"] == "DRAFT"


def test_the_approved_steps_have_an_owner_a_goal_and_an_approval_and_a_stop_stands_above_them(c, kill_switch):
    v = approve(c, steps=[step("Film the first loaf", 2), step("Answer the questions", 30, "helper", GOALS[1])], assumptions=["The shop answers within a day."])
    assert v["gaps"] == [] and v["decided_by"] == f"{A}-judge"
    got = view(c)["next_steps"]
    assert [(x["title"], x["goal"], x["owner_name"], x["state"], x["rank"], x["approved_by"], x["conflicts"]) for x in got] == [
        ("Film the first loaf", GOALS[0], "Writer", "this_week", 1, f"{A}-judge", []),
        ("Answer the questions", GOALS[1], "Helper", "later", 2, f"{A}-judge", [])]
    with kill_switch("brand", ONE):
        got = view(c)["next_steps"]
        assert {x["state"] for x in got} == {"stopped"} and all("stop of the work (brand)" in x["conflicts"][0]["evidence"] for x in got)
    no(c.get(URL, headers=H("reader"), params={"brand_id": ONE}), 403, "FORBIDDEN")  # a read-only account reads no strategy and no team
    assert {x["actor_id"] for x in view(c)["team"]} >= {f"{A}-writer", f"{A}-helper"}


def test_which_titles_are_one_piece_of_work():
    from brain_nexus.core.content_strategy import same_work

    assert same_work("Answer the questions", "Answer questions daily") and same_work("Film the first loaf of bread", "Film the first bread loaf")
    for a, b in (("Post the weekly offer", "Post the weekly recipe"), ("Film the first loaf", "Film the second loaf"), ("Write the newsletter", "Send the newsletter")):
        assert not same_work(a, b), (a, b)


def test_two_people_with_the_same_work_are_named_and_one_of_them_does_it(c, admin_engine):
    both = [step("Film the first loaf of bread", 20), step("Film the first bread loaf", 40, "helper"), step("Answer the questions", 60, "helper", GOALS[1])]
    v = ok(draft(c, TWO, steps=both, assumptions=["None."]))
    assert len(v["gaps"]) == 1 and "the same work for two people" in v["gaps"][0]  # said while it is written
    e = c.post(f"{URL}/{v['strategy_id']}/submit", headers=H("writer"), json={"brand_id": TWO})
    no(e, 409, "STRATEGY_INCOMPLETE")  # Mission 45 (TR04-06): nobody is asked to approve two owners of one work
    assert e.json()["details"]["gaps"] == v["gaps"]
    # a plan that was approved before this rule stays in force, and the list names both
    v = approve(c, TWO, steps=[both[0], step("Bake the second one", 40, "helper"), both[2]], assumptions=["None."])
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        key = {"i": v["strategy_id"]}
        payload = conn.execute(text("SELECT payload FROM content_strategies WHERE strategy_id = CAST(:i AS uuid)"), key).scalar_one()
        payload = json.loads(json.dumps(payload).replace("Bake the second one", "Film the first bread loaf"))
        conn.execute(text("UPDATE content_strategies SET payload = CAST(:p AS jsonb), payload_sha256 = :s WHERE strategy_id = CAST(:i AS uuid)"),
                     {**key, "p": json.dumps(payload), "s": _sha(payload)})
    got = {x["title"]: x["conflicts"] for x in view(c, TWO)["next_steps"]}
    assert "same work as \u201cFilm the first bread loaf\u201d of Helper" in got["Film the first loaf of bread"][0]["text"]
    assert "of Writer" in got["Film the first bread loaf"][0]["text"] and got["Answer the questions"] == []
    approve(c, TWO, steps=[step("Film the first loaf of bread", 20), step("Film the first bread loaf", 40), step("Answer the questions", 60, "helper", GOALS[1])],
            assumptions=["None."])  # one person does both: nothing to settle
    assert not any(x["conflicts"] for x in view(c, TWO)["next_steps"])


def test_a_person_with_too_much_in_one_week_and_one_who_left_are_named(c):
    approve(c, steps=[step("One", 1), step("Two", 3), step("Three", 6), step("Four", 40, goal=GOALS[1]), step("Five", 2, "helper")],
            assumptions=["None."])
    got = {x["title"]: x["conflicts"] for x in view(c)["next_steps"]}
    assert {k for k, v in got.items() if v} == {"One", "Two", "Three"} and "One; Two; Three" in got["Two"][0]["evidence"]
    m = ok(c.get(f"/sandbox/v1/clients/{A}/team/{A}-helper/access", headers=H("admin")))
    ok(c.post(f"/sandbox/v1/clients/{A}/team/{A}-helper/lifecycle", headers=H("admin"), json={"to": "suspended", "reason": "on leave", "expected_version": m["version"]}))
    five = next(x for x in view(c)["next_steps"] if x["title"] == "Five")
    assert "not an active member" in five["conflicts"][0]["text"] and five["conflicts"][0]["evidence"].startswith("the team list")


def test_the_platform_sees_one_order_over_all_clients_and_a_client_only_its_own(c):
    approve(c, TWO, steps=[step("Before all others", 0), step("Answer the questions", 50, goal=GOALS[1])], assumptions=["None."])
    r = ok(c.get("/sandbox/v1/platform/priorities", headers=H("padmin")))
    mine = [x for x in r["items"] if x["tenant_id"] == A and x["kind"] == "step"]
    assert mine[0]["title"] == "Before all others" and [x["due"] for x in mine] == sorted(x["due"] for x in mine)
    assert all(x["owner"] and x["goal"] and x["client_name"] and x["brand_name"] and x["approved_by"] for x in mine) and r["brands_without_steps"] >= 2
    for who in ("admin", "writer", f"{B}:admin"):
        assert c.get("/sandbox/v1/platform/priorities", headers=H(who)).status_code == 403
    assert c.get(URL, headers=H(f"{B}:admin"), params={"brand_id": ONE}).status_code == 403
