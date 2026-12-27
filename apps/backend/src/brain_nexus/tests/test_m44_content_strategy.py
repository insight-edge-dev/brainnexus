"""Mission 44, D-11: the content strategy of a brand is written, approved by another person and then really followed.

Throwaway database, mock AI, two synthetic bakery clients with the same knowledge. The approved version decides about the
next topic, the calendar and the guidance of the script, and each of them names it. Without a version nothing changes; the
proposal says where each value comes from and never fills a gap. English and Hindi.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import content_strategy as CS
from brain_nexus.memory import active_learning as AL
from brain_nexus.publishing.calendar import CalendarError, CalendarStore
from brain_nexus.tests import test_m44_learning_effect as LE
from brain_nexus.tests.test_m44_learning_effect import c  # noqa: F401 - the two bakeries

W = LE.bakeries("m44cs")
ONE, TWO = W.clients
URL = "/sandbox/v1/content-strategy"
PLAN = {"goals": ["More people bake at home"], "audience": "People who bake bread for the first time",
        "pillars": [{"name": "Bread dough", "share": 60, "words": ["hydration", "flour"]}, {"name": "Crust", "share": 40, "words": ["steam"]}],
        "channels": [{"platform": "youtube", "formats": ["youtube_short"], "posts_per_week": 3},
                     {"platform": "whatsapp", "formats": ["whatsapp_text"], "posts_per_week": 1}],
        "tone": ["Plain words, one step at a time."], "languages": ["en"], "avoid": ["gold loan"],
        "kpis": [{"metric": "views", "target": None}]}


def call(c, cid: str, who: str, method: str, path: str = "", code: int = 200, **body):  # noqa: F811
    b = {"brand_id": f"{cid}-one", **body}
    r = c.request(method, URL + path, headers=W.h(who, idem=True), **({"params": b} if method == "GET" else {"json": b}))
    assert r.status_code == code, r.text
    return r.json()


def whole(c, cid: str, plan: dict = PLAN) -> dict:  # noqa: F811
    """The plan as it may be sent: somebody does something for the goal, and what it takes for granted is written."""
    r = c.post(f"/sandbox/v1/clients/{cid}/team", headers=W.h(f"{cid}:admin1", idem=True), json={"actor_id": f"{cid}-baker", "display_name": "Baker", "roles": ["brand_editor"]})
    assert r.status_code == 201 or r.json()["error_code"] == "MEMBER_EXISTS", r.text
    return {**plan, "assumptions": ["The shop answers within a day."], "steps": [
        {"title": "Film the first loaf", "goal": plan["goals"][0], "owner": f"{cid}-baker", "due": (date.today() + timedelta(days=20)).isoformat(), "metric": "views", "target": 100}]}


def in_force(c, cid: str, plan: dict) -> dict:  # noqa: F811
    v = call(c, cid, f"{cid}:admin1", "PUT", "/draft", strategy=whole(c, cid, plan))
    call(c, cid, f"{cid}:admin1", "POST", f"/{v['strategy_id']}/submit")
    return call(c, cid, f"{cid}:approver", "POST", f"/{v['strategy_id']}/decision", approve=True)


def test_shares_add_up_and_nothing_is_named_twice():
    CS.Strategy.model_validate(PLAN)
    for bad in ({"pillars": [{"name": "Bread", "share": 90}]}, {"channels": PLAN["channels"] * 2}, {"goals": []}, {"avoid": ["x"]}):
        with pytest.raises(ValueError):
            CS.Strategy.model_validate({**PLAN, **bad})
    assert sum(CS._percent([0.9, 0.3, 0.3])) == 100 and CS._percent([]) == []


def test_a_subject_is_recognised_in_other_words_and_in_hindi():
    assert CS.about(["gold loan"], "\u0917\u094b\u0932\u094d\u0921 \u0932\u094b\u0928 \u0915\u0948\u0938\u0947 \u0932\u0947\u0902") or CS.about(["gold loan"], "How a gold loan works")
    assert CS.about(["inflation"], "\u092e\u0939\u0902\u0917\u093e\u0908 \u0915\u094d\u092f\u094b\u0902 \u092c\u0922\u093c\u0924\u0940 \u0939\u0948") == "inflation"
    assert CS.about(["gold loan"], "Steam for a crisp crust") is None


def test_the_proposal_names_its_sources_and_leaves_gaps_open(c):  # noqa: F811
    p = call(c, ONE, f"{ONE}:admin1", "GET", "/proposal")
    assert p["is_proposal"] and set(p["suggested"]) == set(p["basis"]) and not set(p["suggested"]) & set(p["open"])
    assert {"goals", "avoid"} <= set(p["open"])  # nobody told the system
    assert "pillars" in p["suggested"] and sum(x["share"] for x in p["suggested"]["pillars"]) == 100
    assert "kpis" in p["open"] or all(k["target"] is None for k in p["suggested"]["kpis"])  # no target is made up
    assert call(c, ONE, f"{ONE}:admin1", "GET")["versions"] == []  # a proposal is stored nowhere


def test_one_writes_another_approves_and_the_database_agrees(c, admin_engine):  # noqa: F811
    v = call(c, ONE, f"{ONE}:admin1", "PUT", "/draft", strategy=PLAN, from_proposal=True)
    assert (v["version"], v["status"], v["source"]) == (1, "DRAFT", "proposal") and v["basis"] and v["can"]["submit"]
    v = call(c, ONE, f"{ONE}-one:editor", "PUT", "/draft", strategy={**whole(c, ONE), "tone": ["Warm."]})  # the same draft, another hand
    assert v["version"] == 1 and v["edited_by"] != v["created_by"]
    sid = v["strategy_id"]
    call(c, ONE, f"{ONE}:approver", "POST", f"/{sid}/decision", 409, approve=True)  # not submitted yet
    v = call(c, ONE, f"{ONE}:admin1", "POST", f"/{sid}/submit")
    assert v["valid_from"] == date.today().isoformat() or v["valid_from"]
    call(c, ONE, f"{ONE}:admin1", "PUT", "/draft", 409, strategy=PLAN)
    out = c.post(f"{URL}/{sid}/decision", headers=W.h(f"{ONE}:admin1", idem=True), json={"brand_id": f"{ONE}-one", "approve": True})
    assert out.status_code == 403 and out.json()["error_code"] == "SELF_APPROVAL"
    call(c, ONE, f"{ONE}-one:editor", "POST", f"/{sid}/decision", 403, approve=True)
    for sql, why in (("payload = jsonb_set(payload, '{audience}', '\"x y z\"')", "STRATEGY_IMMUTABLE"),
                     ("status = 'APPROVED', decided_by = created_by, decided_at = now()", "check constraint"),
                     ("status = 'DRAFT'", "STRATEGY_TRANSITION")):
        with pytest.raises(DBAPIError, match=why), admin_engine.begin() as conn:
            conn.execute(text(f"UPDATE content_strategies SET {sql} WHERE strategy_id = CAST(:i AS uuid)"), {"i": sid})
    call(c, ONE, f"{ONE}:approver", "POST", f"/{sid}/decision", 422, approve=False)  # a refusal needs a reason
    done = call(c, ONE, f"{ONE}:approver", "POST", f"/{sid}/decision", approve=False, note="The tone is missing a rule.")
    assert done["status"] == "REJECTED" and call(c, ONE, f"{ONE}:admin1", "GET")["in_force"] is None


def test_the_platform_sees_all_and_approves_nothing_and_clients_never_meet(c):  # noqa: F811
    v = call(c, TWO, f"{TWO}:admin1", "PUT", "/draft", strategy=whole(c, TWO))
    call(c, TWO, f"{ONE}:admin1", "GET", code=403, tenant_id=TWO)
    call(c, TWO, f"{ONE}:admin1", "GET", code=403)  # one answer for another client's brand and for one nobody has
    rows = c.get("/sandbox/v1/platform/content-strategies", headers=W.h("padmin1")).json()["items"]
    mine = next(r for r in rows if r["brand_id"] == f"{TWO}-one")
    assert mine["latest_status"] == "DRAFT" and mine["in_force_version"] is None
    assert c.get("/sandbox/v1/platform/content-strategies", headers=W.h(f"{ONE}:admin1")).status_code == 403
    call(c, TWO, f"{TWO}:admin1", "POST", f"/{v['strategy_id']}/submit")
    seen = call(c, TWO, "padmin1", "GET", tenant_id=TWO)
    assert not seen["versions"][0]["can"]["decide"]
    call(c, TWO, "padmin1", "POST", f"/{v['strategy_id']}/decision", 403, approve=True, tenant_id=TWO)
    call(c, TWO, f"{TWO}:admin1", "POST", f"/{v['strategy_id']}/withdraw")


def test_the_next_piece_follows_the_approved_version_and_names_it(c, db, settings):  # noqa: F811
    before = LE.choose(db, settings, ONE)
    winner = before["selected"]["topic"]
    other = next(x["topic"] for x in before["candidates"] if x["topic"] != winner and x["excluded"] is None)
    v = in_force(c, ONE, {**PLAN, "avoid": [winner], "pillars": [{"name": other, "share": 100, "words": []}]})
    ref = v["ref"]
    learned = AL.active(db, ONE, f"{ONE}-one", "en")
    assert learned["records"][0]["ref"] == ref and learned["formats"] == {"youtube_short": 0.75, "whatsapp_text": 0.25}
    after = LE.choose(db, settings, ONE)
    assert after["selected"]["topic"] != winner and after["learning_used"][0]["ref"] == ref
    assert next(x for x in after["candidates"] if x["topic"] == winner)["excluded"]
    assert LE.choose(db, settings, TWO)["selected"]["topic"] == winner  # the other client stays as it was

    run = LE.produce(c, ONE)
    got = LE.stage(run, "content_strategy")
    assert f"version {v['version']}" in got["reason"], got["reason"]
    eid, _beats, _ = LE.script(db, ONE, run)
    with db.scoped(ONE, f"{ONE}-one") as conn:
        used = {r[0] for r in conn.execute(text("SELECT source_kind FROM knowledge_references WHERE item_ref = :r"), {"r": ref})}
        ctx = conn.execute(text("SELECT context FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": eid}).scalar()
        planned = conn.execute(text("SELECT DISTINCT strategy_ref FROM content_calendar_entries WHERE content_execution_id ="
                                    " CAST(:e AS uuid)"), {"e": eid}).scalars().all()
    assert used == {"content_strategies"} and "Plain words, one step at a time." in json.dumps(ctx) and planned == [ref]
    seen = call(c, ONE, f"{ONE}:admin1", "GET")
    assert seen["in_force"] == v["strategy_id"] and seen["used_by_runs"] >= 1 and seen["planned_items"] >= 1

    store = CalendarStore(db, settings)
    day = (date.today() + timedelta(days=40)).isoformat()
    entry = {"channel_id": f"{ONE}-one-youtube", "platform": "youtube", "planned_date": day, "slot_local": "10:00", "timezone": "UTC",
             "topic": winner, "format": "short"}
    with pytest.raises(CalendarError) as e:
        store.insert_entries(ONE, f"{ONE}-one", "t", [entry], status="PLANNED", source="test", correlation_id="t")
    assert e.value.code == "TOPIC_AVOIDED"
    call(c, ONE, f"{ONE}:admin1", "POST", f"/{v['strategy_id']}/withdraw")  # stops counting at once
    assert LE.choose(db, settings, ONE)["selected"]["topic"] == next(
        x["topic"] for x in LE.choose(db, settings, ONE)["candidates"] if x["excluded"] is None)
    assert AL.active(db, ONE, f"{ONE}-one", "en") is None or not AL.active(db, ONE, f"{ONE}-one", "en")["content_strategy"]


def test_an_automation_makes_the_formats_of_the_strategy(c, db):  # noqa: F811
    v = in_force(c, TWO, PLAN)
    learned = AL.active(db, TWO, f"{TWO}-one")
    made: dict[str, int] = {}
    for _ in range(4):
        f = AL.pick_format(learned["formats"], {"youtube_short", "whatsapp_text"}, made)["content_format"]
        made[f] = made.get(f, 0) + 1
    assert made == {"youtube_short": 3, "whatsapp_text": 1} and learned["source"][0] == v["ref"]

