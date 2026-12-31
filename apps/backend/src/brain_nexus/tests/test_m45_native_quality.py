"""Mission 45: native versions (T08) and the judgement of people (T12), over the API (throwaway database)."""

from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.native_versions import FORMATS, Settings, adapt, wrong_words
from brain_nexus.core.quality_calibration import summary
from brain_nexus.publishing.platforms import hashtags
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1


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
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%'"))


SRC = {"title": "Three steps", "hook": "What first?", "key_message": "Calm.", "points": [{"heading": "One", "text": "Write it down. " * 20}],
       "closing": "Again.", "notice": "For education only.", "ai": "Made with AI.", "language": "en", "sample": False}


def test_the_words_follow_the_platform_and_the_brand():
    wa = adapt(FORMATS[("whatsapp", "text")], SRC, Settings(footer="Ask us."), "Watch: https://x.example/1")
    assert wa["text"].startswith("*Three steps*") and wa["text"].endswith("For education only.\n\nMade with AI.") and "Ask us." in wa["text"]
    short = adapt(FORMATS[("whatsapp", "text")], SRC, Settings(max_text=200, bold_title=False), None)["text"]
    assert short.startswith("Three steps") and "Write it down" not in short and "• One" in short and "Made with AI." in short
    yt = adapt(FORMATS[("youtube", "short")], SRC, Settings(tags=["#forex", "forex", "risk"]), None)
    assert yt["title"] == "Three steps" and yt["tags"] == ["forex", "risk"] and not yt["text"]
    assert wrong_words("youtube", {"title": "a" * 101, "description": "<b>"}) == [
        "The title has 101 characters; at most 100 are allowed.", "The text under the video contains < or >, which is not allowed."]
    assert wrong_words("whatsapp", {"text": "a" * 9000}) == []  # no verified limit: none is invented


@pytest.mark.parametrize("said", ["These hashtags bring more reach.", "#forex gets you views fast.", "Go viral with these hashtags!", "More followers thanks to #trading.",
                                  "Use a hashtag: it boosts your visibility.", "हैशटैग से रीच बढ़ती है।"])
def test_nobody_says_that_a_hashtag_brings_reach(said):
    from brain_nexus.agents.central_brain.editorial_rules import BrandVoice, check_copy

    for platform, field in (("youtube", "description"), ("whatsapp", "text")):
        (why,) = wrong_words(platform, {field: f"Write the limit down. {said}", "title": "Limits"})
        assert "brings reach" in why
    assert "format.hashtag_promise" in {f.rule for f in check_copy(said, BrandVoice(), "youtube_short", title="Limits")}


@pytest.mark.parametrize("said", ["Hashtags do not bring reach.", "Reach your goal step by step. #forex", "A plan gives you a clear view. #trading", "#trading and #risk",
                                  "More views on the market follow tomorrow.", "#risk makes the audience think."])
def test_other_sentences_with_a_hashtag_are_fine(said):
    assert wrong_words("whatsapp", {"text": said}) == []


def test_repeated_hashtags_are_cleaned_when_words_are_saved(c, admin_engine):
    assert hashtags.once(["#Forex", "forex", " risk ", "#", "RISK", "plan"]) == ["Forex", "risk", "plan"]
    assert hashtags.without_repeats("Plan first. #Forex #risk #forex\n#FOREX #plan") == "Plan first. #Forex #risk\n#plan"
    assert hashtags.without_repeats("See https://a.example/#one and #one, #one.") == "See https://a.example/#one and #one,."
    p = S.finished(admin_engine, "Weekly review", pipeline="shorts")
    (n,) = native(c, p, body={"platform": "youtube", "format": "short"})["versions"]
    (n,) = native(c, p, path=f"/{n['native_id']}/edit", body={"revision": 1, "body": {
        "description": n["body"]["description"] + "\n\n#forex #Forex #viral #forex", "tags": ["forex", "#Forex", "risk"]}})["versions"]
    assert n["body"]["description"].endswith("#forex #viral") and n["body"]["tags"] == ["forex", "risk"]
    native(c, p, path=f"/{n['native_id']}/edit", body={"revision": 2, "body": {"description": "These hashtags bring more reach."}}, code=422, error="DOES_NOT_FIT")


def native(c, p, who="maker", path="", body=None, **kw):
    return S.call(c, who, f"content/items/{p['id']}/native{path}", body, **kw)


def test_a_version_that_speaks_is_listened_to_and_a_still_picture_is_not(c, admin_engine):
    p = S.finished(admin_engine, "Weekly review", pipeline="shorts", voice=True)
    for fmt, state in (("video", "open"), ("image", "pass"), ("text", "pass")):
        n = next(v for v in native(c, p, body={"platform": "whatsapp", "format": fmt})["versions"] if v["format"] == fmt)
        assert {k["key"]: k["state"] for k in n["checks"]}["picture"] == state, fmt


def test_a_version_for_another_platform_has_its_own_words_approval_and_passport(c, db, admin_engine):
    p = S.finished(admin_engine, "Weekly review", pipeline="shorts")
    v = native(c, p)
    can = {f["format"]: f for f in v["formats"]}
    assert can["video"]["available"] and can["short"]["available"] and not can["long_video"]["available"]
    assert can["long_video"]["reason"] == "This piece has no wide video." and {x["platform"] for x in v["off"]} >= {"instagram", "website", "x"}
    assert {x["platform"] for x in v["formats"]} == {"whatsapp", "youtube", "telegram", "facebook"}  # the last two since Mission 48
    native(c, p, body={"platform": "instagram", "format": "reel"}, code=409, error="PLATFORM_OFF")
    native(c, p, body={"platform": "youtube", "format": "long_video"}, code=409, error="FORMAT_NOT_POSSIBLE")
    (n,) = native(c, p, body={"platform": "whatsapp", "format": "video"})["versions"]
    assert n["files"]["media"] == [p["main"]] and n["body"]["text"].startswith("*Weekly review*") and {x["state"] for x in n["checks"]} == {"pass"}
    native(c, p, body={"platform": "whatsapp", "format": "video"}, code=409, error="VERSION_EXISTS")
    path = f"/{n['native_id']}"
    native(c, p, path=path + "/ask", body={"revision": 2}, code=409, error="VERSION_CHANGED")
    n = native(c, p, path=path + "/ask", body={"revision": 1})["versions"][0]
    a = n["approval"]
    decide = {"decision": "approve", "asset_hash": a["asset_hash"], "content_version": 1, "for_publication": True}
    S.call(c, "token", f"approvals/{a['approval_id']}/decision", decide, code=403)  # a shared token is no person
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision", {**decide, "passport_sha256": "0" * 64}, code=409, error="CONTENT_CHANGED")
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision", {**decide, "passport_sha256": n["passport_sha256"]})
    with db.scoped(T1, S.A) as conn:
        assert AD.publish_authorization(conn, AD.load(conn, a["approval_id"]), a["asset_hash"]) is None
    (mine,) = [x for x in S.call(c, "approver", "approvals", limit="100", order="newest")["items"] if x["approval_id"] == a["approval_id"]]
    assert (mine["display_title"], mine["group"], mine["about"]["content_id"]) == ("WhatsApp update with a video: Weekly review", "content", p["id"])
    n = native(c, p)["versions"][0]
    assert (n["approval"]["decision"], n["approval"]["for_publication"], n["changed_after_approval"]) == ("GO", True, False)
    # an edit is a new revision; the approval of the old words is over
    n2 = native(c, p, "editor", path + "/edit", {"revision": 1, "body": {"text": n["body"]["text"].replace("every week", "every day")}})["versions"][0]
    assert (n2["revision"], n2["approval"]) == (2, None) and next(x for x in n2["checks"] if x["key"] == "facts")["state"] == "open"
    with db.scoped(T1, S.A) as conn:
        assert AD.publish_authorization(conn, AD.load(conn, a["approval_id"]), a["asset_hash"]) == "APPROVAL_NOT_GO"


def test_the_writer_never_approves_and_missing_notices_block(c, admin_engine):
    p = S.finished(admin_engine, "Daily review")
    (n,) = native(c, p, body={"platform": "whatsapp", "format": "text"})["versions"]
    path = f"/{n['native_id']}"
    native(c, p, path=path + "/edit", body={"revision": 1, "body": {"text": n["body"]["text"]}}, code=409, error="NOTHING_CHANGED")
    native(c, p, path=path + "/edit", body={"revision": 1, "body": {"text": ""}}, code=422, error="DOES_NOT_FIT")
    n = native(c, p, path=path + "/edit", body={"revision": 1, "body": {"text": "Only my own words."}})["versions"][0]
    rules = next(x for x in n["checks"] if x["key"] == "rules")
    assert rules["state"] == "fail" and len(rules["reasons"]) == 2
    a = native(c, p, path=path + "/ask", body={"revision": 2})["versions"][0]["approval"]
    native(c, p, path=path + "/ask", body={"revision": 2}, code=409, error="ALREADY_ASKED")
    card = S.call(c, "approver", f"work/decisions/{a['approval_id']}")  # a request of its own, never shown as the one of the piece
    can = {o["key"]: o for o in card["options"]}
    assert (card["state"], card["content_id"], set(can)) == ("open", None, {"approve", "reject", "wait"})
    assert can["reject"]["allowed"] and not can["approve"]["allowed"] and "page of the piece" in can["approve"]["reason"]
    assert card["evidence"][0]["link"] == f"/content/{p['id']}?tab=platforms"
    body = {"decision": "approve", "asset_hash": a["asset_hash"], "for_publication": True}
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision", body, code=409, error="PASSPORT_CHECKS_FAILED")
    v = native(c, p, path=path + "/withdraw", body={"revision": 2, "note": "not needed any more"})["versions"][0]
    assert v["withdrawn"] and v["revision"] == 3
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision", {**body, "for_publication": False}, code=409, error="APPROVAL_REVOKED")


def test_settings_of_a_brand_and_a_property(c, admin_engine):
    p, q = S.finished(admin_engine, "Monthly review"), S.finished(admin_engine, "Yearly review", prop=S.PROP2)
    path = f"content/items/{p['id']}/native-settings"
    S.call(c, "maker", path, {"platform": "whatsapp", "format": "text", "settings": {"max_title": 5000}}, code=422, error="VALIDATION_FAILED")
    S.call(c, "maker", path, {"platform": "whatsapp", "format": "text", "settings": {"colour": "red"}}, code=422, error="VALIDATION_FAILED")
    S.call(c, "maker", path, {"platform": "instagram", "format": "text", "settings": {}}, code=409, error="PLATFORM_OFF")
    for who, code in (("viewer", 403), ("approver", 403), ("neighbour", 404), ("stranger", 404)):
        S.call(c, who, path, {"platform": "whatsapp", "format": "text", "settings": {}}, code=code)
    S.call(c, "maker", path, {"platform": "whatsapp", "format": "text", "settings": {"footer": "All of us."}, "whole_brand": True})
    S.call(c, "mate", path, {"platform": "whatsapp", "format": "text", "settings": {"footer": "From one page."}, "whole_brand": True}, code=403, error="SCOPE_DENIED")
    S.call(c, "mate", path, {"platform": "whatsapp", "format": "text", "settings": {"footer": "Only here."}})  # limited to this property
    a = native(c, p, body={"platform": "whatsapp", "format": "text"})["versions"][0]
    b = native(c, q, body={"platform": "whatsapp", "format": "text"})["versions"][0]
    assert "Only here." in a["body"]["text"] and a["settings_from"] == "property:v1" and "All of us." in b["body"]["text"] and b["settings_from"] == "brand:v1"


def test_a_version_whose_approval_names_no_property_belongs_to_the_property_of_its_piece(c, admin_engine):
    """Mission 46: the approval of a version takes over that of the piece. When that one names no property, the version says it, or its run."""
    versions = {}
    for k, prop in (("mine", S.PROP), ("mine by run", S.PROP), ("other", S.PROP2), ("other by run", S.PROP2), ("whole brand", None)):
        p = S.finished(admin_engine, k.title(), prop=prop)
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("UPDATE approvals SET property_id = NULL WHERE approval_id::text = :a"), {"a": p["approval"]})
        n = native(c, p, body={"platform": "whatsapp", "format": "text"})["versions"][0]
        a = native(c, p, path=f"/{n['native_id']}/ask", body={"revision": 1})["versions"][0]["approval"]
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            if "run" in k:
                x.execute(text("UPDATE native_versions SET property_id = NULL WHERE native_id::text = :n"), {"n": n["native_id"].removeprefix("nv-")})
            row = x.execute(text("SELECT a.property_id, n.property_id FROM approvals a JOIN native_versions n ON a.subject_ref = 'native' || chr(58) || n.native_id || chr(58) || n.revision"
                                 " WHERE a.approval_id::text = :a"), {"a": a["approval_id"]}).one()
        assert tuple(row) == (None, None if "run" in k else prop), k
        versions[k] = (p, a)
    listed = {x["approval_id"]: x["why_not"] for x in S.call(c, "checker", "approvals", limit=100, order="newest")["items"]}
    for k, (p, a) in versions.items():
        why = None if k.startswith("mine") else "OTHER_PROPERTY"
        assert listed[a["approval_id"]] == why, k
        if not k.startswith("other"):  # a piece of another property is not shown to them at all
            assert native(c, p, who="checker")["versions"][0]["approval"]["why_not"] == why, k
        assert native(c, p, who="approver")["versions"][0]["approval"]["why_not"] is None
        card = {o["key"]: o for o in S.call(c, "checker", f"work/decisions/{a['approval_id']}")["options"]}
        assert card["reject"]["allowed"] is (why is None), k
        say = lambda who, what, **kw: S.call(c, who, f"approvals/{a['approval_id']}/decision", {"decision": what, "asset_hash": a["asset_hash"]}, **kw)  # noqa: E731, B023
        if why:
            assert "whole brand decides" in card["reject"]["reason"]
            for what in ("approve", "reject"):
                say("checker", what, code=403, error="SCOPE_DENIED")
            assert native(c, p)["versions"][0]["approval"]["decision"] == "PENDING"
        assert say("approver" if why else "checker", "reject")["decision"] == "REJECTED", k


def test_only_people_who_may_decide_an_open_approval_are_counted(c, admin_engine):
    """Mission 46: somebody limited to another property is not one of those who can decide."""
    def told():
        with admin_engine.begin() as x:  # the pieces were written past the triggers: name them to the list of pieces
            x.execute(text("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT tenant_id, 'run', execution_id::text FROM brain_executions"
                           " WHERE tenant_id = :t AND idempotency_key LIKE 'm45c-%'"), {"t": T1})
        home = S.call(c, "maker", "command-overview", days=7)["deciding"]
        # the first page, a page with one line, the last one and another tab: the number is about all open ones, not about what is shown
        small = S.call(c, "approver", "approvals", limit=1)
        pages = [S.call(c, "approver", "approvals", limit=100), small, S.call(c, "approver", "approvals", limit=1, order="newest"),
                 S.call(c, "approver", "approvals", limit=100, decision="REJECTED")]
        if small["next_cursor"]:
            pages.append(S.call(c, "approver", "approvals", limit=1, cursor=small["next_cursor"]))
        assert {x["deciding"]["people"] for x in pages} == {home["people"]}
        assert all(x["deciding"]["may_decide"] for x in pages) and not home["may_decide"]  # also for somebody who decides nothing
        return home["people"]

    def ends(when: str, *only: str) -> None:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text(f"UPDATE approvals SET expires_at = {when} WHERE brand_id = :b AND decision = 'PENDING' AND (:all OR approval_id::text = ANY(:a))"),
                      {"b": S.A, "all": not only, "a": list(only)})

    who = {"m45q-whole": None, "m45q-one": S.PROP, "m45q-two": S.PROP2}
    ends("now() - interval '1 hour'")  # what other tests left behind waits for nobody: an expired request cannot be decided
    first = S.finished(admin_engine, "Set the limit first")
    before = told()
    with admin_engine.begin() as x:
        for a, prop in who.items():
            x.execute(text("WITH u AS (INSERT INTO users (issuer, subject) VALUES ('https://m45q.example', :a) RETURNING user_id) INSERT INTO tenant_memberships"
                           " (user_id, tenant_id, brand_id, property_id, actor_id, roles, kind, human, created_by) SELECT user_id, :t, :b, :p, :a,"
                           " ARRAY['sandbox_approver'], 'internal', true, 'm45q' FROM u"), {"a": a, "t": T1, "b": S.A, "p": prop})
    try:
        offered = lambda p: {y["actor_id"] for y in S.call(c, "approver", f"work/decisions/{p['approval']}")["owner"]["people"]} & set(who)  # noqa: E731
        assert told() == before + 2 and offered(first) == {"m45q-whole", "m45q-one"}
        second = S.finished(admin_engine, "Another page", prop=S.PROP2)
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("UPDATE approvals SET property_id = NULL WHERE approval_id::text = :a"), {"a": second["approval"]})  # its run says it
        assert told() == before + 3 and offered(second) == {"m45q-whole", "m45q-two"}
        ends("now() - interval '1 minute'", second["approval"])
        assert told() == before + 2  # expired: the person of the other property has nothing to decide
        ends("NULL", second["approval"])
        with admin_engine.begin() as x:  # its work stopped: it can still be decided, and both pages count it
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("UPDATE brain_executions SET status = 'HELD' WHERE execution_id = :e"), {"e": second["run"]})
        assert told() == before + 3
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("UPDATE brain_executions SET status = 'RUNNING' WHERE execution_id = :e"), {"e": second["run"]})
            x.execute(text("INSERT INTO piece_takeovers (tenant_id, brand_id, content_id, fence, active, holder, taken_by, reason, taken_at, production_run_id,"
                           " approval_id) VALUES (:t, :b, :c, 1, true, 'm45c-maker', 'm45c-maker', 'read again', now(), :e, CAST(:a AS uuid))"),
                      {"t": T1, "b": S.A, "c": second["id"], "e": second["run"], "a": second["approval"]})
        assert told() == before + 2  # taken over: nobody decides until it is handed back
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM piece_takeovers WHERE content_id = :c"), {"c": second["id"]})
        assert told() == before + 3
        S.approve(c, "approver", first)
        assert told() == before + 2
        S.approve(c, "approver", second)
        third = S.finished(admin_engine, "All of us", prop=None)
        assert told() == before + 1 and offered(third) == {"m45q-whole"}
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM tenant_memberships WHERE created_by = 'm45q'"))
            x.execute(text("DELETE FROM users WHERE issuer = 'https://m45q.example'"))


def test_a_job_takes_exactly_the_approved_words_of_the_version(c, db, admin_engine):
    """COV-02, first part of the chain: wrong order, words, file and version are refused by the check every plan and release asks."""
    from brain_nexus.publishing.whatsapp import from_approved as FA

    p = S.finished(admin_engine, "Session times", pipeline="shorts")
    (n,) = native(c, p, body={"platform": "whatsapp", "format": "video"})["versions"]
    path = f"/{n['native_id']}"
    a = native(c, p, path=path + "/ask", body={"revision": 1})["versions"][0]["approval"]

    def why(words=n["body"]["text"], files=(p["main"],), approval=a["approval_id"]):
        with db.scoped(T1, S.A) as conn:
            r = FA.refusal(conn, T1, S.A, approval, hashlib.sha256(words.encode()).hexdigest(), list(files))
        return r and r[0]
    assert why() is not None  # asked, but not approved yet
    S.call(c, "approver", f"approvals/{a['approval_id']}/decision",
           {"decision": "approve", "asset_hash": a["asset_hash"], "content_version": 1, "for_publication": True, "passport_sha256": n["passport_sha256"]})
    assert why() is None
    assert why(words=n["body"]["text"] + " now") == "CONTENT_CHANGED" and why(files=("0" * 64,)) == "CONTENT_CHANGED" and why(files=()) == "CONTENT_CHANGED"
    assert why(approval=p["approval"]) == "CONTENT_CHANGED"  # the approval of the piece is not that of its version
    native(c, p, "editor", path + "/edit", {"revision": 1, "body": {"text": n["body"]["text"].replace("every week", "every day")}})
    assert why() is not None  # the approval of the old words is over


# ---- quality ---------------------------------------------------------------------------------------------------------------------------
def test_figures_are_never_made_up():
    assert summary([], ["a"]) == {"raters": 0, "means": {"a": None}, "use_it": None, "promise_kept": None, "agreement": None}
    one = {"scores": {"a": 4, "b": 2}, "use_it": True, "promise_kept": True}
    assert summary([one], ["a", "b"])["agreement"] is None  # one person cannot agree with anybody
    got = summary([one, {"scores": {"a": 1, "b": 3}, "use_it": False, "promise_kept": True}], ["a", "b"])
    assert got["means"] == {"a": 2.5, "b": 2.5} and got["agreement"] == {"within_one_point": 0.5, "average_distance": 2.0, "compared": 2}


def quality(c, who="maker", path="calibration", body=None, **kw):
    return S.call(c, who, f"quality/{path}", {"brand_id": S.A, **body} if body is not None else None, **({} if body is not None else {"brand_id": S.A}), **kw)


def adopt(c):
    v = quality(c)
    t = next(x for x in v["types"] if x["content_type"] == "static")
    return quality(c, "maker", "rubrics", {"content_type": "static", "criteria": t["proposal"]})


def rating(x, value=4):
    return {"content_id": x["content_id"], "piece_sha256": x["piece_sha256"], "scores": {}, "promise_kept": True, "use_it": True} | {
        "scores": {k: value for k in ("promise", "clear", "useful", "own_voice", "look")}}


def test_people_rate_blind_and_only_people(c, admin_engine):
    p = S.finished(admin_engine, "Candle patterns")
    v = quality(c, "approver")
    assert v["to_rate"] == [] and next(x for x in v["types"] if x["content_type"] == "static")["rubric"] is None  # nothing applies by itself
    adopt(c)
    (x,) = quality(c, "approver")["to_rate"]
    assert set(x) == {"content_id", "content_type", "title", "text", "files", "practice", "piece_sha256"}  # no score, no author, no other opinion
    assert quality(c, "maker")["to_rate"] == []
    quality(c, "maker", "ratings", rating(x), code=409, error="OWN_PIECE")
    quality(c, "token", "ratings", rating(x), code=403, error="SIGNED_IN_PERSON_REQUIRED")
    for who, code in (("bot", 403), ("viewer", 403), ("padmin", 403), ("neighbour", 404), ("stranger", 404)):
        quality(c, who, "ratings", rating(x), code=code)
    quality(c, "approver", "ratings", {**rating(x), "piece_sha256": "0" * 64}, code=409, error="CONTENT_CHANGED")
    quality(c, "approver", "ratings", {**rating(x), "scores": {"clear": 4}}, code=422, error="SCORES_MISSING")
    quality(c, "approver", "ratings", rating(x, 6), code=422, error="SCORES_MISSING")
    v = quality(c, "approver", "ratings", rating(x, 5))
    assert v["to_rate"] == [] and v["results"][0]["raters"] == 1 and v["results"][0]["agreement"] is None
    quality(c, "approver", "ratings", rating(x, 4), code=409, error="ALREADY_RATED")
    assert quality(c, "second")["results"] == []  # who has not rated does not see what others gave
    v = quality(c, "second", "ratings", rating(x, 3))
    assert v["results"][0]["means"]["clear"] == 4 and v["results"][0]["agreement"]["within_one_point"] == 0
    assert p["id"] == v["results"][0]["content_id"]


def test_a_limit_is_set_by_a_named_person_and_only_then_used(c, admin_engine):
    p = S.finished(admin_engine, "Trend lines")

    def words_check(who="maker"):
        return next(x for x in S.call(c, who, f"content/items/{p['id']}/passport")["checks"] if x["key"] == "words")
    assert words_check()["state"] == "pass" and "Nobody has set a quality limit" in words_check()["reasons"][0]
    body = {"content_type": "static", "platform": "whatsapp", "language": "en", "min_scores": {"clear": 4}, "min_raters": 2, "reason": "our first limit", "name": "R. Test"}
    quality(c, "maker", "limits", body, code=409, error="NO_RUBRIC")
    adopt(c)
    quality(c, "token", "limits", body, code=403, error="SIGNED_IN_PERSON_REQUIRED")
    quality(c, "approver", "limits", body, code=403)
    quality(c, "maker", "limits", {**body, "min_scores": {"nothing": 4}}, code=422)
    quality(c, "maker", "limits", {**body, "platform": "youtube"}, code=422)
    v = quality(c, "maker", "limits", body)
    assert (v["limits"][0]["set_by_name"], v["limits"][0]["min_scores"]) == ("R. Test", {"clear": 4})
    assert words_check() == {**words_check(), "state": "fail", "reasons": ["0 of 2 needed ratings are there."]}
    S.approve(c, "approver", p, code=409, error="PASSPORT_CHECKS_FAILED")
    (x,) = quality(c, "approver")["to_rate"]
    quality(c, "approver", "ratings", rating(x, 3))
    quality(c, "second", "ratings", rating(x, 4))
    assert words_check()["reasons"] == ["Easy to follow: 3.5 of at least 4."]
    quality(c, "maker", "limits", {**body, "min_scores": {"clear": 3.5}})
    assert words_check()["state"] == "pass" and "R. Test" in words_check()["reasons"][0]
    S.approve(c, "approver", p)
    quality(c, "maker", "limits", {**body, "min_scores": None, "min_raters": None})
    assert quality(c)["limits"] == [] and "Nobody has set" in words_check()["reasons"][0]
    quality(c, "maker", "limits", {**body, "min_scores": None, "min_raters": None}, code=409, error="NO_LIMIT")


def test_good_and_bad_examples(c, admin_engine):
    p = S.finished(admin_engine, "Range trading")
    quality(c, "approver", "examples", {"content_id": p["id"], "label": "good", "why": "One idea, clear picture."})
    quality(c, "token", "examples", {"content_id": p["id"], "label": "bad", "why": "No person said this."}, code=403)
    quality(c, "neighbour", "examples", {"content_id": p["id"], "label": "bad", "why": "Not my brand."}, code=404)
    assert [(e["label"], e["title"]) for e in quality(c, "viewer")["examples"]] == [("good", "Range trading")]
