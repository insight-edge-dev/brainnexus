"""Mission 45: guides of a subject area (journey B), notes about competitors (journey E) and the source manager, over the real
API with a real database. Two invented clients with secret words."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import brand_voice
from brain_nexus.agents.central_brain.intelligence_hub import research_context_for_brand
from brain_nexus.memory import subject_guides as SG
from brain_nexus.memory.feed_work import FeedWorker
from brain_nexus.memory.find import find_knowledge
from brain_nexus.sandbox.competitor_book import study
from brain_nexus.sandbox.knowledge_acquisition import freshness_label, next_collection
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.conftest import principal

W = S.world("m45guide")
A, B = W.clients
ONE, TWO, OTHER = f"{A}-one", f"{A}-two", f"{B}-one"
P, C, TAG = "/sandbox/v1/platform/library", "/sandbox/v1/clients", uuid.uuid4().hex[:6]
BOOK = f"{C}/{A}/brands/{ONE}/competitor-book"
FULL = {"audience": "Beginners who bake at home", "terms": [{"term": "Levain: the starter", "meaning": "the living dough that makes bread rise"}],
        "restrictions": ["Never promise that bread heals an illness.", 'Avoid "miracle".'], "strategy": "Show one step per piece.", "formats": ["Short video", "List of steps"],
        "visual": "Daylight, wooden table.\nHands at work.", "fresh_days": 200}


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _err(r, status, code):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text


# ---- without a database --------------------------------------------------------------------------------------------------------
def test_a_guide_survives_the_way_into_text_and_back():
    text_ = SG.to_text(FULL)
    parts = [x.split("\n", 1) for x in text_[2:].split("\n\n# ")]
    back = SG.from_sections([(f"Guide: Food › Baking: {h}", b) for h, b in parts])
    assert back == {**FULL, "terms": [{"term": "Levain the starter", "meaning": "the living dough that makes bread rise"}]}
    assert SG.to_text({"restrictions": [], "audience": " "}) == ""
    assert SG.to_text({"audience": "# Terms\nx"}) == "# Audience\nTerms\nx"  # a typed heading makes no part of its own


def test_the_rules_of_a_document_are_sorted_in_its_own_words():
    got = SG.propose([
        ("", "The brand uses educational Hindi content. We never claim guaranteed profit.\n- Pictures show calm daylight and no piles of money.\n"
             "- We write for people who save for the first time.\nFounded in 2019."),
        (": Glossary", "SIP: a fixed amount every month\nNAV"), (": Do not say", "Double your money\nकभी न कहें कि मुनाफा पक्का है।"),
        (": Figures", "Not older than 90 days.\nNot older than 9999 days.")])
    assert got["parts"] == {
        "audience": "We write for people who save for the first time.", "strategy": "The brand uses educational Hindi content.", "formats": [],
        "visual": "Pictures show calm daylight and no piles of money.", "terms": [{"term": "SIP", "meaning": "a fixed amount every month"}], "fresh_days": 90,
        "restrictions": ["We never claim guaranteed profit.", "Double your money", "कभी न कहें कि मुनाफा पक्का है।"]}
    assert (got["taken"], got["left_out"]) == (8, 3)  # the year, the term without a meaning and the number nobody can mean
    many = SG.propose([("", "\n".join(f"Never say word {i}." for i in range(60)) + "\nNever " + "x" * 400)])
    assert len(many["parts"]["restrictions"]) == 40 and many["left_out"] == 21  # too much is said, not cut in silence
    assert SG.propose([("", "Founded in 2019.")])["taken"] == 0
    # a line that names something without forbidding it is still read as forbidden
    said = SG.for_voice([{"node_path": "Money", "parts": {"audience": None, "restrictions": ["Double your money", "Never promise."]}}])
    assert [t for _, t in said["restrictions"]] == ["Avoid: Double your money", "Never promise."]


def test_a_study_counts_and_never_guesses():
    comps = [{"competitor_id": i, "name": n, "status": "active"} for i, n in (("a", "Alpha"), ("b", "Beta"), ("c", "Gone"))]
    comps[2]["status"] = "archived"
    seen = lambda i, c, aspect: {"note_id": i, "competitor_id": c, "kind": "observed", "aspect": aspect, "body": i, "holds": True}  # noqa: E731
    notes = [seen("1", "a", "hooks"), seen("2", "a", "hooks"), seen("3", "b", "titles")]
    s = study(comps, notes)
    assert not s["patterns"] and not s["steps"] and not s["enough"] and "nobody has concluded" in s["reason"]  # twice at one is no pattern
    notes += [seen("4", "b", "hooks"), seen("5", "c", "titles"),
              {"note_id": "6", "competitor_id": "a", "kind": "concluded", "aspect": "gaps", "body": "Nobody shows mistakes", "certainty": "medium",
               "based_on": ["1", "2"], "holds": True}]
    s = study(comps, notes)
    assert [(x["aspect"], x["competitors"], x["observations"]) for x in s["patterns"]] == [("hooks", ["Alpha", "Beta"], 3)]
    assert s["steps"][0]["evidence"] == ["1", "2"] and s["steps"][0]["text"].startswith("Fill this gap with our own material")
    assert "Themes" in s["not_seen"] and "First sentences" not in s["not_seen"]


def test_when_a_source_is_read_next_and_how_long_it_stays_good():
    now = datetime(2026, 12, 27, 10, 30, tzinfo=timezone.utc)
    src = {"status": "active", "schedule_state": "synced", "fetch_interval_minutes": 60, "collector": "fixture"}
    assert next_collection(src, now) == "2026-12-27T11:00:00.000Z"
    assert next_collection({**src, "next_retry_at": "2026-12-27T13:20:00Z"}, now) == "2026-12-27T14:00:00.000Z"
    for off in ({"status": "paused"}, {"schedule_state": "sync_disabled"}, {"schedule_state": "error"}):
        assert next_collection({**src, **off}, now) is None  # nothing is promised that nobody will do
    old = {**src, "last_collected_at": now - timedelta(days=5)}
    assert (freshness_label(old, now), freshness_label({**old, "fresh_for_days": 30}, now), freshness_label({**old, "fresh_for_days": 4}, now)) == (
        "stale", "fresh", "stale")


# ---- over the API ----------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with pytest.MonkeyPatch.context() as mp, inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        mp.setenv("BN_TEMPORAL_DISPATCH", "queue")
        S.onboard(client, W)
        yield client


@pytest.fixture(scope="module")
def area(c):
    nodes = S.seed(c, W)
    node = _ok(c.post("/sandbox/v1/platform/taxonomy/nodes", headers=W.h("padmin1"), json={
        "level": "niche", "parent_id": nodes[S.BAKING]["node_id"], "slug": f"m45guide-{TAG}", "name": f"Rye baking {TAG}", "keywords": ["rye"]}), 201)["node_id"]
    for t, brand in ((A, ONE), (A, TWO), (B, OTHER)):
        if brand != TWO:
            _ok(c.post(f"/sandbox/v1/platform/clients/{t}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.BAKING]["node_id"]}), 201)
        _ok(c.put(f"{C}/{t}/brands/{brand}/niches", headers=W.h(f"{t}:admin1"), json={"node_ids": [node], "primary_node_id": node}))
    return node


@pytest.fixture()
def work(db, settings):
    return lambda n=50: FeedWorker(db, settings, isolation="inline").run_once(n)


def _find(db, settings, question, brand=ONE, tenant=A):
    p = principal(actor=f"{tenant}-reader", roles=("brand_editor",), tenant=tenant, brand=brand, prop=None, human=True)
    return find_knowledge(db, settings, p, tenant, brand, question)


def _guide(out):
    return [i for i in out["items"] if i.get("always")]


def test_an_approved_guide_reaches_every_brand_of_the_area_and_a_new_version_waits(c, area, db, settings, work):
    out = _ok(c.post(f"{P}/guides", headers=W.h("padmin1"), json={"node_id": area, **FULL}), 202)
    eid = out["entry"]["entry_id"]
    work()
    shown = lambda: next(g for g in _ok(c.get(f"{P}/guides", headers=W.h("padmin2")))["guides"] if g["entry"]["entry_id"] == eid)  # noqa: E731
    assert shown()["in_force"] is None and shown()["waiting"]["parts"]["restrictions"] == FULL["restrictions"]
    assert not _guide(_find(db, settings, "How to bake"))  # written down is not in force
    _err(c.post(f"{P}/{eid}/versions/1/review", headers=W.h("padmin1"), json={"decision": "approve"}), 403, "SELF_APPROVAL")
    _ok(c.post(f"{P}/{eid}/versions/1/review", headers=W.h("padmin2"), json={"decision": "approve"}))
    for tenant, brand in ((A, ONE), (A, TWO), (B, OTHER)):  # nobody uploads it again for a new brand
        got = _guide(_find(db, settings, "an unrelated question", brand, tenant))
        assert {g["title"].rsplit(": ", 1)[-1] for g in got} == set(SG.PARTS.values()), (brand, got)
        assert all(g["usage"] == "context_only" and g["claim_support"] is False and "goes along with every question" in g["why"] for g in got)
    said = brand_voice.said(db, A, ONE, platform="instagram")
    assert said["settings"]["audience"] == FULL["audience"] and said["sources"]["audience"].startswith("guide of ")
    assert "Never promise that bread heals an illness." in {w["text"] for w in said["wishes"]} and "miracle" in said["voice"]["avoid"]

    # the next version: a stale page is refused, the approved one stays in force until another person approves
    _err(c.post(f"{P}/guides", headers=W.h("padmin1"), json={"node_id": area, **FULL}), 409, "VERSION_CONFLICT")
    _ok(c.post(f"{P}/guides", headers=W.h("padmin1"), json={"node_id": area, "newest": 1, "audience": "Bakers with experience"}), 202)
    work()
    assert (shown()["in_force"]["version"], shown()["waiting"]["version"]) == (1, 2)
    assert brand_voice.said(db, A, ONE, platform="instagram")["settings"]["audience"] == FULL["audience"]
    _ok(c.post(f"{P}/{eid}/versions/2/review", headers=W.h("padmin2"), json={"decision": "approve"}))
    assert brand_voice.said(db, A, ONE, platform="instagram")["settings"]["audience"] == "Bakers with experience"
    _ok(c.post(f"{P}/{eid}/versions/1/use", headers=W.h("padmin1"), json={"reason": "the restrictions are needed"}))
    assert shown()["in_force"]["version"] == 1

    # a brand's own guide goes first and is nobody else's
    _err(c.post(f"{C}/{A}/library/guides", headers=W.h(f"{ONE}:editor"), json={"node_id": area, "audience": "all"}), 403, "CLIENT_ADMIN_REQUIRED")
    own = _ok(c.post(f"{C}/{A}/library/guides", headers=W.h(f"{ONE}:editor"), json={"node_id": area, "brand_id": ONE, "audience": "Families KORNBLUME"}), 202)
    work()
    _ok(c.post(f"{C}/{A}/library/{own['entry']['entry_id']}/versions/1/review", headers=W.h(f"{A}:admin1"), json={"decision": "approve"}))
    assert _guide(_find(db, settings, "bread"))[0]["content"] == "Families KORNBLUME"
    for tenant, brand in ((A, TWO), (B, OTHER)):
        assert "KORNBLUME" not in str(_find(db, settings, "Families KORNBLUME", brand, tenant)["items"])
    assert "KORNBLUME" not in c.get(f"{C}/{B}/library/guides", headers=W.h(f"{B}:admin1")).text
    _err(c.get(f"{C}/{A}/library/guides", headers=W.h(f"{B}:admin1")), 403, "SCOPE_DENIED")

    _ok(c.post(f"{P}/{eid}/archive", headers=W.h("padmin1"), json={"reason": "end of the test"}))
    assert not _guide(_find(db, settings, "bread", OTHER, B))


def test_the_rules_of_a_fed_document_become_a_guide_after_two_people(c, area, db, settings, work):
    editor, lib = W.h(f"{ONE}:editor"), f"{C}/{A}/library"
    e = _ok(c.post(lib, headers=editor, json={"ai_use": "allowed",
        "title": "House rules", "brand_id": ONE, "node_id": area,
        "text": "Our content is educational and in Hindi.\nWe never claim that ROGGENSTERN loaves always rise.\nPictures show daylight only.\nFounded in 2019."}), 202)["entry"]["entry_id"]
    at = f"{lib}/{e}/guide-proposal"
    _err(c.get(at, headers=editor), 409, "NOT_IN_USE")  # not read yet
    work()
    got = _ok(c.get(at, headers=editor))
    assert (got["title"], got["version"], got["node_id"], got["brand_id"], got["taken"], got["left_out"]) == ("House rules", 1, area, ONE, 3, 1)
    assert got["parts"]["restrictions"] == ["We never claim that ROGGENSTERN loaves always rise."] and got["parts"]["visual"] == "Pictures show daylight only."
    before = {g["entry"]["entry_id"] for g in _ok(c.get(f"{lib}/guides", headers=editor))["guides"]}
    assert not any(x["entry"]["brand_id"] == ONE and "ROGGENSTERN" in str(x) for x in _ok(c.get(f"{lib}/guides", headers=editor))["guides"])  # nothing was stored
    _err(c.get(at, headers=W.h(f"{B}:admin1")), 403, "SCOPE_DENIED")
    _err(c.get(f"{C}/{B}/library/{e}/guide-proposal", headers=W.h(f"{B}:admin1")), 404, "NOT_FOUND")
    _err(c.get(f"{P}/{e}/guide-proposal", headers=W.h("padmin1")), 404, "NOT_FOUND")

    old = next((g for g in _ok(c.get(f"{lib}/guides", headers=editor))["guides"] if g["entry"]["brand_id"] == ONE and g["entry"]["node_id"] == area), None)
    g = _ok(c.post(f"{lib}/guides", headers=editor, json={**got["parts"], "node_id": area, "brand_id": ONE, "newest": old and old["newest"],
                                                         "note": "From the library: House rules, version 1"}), 202)["entry"]["entry_id"]
    work()
    shown = next(x for x in _ok(c.get(f"{lib}/guides", headers=editor))["guides"] if x["entry"]["entry_id"] == g)
    assert shown["waiting"]["note"] == "From the library: House rules, version 1" and (g in before) == bool(old)
    wishes = lambda: {w["text"] for w in (brand_voice.said(db, A, ONE, platform="instagram") or {}).get("wishes", [])}  # noqa: E731
    assert not any("ROGGENSTERN" in w for w in wishes())  # one person alone changes nothing
    n = shown["waiting"]["version"]
    _err(c.post(f"{lib}/{g}/versions/{n}/review", headers=editor, json={"decision": "approve"}), 403, "SELF_APPROVAL")
    _ok(c.post(f"{lib}/{g}/versions/{n}/review", headers=W.h(f"{A}:admin1"), json={"decision": "approve"}))
    assert "We never claim that ROGGENSTERN loaves always rise." in wishes()
    _err(c.get(f"{lib}/{g}/guide-proposal", headers=editor), 409, "NOT_IN_USE")  # a guide is no source of a guide
    _ok(c.post(f"{lib}/{e}/archive", headers=editor, json={"reason": "end of the test"}))
    _err(c.get(at, headers=editor), 409, "NOT_IN_USE")
    _ok(c.post(f"{lib}/{g}/archive", headers=editor, json={"reason": "end of the test"}))


def test_knowledge_older_than_the_area_allows_is_held_back(c, area, db, settings, work):
    e = _ok(c.post(f"{C}/{B}/library", headers=W.h(f"{B}:admin1"), json={"ai_use": "allowed", "text": "The rye SILBERDISTEL flour costs four.", "title": "Flour", "brand_id": OTHER,
                                                                      "node_id": area}), 202)["entry"]["entry_id"]
    g = _ok(c.post(f"{C}/{B}/library/guides", headers=W.h(f"{B}:admin1"), json={"node_id": area, "brand_id": OTHER, "fresh_days": 30}), 202)["entry"]["entry_id"]
    work()
    hit = lambda: [i for i in _find(db, settings, "SILBERDISTEL rye flour", OTHER, B)["items"] if i["entry_id"] == e]  # noqa: E731
    assert hit()
    with db.scoped(B) as conn:
        conn.execute(text("UPDATE client_intelligence_items SET collected_at = now() - interval '40 days' WHERE entry_id=:e"), {"e": e})
    assert hit()  # the guide is not approved yet
    _ok(c.post(f"{C}/{B}/library/{g}/versions/1/review", headers=W.h(f"{B}:admin2"), json={"decision": "approve"}))
    out = _find(db, settings, "SILBERDISTEL rye flour", OTHER, B)
    assert not hit() and out["left_out"]["age"] >= 1


def test_what_competitors_of_a_subject_do_is_approved_background_for_every_brand_of_it(c, area, db, settings, work):
    said = {"text": "Bakers called HAGEBUTTE post one short film a day about rye.", "title": f"Others {TAG}", "node_id": area, "purpose": "competitors", "permission_basis": "own_property", "ai_use": "allowed"}
    e = _ok(c.post(P, headers=W.h("padmin1"), json=said), 202)["entry"]["entry_id"]
    work()
    hit = lambda b=ONE, t=A: [i for i in _find(db, settings, "HAGEBUTTE short film rye", b, t)["items"] if i["entry_id"] == e]  # noqa: E731
    assert _ok(c.get(f"{P}/{e}", headers=W.h("padmin1")))["state"] == "waits_for_review" and not hit()
    _err(c.post(f"{P}/{e}/versions/1/review", headers=W.h("padmin1"), json={"decision": "approve"}), 403, "SELF_APPROVAL")
    _ok(c.post(f"{P}/{e}/versions/1/review", headers=W.h("padmin2"), json={"decision": "approve"}))
    for b, t in ((ONE, A), (OTHER, B)):
        assert [(i["usage"], i["claim_support"]) for i in hit(b, t)] == [("context_only", False)]  # approved, and still no proof
    _err(c.post(P, headers=W.h(f"{A}:admin1"), json=said), 403, "PLATFORM_ADMIN_REQUIRED")
    lib = f"{C}/{A}/library"
    _err(c.post(lib, headers=W.h(f"{A}:admin1"), json={**said, "brand_id": ONE}), 422, "USE_THE_COMPETITOR_PAGE")
    own = _ok(c.post(lib, headers=W.h(f"{A}:admin1"), json=said), 202)["entry"]["entry_id"]
    work()
    _err(c.put(f"{lib}/{own}", headers=W.h(f"{A}:admin1"), json={"brand_id": ONE}), 422, "KEEP_THE_PLACE")
    _ok(c.post(f"{P}/{e}/archive", headers=W.h("padmin1"), json={"reason": "end of the test"}))
    assert not hit()


def test_seen_and_concluded_stay_apart_and_become_a_plan_with_evidence(c, area, db, settings, work):
    editor, admin = W.h(f"{ONE}:editor"), W.h(f"{A}:admin1")
    book = _ok(c.post(f"{BOOK}/competitors", headers=editor, json={"name": "Backhaus Nord", "addresses": {
        "website": "https://nord.example/", "youtube": "https://www.youtube.com/@nord"}}), 201)
    nord = book["competitors"][0]
    assert nord["addresses"]["youtube"].endswith("@nord") and nord["observed"] == 0 and book["study"]["enough"] is False
    _err(c.post(f"{BOOK}/competitors", headers=editor, json={"name": "backhaus nord"}), 409, "ALREADY_THERE")
    for bad, code in (("http://127.0.0.1/x", "URL_REFUSED"), ("file:///etc/passwd", "URL_REFUSED"), ("https://user:pw@nord.example/", "SECRET_REFUSED")):
        _err(c.post(f"{BOOK}/competitors", headers=editor, json={"name": "X", "addresses": {"website": bad}}), 422, code)
    _err(c.post(f"{BOOK}/competitors", headers=editor, json={"name": "X", "addresses": {"instagram": "https://nord.example/"}}), 422, "URL_REFUSED")

    def note(who=editor, **kw):
        return c.post(f"{BOOK}/notes", headers=who, json={"competitor_id": nord["competitor_id"], **kw})
    saw = {"kind": "observed", "aspect": "hooks", "body": "Each video starts with the finished loaf FELDSALBEI", "observed_on": "2026-12-20"}
    _err(note(**saw), 422, "EVIDENCE_REQUIRED")
    _err(note(**{**saw, "observed_on": "2999-01-01"}, evidence_url="https://nord.example/v"), 422, "VALIDATION_FAILED")
    _err(note(kind="concluded", aspect="gaps", body="Nobody shows mistakes"), 422, "BASIS_REQUIRED")
    _err(note(kind="concluded", aspect="gaps", body="Nobody shows mistakes", certainty="low", based_on=[str(uuid.uuid4())]), 422, "BASIS_REQUIRED")
    book = _ok(note(**saw, evidence_url="https://nord.example/v", metric="Views", metric_value=1200), 201)
    first = book["notes"][0]
    assert first["holds"] and first["metric_value"] == 1200 and first["observed_on"] == "2026-12-20" and not book["study"]["steps"]
    _err(c.post(f"{BOOK}/study", headers=editor), 409, "NOT_ENOUGH_YET")
    book = _ok(note(kind="concluded", aspect="gaps", body="Nobody shows what goes wrong", certainty="medium", based_on=[first["note_id"]]), 201)
    step = book["study"]["steps"][0]
    assert step["evidence"] == [first["note_id"]] and "Backhaus Nord" in step["why"] and step["certainty"] == "medium"
    got = {i.key: i for i in research_context_for_brand(db, A, ONE)}["competitors"]
    assert got.value[0]["seen"] == ["First sentences: Each video starts with the finished loaf FELDSALBEI"] and got.value[0]["concluded"]

    # the study goes to the library: another person approves it, then every agent may plan with it, and nobody may state it
    fed = _ok(c.post(f"{BOOK}/study", headers=editor), 202)["entry"]["entry_id"]
    work()
    assert not [i for i in _find(db, settings, "finished loaf FELDSALBEI")["items"] if i["entry_id"] == fed]
    _err(c.post(f"{C}/{A}/library/{fed}/versions/1/review", headers=editor, json={"decision": "approve"}), 403, "SELF_APPROVAL")
    _ok(c.post(f"{C}/{A}/library/{fed}/versions/1/review", headers=admin, json={"decision": "approve"}))
    hits = [i for i in _find(db, settings, "finished loaf FELDSALBEI")["items"] if i["entry_id"] == fed]
    assert hits and all(i["usage"] == "context_only" for i in hits)
    assert "FELDSALBEI" not in str(_find(db, settings, "finished loaf FELDSALBEI", TWO)["items"])

    # a withdrawn observation takes the conclusion with it
    book = _ok(c.post(f"{BOOK}/notes/{first['note_id']}/withdraw", headers=admin, json={"reason": "it was another bakery"}))
    assert [n["holds"] for n in book["notes"]] == [False, False] and not book["study"]["steps"] and book["competitors"][0]["observed"] == 0
    _err(c.post(f"{BOOK}/notes/{first['note_id']}/withdraw", headers=admin, json={"reason": "once more"}), 404, "NOT_FOUND")
    assert "seen" not in {i.key: i for i in research_context_for_brand(db, A, ONE)}["competitors"].value[0]


def test_competitors_are_the_brands_own_and_a_note_is_never_changed(c, area, db):
    _err(c.get(BOOK, headers=W.h(f"{B}:admin1")), 403, "SCOPE_DENIED")
    _err(c.get(BOOK, headers=W.h(f"{TWO}:editor")), 403, "SCOPE_DENIED")
    assert c.get(BOOK, headers=W.h(f"{A}:viewer")).status_code == 403
    assert c.post(f"{BOOK}/competitors", headers=W.h(f"{TWO}:editor"), json={"name": "Y"}).status_code == 403
    assert _ok(c.get(BOOK, headers=W.h(f"{A}:approver")))["may_change"] is False
    _err(c.get(f"{C}/{A}/brands/{OTHER}/competitor-book", headers=W.h(f"{A}:admin1")), 404, "NOT_FOUND")
    nid = _ok(c.get(BOOK, headers=W.h("padmin1")))["notes"][0]["note_id"]  # recorded, as every look into a client's own things
    with db.scoped(A) as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'='client.competitors.read'")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM competitor_notes")).scalar() == 0  # only with the brand's own claim
    for sql in ("UPDATE competitor_notes SET body='other' WHERE note_id=:n", "DELETE FROM competitor_notes WHERE note_id=:n"):
        with pytest.raises(DBAPIError), db.scoped(A, ONE) as conn:
            conn.execute(text(sql), {"n": nid})


def test_a_source_is_set_by_its_owner_and_its_trust_reaches_what_it_brought(c, area, db):
    base, admin = f"{C}/{A}/knowledge-sources", W.h(f"{A}:admin1")
    s = _ok(c.post(base, headers=admin, json={"ai_use": "allowed", "node_id": area, "name": "Own notes", "collector": "manual", "permission_basis": "client_supplied"}), 201)
    assert s["trust"] == "normal" and s["next_collection_at"] is None
    _ok(c.post(f"{base}/{s['source_id']}/collect", headers=admin, json={"entries": [{"title": "Rye", "content": "Rye flour takes more water."}]}))
    url = f"{base}/{s['source_id']}"
    s = _ok(c.patch(url, headers=admin, json={"trust": "low", "fetch_interval_minutes": 720, "fresh_for_days": 90}))
    assert (s["trust"], s["fetch_interval_minutes"], s["fresh_for_days"]) == ("low", 720, 90)
    with db.scoped(A) as conn:
        assert set(conn.execute(text("SELECT trust FROM client_intelligence_items WHERE source_id=:s"), {"s": s["source_id"]}).scalars()) == {"low"}
    assert _ok(c.patch(url, headers=admin, json={"fresh_for_days": None}))["fresh_for_days"] is None
    _err(c.patch(url, headers=admin, json={}), 422, "VALIDATION_FAILED")
    _err(c.patch(url, headers=admin, json={"fetch_interval_minutes": 30}), 422, "INTERVAL_TOO_SHORT")
    assert c.patch(url, headers=W.h(f"{ONE}:editor"), json={"trust": "high"}).status_code == 403
    assert c.patch(url, headers=W.h(f"{B}:admin1"), json={"trust": "high"}).status_code == 403
    assert _ok(c.get(base, headers=admin))["may_change"] is True and _ok(c.get(base, headers=W.h(f"{ONE}:editor")))["may_change"] is False
    _ok(c.post(f"{url}/status", headers=admin, json={"status": "revoked"}))
    _err(c.patch(url, headers=admin, json={"trust": "high"}), 409, "SOURCE_REVOKED")
