"""Mission 45, T08: related content and corrections after a publication, over the API (throwaway database, nothing is sent)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.corrections import Corrections
from brain_nexus.publishing.whatsapp import from_approved as FA
from brain_nexus.publishing.youtube.from_approved import words as job_words
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1

LINK = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def clean(admin_engine):
    yield
    S.wipe(admin_engine)
    with admin_engine.begin() as x:  # each test sees only its own pieces
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%'"))


def related(c, piece, who="maker"):
    return S.call(c, who, f"content/items/{piece['id']}/related")


def usable(db, approval) -> str | None:
    with db.scoped(T1, S.A) as conn:
        return AD.publish_authorization(conn, AD.load(conn, approval), None)


def pair(engine, subject=None):
    """A Short and the long video about the same subject."""
    t = subject or f"Margin call {uuid.uuid4().hex[:5]} explained"
    return S.finished(engine, t, pipeline="shorts"), S.finished(engine, t + " fully", pipeline="longform")


def test_the_planner_proposes_from_stored_facts_and_a_person_decides(c, admin_engine):
    short, long = pair(admin_engine)
    other = S.finished(admin_engine, "Tax forms for bakeries", pipeline="longform", script=S.words("Tax forms for bakeries", sources=("t1", "t2")))
    v = S.call(c, "maker", f"content/items/{short['id']}/related/propose", {})
    (r,) = v["relations"]
    assert (r["piece"]["content_id"], r["kind"], r["direction"], r["state"], r["source"]) == (long["id"], "long_version", "to", "proposed", "planner")
    assert "2 of the same approved knowledge" in r["reason"] and v["link"]["to"] is None
    assert other["id"] in [x["content_id"] for x in v["choices"]]
    for who, code in (("viewer", 403), ("approver", 403), ("bot", 403), ("neighbour", 404), ("stranger", 404)):
        S.call(c, who, f"content/items/{short['id']}/related/{r['relation_id']}/decision", {"accept": True}, code=code)
    v = S.call(c, "editor", f"content/items/{short['id']}/related/{r['relation_id']}/decision", {"accept": True})
    assert v["link"]["to"] == long["id"] and v["link"]["link"] is None and "not public yet" in v["link"]["label"]
    S.call(c, "editor", f"content/items/{short['id']}/related/{r['relation_id']}/decision", {"accept": False})
    assert S.call(c, "maker", f"content/items/{short['id']}/related/propose", {})["relations"] == []  # removed is removed
    assert related(c, long)["relations"] == []


def test_a_person_adds_a_relation_of_their_own_and_replaces_the_old_one(c, admin_engine):
    short, long = pair(admin_engine)
    third = S.finished(admin_engine, "Another long video", pipeline="longform", script=S.words("Another long video", sources=("z", "y")))
    path = f"content/items/{short['id']}/related"
    S.call(c, "maker", path, {"to_content": long["id"], "kind": "long_version", "reason": "same subject"})
    S.call(c, "maker", path, {"to_content": long["id"], "kind": "long_version", "reason": "again"}, code=409, error="ALREADY_RELATED")
    S.call(c, "maker", path, {"to_content": short["id"], "kind": "next_part", "reason": "itself"}, code=422, error="SAME_PIECE")
    S.call(c, "maker", path, {"to_content": f"pr-{uuid.uuid4()}", "kind": "next_part", "reason": "nothing"}, code=404)
    v = S.call(c, "maker", path, {"to_content": third["id"], "kind": "long_version", "reason": "fits better"})
    assert [r["piece"]["content_id"] for r in v["relations"]] == [third["id"]]


def accepted(c, a, b, kind="long_version"):
    S.call(c, "maker", f"content/items/{a['id']}/related", {"to_content": b["id"], "kind": kind, "reason": "same subject"})


@pytest.mark.parametrize("job", [{"state": "PENDING"}, {"synthetic": True}, {"receipt": {"privacy_status": "private"}}])
def test_only_what_everybody_can_open_is_linked(c, admin_engine, job):
    short, long = pair(admin_engine)
    accepted(c, short, long)
    S.job(admin_engine, long, **job)
    assert related(c, short)["link"]["link"] is None


def test_the_link_reaches_the_words_the_job_and_the_passport(c, db, admin_engine):
    long = S.finished(admin_engine, "Stop loss basics", pipeline="longform")
    post = S.finished(admin_engine, "Stop loss basics two", pipeline="longform", prop=S.PROP2)  # a mistake there holds nothing here
    accepted(c, long, post, "next_part")
    S.job(admin_engine, post, prop=S.PROP2)
    v = S.call(c, "maker", f"content/items/{long['id']}/passport")
    cta = next(x for x in v["components"] if x["key"] == "cta")
    assert cta["detail"]["link"] == LINK and cta["detail"]["line"] == f"Next part: {LINK}"
    S.approve(c, "approver", long)
    with db.scoped(T1, S.A) as conn:
        p = FA.piece(conn, T1, S.A, long["approval"])
        assert job_words(p)["description"].endswith(f"Next part: {LINK}")
    assert usable(db, long["approval"]) is None
    v = wrong(c, post, remedy="withdraw", right=None)
    (place,) = [i for i in v["items"] if i["kind"] == "published"]
    S.call(c, "maker", f"content/corrections/{v['correction_id']}/items/{place['item_id']}",
           {"note": "I deleted it.", "observed_at": datetime.now(timezone.utc).replace(second=0, microsecond=0).isoformat(), "evidence": "screenshot-3.png"})
    # the other piece is not public any more: nobody may post the dead link
    assert usable(db, long["approval"]) == "PASSPORT_CHANGED"


def test_one_subject_is_told_in_two_ways_with_the_next_step_each_platform_allows(c, admin_engine):
    """TR03-02: a Short and a channel update from the same approved words, and neither is a copy of the other."""
    short, long = pair(admin_engine)
    accepted(c, short, long)
    S.job(admin_engine, long)
    path = f"content/items/{short['id']}/native"
    S.call(c, "maker", path, {"platform": "youtube", "format": "short"})
    v = S.call(c, "maker", path, {"platform": "whatsapp", "format": "text"})
    yt, wa = ({x["format"]: x for x in v["versions"]}[k] for k in ("short", "text"))
    s = short["script"]
    # what differs is what is told, not only how it stands: the update explains the points, the video says them itself
    assert all(p["text"] in wa["body"]["text"] and p["text"] not in yt["body"]["description"] and p["heading"] in yt["body"]["description"] for p in s["points"])
    assert s["hook"] in wa["body"]["text"] and s["hook"] not in yt["body"]["description"]
    assert yt["body"]["title"] == s["title"] and wa["body"]["title"] is None and yt["files"]["media"] and not wa["files"]["media"]
    assert all(s["notice"] in x and "AI" in x for x in (wa["body"]["text"], yt["body"]["description"]))  # what must be said is said in both
    # the next step: a link in the update; under a Short nobody can click one, so a person sets the related video
    assert LINK in wa["body"]["text"] and wa["link"] == LINK
    assert LINK not in yt["body"]["description"] and yt["link"] is None and yt["note"].endswith(LINK) and "by hand" in yt["note"]
    # each keeps its own limits
    limit = {(f["platform"], f["format"]): {x["field"]: x["value"] for x in f["limits"]} for f in v["formats"]}
    assert limit[("youtube", "short")]["title"] == 100 and limit[("youtube", "short")]["short_duration"] == 180 and "title" not in limit[("whatsapp", "text")]
    S.call(c, "maker", f"{path}/{yt['native_id']}/edit", {"revision": 1, "body": {"title": "x" * 101}}, code=422, error="DOES_NOT_FIT")
    assert all({k["key"]: k["state"] for k in x["checks"]}["facts"] == "pass" for x in (yt, wa))  # both are still the approved words


def test_a_link_that_becomes_possible_later_is_offered_and_changes_nothing_by_itself(c, db, admin_engine):
    long, post = S.finished(admin_engine, "Lot size basics", pipeline="longform"), S.finished(admin_engine, "Lot size basics two", pipeline="longform")
    accepted(c, long, post, "next_part")
    S.approve(c, "approver", long)
    S.job(admin_engine, post)
    v = S.call(c, "maker", f"content/items/{long['id']}/passport")
    assert usable(db, long["approval"]) is None and v["approval"]["state"] == "covers" and LINK in v["offers"][0]
    v = S.call(c, "maker", f"content/items/{long['id']}/passport", {"passport_sha256": v["passport_sha256"]})
    assert v["recorded_version"] == 2 and v["approval"]["decision"] == "PENDING" and not v["offers"]
    assert next(x for x in v["components"] if x["key"] == "cta")["detail"]["link"] == LINK


def test_a_short_says_what_is_set_by_hand(c, admin_engine):
    short, long = pair(admin_engine)
    accepted(c, short, long)
    S.job(admin_engine, long)
    d = next(x for x in S.call(c, "maker", f"content/items/{short['id']}/passport")["components"] if x["key"] == "cta")["detail"]
    assert d["line"] is None and d["by_hand"] == f"Set the related video of this Short to {LINK}"


# ---- corrections ----------------------------------------------------------------------------------------------------------------
def wrong(c, piece, who="maker", *, remedy="correct", code=200, error=None, right="It is two percent.", **kw):
    return S.call(c, who, f"content/items/{piece['id']}/corrections", {"kind": "wrong_fact", "remedy": remedy, "what_is_wrong": "The share is wrong.",
                                                                       "what_is_right": right}, code=code, error=error, **kw)


def test_a_mistake_stops_lists_and_holds(c, db, admin_engine):
    short, long = pair(admin_engine)
    accepted(c, short, long)
    unrelated = S.finished(admin_engine, "Bakery opening hours", script=S.words("Bakery opening hours", sources=("b1", "b2")))
    elsewhere = S.finished(admin_engine, "Other property", prop=S.PROP2, script=S.words("Other property", sources=("o1", "o2")))
    for p in (long, unrelated, elsewhere):
        S.approve(c, "approver", p)
    public, waiting, practice = S.job(admin_engine, long), S.job(admin_engine, long, state="PENDING"), S.job(admin_engine, long, synthetic=True)
    v = wrong(c, long)
    by = {(i["kind"], i["ref"]): i for i in v["items"]}
    assert by[("published", public)]["state"] == "open" and by[("published", public)]["link"] == LINK and by[("published", public)]["todo"] == "change"
    assert by[("job", waiting)]["state"] == "stopped" and by[("approval", long["approval"])]["state"] == "stopped"
    assert by[("version", long["id"])]["todo"] == "remake" and by[("related", short["id"])]["todo"] == "look"
    assert practice not in [r for _, r in by] and ("related", unrelated["id"]) not in by
    with admin_engine.connect() as x:
        assert tuple(x.execute(text("SELECT state, last_code FROM publication_jobs WHERE job_id=:j"), {"j": uuid.UUID(waiting)}).one()) == ("CANCELLED", "CORRECTION_OPEN")
    # approved work of the same property waits, another property goes on
    assert usable(db, unrelated["approval"]) == "APPROVAL_NOT_GO" and usable(db, elsewhere["approval"]) is None
    assert [(w["title"], w["content_id"], w["state"]) for w in v["waiting"]] == [("Bakery opening hours", unrelated["id"], "waiting")]
    assert usable(db, long["approval"]) == "APPROVAL_NOT_GO"
    wrong(c, long, code=409, error="CORRECTION_EXISTS")
    item = S.call(c, "maker", f"content/items/{long['id']}")
    assert item["actions"]["regenerate"]["allowed"], item["actions"]["regenerate"]  # a published piece can get its corrected version
    return v


def test_nothing_counts_as_recalled_before_somebody_saw_it(c, db, admin_engine):
    long = S.finished(admin_engine, "Spread explained", pipeline="longform")
    S.approve(c, "approver", long)
    S.job(admin_engine, long)
    v = wrong(c, long, remedy="withdraw", right=None)
    (place,) = [i for i in v["items"] if i["state"] == "open"]
    path = f"content/corrections/{v['correction_id']}/items/{place['item_id']}"
    assert place["todo"] == "take_down"
    assert v["times"] == {"public_places": 1, "seen_changed": 0, "minutes_public_after": None, "minutes_until_closed": None}  # not yet is not 0
    now = datetime.now(timezone.utc)
    S.call(c, "maker", path, {"note": "It is gone."}, code=422, error="OBSERVATION_MISSING")
    S.call(c, "maker", path, {"note": "It is gone.", "observed_at": (now - timedelta(days=1)).isoformat()}, code=422, error="OBSERVATION_TIME")
    S.call(c, "maker", path, {"note": "It is gone.", "observed_at": (now + timedelta(hours=2)).isoformat()}, code=422, error="OBSERVATION_TIME")
    S.call(c, "maker", path, {"note": "Not needed", "needed": False}, code=422, error="PUBLIC_PLACE_STAYS")
    S.call(c, "maker", path, {"note": "It is gone.", "observed_at": now.isoformat()}, code=422, error="EVIDENCE_MISSING")
    S.call(c, "maker", path, {"note": "It is gone.", "observed_at": now.isoformat(), "evidence": "MOCK-1"}, code=422, error="EVIDENCE_MISSING")
    S.call(c, "approver", f"content/corrections/{v['correction_id']}/close", {"note": "everything done"}, code=409, error="NOT_FINISHED")
    v = S.call(c, "maker", path, {"note": "I deleted it in the studio.", "observed_at": now.isoformat(), "evidence": "screenshot-1.png"})
    assert v["open_items"] == 0 and [i["evidence"] for i in v["items"] if i["kind"] == "published"] == ["screenshot-1.png"] and [i["observed_at"] is not None for i in v["items"] if i["kind"] == "published"] == [True]
    assert (v["times"]["seen_changed"], v["times"]["minutes_public_after"], v["times"]["minutes_until_closed"]) == (1, 0, None)
    S.call(c, "maker", path, {"note": "Again and again", "observed_at": now.isoformat(), "evidence": "screenshot-1.png"}, code=409, error="ALREADY_DONE")
    S.call(c, "maker", f"content/corrections/{v['correction_id']}/close", {"note": "everything done"}, code=403)  # who recorded it is no reviewer
    S.call(c, "editor", f"content/corrections/{v['correction_id']}/close", {"note": "everything done"}, code=403)
    S.call(c, "viewer", f"content/corrections/{v['correction_id']}/close", {"note": "everything done"}, code=403)
    v = S.call(c, "approver", f"content/corrections/{v['correction_id']}/close", {"note": "Checked on the channel."})
    assert v["state"] == "closed" and v["closed_by"] == "m45c-approver" and v["times"]["minutes_until_closed"] == 0
    long2 = S.finished(admin_engine, "Spread explained again", pipeline="longform")
    S.approve(c, "approver", long2)
    assert usable(db, long2["approval"]) is None  # the property is free again
    accepted(c, long2, long, "background")
    assert related(c, long2)["link"]["link"] is None  # what was taken down is never linked


def test_closing_alone_frees_nothing_each_piece_is_approved_again(c, db, settings, admin_engine):
    """The official rule of a recall: after it, an older approval of the same property never counts again."""
    bad, first, second = (S.finished(admin_engine, t, script=S.words(t, sources=(f"{t[0]}1", f"{t[0]}2"))) for t in ("Rollover explained", "First piece", "Second piece"))
    for p in (bad, first, second):
        S.approve(c, "approver", p)
    job = S.job(admin_engine, first, state="PENDING")
    v = wrong(c, bad, "approver", remedy="withdraw", right=None)
    assert [w["title"] for w in v["waiting"]] == ["First piece", "Second piece"] and v["open_items"] == 0
    with admin_engine.connect() as x:
        assert tuple(x.execute(text("SELECT state, last_code FROM publication_jobs WHERE job_id = CAST(:j AS uuid)"), {"j": job}).one()) == ("HELD", "CORRECTION_OPEN")
    path = f"content/corrections/{v['correction_id']}/close"
    S.call(c, "approver", path, {"note": "Checked it all."}, code=409, error="SECOND_PERSON")
    v = S.call(c, "second", path, {"note": "Checked it all."})
    assert v["state"] == "closed" and {w["state"] for w in v["waiting"]} == {"waiting"}
    assert usable(db, first["approval"]) == "APPROVAL_NOT_GO" == usable(db, second["approval"])
    # an older signature does not count either when somebody writes GO back into the record
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE approvals SET decision = 'GO', content_version = 1 WHERE approval_id = :a"), {"a": uuid.UUID(second["approval"])})
    assert usable(db, second["approval"]) == "CORRECTION_OPEN"
    # the person who approves again is told what to look for and confirms it
    check = next(x for x in S.call(c, "approver", f"content/items/{first['id']}/passport")["checks"] if x["key"] == "delivery")
    assert check["state"] == "open" and "The share is wrong." in check["reasons"][0]
    S.approve(c, "approver", first, code=409, error="PASSPORT_CHECKS_OPEN")
    S.approve(c, "approver", first, confirmed_checks=["delivery"])
    assert usable(db, first["approval"]) is None
    v = S.call(c, "maker", f"content/corrections/{v['correction_id']}")
    assert {w["title"]: w["state"] for w in v["waiting"]}["First piece"] == "approved_again"


def test_who_planned_the_piece_does_not_close_its_correction(c, admin_engine):
    p = S.finished(admin_engine, "Hedging explained")
    S.approve(c, "approver", p)
    j = S.job(admin_engine, p)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE publication_jobs SET created_by = 'm45c-second' WHERE job_id = CAST(:j AS uuid)"), {"j": j})
    v = wrong(c, p, remedy="withdraw", right=None)
    (place,) = [i for i in v["items"] if i["state"] == "open"]
    S.call(c, "maker", f"content/corrections/{v['correction_id']}/items/{place['item_id']}",
           {"note": "I deleted it.", "observed_at": datetime.now(timezone.utc).isoformat(), "evidence": "screenshot-2.png"})
    S.call(c, "second", f"content/corrections/{v['correction_id']}/close", {"note": "All is done."}, code=409, error="SECOND_PERSON")
    assert S.call(c, "approver", f"content/corrections/{v['correction_id']}/close", {"note": "All is done."})["state"] == "closed"


def test_corrected_means_a_new_approved_version(c, admin_engine):
    p = S.finished(admin_engine, "Swap explained")
    S.approve(c, "approver", p)
    S.call(c, "maker", f"content/items/{p['id']}/corrections", {"kind": "outdated", "remedy": "correct", "what_is_wrong": "Too old."}, code=422,
           error="RIGHT_VERSION_MISSING")
    v = wrong(c, p)
    (item,) = [i for i in v["items"] if i["state"] == "open"]
    path = f"content/corrections/{v['correction_id']}/items/{item['item_id']}"
    S.call(c, "maker", path, {"note": "It is corrected."}, code=409, error="NOT_CORRECTED_YET")
    new = S.finished(admin_engine, "Swap explained correctly")
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO content_revisions (revision_id, tenant_id, brand_id, content_id, kind, source_run_id, source_version, new_run_id,"
                       " requested_by, requested_human, synthetic) VALUES (:i, :t, :b, :c, 'regeneration', :s, 1, :n, 'm45c-maker', true, true)"),
                  {"i": uuid.uuid4(), "t": T1, "b": S.A, "c": p["id"], "s": p["run"], "n": new["run"]})
    r = S.approve(c, "approver", {**new, "id": p["id"]}, code=409, error="PASSPORT_CHECKS_FAILED")  # its publication waits for the end of the correction
    assert r["details"]["checks"] == ["delivery"]
    S.approve(c, "approver", {**new, "id": p["id"]}, publication=False)
    assert S.call(c, "maker", path, {"note": "The new version is approved."})["open_items"] == 0


def test_corrections_stay_with_their_brand_and_client(c, admin_engine):
    p = S.finished(admin_engine, "Pip explained")
    for who, code in (("viewer", 403), ("bot", 403), ("padmin", 403), ("neighbour", 404), ("stranger", 404)):
        wrong(c, p, who, code=code)
    v = wrong(c, p, "approver")  # the person who finds the mistake may be the reviewer
    for who in ("neighbour", "stranger"):
        S.call(c, who, f"content/corrections/{v['correction_id']}", code=404)
        assert S.call(c, who, "content/corrections")["items"] == []
    assert S.call(c, "viewer", "content/corrections", content_id=p["id"])["items"][0]["can_act"] is False
    assert len(S.call(c, "boss", "content/corrections")["items"]) == 1
    assert S.call(c, "padmin", "content/corrections", tenant_id=T1)["items"][0]["correction_id"] == v["correction_id"]


# ---- the durable outbox (blocker RL08) ----------------------------------------------------------------------------------------------
def turn(engine, job, state, ref=None):
    """What the engine writes when the platform answers late."""
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE publication_jobs SET state = :s, platform_ref = :r, receipt = CASE WHEN :s = 'PUBLISHED' THEN CAST('{\"verified\": \"OK\"}' AS jsonb) END"
                       " WHERE job_id = CAST(:j AS uuid)"), {"s": state, "r": ref, "j": job})


def test_a_late_answer_after_an_outage_reaches_the_open_correction_once(c, db, settings, admin_engine):
    long = S.finished(admin_engine, "Margin explained", pipeline="longform")
    S.approve(c, "approver", long)
    arrived, back = S.job(admin_engine, long, state="DELIVERING"), S.job(admin_engine, long, state="RECONCILE_REQUIRED")
    v = wrong(c, long, remedy="withdraw", right=None)
    assert v["open_items"] == 2 and all(i["label"].startswith("It is not known") for i in v["items"] if i["state"] == "open")
    turn(admin_engine, arrived, "PUBLISHED", "dQw4w9WgXcQ")
    turn(admin_engine, back, "FAILED_RETRYABLE")  # it never left, and the engine would try it again
    box = Corrections(db, settings)  # a new process: only the stored list is left
    assert box.catch_up(T1, S.B2) == {"corrections": 0, "stopped": 0, "found": 0, "held": 0}  # another brand sees and moves nothing
    assert box.catch_up(T1, S.A) == {"corrections": 1, "stopped": 1, "found": 0, "held": 0}
    assert box.catch_up(T1, S.A) == {"corrections": 1, "stopped": 0, "found": 0, "held": 0}  # again: nothing twice
    (v,) = S.call(c, "maker", "content/corrections", brand_id=S.A)["items"]
    (place,) = [i for i in v["items"] if i["state"] == "open"]
    assert place["ref"] == arrived and place["label"] == "Public on Youtube" and "dQw4w9WgXcQ" in place["link"]
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT state FROM publication_jobs WHERE job_id = CAST(:j AS uuid)"), {"j": back}).scalar() == "CANCELLED"


def test_the_schedule_of_every_minute_follows_open_corrections_and_says_when_it_cannot(c, db, settings, admin_engine, monkeypatch):
    from temporalio.testing import ActivityEnvironment

    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.workflows.guardian_schedule import GuardianActivities

    long = S.finished(admin_engine, "Dividends explained", pipeline="longform")
    S.approve(c, "approver", long)
    late = S.job(admin_engine, long, state="DELIVERING")
    wrong(c, long, remedy="withdraw", right=None)
    turn(admin_engine, late, "FAILED_RETRYABLE")

    def ended() -> dict:
        return ActivityEnvironment().run(GuardianActivities(lambda: db).guardian_endings)["corrections"]

    def alert() -> str | None:
        with admin_engine.connect() as x:
            return x.execute(text("SELECT state FROM guardian_alerts WHERE tenant_id = :t AND source = 'correction_sweep'"), {"t": operator_tenant()}).scalar()

    def broken(*a):
        raise RuntimeError("no answer")
    monkeypatch.setattr(Corrections, "catch_up", broken)
    assert ended()["failed"] > 0 and alert() == "open"
    monkeypatch.undo()
    done = ended()  # a new process after the trouble
    assert (done["failed"], done["stopped"]) == (0, 1) and alert() == "resolved"
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT state FROM publication_jobs WHERE job_id = CAST(:j AS uuid)"), {"j": late}).scalar() == "CANCELLED"
    assert ended()["stopped"] == 0


def test_an_interrupted_pass_leaves_nothing_half_done(c, db, settings, admin_engine, monkeypatch):
    long = S.finished(admin_engine, "Leverage explained", pipeline="longform")
    S.approve(c, "approver", long)
    jobs = [S.job(admin_engine, long, state="DELIVERING") for _ in range(2)]
    wrong(c, long, remedy="withdraw", right=None)
    for j in jobs:
        turn(admin_engine, j, "FAILED_RETRYABLE")
    box, real, seen = Corrections(db, settings), Corrections._cancel_job, []

    def breaks(self, conn, tid, job_id, actor, reason):
        real(self, conn, tid, job_id, actor, reason)
        seen.append(job_id)
        if len(seen) == 2:
            raise RuntimeError("the process ends here")
    monkeypatch.setattr(Corrections, "_cancel_job", breaks)
    with pytest.raises(RuntimeError):
        box.catch_up(T1, S.A)
    monkeypatch.undo()
    with admin_engine.connect() as x:
        assert set(x.execute(text("SELECT state FROM publication_jobs WHERE brand_id = :b"), {"b": S.A}).scalars()) == {"FAILED_RETRYABLE"}
    assert box.catch_up(T1, S.A)["stopped"] == 2 and box.run()["failed"] == 0


def test_how_long_a_correction_took_is_counted_from_its_record():
    from brain_nexus.core.corrections import minutes

    start = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
    assert minutes(start, None) is None and minutes(start, start + timedelta(minutes=95)) == 95
    assert minutes(start, start - timedelta(seconds=20)) == 0  # a clock that is a little behind is not a negative time
