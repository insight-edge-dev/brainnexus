"""Mission 44: what the content pages show of a piece's storyboard and of its design check. Every storyboard here is
synthetic (invented for the test, never made by the engine)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.storyboard_view import findings, storyboard_view
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

SB = {"schema": "bn.storyboard.v1",
      "direction": {"objective": "SYNTHETIC: explain position size", "hook": "How much is one trade?", "palette": ["#fff"],
                    "presenter": {"seconds": 14, "plan": "opens and closes"}, "disclosures": ["Education only."],
                    "prohibited": ["warehouses", "vans"]},
      "scenes": [
          {"scene_id": "s1", "start_s": 0, "end_s": 4.25, "narration": "SYNTHETIC line one.", "carried_by": "presenter",
           "presenter": {"visible": True, "framing": "close", "position": "left", "seconds": 4.25},
           "shots": [{"key": "k1", "kind": "presenter", "start_s": 0, "end_s": 4.25, "words": "One trade", "motion": "slow push"}],
           "transition": "cut", "asset_prompt": "SECRET PROMPT", "negative": ["SECRET NEGATIVE"],
           "relevance": {"score": 0.9, "ok": True, "reasons": ["a trading desk"]}},
          {"scene_id": "s2", "start_s": 4.25, "end_s": 9, "narration": "SYNTHETIC line two.", "carried_by": "place",
           "relevance": {"score": 0.1, "ok": False, "reasons": ["a warehouse has nothing to do with trading"], "note": "the picture is not shown"}}]}


def test_the_readable_storyboard_has_no_prompt_and_never_guesses():
    v = storyboard_view(SB)
    assert "SECRET" not in json.dumps(v)
    assert v["direction"]["presenter"] == "seconds: 14, plan: opens and closes" and v["direction"]["setting"] is None
    assert v["direction"]["prohibited"] == ["warehouses", "vans"]
    one, two = v["scenes"]
    assert one["presenter"] == {"visible": True, "seconds": 4.25, "framing": "close", "position": "left"}
    assert two["presenter"] is None and two["shots"] == [] and two["transition"] is None
    assert two["relevance"] == {"ok": False, "score": 0.1, "reasons": ["a warehouse has nothing to do with trading"], "note": "the picture is not shown"}


@pytest.mark.parametrize("raw", [None, "x", [], {}, {"schema": "other", "scenes": [{}]}, {**SB, "scenes": []}, {**SB, "scenes": "x"}])
def test_anything_else_is_no_storyboard(raw):
    assert storyboard_view(raw) is None


def test_a_broken_scene_is_shown_with_what_it_has():
    v = storyboard_view({**SB, "direction": None, "scenes": ["x", {"start_s": "soon", "shots": "none", "presenter": 3, "relevance": {"score": 1}}]})
    assert [(s["scene_id"], s["start_s"], s["shots"], s["presenter"], s["relevance"]) for s in v["scenes"]] == [("scene-1", None, [], None, None)]


def test_a_finding_is_a_sentence_without_its_code():
    ev = {"design": {"holds": ["V-RELEVANT:u3: the picture shows a warehouse, not a trading desk"], "notes": ["advice: look again"]}}
    assert findings(ev) == [
        {"level": "stops", "code": "V-RELEVANT:u3", "text": "the picture shows a warehouse, not a trading desk"},
        {"level": "note", "code": None, "text": "advice: look again"}]
    assert findings(None) == findings({"design": {"holds": None}}) == []


# ---- the route: only the piece's own storyboard, only for its own client ----------------------------------------------
BRAND, PROP = "brand-m44sb", "prop-m44sb"


@pytest.fixture(scope="module")
def env(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_DESIGN", "layout")  # the plain cards: this test needs a run, not a render
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("sb-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("sb-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("sb-cfg") / "absent.json"))
    pr = inprocess.principals(T1, BRAND, PROP, "t44sb")
    other = {"other-client-token-m44sb-0123456789": {"actor_id": "m44sb-other", "roles": ["publisher", "brand_editor"], "tenant_id": T2,
                                                       "brand_id": None, "property_id": None, "human": True}}
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=BRAND, property_id=PROP)
    with inprocess.build_client(settings, db, {**pr.table, **other}) as c:
        yield c, pr.author.token, next(iter(other))
    mp.undo()


def test_the_route_answers_from_the_report_the_run_names(env, db, admin_engine):
    c, tok, other = env

    def H(t, **x):
        return {"Authorization": f"Bearer {t}", **x}

    r = c.post("/sandbox/v1/production/runs", headers=H(tok, **{"Idempotency-Key": "m44sb-1"}), json={
        "brand_id": BRAND, "property_id": PROP, "pipeline": "whatsapp", "design": {"background": "studio"},
        "planned_date": (date.today() + timedelta(days=330)).isoformat()})
    assert r.status_code in (200, 202), r.text
    rid = r.json()["run_id"]
    url = f"/sandbox/v1/content/items/pr-{rid}/storyboard"
    assert c.get(url, headers=H(tok)).json() == {"content_id": f"pr-{rid}", "version": 1, "storyboard": None}
    with db.scoped(T1, BRAND) as conn:  # the wish travels with the run, where the engine reads it
        assert conn.execute(text("SELECT objective->'design'->>'background' FROM brain_executions WHERE execution_id=:e"),
                            {"e": rid}).scalar() == "studio"
        conn.execute(text("UPDATE brain_executions SET result=jsonb_set(result, '{stages,13,evidence,design}', CAST(:d AS jsonb))"
                          " WHERE execution_id=:e"), {"e": rid, "d": json.dumps({
                              "report_id": "qc-0123456789abcdef", "holds": ["V-RELEVANT:u2: SYNTHETIC finding text"], "notes": []})})
    with admin_engine.begin() as conn:  # a report needs a brief: neither is what this test is about
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text(
            "INSERT INTO creative_qc_reports (report_id, tenant_id, brand_id, brief_id, verdict, score, attempts, report, report_sha256,"
            " synthetic, created_by) VALUES ('qc-0123456789abcdef', :t, :b, 'cb-m44sb-synthetic', 'HELD', 0, 0, CAST(:r AS jsonb), :s, true, 'test')"),
            {"t": T1, "b": BRAND, "s": "0" * 64, "r": json.dumps({"production": {"storyboard": SB}})})
    got = c.get(url, headers=H(tok))
    assert got.status_code == 200 and [s["scene_id"] for s in got.json()["storyboard"]["scenes"]] == ["s1", "s2"], got.text
    assert "SECRET" not in got.text
    q = c.get(f"/sandbox/v1/content/items/pr-{rid}", headers=H(tok)).json()["quality"]
    assert {"level": "stops", "code": "V-RELEVANT:u2", "text": "SYNTHETIC finding text"} in q["findings"]
    assert c.get(url, headers=H(other)).status_code == 404
    assert c.get(url + "?version=2", headers=H(tok)).status_code == 404
