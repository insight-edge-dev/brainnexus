"""Provider keys entered on the page (PROPOSED ADR-0085), without a database: the sealed box, the free check, the guard of the workers, the log
and the installer. Invented keys; the network edge is a stand-in."""

from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime, timezone

import pytest

from brain_nexus.config import logs
from brain_nexus.connectors import key_check as KC
from brain_nexus.connectors import keybox as KB
from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse, TransportError
from brain_nexus.core import provider_keys as pk
from brain_nexus.tests.test_m45_generation_activation import form  # noqa: F401 - fixture: the installer's form
from brain_nexus.workflows import worker_main as wm

KEY = "invented-" + secrets.token_hex(12)
PUB, SEC = KB.PUBLIC_ENV["generation"], KB.SECRET_ENV["generation"]
WHAT = {"where": "staging|db|op", "receiver": "generation", "provider": "openai", "version": 3}


# ---- the box -------------------------------------------------------------------------------------------------------------------
def test_only_the_right_half_opens_the_box_and_only_for_what_it_was_closed_for():
    secret = secrets.token_bytes(32)
    shut = KB.seal(KB.public_of(secret), {"api_key": KEY}, **WHAT)
    assert KEY.encode() not in shut and KB.unseal(secret, shut, **WHAT) == {"api_key": KEY}
    assert KB.seal(KB.public_of(secret), {"api_key": KEY}, **WHAT) != shut  # the same key twice does not look the same
    for wrong in ({"where": "production|db|op"}, {"receiver": "media"}, {"provider": "heygen"}, {"version": 4}):
        with pytest.raises(KB.KeyboxError, match="KEY_NOT_READABLE"):
            KB.unseal(secret, shut, **{**WHAT, **wrong})
    for half, box in ((secrets.token_bytes(32), shut), (secret, shut[:-1] + bytes([shut[-1] ^ 1])), (secret, shut[:20]), (secret, b"")):
        with pytest.raises(KB.KeyboxError, match="KEY_NOT_READABLE"):
            KB.unseal(half, box, **WHAT)


def test_a_half_that_is_no_key_is_said_and_never_repeated():
    assert KB.secret_half({}, "web") is None and KB.public_half({PUB: " "}, "generation") is None
    with pytest.raises(KB.KeyboxError) as e:
        KB.secret_half({SEC: KEY}, "generation")
    assert KEY not in repr(e.value)


# ---- the switch from staging to production rules ---------------------------------------------------------------------------------
def test_what_was_stored_on_staging_stays_readable_after_the_switch_and_only_there(monkeypatch):
    from types import SimpleNamespace as N

    from brain_nexus.config.environment import ConfigError, installed_as
    from brain_nexus.media import cloudinary_store as cs

    def server(env, began=None):
        monkeypatch.setenv("BN_ENV", env)
        monkeypatch.delenv("BN_INSTALLED_AS", raising=False)
        if began is not None:
            monkeypatch.setenv("BN_INSTALLED_AS", began)
        folder = cs.settings_from({"BN_ENV": env, "BN_CLOUDINARY_ENABLED": "1", **({"BN_INSTALLED_AS": began} if began else {})}).environment
        return KB.installation(N(env=env, db=N(name=f"brain_nexus_{env}"))), folder

    staging, fresh, switched = server("staging"), server("production"), server("production", "staging")
    assert switched == staging and fresh != staging and fresh[1] == "production" and server("production", " ") == fresh
    secret, what = secrets.token_bytes(32), {k: v for k, v in WHAT.items() if k != "where"}
    shut = KB.seal(KB.public_of(secret), {"api_key": KEY}, where=staging[0], **what)
    assert KB.unseal(secret, shut, where=switched[0], **what) == {"api_key": KEY}
    with pytest.raises(KB.KeyboxError, match="KEY_NOT_READABLE"):
        KB.unseal(secret, shut, where=fresh[0], **what)
    for env, began in (("staging", "production"), ("production", "development"), ("development", "staging"), ("production", "x")):
        with pytest.raises(ConfigError, match="BN_INSTALLED_AS"):
            installed_as({"BN_ENV": env, "BN_INSTALLED_AS": began})


@pytest.mark.parametrize("env, kept, line", [("production", "BN_INSTALLED_AS=staging\n", True), ("production", "", False),
                                             ("staging", "BN_INSTALLED_AS=staging\n", False)])
def test_the_installer_says_how_a_server_began_only_after_a_switch(form, env, kept, line):  # noqa: F811
    own = form.dir / env
    own.mkdir(parents=True)
    (own / "internal-secrets.env").write_text(f"BN_WEB_KEYBOX_SECRET={'7' * 64}\n{kept}", encoding="utf-8")
    form(BN_DEPLOY_ENV=env)
    written = {n: (own / "etc-brain-nexus" / n).read_text(encoding="utf-8") for n in ("backend.config.env", "secrets/web.env")}
    assert ("\nBN_INSTALLED_AS=staging\n" in written["backend.config.env"]) is line
    assert f"BN_WEB_KEYBOX_SECRET={'7' * 64}" in written["secrets/web.env"]  # what the switch wrote there is used, not made anew


# ---- which key counts ----------------------------------------------------------------------------------------------------------
def _rec(*newest_first, passed=()):
    now = datetime.now(timezone.utc)
    rows = [{"seq": s, "kind": k, "version": s if k == "SET" else None, "created_at": now, "destroyed_at": None} for s, k in newest_first]
    return pk.Records({"openai": rows}, frozenset(passed), {}, {}, {})


@pytest.mark.parametrize("rows, passed, source, use, waiting", [
    ([], (), "file", None, None),
    ([(1, "SET")], (), "file", None, 1),                                      # not checked yet: the file goes on
    ([(1, "SET")], (1,), "page", 1, None),
    ([(2, "SET"), (1, "SET")], (1,), "page", 1, 2),                           # the one before stays until the new one passed
    ([(3, "SET"), (2, "SET"), (1, "SET")], (1, 2), "page", 2, 3),
    ([(2, "REVOKE"), (1, "SET")], (1,), "closed", None, None),                # never the file by itself
    ([(3, "SET"), (2, "REVOKE"), (1, "SET")], (1,), "closed", None, 3),
    ([(3, "USE_FILE"), (2, "REVOKE"), (1, "SET")], (1,), "file", None, None),
])
def test_which_key_counts(rows, passed, source, use, waiting):
    s = pk.standing("openai", _rec(*rows, passed=passed))
    assert (s.source, s.use and s.use["seq"], s.waiting and s.waiting["seq"]) == (source, use, waiting)


# ---- the free question ---------------------------------------------------------------------------------------------------------
class Net:
    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def request(self, method, url, *, headers, body, **_kw):
        self.seen.append((method, url, headers, body))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return HttpResponse(a[0], {}, a[1] if isinstance(a[1], bytes) else json.dumps(a[1]).encode())


def test_a_check_only_reads_and_keeps_the_plan_and_the_kinds_of_work():
    net = Net((200, {"data": [{"id": "gpt-9"}, {"id": "gpt-image-9"}, {"id": 5}]}))
    out = KC.check("openai", KEY, needed=("gpt-9", "gpt-10"), transport=net)
    assert out == KC.Checked(True, "OK", {"can": ["texts", "pictures"], "missing_models": ["gpt-10"]})
    net11 = Net((200, {"tier": "creator", "first_name": "Someone", "character_limit": 5}), (200, [{"model_id": "m1", "can_do_text_to_speech": True}]))
    assert KC.check("elevenlabs", KEY, transport=net11) == KC.Checked(True, "OK", {"can": ["speech"], "plan": "creator"})
    hey = Net((200, {"data": {"email": "someone@bn.test", "subscription": {"plan": "pro"}}}))
    assert KC.check("heygen", KEY, transport=hey) == KC.Checked(True, "OK", {"can": ["presenter films"], "plan": "pro"})
    for method, url, headers, body in (*net.seen, *net11.seen, *hey.seen):
        assert method == "GET" and body is None and KEY not in url and any(KEY in v for v in headers.values())
        assert any(url == KC.HOST[p] + path for p in KC.ASK for path in KC.ASK[p])


@pytest.mark.parametrize("answer, code", [
    ((401, b"{}"), "KEY_REJECTED"), ((403, b"{}"), "NOT_PERMITTED"), ((401, b'{"detail":{"status":"missing_permissions"}}'), "NOT_PERMITTED"),
    ((429, b"{}"), "RATE_LIMITED"), ((500, b"{}"), "PROVIDER_ERROR"), ((302, b""), "PROVIDER_ERROR"), ((200, b"<html>"), "ANSWER_NOT_READABLE"),
    ((200, b"[]"), "ANSWER_NOT_READABLE"), (TransportError("connect", "x"), "PROVIDER_NOT_REACHED")])
def test_every_other_answer_has_its_own_code_and_is_asked_once(answer, code):
    net = Net(answer)
    out = KC.check("openai", KEY, transport=net)
    assert (out.ok, out.code, out.facts, len(net.seen)) == (False, code, {}, 1)
    assert (code in KC.AGAIN) == (code not in ("KEY_REJECTED", "NOT_PERMITTED"))


# ---- who may hold what ---------------------------------------------------------------------------------------------------------
def test_only_the_generation_worker_may_hold_the_half_that_opens():
    secret = secrets.token_bytes(32)
    box = {SEC: secret.hex(), PUB: KB.public_of(secret).hex()}
    good = {"BN_ENV": "dev", "BN_GENERATION_WORKER_ENABLED": "1", "BN_PROVIDER_REAL_ENABLED": "1"}
    assert wm.guard("generation", {**good, **box}) == []  # without a single key in its file
    assert "at least one of" in " ".join(wm.guard("generation", good))
    for role in ("core", "media", "publisher"):
        said = " ".join(wm.guard(role, box))
        assert SEC in said and secret.hex() not in said, role
        assert PUB not in " ".join(wm.guard(role, {PUB: box[PUB]})), role
    for bad in ({**box, PUB: KB.public_of(secrets.token_bytes(32)).hex()}, {SEC: secret.hex()}, {**box, SEC: "short"}):
        said = " ".join(wm.guard("generation", {**good, **bad}))
        assert PUB in said and secret.hex() not in said, bad


def test_every_program_holds_its_own_half_and_refuses_the_one_of_another():
    half = secrets.token_bytes(32)
    pair = lambda r: {KB.SECRET_ENV[r]: half.hex(), KB.PUBLIC_ENV[r]: KB.public_of(half).hex()}  # noqa: E731
    for role in ("core", "media", "generation", "publisher"):
        for owner in KB.SECRET_ENV:
            said = " ".join(wm.guard(role, pair(owner)))
            assert (KB.SECRET_ENV[owner] in said) == (role != owner) and half.hex() not in said, (role, owner)
    assert KB.PUBLIC_ENV["publisher"] in " ".join(wm.guard("publisher", {KB.SECRET_ENV["publisher"]: half.hex()}))
    assert {n: set(k.receivers) for n, k in pk.KINDS.items() if k.app} == {"google": {"web", "publisher"}, "meta": {"web", "publisher"}, "cloudinary": {"web", "generation"}}
    assert all(k.receivers == ("generation",) for k in pk.KINDS.values() if not k.app)


def test_the_api_starts_for_connecting_with_the_box_in_place_of_a_client_in_its_file():
    from brain_nexus.config import hardening

    env = {"GOOGLE_REDIRECT_URI": "https://console.bn.test/oauth/youtube/callback", "BN_YOUTUBE_TOKEN_KEY": "ab" * 32}
    assert hardening.check(env)["youtube_connect"]["missing"] == ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"]
    assert hardening.check({**env, KB.SECRET_ENV["web"]: "cd" * 32})["youtube_connect"]["missing"] == []


def test_the_log_hides_a_key_that_came_after_the_start():
    f = logs.JsonFormatter()
    rec = logging.LogRecord("x", logging.INFO, "", 0, "it said %s", (KEY,), None)
    assert KEY in f.format(rec)
    f.hide(KEY)
    assert KEY not in f.format(rec)
    assert SEC not in PUB and logs.secret_values({SEC: "a" * 64, PUB: "b" * 64}) == {"a" * 64}


# ---- the installer -------------------------------------------------------------------------------------------------------------
def test_the_installer_makes_the_box_once_and_gives_each_side_its_half(form):  # noqa: F811
    from brain_nexus.config.environment import parse_env_file

    file = {"generation": "generation.env", "web": "web.env", "publisher": "publisher.env"}
    look = lambda: {r: (parse_env_file(form.root / "backend.config.env")[KB.PUBLIC_ENV[r]],  # noqa: E731
                        parse_env_file(form.root / "secrets" / f)[KB.SECRET_ENV[r]]) for r, f in file.items()}
    a = form.dir / "activation"
    a.mkdir()
    for n in ("providers.json", "provider_gateway.json"):
        (a / n).write_text("{}", encoding="utf-8")
    rc, _env, out = form(BN_REAL_CONTENT_ENABLED="1", OPENAI_API_KEY="")  # no key in the form: they can come from the page
    assert rc == 0, rc
    first = look()
    assert len({x for pair in first.values() for x in pair}) == 6
    for who, (public, secret) in first.items():
        assert KB.public_of(bytes.fromhex(secret)).hex() == public and secret not in out
        assert [p.name for p in form.root.rglob("*") if p.is_file() and secret in p.read_text(encoding="utf-8")] == [file[who]]
    assert form()[0] == 0 and look() == first  # an update keeps them: what is stored can still be opened


def test_the_backend_loads_its_half_whatever_is_switched_on_and_starts_without_it():
    import yaml

    from brain_nexus.tests.test_m45_generation_activation import REPO

    d = REPO / "infra/deploy"
    app = yaml.safe_load((d / "compose.yml").read_text(encoding="utf-8"))["services"]
    assert {"path": "${BN_WEB_SECRETS_FILE:-/etc/brain-nexus/secrets/web.env}", "required": False} in app["backend"]["env_file"]
    others = {n: s for f in (d / "compose.yml", *(d / "topology").glob("compose*.yml")) for n, s in
              yaml.safe_load(f.read_text(encoding="utf-8").replace("!reset", "").replace("!override", "")).get("services", {}).items() if n != "backend"}
    assert "worker-generation" in others and "BN_WEB_SECRETS_FILE" not in str(others)
    assert [f.name for f in (d / "secrets").glob("*.example") if KB.SECRET_ENV["web"] in f.read_text(encoding="utf-8")] == ["web.env.example"]


def test_the_cloudinary_keys_are_in_the_form_as_a_whole_or_not_at_all(form):  # noqa: F811
    from brain_nexus.config.environment import parse_env_file

    file = lambda: parse_env_file(form.root / "secrets" / "media.env")  # noqa: E731
    said = form(BN_CLOUDINARY_ENABLED="1", CLOUDINARY_CLOUD_NAME="bn-test")[0]
    assert "CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET" in said and "CLOUDINARY_CLOUD_NAME" not in said
    rc, env, out = form(BN_CLOUDINARY_ENABLED="1", CLOUDINARY_CLOUD_NAME="")
    assert rc == 0 and "a Super Admin enters them in the application" in out and not any(file().values())
    three = {"CLOUDINARY_CLOUD_NAME": "bn-test", "CLOUDINARY_API_KEY": "0" * 15, "CLOUDINARY_API_SECRET": KEY}
    rc, env, out = form(BN_CLOUDINARY_ENABLED="1", **three)  # as before: keys that are in the form keep working
    assert rc == 0 and file() == three and "enters them in the application" not in out and KEY not in out


@pytest.mark.parametrize("status, code", [(200, "OK"), (401, "KEY_REJECTED"), (404, "KEY_REJECTED"), (403, "NOT_PERMITTED"), (420, "RATE_LIMITED"), (429, "RATE_LIMITED"),
                                          (500, "PROVIDER_ERROR"), (None, "PROVIDER_NOT_REACHED")])
def test_the_question_to_cloudinary_only_reads_and_never_leaves_a_server_that_is_switched_off(status, code, monkeypatch):
    import httpx

    from brain_nexus.core.human_session import AGENT_MARKERS
    from brain_nexus.media import cloudinary_store as cs

    seen = []

    def net(request):
        seen.append((request.method, str(request.url), request.content))
        if status is None:
            raise httpx.ConnectError("no way")
        return httpx.Response(status, json={"status": "ok"})

    monkeypatch.setattr(cs, "_shared_transport", lambda: httpx.MockTransport(net))
    for k in AGENT_MARKERS:
        monkeypatch.delenv(k, raising=False)
    v = {"CLOUDINARY_CLOUD_NAME": "bn-test", "CLOUDINARY_API_KEY": "0" * 15, "CLOUDINARY_API_SECRET": KEY}
    monkeypatch.setenv("BN_ENV", "staging")
    monkeypatch.setenv("BN_CLOUDINARY_ENABLED", "0")
    assert pk.ask_cloudinary(None, v) is None
    monkeypatch.setenv("BN_CLOUDINARY_ENABLED", "1")
    monkeypatch.setenv(AGENT_MARKERS[0], "1")
    assert pk.ask_cloudinary(None, v) is None and seen == []
    monkeypatch.delenv(AGENT_MARKERS[0])
    assert pk.ask_cloudinary(None, v) == KC.Checked(code == "OK", code)
    assert seen == [("GET", f"{cs.API_BASE}/bn-test/ping", b"")]
