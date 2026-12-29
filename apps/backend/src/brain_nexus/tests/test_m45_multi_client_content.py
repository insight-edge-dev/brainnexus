"""Mission 45: four clients of four industries get their own text at the same time (practice data, no model, throwaway database).

Each brand has its own approved knowledge, tone and audience. The pieces are produced together; each carries what its own
client stored and nothing of the others, and each waits for a person of its own client.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import ok

W = M.world("m45cc", 4)
FX, BK, HW, HB = W.clients
FACTS = {
    FX: (S.FOREX, S.FOREX_BEGINNERS, "Forex risk per trade", "Forex", {"tone": "formal", "audience": "Beginners"},
         (("Risk per trade", "Decide how much of the account a single forex trade may lose before the trade is opened."),
          ("Stop-loss order", "A stop-loss order in forex closes a position at a level that was set before."),
          ("Forex journal", "A forex trading journal records the reason for every trade."))),
    BK: (S.BAKING, S.SOURDOUGH, "Sourdough starter care", "sourdough", {"tone": "friendly", "audience": "Families"},
         (("Feed the starter", "Feed a sourdough starter with equal weights of flour and water."),
          ("Steam for the crust", "Steam early in baking keeps the sourdough crust soft so the loaf can rise."),
          ("Cooling sourdough", "Cool sourdough bread for an hour before slicing."))),
    HW: (S.FITNESS, S.HOME_WORKOUTS, "Home workout warm-up", "workout", {"tone": "energetic", "audience": "Students"},
         (("Warm-up", "A short warm-up raises body temperature before a home workout."),
          ("Bodyweight squat", "A bodyweight squat in a home workout keeps the chest up."),
          ("Rest days", "Rest days let muscles recover between home workout sessions."))),
    HB: (S.BAKING, S.BAKING, "Baking tin sizes", "tin", {"tone": "calm", "audience": "Retirees"},
         (("Tin sizes", "A larger baking tin gives a flatter cake that is baked sooner."),
          ("Greasing a tin", "Grease the baking tin before the batter is mixed."),
          ("Oven middle", "Put the baking tin in the middle of the oven."))),
}
FOR = {FX: "beginners", BK: "families", HW: "students", HB: "older readers"}  # a brand's "Retirees" is written as "older readers"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp, root = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m45cc")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media", "BN_PROVIDER_CONFIG": root / "absent.json",
                 "BN_AUTOMATION_TEMPORAL_SYNC": "0"}.items():
        mp.setenv(k, str(v))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        nodes = S.seed(client, W)
        eng = create_engine(settings.admin_dsn(settings.db.name))
        for cid, (root_node, niche, _t, _w, about, facts) in FACTS.items():
            M.set_up(client, W, cid, nodes, root_node, niche, facts)
            with eng.begin() as conn:
                conn.execute(text("UPDATE brands SET settings = CAST(:s AS jsonb) WHERE brand_id = :b"), {"s": json.dumps(about), "b": f"{cid}-one"})
        eng.dispose()
        yield client
    mp.undo()


def test_four_clients_get_their_own_text_at_the_same_time(c, db):
    def make(cid: str) -> dict:
        return ok(c.post("/sandbox/v1/production/runs", headers=W.h(f"{cid}-one:editor", idem=True), json={
            "brand_id": f"{cid}-one", "pipeline": "whatsapp", "topic": FACTS[cid][2]}), 202)

    before = db.engine.pool.nested
    with ThreadPoolExecutor(max_workers=4) as pool:
        made = dict(zip(W.clients, pool.map(make, W.clients), strict=True))
    assert db.engine.pool.nested == before  # no step of a piece holds one connection while it takes another
    said = {}
    for cid, run in made.items():
        assert run["run_status"] == "AWAITING_APPROVAL" and run["published"] is False, run["errors"]
        eid = next(s for s in run["stages"] if s["key"] == "agent_delegation")["evidence"]["execution_id"]
        with db.scoped(cid, f"{cid}-one") as conn:
            result = conn.execute(text("SELECT result FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": eid}).scalar_one()
        said[cid] = json.dumps(result, ensure_ascii=False)
    for cid in W.clients:
        own, facts = said[cid], FACTS[cid][5]
        assert any(content.rstrip(".") in own for _, content in facts), cid  # what this client stored
        assert FOR[cid] in own.lower()
        for other in W.clients:
            if other != cid:
                assert not any(content.rstrip(".") in own for _, content in FACTS[other][5]) and f"{other}-one" not in own, (cid, other)
    # a person of one client can neither see nor decide the piece of another
    waits = made[FX]["approval"]
    assert waits["approval_id"] not in c.get("/sandbox/v1/approvals", headers=W.h(f"{BK}-one:approver")).text
    r = c.post(f"/sandbox/v1/approvals/{waits['approval_id']}/decision", headers=W.h(f"{BK}-one:approver", idem=True),
               json={"decision": "approve", "asset_hash": waits["asset_hash"], "note": "not mine"})
    assert r.status_code in (403, 404)
