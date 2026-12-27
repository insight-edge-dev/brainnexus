"""Two reasons to come back to a channel (Mission 45): a poll about the next subject (C098) and the highlights of a week (C099). The rules without a
database, then both as native versions over the API and the throwaway database. "Published" is a row this test wrote."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import native_weekly as W
from brain_nexus.core import poll_words as P
from brain_nexus.core.native_versions import FORMATS, Settings, adapt
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m45_native_quality import SRC, c, clean, native  # noqa: F401 (fixtures)

TWO = ["Risk per trade", "Reading a chart"]


# ---- the words of a poll ---------------------------------------------------------------------------------------------------------------
def test_the_draft_asks_for_a_wish_and_passes_its_own_rules():
    src = {**SRC, "hook": "Don't you lose money too?", "points": [{"heading": h} for h in ("One", "Two", "one", " ")]}
    got = adapt(FORMATS[("whatsapp", "poll")], src, Settings(), None)
    assert (got["poll_question"], got["poll_options"]) == (P.ASK["en"], ["One", "Two"])  # the hook of the piece is no fair question
    for language in P.ASK:
        assert P.problems(P.draft(TWO, language)[0], TWO) == []


@pytest.mark.parametrize(("question", "word"), [
    ("What is your phone number?", "private"), ("How much money did you lose last year?", "private"), ("How old are you?", "private"),
    ("What is your monthly salary?", "private"), ("Are you religious?", "private"), ("आपकी उम्र क्या है?", "private"), ("Which party gets your vote?", "private"),
    ("Don't you want to learn this?", "answer"), ("This is the best way, right?", "answer"), ("Do you agree that patience wins?", "answer"),
    ("Tell us the next subject", "question mark"), ("", "no question"), ("Which one " + "x" * 150 + "?", "short")])
def test_a_question_that_is_not_fair_is_named(question, word):
    assert any(word in x for x in P.problems(question, TWO)), P.problems(question, TWO)


@pytest.mark.parametrize("question", ["Which subject comes next?", "Do you prefer short or long videos?", "When do you like to read our updates?",
                                      "What makes a trade plan useful?"])
def test_a_plain_question_passes(question):
    assert P.problems(question, TWO) == []


@pytest.mark.parametrize("answers", [["One"], ["One", "one"], ["One", " "], [f"Answer {i}" for i in range(13)], ["One", "x" * 81], ["Your bank balance", "None"]])
def test_answers_that_do_not_work_are_named(answers):
    assert len(P.problems("Which subject comes next?", answers)) == 1


def test_a_poll_is_read_by_a_person_and_never_planned_here(c, db, admin_engine):  # noqa: F811
    from brain_nexus.publishing.whatsapp import from_approved as FA

    p = S.finished(admin_engine, "Plan a week")
    (n,) = native(c, p, body={"platform": "whatsapp", "format": "poll"})["versions"]
    assert (n["body"]["poll_question"], n["body"]["poll_options"]) == (P.ASK["en"], ["Begin", "Go on"])
    look = next(x for x in n["checks"] if x["key"] == "platform")
    assert (look["state"], look["reasons"]) == ("open", [P.LOOK])  # whether the channel offers polls is the look of a person
    rules = next(x for x in n["checks"] if x["key"] == "rules")
    assert (rules["state"], rules["reasons"]) == ("open", [P.NO_ROOM])
    path = f"/{n['native_id']}"
    native(c, p, path=path + "/edit", body={"revision": 1, "body": {"poll_question": "What is your salary?"}}, code=422, error="DOES_NOT_FIT")
    a = native(c, p, path=path + "/ask", body={"revision": 1})["versions"][0]["approval"]
    decide = {"decision": "approve", "asset_hash": a["asset_hash"], "content_version": 1, "for_publication": True, "passport_sha256": n["passport_sha256"]}
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision", decide, code=409, error="PASSPORT_CHECKS_OPEN")  # nobody confirmed that they looked
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision", {**decide, "confirmed_checks": ["platform", "rules"]})
    with db.scoped(T1, S.A) as conn:
        assert (FA.refusal(conn, T1, S.A, a["approval_id"], "0" * 64, []) or ("",))[0] == "POSTED_BY_HAND"


# ---- the highlights of a week ----------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module", autouse=True)
def pages_end_here(c, admin_engine):  # noqa: F811
    """The property is one of the launch page here (its own approved pages count), whatever the order of the test files left behind."""
    own = "UPDATE properties SET carried_over = :c WHERE property_id = :p"
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        before = x.execute(text("SELECT carried_over FROM properties WHERE property_id = :p"), {"p": S.PROP}).scalar_one()
        x.execute(text(own), {"c": False, "p": S.PROP})
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text(own), {"c": before, "p": S.PROP})
        x.execute(text("DELETE FROM property_destinations WHERE brand_id = :b"), {"b": S.A})
        x.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE brand_id = :b AND registry = 'destination')"), {"b": S.A})
        x.execute(text("DELETE FROM registry_entries WHERE brand_id = :b AND registry = 'destination'"), {"b": S.A})


def place(admin_engine, url):
    """An approved destination of the property: its posts link to nothing else."""
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, state, proposed_by, decided_by, decided_at)"
                       " VALUES (:t, :b, :p, :u, 'Page', 'other', 'approved', 'm45c-maker', 'm45c-approver', now())"), {"t": T1, "b": S.A, "p": S.PROP, "u": url})


def register(c, url, purpose=None, **more):  # noqa: F811
    r = S.call(c, "maker", "registries/destination/entries", {"subject_key": url, "action": "RECORD", "value": {**({"purpose": purpose} if purpose else {}), **more}}, code=201)
    S.call(c, "approver", f"registries/destination/entries/{r['entry_id']}/review", {"decision": "approve"}, code=201)


def public(admin_engine, title, n, *, days=1, **kw):
    ref = f"video{n:06d}"
    p = S.finished(admin_engine, title, pipeline="shorts", **kw)
    job = S.job(admin_engine, p, ref=ref)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE publication_jobs SET updated_at = now() - make_interval(days => :d) WHERE job_id = CAST(:j AS uuid)"), {"d": days, "j": job})
    return {**p, "job": job, "url": f"https://www.youtube.com/watch?v={ref}"}


def offered(c, p, who="maker"):  # noqa: F811
    return next(f for f in native(c, p, who)["formats"] if f["format"] == "weekly")


def make(c, p, **kw):  # noqa: F811
    return next(v for v in native(c, p, body={"platform": "whatsapp", "format": "weekly"}, **kw)["versions"] if v["format"] == "weekly")


def state(v, key="delivery"):
    x = next(x for x in v["checks"] if x["key"] == key)
    return x["state"], " ".join(x["reasons"])


def test_the_week_leads_only_to_what_is_public_now(c, admin_engine):  # noqa: F811
    one = public(admin_engine, "Set a limit", 1, days=2)
    assert offered(c, one)["available"] is False and offered(c, one)["reason"] == W.NEEDS  # one piece is no overview
    native(c, one, body={"platform": "whatsapp", "format": "weekly"}, code=409, error="FORMAT_NOT_POSSIBLE")
    two = public(admin_engine, "Keep a diary", 2)
    public(admin_engine, "Too old", 3, days=9)
    again = public(admin_engine, "Set a limit", 4)  # the same title again says nothing new
    public(admin_engine, "दैनिक योजना", 5, script=S.words("दैनिक योजना", language="hi"))
    S.job(admin_engine, S.finished(admin_engine, "Practice only", pipeline="shorts"), synthetic=True)
    S.job(admin_engine, S.finished(admin_engine, "Still private", pipeline="shorts"), ref="private0001", receipt={"privacy_status": "private"})
    waiting = S.finished(admin_engine, "Not public")
    assert offered(c, waiting)["available"] is False  # only from a piece of that week
    for url, purpose, more in (("https://shop.example/start", "First steps", {}), ("https://shop.example/video", "For videos", {"platforms": ["youtube"]}),
                               ("https://shop.example/rule", "Regulated page", {"regulated": True}), ("https://shop.example/plain", None, {})):
        register(c, url, purpose, **more)
    register(c, "https://shop.example/elsewhere", "Another place")  # approved for the brand, not for this property
    for path in ("start", "video", "rule", "plain"):
        place(admin_engine, f"https://shop.example/{path}")
    v = make(c, two)
    words = v["body"]["text"]
    assert words.startswith("*Highlights of the week*") and words.count("https://") == 3 and "First steps\nhttps://shop.example/start" in words
    assert two["url"] in words and "Keep a diary" in words and "Set a limit" in words and v["files"]["media"] == []
    assert not any(x in words for x in ("Too old", "दैनिक", "Practice", "private", "Not public", "/video", "/rule", "/plain", "/elsewhere"))
    assert "For education only." in words and words.index("Keep a diary") < words.index("Useful pages")
    # every link of a post leads to a registered page: the videos have to be registered first
    s, why = state(v)
    assert s == "fail" and two["url"] in why
    place(admin_engine, two["url"])
    place(admin_engine, again["url"])
    v = next(x for x in native(c, two)["versions"] if x["format"] == "weekly")
    assert state(v)[0] == "pass" and state(v, "words")[0] == "pass" and state(v, "facts")[0] == "pass"


def test_a_second_overview_repeats_nothing_and_an_old_or_ended_one_stops(c, db, admin_engine):  # noqa: F811
    from brain_nexus.publishing.whatsapp import from_approved as FA

    a, b, e, f = (public(admin_engine, t, n) for n, t in enumerate(("Alpha rule", "Beta rule", "Gamma rule", "Delta rule"), 11))
    for x in (a, b, e, f):
        place(admin_engine, x["url"])
    v = make(c, a)
    assert all(x["url"] in v["body"]["text"] for x in (a, b, e, f))
    assert offered(c, b)["available"] is False  # all of them are in the first one
    late = public(admin_engine, "Epsilon rule", 15)
    assert offered(c, late)["available"] is False  # alone it is no overview
    # approved, it is planned like every other text
    n = native(c, a, path=f"/{v['native_id']}/ask", body={"revision": v["revision"]})
    v = next(x for x in n["versions"] if x["format"] == "weekly")
    ap = v["approval"]
    S.call(c, "approver", f"approvals/{ap['approval_id']}/decision", {"decision": "approve", "asset_hash": ap["asset_hash"], "content_version": 1,
                                                                    "for_publication": True, "passport_sha256": v["passport_sha256"]})
    sha = hashlib.sha256(v["body"]["text"].encode()).hexdigest()
    with db.scoped(T1, S.A) as conn:
        assert FA.refusal(conn, T1, S.A, ap["approval_id"], sha, []) is None
        week = conn.execute(text("SELECT body->'week' FROM native_versions WHERE native_id = CAST(:n AS uuid)"), {"n": v["native_id"][3:]}).scalar()
        assert W.ended(conn, T1, S.A, S.PROP, week, v["body"]["text"]) == []
        old = W.ended(conn, T1, S.A, S.PROP, week, v["body"]["text"], datetime.now(timezone.utc) + timedelta(days=8))
        assert old == ["This overview is older than a week. Make it again."]
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE publication_jobs SET state = 'CANCELLED' WHERE job_id = CAST(:j AS uuid)"), {"j": b["job"]})
    s, why = state(next(x for x in native(c, a)["versions"] if x["format"] == "weekly"))
    assert s == "fail" and "“Beta rule” is not public any more" in why


def test_only_the_team_makes_one_and_no_other_brand_sees_it(c, admin_engine):  # noqa: F811
    a = public(admin_engine, "Zeta rule", 21)
    public(admin_engine, "Eta rule", 22)
    for who, code in (("viewer", 403), ("approver", 403), ("bot", 403), ("neighbour", 404), ("stranger", 404)):
        native(c, a, who, body={"platform": "whatsapp", "format": "weekly"}, code=code)
    other = S.finished(admin_engine, "Foreign rule", pipeline="shorts", brand=S.B2, prop="prop-m45c-n")
    S.job(admin_engine, other, ref="video000023", brand=S.B2, prop="prop-m45c-n")
    assert "Eta rule" in (words := make(c, a)["body"]["text"]) and "Foreign rule" not in words
