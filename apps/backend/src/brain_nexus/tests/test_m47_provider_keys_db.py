"""Provider keys entered on the page (PROPOSED ADR-0085, migration 0132; throwaway database): who may, what is stored, what the worker makes of it,
what a withdrawn key stops, and that no key comes out again. Invented people and keys; every provider is a stand-in."""

from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.intelligence.evaluation import evaluate_tasks
from brain_nexus.config import logs
from brain_nexus.connectors import app_secrets as AS
from brain_nexus.connectors import keybox as KB
from brain_nexus.connectors import keyring as KR
from brain_nexus.connectors.key_check import Checked
from brain_nexus.core import provider_keys as pk
from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media import store_activation
from brain_nexus.media.media_jobs import job_store
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, principal
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.m45_paid import server_people
from brain_nexus.tests.test_b7a_staging_eval_db import (  # noqa: F401 - fixtures
    CLAIMS_ANSWER, EVAL_ENV, OPERATOR, REG, FakeStructured, limits, real_config, real_gateway, staging_auth)
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

URL = "/sandbox/v1/provider-keys"
SEC = KB.SECRET_ENV["generation"]
GOOD = Checked(True, "OK", {"can": ["texts"], "plan": "invented"})


def _key(tag: str = "k") -> str:
    return f"invented-{tag}-{secrets.token_hex(12)}"


@pytest.fixture
def page(db, settings, admin_engine, monkeypatch):
    """The Super Admin's page and one generation worker: ``env`` is that worker's own environment, ``said`` what the providers answer it."""
    drop_m44_rows(admin_engine)
    people = server_people(monkeypatch, db, settings)
    halves = {k: secrets.token_bytes(32) for k in KB.PUBLIC_ENV}
    secret = halves["generation"]
    for k, half in halves.items():
        monkeypatch.setenv(KB.PUBLIC_ENV[k], KB.public_of(half).hex())
    for f in pk.APP_FIELDS:
        monkeypatch.delenv(f, raising=False)
    monkeypatch.setenv("BN_PROVIDER_CONFIG", os.devnull + "-none")
    x = SimpleNamespace(people=people, http=people.http, halves=halves, asked=[], said={}, logs=[])
    x.file = _key("file")
    x.env = {SEC: secret.hex(), "OPENAI_API_KEY": x.file}

    def check(provider, key, *, needed):
        x.asked.append((provider, key))
        return x.said.get(key, GOOD)

    def call(method="GET", path="", body=None, status=None, k="owner"):
        r = x.http.request(method, URL + path, headers=people.head(k), **({"json": body} if body is not None else {}))
        assert r.status_code == (status or (200 if method == "GET" else 201)), (r.status_code, r.text[:800])
        x.logs.append(r.text)
        return r.json()

    x.call = call
    x.put = lambda key, provider="openai", **kw: call("POST", f"/{provider}", {"values": {pk.ENV_NAME[provider]: key}}, **kw)
    x.do = lambda what, provider="openai", **kw: call("POST", f"/{provider}/{what}", {"reason": "test reason"} if what != "check" else None, **kw)
    x.see = lambda provider="openai", **kw: next(i for i in call(**kw)["items"] if i["provider_id"] == provider)
    x.ring = KR.KeyRing(db, settings, x.env, check=check)
    x.worker = lambda **env: KR.KeyRing(db, settings, {**x.env, **env}, check=check)
    x.sql = lambda q, **kw: _sql(admin_engine, q, **kw)
    yield x
    KR.install(None)
    AS.install(None)
    drop_m44_rows(admin_engine)


def _sql(engine, q, **kw):
    with engine.connect() as c:
        return c.execute(text(q), kw).all()


# ---- the way of a key ----------------------------------------------------------------------------------------------------------
def test_a_new_key_counts_after_its_check_and_the_one_before_until_then(page):
    page.ring.look()
    s = page.see()
    assert (s["source"], s["state"], s["file_has_key"], s["in_use"]) == ("file", "not_checked", True, None) and page.asked == []  # nobody asked
    assert page.see("heygen")["state"] == "no_key"
    one, two, bad = _key("one"), _key("two"), _key("bad")
    page.put(one)
    s = page.see()
    assert s["source"] == "file" and s["waiting"]["last4"] == one[-4:] and s["open_since"] and not s["no_answer"]
    page.ring.refresh()
    assert page.env["OPENAI_API_KEY"] == page.file
    assert page.ring.look() == 1 and page.env["OPENAI_API_KEY"] == one
    s = page.see()
    assert (s["source"], s["state"], s["waiting"]) == ("page", "works", None)
    assert s["check"]["can"] == ["texts"] and s["check"]["plan"] == "invented"
    page.said[bad] = Checked(False, "KEY_REJECTED")
    page.put(bad)
    page.ring.look()
    s = page.see()
    assert page.env["OPENAI_API_KEY"] == one and s["state"] == "works" and s["waiting_check"]["code"] == "KEY_REJECTED"
    assert page.ring.look() == 0  # a refused key is not asked about again and again
    page.put(two)
    page.ring.look()
    assert page.env["OPENAI_API_KEY"] == two and page.see()["in_use"]["version"] == 3
    # the older ones are destroyed, the one in use is not
    got = page.sql("SELECT version, sealed <> '{}', destroyed_at IS NOT NULL FROM provider_credentials ORDER BY seq")
    assert [tuple(r) for r in got] == [(1, False, True), (2, False, True), (3, True, False)]
    assert page.worker().refresh() and [h["destroyed"] for h in page.see()["history"]] == [False, True, True]


def test_a_withdrawn_key_closes_the_provider_until_a_person_decides(page):
    one = _key("one")
    page.put(one)
    page.ring.look()
    s = next(i for i in page.do("revoke")["items"] if i["provider_id"] == "openai")
    r = page.http.get("/sandbox/v1/spending-budgets/providers", headers=page.people.head("owner"))  # the page Budgets says it too
    said = {i["provider_id"]: i["why_not"] for i in r.json()["providers"]}
    assert KR.SAYS in said["openai"] and KR.SAYS not in said["heygen"]
    assert (s["source"], s["state"], s["may_revoke"], s["may_check"]) == ("closed", "closed", False, False)
    page.ring.refresh()
    assert "OPENAI_API_KEY" not in page.env and page.ring.closed("openai") and not page.ring.closed("heygen")
    assert page.sql("SELECT count(*) FROM provider_credentials WHERE sealed <> '{}'")[0][0] == 0
    again = page.worker()  # also after a restart: the key of the file is there and is not used
    again.refresh()
    assert again.environ.get("OPENAI_API_KEY") is None
    page.do("check", status=409)
    page.do("use-file")
    page.ring.refresh()
    assert page.env["OPENAI_API_KEY"] == page.file and page.see()["state"] == "not_checked"
    page.do("check")
    assert page.ring.look() == 1 and page.asked[-1] == ("openai", page.file) and page.see()["state"] == "works"


def test_a_key_that_cannot_be_opened_is_said_and_never_replaced_by_the_file(page):
    page.put(_key("one"))
    page.ring.look()
    other = page.worker(**{SEC: secrets.token_hex(32)})
    other.look()
    assert "OPENAI_API_KEY" not in other.environ and other.closed("openai")
    s = page.see()
    assert (s["state"], s["check"]["code"]) == ("problem", "KEY_NOT_READABLE") and other.look() == 0
    new = _key("new")
    page.put(new)
    other.look()
    assert "OPENAI_API_KEY" not in other.environ and page.see()["waiting_check"]["code"] == "KEY_NOT_READABLE"


def test_a_provider_that_does_not_answer_leaves_the_key_waiting_and_is_asked_again_later(page):
    one = _key("one")
    page.said[one] = Checked(False, "PROVIDER_NOT_REACHED")
    page.put(one)
    assert page.ring.look() == 1 and page.ring.look() == 0 and page.env["OPENAI_API_KEY"] == page.file
    page.said.clear()
    assert page.ring.look(datetime.now(timezone.utc) + timedelta(minutes=11)) == 1 and page.env["OPENAI_API_KEY"] == one


def test_without_a_worker_the_page_says_that_nobody_answered(page, admin_engine):
    page.put(_key())
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE provider_credentials SET created_at = now() - interval '3 minutes'"))
    s = page.see()
    assert s["no_answer"] and s["source"] == "file"


# ---- the platform's own app at Google and Meta ---------------------------------------------------------------------------------
def _google(n: str = "1") -> dict[str, str]:
    return {"GOOGLE_PROJECT_ID": f"bn-test-{n}", "GOOGLE_CLIENT_ID": f"12345678{n}-inventedclient.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": _key("g")}


@pytest.fixture
def app(page, db, settings, monkeypatch):
    """The two programs that read the app: the web backend and the publisher worker, each with its own half only."""
    page.google = []
    page.answer = GOOD
    page.on = True
    monkeypatch.setattr(pk, "ask_google", lambda _db, v: page.google.append(v) or page.answer)
    monkeypatch.setitem(pk.SWITCHED_ON, "google", lambda: page.on)
    monkeypatch.setenv(KB.SECRET_ENV["web"], page.halves["web"].hex())  # as on every server: the backend holds its half
    page.reader = {k: AS.AppSecrets(db, settings, k, {KB.SECRET_ENV[k]: page.halves[k].hex()}) for k in ("web", "publisher")}
    page.send = lambda v, provider="google", **kw: page.call("POST", f"/{provider}", {"values": v}, **kw)
    AS.install(page.reader["web"])
    return page


def test_the_app_counts_at_once_and_without_a_restart_for_the_two_programs_that_need_it(app, db, settings, monkeypatch):
    from brain_nexus.publishing.youtube.config import load_youtube_config

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-of-the-file")
    cfg = load_youtube_config()  # made once at the start of the program
    client = lambda: (cfg.secret("GOOGLE_CLIENT_ID"), cfg.secret("GOOGLE_CLIENT_SECRET"))  # noqa: E731
    assert client()[0] == "client-of-the-file" and app.see("google")["source"] == "file"
    one, two = _google("1"), _google("2")
    app.send(one)
    assert client() == (one["GOOGLE_CLIENT_ID"], one["GOOGLE_CLIENT_SECRET"]) and cfg.readiness()["project_id"] == "bn-test-1"
    s = app.see("google")
    assert (s["source"], s["state"], s["waiting"], s["in_use"]["label"], s["in_use"]["last4"]) == ("page", "works", None, "bn-test-1", one["GOOGLE_CLIENT_SECRET"][-4:])
    app.send(two)
    assert client()[0] == two["GOOGLE_CLIENT_ID"] and app.reader["publisher"].current("google") == two and app.google == [one, two]
    # sealed for these two and for no other: the worker for paid orders and another half cannot open it
    row = app.sql("SELECT sealed FROM provider_credentials WHERE provider_id = 'google' ORDER BY seq DESC LIMIT 1")[0][0]
    assert set(row) == {"web", "publisher"}
    crossed = AS.AppSecrets(db, settings, "publisher", {KB.SECRET_ENV["publisher"]: app.halves["web"].hex()})
    for reader in (crossed, AS.AppSecrets(db, settings, "publisher", {}), AS.AppSecrets(db, settings, "generation", {SEC: app.halves["generation"].hex()})):
        assert reader.current("google") == {}  # closed, never the file
    app.do("revoke", "google")
    assert client() == (None, None) and app.sql("SELECT count(*) FROM provider_credentials WHERE sealed <> '{}'")[0][0] == 0
    app.do("use-file", "google")
    assert client() == ("client-of-the-file", None)
    out = "\n".join(app.logs)
    assert not [v for v in (one, two) if v["GOOGLE_CLIENT_SECRET"] in out]


def test_a_refused_app_is_not_stored_and_one_that_nobody_checked_says_so(app):
    one = _google("1")
    app.send(one)
    app.answer = Checked(False, "KEY_REJECTED")
    r = app.send(_google("2"), status=422)
    assert r["error_code"] == "PROVIDER_APP_REFUSED" and AS.value("GOOGLE_CLIENT_ID") == one["GOOGLE_CLIENT_ID"]
    assert app.sql("SELECT count(*) FROM provider_credentials")[0][0] == 1
    app.answer, app.on = None, False  # connecting is switched off: this server may not reach Google
    three = _google("3")
    app.send(three)
    s = app.see("google")
    assert (s["source"], s["state"], s["check"]) == ("page", "not_checked", None) and AS.value("GOOGLE_CLIENT_ID") == three["GOOGLE_CLIENT_ID"]
    assert (s["may_check"], s["can_ask"], s["what"]) == (False, False, "app") and app.do("check", "google", status=409)["error_code"] == "PROVIDER_CHECK_OFF"
    app.answer, app.on = GOOD, True  # connecting is switched on: now it can be asked
    assert app.see("google")["may_check"] and app.see("google")["can_ask"]
    app.do("check", "google")
    assert app.see("google")["state"] == "works" and app.google[-1] == three
    for bad in ({**one, "GOOGLE_CLIENT_ID": "x"}, {k: v for k, v in one.items() if k != "GOOGLE_CLIENT_SECRET"}, {**one, "GOOGLE_CLIENT_SECRET": "a b"}):
        assert app.send(bad, status=422)["error_code"] == "PROVIDER_KEY_FORM"


def test_the_app_of_meta_has_a_form_because_a_program_reads_it(app):
    secret = secrets.token_hex(16)
    app.send({"META_APP_ID": "123456789012", "META_APP_SECRET": secret}, "meta")
    s = app.see("meta")
    assert (s["source"], s["state"], s["in_use"]["label"]) == ("page", "not_checked", "123456789012")
    assert AS.value("META_APP_SECRET") == secret and AS.value("META_APP_ID", lambda: "of the file") == "123456789012" and secret not in "".join(app.logs)
    assert AS.value("GOOGLE_CLIENT_ID", lambda: "of the file") == "of the file"


def test_the_question_to_google_is_a_grant_that_cannot_exist(db, monkeypatch):
    from brain_nexus.publishing.youtube import transport as TR

    seen, answer = [], {}

    class Way:
        def __init__(self, flag, record=None):
            assert flag and record is not None

        def request(self, method, url, **kw):
            seen.append((method, url, kw["form"]))
            return TR.TransportResponse(answer["status"], {}, answer["body"])

    v = _google()
    assert pk.ask_google(db, v) is None and seen == []  # switched off, and this is no server
    monkeypatch.setattr(TR, "connect_allowed", lambda *_a: (True, ""))
    monkeypatch.setattr(TR, "ConnectOnlyTransport", Way)
    monkeypatch.setenv("BN_YOUTUBE_CONNECT_ENABLED", "1")
    monkeypatch.setattr("brain_nexus.core.human_session.is_agent_session", lambda _e: False)
    for status, body, ok, code in ((400, b'{"error":"invalid_grant"}', True, "OK"), (401, b'{"error":"invalid_client"}', False, "KEY_REJECTED"),
                                   (503, b"{}", False, "PROVIDER_ERROR")):
        answer.update(status=status, body=body)
        out = pk.ask_google(db, v)
        assert (out.ok, out.code) == (ok, code), (status, out)
    assert all(m == "POST" and u == "https://oauth2.googleapis.com/token" and f["grant_type"] == "refresh_token" for m, u, f in seen)
    monkeypatch.setattr("brain_nexus.core.human_session.is_agent_session", lambda _e: True)
    n = len(seen)
    assert pk.ask_google(db, v) is None and len(seen) == n


def test_the_question_to_meta_is_one_that_changes_nothing(db, monkeypatch):
    from brain_nexus.publishing.platforms import channel_transport as CT

    seen, answer = [], {}

    class Way:
        def __init__(self, cfg, label, act, record=None):
            assert cfg.platform == "facebook" and record is not None

        def request(self, method, url, **kw):
            seen.append((method, url, dict(kw.get("params") or kw.get("form") or {})))
            return CT.TransportResponse(answer["status"], {}, answer["body"])

    v = {"META_APP_ID": "123456789012", "META_APP_SECRET": secrets.token_hex(16)}
    monkeypatch.setattr(CT, "GuardedTransport", Way)
    monkeypatch.setattr("brain_nexus.core.human_session.is_agent_session", lambda _e: False)
    assert pk.ask_meta(db, v) is None and seen == [] and pk.SWITCHED_ON["meta"]() is False  # switched off, and this is no server
    monkeypatch.setenv("BN_FACEBOOK_CONNECT_ENABLED", "1")
    monkeypatch.setenv("BN_ENV", "staging")
    for status, body, ok, code in ((200, b'{"access_token":"x","token_type":"bearer"}', True, "OK"),
                                   (400, b'{"error":{"code":190,"type":"OAuthException"}}', False, "KEY_REJECTED"), (503, b"{}", False, "PROVIDER_ERROR")):
        answer.update(status=status, body=body)
        out = pk.ask_meta(db, v)
        assert (out.ok, out.code) == (ok, code), (status, out)
    assert {(u, f["grant_type"]) for _, u, f in seen} == {("https://graph.facebook.com/v27.0/oauth/access_token", "client_credentials")}
    monkeypatch.setattr("brain_nexus.core.human_session.is_agent_session", lambda _e: True)
    n = len(seen)
    assert pk.ask_meta(db, v) is None and len(seen) == n


# ---- the account at Cloudinary -------------------------------------------------------------------------------------------------
def _cloud(n: str = "1") -> dict[str, str]:
    return {"CLOUDINARY_CLOUD_NAME": f"bn-test-{n}", "CLOUDINARY_API_KEY": n * 15, "CLOUDINARY_API_SECRET": _key("c")}


@pytest.fixture
def media(page, db, settings, monkeypatch, tmp_path):
    """A server that stores finished media there too (compose.cloudinary.yml), with an older account in its settings file."""
    page.seen, page.status = [], 200

    def net(request):
        page.seen.append((request.method, str(request.url)))
        return httpx.Response(page.status, json={"status": "ok"})

    monkeypatch.setattr(cs, "_shared_transport", lambda: httpx.MockTransport(net))
    for k, v in {"BN_ENV": "staging", "BN_CLOUDINARY_ENABLED": "1", "BN_MEDIA_STORE_BACKEND": "cloudinary", "BN_MEDIA_ARTIFACT_STORE_SCOPE": "media-artifacts",
                 "BN_MEDIA_STORE_DIR": str(tmp_path / "media"), KB.SECRET_ENV["web"]: page.halves["web"].hex(),
                 "CLOUDINARY_CLOUD_NAME": "of-the-file", "CLOUDINARY_API_KEY": "0" * 15, "CLOUDINARY_API_SECRET": page.file}.items():
        monkeypatch.setenv(k, v)
    page.reader = {k: AS.AppSecrets(db, settings, k, {KB.SECRET_ENV[k]: page.halves[k].hex()}) for k in KB.PUBLIC_ENV}
    page.send = lambda v, **kw: page.call("POST", "/cloudinary", {"values": v}, **kw)
    AS.install(page.reader["web"])
    return page


def test_the_account_counts_at_once_for_the_backend_and_the_generation_worker(media, db):
    given = lambda: cs.CloudinaryCredentials.given(os.environ)  # noqa: E731
    managed = lambda: type(job_store(db=db).managed).__name__  # noqa: E731
    s = media.see("cloudinary")
    assert (s["source"], s["what"], s["can_ask"], s["may_check"]) == ("file", "keys", True, False)
    assert given()["CLOUDINARY_CLOUD_NAME"] == "of-the-file" and managed() == "CloudinaryAssetStore"  # the keys of the file work as before
    of_file = store_activation.here()
    one, two, again = _cloud("1"), _cloud("2"), {**_cloud("1"), "CLOUDINARY_API_KEY": "3" * 15}
    media.send(one)
    s = media.see("cloudinary")
    assert (s["source"], s["state"], s["in_use"]["label"], s["in_use"]["last4"]) == ("page", "works", "bn-test-1", one["CLOUDINARY_API_SECRET"][-4:])
    assert media.seen == [("GET", f"{cs.API_BASE}/bn-test-1/ping")] and given() == one
    first = store_activation.here()
    assert first[0] and first != of_file  # another account: a person connects the store once more
    media.send(again)
    assert store_activation.here() == first and given() == again  # another key of the same account: what was connected stays connected
    media.send(two)
    AS.install(media.reader["generation"])  # the other program, without a restart
    assert given() == two and managed() == "CloudinaryAssetStore"
    assert set(media.sql("SELECT sealed FROM provider_credentials ORDER BY seq DESC LIMIT 1")[0][0]) == {"web", "generation"}
    assert media.reader["publisher"].current("cloudinary") == {}
    media.do("revoke", "cloudinary")
    for who in ("web", "generation"):
        AS.install(media.reader[who])
        assert not any(given().values()) and managed() == "CloudinaryIndexView" and store_activation.here() == (True, None)  # this server's own disk goes on
    assert media.sql("SELECT count(*) FROM provider_credentials WHERE sealed <> '{}'")[0][0] == 0
    media.do("use-file", "cloudinary")
    assert given()["CLOUDINARY_CLOUD_NAME"] == "of-the-file" and store_activation.here() == of_file
    out = "\n".join(media.logs)
    assert not [v for v in (one, two, again) if v["CLOUDINARY_API_SECRET"] in out] and media.file not in out


def test_a_refused_account_is_not_stored_and_a_switched_off_server_asks_nobody(media, monkeypatch):
    one = _cloud("1")
    media.send(one)
    media.status = 401
    assert media.send(_cloud("2"), status=422)["error_code"] == "PROVIDER_APP_REFUSED"
    assert cs.CloudinaryCredentials.given(os.environ) == one and media.sql("SELECT count(*) FROM provider_credentials")[0][0] == 1
    media.status = 403
    media.do("check", "cloudinary")
    s = media.see("cloudinary")
    assert (s["state"], s["check"]["code"]) == ("problem", "NOT_PERMITTED")
    monkeypatch.setenv("BN_CLOUDINARY_ENABLED", "0")
    n = len(media.seen)
    media.send(_cloud("4"))
    s = media.see("cloudinary")
    assert (s["source"], s["state"], s["can_ask"], s["may_check"]) == ("page", "not_checked", False, False)
    assert media.do("check", "cloudinary", status=409)["error_code"] == "PROVIDER_CHECK_OFF" and len(media.seen) == n
    for bad in ({**one, "CLOUDINARY_API_KEY": "not a number"}, {**one, "CLOUDINARY_CLOUD_NAME": "a/b"}, {k: v for k, v in one.items() if k != "CLOUDINARY_API_SECRET"}):
        assert media.send(bad, status=422)["error_code"] == "PROVIDER_KEY_FORM"


# ---- orders --------------------------------------------------------------------------------------------------------------------
def test_an_order_uses_the_key_that_counts_and_a_withdrawn_one_stops_it_at_once(page, db, settings, limits, staging_auth):  # noqa: F811
    limits()
    fake = FakeStructured([CLAIMS_ANSWER] * 3)
    gw = real_gateway(db, settings, fake)
    KR.install(page.ring)
    order = lambda: evaluate_tasks(gw, principal(**OPERATOR), mode="real", task_kinds=["brain_financial_claims"], max_microcredits=150_000,  # noqa: E731
                                   data=real_config(), environ=EVAL_ENV, registry=REG)
    assert order().status == "COMPLETED" and gw.real_adapter_constructions == 1
    page.put(_key("one"))
    page.ring.look()
    assert order().status == "COMPLETED" and gw.real_adapter_constructions == 2 and fake.calls == 2  # made again with the other key
    page.do("revoke")
    held = lambda: page.sql("SELECT count(*) FROM spend_reservations WHERE state = 'RESERVED' AND tenant_id = :t", t=T1)[0][0]  # noqa: E731
    before = held()  # other files leave rows of this client behind
    refused = order()  # nobody looked in between
    assert fake.calls == 2 and KR.CLOSED in refused.items[0].gateway_reasons, refused.items[0]
    assert held() == before  # the refused order keeps no money


# ---- who, and what comes out ---------------------------------------------------------------------------------------------------
def test_only_a_super_admin_and_no_ai_session_changes_a_key(page, db, settings, monkeypatch):
    for k in ("reviewer", "checker", "robot"):
        page.call(k=k, status=403)
        page.put(_key(), k=k, status=403)
        page.do("revoke", k=k, status=403)
    tok = secrets.token_urlsafe(32)
    client = inprocess.build_client(settings, db, {tok: {"actor_id": "boss@client.test", "roles": ["tenant_admin", "platform_admin"], "tenant_id": T1,
                                                         "brand_id": None, "property_id": None, "human": True}})
    for r in (client.get(URL, headers={"Authorization": f"Bearer {tok}"}), client.post(f"{URL}/openai", json={"values": {"OPENAI_API_KEY": _key()}}, headers={"Authorization": f"Bearer {tok}"})):
        assert r.status_code == 403 and "last4" not in r.text
    assert page.http.get(URL).status_code == 401
    monkeypatch.setenv("CLAUDECODE", "1")
    for go in (lambda: page.put(_key(), status=409), lambda: page.do("revoke", status=409), lambda: page.do("use-file", status=409), lambda: page.do("check", status=409)):
        assert go()["error_code"] == "AGENT_OR_CI_SESSION"
    assert page.call()["items"] and page.sql("SELECT count(*) FROM provider_credentials")[0][0] == 0
    with db.scoped(T1) as conn:  # another organization sees no row
        assert conn.execute(text("SELECT count(*) FROM provider_credentials")).scalar_one() == 0


def test_an_ai_session_never_asks_a_provider(page, db, settings, monkeypatch):
    page.put(_key())
    ring = KR.KeyRing(db, settings, dict(page.env))  # the real question
    monkeypatch.setenv("CI", "1")
    monkeypatch.setattr("brain_nexus.connectors.key_check.check", lambda *a, **k: pytest.fail("asked"))
    assert ring.look() == 1 and page.see()["waiting_check"]["code"] == "AGENT_OR_CI_SESSION"


def test_what_is_no_key_is_refused_without_repeating_it(page, monkeypatch):
    wrong = "sk-" + "Zz9" * 8  # shaped like a key of another provider, no real key
    O = lambda v: {"values": {"OPENAI_API_KEY": v}}  # noqa: E731, E741
    for body, provider, status, code in (
            (O("short"), "openai", 422, "PROVIDER_KEY_FORM"), (O(f"{_key()} {_key()}"), "openai", 422, "PROVIDER_KEY_FORM"),
            ({"values": {"HEYGEN_API_KEY": wrong}}, "heygen", 422, "PROVIDER_KEY_OF_ANOTHER"), (O(wrong + "x" * 2000), "openai", 422, "PROVIDER_KEY_FORM"),
            ({"values": {**O(_key())["values"], "HEYGEN_API_KEY": wrong}}, "openai", 422, "PROVIDER_KEY_FORM"),
            ({"key": wrong}, "openai", 422, "VALIDATION_FAILED"), (O([wrong]), "openai", 422, "VALIDATION_FAILED"),
            (O(_key()), "whatsapp", 404, "PROVIDER_KEY_NOT_SUPPORTED"), (O(_key()), "meta", 422, "PROVIDER_KEY_FORM")):
        r = page.call("POST", f"/{provider}", body, status=status)
        assert r["error_code"] == code and wrong not in str(r), body
    monkeypatch.delenv(KB.PUBLIC_ENV["generation"])
    assert page.put(_key(), status=409)["error_code"] == "KEYBOX_MISSING" and page.call()["can_store"] is False
    assert {n["provider_id"] for n in page.call()["not_yet"]} == {"whatsapp", "market_data"}  # the app of Meta is read since Mission 48


def test_no_answer_no_log_no_audit_record_and_no_column_holds_a_key(page, caplog):
    keys = [_key("one"), _key("two")]
    caplog.set_level(logging.DEBUG)
    h = logging.StreamHandler()
    h.setFormatter(logs.JsonFormatter())
    logging.getLogger().addHandler(h)
    try:
        for k in keys:
            page.put(k)
            page.ring.look()
        page.do("check")
        page.ring.look()
        assert keys[1] not in h.formatter.scrub(f"the provider said {keys[1]}")  # the worker's log knows it now
        page.do("revoke")
    finally:
        logging.getLogger().removeHandler(h)
    out = "\n".join([*page.logs, caplog.text, *(str(tuple(r)) for t in ("provider_credentials", "provider_credential_checks")
                                                for r in page.sql(f"SELECT to_jsonb(x)::text FROM {t} x"))])
    events = page.sql("SELECT event->'envelope'->>'event_type', event::text FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type'"
                      " LIKE 'provider_key.%' ORDER BY seq", t=operator_tenant())
    out += "\n".join(r[1] for r in events)
    for k in (*keys, page.file):
        assert k not in out and k[:-4][-12:] not in out and k.encode().hex() not in out
    assert [r[0] for r in events][-6:] == ["provider_key.checked", "provider_key.set", "provider_key.checked", "provider_key.check_asked",
                                           "provider_key.checked", "provider_key.revoked"]


# ---- the database's own rules --------------------------------------------------------------------------------------------------
def test_the_program_changes_and_deletes_nothing(page, db):
    page.put(_key())
    for q in ("UPDATE provider_credentials SET last4 = 'abcd'", "UPDATE provider_credentials SET sealed = '{}', destroyed_at = now()",
              "DELETE FROM provider_credentials", "DELETE FROM provider_credential_checks", "UPDATE provider_credential_checks SET ok = true"):
        with pytest.raises(Exception, match="permission denied"), db.scoped(operator_tenant()) as conn:
            conn.execute(text(q))
    seq = page.sql("SELECT seq FROM provider_credentials")[0][0]
    with pytest.raises(Exception, match="PROVIDER_KEY_RECORD"), db.scoped(operator_tenant()) as conn:  # a check of another provider
        conn.execute(text("INSERT INTO provider_credential_checks (tenant_id, provider_id, kind, credential_seq, ok, code, actor_id)"
                          " VALUES (:t, 'heygen', 'RESULT', :s, true, 'OK', 'x')"), {"t": operator_tenant(), "s": seq})


def test_another_key_makes_the_worker_read_the_account_again(page, db):
    look = lambda: _changed(db)  # noqa: E731
    assert look() is None
    page.put(_key())
    assert look() is None
    page.ring.look()
    first = look()
    page.do("check")
    page.ring.look()
    assert first is not None and look() == first
    page.do("use-file")
    assert look() > first


def _changed(db):
    with db.scoped(operator_tenant()) as conn:
        return pk.changed_at(conn)


def test_down_and_up_again_and_records_hold_it(page, settings, admin_engine):
    page.ring.look()  # only the worker's note about its file: that goes
    try:
        _alembic("downgrade", "0130_financial_publishing")
        assert page.sql("SELECT to_regclass('provider_credentials')")[0][0] is None
        assert page.sql("SELECT count(*) FROM privacy_rules WHERE table_name LIKE 'provider_credential%'")[0][0] == 0
        _alembic("upgrade", "0132_provider_keys")
        assert all(r[0] and r[1] for r in page.sql("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN"
                                                   " ('provider_credentials', 'provider_credential_checks')"))
        page.put(_key())
        with pytest.raises(Exception, match="PROVIDER_KEYS_PRESENT"):
            _alembic("downgrade", "0130_financial_publishing")
    finally:
        bootstrap.migrate(settings)
