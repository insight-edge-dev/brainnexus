"""Mission 45 (CA44-O01, CA44-O02; migration 0101): what happens with a plan is recorded. A step is done with what shows it and may wait for
another one; two priorities that stand against each other are a question another person ends; the list of a day is kept; the ways to do a
plan are worked out from counted pieces, and a forecast stands beside what came. Throwaway database, everything synthetic."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import plan_records as PR
from brain_nexus.infra import bootstrap
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.m45_content_support import finished
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

OP, A, B = "platform-operator", "m45pr", "m45pu"
TOK = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45pr-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"]}, "writer": {"roles": ["brand_editor"]}, "judge": {"roles": ["sandbox_approver"]},
                      "helper": {"roles": ["sandbox_approver"]}, "reader": {"roles": ["client_viewer"]}, "robot": {"roles": ["brand_editor"], "human": False},
                      "single": {"roles": ["brand_editor"], "brand_id": f"{_cid}-two"}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, "human": True, **_spec}
URL, ONE, TWO = "/sandbox/v1/content-strategy", f"{A}-one", f"{A}-two"
GOAL = "More people bake at home"
PLAN = {"goals": [GOAL], "audience": "People who bake for the first time", "pillars": [{"name": "Bread dough", "share": 100}], "languages": ["en"],
        "channels": [{"platform": "youtube", "formats": ["youtube_short"], "posts_per_week": 5}, {"platform": "instagram", "formats": ["static_graphic"], "posts_per_week": 2}],
        "assumptions": ["The shop answers within a day."]}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45pr-{uuid.uuid4()}"}


def day(n: int) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=n)).isoformat()


def step(title: str, due: int, owner: str = "writer", **over) -> dict:
    return {"title": title, "goal": GOAL, "owner": f"{A}-{owner}", "due": day(due), "metric": "views", "target": 100, **over}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid in (A, B):
            cr = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 5,
                "brands": [{"brand_id": f"{cid}-{n}", "name": n.title()} for n in ("one", "two")]}), 201)
            ok(client.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                           json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
            for n, roles in (("writer", ["brand_editor"]), ("judge", ["sandbox_approver"]), ("helper", ["sandbox_approver"])):
                ok(client.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={"actor_id": f"{cid}-{n}", "display_name": n.title(), "roles": roles}), 201)
        yield client


def draft(c, brand: str = ONE, **over):
    return c.put(f"{URL}/draft", headers=H("writer"), json={"brand_id": brand, "strategy": {**PLAN, **over}})


def approve(c, brand: str = ONE, **over) -> dict:
    v = ok(draft(c, brand, **over))
    ok(c.post(f"{URL}/{v['strategy_id']}/submit", headers=H("writer"), json={"brand_id": brand}))
    return ok(c.post(f"{URL}/{v['strategy_id']}/decision", headers=H("judge"), json={"brand_id": brand, "approve": True}))


def steps(c, brand: str = ONE) -> dict[str, dict]:
    return {x["title"]: x for x in ok(c.get(URL, headers=H("writer"), params={"brand_id": brand}))["next_steps"]}


def mark(c, ref: str, done: bool = True, who: str = "writer", brand: str = ONE, **over):
    return c.post(f"{URL}/steps", headers=H(who), json={"brand_id": brand, "ref": ref, "done": done, "evidence": "the film is in the library", **over})


def ordered(c, who: str = "writer") -> list[dict]:
    return ok(c.get(f"{URL}/priorities", headers=H(who)))["items"]


def test_a_step_waits_only_for_an_earlier_step_of_the_plan(c):
    a, b = step("Film the first loaf", 2), step("Write the recipe", 5, "helper")
    for bad in ([{**a, "after": ["Nothing like this"]}], [{**a, "after": [a["title"]]}], [{**a, "after": [b["title"]]}, b],
                [{**a, "due": b["due"], "after": [b["title"]]}, {**b, "after": [a["title"]]}], [a, {**b, "after": [a["title"], a["title"]]}]):
        assert draft(c, steps=bad).status_code == 422, bad
    approve(c, steps=[a, {**b, "after": [a["title"]]}])
    got = steps(c)
    assert got["Write the recipe"]["waits_for"] == ["Film the first loaf"] and got["Film the first loaf"]["waits_for"] == []


def test_a_step_is_done_with_what_shows_it_and_stays_done_in_the_next_version(c, kill_switch):
    got = steps(c)
    film, recipe = got["Film the first loaf"]["ref"], got["Write the recipe"]["ref"]
    assert no(mark(c, recipe, who="helper")) == (409, "STEP_WAITS")
    assert no(mark(c, film, who="helper")) == (403, "FORBIDDEN")  # neither the person who does it nor somebody who writes the plan
    assert mark(c, film, evidence=" ").status_code == 422 and no(mark(c, "step:" + "0" * 24)) == (404, "STEP_NOT_FOUND")
    for who in ("reader", "robot", f"{B}:admin"):
        assert mark(c, film, who=who).status_code == 403, who
    with kill_switch("brand", ONE):  # a stop is not passed
        assert mark(c, film).status_code == 409
    d = ok(mark(c, film, result=120))
    assert (d["state"], d["done"]["by"], d["done"]["result"], d["done"]["evidence"]) == ("done", f"{A}-writer", 120, "the film is in the library")
    assert no(mark(c, film)) == (409, "STEP_STATE")
    assert steps(c)["Write the recipe"]["waits_for"] == [] and film not in {x["ref"] for x in ordered(c)}
    ok(mark(c, recipe, who="helper"))
    assert no(mark(c, film, done=False)) == (409, "STEP_NEEDED")
    ok(mark(c, recipe, done=False, evidence="a line is missing"))
    approve(c, steps=[step("Film the first loaf", 2), step("Write the recipe", 6, "helper", after=["Film the first loaf"])])
    got = steps(c)
    assert got["Film the first loaf"]["state"] == "done" and got["Write the recipe"]["ref"] != recipe  # another day is another promise
    assert got["Write the recipe"]["done"] is None


def test_two_priorities_against_each_other_are_a_question_until_another_person_decides(c):
    approve(c, TWO, steps=[step("Answer the letters", 1), step("Paint the wall", 9, "helper")])
    two, recipe = steps(c, TWO), steps(c)["Write the recipe"]["ref"]
    letters, wall = two["Answer the letters"]["ref"], two["Paint the wall"]["ref"]
    q = {"first": letters, "second": recipe, "question": "Only one of them fits into the week", "evidence": "the calendar of the week"}
    for who, body, want in (("reader", q, 403), ("robot", q, 403), (f"{B}:admin", q, 404), ("single", q, 404), ("writer", {**q, "second": letters}, 422), ("writer", {**q, "evidence": ""}, 422)):
        assert c.post(f"{URL}/questions", headers=H(who), json=body).status_code == want, who
    one, = ok(c.post(f"{URL}/questions", headers=H("writer"), json=q))["open"]
    assert (one["first"], one["second"], one["can"]) == ("Answer the letters", "Write the recipe", {"decide": False, "take_back": True})
    assert no(c.post(f"{URL}/questions", headers=H("writer"), json={**q, "first": recipe, "second": letters})) == (409, "QUESTION_OPEN")
    both = [x for x in ordered(c) if x["ref"] in (letters, recipe)]
    assert all(x["question_id"] == one["question_id"] and "Only one of them" in x["conflicts"][-1]["text"] and "the calendar of the week" in x["conflicts"][-1]["evidence"] for x in both)
    assert no(mark(c, letters, brand=TWO)) == (409, "STEP_QUESTIONED")
    end = f"{URL}/questions/{one['question_id']}/end"
    say = {"outcome": "second", "reason": "The recipe is promised for a day"}
    for who in ("writer", "helper", "padmin"):  # who asked, who does one of the two, and the platform decide nothing here
        assert c.post(end, headers=H(who), params={}, json={**say, **({"tenant_id": A} if who == "padmin" else {})}).status_code == 403, who
    assert no(c.post(end, headers=H("judge"), json={**say, "outcome": "withdrawn"})) == (403, "NOT_YOURS")
    done = ok(c.post(end, headers=H("judge"), json=say))
    assert done["open"] == [] and (done["ended"][0]["decided_by"], done["ended"][0]["outcome"]) == (f"{A}-judge", "second")
    assert no(c.post(end, headers=H("judge"), json=say)) == (404, "QUESTION_NOT_FOUND")
    refs = [x["ref"] for x in ordered(c)]
    assert refs.index(letters) == refs.index(recipe) + 1  # it is due earlier and still comes second
    assert next(x for x in ordered(c) if x["ref"] == letters)["behind"] == "Write the recipe"
    other = ok(c.post(f"{URL}/questions", headers=H("writer"), json={**q, "second": wall}))["open"][0]
    assert ok(c.post(f"{URL}/questions/{other['question_id']}/end", headers=H("writer"), json={"outcome": "withdrawn", "reason": "Both fit"}))["open"] == []


def test_the_list_of_a_day_is_kept_and_only_kept_again_when_it_changed(c, db, settings):
    pr, today = PR.PlanRecords(db, settings), datetime.now(timezone.utc).date()
    first = pr.keep_all(today)
    assert first["failed"] == 0 and first["kept"] >= 2 and pr.keep_all(today)["kept"] == 0
    d = ok(c.get(f"{URL}/days", headers=H("writer"), params={"brand_id": TWO}))["days"][0]
    assert (d["day"], d["version"], d["kept_by"], d["done"]) == (today.isoformat(), 1, PR.SYSTEM, 0) and "Answer the letters" in {x["title"] for x in d["items"]}
    keep = lambda: ok(c.post(f"{URL}/days", headers=H("writer"), json={"brand_id": TWO}))  # noqa: E731
    assert keep()["kept"] is False
    ok(mark(c, steps(c, TWO)["Answer the letters"]["ref"], brand=TWO))
    d = keep()
    assert d["kept"] is True and (d["days"][0]["version"], d["days"][0]["kept_by"], d["days"][0]["done"]) == (2, f"{A}-writer", 1)
    with db.scoped(A, TWO) as conn:
        assert conn.execute(text("SELECT version FROM daily_plans WHERE brand_id = :b ORDER BY 1"), {"b": TWO}).scalars().all() == [1, 2]
    assert c.get(f"{URL}/days", headers=H("reader"), params={"brand_id": TWO}).status_code == 403
    assert c.get(f"{URL}/days", headers=H(f"{B}:admin"), params={"brand_id": TWO}).status_code == 403


def test_the_ways_are_worked_out_from_the_numbers():
    m = {"per_week": 3.5, "why_not": None, "branded": 3, "other": 7, "unknown": 0}
    first, last = date(2027, 1, 1), date(2027, 1, 28)
    plan, less, later = PR.ways(PLAN, m, first, last)
    assert (plan["pieces"], plan["fits"], less["pieces"], less["last_day"], later["pieces"], later["last_day"]) == (28, False, 14, "2027-01-28", 28, "2027-02-25")
    assert [x["posts_per_week"] for x in less["channels"]] == [2, 1] and "14 of the 28" in plan["gives_up"] and "28 days later" in later["gives_up"]
    assert [w["fits"] for w in PR.ways(PLAN, {**m, "per_week": 7.0}, first, last)] == [True]
    only, = PR.ways(PLAN, {**m, "per_week": None, "why_not": "nobody knows"}, first, last)
    assert only["fits"] is None and only["gives_up"] == "nobody knows"  # nothing is guessed
    assert [w["way"] for w in PR.ways(PLAN, {**m, "per_week": 0.1}, first, last)] == ["as_planned", "as_measured"]  # five years later is no plan
    assert PR.balance({"branded_share": 60}, m) == {"wanted": 60, "measured": 30, "pieces": 10, "unknown": 0, "far_off": True}
    assert PR.balance({}, m)["far_off"] is False


def test_a_forecast_is_kept_with_its_numbers_and_what_came_stands_beside_it(c, admin_engine):
    get = lambda who="writer", brand=ONE: c.get(f"{URL}/scenarios", headers=H(who), params={"brand_id": brand})  # noqa: E731
    new = ok(get())
    assert new["measured"]["per_week"] is None and "1 day(s) only" in new["measured"]["why_not"] and [w["fits"] for w in new["ways"]] == [None]
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE brands SET created_at = now() - interval '60 days' WHERE brand_id = :b"), {"b": ONE})
    assert "No piece was approved" in ok(get())["measured"]["why_not"]
    for n in range(6):
        got = finished(admin_engine, f"Piece {n}", brand=ONE, tenant=A, prop=f"{ONE}-main")
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("UPDATE approvals SET decision = 'GO', approver_id = 'x', created_at = now() - make_interval(days => :n) WHERE approval_id = CAST(:a AS uuid)"),
                         {"a": str(got["approval"]), "n": n})
    v = ok(draft(c, branded_share=20))
    s = ok(get())
    assert (s["version"], s["measured"]["pieces"], s["measured"]["per_week"], s["measured"]["branded"]) == (v["version"], 6, 1.5, 6)
    assert [w["way"] for w in s["ways"]] == ["as_planned", "as_measured", "later"] and s["ways"][0]["fits"] is False
    assert (s["balance"]["wanted"], s["balance"]["measured"], s["balance"]["far_off"]) == (20, 100, True)
    body = {"brand_id": ONE, "strategy_id": v["strategy_id"], "way": "as_measured", "reason": "This is what we can really do"}
    assert c.post(f"{URL}/forecasts", headers=H("judge"), json=body).status_code == 403
    f = ok(c.post(f"{URL}/forecasts", headers=H("writer"), json=body))["forecasts"][0]
    assert (f["way"], f["pieces"], f["came"], f["over"], f["kept_by"]) == ("as_measured", s["ways"][1]["pieces"], 1, False, f"{A}-writer")  # one came today
    assert no(c.post(f"{URL}/forecasts", headers=H("writer"), json={**body, "strategy_id": str(uuid.uuid4())})) == (404, "NOT_FOUND")
    assert get("reader").status_code == 403 and get(f"{B}:admin").status_code == 403


def test_the_database_keeps_the_history_and_the_walls_and_0101_goes_back_only_without_records(c, db, settings, admin_engine):
    with db.scoped(B) as conn:
        for t in ("plan_step_events", "priority_questions", "priority_question_ends", "daily_plans", "plan_forecasts"):
            assert conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id = :t"), {"t": A}).scalar() == 0, t
    for sql in ("UPDATE plan_step_events SET evidence = 'other'", "DELETE FROM daily_plans", "UPDATE priority_question_ends SET outcome = 'both'"):
        with pytest.raises(DBAPIError), db.scoped(A) as conn:
            conn.execute(text(sql))
    with pytest.raises(DBAPIError, match="another person decides"), db.scoped(A) as conn:
        q = conn.execute(text("INSERT INTO priority_questions (tenant_id, brand_id, other_brand_id, first_ref, first_title, second_ref, second_title, question, evidence, opened_by)"
                              " VALUES (:t, :b, :b, 'x', 'x', 'y', 'y', 'why', 'because', 'me') RETURNING question_id"), {"t": A, "b": ONE}).scalar_one()
        conn.execute(text("INSERT INTO priority_question_ends (question_id, tenant_id, brand_id, outcome, reason, decided_by) VALUES (:q, :t, :b, 'first', 'mine', 'me')"),
                     {"q": q, "t": A, "b": ONE})
    drop_m44_rows(admin_engine, keep=("plan_step_events", "priority_question_ends", "priority_questions", "daily_plans", "plan_forecasts"))
    with pytest.raises(DBAPIError, match="PLAN_RECORDS_PRESENT"):
        _alembic("downgrade", "0101_plan_records-1")
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", "0101_plan_records-1")
        with admin_engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('daily_plans'), to_regproc('plan_record_rules')")).one() == (None, None)
            assert conn.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = 'daily_plans'")).scalar() == 0
        _alembic("upgrade", "0101_plan_records")
        with admin_engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM pg_policy WHERE polname = 'access_scope' AND polrelid IN ('daily_plans'::regclass, 'plan_forecasts'::regclass)")).scalar() == 2
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
