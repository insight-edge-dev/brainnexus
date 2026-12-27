"""Mission 45: one list of what comes first over all brands. A step of the strategy, a goal of a property and a launch with open points
each name a person, a day and a number; what is missing stands at the top. Throwaway database, everything synthetic."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from brain_nexus.scenarios import inprocess

OP, A, B = "platform-operator", "m45pl", "m45pm"
TOK = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45pl-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"]}, "writer": {"roles": ["brand_editor"]}, "judge": {"roles": ["sandbox_approver"]},
                      "single": {"roles": ["brand_editor"], "brand_id": f"{_cid}-two"}, "reader": {"roles": ["client_viewer"]}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, "human": True, **_spec}
V = "/sandbox/v1"
ALL, OWN, ONE = f"{V}/platform/priorities", f"{V}/content-strategy/priorities", f"{A}-one"
PROP = f"{V}/clients/{A}/properties/{ONE}-main"


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45pl-{uuid.uuid4()}"}


def day(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, as_in_production):
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid in (A, B):
            cr = ok(client.post(f"{V}/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 5,
                "brands": [{"brand_id": f"{cid}-{n}", "name": n.title()} for n in ("one", "two")]}), 201)
            ok(client.post(f"{V}/platform/clients/{cid}/status", headers=H("padmin"),
                           json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
            for n, roles in (("writer", ["brand_editor"]), ("judge", ["sandbox_approver"])):
                ok(client.post(f"{V}/clients/{cid}/team", headers=H(f"{cid}:admin"), json={"actor_id": f"{cid}-{n}", "display_name": n.title(), "roles": roles}), 201)
        yield client


def items(c, who: str = "padmin", url: str = ALL, brand: str | None = ONE) -> list[dict]:
    return [x for x in ok(c.get(url, headers=H(who)))["items"] if brand in (None, x["brand_id"])]


def goals(c, **over) -> None:
    v = ok(c.get(PROP, headers=H("admin")))["version"]
    ok(c.patch(PROP, headers=H("admin"), json={"expected_version": v, "goals": [{"metric": "approved posts", "target": 5, "unit": "posts", "days": 30, **over}]}))


def test_a_launch_with_open_points_stands_at_the_top_until_a_person_and_a_day_are_named(c):
    launch, = items(c)
    assert (launch["kind"], launch["owner"], launch["due"], launch["state"], launch["metric"], launch["target"]) == ("launch", None, None, "open", "open points", 0)
    assert launch["gaps"] == ["Nobody answers for it yet.", "It has no date yet."] and "goals" in launch["goal"]
    ref = {"kind": "task", "ref": f"launch:{ONE}-main"}
    due = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    ok(c.post(f"{V}/work/assignments", headers=H("admin"), json={**ref, "assignee": f"{A}-writer", "due_at": due}))
    launch, = items(c)
    assert (launch["owner_name"], launch["due"], launch["state"], launch["gaps"]) == ("Writer", due[:10], "this_week", [])
    r = c.post(f"{V}/work/assignments", headers=H("admin"), json={"kind": "task", "ref": f"launch:{B}-one-main", "assignee": f"{A}-writer"})
    assert r.status_code == 404  # another client's launch does not exist here
    assert c.post(f"{V}/work/assignments", headers=H(f"{A}:single"), json={**ref, "assignee": f"{A}-writer"}).status_code == 404  # nor another brand's


def test_a_goal_a_step_and_a_launch_stand_in_one_order_and_what_is_missing_comes_first(c, kill_switch):
    goals(c)
    first = items(c)[0]
    assert (first["kind"], first["title"], first["target"], first["unit"], first["gaps"]) == (
        "goal", "approved posts: One", 5, "posts", ["Nobody answers for it yet.", "It has no date yet."])
    goals(c, owner=f"{A}-judge", due_on=day(30))
    plan = {"goals": ["More people bake at home"], "audience": "People who bake for the first time", "pillars": [{"name": "Bread dough", "share": 100}],
            "channels": [{"platform": "youtube", "formats": ["youtube_short"], "posts_per_week": 3}], "languages": ["en"], "assumptions": ["The shop answers within a day."],
            "steps": [{"title": "Film the first loaf", "goal": "More people bake at home", "owner": f"{A}-writer", "due": day(1), "metric": "views", "target": 100}]}
    url = f"{V}/content-strategy"
    v = ok(c.put(f"{url}/draft", headers=H("writer"), json={"brand_id": ONE, "strategy": plan}))
    assert "step" not in {x["kind"] for x in items(c)}  # a draft is no plan
    ok(c.post(f"{url}/{v['strategy_id']}/submit", headers=H("writer"), json={"brand_id": ONE}))
    ok(c.post(f"{url}/{v['strategy_id']}/decision", headers=H("judge"), json={"brand_id": ONE, "approve": True}))
    got = items(c)
    assert [(x["kind"], x["owner_name"], x["state"], x["gaps"], x["conflicts"]) for x in got] == [
        ("step", "Writer", "this_week", [], []), ("launch", "Writer", "this_week", [], []), ("goal", "Judge", "later", [], [])]
    assert all(x["metric"] and x["target"] is not None and x["client_name"] and x["brand_name"] for x in got) and got[0]["approved_by"] == f"{A}-judge"
    whole = ok(c.get(ALL, headers=H("padmin")))
    assert [bool(x["gaps"]) for x in whole["items"]] == sorted((bool(x["gaps"]) for x in whole["items"]), reverse=True)
    assert whole["incomplete"] >= sum(bool(x["gaps"]) for x in whole["items"]) >= 3  # the launches of the other three brands
    with kill_switch("brand", ONE):  # the list shows a stop and passes none
        assert {x["state"] for x in items(c)} == {"stopped"} and all("the stop of the work" in x["conflicts"][0]["evidence"] for x in items(c))


def test_a_client_sees_its_own_brands_and_a_person_of_one_brand_only_that_one(c):
    assert {x["tenant_id"] for x in items(c, "writer", OWN, None)} == {A} and {x["tenant_id"] for x in items(c, f"{B}:admin", OWN, None)} == {B}
    assert {x["brand_id"] for x in items(c, "single", OWN, None)} == {f"{A}-two"}
    assert ok(c.get(OWN, headers=H("padmin"), params={"tenant_id": A}))["items"]
    for who, url, params in (("writer", ALL, {}), ("admin", ALL, {}), ("admin", OWN, {"tenant_id": B}), ("reader", OWN, {})):
        assert c.get(url, headers=H(who), params=params).status_code == 403, (who, url)
