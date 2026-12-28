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
FACTS = (
    ("Warming up at home", "A short warm-up of easy movement such as marching on the spot raises body temperature and prepares"
                           " the joints before a home workout session."),
    ("The bodyweight squat", "A bodyweight squat keeps the feet about hip-width apart, the chest up and the knees tracking over"
                             " the toes while the hips move back and down."),
    ("Progressing safely", "Progress in home workouts by adding a few repetitions or a slower tempo each week rather than"
                           " jumping straight to much harder variations."),
    ("Rest between sessions", "Rest days let muscles recover; many beginner home workout plans alternate training days with"
                              " lighter activity days."))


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
        M.set_up(client, W, A, S.seed(client, W), S.FITNESS, S.HOME_WORKOUTS, FACTS)
        yield client
    mp.undo()
    drop_m44_rows(admin_engine)


def test_a_simulated_run_of_the_studio_needs_nothing_and_shows_every_step(c, db):
    ed = W.h(f"{BR}:editor")
    aid = M.automation(c, W, A, "youtube_short_studio", name="Studio Short", topic_rotation=[
        "Warming up before a home workout"])
    run = ok(c.post(f"{AU}/{aid}/runs", headers=W.h(f"{BR}:editor", idem=True), json={}), 202)
    g = ok(c.get(f"/sandbox/v1/executions/automation/{run['run_id']}/graph", headers=ed))
    assert run["status"] == "awaiting_approval", str([(n["id"], n["state"], n.get("reason")) for n in g[
        "nodes"] if n["state"] != "completed"])
    steps = {t: n for n in g["nodes"] for t in D.STUDIO if n["id"].startswith(t)}
    assert set(steps) == set(D.STUDIO)
    assert not [t for t, n in steps.items() if n["state"] in ("failed", "held", "blocked", "waiting", "queued")], \
        {t: (n["state"], n.get("reason")) for t, n in steps.items()}
    for t in ("select_avatar", "select_voice", "generate_narration", "compose_video", "quality_review", "store_media",
              "preview_output"):
        assert steps[t]["state"] == "completed", (t, steps[t])
    assert "error" not in str(steps["select_avatar"].get("reason") or "").lower()
    # the choice is stored with the run: the simulated ones, and called that
    prod = run["detail"]["result"]["run_id"]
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


def test_a_run_knows_that_the_consent_to_its_voice_was_withdrawn(c, db, admin_engine, tmp_path, monkeypatch):
    """QA501-Q07-03: the owner's registry still names the voice; the withdrawal of the brand counts, also inside the start of a run."""
    import json
    from datetime import date, timedelta

    from brain_nexus.memory import revocation as rv

    file = tmp_path / "voices.json"
    file.write_text(json.dumps({"voices": [{"voice_id": "voiceEn01", "consent_ref": "a test", "subject": "self", "recorded_by": "Test Person", "brands": [BR],
                                            "languages": ["en"], "expires_on": (date.today() + timedelta(days=30)).isoformat()}]}), encoding="utf-8")
    monkeypatch.setenv("BN_ELEVENLABS_VOICES", str(file))
    aid = M.automation(c, W, A, "youtube_short", name="Short with a named voice", narration={"provider": "elevenlabs", "voices": {"en": "voiceEn01"}},
                       topic_rotation=["Warming up before a home workout"])

    def narration() -> dict:
        run = ok(c.post(f"{AU}/{aid}/runs", headers=W.h(f"{BR}:editor", idem=True), json={}), 202)
        with db.scoped(A, BR) as conn:
            return conn.execute(text("SELECT detail->'plan'->'narration' FROM automation_runs WHERE run_id = CAST(:r AS uuid)"), {"r": run["run_id"]}).scalar_one()

    assert narration()["consent"] == "IN_FORCE"
    with db.scoped(A, BR) as conn:
        rv.record(conn, tenant_id=A, brand_id=BR, kind="presenter_consent", subject_id="voiceEn01", content_sha256=None,
                  source_event="presenter.consent_revoked", reason="withdrawn", actor_id="m44sr-editor")
    try:
        after = narration()
        assert after["consent"] == "VOICE_CONSENT_MISSING" and "withdrawn" in after["consent_note"]
    finally:
        with admin_engine.begin() as x:  # the row of this test only
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM revocation_tombstones WHERE brand_id = :b AND subject_id = 'voiceEn01'"), {"b": BR})
