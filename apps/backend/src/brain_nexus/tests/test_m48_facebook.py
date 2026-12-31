"""Facebook Pages as a route (Mission 48, T07, T51; PROPOSED, switched off as shipped), against a stand-in for the Graph API.

What the closure list asks for: the token of another Page is refused before anything is sent (R1.3), a Page stays bound to its account and client (R1.5,
R1.6), a refusal by Facebook is a failure and no success (R2.3), a draft is no published post and a film that is worked on is not finished (R2.17), an
unclear send is looked up and never repeated (R2.1, R3.2), an access that ends after the approval holds the post (R2.8).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.engine import due
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.facebook import api
from brain_nexus.publishing.facebook.adapter import METRICS
from brain_nexus.publishing.facebook.connections import REQUIRED
from brain_nexus.publishing.platforms import channel_posts
from brain_nexus.publishing.platforms.channel_transport import (
    GuardedTransport,
    load_channel_config,
)
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE
from brain_nexus.publishing.youtube.transport import TransportDisabled, exchange
from brain_nexus.tests import m48_channels as M
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m48_channels import (
    W,
    code,
    job_of,
    planned,
    released,
    sends,
    sql,
    who,
)

P = "facebook"
POSTS = ("feed", "reel-finish")  # the only two requests that can make a post exist


@pytest.fixture(scope="module")
def world(db, settings, admin_engine):
    with M.world(db, settings, admin_engine) as w:
        yield w


@pytest.fixture
def env(world, admin_engine):
    M.stage(admin_engine, "canary", P)
    f = world[P]
    f.trouble.clear()
    f.ended.clear()
    f.withheld.clear()
    f.seen.clear()
    f.reel_ends, f.hide = "published", False
    yield world
    M.stage(admin_engine, "passed", P)
    M.forget(admin_engine)


def sign_in(env, aid: str, *pages: str, which: str = "api", person: str | None = None, **kw) -> dict:
    """The person goes to Facebook, agrees there and comes back: what they may choose from."""
    store, person = env[which].facebook, person or f"person-{uuid.uuid4().hex[:8]}"
    if pages:
        env[P].person(person, *pages)
    st = store.start(who("publisher"), aid, **kw)
    return store.callback(who("publisher"), state=st["state"], code=env[P].authorize(st["scopes"], person))


def connected(env, admin_engine, *, which: str = "api", **kw) -> tuple[str, str]:
    """(account, its Page)"""
    aid, page = M.account(admin_engine, P), env[P].page(f"Calm {uuid.uuid4().hex[:8]}")
    got = sign_in(env, aid, page, which=which, **kw)
    env[which].facebook.choose(who("publisher"), got["session_id"], page)
    env[P].seen.clear()
    return aid, page


def posted(env) -> int:
    return sum(1 for m in env[P].seen if m in POSTS)


def posts(env, page: str) -> list[dict]:
    return list(env[P].pages[page]["posts"].values())


def film(env, admin_engine, aid: str, **kw) -> str:
    return planned(env, admin_engine, P, aid, **{"mime": "video/mp4", "data": Y.mp4(seconds=30), "synthetic_media": True, **kw})


# ---- connecting --------------------------------------------------------------------------------------------------------------
def test_a_person_signs_in_and_chooses_exactly_one_page(env, admin_engine):
    aid, one, two, reader = M.account(admin_engine, P), env[P].page("One"), env[P].page("Two"), env[P].page("Only reading", tasks=("ANALYZE",))
    st = env["api"].facebook.start(who("publisher"), aid)
    assert st["authorization_url"].startswith(f"{api.DIALOG}?client_id={M.APP[0]}&redirect_uri=https%3A%2F%2Fapp.example.test") and st["scopes"] == list(REQUIRED)
    assert M.APP[1] not in str(st)
    env[P].person("ann", one, two, reader)
    got = env["api"].facebook.callback(who("publisher"), state=st["state"], code=env[P].authorize(st["scopes"], "ann"))
    assert [(x["page_id"], x["may_post"]) for x in got["pages"]] == [(one, True), (two, True), (reader, False)] and "standin" not in str(got)
    choose = lambda page, name="publisher": env["api"].facebook.choose(who(name), got["session_id"], page)
    assert code(choose, reader) == "RIGHT_MISSING" and code(choose, "123456789") == "CHANNEL_MISMATCH" and code(choose, one, "second") == "OAUTH_ACTOR_MISMATCH"
    v = choose(two)
    assert (v["status"], v["external_id"], v["title"], v["synthetic"]) == ("connected", two, "Two", False) and "standin" not in str(v)
    assert code(choose, one) == "NOTHING_TO_CHOOSE"
    # the token of the person was destroyed, only the one of the Page is kept, and both are encrypted
    (s,) = sql(admin_engine, "SELECT outcome, user_token_ref FROM channel_oauth_sessions WHERE account_id=:a", a=aid)
    assert s == {"outcome": "CONNECTED", "user_token_ref": None}
    assert all(b"standin" not in bytes(r["ciphertext"]) for r in sql(admin_engine, "SELECT ciphertext FROM platform_token_vault"))
    assert len(sql(admin_engine, "SELECT 1 FROM platform_token_vault WHERE ref LIKE '%facebook%' AND destroyed_at IS NULL AND brand_id=:b", b=R.B)) == 1
    assert "standin" not in str(sql(admin_engine, "SELECT event FROM audit_log ORDER BY seq DESC LIMIT 20"))
    other = M.account(admin_engine, P)
    again = sign_in(env, other, two)
    assert code(env["api"].facebook.choose, who("publisher"), again["session_id"], two) == "CHANNEL_ALREADY_CONNECTED"


def test_every_step_of_the_sign_in_is_refused_when_it_is_not_the_right_one(env, admin_engine):
    fb, aid = env["api"].facebook, M.account(admin_engine, P)
    assert code(fb.start, who("publisher"), aid, redirect_uri="https://evil.example/x") == "REDIRECT_URI_NOT_ALLOWLISTED"
    assert code(fb.start, who("publisher", human=False), aid) == "HUMAN_REQUIRED" and code(fb.start, who("reviewer"), aid) == "FORBIDDEN"
    assert code(fb.start, who("publisher", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None)), aid) == "ACCOUNT_NOT_FOUND"
    st = fb.start(who("publisher"), aid)
    assert code(fb.callback, who("publisher"), state="s" * 43, code="x") == "OAUTH_STATE_INVALID"
    assert code(fb.callback, who("second"), state=st["state"], code="x") == "OAUTH_ACTOR_MISMATCH"
    assert code(fb.callback, who("publisher"), state=st["state"], code="x") == "OAUTH_STATE_REPLAYED"
    st = fb.start(who("publisher"), aid)
    assert code(fb.callback, who("publisher"), state=st["state"], error="access_denied") == "OAUTH_DENIED"
    st = fb.start(who("publisher"), aid)
    sql(admin_engine, "UPDATE channel_oauth_sessions SET expires_at=now() - interval '1 minute' WHERE session_id=CAST(:i AS uuid)", i=st["session_id"])
    assert code(fb.callback, who("publisher"), state=st["state"], code="x") == "OAUTH_STATE_EXPIRED"
    st = fb.start(who("publisher"), aid)
    assert code(fb.callback, who("publisher"), state=st["state"], code="never-given") == "SIGN_IN_REFUSED"
    env[P].withheld.add("pages_manage_posts")  # the person took one permission out
    assert code(sign_in, env, aid, env[P].page("Quiet")) == "RIGHT_MISSING"
    env[P].withheld.clear()
    env[P].people["nobody"] = []
    st = fb.start(who("publisher"), aid)
    assert code(fb.callback, who("publisher"), state=st["state"], code=env[P].authorize(st["scopes"], "nobody")) == "NO_PAGE"
    assert fb.connection(T1, aid) is None
    # the choice waits ten minutes, not longer
    got = sign_in(env, aid, env[P].page("Quiet"))
    sql(admin_engine, "UPDATE channel_oauth_sessions SET consumed_at=now() - interval '11 minutes' WHERE session_id=CAST(:i AS uuid)", i=got["session_id"])
    assert code(fb.choose, who("publisher"), got["session_id"], got["pages"][0]["page_id"]) == "OAUTH_STATE_EXPIRED"
    assert sql(admin_engine, "SELECT 1 FROM platform_token_vault WHERE ref LIKE :r AND destroyed_at IS NULL", r=f"%choice-{got['session_id']}") == []


def test_a_renewed_access_stays_with_the_same_page(env, admin_engine):
    aid, page = connected(env, admin_engine)
    other = env[P].page("Another one")
    got = sign_in(env, aid, page, other)
    assert code(env["api"].facebook.choose, who("publisher"), got["session_id"], other) == "CHANNEL_MISMATCH"
    assert env["api"].facebook.choose(who("publisher"), got["session_id"], page)["last_health_code"] == "RECONNECTED"


def test_the_dashboard_says_what_is_missing_at_meta(env, admin_engine, db, settings):
    aid = M.account(admin_engine, P)
    said = lambda s: {b["code"]: b["detail"] for b in s.facebook.health(who("publisher"), aid)["blockers"]}
    assert "App Review and Business Verification" in said(env["api"])["META_REVIEW_NEEDED"]
    bare = {k: v for k, v in M.SERVER.items() if not k.startswith("META_") and "REDIRECT" not in k}
    s = M.on_a_server(db, settings, env["assets"], {P: env[P]}, uploads=False, environ=bare)
    assert "App ID" in said(s)["HELD_OUTSIDE"] and "RETURN_ADDRESS_MISSING" in said(s)
    assert code(s.facebook.start, who("publisher"), aid) == "META_APP_MISSING"
    connected_, _ = connected(env, admin_engine)
    got = s.facebook.health(who("publisher"), connected_)  # a connection without the app at Meta: the route is held, with the reason
    assert got["readiness"] == "HELD" and "HELD_OUTSIDE" in [b["code"] for b in got["blockers"]]
    assert env["api"].facebook.health(who("publisher"), connected_)["readiness"] == "CONNECTED_RELEASE_NEEDED"


# ---- posting on a server -----------------------------------------------------------------------------------------------------
def test_the_first_post_is_not_public_and_the_next_one_is(env, admin_engine):
    aid, page = connected(env, admin_engine)
    loud = planned(env, admin_engine, P, aid, visibility="public")
    assert code(released, env, loud) == "TRIAL_PRIVATE_ONLY" or env["s"].engine.execute(W, loud)["last_code"] == "TRIAL_PRIVATE_ONLY"
    job = planned(env, admin_engine, P, aid)
    released(env, job)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and posted(env) == 1
    (post,), j = posts(env, page), job_of(env, job)
    assert post["is_published"] is False and post["message"] == j["content"]["text"] and post["photos"] == [j["content"]["media_sha256"]]
    assert (j["platform_ref"], j["receipt"]["privacy_status"], j["receipt"]["source"], j["receipt"]["verified"]) == (post["id"], "private", "PROVIDER", "READ_BACK")
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and posted(env) == 1  # a second dispatch is the same post
    M.stage(admin_engine, "passed", P)
    second = planned(env, admin_engine, P, aid, visibility="public")
    released(env, second)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1}
    assert [x["is_published"] for x in posts(env, page)] == [False, True] and job_of(env, second)["receipt"]["privacy_status"] == "public"
    figures, why = env["api"].facebook_adapter.post_figures(T1, aid, posts(env, page)[1]["id"], "photo")
    assert set(figures.values()) == {None} and "permission to read figures" in why[METRICS[0]]  # not asked for: no figure, and never a zero


def test_a_film_waits_until_facebook_says_that_the_reel_is_there(env, admin_engine):
    """R2.17: taken is not published."""
    aid, page = connected(env, admin_engine)
    job = film(env, admin_engine, aid)
    released(env, job)
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("RECONCILE_REQUIRED", "VIDEO_PROCESSING") and got["receipt"] is None
    assert env["s"].engine.reconcile(W, job)["last_code"] == "VIDEO_PROCESSING"
    done = env["s"].engine.reconcile(W, job)
    ((vid, reel),) = env[P].pages[page]["reels"].items()
    assert (done["state"], done["platform_ref"], done["receipt"]["privacy_status"]) == ("PUBLISHED", vid, "private")
    assert reel["sha256"] == done["content"]["media_sha256"] and reel["ai"] is True and reel["wanted"] == "draft" and posted(env) == 1


def test_a_film_that_facebook_refuses_is_a_failure_and_is_not_sent_again(env, admin_engine):
    """R2.3: the platform took it and then said no."""
    aid, page = connected(env, admin_engine)
    env[P].reel_ends = "error"
    job = film(env, admin_engine, aid)
    released(env, job)
    assert env["s"].engine.execute(W, job)["last_code"] == "VIDEO_PROCESSING"
    env["s"].engine.reconcile(W, job)
    got = env["s"].engine.reconcile(W, job)
    assert (got["state"], got["last_code"]) == ("FAILED_RETRYABLE", "RECONCILED_NOT_PUBLISHED:PROCESSING_FAILED")
    M.due_now(admin_engine, job)
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"], got["receipt"]) == ("FAILED_TERMINAL", "FILM_REFUSED_BY_PLATFORM", None)
    assert posted(env) == 1 and len(env[P].pages[page]["reels"]) == 1


def test_an_album_is_one_post_with_its_pictures_in_order(env, admin_engine):
    aid, page = connected(env, admin_engine)
    job = M.album(env, admin_engine, P, aid, [Y.jpeg(1080, 1080) for _ in range(3)])
    released(env, job)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and posted(env) == 1
    assert posts(env, page)[0]["photos"] == job_of(env, job)["content"]["media_sha256s"]


# ---- what stops a post -------------------------------------------------------------------------------------------------------
def ready(env, admin_engine, *, public: bool = False) -> tuple[str, str, str]:
    aid, page = connected(env, admin_engine)
    if public:
        first = planned(env, admin_engine, P, aid)
        released(env, first)
        assert env["s"].engine.execute(W, first)["state"] == "PUBLISHED"
        M.stage(admin_engine, "passed", P)
        env[P].seen.clear()
        env[P].pages[page]["posts"].clear()
    job = planned(env, admin_engine, P, aid, visibility="public" if public else None)
    released(env, job)
    return aid, page, job


@pytest.mark.parametrize(("what", "why", "attempts"), [("token of another Page", "ACCOUNT_CHANNEL_MISMATCH", 1), ("ended", "ACCOUNT_NEEDS_REAUTH", 1), ("permission", "ACCOUNT_RIGHT_MISSING", 1),
                                                       ("task", "ACCOUNT_RIGHT_MISSING", 1), ("blocked", "ACCOUNT_POLICY_BLOCKED", 1), ("revoked", "ACCOUNT_NOT_CONNECTED", 0),
                                                       ("closed", CLOSED_CODE, 0)])
def test_what_is_lost_after_the_approval_holds_the_post(env, admin_engine, what, why, attempts):
    """R1.3, R2.8, R2.17: nothing is posted, and nowhere else either."""
    aid, page, job = ready(env, admin_engine)
    token = next(t for t, x in env[P].page_tokens.items() if x[0] == page)
    if what == "token of another Page":
        env[P].page_tokens[token] = (env[P].page("A stranger"), *env[P].page_tokens[token][1:])
    if what == "ended":
        env[P].ended.add(token)
    if what == "permission":
        env[P].page_tokens[token] = (*env[P].page_tokens[token][:2], ["pages_show_list", "pages_read_engagement"])
    if what == "task":
        env[P].pages[page]["tasks"] = ["ANALYZE"]
    if what == "blocked":
        env[P].trouble.append(("feed", "blocked"))
    if what == "revoked":
        env["api"].facebook.revoke(who("publisher"), aid, "stop")
    if what == "closed":
        sql(admin_engine, "UPDATE platform_switches SET open=false WHERE platform='facebook' AND set_by='test-owner'")
    try:
        got = env["s"].engine.execute(W, job)
    finally:
        sql(admin_engine, "UPDATE platform_switches SET open=true WHERE platform='facebook' AND set_by='test-owner'")
    assert (got["state"], got["last_code"], got["attempts"]) == ("HELD", why, attempts), got
    assert not any(x["posts"] for x in env[P].pages.values() if x["name"] == "A stranger") and posts(env, page) == [] and got["platform_ref"] is None
    if attempts:
        health = env["api"].facebook.health(who("publisher"), aid)
        assert not health["healthy"] and health["blockers"][0]["code"] == "NEEDS_REAUTH" and len(health["blockers"][0]["detail"]) > 40
        # the next piece does not leave either, until a person repaired it
        assert env["s"].engine.execute(W, job)["state"] == "HELD" and len(sends(admin_engine, job)) <= 1


def test_the_wait_that_facebook_names_is_kept(env, admin_engine):
    _, page, job = ready(env, admin_engine)
    before = M.now()
    env[P].trouble.append(("feed", "rate"))
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("FAILED_RETRYABLE", "RATE_LIMITED") and posts(env, page) == []
    assert sql(admin_engine, "SELECT next_attempt_at FROM publication_jobs WHERE job_id=CAST(:j AS uuid)", j=job)[0]["next_attempt_at"] >= before + timedelta(seconds=175)
    M.due_now(admin_engine, job)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and len(posts(env, page)) == 1


@pytest.mark.parametrize(("at", "what", "state", "why"), [("feed", "refused", "FAILED_TERMINAL", "POST_REFUSED"), ("feed", "duplicate", "FAILED_TERMINAL", "DUPLICATE_POST_REFUSED"),
                                                          ("photos", "refused", "FAILED_TERMINAL", "POST_REFUSED"), ("photos", "lost", "FAILED_RETRYABLE", "HANDOVER_INTERRUPTED"),
                                                          ("photos", "lost-after", "FAILED_RETRYABLE", "HANDOVER_INTERRUPTED")])
def test_a_refusal_is_a_failure_and_a_lost_picture_is_no_post(env, admin_engine, at, what, state, why):
    """R2.3. A picture that was handed over alone is no post: that part may be done again."""
    _, page, job = ready(env, admin_engine)
    env[P].trouble.append((at, what))
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"], got["receipt"]) == (state, why, None) and posts(env, page) == []
    assert sends(admin_engine, job)[0]["state"] == "NOT_SENT"
    if state == "FAILED_RETRYABLE":
        M.due_now(admin_engine, job)
        assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and len(posts(env, page)) == 1


@pytest.mark.parametrize("arrived", [True, False])
def test_a_lost_answer_for_a_public_post_is_looked_up_and_never_sent_again(env, admin_engine, arrived):
    """R2.1, R3.2."""
    _, page, job = ready(env, admin_engine, public=True)
    env[P].trouble.append(("feed", "lost-after" if arrived else "lost"))
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("RECONCILE_REQUIRED", "SEND_OUTCOME_UNKNOWN")
    assert code(env["s"].engine.execute, W, job) == "RECONCILIATION_REQUIRED"
    got = env["s"].engine.reconcile(W, job)
    if arrived:
        assert (got["state"], got["platform_ref"]) == ("PUBLISHED", posts(env, page)[0]["id"]) and sends(admin_engine, job)[0]["code"] == "FOUND_BY_LOOKUP"
    else:  # not in the list yet is no proof: a person looks
        assert got["state"] == "RECONCILE_REQUIRED"
        assert env["api"].engine.resolve(who("second"), job, published=False, platform_ref=None, reason="nothing on the Page")["state"] == "FAILED_RETRYABLE"
        M.due_now(admin_engine, job)
        assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"
    assert len(posts(env, page)) == 1


def test_a_lost_answer_for_a_post_that_is_not_public_needs_a_person_and_facebook_confirms_it(env, admin_engine):
    aid, page, job = ready(env, admin_engine)
    env[P].trouble.append(("feed", "lost-after"))
    assert env["s"].engine.execute(W, job)["state"] == env["s"].engine.reconcile(W, job)["state"] == "RECONCILE_REQUIRED"
    (post,) = posts(env, page)
    ad, c = env["api"].facebook_adapter, env["api"].facebook.connection(T1, aid)
    ref = ad.reference(c, f"https://www.facebook.com/{post['id']}")
    assert ref == post["id"] and ad.reference(c, "https://example.org/1") is None and ad.reference(c, "99999999999_123456") is None
    resolve = lambda r: env["api"].engine.resolve(who("publisher"), job, published=True, platform_ref=r, reason="I see it on the Page")
    env[P].pages[page]["posts"]["other"] = {**post, "id": f"{page}_555555", "message": "Something else"}
    env[P].pages[page]["posts"][f"{page}_555555"] = env[P].pages[page]["posts"].pop("other")
    for wrong in (f"{page}_555555", f"{page}_777777"):  # another post, and none
        assert code(resolve, wrong) == "PLATFORM_REF_NOT_CONFIRMED"
    assert resolve(ref)["state"] == "PUBLISHED" and posted(env) == 1


@pytest.mark.parametrize(("what", "why"), [("hidden", "POST_HIDDEN_BY_FACEBOOK"), ("draft", "POST_IS_NOT_PUBLISHED"), ("page", "POST_ON_ANOTHER_PAGE"), ("words", "WORDS_NOT_AS_APPROVED"),
                                           ("unread", "RECEIPT_UNVERIFIED_TEMPORARY")])
def test_a_post_that_is_not_as_approved_is_no_success(env, admin_engine, what, why, monkeypatch):
    """R2.3, R2.17: Facebook gave an id, and what stands there is something else."""
    *_, job = ready(env, admin_engine, public=True)
    real = env[P]._node

    def seen(pg, pid, ref):
        for p in pg["posts"].values():
            p.update({"hidden": {"is_hidden": True}, "draft": {"is_published": False}, "page": {"from": {"id": "99999999"}}, "words": {"message": "Other words"}}.get(what, {}))
        return env[P]._no("busy") if what == "unread" else real(pg, pid, ref)

    monkeypatch.setattr(env[P], "_node", seen)
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("RECONCILE_REQUIRED", why) and got["platform_ref"]
    monkeypatch.undo()
    assert posted(env) == 1 and code(env["s"].engine.execute, W, job) == "RECONCILIATION_REQUIRED"
    if what == "unread":
        assert env["s"].engine.reconcile(W, job)["state"] == "PUBLISHED" and posted(env) == 1


def test_thirty_reels_a_day_are_the_most_a_page_takes(env, admin_engine):
    aid, page = connected(env, admin_engine)
    job = film(env, admin_engine, aid)
    released(env, job)
    sql(admin_engine, "INSERT INTO channel_sends (tenant_id, brand_id, job_id, attempt, account_id, platform, external_id, kind, state, synthetic, sent_at, post_ref)"
        " SELECT :t, :b, gen_random_uuid(), 1, :a, 'facebook', :x, 'video', 'SENT', false, now(), CAST(700000 + n AS text) FROM generate_series(1, 30) n", t=T1, b=R.B, a=aid, x=page)
    assert env["s"].engine.execute(W, job)["last_code"] == "QUOTA_EXHAUSTED" and posted(env) == 0


# ---- what is not approved or does not fit ------------------------------------------------------------------------------------
def test_what_facebook_does_not_take_is_refused_before_it_is_planned(env, admin_engine):
    aid, _ = connected(env, admin_engine)
    assert code(planned, env, admin_engine, P, aid, kind="SANDBOX_SYNTHETIC") == "REHEARSAL_APPROVAL"
    assert code(planned, env, admin_engine, P, aid, cleared=False) == "RIGHTS_NOT_CLEARED"
    approval, _ = M.made(env, admin_engine, P, data=M.png())
    ask = lambda **kw: channel_posts.preview(env["api"].engine, who("publisher"), P, approval_id=approval, account_id=aid, decisions=kw)
    assert code(ask, paid_promotion=True) == "PAID_PARTNERSHIP_BY_HAND" and code(ask, paid_promotion=False, privacy_status="unlisted") == "DECISION_MISSING"
    assert ask(paid_promotion=False)["visibility"] == "private"
    for bad in (Y.mp4(seconds=120), Y.mp4(1920, 1080, 30)):  # too long, and not upright
        with pytest.raises(EngineError) as e:
            film(env, admin_engine, aid, data=bad)
        assert "a reel " in f"{e.value.details} {e.value}"


def test_the_real_way_is_shut_as_shipped_and_under_test(env):
    asked: list[str] = []

    def tried(environ, url=f"{api.GRAPH}/12345678/feed", method="POST", **kw) -> str:
        cfg = load_channel_config(P, environ.get)
        t = GuardedTransport(cfg, "Facebook", api.act, environ=environ, record=M.allowed, **{"uploads_flag": True, "send": lambda *a, **k: asked.append("left"), **kw})
        with pytest.raises(TransportDisabled) as e:
            t.request(method, url, form={"access_token": "secret-token"})
        assert "secret-token" not in str(e.value)
        return str(e.value)

    assert "BN_FACEBOOK_PUBLISH_ENABLED is not 1" in tried({"BN_ENV": "production"})
    assert "neither BN_FACEBOOK_CONNECT_ENABLED nor" in tried({"BN_ENV": "production"}, f"{api.GRAPH}/me", "GET")
    assert "only the publisher worker" in tried(M.SERVER, uploads_flag=False)
    assert "staging or production" in tried({**M.SERVER, "BN_ENV": "test"})
    for url in (f"{api.GRAPH}/12345678/subscribed_apps", "https://graph.example/v27.0/12345678/feed", "https://rupload.facebook.com/video-upload/x"):
        assert "no request the application makes" in tried(M.SERVER, url)
    assert "never used under test" in tried(M.SERVER, send=exchange)
    assert asked == []


def test_a_rehearsal_with_the_stand_in_needs_no_app_at_meta(env, admin_engine):
    aid = M.account(admin_engine, P)
    fb = env["rehearsal"].facebook
    st = fb.start(who("publisher"), aid)
    back = fb.stand_in_consent(who("publisher"), st["state"])
    got = fb.callback(who("publisher"), state=back["state"], code=back["code"])
    v = fb.choose(who("publisher"), got["session_id"], got["pages"][0]["page_id"])
    assert v["synthetic"] and v["transport"] == "mock"
    job = M.rehearsed(env, admin_engine, aid, {"text": M.words(), "media_type": "none", "paid_promotion": False, "privacy_status": "public"})
    done = env["rehearsal"].engine.execute(W, job)
    assert (done["state"], done["receipt"]["source"], done["receipt"]["synthetic"]) == ("PUBLISHED", "SYNTHETIC", True)
    assert code(env["api"].facebook.stand_in_consent, who("publisher"), "x" * 40) == "MOCK_CONSENT_UNAVAILABLE"


def test_an_open_incident_holds_the_post_and_the_go_from_before_it_is_not_enough(env, admin_engine):
    """R3.6: the common rule of live_upload, asked on this route too."""
    from brain_nexus.tests.test_m47_application_uploads import INCIDENT
    from brain_nexus.tests.test_m48_fault_stop_and_clock import TITLE, closed

    *_, job = ready(env, admin_engine)
    row = INCIDENT.replace("'warning'", "'critical'") + " RETURNING incident_id"
    try:
        iid = str(sql(admin_engine, row, t=T1, b=R.B, l="brand", k=R.B)[0]["incident_id"])
        assert env["s"].engine.execute(W, job)["last_code"] == "INCIDENT_OPEN" and posted(env) == 0
        closed(admin_engine, iid)
        got = env["s"].engine.execute(W, job)
        assert got["state"] == "HELD" and got["last_code"] != "INCIDENT_OPEN" and posted(env) == 0, got
    finally:
        sql(admin_engine, "DELETE FROM guardian_incidents WHERE title=:t", t=TITLE)
