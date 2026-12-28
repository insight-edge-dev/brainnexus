"""A server and real AI content (PROPOSED ADR-0076, ADR-0078), without a database: which program may hold the switch and the keys, the form of
the installer, and the rules about money that two people have to look at again when they change. Throwaway values; nothing here opens anything."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

from brain_nexus.config import generation_worker as W
from brain_nexus.config import hardening
from brain_nexus.config.settings import FORBIDDEN_WHEN_DEPLOYED, SettingsError, load_settings
from brain_nexus.core import generation_activation as GA
from brain_nexus.core import release_manifest as RM
from brain_nexus.workflows import worker_main

REPO = Path(__file__).resolve().parents[5]
SECRET = "throwaway-value-that-must-not-be-printed"
# The digest of the files that decide about money, for this number. Change both together, or neither: with a new number every server stops
# making real content until the Super Admin and the reviewer have looked again. A comment or a wording may keep the number.
# Mission 47 keeps it: ``client_spending.py`` only asks another place before an order whether the wording of a notice may be used (the approved
# notices, 0126), and refuses one case more (words only, about money). Prices, ceilings, budgets, reservations and the way to stop, which are what
# the two people confirmed (``CHECKS``), are the same. The budgets of the Super Admin (0128, PROPOSED ADR-0079) are asked as well: they only
# refuse more, never allow more than what the two people confirmed. ``provider_prices.py`` says on the page that a key was withdrawn (display only). Articles
# count under the same budgets as every other piece.
# The money for the AI agents that check a piece is set aside before it starts: more is held back inside the same limits, nothing more is allowed.
SAFEGUARDS, DIGEST = 1, "9c63f55f61cf1b832686470a00ad6315604995cfffb813fa3fb7b75900b0e3dc"


def test_nobody_changes_the_rules_about_money_without_deciding_whether_people_look_again():
    h = hashlib.sha256()
    for name in GA.SAFEGUARD_FILES:
        h.update(name.encode() + b"\0" + (REPO / "apps/backend" / name).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    assert (GA.SAFEGUARDS, h.hexdigest()) == (SAFEGUARDS, DIGEST), "a file of SAFEGUARD_FILES changed: raise SAFEGUARDS or say why not, then pin again"


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, REPO / path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _server(name, **more):
    return {"BN_ENV": name, "BN_GENERATION_WORKER_ENABLED": "1", "BN_PROVIDER_REAL_ENABLED": "1", "OPENAI_API_KEY": "x" * 20,
            "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "bn",
            **{k: "/run/x" for k in worker_main.TLS_FILES}, **more}


@pytest.mark.parametrize("name", ["staging", "production"])
def test_only_the_generation_worker_holds_the_switch_and_the_keys(name):
    """It may run before anybody opened the server: each order asks the database (``test_m45_generation_activation_db``)."""
    assert worker_main.guard("generation", _server(name)) == []
    assert worker_main.guard("generation", _server(name, BN_GENERATION_WORKER_ENABLED="0"))
    assert worker_main.guard("generation", _server(name, BN_PROVIDER_REAL_ENABLED="0"))
    assert worker_main.guard("generation", _server(name, OPENAI_API_KEY=""))
    assert worker_main.guard("generation", _server("test"))
    for role in ("core", "media", "publisher"):
        out = " ".join(worker_main.guard(role, _server(name)))
        assert "BN_PROVIDER_REAL_ENABLED must be 0" in out and "OPENAI_API_KEY" in out


def test_production_settings_refuse_the_real_switch_outside_that_worker(monkeypatch):
    env = _server("production")
    hold = "production is on HOLD: BN_PROVIDER_REAL_ENABLED must be 0"
    assert hold in hardening.check(env)["refusals"]  # the API, or any program that is not the generation worker
    monkeypatch.setattr(W, "_worker", True)
    assert hold not in hardening.check(env)["refusals"]
    assert hold in hardening.check({**env, "BN_GENERATION_WORKER_ENABLED": "0"})["refusals"]


def test_load_settings_keeps_the_hold(monkeypatch):
    for k in FORBIDDEN_WHEN_DEPLOYED:  # the test machine's own settings would be refused first
        monkeypatch.delenv(k, raising=False)
    for k, v in {**_server("production"), "BN_PG_HOST": "db.internal", "BN_PG_PORT": "5432", "BN_DB_NAME": "bn", "BN_DB_OWNER_ROLE": "o", "BN_DB_APP_ROLE": "a",
                 "BN_PROTO_APP_PASSWORD": "p" * 40, "BN_PROTO_AUDIT_HMAC_KEY": "h" * 64, "BN_PROTO_AUDIT_KEY_ID": "k1",
                 "BN_OBJECTSTORE_ENDPOINT": "http://objects.internal:3900", "BN_WATCHDOG_URL": "http://watchdog:8090/"}.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(SettingsError, match="HOLD"):
        load_settings()


def test_the_template_is_off_and_only_its_worker_holds_the_keys():
    spec = importlib.util.spec_from_file_location("bn_topology_m45", REPO / "tools" / "ci" / "topology_check.py")
    tc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tc)
    f = yaml.safe_load((tc.TOPO / "compose.generation.yml").read_text(encoding="utf-8"))
    gen = f["services"]["worker-generation"]
    assert gen["profiles"] == ["generation"] and set(f["services"]) == {"backend", "worker-core", "worker-generation"}
    off = {k: re.search(r":-0\}$", str(gen["environment"][k])) for k in (
        "BN_GENERATION_WORKER_ENABLED", "BN_PROVIDER_REAL_ENABLED", "BN_CLIENT_SPENDING_ENABLED")}
    assert all(off.values()), off
    others = [p for p in (*tc.TOPO.glob("compose*.yml"), tc.DEPLOY / "compose.yml") if p.name != "compose.generation.yml"]
    assert not [p.name for p in others if "BN_GENERATION" in p.read_text(encoding="utf-8")]
    assert "BN_GENERATION_SECRETS_FILE" not in str({k: v for k, v in f["services"].items() if k != "worker-generation"})
    # the rule itself: a second service on the way out, a switch in the template, a missing profile
    env = {**{k: "0" for k in gen["environment"]}, "BN_CLIENT_SPENDING_ENABLED": "0"}
    svc = {**gen, "environment": env, "networks": {n: None for n in gen["networks"]}}
    cfg = {"services": {"worker-generation": svc}, "networks": {"db": {"internal": True}, "temporal-rpc": {"internal": True},
                                                                 "generation-egress": {}}}
    p16 = lambda: [x for x in tc.check_project(cfg, kind="app") if x.startswith("P16")]  # noqa: E731
    assert p16() == []
    cfg["services"]["backend"] = {"networks": {"generation-egress": None}, "environment": {"BN_CLIENT_SPENDING_ENABLED": "1"}}
    svc["environment"]["BN_GENERATION_WORKER_ENABLED"], svc["profiles"] = "1", []
    assert len(p16()) == 5, p16()


@pytest.fixture
def form(tmp_path, capsys):
    """The installer's form in a folder of its own: ``form(NAME=value, …)`` -> (exit code or refusal, written files, output)."""
    make = _load("bn_make_server_files", "infra/deploy/host/make_server_files.example.py")
    setup = tmp_path / "setup"
    setup.mkdir()
    base = {"BN_PUBLIC_HOST": "console.bn.test", "BN_AUTH_HOST": "auth.bn.test", "BN_ACME_EMAIL": "nobody@bn.test", "OPENAI_API_KEY": SECRET,
            "BN_BACKUP_RCLONE_REMOTE": "offsite:b", "BN_BACKUP_APPROVED_BY": "test", "BN_BACKUP_APPROVED_ON": "2026-12-28", "BN_BACKUP_REGION": "x",
            "BN_BACKUP_AGE_PUBLIC_KEY": "age1test"}

    def go(**v):
        text = (REPO / "infra/deploy/server.env.example").read_text(encoding="utf-8")
        for k, x in {**base, **v}.items():
            text, n = re.subn(rf"(?m)^{k}=.*$", f"{k}={x}", text)
            assert n == 1, k
        (setup / "server.env").write_text(text, encoding="utf-8")
        try:
            rc = make.main(str(setup / "server.env"))
        except SystemExit as e:
            rc = str(e)
        out = capsys.readouterr().out
        assert SECRET not in out + str(rc)
        return rc, make.read(setup / "staging/etc-brain-nexus/deploy.env"), out
    go.dir, go.root = setup, setup / "staging/etc-brain-nexus"
    return go


def test_the_form_opens_nothing_by_itself_and_keeps_the_three_controls_apart(form):
    rc, env, out = form()
    assert rc == 0 and "nothing: no real content, no spending, no publishing" in out
    for k in ("BN_GENERATION_WORKER_ENABLED", "BN_GENERATION_REAL_ENABLED", "BN_CLIENT_SPENDING_ENABLED", "BN_YOUTUBE_CONNECT_ENABLED"):
        assert env[k] == "0", k
    cfg = (form.root / "backend.config.env").read_text(encoding="utf-8")
    assert "BN_MANUAL_RELEASE_ENABLED=0" in cfg and "BN_RELEASE_MANIFEST" not in env
    rc, env, _ = form(BN_CLIENT_SPENDING_ENABLED="1")
    assert rc == 0 and (env["BN_CLIENT_SPENDING_ENABLED"], env["BN_GENERATION_REAL_ENABLED"]) == ("1", "0")
    assert form(BN_REAL_CONTENT_ENABLED="yes")[0] == "must be 0 or 1: BN_REAL_CONTENT_ENABLED"
    # the Google client: whole in the form, or (Mission 47, PROPOSED ADR-0085) not at all and entered on the page Providers; never half
    assert "GOOGLE_CLIENT_ID" in form(BN_YOUTUBE_CONNECT_ENABLED="1", GOOGLE_PROJECT_ID="bn-test")[0]
    rc, env, out = form(BN_YOUTUBE_CONNECT_ENABLED="1", GOOGLE_PROJECT_ID="")
    assert rc == 0 and env["BN_YOUTUBE_CONNECT_ENABLED"] == "1" and "a Super Admin enters it in the application" in out
    assert "providers.json, provider_gateway.json" in form(BN_REAL_CONTENT_ENABLED="1")[0]


def _manifest(to: Path, commit: str | None = None) -> None:
    m, _ = RM.build(REPO)
    body = {**{k: v for k, v in m.items() if k != "manifest_sha256"}, "source": {**m["source"], "uncommitted_files": 0}}
    if commit:
        body["source"]["commit"] = commit
    to.write_text(json.dumps({**body, "manifest_sha256": RM._sha(RM.canonical(body))}), encoding="utf-8")


def test_real_content_needs_two_files_once_and_no_file_of_the_release(form):
    a = form.dir / "activation"
    a.mkdir()
    for n in ("providers.json", "provider_gateway.json"):
        (a / n).write_text("{}", encoding="utf-8")
    rc, env, out = form(BN_REAL_CONTENT_ENABLED="1", BN_CLIENT_SPENDING_ENABLED="1")
    assert rc == 0 and "switched on: BN_REAL_CONTENT_ENABLED, BN_CLIENT_SPENDING_ENABLED" in out
    assert env["BN_GENERATION_WORKER_ENABLED"] == env["BN_GENERATION_REAL_ENABLED"] == env["BN_CLIENT_SPENDING_ENABLED"] == "1"
    assert "BN_RELEASE_MANIFEST" not in env and env["BN_YOUTUBE_CONNECT_ENABLED"] == "0"
    assert "BN_MANUAL_RELEASE_ENABLED=0" in (form.root / "backend.config.env").read_text(encoding="utf-8")  # publishing stays shut
    names = lambda: {p.name for p in (form.root / "generation").iterdir()}  # noqa: E731
    assert names() == {"providers.json", "provider_gateway.json"}
    _manifest(a / "release-manifest.json")  # a manifest of this release comes along, for publishing and the checks of a release
    assert form(BN_REAL_CONTENT_ENABLED="1")[1]["BN_RELEASE_MANIFEST"] and "release-manifest.json" in names()
    _manifest(a / "release-manifest.json", commit="a" * 40)  # the one of another release does not, and closes nothing
    rc, env, out = form(BN_REAL_CONTENT_ENABLED="1")
    assert rc == 0 and "is of another release: not used" in out and names() == {"providers.json", "provider_gateway.json"}
    rc, env, _ = form()  # switched off again: nothing of it stays
    assert rc == 0 and env["BN_GENERATION_REAL_ENABLED"] == "0" and names() == set()


def test_every_file_the_paid_path_reads_reaches_the_programs_that_ask_for_it():
    """And only the worker that reads the accounts may write the account reading."""
    d = REPO / "infra/deploy"
    gen = yaml.safe_load((d / "topology/compose.generation.yml").read_text(encoding="utf-8"))["services"]
    app = yaml.safe_load((d / "compose.yml").read_text(encoding="utf-8"))["services"]
    core = yaml.safe_load((d / "topology/compose.workers.yml").read_text(encoding="utf-8"))["services"]
    for name, parts in {"backend": (app["backend"], gen["backend"]), "worker-core": (core["worker-core"], gen["worker-core"]),
                        "worker-generation": (gen["worker-generation"],)}.items():
        env = {k: v for p in parts for k, v in p["environment"].items()}
        mounted = [str(v).split(":")[-2] if str(v).endswith(":ro") else str(v).split(":")[-1] for p in parts for v in p["volumes"]]
        for k in ("BN_PROVIDER_CONFIG", "BN_PROVIDER_GATEWAY_CONFIG", "BN_PROVIDER_ACCOUNTS", "BN_HEYGEN_CATALOG"):
            assert any(env[k] == m or env[k].startswith(m + "/") for m in mounted), (name, k)
        assert "/run/brain-nexus/release-manifest.json" in mounted and "BN_RELEASE_MANIFEST" in env, name
        writable = [v for p in parts for v in p["volumes"] if str(v).endswith(":/run/brain-nexus/accounts")]
        assert bool(writable) == (name == "worker-generation"), name
