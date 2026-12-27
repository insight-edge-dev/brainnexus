"""What a piece asks for, where a channel was found, where a page may stand and what a rate is made of (Mission 45, C013, C043, C044, C048,
C100, G46-10, T047), over the API and the throwaway database. The pieces are rows; nothing is looked up or posted."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.publishing import destinations as D
from brain_nexus.publishing import measured_link as ML
from brain_nexus.publishing.registries.growth import discovery_subject
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m45_conversions import B, B2, PAGE, H, entry, event, http, journey, piece, send  # noqa: F401 (fixture http)

OTHER, RULED = "https://shop.example/new-course", "https://shop.example/broker"


def said(**kw):
    return {"purpose": "resource", "need": "a simple way to start", "step": "read the free lesson", "words": "Read the free lesson", "where": "text",
            "destination": None, "notice": None, **kw}


@pytest.fixture(scope="module")
def world(http, admin_engine):  # noqa: F811
    entry(http, "destination", PAGE, {"regulated": False})
    entry(http, "destination", RULED, {"regulated": True})
    entry(http, "consent", "website-visitors", {"basis": "consent banner", "purpose": "measuring results"})
    entry(http, "callback_source", "shop-site", {"provider": "own-website", "provider_account": "shop.example", "destination": PAGE, "key_ref": "BN_CALLBACK_KEY_M45_TEST"})
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM brain_executions WHERE actor_id = 'm45-steps'"))


def made(admin_engine, *, fmt="whatsapp", brand=B, approval=None, language="en"):
    eid = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
            " temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, 'm45-steps', 'c', :k, :h, :k, 'W12', 'RUNNING',"
            " CAST(:o AS jsonb), CAST(:r AS jsonb))"),
            {"e": eid, "t": T1, "b": brand, "k": f"m45-steps-{eid}", "h": "0" * 64, "o": json.dumps({"kind": "production_run_b9c", "pipeline": fmt, "topic": "x", "language": language}),
             "r": json.dumps({"state": {"title": f"Piece {eid}", "approval_id": str(approval or uuid.uuid4()), "script": {"closing": "Save this for later."}}})})
    return f"pr-{eid}"


def steps(http, name="ed"):  # noqa: F811
    r = http.get("/sandbox/v1/next-steps", headers=H(name))
    assert r.status_code == 200, r.text
    return r.json()


def of(http, cid):  # noqa: F811
    return next(x for x in steps(http)["pieces"] if x["content_id"] == cid)


def wrong(http, registry, subject, value, code):  # noqa: F811
    got = entry(http, registry, subject, value, code=409 if code != "VALIDATION_FAILED" else 422)
    assert got["error_code"] == code, got
    return got["message"]


# ---- the purpose and the next step of a piece ----------------------------------------------------------------------------------
def test_a_piece_that_only_informs_asks_for_nothing(http, world, admin_engine):  # noqa: F811
    p = made(admin_engine)
    assert of(http, p)["entry"] is None and of(http, p)["figures"] is None and of(http, p)["says"] == "Save this for later."  # not measured is not 0
    for extra in ({"step": "read more on the page"}, {"words": "Read more"}, {"destination": PAGE}, {"notice": "Partner page"}):
        wrong(http, "next_step", p, {"purpose": "none", "need": "to know the rule", **extra}, "VALIDATION_FAILED")
    entry(http, "next_step", p, {"purpose": "none", "need": "to know the rule"})
    e = of(http, p)["entry"]
    assert (e["status"], e["value"]["purpose"], e["value"]["words"], e["value"]["destination"]) == ("ACTIVE", "none", None, None)


def test_every_refusal_of_a_next_step(http, world, admin_engine):  # noqa: F811
    p, v = made(admin_engine), made(admin_engine, fmt="shorts")
    for bad in ({"purpose": "sell"}, {"need": "x"}, {"step": ""}, {"words": None}, {"where": "banner"}, {"destination": "http://shop.example/course"},
                {"words": "Hurry, last chance to join"}, {"step": "get guaranteed profit now"}, {"words": "जल्दी करें और जुड़ें"}, {"colour": "red"}):
        wrong(http, "next_step", p, said(**bad), "VALIDATION_FAILED")
    wrong(http, "next_step", "my piece", said(), "VALIDATION_FAILED")
    wrong(http, "next_step", f"pr-{uuid.uuid4()}", said(), "PIECE_NOT_FOUND")
    wrong(http, "next_step", made(admin_engine, brand=B2), said(), "PIECE_NOT_FOUND")  # a piece of another brand does not exist here
    wrong(http, "next_step", p, said(where="description"), "PLACE_NOT_POSSIBLE")
    wrong(http, "next_step", v, said(where="spoken", destination=PAGE), "PLACE_NOT_POSSIBLE")
    wrong(http, "next_step", p, said(destination="https://elsewhere.example/x"), D.NOT_REGISTERED)
    wrong(http, "next_step", p, said(destination=RULED), "NOTICE_MISSING")
    entry(http, "next_step", p, said(destination=RULED, notice="Paid partner. Trading can lose money."))
    entry(http, "next_step", v, said(where="spoken"))


def test_one_person_alone_changes_nothing_and_the_page_is_asked_again(http, world, admin_engine):  # noqa: F811
    p, page = made(admin_engine), f"https://shop.example/{uuid.uuid4().hex}"
    entry(http, "destination", page, {"regulated": False})
    e = entry(http, "next_step", p, said(destination=page), approve=False)
    assert of(http, p)["entry"]["status"] == "PENDING_REVIEW" and all(g["purpose"] != "comparison" for g in steps(http)["groups"])
    url = f"/sandbox/v1/registries/next_step/entries/{e['entry_id']}/review"
    assert http.post(url, headers=H("ed"), json={"decision": "approve"}).status_code == 403
    entry(http, "destination", page, action="REVOKE")
    r = http.post(url, headers=H("ap"), json={"decision": "approve"})
    assert (r.status_code, r.json()["error_code"]) == (409, D.NOT_REGISTERED)


def test_purposes_are_compared_by_counted_results_only(http, world, admin_engine):  # noqa: F811
    aid, job = uuid.uuid4(), piece(admin_engine, real=True)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, author_id, approver_human, risk_class, level, decision, source,"
                       " synthetic, expires_at) VALUES (:a, :t, :b, 'test', 'author', true, 'standard', 'L3', 'GO', 'TEST', false, now() + interval '1 day')"),
                  {"a": aid, "t": T1, "b": B})
        c.execute(text("UPDATE publication_jobs SET approval_id=:a WHERE job_id=:j"), {"a": aid, "j": job})
    p, name = made(admin_engine, approval=aid), f"steps-{uuid.uuid4().hex[:8]}"
    entry(http, "journey", name, journey(job))
    entry(http, "next_step", p, said(purpose="registration", destination=PAGE))
    one, two = event(name), event(name)
    for x in (one, two, event(name, v=one["visit"], kind="conversion")):
        assert send(http, x).status_code == 200
    assert of(http, p)["figures"] == [{"how": "reported", "clicks": 2, "results": 1}, {"how": "by_hand", "clicks": 0, "results": 0}]
    g = next(g for g in steps(http)["groups"] if g["purpose"] == "registration")
    assert (g["pieces"], g["measured"], g["figures"][0]) == (1, 1, {"how": "reported", "clicks": 2, "results": 1})
    entry(http, "next_step", p, action="REVOKE")
    assert of(http, p)["entry"] is None and not [g for g in steps(http)["groups"] if g["purpose"] == "registration"]


def test_who_may_read_and_write(http, world, admin_engine):  # noqa: F811
    p = made(admin_engine)
    assert p not in {x["content_id"] for x in steps(http, "ed2")["pieces"]}  # another brand of the same client
    assert http.get(f"/sandbox/v1/next-steps?brand_id={B2}", headers=H("ed")).status_code == 403
    assert http.get("/sandbox/v1/next-steps").status_code == 401 and http.get("/sandbox/v1/next-steps", headers=H("client")).status_code == 403
    for who in ("bot", "ap", "client"):
        assert http.post("/sandbox/v1/registries/next_step/entries", headers=H(who), json={"subject_key": p, "value": said()}).status_code == 403


# ---- where a channel was found ---------------------------------------------------------------------------------------------------
def look(account, **kw):
    v = {"account_id": account, "place": "Channel directory", "words": "Budget tips", "locale": "en-IN", "found": True, "position": 7,
         "seen_on": date.today().isoformat(), **kw}
    return discovery_subject(v["account_id"], v["place"], v["words"], v["locale"]), v


def test_a_look_is_a_dated_note_and_no_rank(http, world, admin_engine):  # noqa: F811
    with admin_engine.connect() as c:
        acc = c.execute(text("SELECT account_id FROM publication_jobs WHERE job_id=:j"), {"j": piece(admin_engine, real=True)}).scalar_one()
        far = c.execute(text("SELECT account_id FROM publication_jobs WHERE job_id=:j"), {"j": piece(admin_engine, real=True, brand=B2)}).scalar_one()
    for bad in ({"locale": "English"}, {"found": None}, {"found": False}, {"position": 0}, {"position": 2.5}, {"position": True}, {"seen_on": "yesterday"},
                {"seen_on": (date.today() + timedelta(days=3)).isoformat()}, {"seen_on": (date.today() - timedelta(days=60)).isoformat()}, {"rank": 1}):
        wrong(http, "discovery", *look(acc, **bad), "VALIDATION_FAILED")
    wrong(http, "discovery", "something else", look(acc)[1], "VALIDATION_FAILED")
    wrong(http, "discovery", *look(far), "ACCOUNT_NOT_FOUND")
    first = entry(http, "discovery", *look(acc))
    assert first["value"]["position"] == 7 and "rank" not in json.dumps(first["value"])
    entry(http, "discovery", *look(acc, found=False, position=None))
    rows = [x for x in http.get("/sandbox/v1/registries/discovery/entries", headers=H("ed")).json()["items"] if x["value"].get("account_id") == acc]
    assert [(x["value"]["found"], x["status"]) for x in rows] == [(False, "ACTIVE"), (True, "SUPERSEDED")]  # the earlier look stays readable


# ---- a page has its places, its languages and its replacement --------------------------------------------------------------------------
def test_a_page_stands_only_where_it_was_approved(http, world, db):  # noqa: F811
    page = f"https://shop.example/{uuid.uuid4().hex}"
    for bad in ({"languages": "en"}, {"languages": ["english"]}, {"platforms": ["instagram"]}, {"replacement": "http://x.example"}, {"replacement": page}):
        wrong(http, "destination", page, {"regulated": False, **bad}, "VALIDATION_FAILED")
    entry(http, "destination", page, {"regulated": False, "languages": ["hi"], "platforms": ["whatsapp"]})
    with db.scoped(T1, B) as conn:
        assert "WhatsApp only" in D.misplaced(conn, T1, B, "youtube", [page])
        assert "texts in hi only" in D.misplaced(conn, T1, B, "whatsapp", [page], "en")
        assert D.misplaced(conn, T1, B, "whatsapp", [f"{page}?utm_source=x"], "hi") is None and D.misplaced(conn, T1, B, "youtube", [PAGE], "en") is None


def test_a_page_that_takes_the_place_is_approved_itself_and_never_exchanged(http, world, db, admin_engine):  # noqa: F811
    old = f"https://shop.example/{uuid.uuid4().hex}"
    wrong(http, "destination", old, {"regulated": False, "replacement": OTHER}, D.NOT_REGISTERED)
    entry(http, "destination", OTHER, {"regulated": False})
    entry(http, "destination", old, {"regulated": False, "replacement": OTHER})
    entry(http, "destination", old, action="REVOKE")
    with db.scoped(T1, B) as conn:
        assert D.unregistered(conn, T1, B, [old]) == [old] and D.replacement(conn, T1, B, [old]) == {old: OTHER}
        assert OTHER in D.sentence([old], D.replacement(conn, T1, B, [old])) and "new version" in D.sentence([old], {old: OTHER})
    entry(http, "destination", OTHER, action="REVOKE")
    with db.scoped(T1, B) as conn:
        assert D.replacement(conn, T1, B, [old]) == {}  # a page that was withdrawn itself is offered to nobody


def test_the_link_of_a_text_leads_to_a_page_of_its_language_and_platform(http, admin_engine, db):  # noqa: F811
    page = f"https://shop.example/{uuid.uuid4().hex}"
    with admin_engine.begin() as c:  # pages that another test file of the same run left behind for this brand
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry = 'destination' AND brand_id = :b)"), {"b": B2})
        c.execute(text("DELETE FROM registry_entries WHERE registry = 'destination' AND brand_id = :b"), {"b": B2})
    entry(http, "destination", page, {"regulated": False, "languages": ["hi"], "platforms": ["whatsapp"]}, brand="2")
    with db.scoped(T1, B2) as conn:
        def choose(platform, language):
            return ML.choose(conn, T1, B2, platform=platform, topic="Budget", piece=str(uuid.uuid4()), language=language)
        assert choose("whatsapp", "hi")["page"] == page
        assert choose("whatsapp", "en")["code"] == choose("youtube", "hi")["code"] == "OTHER_PLACE"


# ---- what a figure is made of -----------------------------------------------------------------------------------------------------
def test_a_rate_names_both_parts(http, world):  # noqa: F811
    v = {"label": "Click rate", "counts": "How often the cover was clicked when it was shown", "source_url": "https://support.google.com/youtube/answer/x"}
    rate, plain = "youtube:thumbnail_impressions_ctr", "youtube:views"
    wrong(http, "metric", rate, v, "VALIDATION_FAILED")
    wrong(http, "metric", rate, {**v, "numerator": "clicks"}, "VALIDATION_FAILED")
    wrong(http, "metric", plain, {**v, "numerator": "views", "denominator": "days"}, "VALIDATION_FAILED")
    got = entry(http, "metric", rate, {**v, "numerator": "clicks on the cover", "denominator": "times the cover was shown", "refresh": "once a day",
                                       "split_by": "country, traffic source", "permission": "read access to YouTube Analytics"})["value"]
    assert (got["unit"], got["numerator"], got["denominator"], got["refresh"]) == ("ratio", "clicks on the cover", "times the cover was shown", "once a day")
    assert "denominator" not in entry(http, "metric", plain, v)["value"]
