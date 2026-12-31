"""Uploads by the application (Mission 47, PROPOSED): the switch, the programs that may hold it, the overlay and the form of a server. No network."""

from __future__ import annotations

import copy
import re

import pytest
import yaml

from brain_nexus.config import hardening
from brain_nexus.connectors import keybox
from brain_nexus.publishing.youtube.transport import publish_allowed
from brain_nexus.tests.test_home_d_topology import REPO, TOPO, _minimal_app, _tc
from brain_nexus.tests.test_m45_generation_activation import form  # noqa: F401 (fixture)
from brain_nexus.workflows import worker_main

SWITCH = "BN_YOUTUBE_PUBLISH_ENABLED"
GOOGLE = {"GOOGLE_CLIENT_ID": "id-1", "GOOGLE_CLIENT_SECRET": "x" * 12}
OVERLAY = TOPO / "compose.youtube-publish.yml"


# ---- the switch --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("flag", "where", "ok"), [
    (True, "staging", True), (True, "production", True), (False, "staging", False), (False, "production", False), (True, "dev", False),
    (True, "test", False), (True, None, False), (True, "somewhere", False)])
def test_only_a_server_with_the_switch(flag, where, ok):
    assert publish_allowed(flag, {"BN_ENV": where} if where else {})[0] is ok


def test_the_configuration_check_refuses_it_anywhere_else():
    def said(**env):
        got = hardening.check(env)
        return got["youtube_publish"]["enabled"], [x for x in got["refusals"] if SWITCH in x]

    assert said(BN_ENV="staging") == (False, []) and said(BN_ENV="staging", **{SWITCH: "1"}) == (True, []) == said(BN_ENV="production", **{SWITCH: "1"})
    assert said(BN_ENV="dev", **{SWITCH: "1"})[1] and said(BN_ENV="test", **{SWITCH: "1"})[1] and said(BN_ENV="staging", **{SWITCH: "yes"})[1]


@pytest.mark.parametrize("role", sorted(set(worker_main.ROLES) - {"publisher"}))
def test_no_other_worker_starts_with_it(role):
    assert [x for x in worker_main.guard(role, {"BN_ENV": "staging", SWITCH: "1", **GOOGLE}) if x.startswith(f"{SWITCH} belongs to the publisher")]
    assert not [x for x in worker_main.guard(role, {"BN_ENV": "staging", SWITCH: "0"}) if SWITCH in x]


def test_the_publisher_worker_needs_a_server_and_the_google_client():
    def said(**env):
        return [x for x in worker_main.guard("publisher", env) if SWITCH in x]

    assert said(BN_ENV="staging", **{SWITCH: "1"}, **GOOGLE) == [] == said(BN_ENV="production", **{SWITCH: "1"}, **GOOGLE) == said(BN_ENV="staging")
    for env in ({"BN_ENV": "dev"}, {"BN_ENV": "test"}, {}):
        assert "only for a staging or production server" in said(**env, **{SWITCH: "1"}, **GOOGLE)[0]
    assert said(BN_ENV="staging", **{SWITCH: "1"}) == [f"{SWITCH}=1 needs GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET"]
    assert said(BN_ENV="staging", **{SWITCH: "true"}, **GOOGLE) == [f"{SWITCH} must be 0 or 1"]


def test_the_google_client_may_come_from_the_page_providers():
    """With the box that opens it, the names in the file are not needed. A box that does not fit is refused, and no other worker may hold one."""
    secret = "7" * 64
    env = {"BN_ENV": "staging", SWITCH: "1", worker_main.PUBLISHER_KEYBOX: secret}
    pair = {**env, keybox.PUBLIC_ENV["publisher"]: keybox.public_of(bytes.fromhex(secret)).hex()}
    said = lambda role, e, word: [x for x in worker_main.guard(role, e) if word in x]  # noqa: E731
    assert said("publisher", pair, "GOOGLE_CLIENT_ID") == [] == said("publisher", pair, "KEYBOX")
    assert said("publisher", env, "KEYBOX") and said("publisher", {**pair, worker_main.PUBLISHER_KEYBOX: "8" * 64}, "is not the public half")
    assert said("publisher", {k: v for k, v in pair.items() if k != worker_main.PUBLISHER_KEYBOX}, "GOOGLE_CLIENT_ID")
    assert said("core", pair, f"{worker_main.PUBLISHER_KEYBOX} belongs to the publisher worker alone")


@pytest.mark.parametrize("old", ["BN_LIVE_PUBLISHING", "BN_YOUTUBE_REAL_TRANSPORT"])
def test_the_old_switches_stay_refused_beside_the_new_one(old):
    env = {"BN_ENV": "staging", SWITCH: "1", **GOOGLE}
    assert not [x for x in worker_main.guard("publisher", env) if old in x]
    assert [x for x in worker_main.guard("publisher", {**env, old: "1"}) if old in x]


# ---- the overlay ---------------------------------------------------------------------------------------------------------
def test_the_overlay_is_off_and_gives_the_way_out_to_one_worker():
    f = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert set(f["services"]) == {"backend", "worker-publisher"} and set(f["networks"]) == {"publisher-egress"}
    api, pub = f["services"]["backend"], f["services"]["worker-publisher"]
    assert api["environment"][SWITCH] == pub["environment"][SWITCH] == "${BN_YOUTUBE_PUBLISH_ENABLED:-0}"
    assert "networks" not in api and "env_file" not in api and "env_file" not in pub and pub["networks"] == ["publisher-egress"]
    assert pub["volumes"] and all(v.endswith(":ro") for v in pub["volumes"])
    named = [p.name for p in (*TOPO.glob("compose*.yml"), REPO / "infra/deploy/compose.yml") if SWITCH in p.read_text(encoding="utf-8")]
    assert named == [OVERLAY.name]


def _open() -> dict:
    cfg = _minimal_app()
    off = {"BN_YOUTUBE_REAL_TRANSPORT": "0", "BN_LIVE_PUBLISHING": "0", "BN_PROVIDER_REAL_ENABLED": "0"}
    cfg["networks"]["publisher-egress"] = {}
    cfg["services"]["backend"]["environment"].update({**off, SWITCH: "1"})
    cfg["services"]["worker-publisher"] = {
        **copy.deepcopy(cfg["services"]["worker-core"]), "profiles": ["publisher"], "networks": {"db": None, "rpc": None, "publisher-egress": None},
        "environment": {**cfg["services"]["worker-core"]["environment"], **off, SWITCH: "1", "BN_PUBLISHER_WORKER_ENABLED": "1"},
        "volumes": [{"type": "volume", "source": "media", "target": "/var/lib/brainnexus/media", "read_only": True}]}
    return cfg


def _found(cfg, publish) -> list[str]:
    return [x for x in _tc().check_project(cfg, kind="app", publish=publish) if x[:3] in ("P11", "P18")]


def test_the_checker_accepts_the_open_form_only_when_it_is_asked_for():
    assert _found(_open(), True) == []
    assert _found(_open(), False)  # switched on where it is to be off
    assert {x[:3] for x in _found(_open(), None)} == {"P11", "P18"}  # and never without the overlay


@pytest.mark.parametrize("mutate", [
    lambda s: s["backend"]["networks"].__setitem__("publisher-egress", None),
    lambda s: s["worker-core"]["networks"].__setitem__("publisher-egress", None),
    lambda s: s["worker-publisher"]["networks"].__setitem__("edge", None),
    lambda s: s["worker-publisher"].__setitem__("profiles", []),
    lambda s: s["worker-publisher"]["environment"].__setitem__("BN_LIVE_PUBLISHING", "1"),
    lambda s: s["worker-publisher"]["environment"].__setitem__("BN_YOUTUBE_REAL_TRANSPORT", "1"),
    lambda s: s["backend"]["environment"].__setitem__("BN_LIVE_PUBLISHING", "1"),
    lambda s: s["worker-core"]["environment"].__setitem__(SWITCH, "1"),
    lambda s: s["worker-publisher"]["volumes"][0].__setitem__("read_only", False),
])
def test_the_checker_refuses_every_wider_opening(mutate):
    cfg = _open()
    mutate(cfg["services"])
    assert _found(cfg, True)


# ---- the form of the server --------------------------------------------------------------------------------------------------
def test_the_form_opens_the_worker_only_together_with_connecting(form):  # noqa: F811
    rc, env, _ = form()
    keys = (form.root / "secrets/publisher.env").read_text(encoding="utf-8")
    assert rc == 0 and env[SWITCH] == env["BN_PUBLISHER_WORKER_ENABLED"] == "0" and re.search(r"(?m)^GOOGLE_CLIENT_SECRET=$", keys)
    assert "needs BN_YOUTUBE_CONNECT_ENABLED=1" in form(**{SWITCH: "1"})[0]
    google = {"GOOGLE_PROJECT_ID": "made-up", **GOOGLE}
    rc, env, out = form(BN_YOUTUBE_CONNECT_ENABLED="1", **google)
    assert rc == 0 and env[SWITCH] == "0" and re.search(r"(?m)^GOOGLE_CLIENT_SECRET=$", (form.root / "secrets/publisher.env").read_text(encoding="utf-8"))
    rc, env, out = form(BN_YOUTUBE_CONNECT_ENABLED="1", **{SWITCH: "1"}, **google)
    keys = (form.root / "secrets/publisher.env").read_text(encoding="utf-8")
    assert rc == 0 and env[SWITCH] == env["BN_PUBLISHER_WORKER_ENABLED"] == "1" and SWITCH in out and GOOGLE["GOOGLE_CLIENT_SECRET"] not in out
    assert f"GOOGLE_CLIENT_SECRET={GOOGLE['GOOGLE_CLIENT_SECRET']}" in keys and re.search(r"(?m)^BN_YOUTUBE_TOKEN_KEY=.+$", keys)
    assert not re.search(r"(?m)^[A-Z_]*(OPENAI|ELEVENLABS|HEYGEN|CLOUDINARY)[A-Z_]*=", keys)
    rc, env, _ = form()
    assert rc == 0 and env["BN_PUBLISHER_WORKER_ENABLED"] == "0"


@pytest.mark.parametrize("platform", ["TELEGRAM", "FACEBOOK"])
def test_the_form_opens_telegram_and_facebook_each_by_itself(form, platform):  # noqa: F811
    connect, publish = f"BN_{platform}_CONNECT_ENABLED", f"BN_{platform}_PUBLISH_ENABLED"
    other = "BN_FACEBOOK_" if platform == "TELEGRAM" else "BN_TELEGRAM_"
    rc, env, _ = form()
    assert rc == 0 and env[connect] == env[publish] == "0" and env["BN_FACEBOOK_REDIRECT_URIS"] == "https://console.bn.test/oauth/facebook/callback"
    assert f"needs {connect}=1" in form(**{publish: "1"})[0] and "0 or 1" in str(form(**{connect: "yes"})[0])
    rc, env, _ = form(**{connect: "1"})
    assert rc == 0 and env[connect] == "1" and env["BN_PUBLISHER_WORKER_ENABLED"] == "0"
    rc, env, _ = form(**{connect: "1", publish: "1"})
    assert rc == 0 and env[publish] == env["BN_PUBLISHER_WORKER_ENABLED"] == "1" and env[SWITCH] == "0"
    assert env[other + "CONNECT_ENABLED"] == env[other + "PUBLISH_ENABLED"] == "0"


def test_the_installer_starts_and_removes_the_worker_with_the_switch():
    text = (REPO / "infra/deploy/host/install.example.sh").read_text(encoding="utf-8")
    on = next(line for line in text.splitlines() if "compose.youtube-publish.yml" in line)
    assert "if any_on PUBLISH; then" in on and "for x in YOUTUBE TELEGRAM FACEBOOK" in text and "compose.publisher.yml" in on and "--profile publisher" in on
    assert "com.docker.compose.service=worker-publisher" in text and "worker_main check --role publisher" in text


# ---- after a restart of the server -------------------------------------------------------------------------------------
def test_every_service_that_keeps_running_comes_back_after_a_restart_of_the_server():
    """``on-failure`` ends with the machine: on 29 December 2026 a server came back without its worker for real content, and nobody was told."""
    merged: dict[str, str] = {}
    for f in (REPO / "infra/deploy/compose.yml", *sorted(TOPO.glob("compose.*.yml"))):
        for name, svc in (yaml.load(f.read_text(encoding="utf-8"), Loader=_AnyTag).get("services") or {}).items():
            if svc and "restart" in svc:
                merged[name] = svc["restart"]
    assert {"worker-core", "worker-media", "worker-generation", "worker-publisher"} <= set(merged)
    assert {k: v for k, v in merged.items() if v not in ("unless-stopped", "no")} == {}
    assert [k for k, v in merged.items() if v == "no" and k.startswith("worker-")] == []


class _AnyTag(yaml.SafeLoader):
    """Compose has tags of its own (``!reset``); here only the restart rules matter."""


_AnyTag.add_multi_constructor("!", lambda loader, suffix, node: None)


# ---- the signature of the release --------------------------------------------------------------------------------------
def test_every_program_that_asks_for_the_signature_can_check_it():
    """The API, the core worker and the upload worker ask whether the owner signed this release (``release_records.clearances``). With the signature
    but without the list of who may sign, the answer is no for ever: the upload worker had it like that until 29 December 2026."""
    where = {"backend": ("compose.yml",), "worker-core": ("topology/compose.workers.yml",), "worker-publisher": ("topology/compose.publisher.yml",
                                                                                                             "topology/compose.youtube-publish.yml")}
    for name, files in where.items():
        env: dict[str, str] = {}
        mounts: dict[str, str] = {}
        for f in files:
            svc = yaml.load((REPO / "infra/deploy" / f).read_text(encoding="utf-8"), Loader=_AnyTag)["services"][name]
            env |= svc.get("environment") or {}
            mounts |= {v.rsplit(":", 2)[1]: v.rsplit(":", 2)[0] for v in svc.get("volumes") or [] if v.endswith(":ro")}
        assert env["BN_RELEASE_MANIFEST"] == "${BN_RELEASE_MANIFEST:-}", name
        assert mounts["/run/brain-nexus/release-manifest.json.sig"].startswith("${BN_RELEASE_MANIFEST_SIG_FILE"), name
        assert mounts[env["BN_RELEASE_SIGNERS"]] == "./release/signers.json", name


def test_the_way_out_of_the_upload_program_has_a_firewall_that_ends_with_a_refusal():
    """Docker cannot limit it to Google (ADR-0083). The rule belongs to exactly its network, is there before Docker at every boot, and refuses the rest."""
    text = (REPO / "infra/deploy/host/publisher_firewall.example.sh").read_text(encoding="utf-8")
    rules = text[text.index("rules() {"):text.index("apply() {")]
    assert "--dport 443 -j RETURN" in rules and rules.index("--dport 443") < rules.index("-j REJECT") and rules.count("-j RETURN") == 3  # answers, DNS, Google
    assert "label=com.docker.compose.network=publisher-egress" in text and "publisher-egress:" in OVERLAY.read_text(encoding="utf-8")
    assert "Before=docker.service" in text and "ExecStart=$T boot" in text


def test_the_firewall_opens_telegram_and_facebook_only_when_they_are_named():
    """The part that makes the list of addresses, run as it is: Google alone by default, a platform by name, and a list that looks wrong changes nothing."""
    import io
    import json as j
    import sys
    import urllib.request

    text = (REPO / "infra/deploy/host/publisher_firewall.example.sh").read_text(encoding="utf-8")
    code = text[text.index("<<'P'\n") + 6:text.index("\nP\n")]
    google = {"prefixes": [{"ipv4Prefix": "142.250.0.0/15"}, *({"ipv4Prefix": f"8.{n}.0.0/24"} for n in range(60))]}
    pages = {"goog.json": j.dumps(google), "cloud.json": '{"prefixes": []}', "cidr.txt": "91.108.56.0/22\n91.108.4.0/22\n149.154.160.0/20\n2001:b28:f23d::/48\n",
             "AS32934": j.dumps({"data": {"prefixes": [{"prefix": x} for x in ("157.240.0.0/16", "31.13.24.0/21", "57.144.0.0/14", "66.220.144.0/20", "69.63.176.0/20", "2a03:2880::/32")]}})}

    def run(tmp, *names, **other):
        def answer(req, timeout):
            url = req if isinstance(req, str) else req.full_url
            assert url.startswith("https://")
            return io.BytesIO(next(v for k, v in (pages | other).items() if url.endswith(k)).encode())
        with pytest.MonkeyPatch.context() as m:
            m.setattr(sys, "argv", ["-", str(tmp / "ranges"), *names])
            m.setattr(urllib.request, "urlopen", answer)
            exec(compile(code, "ranges", "exec"), {})
        return (tmp / "ranges.new").read_text().split(), (tmp / "ranges.names").read_text().strip()

    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        alone, name = run(Path(d))
        assert name == "Google" and "149.154.160.0/20" not in alone and "157.240.0.0/16" not in alone
        both, name = run(Path(d), "telegram", "facebook")
        assert name == "Google, Telegram, Facebook" and {"149.154.160.0/20", "157.240.0.0/16"} <= set(both) and not any(":" in x for x in both)
    for wrong in ("0.0.0.0/0\n149.154.160.0/20\n91.108.4.0/22", "10.0.0.0/8\n149.154.160.0/20\n91.108.4.0/22", "91.108.56.0/22\n91.108.4.0/22\n91.108.8.0/22"):
        with tempfile.TemporaryDirectory() as d:
            with pytest.raises(SystemExit, match="Telegram looks wrong"):
                run(Path(d), "telegram", **{"cidr.txt": wrong})
            assert not (Path(d) / "ranges.new").exists()
