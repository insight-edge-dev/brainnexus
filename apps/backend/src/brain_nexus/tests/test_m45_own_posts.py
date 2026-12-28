"""Mission 45 (C099, C098): the overview of a week and a question to the audience are posts of their own, with their own check and
approval. Nothing here is published; "published" is a row a test wrote."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core import approval_decision as AD
from brain_nexus.core import native_versions as NV
from brain_nexus.core import own_posts as OP
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.media import media_status
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1

NOW = datetime.now(timezone.utc)
WEEK = NOW.date() - timedelta(days=NOW.weekday())
LAST = WEEK - timedelta(days=7)
VIDEO = iter(f"vid{i:08d}" for i in range(1, 99))


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def empty(c, admin_engine):
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM property_destinations WHERE brand_id = ANY(:b)"), {"b": [S.A, S.B2]})
        x.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE brand_id = :b AND registry IN ('destination', 'next_step'))"), {"b": S.A})
        x.execute(text("DELETE FROM registry_entries WHERE brand_id = :b AND registry IN ('destination', 'next_step')"), {"b": S.A})
        for t in ("content_correction_items", "content_corrections", "native_versions"):
            x.execute(text(f"DELETE FROM {t} WHERE brand_id = :b"), {"b": S.A})
        x.execute(text("DELETE FROM publication_jobs WHERE brand_id = :b"), {"b": S.A})


def public(engine, title, *, day: date = WEEK, language="en", brand=S.A, prop=S.PROP, synthetic=False, state="PUBLISHED", message=None, registered=True):
    """A piece that came out on this day at noon."""
    w = S.words(title, language=language)
    w["key_message"] = message or f"{title} in one sentence."
    p = S.finished(engine, title, script=w, brand=brand, prop=prop)
    ref = next(VIDEO)
    j = S.job(engine, p, ref=ref, synthetic=synthetic, state=state, brand=brand, prop=prop)
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE publication_jobs SET updated_at = :d WHERE job_id = CAST(:j AS uuid)"),
                  {"d": datetime(day.year, day.month, day.day, 0, 5, tzinfo=timezone.utc), "j": j})
        if registered:
            x.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, state, proposed_by, decided_by, decided_at)"
                           " VALUES (:t, :b, :p, :u, 'Video', 'other', 'approved', 'm45c-maker', 'm45c-approver', now())"),
                      {"t": T1, "b": brand, "p": prop, "u": f"https://www.youtube.com/watch?v={ref}"})
    return {**p, "job": j, "link": f"https://www.youtube.com/watch?v={ref}"}


def register(c, url, purpose=None, **more):
    """A page of the brand, recorded by one person and approved by another."""
    r = S.call(c, "maker", "registries/destination/entries", {
        "subject_key": url, "action": "RECORD", "value": {**({"purpose": purpose} if purpose else {}), **more}}, code=201)
    S.call(c, "approver", f"registries/destination/entries/{r['entry_id']}/review", {"decision": "approve"}, code=201)


def overview(c, *pieces, who="maker", week=WEEK, code=200, error=None, **kw):
    picks = [x if "content_id" in x else {"content_id": x["id"]} for x in pieces]
    return S.call(c, who, "content/posts/overview", {"brand_id": S.A, "week": week.isoformat(), "picks": picks, **kw}, code=code, error=error)


def test_somebody_limited_to_a_property_makes_and_changes_only_posts_that_are_all_of_that_property(c, admin_engine):
    mine, also, other = public(admin_engine, "Set the limit first"), public(admin_engine, "Look every week"), public(admin_engine, "Another page", prop=S.PROP2)
    seen = S.call(c, "mate", "content/posts", brand_id=S.A)
    assert {x["content_id"]: x["blocked"] for x in seen["pieces"]} == {mine["id"]: None, also["id"]: None, other["id"]: "It does not belong to your property."}
    assert seen["can_change"] and "belong to the whole brand" in seen["brand_only"]
    whole = S.call(c, "maker", "content/posts", brand_id=S.A)
    assert whole["brand_only"] is None and all(x["blocked"] is None for x in whole["pieces"])
    no = {"code": 403, "error": "SCOPE_DENIED"}
    overview(c, mine, other, who="mate", **no)
    S.call(c, "mate", "content/posts/question", poll(), **no)
    S.call(c, "mate", "content/posts/digest", {"brand_id": S.A, "day": NOW.date().isoformat(), "picks": [{"run_id": str(uuid.uuid4()), "signal_id": "s1"}]}, **no)
    assert S.call(c, "maker", "content/posts", brand_id=S.A)["posts"] == []  # a refusal stored nothing
    post, = overview(c, mine, also, who="mate")["posts"]
    assert post["not_yours"] is None
    at = lambda x: {"brand_id": S.A, "revision": x["revision"]}  # noqa: E731
    url = lambda x, what: f"content/posts/{x['native_id']}/{what}"  # noqa: E731
    S.call(c, "mate", f"content/posts/overview/{post['native_id']}", {**at(post), "picks": [{"content_id": mine["id"]}, {"content_id": other["id"]}]}, **no)
    post, = ask(c, post, who="mate")["posts"]
    S.call(c, "mate", url(post, "withdraw"), {**at(post), "note": "not needed"})
    mixed = next(x for x in overview(c, mine, other)["posts"] if not x["withdrawn"])  # for people of the whole brand nothing changes
    question = next(x for x in S.call(c, "maker", "content/posts/question", poll())["posts"] if x["format"] == "poll")
    said = {x["native_id"]: x["not_yours"] for x in S.call(c, "mate", "content/posts", brand_id=S.A)["posts"]}
    assert "do not belong to your property" in said[mixed["native_id"]] and "whole brand" in said[question["native_id"]] and said[post["native_id"]] is None
    S.call(c, "mate", f"content/posts/overview/{mixed['native_id']}", {**at(mixed), "picks": [{"content_id": mine["id"]}]}, **no)
    S.call(c, "mate", f"content/posts/question/{question['native_id']}", {**poll(question="What next?"), "revision": 1}, **no)
    for x in (mixed, question):
        ask(c, x, who="mate", **no)
        S.call(c, "mate", url(x, "withdraw"), {**at(x), "note": "not needed"}, **no)
        ask(c, x)


def test_somebody_limited_to_a_property_decides_only_what_is_all_of_that_property(c, db, admin_engine):
    """Mission 46: an approval without a property is that of its piece. What is about the whole brand or another property stays readable, says
    why it cannot be decided, and is decided by somebody of the whole brand."""
    pieces = {"mine": S.finished(admin_engine, "Set the limit first"), "derived": S.finished(admin_engine, "Look every week"),
              "other": S.finished(admin_engine, "Another page", prop=S.PROP2), "brand": S.finished(admin_engine, "All of us", prop=None),
              "derived_other": S.finished(admin_engine, "One more page", prop=S.PROP2)}
    ids = {k: x["approval"] for k, x in pieces.items()}
    early = WEEK - timedelta(days=7)  # one overview a week and language
    out = [public(admin_engine, t, prop=q, day=d) for t, q, d in (("Start small", S.PROP, WEEK), ("Write it down", S.PROP, WEEK), ("Not ours", S.PROP2, early),
                                                                  ("Ours too", S.PROP, early))]
    seen = {x["native_id"] for x in S.call(c, "maker", "content/posts", brand_id=S.A)["posts"]}
    posts = {"overview": overview(c, *out[:2]), "mixed": overview(c, *out[2:], week=early), "poll": S.call(c, "maker", "content/posts/question", poll())}
    for k, v in posts.items():
        post = next(x for x in v["posts"] if x["native_id"] not in seen)
        seen |= {x["native_id"] for x in v["posts"]}
        posts[k] = next(x for x in ask(c, post)["posts"] if x["native_id"] == post["native_id"])
        ids[k] = posts[k]["approval"]["approval_id"]
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for k in ("derived", "derived_other"):  # their approval names no property, their run does
            x.execute(text("UPDATE approvals SET property_id = NULL WHERE approval_id = CAST(:a AS uuid)"), {"a": ids[k]})
        assert x.execute(text("SELECT count(*) FROM approvals WHERE property_id IS NOT NULL AND approval_id::text = ANY(:a)"), {"a": list(ids.values())}).scalar() == 2
    may = {"mine", "derived", "overview"}
    said = {x["approval_id"]: x["why_not"] for x in S.call(c, "checker", "approvals", limit=100, order="newest")["items"]}
    assert {k: said.get(a, "not listed") for k, a in ids.items()} == {k: "not listed" if k == "other" else None if k in may else "OTHER_PROPERTY" for k in ids}
    whole = {x["approval_id"]: x["why_not"] for x in S.call(c, "approver", "approvals", limit=100, order="newest")["items"]}
    assert {whole[a] for a in ids.values()} == {None}  # nothing changes for people of the whole brand
    mine = {x["native_id"]: x["approval"] for x in S.call(c, "checker", "content/posts", brand_id=S.A)["posts"]}
    assert {k: mine[posts[k]["native_id"]]["why_not"] for k in posts} == {"overview": None, "mixed": "OTHER_PROPERTY", "poll": "OTHER_PROPERTY"}
    brand = S.call(c, "checker", f"content/items/{pieces['brand']['id']}")
    assert not brand["actions"]["approve"]["allowed"] and "whole brand decides" in brand["actions"]["approve"]["reason"] and brand["may_decide"] is False
    assert brand["actions"]["why_not_publish"] == "OTHER_PROPERTY" and S.call(c, "checker", f"content/items/{pieces['mine']['id']}")["actions"]["approve"]["allowed"]
    no = {"code": 403, "error": "SCOPE_DENIED"}
    S.approve(c, "checker", pieces["brand"], **no)
    for k, a in ids.items():
        with admin_engine.connect() as x:
            sha = x.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": a}).scalar_one()
        for what in ("approve", "reject") if k not in may else ():
            S.call(c, "checker", f"approvals/{a}/decision", {"decision": what, "asset_hash": sha}, **no)
        with admin_engine.connect() as x:
            assert x.execute(text("SELECT decision FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": a}).scalar_one() == "PENDING"
            assert x.execute(text("SELECT count(*) FROM approval_signoffs WHERE approval_id = CAST(:a AS uuid)"), {"a": a}).scalar_one() == 0
        assert S.call(c, "checker" if k in may else "approver", f"approvals/{a}/decision", {"decision": "reject", "asset_hash": sha})["decision"] == "REJECTED", k


def test_what_a_piece_asks_for_is_written_by_people_of_its_property(c, admin_engine):
    mine, other = public(admin_engine, "Set the limit first"), public(admin_engine, "Another page", prop=S.PROP2)
    body = lambda x: {"subject_key": x["id"], "value": {"purpose": "none", "need": "Wants to know what comes first."}}  # noqa: E731
    S.call(c, "mate", "registries/next_step/entries", body(other), code=403, error="SCOPE_DENIED")
    S.call(c, "mate", "registries/next_step/entries", body(mine), code=201)
    S.call(c, "maker", "registries/next_step/entries", body(other), code=201)


def checks(post):
    return {k["key"]: k["state"] for k in post["checks"]}


def decide(c, who, post, *, code=200, error=None, confirm=None, **kw):
    a = post["approval"]
    return S.call(c, who, f"approvals/{a['approval_id']}/decision", {
        "decision": "approve", "asset_hash": a["asset_hash"], "content_version": a["content_version"], "for_publication": True,
        "passport_sha256": post["passport_sha256"],
        "confirmed_checks": [k["key"] for k in post["checks"] if k["state"] == "open"] if confirm is None else confirm, **kw}, code=code, error=error)


def ask(c, post, who="maker", code=200, error=None):
    return S.call(c, who, f"content/posts/{post['native_id']}/ask", {"brand_id": S.A, "revision": post["revision"]}, code=code, error=error)


def test_only_pieces_that_are_really_public_are_joined_with_their_links(c, db, admin_engine):
    one, two = public(admin_engine, "Set the limit first"), public(admin_engine, "Look every week")
    old = public(admin_engine, "The basics", day=LAST - timedelta(days=30))
    practice = public(admin_engine, "Only practice", synthetic=True)
    waiting = S.finished(admin_engine, "Not out yet", script=S.words("Not out yet"))
    seen = {x["content_id"]: x for x in S.call(c, "maker", "content/posts", brand_id=S.A)["pieces"]}
    assert set(seen) == {one["id"], two["id"], old["id"]} and seen[one["id"]]["link"] == one["link"]
    for bad in (practice, waiting):
        overview(c, one, bad, code=409, error="NOT_PUBLIC")
    overview(c, old, code=409, error="NOTHING_THIS_WEEK")
    overview(c, one, one, code=422, error="PIECE_TWICE")
    overview(c, one, week=LAST, code=422, error="LATER_THAN_THE_WEEK")
    overview(c, one, week=WEEK + timedelta(days=1), code=422, error="NOT_A_WEEK")
    overview(c, one, week=WEEK + timedelta(days=14), code=422, error="WEEK_NOT_STARTED")
    post, = overview(c, old, one, two, intro="Three short reads.")["posts"]
    assert [(e["content_id"], e["kind"]) for e in post["entries"]] == [(one["id"], "week"), (two["id"], "week"), (old["id"], "resource")]
    said = post["body"]["text"]
    assert all(x["link"] in said for x in (one, two, old)) and said.index("Also worth a look") < said.index(old["link"])
    assert "For education only." in said and "AI" in said and said.count("For education only.") == 1
    assert checks(post) == {"facts": "open", "words": "pass", "picture": "pass", "technical": "pass", "platform": "pass", "rules": "pass", "delivery": "open"}
    overview(c, one, code=409, error="VERSION_EXISTS")
    with db.scoped(T1, S.A) as conn:
        n = NV.latest(conn, T1, post["native_id"][3:])
        assert OP.own(n) and n["source_sha256"] is None and n["content_id"] == post["native_id"]


def test_the_overview_has_its_own_approval_and_loses_it_when_a_piece_is_taken_down(c, db, admin_engine):
    one, two = public(admin_engine, "Set the limit first"), public(admin_engine, "Look every week")
    post, = overview(c, one, two)["posts"]
    S.approve(c, "approver", one, publication=False)  # the approval of a piece says nothing about the overview
    assert post["approval"] is None
    post, = ask(c, post)["posts"]
    ask(c, post, code=409, error="ALREADY_ASKED")
    decide(c, "maker", post, code=403)
    decide(c, "approver", post, code=409, error="PASSPORT_CHECKS_OPEN", confirm=[])
    card = S.call(c, "approver", f"work/decisions/{post['approval']['approval_id']}")
    assert card["content_id"] is None and any(e["link"] == "/content/posts" for e in card["evidence"])
    assert decide(c, "approver", post)["decision"] == "GO"

    def usable():
        with db.scoped(T1, S.A) as conn:
            row = AD.load(conn, post["approval"]["approval_id"])
            st = media_status.of_approval(conn, T1, S.A, post["approval"]["approval_id"])
            return AD.publish_authorization(conn, row, None), st["release"], NV.publishable(conn, T1, S.A, post["approval"]["approval_id"])
    why, release, job = usable()
    assert why is None and release == "APPROVED_FOR_PUBLICATION"
    assert job["text"] == post["body"]["text"] and job["text_only"] and not job["by_hand"] and job["run_id"] is None
    # the piece is reported as taken down: the overview would lead nowhere
    k = S.call(c, "editor", f"content/items/{two['id']}/corrections", {
        "kind": "wrong_fact", "remedy": "withdraw", "what_is_wrong": "The number is wrong."})
    assert any(i["kind"] == "related" and i["ref"] == post["native_id"] for i in k["items"])
    assert usable()[0] is not None
    gone, = S.call(c, "maker", "content/posts", brand_id=S.A)["posts"]
    assert checks(gone)["delivery"] == "fail"
    overview(c, two, week=LAST, code=409, error="CORRECTION_OPEN")


def test_a_change_is_a_new_revision_and_nothing_is_said_twice(c, admin_engine):
    before = public(admin_engine, "The basics", day=LAST, message="The same words.")
    new = public(admin_engine, "Look every week", message="The same words.")
    first = overview(c, before, week=LAST)["posts"][0]
    post = next(x for x in overview(c, before, new)["posts"] if x["week"] == WEEK.isoformat())
    said = " ".join(next(k["reasons"] for k in post["checks"] if k["key"] == "words"))
    assert checks(post)["words"] == "fail" and "same line" in said and "earlier overview" in said
    post = next(x for x in ask(c, post)["posts"] if x["week"] == WEEK.isoformat())
    decide(c, "approver", post, code=409, error="PASSPORT_CHECKS_FAILED")
    body = {"brand_id": S.A, "revision": 1, "picks": [{"content_id": new["id"]}, {"content_id": before["id"], "line": "Start here when you are new."}]}
    where = f"content/posts/overview/{post['native_id']}"
    got = next(x for x in S.call(c, "maker", where, body)["posts"] if x["week"] == WEEK.isoformat())
    assert got["revision"] == 2 and got["approval"] is None and checks(got)["words"] == "open" and checks(got)["facts"] == "open"
    S.call(c, "maker", where, body, code=409, error="VERSION_CHANGED")
    S.call(c, "maker", where, {**body, "revision": 2}, code=409, error="NOTHING_CHANGED")
    S.call(c, "maker", f"content/posts/question/{post['native_id']}", poll(revision=2), code=422)
    ended = S.call(c, "approver", f"approvals/{post['approval']['approval_id']}/signoffs")
    assert ended["decision"] == "REVOKED"
    left = S.call(c, "maker", f"content/posts/{first['native_id']}/withdraw", {"brand_id": S.A, "revision": 1, "note": "Not needed."})
    assert next(x for x in left["posts"] if x["native_id"] == first["native_id"])["withdrawn"]


def test_an_overview_has_one_language(c, admin_engine):
    en, hi = public(admin_engine, "Set the limit first"), public(admin_engine, "सीमा पहले", language="hi")
    overview(c, en, hi, code=422, error="ONE_LANGUAGE")
    assert "इस सप्ताह" in overview(c, hi)["posts"][0]["body"]["text"]


def test_an_overview_leads_to_registered_pages_only(c, admin_engine):
    one = public(admin_engine, "Set the limit first", registered=False)
    post, = overview(c, one)["posts"]
    why = next(k for k in post["checks"] if k["key"] == "delivery")
    assert why["state"] == "fail" and one["link"] in " ".join(why["reasons"])  # the planning of a post would refuse it too
    S.call(c, "maker", f"content/posts/{post['native_id']}/withdraw", {"brand_id": S.A, "revision": 1, "note": "Again."})
    two = public(admin_engine, "Look every week")
    for path, purpose, more in (("start", "First steps", {}), ("video", "For videos", {"platforms": ["youtube"]}), ("rule", "Regulated", {"regulated": True}),
                                ("hindi", "Only Hindi", {"languages": ["hi"]}), ("plain", None, {})):
        register(c, f"https://shop.example/{path}", purpose, **more)
    seen = S.call(c, "maker", "content/posts", brand_id=S.A)
    assert {p["url"].rsplit("/", 1)[1] for p in seen["pages"]} == {"start", "hindi"} and seen["most_pages"] == OP.MAX_PAGES
    for bad in ("video", "rule", "hindi", "plain", "elsewhere"):
        overview(c, two, pages=[f"https://shop.example/{bad}"], code=409, error="PAGE_NOT_ALLOWED")
    got = next(x for x in overview(c, two, pages=["https://shop.example/start"], closing="More on https://other.example/x")["posts"] if not x["withdrawn"])
    assert got["pages"] == [{"url": "https://shop.example/start", "purpose": "First steps"}] and "First steps\nhttps://shop.example/start" in got["body"]["text"]
    said = " ".join(next(k["reasons"] for k in got["checks"] if k["key"] == "delivery"))
    assert checks(got)["delivery"] == "fail" and "other.example/x" in said and "shop.example" not in said  # a typed link is asked about as well
    body = {"brand_id": S.A, "revision": 1, "picks": [{"content_id": two["id"]}], "pages": ["https://shop.example/start"]}
    got = next(x for x in S.call(c, "maker", f"content/posts/overview/{got['native_id']}", body)["posts"] if not x["withdrawn"])
    assert checks(got)["delivery"] == "open"


def test_an_overview_of_a_week_long_over_cannot_go_out_and_a_title_is_there_once(c, admin_engine):
    old = public(admin_engine, "The basics", day=LAST - timedelta(days=7))
    post, = overview(c, old, week=LAST - timedelta(days=7))["posts"]
    assert checks(post)["delivery"] == "fail" and "over for too long" in " ".join(r for k in post["checks"] for r in k["reasons"])
    one, two = (public(admin_engine, "Set the limit first", message=m) for m in ("Write it down.", "Say it aloud."))
    post = next(x for x in overview(c, one, two)["posts"] if x["week"] == WEEK.isoformat())
    assert checks(post)["words"] == "fail" and "same title" in " ".join(r for k in post["checks"] for r in k["reasons"])


# ---- the question ------------------------------------------------------------------------------------------------------------
def poll(**kw):
    return {"brand_id": S.A, "question": "Which topic should come next?", "answers": ["Position size", "Spreads", "A trading journal"],
            "purpose": "Choose the topics of January.", **kw}


@pytest.mark.parametrize("kw", [{"question": "Which topic should come next"}, {"question": "Next? And then?"}, {"question": "x" * 150 + "?"},
                                {"answers": ["One"]}, {"answers": ["One", "one"]}, {"answers": ["One", "x" * 81]}, {"answers": [f"a{i}" for i in range(13)]},
                                {"question": "Obviously spreads next?"}, {"question": "Do you agree that patience wins?"}, {"question": "How much money did you lose last year?"},
                                {"question": "Are you religious?"}, {"question": "What is your bank balance?"}, {"question": "Which party do you like?"},
                                {"question": "What is your monthly income?"}, {"question": "How old are you?"}, {"question": "आपकी उम्र क्या है?"},
                                {"question": "What stops you?", "answers": ["Your health", "Time"]}])
def test_a_question_that_does_not_fit_or_asks_for_something_personal_is_not_stored(c, kw):
    S.call(c, "maker", "content/posts/question", poll(**kw), code=422, error="DOES_NOT_FIT")
    assert S.call(c, "maker", "content/posts", brand_id=S.A)["posts"] == []


@pytest.mark.parametrize("question", ["Which topic gets your vote?", "How do you protect your account?", "What is your number one question?", "Do you prefer short or long videos?"])
def test_a_plain_question_is_no_personal_one(question):
    assert OP.poll_problems({"poll_question": question, "poll_options": ["One", "Two"]}) == []


def test_the_poll_of_a_piece_asks_for_a_wish_and_a_person_looks(c, db, admin_engine):
    from brain_nexus.publishing.whatsapp import from_approved as FA

    for language, question in OP.ASK.items():
        assert OP.draft(["One", "Two", "one", " "], language) == (question, ["One", "Two"]) and OP.poll_problems({"poll_question": question, "poll_options": ["One", "Two"]}) == []
    p = S.finished(admin_engine, "Plan a week")
    n = next(v for v in S.call(c, "maker", f"content/items/{p['id']}/native", {"platform": "whatsapp", "format": "poll"})["versions"] if v["format"] == "poll")
    assert n["body"]["poll_question"] == OP.ASK["en"] and checks(n)["rules"] == checks(n)["delivery"] == "open"  # not the hook of the piece
    a = next(v for v in S.call(c, "maker", f"content/items/{p['id']}/native/{n['native_id']}/ask", {"revision": 1})["versions"] if v["format"] == "poll")
    decide(c, "approver", a, code=409, error="PASSPORT_CHECKS_OPEN", confirm=[])
    assert decide(c, "approver", a)["decision"] == "GO"
    with db.scoped(T1, S.A) as conn:
        assert FA.refusal(conn, T1, S.A, a["approval"]["approval_id"], "0" * 64, [])[0] == "POSTED_BY_HAND"


def test_a_question_for_the_youtube_community_keeps_its_limits_and_is_posted_by_hand(c, db, admin_engine):
    from brain_nexus.publishing.platforms.formats import LIMIT
    from brain_nexus.publishing.whatsapp import from_approved as FA

    place = {x["platform"]: x for x in S.call(c, "maker", "content/posts", brand_id=S.A)["poll_places"]}
    most, long = (LIMIT[("youtube", k)].value for k in ("poll_options", "poll_option"))
    assert (place["youtube"]["rules"]["most"], place["youtube"]["rules"]["answer"], place["youtube"]["several"]) == (most, long, False)
    assert place["whatsapp"]["rules"]["most"] == OP.ANSWERS[1] and [k for k, x in place.items() if x["available"]] == ["whatsapp", "youtube"]
    assert all(x["reason"] and x["rules"] is None for x in place.values() if not x["available"])
    for bad in ({"answers": [f"a{i}" for i in range(most + 1)]}, {"answers": ["One", "x" * (long + 1)]}, {"multiple": True}):
        S.call(c, "maker", "content/posts/question", poll(platform="youtube", **bad), code=422, error="DOES_NOT_FIT")
    S.call(c, "maker", "content/posts/question", poll(platform="x"), code=422)
    post, = S.call(c, "maker", "content/posts/question", poll(platform="youtube"))["posts"]
    assert (post["platform"], post["format"]) == ("youtube", "poll") and "may create a post" in " ".join(r for k in post["checks"] for r in k["reasons"])
    S.call(c, "maker", f"content/posts/question/{post['native_id']}", poll(revision=1, answers=["One", "x" * (long + 1)]), code=422, error="DOES_NOT_FIT")
    post, = S.call(c, "maker", f"content/posts/question/{post['native_id']}", poll(revision=1, answers=["One", "x" * long]))["posts"]
    post, = ask(c, post)["posts"]
    decide(c, "approver", post, code=409, error="PASSPORT_CHECKS_OPEN", confirm=["words"])  # nobody said yet that the channel may do it
    assert decide(c, "approver", post)["decision"] == "GO"
    with db.scoped(T1, S.A) as conn:
        assert FA.refusal(conn, T1, S.A, post["approval"]["approval_id"], "0" * 64, [], "video")[0] == "POSTED_BY_HAND"
    p = S.finished(admin_engine, "Plan a week")
    n = next(v for v in S.call(c, "maker", f"content/items/{p['id']}/native", {"platform": "youtube", "format": "poll"})["versions"] if v["format"] == "poll")
    assert len(n["body"]["poll_options"]) <= most and checks(n)["delivery"] == "open"


def test_a_question_is_approved_by_another_person_and_posted_by_hand(c, db, admin_engine):
    S.call(c, "maker", "content/posts/question", poll(ends_on=(WEEK - timedelta(days=9)).isoformat()), code=422, error="DAY_IS_OVER")
    end = (NOW.date() + timedelta(days=5)).isoformat()
    post, = S.call(c, "maker", "content/posts/question", poll(ends_on=end, multiple=True))["posts"]
    assert (post["poll_ends_on"], post["poll_multiple"], post["purpose"], post["body"]["poll_options"][1]) == (end, True, "Choose the topics of January.", "Spreads")
    assert checks(post)["words"] == checks(post)["delivery"] == "open" and checks(post)["rules"] == "pass"
    post, = ask(c, post)["posts"]
    decide(c, "approver", post, code=409, error="PASSPORT_CHECKS_OPEN", confirm=["words"])  # whether the channel offers polls stays open
    assert decide(c, "approver", post)["decision"] == "GO"
    with db.scoped(T1, S.A) as conn:
        assert NV.publishable(conn, T1, S.A, post["approval"]["approval_id"])["by_hand"]
        assert media_status.of_approval(conn, T1, S.A, post["approval"]["approval_id"])["origin"] == "UPLOADED"
    got, = S.call(c, "editor", f"content/posts/question/{post['native_id']}", poll(revision=1, answers=["Spreads, of course", "Size"]))["posts"]
    assert got["revision"] == 2 and any("push" in r for k in got["checks"] for r in k["reasons"])
    got, = ask(c, got)["posts"]
    decide(c, "maker", got, code=403)  # wrote the first revision


def test_the_answer_says_who_may_decide_by_the_rules_of_the_decision(c, admin_engine):
    """Also whoever wrote only an earlier revision: they are told before they try, here and in the list of approvals."""
    post, = S.call(c, "token", "content/posts/question", poll())["posts"]
    post, = S.call(c, "editor", f"content/posts/question/{post['native_id']}", poll(revision=1, question="Which topic is next?"))["posts"]
    post, = ask(c, post, who="editor")["posts"]
    aid = post["approval"]["approval_id"]
    assert post["created_by"] == post["approval"]["requested_by"] == "m45c-editor"
    for who, why in (("approver", None), ("token", "OWN_WORK"), ("editor", "ROLE"), ("maker", "ROLE")):
        got, = S.call(c, who, "content/posts", brand_id=S.A)["posts"]
        assert got["approval"]["why_not"] == why, who
        listed = {x["approval_id"]: x["why_not"] for x in S.call(c, who, "approvals", limit=100, order="newest")["items"]}
        assert listed[aid] == why, who
    assert {x["approval_id"]: x["why_not"] for x in S.call(c, "boss", "approvals", limit=100, order="newest")["items"]}[aid] is None  # a person of the whole client
    with admin_engine.connect() as x:
        row = dict(x.execute(text("SELECT * FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": aid}).mappings().one())
        assert AD._forbidden_all(x, T1, [row]) == {aid: AD.forbidden_keys(x, row, None)}
        user = x.execute(text("INSERT INTO users (issuer, subject) VALUES ('m45c-test', :s) RETURNING user_id"), {"s": uuid.uuid4().hex}).scalar_one()
        for actor, brand in (("m45c-token", S.A), ("m45c-token-2", None)):  # the first author has a second account
            x.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, created_by) VALUES"
                           " (:u, :t, :b, :a, ARRAY['sandbox_approver'], 'internal', 'm45c')"), {"u": user, "t": T1, "b": brand, "a": actor})
        for actor, why in (("m45c-token-2", "OWN_WORK"), ("m45c-approver", None)):
            p = Principal(actor_id=actor, roles=frozenset({"sandbox_approver"}), human=True, scope=Scope(tenant_id=T1, brand_id=None, property_id=None))
            assert AD.why_not_all(x, p, T1, [row]) == {aid: why}, actor
        x.rollback()
    decide(c, "token", post, code=409, error="SELF_APPROVAL")
    assert decide(c, "approver", post)["decision"] == "GO"
    got, = S.call(c, "approver", "content/posts", brand_id=S.A)["posts"]
    assert got["approval"]["why_not"] == "CLOSED"


@pytest.mark.parametrize("instead, end", [("reject", "REJECTED"), ("approve", "GO")])
def test_who_has_no_account_of_their_own_reads_it_before_they_approve_for_publication(c, instead, end):
    """The post, the list of approvals and the decision say the same; refusing it, or approving it in the rehearsal, stays possible."""
    post, = ask(c, S.call(c, "maker", "content/posts/question", poll())["posts"][0])["posts"]
    aid = post["approval"]["approval_id"]

    def said(who):
        got, = S.call(c, who, "content/posts", brand_id=S.A)["posts"]
        row, = (x for x in S.call(c, who, "approvals", limit=100, order="newest")["items"] if x["approval_id"] == aid)
        here, there = ((x["why_not"], x["why_not_publish"]) for x in (got["approval"], row))
        assert here == there, who
        return here

    assert {who: said(who) for who in ("approver", "token", "maker")} == {
        "approver": (None, None), "token": (None, "NO_ACCOUNT"), "maker": ("ROLE", "ROLE")}
    decide(c, "token", post, code=403, error="PERSONAL_ACCOUNT_REQUIRED")
    assert said("token") == (None, "NO_ACCOUNT")  # the refusal stored nothing
    assert decide(c, "token", post, decision=instead, for_publication=False)["decision"] == end
    assert said("token") == ("CLOSED", "CLOSED")


def test_a_regulated_brand_needs_the_financial_reviewer_here_too(c, admin_engine):
    p = public(admin_engine, "Set the limit first")
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE approvals SET risk_class='regulated', level='L4_qualified_human' WHERE approval_id = CAST(:a AS uuid)"), {"a": p["approval"]})
    post, = ask(c, overview(c, p)["posts"][0])["posts"]
    assert decide(c, "approver", post)["decision"] == "PENDING"
    assert decide(c, "finance", post)["decision"] == "GO"
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM approvals WHERE brand_id = :b AND risk_class = 'regulated'"), {"b": S.A})


def test_who_may_not(c, admin_engine):
    p = public(admin_engine, "Set the limit first")
    for who in ("viewer", "bot", "approver"):
        overview(c, p, who=who, code=403)
        S.call(c, who, "content/posts/question", poll(), code=403)
    S.call(c, "padmin", "content/posts/question", poll(), code=403)
    for who in ("neighbour", "stranger"):
        overview(c, p, who=who, code=404)
        S.call(c, who, "content/posts", brand_id=S.A, code=404)
    post, = overview(c, p)["posts"]
    for who in ("neighbour", "stranger"):  # the post of another brand or client is not found under the own brand either
        own = S.B2 if who == "neighbour" else S.OTHER
        S.call(c, who, f"content/posts/{post['native_id']}/ask", {"brand_id": own, "revision": 1}, code=404)
        assert S.call(c, who, "content/posts", brand_id=own)["posts"] == []
    assert S.call(c, "viewer", "content/posts", brand_id=S.A)["why_not"]
    assert len(S.call(c, "padmin", "content/posts", brand_id=S.A, tenant_id=T1)["posts"]) == 1


def test_a_row_without_a_source_is_only_such_a_post(admin_engine):
    """No ordinary version can lose its origin, and no such post can pretend to come from a piece."""
    p = S.finished(admin_engine)
    base = {"t": T1, "b": S.A, "h": "a" * 64}
    sql = ("INSERT INTO native_versions (native_id, revision, tenant_id, brand_id, content_id, content_version, source_run_id, source_sha256, platform,"
           " format, body, body_sha256, profile_ref, created_by) VALUES ('00000000-0000-4000-8000-0000000000aa', 1, :t, :b, :c, 1, CAST(:r AS uuid), :s,"
           " 'whatsapp', :f, '{}', :h, 'platform', 'x')")
    me = "nv-00000000-0000-4000-8000-0000000000aa"
    for bad in ({"c": p["id"], "r": None, "s": None, "f": "text"}, {"c": p["id"], "r": None, "s": None, "f": "poll"}, {"c": me, "r": None, "s": None, "f": "text"},
                {"c": me, "r": str(p["run"]), "s": "b" * 64, "f": "poll"}, {"c": p["id"], "r": str(p["run"]), "s": None, "f": "text"},
                {"c": p["id"], "r": str(p["run"]), "s": "b" * 64, "f": "roundup"}, {"c": p["id"], "r": str(p["run"]), "s": "b" * 64, "f": "digest"},
                {"c": p["id"], "r": None, "s": None, "f": "digest"}, {"c": me[:-1] + "b", "r": None, "s": None, "f": "poll"}):
        with pytest.raises(IntegrityError, match="native_versions_source"), admin_engine.begin() as x:
            x.execute(text(sql), {**base, **bad})
