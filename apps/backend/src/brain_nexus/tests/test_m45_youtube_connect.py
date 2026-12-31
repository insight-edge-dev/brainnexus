"""Mission 45: connecting a YouTube channel is separate from publishing. A stand-in for Google; no network.

The switch opens four requests and nothing else, only on a server, only in the API. The connection made here is stored as a
real one on purpose (that is what is tested) and ended again by its test.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
import yaml
from sqlalchemy import text

from brain_nexus.config import hardening
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.engine.factory import build_services, default_transport
from brain_nexus.publishing.youtube.config import load_youtube_config
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.publishing.youtube.transport import ConnectOnlyTransport, TransportDisabled, connect_allowed
from brain_nexus.tests import test_m39_yt_api as M
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.workflows import worker_main

env = M.env
SERVER = {"BN_ENV": "staging"}
TOKEN, REVOKE = "https://oauth2.googleapis.com/token", "https://oauth2.googleapis.com/revoke"
CHANNELS = "https://www.googleapis.com/youtube/v3/channels"


def OK(_key, _act):  # what the approved record of the connector says; test_m46_connector_records asks for the real one
    return None


def who(actor="actor-connect", tenant=T1, brand=M.B, roles=("publisher",), human=True):
    return Principal(actor_id=actor, roles=frozenset(roles), scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None), human=human)


class Google:
    """The stand-in: remembers every request that left the process."""

    def __init__(self):
        self.mock, self.seen = MockGoogleTransport(), []

    def __call__(self, method, url, **kw):
        self.seen.append((method, url))
        return self.mock.request(method, url, **kw)


# ---- the switch ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("flag", "where", "ok"), [
    (True, "staging", True), (True, "production", True), (False, "production", False), (True, "dev", False), (True, "test", False)])
def test_the_switch_is_off_by_default_and_only_for_a_server(flag, where, ok):
    assert connect_allowed(flag, {"BN_ENV": where})[0] is ok
    assert load_youtube_config({}.get).connect_flag is False


def test_it_does_not_open_and_does_not_need_paid_providers():
    assert connect_allowed(True, {**SERVER, "BN_PROVIDER_REAL_ENABLED": "0"})[0]
    assert default_transport(load_youtube_config({"BN_YOUTUBE_CONNECT_ENABLED": "1"}.get)).synthetic  # this is no server


@pytest.mark.parametrize(("method", "url", "kw"), [
    ("POST", "https://www.googleapis.com/upload/youtube/v3/videos", {"params": {"uploadType": "resumable"}, "json_body": {}}),
    ("PUT", "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=1", {"body": b"x"}),
    ("POST", "https://www.googleapis.com/youtube/v3/videos", {"json_body": {}}),
    ("DELETE", "https://www.googleapis.com/youtube/v3/videos", {"params": {"id": "x"}}),
    ("GET", "https://www.googleapis.com/youtube/v3/videos", {"params": {"id": "x"}}),
    ("GET", CHANNELS, {"params": {"id": "UCx"}}), ("GET", CHANNELS, {}), ("POST", CHANNELS, {"params": {"mine": "true"}}),
    ("PUT", CHANNELS, {"json_body": {}}), ("GET", CHANNELS + "/", {"params": {"mine": "true"}}),
    ("GET", "https://youtubeanalytics.googleapis.com/v2/reports", {"params": {"ids": "channel==MINE"}}),
    ("POST", TOKEN, {"form": {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer"}}),
    ("POST", TOKEN, {"form": {"grant_type": "refresh_token"}, "params": {"x": "1"}}),
    ("POST", REVOKE, {"form": {"token": "x", "more": "y"}}), ("POST", REVOKE, {"form": {"token": "x"}, "json_body": {}}),
    ("POST", "http://oauth2.googleapis.com/token", {"form": {"grant_type": "refresh_token"}}),
    ("POST", "https://oauth2.googleapis.com.example.test/token", {"form": {"grant_type": "refresh_token"}}),
])
def test_everything_but_connecting_is_refused_before_it_leaves(method, url, kw):
    google = Google()
    with pytest.raises(TransportDisabled):
        ConnectOnlyTransport(True, SERVER, send=google, record=OK).request(method, url, **kw)
    assert google.seen == []


def test_off_means_off_and_the_real_way_out_is_never_used_under_test():
    google, renew = Google(), {"form": {"grant_type": "refresh_token", "refresh_token": "x"}}
    for t in (ConnectOnlyTransport(False, SERVER, send=google, record=OK), ConnectOnlyTransport(True, {"BN_ENV": "dev"}, send=google, record=OK),
              ConnectOnlyTransport(True, SERVER)):
        with pytest.raises(TransportDisabled):
            t.request("POST", TOKEN, **renew)
    assert google.seen == []


# ---- who may hold it -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("role", sorted(worker_main.ROLES))
def test_no_worker_starts_with_the_switch(role):
    assert [x for x in worker_main.guard(role, {"BN_YOUTUBE_CONNECT_ENABLED": "1"}) if "BN_YOUTUBE_CONNECT_ENABLED" in x]
    assert not [x for x in worker_main.guard(role, {"BN_YOUTUBE_CONNECT_ENABLED": "0"}) if "BN_YOUTUBE_CONNECT_ENABLED" in x]
    assert [x for x in worker_main.guard(role, {"BN_CALLBACK_KEY_SHOP": "x" * 32}) if "BN_CALLBACK_KEY_SHOP" in x]


def test_the_configuration_check_names_what_is_missing_and_no_value():
    full = {"GOOGLE_CLIENT_ID": "id-1", "GOOGLE_CLIENT_SECRET": "hidden-1", "GOOGLE_REDIRECT_URI": M.REDIRECT, "BN_YOUTUBE_TOKEN_KEY": "ab" * 32}

    def said(env):
        got = hardening.check(env)
        assert "hidden-1" not in str(got) and "ab" * 32 not in str(got)
        return got["youtube_connect"], [x for x in got["refusals"] if "BN_YOUTUBE_CONNECT_ENABLED" in x]

    assert said({**SERVER}) == ({"enabled": False, "missing": list(hardening.CONNECT_NEEDS)}, [])
    assert said({**SERVER, **full, "BN_YOUTUBE_CONNECT_ENABLED": "1"}) == ({"enabled": True, "missing": []}, [])
    assert "BN_YOUTUBE_TOKEN_KEY" in said({**SERVER, **full, "BN_YOUTUBE_TOKEN_KEY": "", "BN_YOUTUBE_CONNECT_ENABLED": "1"})[1][0]
    assert said({"BN_ENV": "dev", **full, "BN_YOUTUBE_CONNECT_ENABLED": "1"})[1] and said({**SERVER, "BN_YOUTUBE_CONNECT_ENABLED": "yes"})[1]


def test_the_template_gives_switch_and_keys_to_the_api_alone():
    from brain_nexus.tests.test_m39i_deploy_templates import DEPLOY, _tc

    tc = _tc()
    f = yaml.safe_load((tc.TOPO / "compose.youtube-connect.yml").read_text(encoding="utf-8"))
    api = f["services"]["backend"]
    assert list(f) == ["services"] and list(f["services"]) == ["backend"] and set(api) == {"environment", "env_file"}
    assert api["environment"]["BN_YOUTUBE_CONNECT_ENABLED"] == "${BN_YOUTUBE_CONNECT_ENABLED:-0}"
    for other in (*tc.TOPO.glob("compose*.yml"), DEPLOY / "compose.yml", DEPLOY / "backend.config.env.example"):
        assert other.name == "compose.youtube-connect.yml" or "YOUTUBE_CONNECT" not in other.read_text(encoding="utf-8")

    def p16(**services):
        cfg = {"services": {k: {"environment": e} for k, e in services.items()}, "networks": {}}
        return [x for x in tc.check_project(cfg, kind="app", env_name="staging") if x.startswith("P16")]

    off = {"BN_YOUTUBE_CONNECT_ENABLED": "0", "BN_YOUTUBE_REAL_TRANSPORT": "0", "BN_LIVE_PUBLISHING": "0", "BN_PROVIDER_REAL_ENABLED": "0",
           "BN_TELEGRAM_CONNECT_ENABLED": "0", "BN_FACEBOOK_CONNECT_ENABLED": "0"}
    assert p16(backend=off) == [] and p16(backend={}) == []
    assert len(p16(backend={**off, "BN_YOUTUBE_CONNECT_ENABLED": "1"})) == 1
    assert len(p16(backend={**off, "BN_LIVE_PUBLISHING": "1"})) == 1
    for k in ("BN_TELEGRAM_CONNECT_ENABLED", "BN_FACEBOOK_CONNECT_ENABLED"):
        assert len(p16(backend={**off, k: "1"})) == 1 and p16(backend=off, **{"worker-core": {k: "0"}})
    assert len(p16(backend=off, frontend={"BN_YOUTUBE_TOKEN_KEY": "x"})) == 1


# ---- the whole way, against the stand-in ----------------------------------------------------------------------------
@pytest.fixture
def server(env, db, settings):
    google = Google()
    tr = ConnectOnlyTransport(True, SERVER, send=google, record=OK)
    return google, build_services(db, settings, config=load_youtube_config({**M.CFG, "GOOGLE_CLIENT_SECRET": "stand-in", "BN_YOUTUBE_CONNECT_ENABLED": "1"}.get),
                                  transport=tr, assets=env["assets"])


def connect(google, s, account, p=None, **kw):
    p = p or who()
    st = s.youtube.start(p, account, redirect_uri=None)
    assert (st["synthetic"], st["transport"]) == (False, "connect-only")
    code = google.mock.authorize(code_challenge=st["code_challenge"], scopes=kw.get("scopes"), seed=kw.get("seed") or uuid.uuid4().hex)
    return s.youtube.callback(p, state=st["state"], code=code, error=None, redirect_uri=M.REDIRECT)


def authorization(admin_engine, account):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT authorization_state, status, live_enabled FROM social_accounts WHERE account_id=:a"), {"a": account}).one()


def test_a_channel_is_connected_renewed_and_ended_while_nothing_can_be_published(server, env, admin_engine):
    google, s = server
    acc = M._account(admin_engine, f"m45-yt-{uuid.uuid4().hex[:8]}")
    got = connect(google, s, acc)
    assert (got["status"], got["synthetic"], got["live_enabled"]) == ("connected", False, False)
    assert "token" not in {k for k, v in got.items() if isinstance(v, str)} and got["token_stored"] is True
    assert authorization(admin_engine, acc) == ("authorized", "draft", False)
    health = s.youtube.health(who(), acc)
    assert health["readiness"] == "CONNECTED_PUBLISHING_OFF" and "LIVE_PUBLISHING_OFF" in {b["code"] for b in health["blockers"]}
    s.youtube.access_token(T1, acc, force_refresh=True)
    assert set(google.seen) == {("POST", TOKEN), ("GET", CHANNELS)}

    # a practice job on this account: the engine refuses before a request, and results are not read either
    sent = len(google.seen)
    created, job = s.engine.submit(who(), idempotency_key=f"m45-{uuid.uuid4()}", account_id=acc, asset_sha256=M.VIDEO_SHA,
                                   fmt="long_video", content=M._content(), content_version=1)
    out = s.engine.execute(who(), job["job_id"])
    assert created and out["state"] not in ("PUBLISHED", "DELIVERING") and out["platform_ref"] is None and len(google.seen) == sent
    with pytest.raises(YouTubeError) as e:
        s.youtube_analytics.ingest(who(), acc, start=date(2026, 1, 1), end=date(2026, 1, 7))
    assert e.value.code == "ANALYTICS_TRANSPORT_DISABLED" and len(google.seen) == sent

    ended = s.youtube.revoke(who(), acc, "test finished")
    assert (ended["status"], ended["provider_revocation"], ended["token_stored"]) == ("revoked", "REVOKED", False)
    assert google.seen[-1] == ("POST", REVOKE) and authorization(admin_engine, acc)[0] == "revoked"


def test_a_real_connection_replaces_the_stand_in_and_never_the_other_way(server, env, admin_engine):
    google, s = server
    acc = M._account(admin_engine, f"m45-yt-{uuid.uuid4().hex[:8]}")
    _, r = M._connect(env["client"], env["mock"], acc)
    assert r.json()["synthetic"] is True
    with pytest.raises(YouTubeError) as e:  # the stand-in's grant never goes to Google
        s.youtube.access_token(T1, acc, force_refresh=True)
    assert e.value.code == "CONNECTION_OF_ANOTHER_KIND" and google.seen == []

    got = connect(google, s, acc)  # another channel than the stand-in's: that one proved nothing
    assert got["synthetic"] is False and got["youtube_channel_id"] != r.json()["youtube_channel_id"]
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT synthetic, status, last_health_code FROM youtube_connections WHERE account_id=:a ORDER BY connected_at"),
                         {"a": acc}).all()
    assert rows == [(True, "revoked", "REPLACED_BY_REAL_CONNECTION"), (False, "connected", "CONNECTED")]

    mock = env["services"].youtube
    for step in (lambda: mock.start(who(), acc, redirect_uri=None), lambda: mock.access_token(T1, acc)):
        with pytest.raises(YouTubeError) as e:
            step()
        assert e.value.code == "CONNECTION_OF_ANOTHER_KIND"
    ended = mock.revoke(who(), acc, "switched off")  # the stored grant can always be destroyed; Google was not told, and it says so
    assert (ended["status"], ended["provider_revocation"]) == ("revoked", "NOT_ATTEMPTED") and ("POST", REVOKE) not in google.seen


def test_only_the_right_person_connects_and_only_the_own_account(server, admin_engine):
    google, s = server
    acc = M._account(admin_engine, f"m45-yt-{uuid.uuid4().hex[:8]}")
    for p, code in ((who(tenant=T2, brand=M.B_T2), "ACCOUNT_NOT_FOUND"), (who(brand=M.B_OTHER), "ACCOUNT_NOT_FOUND"),
                    (who(roles=("brand_editor",)), "FORBIDDEN"), (who(human=False), "HUMAN_REQUIRED"),
                    (who(roles=("client_viewer",)), "HUMAN_REQUIRED")):
        with pytest.raises(YouTubeError) as e:
            s.youtube.start(p, acc, redirect_uri=None)
        assert e.value.code == code
    assert google.seen == []


def test_a_grant_that_can_do_more_or_less_is_given_back(server, admin_engine):
    google, s = server
    for scopes, code in (([M.U + "youtube.readonly"], "SCOPES_INSUFFICIENT"),
                         ([M.U + "youtube.upload", M.U + "youtube.readonly", M.U + "youtube"], "SCOPES_EXCESSIVE")):
        acc = M._account(admin_engine, f"m45-yt-{uuid.uuid4().hex[:8]}")
        with pytest.raises(YouTubeError) as e:
            connect(google, s, acc, scopes=scopes)
        assert e.value.code == code and google.seen[-1] == ("POST", REVOKE) and authorization(admin_engine, acc)[0] == "none"


def test_without_the_client_secret_nobody_is_sent_to_google(env, db, settings, admin_engine):
    google = Google()
    cfg = load_youtube_config({**M.CFG, "GOOGLE_CLIENT_SECRET": ""}.get)
    s = build_services(db, settings, config=cfg, transport=ConnectOnlyTransport(True, SERVER, send=google, record=OK), assets=env["assets"])
    with pytest.raises(YouTubeError) as e:
        s.youtube.start(who(), M._account(admin_engine, f"m45-yt-{uuid.uuid4().hex[:8]}"), redirect_uri=None)
    assert e.value.code == "GOOGLE_CLIENT_SECRET_ABSENT" and google.seen == []
