"""Telegram channels as a route (Mission 48, T07, T51; PROPOSED, switched off as shipped), against a stand-in for the Bot API.

What the closure list asks for: a bot in a group or without the right to post is refused (R1.2), a channel stays bound to its account and client (R1.5,
R1.6), a wait that Telegram names is kept and nothing is sent blindly (R2.2), an unclear send is settled by a person and never repeated (R2.1, R3.2), a
right that is lost after the approval holds the post and looks for no other target (R2.8, R2.16).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.engine import due
from brain_nexus.publishing.platforms import channel_posts
from brain_nexus.publishing.platforms.channel_transport import (
    ChannelApiError,
    GuardedTransport,
    load_channel_config,
)
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE
from brain_nexus.publishing.telegram import api
from brain_nexus.publishing.telegram.connections import target
from brain_nexus.publishing.youtube.transport import TransportDisabled, TransportError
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

P = "telegram"


@pytest.fixture(scope="module")
def world(db, settings, admin_engine):
    with M.world(db, settings, admin_engine) as w:
        yield w


@pytest.fixture
def env(world, admin_engine):
    M.stage(admin_engine, "canary", P)
    t = world[P]
    t.trouble.clear()
    t.ended.clear()
    t.seen.clear()
    yield world
    M.stage(admin_engine, "passed", P)
    M.forget(admin_engine)


def connected(env, admin_engine, *, which: str = "api", **kw) -> tuple[str, object, str]:
    """(account, its channel at the stand-in, the key of the bot)"""
    aid, key, name = M.account(admin_engine, P, **kw), M.key(), f"calm_{uuid.uuid4().hex[:10]}"
    chat = env[P].channel(name, bot=key)
    env[which].telegram.connect(who("publisher"), aid, bot_token=key, channel=f"@{name}")
    env[P].seen.clear()
    return aid, chat, key


def vault(admin_engine) -> int:
    return sql(admin_engine, "SELECT count(*) AS n FROM platform_token_vault")[0]["n"]


def posted(env) -> int:
    return sum(1 for m in env[P].seen if m.startswith("send"))


# ---- connecting --------------------------------------------------------------------------------------------------------------
def test_a_channel_is_connected_only_after_telegram_confirmed_it_and_the_key_is_never_shown(env, admin_engine):
    aid, chat, key = connected(env, admin_engine)
    v = env["api"].telegram.connection(T1, aid)
    assert (v["status"], v["external_id"], v["synthetic"], v["live_enabled"]) == ("connected", str(chat.id), False, False)
    assert "can_post_messages" in v["granted"] and v["token_stored"] and key not in str(v) and "vault://" not in str(v)
    health = env["api"].telegram.health(who("publisher"), aid)
    assert health["readiness"] == "CONNECTED_RELEASE_NEEDED" and [b["code"] for b in health["blockers"]] == ["RELEASE_NEEDED"]
    secret = key.partition(":")[2].encode()
    for row in sql(admin_engine, "SELECT ciphertext FROM platform_token_vault"):
        assert secret not in bytes(row["ciphertext"])
    assert key not in str(sql(admin_engine, "SELECT event FROM audit_log ORDER BY seq DESC LIMIT 20"))
    # the same channel is taken once in the whole installation, for whatever account
    other = M.account(admin_engine, P)
    assert code(env["api"].telegram.connect, who("publisher"), other, bot_token=key, channel=f"@{chat.username}") == "CHANNEL_ALREADY_CONNECTED"


@pytest.mark.parametrize(("what", "why"), [("group", "CHANNEL_MISMATCH"), ("supergroup", "CHANNEL_MISMATCH"), ("private", "CHANNEL_MISMATCH"), ("no right", "RIGHT_MISSING"),
                                           ("no member", "RIGHT_MISSING"), ("absent", "CHANNEL_MISMATCH"), ("key", "BOT_TOKEN_REFUSED"), ("no answer", "CHANNEL_CHECK_NO_ANSWER")])
def test_a_group_a_missing_right_or_a_wrong_key_connects_nothing(env, admin_engine, what, why):
    aid, key, name, before = M.account(admin_engine, P), M.key(), f"room_{uuid.uuid4().hex[:10]}", vault(admin_engine)
    if what != "absent":
        env[P].channel(name, bot=None if what == "no member" else key, may_post=what != "no right", type=what if what in ("group", "supergroup", "private") else "channel")
    if what == "key":
        env[P].ended.add(key)
    if what == "no answer":
        env[P].trouble.append(("getChat", "lost"))
    assert code(env["api"].telegram.connect, who("publisher"), aid, bot_token=key, channel=f"@{name}" if what != "absent" else "@absent_channel") == why
    assert env["api"].telegram.connection(T1, aid) is None and posted(env) == 0
    assert vault(admin_engine) == before  # no key was stored


def test_only_a_person_of_the_team_connects_and_only_the_own_client(env, admin_engine):
    aid, key = M.account(admin_engine, P), M.key()
    go = lambda p: code(env["api"].telegram.connect, p, aid, bot_token=key, channel="@calm_people")
    assert go(who("publisher", human=False)) == "HUMAN_REQUIRED" and go(who("reviewer")) == "FORBIDDEN"
    assert go(who("publisher", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))) == "ACCOUNT_NOT_FOUND"  # R1.6: another client sees nothing
    yt = M._account(admin_engine, f"m48-yt-{uuid.uuid4().hex[:8]}", brand=R.B, prop=R.PROP)
    assert code(env["api"].telegram.connect, who("publisher"), yt, bot_token=key, channel="@calm_people") == "WRONG_PLATFORM"
    assert env[P].seen == []


def test_the_record_of_the_account_names_the_channel_and_a_renewal_cannot_change_it(env, admin_engine):
    key, name = M.key(), f"named_{uuid.uuid4().hex[:8]}"
    env[P].channel(name, bot=key)
    other = env[P].channel(f"{name}_x", bot=key)
    aid = M.account(admin_engine, P, handle=f"@{name}")
    connect = lambda channel: env["api"].telegram.connect(who("publisher"), aid, bot_token=key, channel=channel)
    assert code(connect, f"@{name}_x") == "CHANNEL_MISMATCH"
    assert connect(f"https://t.me/{name}")["status"] == "connected"
    assert code(connect, str(other.id)) == "CHANNEL_MISMATCH"
    assert target("https://t.me/c/1234567890/5") == "-1001234567890"
    assert code(target, "https://example.org/x") == "CHANNEL_INVALID"


def test_taking_the_access_back_destroys_the_key_and_works_with_a_closed_platform(env, admin_engine):
    aid, *_ = connected(env, admin_engine)
    ref = sql(admin_engine, "SELECT token_ref FROM channel_connections WHERE account_id=:a", a=aid)[0]["token_ref"]
    sql(admin_engine, "UPDATE platform_switches SET open=false WHERE platform='telegram' AND set_by='test-owner'")
    try:
        health = env["api"].telegram.health(who("publisher"), aid)
        assert health["readiness"] == "HELD" and health["blockers"][0]["code"] == CLOSED_CODE
        got = env["api"].telegram.revoke(who("publisher"), aid, "we leave Telegram")
    finally:
        sql(admin_engine, "UPDATE platform_switches SET open=true WHERE platform='telegram' AND set_by='test-owner'")
    assert got["status"] == "revoked" and not got["token_stored"] and "Remove the bot" in got["at_the_platform"]
    assert sql(admin_engine, "SELECT 1 FROM platform_token_vault WHERE ref=:r AND (length(ciphertext) > 0 OR destroyed_at IS NULL)", r=ref) == []
    assert env["api"].telegram.health(who("publisher"), aid)["readiness"] == "NOT_CONNECTED" or env["api"].telegram.health(who("publisher"), aid)["blockers"][0]["code"] == "REVOKED"


# ---- posting on a server -----------------------------------------------------------------------------------------------------
def test_the_first_post_of_a_place_from_the_request_to_its_receipt(env, admin_engine):
    aid, chat, _ = connected(env, admin_engine)
    job = planned(env, admin_engine, P, aid)
    assert env["api"].engine.execute(W, job)["last_code"] == "UPLOADS_RUN_IN_WORKER"  # only the publisher worker sends
    assert env["s"].engine.execute(W, job)["last_code"] == "NEEDS_GO" and posted(env) == 0  # approved, but nobody released it
    released(env, job)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1} and posted(env) == 1
    j = job_of(env, job)
    (post,) = chat.posts
    assert j["platform_ref"] == f"{chat.id}:{post['message_id']}" and j["receipt"]["source"] == "PROVIDER" and j["receipt"]["synthetic"] is False
    assert post["caption"] == j["content"]["text"] and post["sha256"] == j["content"]["media_sha256"]  # exactly the approved words and file
    (s,) = sends(admin_engine, job)
    assert (s["state"], s["post_ref"], s["synthetic"]) == ("SENT", j["platform_ref"], False)
    (u,) = sql(admin_engine, "SELECT * FROM application_uploads WHERE account_id=:a", a=aid)
    assert (u["state"], u["canary"], u["video_id"]) == ("PUBLISHED", True, j["platform_ref"])
    assert env["api"].release.status(who("publisher"), job)["release"]["placement_url"] == f"https://t.me/c/{str(chat.id)[4:]}/{post['message_id']}"
    assert not due.send_due(env["s"]) and env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and posted(env) == 1  # a second dispatch is the same post
    # the next one waits until a person recorded the trial as passed
    second = planned(env, admin_engine, P, aid)
    assert code(released, env, second) == "TRIAL_WAITS"
    M.stage(admin_engine, "passed", P)
    released(env, second)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1} and len(chat.posts) == 2


@pytest.mark.parametrize("kind", ["video", "album"])
def test_a_film_and_an_album_leave_as_they_are(env, admin_engine, kind):
    aid, chat, _ = connected(env, admin_engine)
    job = planned(env, admin_engine, P, aid, mime="video/mp4", data=Y.mp4(seconds=30)) if kind == "video" else M.album(env, admin_engine, P, aid, [Y.jpeg(1080, 1080) for _ in range(3)])
    released(env, job)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"
    assert sends(admin_engine, job)[0]["kind"] == kind and len(chat.posts) == (1 if kind == "video" else 3) and posted(env) == 1
    c = job_of(env, job)["content"]
    assert [p["sha256"] for p in chat.posts] == (c.get("media_sha256s") or [c["media_sha256"]])


# ---- what stops a post -------------------------------------------------------------------------------------------------------
def ready(env, admin_engine, **kw) -> tuple[str, object, str, str]:
    aid, chat, key = connected(env, admin_engine)
    job = planned(env, admin_engine, P, aid, **kw)
    released(env, job)
    return aid, chat, key, job


@pytest.mark.parametrize(("what", "why", "attempts"), [("right", "ACCOUNT_RIGHT_MISSING", 1), ("group", "ACCOUNT_CHANNEL_MISMATCH", 1), ("key", "ACCOUNT_NEEDS_REAUTH", 1),
                                                       ("revoked", "ACCOUNT_NOT_CONNECTED", 0), ("closed", CLOSED_CODE, 0), ("takeover", "TAKEOVER_ACTIVE", 0)])
def test_what_is_lost_after_the_approval_holds_the_post(env, admin_engine, what, why, attempts):
    """R1.2, R2.8, R2.16: no other target is looked for, and what was lost is said."""
    aid, chat, key, job = ready(env, admin_engine)
    if what == "right":
        chat.may_post[int(key.partition(":")[0])] = False
    if what == "group":
        chat.type = "supergroup"
    if what == "key":
        env[P].ended.add(key)
    if what == "revoked":
        env["api"].telegram.revoke(who("publisher"), aid, "stop")
    if what == "closed":
        sql(admin_engine, "UPDATE platform_switches SET open=false WHERE platform='telegram' AND set_by='test-owner'")
    if what == "takeover":
        sql(admin_engine, "UPDATE brand_takeovers SET active=true, taken_by='test', taken_at=now(), reason='test' WHERE brand_id=:b", b=R.B)
    try:
        got = env["s"].engine.execute(W, job)
    finally:
        sql(admin_engine, "UPDATE platform_switches SET open=true WHERE platform='telegram' AND set_by='test-owner'")
        sql(admin_engine, "UPDATE brand_takeovers SET active=false, taken_by=NULL, taken_at=NULL, reason=NULL WHERE brand_id=:b", b=R.B)
    assert (got["state"], got["last_code"], got["attempts"]) == ("HELD", why, attempts), got
    assert posted(env) == 0 and chat.posts == [] and got["platform_ref"] is None
    if attempts:
        health = env["api"].telegram.health(who("publisher"), aid)
        assert not health["healthy"] and health["blockers"][0]["code"] == "NEEDS_REAUTH"
        # the person repairs it in Telegram and asks again: the route works once more
        chat.type = "channel"
        chat.may_post[int(key.partition(":")[0])] = True
        env[P].ended.clear()
        assert env["api"].telegram.check(who("publisher"), aid)["healthy"]


def test_a_wait_that_telegram_names_is_kept(env, admin_engine):
    """R2.2: the time to wait comes from Telegram, and nothing leaves before it is over."""
    _, chat, _, job = ready(env, admin_engine)
    env[P].retry_after, before = 3600, M.now()
    env[P].trouble.append(("sendPhoto", "429"))
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("FAILED_RETRYABLE", "RATE_LIMITED") and chat.posts == []
    assert sql(admin_engine, "SELECT next_attempt_at FROM publication_jobs WHERE job_id=CAST(:j AS uuid)", j=job)[0]["next_attempt_at"] >= before + timedelta(seconds=3590)
    assert code(env["s"].engine.execute, W, job) == "RETRY_NOT_DUE" and posted(env) == 1
    assert sends(admin_engine, job)[0]["state"] == "NOT_SENT"
    M.due_now(admin_engine, job)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED" and len(chat.posts) == 1
    assert [x["state"] for x in sends(admin_engine, job)] == ["NOT_SENT", "SENT"]


@pytest.mark.parametrize("trouble", ["lost-after", "lost", "500", "no-id"])
def test_an_unclear_send_is_never_repeated(env, admin_engine, trouble):
    """R2.1, R3.2: the answer is lost. Telegram cannot be asked for a post, so a person looks and says what is there."""
    aid, chat, _, job = ready(env, admin_engine)
    env[P].trouble.append(("sendPhoto", trouble))
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("RECONCILE_REQUIRED", "SEND_OUTCOME_UNKNOWN")
    assert sends(admin_engine, job)[0]["state"] == "UNCERTAIN" and posted(env) == 1
    assert code(env["s"].engine.execute, W, job) == "RECONCILIATION_REQUIRED"
    for _ in range(2):
        assert env["s"].engine.reconcile(W, job)["state"] == "RECONCILE_REQUIRED"
    assert not due.send_due(env["s"], again_s=600) and posted(env) == 1
    ad, c = env["api"].telegram_adapter, env["api"].telegram.connection(T1, aid)
    if chat.posts:  # it is there: the person gives its link
        ref = ad.reference(c, f"https://t.me/{chat.username}/{chat.posts[0]['message_id']}")
        assert ad.reference(c, "https://t.me/another_channel/5") is None and ad.reference(c, "-1009999999999:5") is None
        done = env["api"].engine.resolve(who("publisher"), job, published=True, platform_ref=ref, reason="I see it in the channel")
        assert (done["state"], done["platform_ref"], done["receipt"]["confirmed_by"]) == ("PUBLISHED", ref, "PERSON"), done
        assert sends(admin_engine, job)[0]["state"] == "SENT"
    else:  # it is not: a person looked and says so, and only then it may be sent once more
        assert code(env["api"].engine.resolve, W, job, published=False, platform_ref=None, reason="nothing there") == "HUMAN_PUBLISHER_REQUIRED"
        done = env["api"].engine.resolve(who("second"), job, published=False, platform_ref=None, reason="nothing in the channel")
        assert done["state"] in ("PENDING", "FAILED_RETRYABLE", "FAILED_TERMINAL", "HELD"), done
        assert sends(admin_engine, job)[0]["state"] == "NOT_SENT"
    assert posted(env) == 1


def test_a_post_of_another_job_or_channel_settles_nothing(env, admin_engine):
    aid, chat, _, job = ready(env, admin_engine)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"
    M.stage(admin_engine, "passed", P)
    second = planned(env, admin_engine, P, aid)
    released(env, second)
    env[P].trouble.append(("sendPhoto", "lost-after"))
    assert env["s"].engine.execute(W, second)["state"] == "RECONCILE_REQUIRED"
    first = f"{chat.id}:{chat.posts[0]['message_id']}"
    for ref in (first, "-1009999999999:5"):
        with pytest.raises(Exception):  # noqa: B017 - the engine names it; nothing may be settled
            env["api"].engine.resolve(who("publisher"), second, published=True, platform_ref=ref, reason="that one")
        assert job_of(env, second)["state"] == "RECONCILE_REQUIRED" and sends(admin_engine, second)[0]["state"] == "UNCERTAIN"


def test_a_photo_that_telegram_refuses_ends_the_job(env, admin_engine):
    """R2.16: refused media are a clear failure, never another try with another target."""
    _, chat, _, job = ready(env, admin_engine)
    env[P].trouble.append(("sendPhoto", "400"))
    got = env["s"].engine.execute(W, job)
    assert (got["state"], got["last_code"]) == ("FAILED_TERMINAL", "POST_REFUSED") and chat.posts == [] and posted(env) == 1


# ---- what is not approved, not ours, or does not fit --------------------------------------------------------------------------
@pytest.mark.parametrize(("make", "why"), [({"kind": "SANDBOX_SYNTHETIC"}, "REHEARSAL_APPROVAL"), ({"decision": "PENDING"}, "APPROVAL_NOT_GO"), ({"words_kind": "deterministic"}, "SAMPLE_WORDS"),
                                           ({"mime": "application/pdf", "data": b"%PDF-1.4 made up"}, "FILE_TYPE_NOT_SUPPORTED")])
def test_a_piece_that_is_not_approved_is_never_planned(env, admin_engine, make, why):
    aid, *_ = connected(env, admin_engine)
    assert code(planned, env, admin_engine, P, aid, **make) == why


def test_a_file_without_rights_for_telegram_stays_here(env, admin_engine):
    aid, *_ = connected(env, admin_engine)
    assert code(planned, env, admin_engine, P, aid, cleared=False) == "RIGHTS_NOT_CLEARED"
    # the rights of one platform are not those of another
    approval, _ = M.made(env, admin_engine, "facebook", data=M.png())
    assert code(channel_posts.plan, env["api"].engine, who("publisher"), P, approval_id=approval, account_id=aid, idempotency_key="k-other-rights", decisions=M.decided(P)) == "RIGHTS_NOT_CLEARED"


def test_the_preview_shows_exactly_what_leaves_and_its_words_are_measured(env, admin_engine):
    aid, *_ = connected(env, admin_engine)
    approval, s = M.made(env, admin_engine, P, data=M.png())
    seen = channel_posts.preview(env["api"].engine, who("publisher"), P, approval_id=approval, account_id=aid, decisions=M.decided(P))
    assert (seen["visibility"], seen["files"][0]["width"], seen["channel"]["status"]) == ("public", 1080, "connected") and s["title"] in seen["text"]
    ask = lambda **kw: channel_posts.plan(env["api"].engine, who("publisher"), P, approval_id=approval, account_id=aid, idempotency_key="k-seen-1", **{"decisions": M.decided(P), **kw})
    assert code(ask, seen="0" * 64) == "PREVIEW_CHANGED" and code(ask, decisions={}) == "DECISION_MISSING"
    assert code(ask, decisions={"paid_promotion": False, "privacy_status": "private"}) == "NOT_ON_THIS_PLATFORM"
    made, job = ask(seen=seen["content_sha256"])
    again, same = ask(seen=seen["content_sha256"])
    assert made and not again and same["job_id"] == job["job_id"]


# ---- a rehearsal -------------------------------------------------------------------------------------------------------------
def test_a_rehearsal_is_made_up_and_a_stand_in_never_answers_for_a_real_release(env, admin_engine):
    aid, chat, _ = connected(env, admin_engine, which="rehearsal")
    said = M.words()
    job = M.rehearsed(env, admin_engine, aid, {"text": said, "media_type": "none", "paid_promotion": False})
    got = env["rehearsal"].engine.execute(W, job)
    assert got["receipt"], (got["state"], got["last_code"])
    assert (got["state"], got["receipt"]["source"], got["receipt"]["synthetic"]) == ("PUBLISHED", "SYNTHETIC", True), got
    assert chat.posts[0]["text"] == said
    # what nobody approved goes nowhere, also not to the stand-in
    bare = M.rehearsed(env, admin_engine, aid, {"text": M.words(), "media_type": "none", "paid_promotion": False}, approved=False)
    assert env["rehearsal"].engine.execute(W, bare)["last_code"] == "APPROVAL_REQUIRED" and len(chat.posts) == 1
    # the server never uses the connection of the stand-in, and a real piece never goes to the stand-in
    assert env["api"].telegram.health(who("publisher"), aid)["connection"]["synthetic"]
    real = planned(env, admin_engine, P, aid)
    assert env["rehearsal"].engine.execute(W, real)["last_code"] == "WAITS_FOR_RELEASE" and len(chat.posts) == 1


@pytest.mark.parametrize(("content", "why"), [({"text": "x" * 4097, "media_type": "none"}, "TEXT_TOO_LONG"), ({"text": "", "media_type": "none"}, None)])
def test_what_does_not_fit_is_refused_when_it_is_planned(env, admin_engine, content, why):
    aid, *_ = connected(env, admin_engine, which="rehearsal")
    assert code(M.rehearsed, env, admin_engine, aid, {**content, "paid_promotion": False}) in ("CONTENT_INVALID", "FORMAT_INVALID", "VALIDATION_FAILED", why)


# ---- the way out -------------------------------------------------------------------------------------------------------------
def test_the_real_way_is_shut_as_shipped_and_under_test(env):
    url = f"{api.HOST}/bot{M.KEY}/sendMessage"
    asked: list[str] = []

    def send(method, url, **_):
        asked.append(url)
        raise AssertionError("a request left")

    def tried(environ, *, at=send, u=url, uploads=True, record=M.allowed) -> str:
        cfg = load_channel_config(P, environ.get)
        t = GuardedTransport(cfg, "Telegram", api.act, environ=environ, record=record, uploads_flag=uploads, **({"send": at} if at else {}))
        with pytest.raises(TransportDisabled) as e:
            t.request("POST", u, form={})
        assert M.KEY not in str(e.value)
        return str(e.value)

    assert "BN_TELEGRAM_PUBLISH_ENABLED is not 1" in tried({"BN_ENV": "staging"})
    assert "BN_TELEGRAM_PUBLISH_ENABLED is not 1" in tried({"BN_ENV": "staging", "BN_TELEGRAM_CONNECT_ENABLED": "1"})
    assert "staging or production" in tried({**M.SERVER, "BN_ENV": "dev"})
    assert "only the publisher worker" in tried(M.SERVER, uploads=False)
    assert "never used under test" in tried(M.SERVER, at=None)
    assert "no request the application makes" in tried(M.SERVER, u=f"{api.HOST}/bot{M.KEY}/deleteMessage")
    assert "no request the application makes" in tried(M.SERVER, u=url.replace("api.telegram.org", "example.org"))
    assert "approved record" in tried(M.SERVER, record=None)
    assert "not recorded" in tried(M.SERVER, record=lambda k, a: ("X", "not recorded"))
    assert asked == []


def test_an_error_of_the_way_out_never_carries_the_key():
    class Broken:
        name, synthetic = "real", False

        def request(self, method, url, **_):
            raise TransportError(f"could not reach {url}")

    with pytest.raises(ChannelApiError) as e:
        api.TelegramApi(Broken(), M.KEY).me()
    assert e.value.code == "NO_ANSWER" and M.KEY not in repr(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


def test_another_client_sees_neither_the_connection_nor_the_send(env, admin_engine, db):
    *_, job = ready(env, admin_engine)
    env["s"].engine.execute(W, job)
    with db.scoped(R.OTHER) as conn:
        for t in ("channel_connections", "channel_sends", "channel_oauth_sessions", "channel_readings"):
            assert conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() == 0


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
