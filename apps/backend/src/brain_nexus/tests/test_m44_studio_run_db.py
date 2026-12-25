"""Avatar & Voice Studio in a complete simulated run (operator-approved 2026-12-25): with the mock providers an automation
made of the studio's own steps runs to its approval without a plan, a right, an approval or a subscription, and every step
shows what really happened. (DB-backed; ``./dev.sh test backend``.)"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, ok
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.workflows.automation import definition as D

W = M.world("m44sr", 2)
A, B = W.clients
BR = f"{A}-one"
FACTS = (("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Bread dough hydration", "Hydration is the weight of water divided by the weight of flour in bread dough."))


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    d = tmp_path_factory.mktemp("m44sr")
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(d / k))
    for k in ("BN_PROVIDER_CONFIG", "BN_PROVIDER_PIPELINES", "BN_HEYGEN_CATALOG", "BN_PROVIDER_ACCOUNTS"):
        mp.setenv(k, str(d / f"{k}.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        M.set_up(client, W, A, S.seed(client, W), S.BAKING, S.SOURDOUGH, FACTS)
        yield client
    mp.undo()
    drop_m44_rows(admin_engine)


def test_a_simulated_run_of_the_studio_needs_nothing_and_shows_every_step(c, db):
    ed = W.h(f"{BR}:editor")
    aid = M.automation(c, W, A, "youtube_short_studio", name="Studio Short")
    run = ok(c.post(f"{AU}/{aid}/runs", headers=W.h(f"{BR}:editor", idem=True), json={}), 202)
    assert run["status"] == "awaiting_approval", str(run)[:6000]
    g = ok(c.get(f"/sandbox/v1/executions/automation/{run['run_id']}/graph", headers=ed))
    kind = {n["id"]: n for n in g["nodes"]}
    steps = {t: kind[t] for t in D.STUDIO}
    assert not [t for t, n in steps.items() if n["state"] in ("failed", "held", "blocked", "waiting", "queued")], \
        {t: (n["state"], n.get("reason")) for t, n in steps.items()}
    for t in ("select_avatar", "select_voice", "generate_narration", "compose_video", "quality_review", "store_media",
              "preview_output"):
        assert steps[t]["state"] == "completed", (t, steps[t])
    assert "error" not in str(steps["select_avatar"].get("reason") or "").lower()
    # the choice is stored with the run: the simulated ones, and called that
    prod = run["production_run_id"] if run.get("production_run_id") else run["detail"]["production"]["run_id"]
    s = ok(c.get("/sandbox/v1/studio/selections", headers=ed, params={"execution_id": prod}))
    assert s["total"] == 1
    s = s["items"][0]
    assert (s["simulated"], s["status"], s["avatar_provider"], s["voice_provider"]) == (True, "CHOSEN", "mock", "mock")
    assert s["automation_id"] == aid and s["result"]["needed_for_real"] == [] and s["result"]["avatar"]["reasons"]
    assert ok(c.get("/sandbox/v1/studio/selections", headers=W.h(f"{B}-one:editor")))["total"] == 0
    with db.scoped(A, BR) as conn:
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND provider_id <> 'mock' AND"
                                 " state <> 'BLOCKED'"), {"t": A}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM studio_rights")).scalar() == 0


def test_the_studio_steps_say_what_a_schedule_cannot_do(c):
    cat = {n["type"]: n for n in ok(c.get(f"{AU}/catalog", headers=W.h(f"{BR}:editor")))["nodes"]}
    assert set(D.STUDIO) <= set(cat)
    assert "cannot place a paid order" in str(cat["generate_presenter_video"])
