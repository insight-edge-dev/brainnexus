"""Telegram and Facebook over the API (Mission 48; PROPOSED), several routes beside each other, and WhatsApp that stays with a person.

R2.4: what stops one route does not stop another. B-15 (R1.4, R2.5, R2.15): the application has no way to post into a WhatsApp channel, says so, and a
person posts. The stand-ins of the platforms answer; nothing leaves this computer.
"""

from __future__ import annotations

import secrets
import threading
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.publishing import progress
from brain_nexus.publishing.destinations import NAMES
from brain_nexus.publishing.engine import due
from brain_nexus.publishing.platforms.channel_figures import ChannelFigures, read_due
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE, DESCRIPTORS
from brain_nexus.publishing.policy import Policies
from brain_nexus.publishing.routes import ROUTES
from brain_nexus.tests import m48_channels as M
from brain_nexus.tests import test_m44_from_approved as F
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m47_application_uploads as U
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.m48_channels import W, code, job_of, planned, released, sql, who

PUB, ED, VIEW, FAR, OWNER = (secrets.token_urlsafe(32) for _ in range(5))
TABLE = {PUB: {"actor_id": "m44rel-publisher", "roles": ["publisher"], "tenant_id": T1, "brand_id": R.B, "human": True, "user_id": R.USERS["publisher"]},
         ED: {"actor_id": "m48-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": R.B, "human": True},
         VIEW: {"actor_id": "m48-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": R.B, "human": True},
         FAR: {"actor_id": "m48-far", "roles": ["publisher", "tenant_admin"], "tenant_id": T2, "brand_id": None, "human": True},
         OWNER: {"actor_id": "m48-owner", "roles": ["platform_admin"], "tenant_id": "platform-operator", "brand_id": None, "human": True}}
H = {k: {"Authorization": f"Bearer {t}"} for k, t in (("pub", PUB), ("ed", ED), ("view", VIEW), ("far", FAR), ("owner", OWNER))}
TG, FB, JOBS = "/sandbox/v1/telegram", "/sandbox/v1/facebook", "/sandbox/v1/publishing/jobs"


class SignedIn(DevTokenAuthenticator):
    """The publisher is signed in with an own account, not with a shared key."""

    def authenticate(self, authorization):
        return who("publisher") if authorization == f"Bearer {PUB}" else super().authenticate(authorization)


@pytest.fixture(scope="module")
def world(db, settings, admin_engine):
    with M.world(db, settings, admin_engine) as w:
        clients = {}
        for name in ("api", "rehearsal"):
            app = create_app(settings=settings, db=db, authn=SignedIn(TABLE))
            app.state.publishing_services = w[name]
            clients[name] = TestClient(app)
        yield {**w, "http": clients["api"], "practice": clients["rehearsal"]}


@pytest.fixture
def env(world, admin_engine):
    for p in M.PLATFORMS:
        world[p].trouble.clear()
        world[p].ended.clear()
        world[p].seen.clear()
    yield world
    M.forget(admin_engine)


def telegram(env, admin_engine, http: str = "http") -> tuple[str, str]:
    aid, key, name = M.account(admin_engine, "telegram"), M.key(), f"calm_{uuid.uuid4().hex[:10]}"
    env["telegram"].channel(name, bot=key)
    r = env[http].post(f"{TG}/accounts/{aid}/connect", headers=H["pub"], json={"bot_token": key, "channel": f"https://t.me/{name}"})
    assert r.status_code == 201 and key not in r.text and "vault" not in r.text, r.text
    return aid, key


def facebook(env, admin_engine, http: str = "http") -> str:
    aid = M.account(admin_engine, "facebook")
    st = env[http].post(f"{FB}/accounts/{aid}/oauth/start", headers=H["pub"], json={"with_figures": True}).json()
    page = env["facebook"].page(f"Page {aid}")
    env["facebook"].person(aid, page)
    got = env[http].post(f"{FB}/oauth/callback", headers=H["pub"], json={"state": st["state"], "code": env["facebook"].authorize(st["scopes"], aid)})
    assert got.status_code == 200 and "standin" not in got.text, got.text
    r = env[http].post(f"{FB}/oauth/{got.json()['session_id']}/choose", headers=H["pub"], json={"page_id": page})
    assert r.status_code == 200 and "standin" not in r.text and r.json()["external_id"] == page, r.text
    return aid


def test_a_channel_is_connected_checked_and_taken_back_over_the_api(env, admin_engine):
    c = env["http"]
    aid, key = telegram(env, admin_engine)
    h = c.get(f"{TG}/accounts/{aid}/health", headers=H["ed"]).json()
    assert h["readiness"] == "CONNECTED_RELEASE_NEEDED" and h["blockers"] == [{"code": "RELEASE_NEEDED", "detail": "every post needs a named GO or a standing permission"}]
    assert [x["account_id"] for x in c.get(f"{TG}/connections", headers=H["ed"]).json()["items"]] == [aid]
    env["telegram"].ended.add(key)
    bad = c.post(f"{TG}/accounts/{aid}/check", headers=H["pub"]).json()
    assert bad["readiness"] == "UNHEALTHY" and "make a new key in Telegram" in bad["blockers"][0]["detail"]
    assert c.post(f"{TG}/accounts/{aid}/check", headers=H["ed"]).json()["error_code"] == "FORBIDDEN"
    r = c.post(f"{TG}/accounts/{aid}/revoke", headers=H["pub"], json={"reason": "we stop"}).json()
    assert r["status"] == "revoked" and r["token_stored"] is False and "Telegram" in r["at_the_platform"]
    # what is typed wrong is told without repeating the key
    bad = c.post(f"{TG}/accounts/{aid}/connect", headers=H["pub"], json={"bot_token": "123456:" + "x" * 300, "channel": "@abcd"})
    assert bad.status_code == 422 and "xxxx" not in bad.text


@pytest.mark.parametrize("path", [f"{TG}/accounts/{{a}}/health", f"{FB}/accounts/{{f}}/health", f"{TG}/accounts/{{a}}/figures"])
def test_another_client_and_a_client_account_get_nothing(env, admin_engine, path):
    a, _ = telegram(env, admin_engine)
    f = facebook(env, admin_engine)
    url, c = path.format(a=a, f=f), env["http"]
    assert c.get(url, headers=H["far"]).status_code == 404 and c.get(url, headers=H["view"]).status_code == 403 and c.get(url).status_code in (401, 403)
    assert c.get(f"{TG}/connections", headers=H["far"]).json()["items"] == []
    assert c.post(f"{FB}/accounts/{f}/revoke", headers=H["far"], json={"reason": "not mine"}).status_code == 404
    # a platform administrator who names the client may take an access back
    assert c.post(f"{FB}/accounts/{f}/revoke?tenant_id={T1}", headers=H["owner"], json={"reason": "stop it"}).json()["status"] == "revoked"


def test_a_piece_is_previewed_planned_and_settled_with_the_link_of_its_post(env, admin_engine):
    M.stage(admin_engine, "canary", "telegram")
    try:
        c, (aid, _) = env["http"], telegram(env, admin_engine)
        approval, _ = M.made(env, admin_engine, "telegram", data=M.png())
        body = {"approval_id": approval, "account_id": aid, "paid_promotion": False}
        seen = c.post(f"{TG}/jobs/preview", headers=H["pub"], json=body)
        assert seen.status_code == 200, seen.text
        seen = seen.json()
        assert seen["visibility"] == "public" and seen["files"][0]["mime_type"] == "image/png" and seen["channel"]["status"] == "connected"
        assert c.post(f"{TG}/jobs/preview", headers=H["pub"], json={**body, "privacy_status": "private"}).json()["error_code"] == "NOT_ON_THIS_PLATFORM"
        assert c.post(f"{FB}/jobs/preview", headers=H["pub"], json=body).status_code == 409  # this account is no Facebook account
        key = {**H["pub"], "Idempotency-Key": f"k-{uuid.uuid4()}"}
        made = c.post(f"{TG}/jobs/from-approval", headers=key, json={**body, "content_sha256": seen["content_sha256"]})
        assert made.status_code == 201, made.text
        assert c.post(f"{TG}/jobs/from-approval", headers=key, json={**body, "content_sha256": seen["content_sha256"]}).status_code == 200
        job = made.json()["job_id"]
        assert c.get(f"{TG}/jobs/{job}/package", headers=H["ed"]).json()["text"] == seen["text"]
        assert c.get(f"{FB}/jobs/{job}/package", headers=H["ed"]).json()["error_code"] == "NOT_A_FACEBOOK_JOB"
        st = c.get(f"{TG}/jobs/{job}/release", headers=H["ed"]).json()
        assert st["upload"]["switched_on"] and [m["code"] for m in st["upload"]["missing"]] == ["NEEDS_GO"]
        no = c.post(f"{TG}/jobs/{job}/release", headers=H["pub"], json={"reason": "by hand", "channel_url": "https://t.me/c/1234567890"})
        assert no.status_code == 409 and no.json()["error_code"] == "MANUAL_RELEASE_CLOSED", no.text
        released(env, job)
        env["telegram"].trouble.append(("sendPhoto", "lost-after"))
        assert env["s"].engine.execute(W, job)["state"] == "RECONCILE_REQUIRED"
        chat = next(x for x in env["telegram"].chats.values() if x.posts and x.username)
        settle = lambda ref: c.post(f"{JOBS}/{job}/resolve", headers=H["pub"], json={"published": True, "platform_ref": ref, "reason": "I see it"})
        assert settle("https://t.me/somebody_else/5").json()["error_code"] == "POST_LINK_INVALID"
        done = settle(f"https://t.me/{chat.username}/{chat.posts[-1]['message_id']}")
        assert done.status_code == 200 and done.json()["state"] == "PUBLISHED" and done.json()["platform_ref"].endswith(f":{chat.posts[-1]['message_id']}"), done.text
    finally:
        M.stage(admin_engine, "passed", "telegram")


def standing(env, aid: str, fmt: str) -> dict:
    """The rules of the channel, and the standing permission of the person who gives the GO."""
    p = Policies(env["api"].release)
    p.save(who("go"), aid, {}, reason="what may go out here", expected_version={x["account_id"]: x for x in p.view(who("publisher"), R.B)}[aid]["version"])
    return env["api"].live.authorize(who("go"), aid, fmt=fmt, visibility="public", per_day=2, in_all=3, expires_at=U.NOW() + timedelta(days=30),
                                     reason="ordinary posts", confirmed=True)


def test_one_route_that_is_closed_does_not_stop_the_other(env, admin_engine):
    """R2.4: Telegram posts at the planned time on its standing permission, Facebook on a named GO, WhatsApp waits for a person; each has its own state."""
    tg, fb = telegram(env, admin_engine)[0], facebook(env, admin_engine)
    M.stage(admin_engine, "canary", "telegram")
    first = planned(env, admin_engine, "telegram", tg)
    released(env, first)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1}
    M.stage(admin_engine, "passed", "telegram")
    g = standing(env, tg, job_of(env, first)["format"])
    M.stage(admin_engine, "canary", "facebook")
    try:
        one, two = planned(env, admin_engine, "telegram", tg, at=(at := U.in_a_moment(admin_engine) + timedelta(seconds=6))), planned(env, admin_engine, "facebook", fb)
        approval, account, *_ = F.piece(env, admin_engine)
        by_hand = F.plan({"s": env["api"]}, approval, account)[1]["job_id"]
        released(env, two)
        sql(admin_engine, "UPDATE platform_switches SET open=false WHERE platform='telegram' AND set_by='test-owner'")
        U.wait_for(admin_engine, at)
        assert env["s"].engine.execute(W, by_hand)["state"] == "HELD"
        assert due.send_due(env["s"]) == {"HELD": 1, "PUBLISHED": 1}
        assert (job_of(env, one)["state"], job_of(env, one)["last_code"], job_of(env, two)["state"]) == ("HELD", CLOSED_CODE, "PUBLISHED")
        sql(admin_engine, "UPDATE platform_switches SET open=true WHERE platform='telegram' AND set_by='test-owner'")
        assert due.send_due(env["s"], again_s=0) == {"PUBLISHED": 1}  # it waited, and goes on
        (u,) = sql(admin_engine, "SELECT basis, authorization_id FROM application_uploads WHERE job_id=CAST(:j AS uuid)", j=one)
        assert (u["basis"], str(u["authorization_id"])) == ("STANDING", g["authorization_id"]) and job_of(env, by_hand)["state"] == "HELD"
    finally:
        sql(admin_engine, "UPDATE platform_switches SET open=true WHERE platform='telegram' AND set_by='test-owner'")
        M.stage(admin_engine, "passed", "facebook")


def test_figures_are_what_the_platform_says_and_nothing_else(env, admin_engine):
    tg, fb = telegram(env, admin_engine)[0], facebook(env, admin_engine)
    c = env["http"]
    assert c.get(f"{TG}/accounts/{tg}/figures", headers=H["ed"]).json()["items"] == []
    (x,) = c.post(f"{TG}/accounts/{tg}/figures", headers=H["ed"]).json()["items"]
    assert (x["level"], x["figures"], x["not_reported"], x["synthetic"]) == ("channel", {"members": 120}, {}, False)
    env["telegram"].trouble.append(("getChatMemberCount", "500"))
    (x,) = c.post(f"{TG}/accounts/{tg}/figures", headers=H["ed"]).json()["items"]
    assert x["figures"] == {"members": None} and "gave no number" in x["not_reported"]["members"]
    M.stage(admin_engine, "canary", "facebook")
    try:
        job = planned(env, admin_engine, "facebook", fb)
        released(env, job)
        assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"
    finally:
        M.stage(admin_engine, "passed", "facebook")
    (x,) = c.post(f"{FB}/accounts/{fb}/figures", headers=H["ed"]).json()["items"]
    assert x["level"] == "post" and x["figures"]["post_media_view"] == 7 and x["job_id"] == job
    assert read_due(env["s"]) == {"read": 2, "not_read": 0}
    assert code(ChannelFigures(env["api"].telegram_adapter).fetch, who("reviewer"), tg) == "FORBIDDEN"


class NotAsked:
    """The figures of YouTube: whoever looks at them fails."""

    def __getattr__(self, name):
        raise AssertionError(f"YouTube was asked: {name}")


def round_of(services, monkeypatch):
    """What the worker does in one round of its figures loop; ``None``: the loop does not start."""
    got = {}
    monkeypatch.setattr(due, "_loop", lambda _n, _s, _d, _l, once, *_a, **_kw: got.setdefault("once", once))
    monkeypatch.setattr(services, "youtube_analytics", NotAsked())
    due.start_figures_loop(services, threading.Event(), {}.get)
    return got.get("once")


def test_the_figures_loop_asks_only_where_the_own_switch_is_on(env, admin_engine, db, settings, monkeypatch):
    tg, fb = telegram(env, admin_engine)[0], facebook(env, admin_engine)
    asked = lambda: sorted(str(r["account_id"]) for r in sql(admin_engine, "SELECT account_id FROM channel_readings WHERE account_id = ANY(:a)", a=[tg, fb]))
    standins = {p: env[p] for p in M.PLATFORMS}
    for p in M.PLATFORMS:
        env[p].seen.clear()
    off = M.on_a_server(db, settings, env["assets"], standins, uploads=True, environ={k: v for k, v in M.SERVER.items() if "PUBLISH" not in k})
    assert round_of(off, monkeypatch) is None  # and even when somebody starts it:
    assert due.read_figures(off) == read_due(off) == {"read": 0, "not_read": 0}
    assert asked() == [] and not env["telegram"].seen and not env["facebook"].seen
    one = M.on_a_server(db, settings, env["assets"], standins, uploads=True, environ={k: v for k, v in M.SERVER.items() if "PUBLISH" not in k or "TELEGRAM" in k})
    assert one.live.on("telegram") and not one.live.on("facebook") and not one.live.on("youtube")
    assert round_of(one, monkeypatch)() == ({"read": 0, "not_read": 0}, {"read": 1, "not_read": 0})
    assert asked() == [tg] and env["telegram"].seen and not env["facebook"].seen
    # a channel whose connection was taken back is not asked either
    env["api"].telegram.revoke(who("publisher"), tg, "we stop")
    env["telegram"].seen.clear()
    assert read_due(one) == {"read": 0, "not_read": 0} and not env["telegram"].seen


@pytest.mark.parametrize(("platform", "receipt", "label"), [
    ("facebook", "private", "Posted, not public"), ("telegram", "public", "Published"), ("youtube", "private", "Uploaded, private")])
def test_where_a_post_stands_is_told_in_the_words_of_its_platform(platform, receipt, label):
    job = {"platform": platform, "state": "PUBLISHED", "synthetic": False, "platform_ref": "x", "receipt": {"source": "PROVIDER", "privacy_status": receipt}}
    now = progress.of(job, progress.HUMAN)
    assert now["label"] == label and ("YouTube" in now["text"]) is (platform == "youtube")
    waits = progress.of({**job, "state": "PENDING"}, progress.HUMAN, {"state": "GO", "way": "application", "expires_at": U.NOW() + timedelta(hours=1)})
    assert waits["key"] == "WILL_BE_SENT" and ("upload" in waits["text"]) is (platform == "youtube")


def test_the_practice_sign_in_works_over_the_api_and_is_marked(env, admin_engine):
    c, aid = env["practice"], M.account(admin_engine, "facebook")
    st = c.post(f"{FB}/accounts/{aid}/oauth/start", headers=H["pub"], json={}).json()
    said = c.post(f"{FB}/oauth/practice-consent", headers=H["pub"], json={"state": st["state"]}).json()
    got = c.post(f"{FB}/oauth/callback", headers=H["pub"], json={"state": st["state"], "code": said["code"]}).json()
    assert c.post(f"{FB}/oauth/{got['session_id']}/give-up", headers=H["pub"]).status_code == 204
    assert c.post(f"{FB}/oauth/{got['session_id']}/choose", headers=H["pub"], json={"page_id": got["pages"][0]["page_id"]}).json()["error_code"] == "NOTHING_TO_CHOOSE"
    assert got["synthetic"] and c.get(f"{FB}/accounts/{aid}/health", headers=H["ed"]).json()["readiness"] == "NOT_CONNECTED"
    assert env["http"].post(f"{FB}/oauth/practice-consent", headers=H["pub"], json={"state": st["state"]}).json()["error_code"] == "MOCK_CONSENT_UNAVAILABLE"


# ---- B-15: WhatsApp channels stay with a person --------------------------------------------------------------------------------
def test_whatsapp_channels_stay_with_a_person(env, admin_engine):
    """R1.4, R2.5, R2.15: no route, no switch and no request of the application posts there, and it says so."""
    assert "whatsapp" not in ROUTES and "whatsapp" not in M.PLATFORMS
    approval, account, *_ = F.piece(env, admin_engine)
    job = F.plan({"s": env["api"]}, approval, account)[1]["job_id"]
    for s in (env["s"], env["api"]):
        assert s.live.on("whatsapp") is False and s.live.sends("whatsapp") is False
    assert code(env["api"].release.request, who("publisher"), job, reason="let the application post", way="application") in ("LIVE_PUBLISHING_OFF", "MANUAL_RELEASE_CLOSED", "WAY_NOT_POSSIBLE", "NO_UPLOAD_HERE")
    got = env["s"].engine.execute(W, job)
    assert got["state"] == "HELD" and got["receipt"] is None  # it waits for the person who posts it
    assert not any(j == job for j in [str(r["job_id"]) for r in sql(admin_engine, "SELECT job_id FROM application_uploads")])
    assert sql(admin_engine, "SELECT 1 FROM pg_proc WHERE proname='publishing_route' AND (publishing_route('whatsapp')->>'sends')::boolean") == []
    assert NAMES["whatsapp"] and DESCRIPTORS["whatsapp"].state == "ENABLED_PLANNING"


@pytest.mark.parametrize("platform", ["instagram", "x", "google_seo", "website"])
def test_what_nobody_ordered_stays_closed(platform):
    assert platform not in ROUTES and DESCRIPTORS[platform].state != "ENABLED_PLANNING"
