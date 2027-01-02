"""Telegram and Facebook (Mission 48; PROPOSED): what an independent look at the branch found, each with the case that showed it.

A worker with only one of the new switches sends; a wrong switch is refused at the start; a closed platform is not read either; the access of a person who
chose no Page does not stay; a post the platform confirmed cannot be called "not published"; a film without the mark of AI waits for a person."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from brain_nexus.config import hardening
from brain_nexus.core.guardian import connections as GC
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.facebook.connections import end_choices
from brain_nexus.publishing.platforms import channel_posts
from brain_nexus.publishing.platforms.channel_adapter import ChannelAdapter
from brain_nexus.publishing.platforms.channel_figures import ChannelFigures
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE
from brain_nexus.publishing.routes import ROUTES
from brain_nexus.tests import m48_channels as M
from brain_nexus.tests import test_m48_facebook as FB
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m48_channels import code, sql, who
from brain_nexus.workflows import worker_main as wm

UTC = timezone.utc
ON = {"BN_ENV": "staging", "BN_PUBLISHER_WORKER_ENABLED": "1", "BN_YOUTUBE_TOKEN_KEY": "0" * 64}


world, env = FB.world, FB.env


@pytest.mark.parametrize("k", wm.CHANNEL_PUBLISH_ENVS)
def test_the_publisher_sends_with_one_switch_alone_and_no_other_worker_holds_it(k):
    said = lambda role, **env: [v for v in wm.guard(role, {**ON, **env}) if k in v]  # noqa: E731
    more = {"BN_PUBLISHER_KEYBOX_SECRET": "1" * 64} if "FACEBOOK" in k else {}
    assert said("publisher", **{k: "1"}, **more) == [] and wm.sends_here({k: "1"}) and not wm.sends_here({k: "0"}) and not wm.sends_here({})
    assert said("publisher", **{k: "true"}) == [f"{k} must be 0 or 1"]
    assert said("core", **{k: "1"}) and said("media", **{k: "1"}) and said("generation", **{k: "1"})
    assert any("staging or production" in v for v in said("publisher", **{k: "1", "BN_ENV": "development"}, **more))
    assert any("BN_YOUTUBE_TOKEN_KEY" in v for v in said("publisher", **{k: "1", "BN_YOUTUBE_TOKEN_KEY": ""}, **more))
    assert bool(said("publisher", **{k: "1"})) == ("FACEBOOK" in k)  # the app at Meta comes from the page Providers only


@pytest.mark.parametrize("role", ["core", "media", "publisher", "generation"])
def test_connecting_is_never_the_work_of_a_worker(role):
    for k in wm.CONNECT_ENVS:
        assert any(v.startswith(f"{k} belongs to the API alone") for v in wm.guard(role, {**ON, k: "1"}))


def test_a_wrong_switch_is_named_at_the_start_and_not_silently_off():
    def refused(**env):
        return [r for r in hardening.check({"BN_ENV": "staging", **env})["refusals"] if "TELEGRAM" in r or "FACEBOOK" in r]

    assert refused() == [] and refused(BN_TELEGRAM_PUBLISH_ENABLED="1") == []
    assert refused(BN_TELEGRAM_CONNECT_ENABLED="true") == ["BN_TELEGRAM_CONNECT_ENABLED must be 0 or 1"]
    assert refused(BN_ENV="development", BN_FACEBOOK_PUBLISH_ENABLED="1") == ["BN_FACEBOOK_PUBLISH_ENABLED=1 is only for a staging or production server"]
    assert refused(BN_TELEGRAM_CONNECT_ENABLED="1") == ["BN_TELEGRAM_CONNECT_ENABLED=1 needs BN_YOUTUBE_TOKEN_KEY"]
    fb = {"BN_FACEBOOK_CONNECT_ENABLED": "1", "BN_YOUTUBE_TOKEN_KEY": "x"}
    assert refused(**fb) == ["BN_FACEBOOK_CONNECT_ENABLED=1 needs BN_FACEBOOK_REDIRECT_URIS, META_APP_ID, META_APP_SECRET"]
    assert refused(**fb, BN_FACEBOOK_REDIRECT_URIS="https://app.example.com/oauth/facebook/callback", BN_WEB_KEYBOX_SECRET="x") == []


def test_a_closed_platform_is_not_read_and_offers_no_connection(env, admin_engine):
    aid, _page = FB.connected(env, admin_engine)
    fb = env["api"].facebook
    figures = ChannelFigures(env["api"].facebook_adapter)
    assert fb.health(who("publisher"), aid)["can_connect"] is True
    sql(admin_engine, "UPDATE platform_switches SET open=false WHERE platform='facebook' AND set_by='test-owner'")
    try:
        env["facebook"].seen.clear()
        assert code(fb.check, who("publisher"), aid) == CLOSED_CODE and code(figures.fetch, who("publisher"), aid) == CLOSED_CODE
        assert env["facebook"].seen == [] and fb.health(who("publisher"), aid)["can_connect"] is False
        assert figures.view(who("publisher"), aid)["account_id"] == aid  # what was read before stays visible
        assert fb.revoke(who("publisher"), aid, "not wanted any more")["status"] == "revoked"
    finally:
        sql(admin_engine, "UPDATE platform_switches SET open=true WHERE platform='facebook' AND set_by='test-owner'")
    assert fb.health(who("publisher"), aid)["can_connect"] is True


def left(admin_engine, sid: str) -> tuple[str, bool]:
    (r,) = sql(admin_engine, "SELECT s.outcome, s.user_token_ref, (SELECT bool_or(v.destroyed_at IS NULL) FROM platform_token_vault v WHERE v.ref LIKE '%choice-' || s.session_id) AS lives"
                             " FROM channel_oauth_sessions s WHERE s.session_id=CAST(:s AS uuid)", s=sid)
    assert (r["user_token_ref"] is None) == (not r["lives"])
    return r["outcome"], bool(r["lives"])


def test_the_access_of_a_person_who_chose_no_page_does_not_stay(env, admin_engine, db):
    aid = M.account(admin_engine, "facebook")
    one = FB.sign_in(env, aid, env["facebook"].page("One"))["session_id"]
    assert left(admin_engine, one) == ("CHOOSE_PAGE", True)
    GC.check(db, T1)  # the ten minutes are not over: the person may still choose
    assert left(admin_engine, one) == ("CHOOSE_PAGE", True)
    with db.scoped(T1) as conn:
        assert end_choices(conn, T1, datetime.now(UTC) + timedelta(minutes=11)) >= 1
    assert left(admin_engine, one) == ("NOT_CHOSEN", False)
    two = FB.sign_in(env, aid, env["facebook"].page("Two"))["session_id"]
    env["api"].facebook.give_up(who("publisher"), two)
    assert left(admin_engine, two) == ("NOT_CHOSEN", False)
    # a connected account whose renewal nobody finished: disconnecting ends that too
    aid, page = FB.connected(env, admin_engine)
    three = FB.sign_in(env, aid, page)["session_id"]
    env["api"].facebook.revoke(who("publisher"), aid, "not wanted any more")
    assert left(admin_engine, three) == ("NOT_CHOSEN", False)


def test_an_account_that_a_platform_does_not_confirm_is_an_alert(env, admin_engine, db):
    aid, _page = FB.connected(env, admin_engine)
    state = lambda: next(x for x in GC.read(c, T1) if x["account_id"] == aid)  # noqa: E731
    with db.scoped(T1) as c:
        assert (state()["platform"], state()["state"]) == ("facebook", "ok")
    sql(admin_engine, "UPDATE channel_connections SET status='needs_reauth' WHERE account_id=:a", a=aid)
    with db.scoped(T1) as c:
        assert state()["state"] == "critical" and state()["posts_wait"]


def test_a_post_the_platform_confirmed_is_not_called_unpublished(monkeypatch):
    ctx = SimpleNamespace(job_id="x")
    monkeypatch.setattr(channel_posts, "newest", lambda _c, _j: {"state": channel_posts.SENT, "attempt": 1})
    with pytest.raises(EngineError) as e:
        ChannelAdapter.confirm_absent(None, ctx)
    assert e.value.code == "POST_IS_KNOWN"


def test_a_film_without_the_mark_of_ai_waits_for_a_person_on_facebook():
    plain = ROUTES["facebook"].plain
    film = {"paid_promotion": False, "media_type": "video"}
    assert plain({**film, "contains_synthetic_media": True}) and not plain({**film, "contains_synthetic_media": False}) and not plain({**film, "contains_synthetic_media": None})
    assert plain({"paid_promotion": False, "media_type": "image"}) and not plain({"paid_promotion": True, "media_type": "image"})
