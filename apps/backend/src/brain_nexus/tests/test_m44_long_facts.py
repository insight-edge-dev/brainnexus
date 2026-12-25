"""Mission 44: approved knowledge made of long sentences becomes a Short that can be read, in its exact words.

Lane A found it in a complete simulated run: the caption step held ``reading_rate_ok``, because a scene got its time from
the whole text and not from the captions it is shown in. The limit itself is unchanged (17 characters a second).
"""

from __future__ import annotations

import random

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import skills_longform as LF
from brain_nexus.agents.central_brain import skills_video as SV
from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.skill_base import KnowledgePoint
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests.test_cb_video_skills import FakeRT

W = A.world("m44lf", 1)
CID = W.clients[0]
THEME = {"en": "sourdough bread baking", "hi": "आटे की रोटी"}
LONG_EN = [
    ("Feed the starter on time",
     "Feeding a sourdough bread starter with equal weights of flour and water at the same time every day keeps the yeast active,"
     " because the culture never runs out of food, and it also keeps the acidity low enough that the bread rises well and"
     " does not taste sour to people who prefer a mild loaf at breakfast."),
    ("Steam in the first minutes",
     "Steam in the oven during the first fifteen minutes of baking sourdough bread keeps the surface of the loaf soft, so the"
     " dough can expand fully before the crust sets, and a covered iron pot does the same job in a kitchen oven.")]
LONG_HI = [
    ("आटे को आराम दें",
     "रोटी का आटा गूंधने के बाद उसे बीस मिनट तक गीले कपड़े से ढककर रखें, क्योंकि इस समय में आटा पानी को अच्छी तरह सोख लेता है,"
     " बेलते समय रोटी फटती नहीं है, और तवे पर सेंकने के बाद भी रोटी कई घंटे तक नरम रहती है।"),
    ("तवा सही गरम करें",
     "रोटी सेंकने से पहले तवे को मध्यम आंच पर तीन से चार मिनट गरम करें, क्योंकि ठंडे तवे पर रोटी सख्त हो जाती है,"
     " और बहुत तेज आंच पर रोटी बाहर से जल जाती है जबकि आटा अंदर से कच्चा रह जाता है।")]


def rt(cap: str, impl=SV.VIDEO_IMPLEMENTATIONS) -> FakeRT:
    return FakeRT(next(i.tools for i in impl if i.capability_id == cap))


@pytest.fixture(params=["en", "hi"])
def lang(request):
    token = wording.LANGUAGE.set(request.param)
    yield request.param
    wording.LANGUAGE.reset(token)


def points(lang: str) -> tuple[KnowledgePoint, ...]:
    return tuple(KnowledgePoint(item_id=f"k{i}", text=t) for i, (_, t) in enumerate(LONG_EN if lang == "en" else LONG_HI, 1))


def short(pts, *, financial: bool = False, topic: str = "Bread", **kw):
    return SV.short_script(rt("C021"), SV.ScriptInput(title=topic, topic=topic, key_points=pts, financial=financial,
                                                      platform="youtube", **kw))


def shown(beats, profile=SV.SHORTS_PROFILE):
    board = (SV.storyboard(rt("C022"), SV.StoryboardInput(title="t", beats=beats, brand_style=(), profile=profile))
             if profile is SV.SHORTS_PROFILE else
             LF.longform_storyboard(rt("C022"), SV.StoryboardInput(title="t", beats=beats, brand_style=(), profile=profile))).output
    caps = SV.caption_qa(rt("C031"), SV.CaptionInput(beats=beats, shots=board.shots, rules=SV.CAPTION_RULES)).output
    return board, caps


def readable(beats, board, caps, longest: float) -> None:
    assert all(board.checks.values()) and all(caps.checks.values()), (board.checks, caps.checks)
    assert max(c.chars_per_second for c in caps.cues) <= SV.CAPTION_RULES["max_chars_per_second"] == 17.0
    assert max(round(s.end_s - s.start_s, 3) for s in board.shots) <= longest
    said = [w for b in beats for w in b.text.split()]
    assert " ".join(x for c in caps.cues for x in c.lines).split() == said  # every word, in order, none added
    assert " ".join(x for s in board.shots for x in s.on_screen_lines).split() == said


def test_long_facts_become_readable_scenes_in_their_exact_words(lang):
    pts = points(lang)
    out = short(pts, topic=THEME[lang]).output
    assert all(out.checks.values()) and out.est_duration_s <= 55
    kept = [b for b in out.beats if b.kind == "point"]
    assert [b.text for b in kept] == [p.text for p in pts if p.item_id not in out.dropped_points]  # whole or not at all
    board, caps = shown(out.beats)
    readable(out.beats, board, caps, SV.MAX_SHOT_S)
    cut = SV.shorts_cut(rt("C051"), SV.CutInput(title="t", shots=board.shots, storyboard_sha256="x", profile=SV.SHORTS_PROFILE))
    assert all(cut.output.checks.values()), cut.output.checks
    more = [s for s in board.shots if s.beat_id == kept[0].beat_id]
    assert len(more) > 1 and more[0].on_screen_lines[-1].endswith((",", "।", "."))  # goes on after a natural pause


def test_any_mix_of_lengths_is_readable_and_within_the_maximum(lang):
    words = " ".join(t for _, t in (LONG_EN if lang == "en" else LONG_HI)).split()
    r = random.Random(44)
    for n in range(120):
        pts = tuple(KnowledgePoint(item_id=f"k{i}", text=" ".join(r.choice(words) for _ in range(r.choice([6, 15, 28, 45, 60]))))
                    for i in range(1, 6))
        got = short(pts, financial=n % 2 == 0, topic=THEME[lang])
        assert got.output.est_duration_s <= 55 and all(got.output.checks.values()), got.warnings
        readable(got.output.beats, *shown(got.output.beats), SV.MAX_SHOT_S)


def test_a_fact_that_does_not_fit_gives_way_to_a_shorter_one_and_is_recorded():
    long_, small = "Sourdough bread needs time and patience. " * 20, "Weigh the water for the bread dough."
    pts = (KnowledgePoint(item_id="k1", text=long_.strip()), KnowledgePoint(item_id="k2", text=small))
    got = short(pts)
    assert [b.text for b in got.output.beats if b.kind == "point"] == [small]
    assert got.output.dropped_points == ("k1",) and got.output.left_out[0]["reason"] == "TOO_LONG"
    assert got.output.left_out[0]["needs_s"] > got.output.left_out[0]["room_s"] and "k1" in got.warnings[0]
    assert short(pts, hook_style="key_fact").output.beats[0].support == ("template:hook",)  # no room for that opening


def test_when_nothing_fits_the_run_holds_and_names_the_sentence():
    text_ = ("Sourdough bread needs time and patience, " * 25).strip()
    got = short((KnowledgePoint(item_id="k1", text=text_), KnowledgePoint(item_id="k2", text=text_ + " always")))
    assert got.status.value.upper() == "HELD" and got.output.checks["fits_duration"] is False
    assert "k1" in got.warnings[1] and text_ in got.warnings[1]


def test_a_figure_stays_with_its_unit():
    cues = [" ".join(c) for c in SV.split_cues("Keep the dough at a steady warm temperature in a covered bowl and let it rest"
                                               " for 12 hours before you shape it, and wait 30 minutes more.")]
    assert any("12 hours" in c for c in cues) and any("30 minutes" in c for c in cues)


def test_a_long_video_splits_a_long_chapter_into_scenes(lang):
    pts = tuple(LF.ChapterPoint(item_id=f"k{i}", title=t, text=f"{x} {y}") for i, ((t, x), (_, y)) in enumerate(
        zip(LONG_EN if lang == "en" else LONG_HI, reversed(LONG_EN if lang == "en" else LONG_HI)), 1))
    out = LF.longform_script(rt("C058", LF.LONGFORM_IMPLEMENTATIONS), LF.LongScriptInput(
        title="Bread", topic=THEME[lang], points=pts, financial=False, platform="youtube", profile=LF.LONGFORM_PROFILE,
        chapter_rules=LF.CHAPTER_RULES)).output
    board, caps = shown(out.beats, LF.LONGFORM_PROFILE)
    readable(out.beats, board, caps, LF.LONGFORM_PROFILE["max_segment_s"])
    assert board.duration_s == out.est_duration_s and len(board.shots) > len(out.beats)


# ---- complete runs ------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m44lf-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m44lf-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m44lf-cfg") / "absent.json"))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        A.set_up(client, W, CID, S.seed(client, W), S.SOURDOUGH, S.SOURDOUGH, LONG_EN + LONG_HI)
        with admin_engine.begin() as conn:
            conn.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :s, 'STANDARD')"),
                         {"p": f"{CID}-prop", "t": CID, "b": f"{CID}-one", "s": f"{CID}-prop"})
        yield client
    mp.undo()


@pytest.mark.parametrize("language", ["en", "hi"])
def test_a_run_on_long_facts_reaches_approval(c, db, language):
    run = A.ok(c.post("/sandbox/v1/production/runs", headers=W.h(f"{CID}-one:editor", idem=True), json={
        "brand_id": f"{CID}-one", "property_id": f"{CID}-prop", "pipeline": "shorts", "topic": THEME[language],
        "language": language}), 202)
    state = {s["key"]: (s["status"], s.get("reason") or "") for s in run["stages"]}
    if language == "en":
        assert state["video_composition"][0] == "PASS" and state["approval"][0] == "WAITING", state
    else:  # the picture itself needs the creative engine for Devanagari letters, and it is switched off in this test
        assert state["video_composition"][1].startswith("HINDI_LAYOUT_UNAVAILABLE"), state
    eid = next(s for s in run["stages"] if s["key"] == "agent_delegation")["evidence"]["execution_id"]
    with db.scoped(CID, f"{CID}-one") as conn:
        steps, status = conn.execute(text("SELECT steps, status FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"),
                                     {"e": eid}).one()
    assert status == "AWAITING_APPROVAL", (status, state)
    beats = next(s["output"]["beats"] for s in steps if s["capability_id"] == "C021")
    caps = next(s["output"] for s in steps if s["capability_id"] == "C031")
    approved = {t for _, t in (LONG_EN if language == "en" else LONG_HI)}
    said = [b["text"] for b in beats if b["kind"] == "point"]
    assert said and set(said) <= approved  # the approved sentences, letter for letter
    assert all(caps["checks"].values()) and all(x["chars_per_second"] <= 17.0 for x in caps["cues"])
    assert caps["cues"][-1]["end_s"] <= SV.SHORTS_PROFILE["max_duration_s"]
