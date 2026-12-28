"""Mission 44 (OP-08, OP-09, OP-15): what one brand learned changes its next piece, and nobody else's.

Throwaway database, mock AI, two synthetic bakery clients with the same knowledge. An approved, activated strategy
changes the topic, the opening and the writing guidance of the next run of its brand; the run records what it used and
"why this piece" shows the effect. The other brand of the client and the other client stay as they were. Real approved
numbers count, synthetic numbers are ignored and counted. English and Hindi.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import topic_choice as TC
from brain_nexus.agents.central_brain.skills_video import opening
from brain_nexus.memory import active_learning as AL
from brain_nexus.memory import enrichment
from brain_nexus.memory.learning_center import validate_payload
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.workflows.automation import definition as D

WORLDS: dict[str, S.World] = {}  # client -> its world: other files of the same run bring their own bakeries


def bakeries(prefix: str) -> S.World:
    w = A.world(prefix, 2)
    WORLDS.update(dict.fromkeys(w.clients, w))
    return w


W = bakeries("m44le")
ONE, TWO = W.clients
THEME, HI_THEME = "sourdough bread baking", "आटे की रोटी"
FACTS = [
    ("Feed the sourdough starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
    ("Bread dough hydration", "Hydration of sourdough bread dough is the weight of water divided by the weight of flour."),
    ("Steam for a crisp crust", "Steam in the oven during the first minutes of baking keeps the sourdough bread soft.")]
HINDI = [
    ("आटे को आराम दें", "रोटी का आटा गूंधने के बाद बीस मिनट ढककर रखें, इससे रोटी नरम बनती है।"),
    ("रोटी का तवा गरम रखें", "रोटी सेंकने से पहले तवा मध्यम आंच पर गरम करें, इससे रोटी फूलती है।"),
    ("आटे में पानी का माप", "रोटी के आटे में पानी थोड़ा थोड़ा मिलाएं, इससे आटा चिपकता नहीं है।")]


@pytest.fixture(scope="module")
def c(request, db, settings, admin_engine, tmp_path_factory):
    W = request.module.W
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m44le-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m44le-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m44le-cfg") / "absent.json"))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        nodes = S.seed(client, W)
        for cid in W.clients:
            A.set_up(client, W, cid, nodes, S.SOURDOUGH, S.SOURDOUGH, FACTS + HINDI)
            with admin_engine.begin() as conn:
                conn.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :s, 'STANDARD')"),
                             {"p": f"{cid}-prop", "t": cid, "b": f"{cid}-one", "s": f"{cid}-prop"})
        yield client
    mp.undo()


def produce(c, cid: str, **body) -> dict:
    return A.ok(c.post("/sandbox/v1/production/runs", headers=WORLDS[cid].h(f"{cid}-one:editor", idem=True), json={
        "brand_id": f"{cid}-one", "property_id": f"{cid}-prop", "pipeline": "shorts", "topic": THEME,
        "topic_source": "knowledge", **body}), 202)


def learn(c, cid: str, payload: dict, target: str) -> str:
    scope = {"scope_level": "brand", "tenant_id": cid, "brand_id": f"{cid}-one"}
    pid = A.ok(c.post("/sandbox/v1/learning/proposals", headers=WORLDS[cid].h(f"{cid}:admin1"), json={
        **scope, "kind": "strategy", "target_key": target, "payload": payload,
        "rationale": f"what worked {uuid.uuid4().hex[:6]}"}), 201)["proposal_id"]
    for a in ("evaluate", "approve", "activate"):
        A.ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/{a}", headers=WORLDS[cid].h(f"{cid}:approver"), json=scope))
    return pid


def choose(db, settings, cid: str, theme: str = THEME) -> dict:
    return TC.choose(db, settings, WORLDS[cid].p(f"{cid}-one:editor"), cid, f"{cid}-one", theme, "shorts")


def stage(v: dict, key: str) -> dict:
    return next(s for s in v["stages"] if s["key"] == key)


def script(db, cid: str, v: dict) -> tuple[str, list[dict], dict]:
    eid = stage(v, "agent_delegation")["evidence"]["execution_id"]
    with db.scoped(cid, f"{cid}-one") as conn:
        steps = conn.execute(text("SELECT steps FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"), {"e": eid}).scalar()
    return eid, *next(((s["output"]["beats"], s["output"]) for s in steps if s["capability_id"] == "C021"))


# ---- pure ------------------------------------------------------------------------------------------------------------
def test_the_opening_follows_the_learned_style_and_invents_nothing():
    from brain_nexus.agents.central_brain.skill_base import KnowledgePoint

    pts = [KnowledgePoint(item_id="k1", text="Steam keeps the crust soft."), KnowledgePoint(item_id="k2", text="Rest the dough.")]
    assert opening("lesson", "Steam", "Quick lesson: Steam.", pts) == ("Quick lesson: Steam.", ("template:hook",), 0)
    assert opening("key_fact", "Steam", "x", pts) == ("Steam keeps the crust soft.", ("k1",), 1)
    assert opening("key_fact", "Steam", "x", pts[:1])[0] == "x"  # one point only: nothing would be left to say
    assert opening("question", "Steam", "x", pts)[0] == "What should you know about this: Steam?"


def test_formats_follow_their_learned_shares():
    mix, made = {"youtube_short": 0.75, "carousel": 0.25, "presenter_video": 0.9}, {}
    for _ in range(4):
        f = AL.pick_format(mix, {"youtube_short", "carousel"}, made)
        made[f["content_format"]] = made.get(f["content_format"], 0) + 1
    assert made == {"youtube_short": 3, "carousel": 1} and f["not_possible"] == ["presenter_video"]
    assert AL.pick_format({}, {"carousel"}, {}) is None


def test_a_strategy_says_only_what_the_pipeline_can_follow():
    from brain_nexus.core.clients import ClientError

    base = {"topic_mix": {"bread": 1.0}}
    assert set(validate_payload("strategy", base)) == {"topic_mix", "cadence_per_week", "notes"}  # older hashes hold
    ok = validate_payload("strategy", {**base, "hook_style": "key_fact", "brief_guidance": ["Name  one step."],
                                       "format_mix": {"carousel": 1.0}})
    assert ok["brief_guidance"] == ["Name one step."] and ok["hook_style"] == "key_fact"
    for bad in ({"hook_style": "clickbait"}, {"format_mix": {"hologram": 1.0}}, {"brief_guidance": ["x"]},
                {"topic_preferences": {"avoid": "steam"}}):
        with pytest.raises(ClientError):
            validate_payload("strategy", {**base, **bad})


def test_hindi_texts_have_topics():
    assert enrichment.topics_of("रोटी का आटा", "रोटी का आटा नरम रखें। रोटी का आटा ढकें। आटा और रोटी।", {})
    assert enrichment.slug("रोटी का आटा") == "रोटी_का_आटा" and enrichment.slug("Bread Dough") == "bread_dough"


# ---- the next piece ---------------------------------------------------------------------------------------------------
def test_an_approved_learning_changes_the_next_piece_of_its_brand_only(c, db, settings):
    base = {cid: choose(db, settings, cid) for cid in W.clients}
    winner = base[ONE]["selected"]["topic"]
    assert base[TWO]["selected"]["topic"] == winner  # the same knowledge: the same choice
    assert base[ONE]["learning_used"] == [] and base[ONE]["effect"]["changed"] is False

    pid = learn(c, ONE, {"topic_mix": {"bread": 1.0}, "topic_preferences": {"avoid": [winner]}, "hook_style": "key_fact",
                         "brief_guidance": ["Name the one step a beginner forgets."]}, "strategy:next-pieces")
    ref = f"learning:brand:{pid}:v1"
    v = produce(c, ONE)
    st = stage(v, "topic_selection")
    ch = st["evidence"]["topic_choice"]
    assert st["status"] == "PASS" and v["topic"] != winner, st
    assert ch["effect"]["changed"] and ch["effect"]["without_learning"] == winner, ch["effect"]
    assert [r["ref"] for r in ch["learning_used"]] == [ref] and f"without it: '{winner}'" in st["reason"]
    assert ch["learning_used"][0]["basis"] == "human_judgement"
    eid, beats, _ = script(db, ONE, v)
    assert beats[0]["kind"] == "hook" and beats[0]["support"] != ["template:hook"], beats[0]
    assert beats[0]["text"] not in [b["text"] for b in beats[1:]]
    with db.scoped(ONE, f"{ONE}-one") as conn:
        used = {(r[0], r[1], r[2]) for r in conn.execute(text(
            "SELECT step_id, usage, purpose FROM knowledge_references WHERE item_ref=:r AND execution_id IN"
            " (CAST(:a AS uuid), CAST(:b AS uuid))"), {"r": ref, "a": v["run_id"], "b": eid})}
    assert ("topic_selection", "provided", "active_learning") in used
    assert ("context", "context", "planning_context") in used
    assert len([u for u in used if u[1] == "provided"]) >= 2, used  # the choice and the steps that were given it

    why = A.ok(c.get(f"/sandbox/v1/category-knowledge/executions/{v['run_id']}/why", headers=W.h(f"{ONE}-one:editor"),
                     params={"brand_id": f"{ONE}-one"}))
    inf = why["influence"]
    assert inf["changed"] == ["topic", "hook", "brief"] and inf["learning"][0]["ref"] == ref, inf
    assert inf["effect"]["without_learning"] == winner and "Approved learning used: 1" in why["rationale"]

    # nothing changed for the other client, nor for the other brand of the same client
    after = choose(db, settings, TWO)
    assert after["selected"]["topic"] == winner and after["learning_used"] == []
    v2 = produce(c, TWO)
    assert v2["topic"] == winner
    _, beats2, _ = script(db, TWO, v2)
    assert beats2[0]["support"] == ["template:hook"]
    assert pid not in json.dumps(v2) and AL.active(db, ONE, f"{ONE}-two") is None and AL.active(db, TWO, f"{TWO}-one") is None
    assert AL.active(db, TWO, f"{ONE}-one") is None  # row-level security, not a filter of this code
    why2 = A.ok(c.get(f"/sandbox/v1/category-knowledge/executions/{v2['run_id']}/why", headers=W.h(f"{TWO}-one:editor"),
                      params={"brand_id": f"{TWO}-one"}))
    assert why2["influence"] is None

    scope = {"scope_level": "brand", "tenant_id": ONE, "brand_id": f"{ONE}-one"}
    A.ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/rollback", headers=W.h(f"{ONE}:approver"),
                json={**scope, "reason": "test: back"}))
    assert AL.active(db, ONE, f"{ONE}-one") is None


def test_the_tone_a_brand_states_itself_goes_before_what_was_learned(c, db):
    """Learning fills what the brand leaves open. What says something else is given to no step and is named with the reason."""
    from brain_nexus.agents.central_brain import brand_voice as bv

    brand, step, other = f"{ONE}-one", "Name the one step a beginner forgets.", "Write in a formal tone."
    said = lambda: bv.said(db, ONE, brand, platform="youtube")  # noqa: E731

    def tone(value: str | None) -> None:
        with db.scoped(ONE, brand) as conn:
            conn.execute(text("UPDATE brands SET settings = (coalesce(settings, '{}') - 'tone') || CAST(:s AS jsonb) WHERE brand_id = :b"),
                         {"s": json.dumps({"tone": value} if value else {}), "b": brand})

    pid = learn(c, ONE, {"topic_mix": {"bread": 1.0}, "brief_guidance": [f"{other} {step}"]}, "strategy:tone")
    try:
        assert said()["voice"]["manner"] == "formal" and said()["not_followed"] == []  # the brand states no tone: the learning counts
        tone("Warm and friendly")
        now = said()
        assert now["voice"]["manner"] == "friendly" and [w["text"] for w in now["wishes"]] == [step]
        assert now["not_followed"] == [{"source": "approved learning", "text": other, "why": bv.NOT_BRAND}]
        learned = AL.active(db, ONE, brand)
        assert [g["text"] for g in learned["guidance"]] == [step] and [g["text"] for g in learned["against_brand"]] == [other]
        eid, _, _ = script(db, ONE, produce(c, ONE))
        with db.scoped(ONE, brand) as conn:
            ctx, steps = conn.execute(text("SELECT context, steps FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": eid}).one()
        guidelines = next(i["value"] for i in ctx["items"] if i["key"] == "brand_guidelines")
        assert step in [g["content"] for g in guidelines] and other not in json.dumps([guidelines, steps])
        tone("Formal and precise")  # the same words again: nothing stands against the brand
        assert said()["not_followed"] == [] and [g["text"] for g in AL.active(db, ONE, brand)["guidance"]] == [f"{other} {step}"]
    finally:
        tone(None)
        A.ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/rollback", headers=W.h(f"{ONE}:approver"),
                    json={"scope_level": "brand", "tenant_id": ONE, "brand_id": brand, "reason": "test: back"}))


def test_the_same_in_hindi(c, db, settings):
    v0 = produce(c, TWO, topic=HI_THEME, language="hi")
    first = v0["topic"]
    assert first in [t for t, _ in HINDI], stage(v0, "topic_selection")  # an English title is never taken for Hindi
    others = [t for t, _ in HINDI if t != first]
    learn(c, ONE, {"topic_mix": {"bread": 1.0}, "topic_preferences": {"avoid": [first], "reinforce": [others[0]]},
                   "hook_style": "key_fact", "brief_guidance": ["पहले वाक्य में एक काम बताएं।"], "language": "hi"}, "strategy:hindi")
    # a finding from Hindi pieces teaches Hindi pieces: an English run of the same brand is not touched (RC4 T061)
    assert AL.active(db, ONE, f"{ONE}-one", "en") is None
    assert AL.active(db, ONE, f"{ONE}-one", "hi-IN")["records"][0]["language"] == "hi"
    assert choose(db, settings, ONE)["learning_used"] == [] and choose(db, settings, ONE, HI_THEME)["learning_used"]
    v = produce(c, ONE, topic=HI_THEME, language="hi")
    st = stage(v, "topic_selection")
    assert v["topic"] == others[0], st
    assert st["evidence"]["topic_choice"]["effect"]["without_learning"] in [t for t, _ in HINDI]
    assert stage(v, "script_generation")["status"] == "PASS", stage(v, "script_generation")
    _, beats, _ = script(db, ONE, v)
    assert beats[0]["support"] != ["template:hook"] and beats[0]["text"] in [t for _, t in HINDI]


# ---- measured results --------------------------------------------------------------------------------------------------
def _measure(c, db, cid: str, v: dict, views: float, *, synthetic: bool) -> None:
    """One piece through its approval, recorded observations and the independent GO of its metric report."""
    ed, ap, rid = W.h(f"{cid}-one:editor"), W.h(f"{cid}-one:approver"), v["run_id"]

    def decide(aid: str) -> None:
        item = next(i for i in A.ok(c.get("/sandbox/v1/approvals", headers=ap))["items"] if i["approval_id"] == aid)
        A.ok(c.post(f"/sandbox/v1/approvals/{aid}/decision", headers={**ap, "Idempotency-Key": str(uuid.uuid4())},
                    json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "independent check"}))

    assert v["waiting_for"], [(s["key"], s["reason"]) for s in v["stages"] if s["status"] != "PASS"]
    decide(v["waiting_for"]["approval_id"])
    t = date.today()
    iso = lambda d: f"{d.isoformat()}T00:00:00.000Z"  # noqa: E731
    A.ok(c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=ed, json={}))
    out = A.ok(c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=ed, json={"observations": [{
        "observation_id": f"o-{uuid.uuid4().hex[:8]}", "platform": "youtube", "metric": "views", "value": views,
        "unit": "count", "measure_class": "native", "window_start_at": iso(t - timedelta(days=8)),
        "window_end_at": iso(t - timedelta(days=1)), "observed_at": iso(t),
        "source": "synthetic" if synthetic else "manual_evidence", "evidence_ref": f"test:{rid}",
        "synthetic": synthetic}]}))
    aid = (out.get("waiting_for") or {}).get("approval_id")
    assert aid, out["stages"][17]["reason"]
    before = AL.measured(db, cid, f"{cid}-one")
    decide(aid)
    if not synthetic:  # an undecided report teaches nothing
        assert len(AL.measured(db, cid, f"{cid}-one")["pieces"]) == len(before["pieces"]) + 1, out["stages"][17]


def test_only_real_approved_numbers_are_scored(c, db, settings):
    node = A.ok(c.get(f"{A.C}/{TWO}/client-intelligence", headers=W.h(f"{TWO}:admin1")))["items"][0]["node_id"]
    for title, content in (("Oven steam timing", "Oven steam helps bread rolls for the first ten minutes."),
                           ("Pizza dough hydration", "Pizza dough hydration is often lower than bread dough hydration.")):
        iid = A.ok(c.post(f"{A.C}/{TWO}/client-intelligence", headers=W.h(f"{TWO}:admin1"), json={"ai_use": "allowed",
            "title": title, "content": content, "node_id": node, "source_label": "synthetic notes", "synthetic": True}),
            201)["item_id"]
        A.ok(c.post(f"{A.C}/{TWO}/client-intelligence/{iid}/review", headers=W.h(f"{TWO}:admin2"),
                    json={"decision": "approve", "note": "checked"}))
    make = lambda topic: produce(c, TWO, topic=topic, topic_source="requested", language="en")  # noqa: E731
    _measure(c, db, TWO, make("Sourdough bread flour"), 900.0, synthetic=True)
    got = AL.measured(db, TWO, f"{TWO}-one")
    assert got["pieces"] == [] and got["synthetic_numbers_ignored"] == 1, got
    ch = choose(db, settings, TWO)
    assert ch["results_used"] == [] and ch["synthetic_numbers_ignored"] == 1
    assert all(x["components"]["performance"] is None for x in ch["candidates"])

    _measure(c, db, TWO, make("Steam in the oven"), 900.0, synthetic=False)
    assert [p["score"] for p in AL.measured(db, TWO, f"{TWO}-one")["pieces"]] == [None]  # one piece compares nothing
    _measure(c, db, TWO, make("Hydration of bread dough"), 90.0, synthetic=False)
    ch = choose(db, settings, TWO)
    comp = {x["topic"]: x["components"]["performance"] for x in ch["candidates"]}
    # the mean of the measured pieces weighted by shared words: "bread" also ties the first one to the weak piece
    assert comp["Oven steam timing"] > 0.7 and comp["Pizza dough hydration"] < 0.5, comp
    assert {x["topic"] for x in ch["results_used"]} == {"Steam in the oven", "Hydration of bread dough"}
    assert "measured results" in ch["effect"]["summary"] and ch["synthetic_numbers_ignored"] == 1
    assert AL.measured(db, ONE, f"{TWO}-one")["pieces"] == [] and choose(db, settings, ONE)["results_used"] == []


def test_t059_a_change_that_breached_a_guardrail_teaches_nothing(c):
    b, ed = f"{TWO}-one", lambda: W.h(f"{TWO}-one:editor", idem=True)
    t = date.today()
    iso = lambda n: f"{(t - timedelta(days=n)).isoformat()}T00:00:00.000Z"  # noqa: E731

    def report(start: int, end: int, ctr: float, retention: float) -> str:
        out = A.ok(c.post("/sandbox/v1/analytics/metrics", headers=ed(), json={
            "brand_id": b, "window_start_at": iso(start), "window_end_at": iso(end), "observations": [{
                "observation_id": f"o-{uuid.uuid4().hex[:8]}", "platform": "whatsapp", "channel_id": f"{b}-whatsapp-1",
                "metric": m, "value": v, "unit": "percent", "measure_class": "native", "window_start_at": iso(start),
                "window_end_at": iso(end), "observed_at": iso(end), "source": "recorded_export",
                "evidence_ref": f"export:{m}:{start}", "synthetic": False, "missing_reason": None}
                for m, v in (("click_through_rate", ctr), ("retention_rate", retention))]}), 202)
        assert out["status"] == "AWAITING_APPROVAL", out
        approve(out)
        return out["execution_id"]

    def approve(x: dict) -> None:
        ap = W.h(f"{b}:approver")
        item = next(i for i in A.ok(c.get("/sandbox/v1/approvals", headers=ap))["items"] if i["approval_id"] == x["approval_id"])
        A.ok(c.post(f"/sandbox/v1/approvals/{x['approval_id']}/decision", headers={**ap, "Idempotency-Key": str(uuid.uuid4())},
                    json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "independent check"}))

    ids = [report(15, 8, 4.0, 55.0), report(8, 1, 6.0, 41.0)]
    out = A.ok(c.post("/sandbox/v1/analytics/optimizations", headers=ed(), json={
        "brand_id": b, "source_execution_ids": ids}), 202)
    assert out["report"]["recommendation"]["action"] == "hold_and_revert", out
    assert out["report"]["experiment_record"]["outcome"] == "GUARDRAIL_BREACH" and out["report"]["variants"] == []
    approve(out)  # the person who approves the record approves the hold, not the change
    r = c.post("/sandbox/v1/learning/proposals/from-execution", headers=W.h(f"{b}:editor"), json={
        "brand_id": b, "execution_id": out["execution_id"], "topic_mix": {"bread": 1.0}})
    assert A.err(r, 409, "GUARDRAIL_BREACH")["details"]["reasons"]


def test_the_learned_format_drives_an_automation_and_a_rule_goes_first(c, db):
    learn(c, TWO, {"topic_mix": {"bread": 1.0}, "format_mix": {"whatsapp_carousel": 0.6, "whatsapp_text": 0.4}}, "strategy:formats")
    d = D.template_definition("whatsapp_educational", topic_hint=THEME, format_source="learning")
    possible = D.compile_plan(d, D.validate(d))["format_selection"]["possible"]
    assert "whatsapp_text" in possible
    for cid, want in ((TWO, True), (ONE, False)):
        aid = A.automation(c, W, cid, "whatsapp_educational", name=f"learned {cid}", topic_hint=THEME, format_source="learning")
        run = A.ok(c.post(f"{A.AU}/{aid}/runs", headers=W.h(f"{cid}-one:editor", idem=True), json={"trigger": "manual"}), 202)
        sel = run["detail"]["plan"]["format_selection"]
        assert sel["learned"] is want and sel["content_format"] in possible, sel
        assert bool(sel.get("learning_used")) is want


def test_a_short_last_caption_never_makes_the_long_one_unreadable():
    from brain_nexus.agents.central_brain import skills_video as SV

    text_ = "Feed a sourdough starter with equal weights of flour and water before baking bread."
    secs = SV._secs(text_, SV.WORDS_PER_SECOND)
    shot = SV.Shot(shot_id="s1", beat_id="b1", start_s=0.0, end_s=secs, layout="text_card", on_screen_lines=(),
                   text_box_px={}, visual="", safe_zone_ok=True)
    beat = SV.ScriptBeat(beat_id="b1", kind="point", text=text_, support=("k1",), est_seconds=secs)

    class Rt:
        def use_tool(self, _):
            pass

    out = SV.caption_qa(Rt(), SV.CaptionInput(beats=(beat,), shots=(shot,), rules=SV.CAPTION_RULES)).output
    assert len(out.cues) == 2 and out.checks["reading_rate_ok"] and out.checks["min_duration_ok"], out.cues
