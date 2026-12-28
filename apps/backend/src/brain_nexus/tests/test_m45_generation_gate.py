"""Mission 45 (PROPOSED ADR-0076): a server makes real AI content only with a record that people signed. Nothing opens it here."""

from __future__ import annotations

import base64
import importlib.util
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from brain_nexus.config import generation_gate as G
from brain_nexus.config import hardening
from brain_nexus.config.settings import FORBIDDEN_WHEN_DEPLOYED, SettingsError, load_settings
from brain_nexus.workflows import worker_main

REPO = Path(__file__).resolve().parents[5]
NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
COMMIT = "a" * 40


def _people(**who):
    """Test keys of invented people: {role: person_ref}."""
    keys = {role: Ed25519PrivateKey.generate() for role in who}
    return keys, [{"key_id": f"k-{r}", "role": r, "person_ref": p, "public_key_pem":
                   keys[r].public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()} for r, p in who.items()]


def _record(keys, environment="production", **change):
    r = {"format": G.FORMAT, "environment": environment, "decision": {"id": "ADR-0076", "status": "ACCEPTED"},
         "release_commit": COMMIT, "valid_from": (NOW - timedelta(days=1)).isoformat(),
         "valid_until": (NOW + timedelta(days=30)).isoformat(),
         "evidence": [{"gate": g, "ref": f"docs/{g}", "sha256": "b" * 64} for g in ("T19", "T47", "T50")], **change}
    at = NOW.isoformat()
    r["signatures"] = [{"key_id": f"k-{role}", "role": role, "signed_at": at, "signature":
                        base64.b64encode(k.sign(G.signed_bytes(r, f"k-{role}", role, at))).decode()} for role, k in keys.items()]
    return r


@pytest.fixture(scope="module")
def signed():
    return _people(account_owner="P1", independent_reviewer="P2", release_human="P3")


def _check(record, signers, env="production", commit=COMMIT, now=NOW):
    return G.check(record, env, signers=signers, commit=commit, now=now)


def test_a_complete_record_passes_and_each_missing_part_refuses(signed):
    keys, signers = signed
    good = _record(keys)
    assert _check(good, signers) == []
    for change, code in (
            ({"environment": "staging"}, "GATE_FOR_ANOTHER_ENVIRONMENT"),
            ({"decision": {"id": "ADR-0076", "status": "PROPOSED"}}, "GATE_DECISION_NOT_ACCEPTED"),
            ({"decision": {"id": "ADR-0072", "status": "ACCEPTED"}}, "GATE_DECISION_NOT_ACCEPTED"),
            ({"release_commit": "c" * 40}, "GATE_FOR_ANOTHER_RELEASE"),
            ({"valid_until": (NOW + timedelta(days=200)).isoformat()}, "GATE_PERIOD_INVALID"),
            ({"valid_until": (NOW - timedelta(hours=1)).isoformat()}, "GATE_NOT_IN_FORCE"),
            ({"evidence": good["evidence"][:2]}, "GATE_EVIDENCE_MISSING: T50"),
            ({"evidence": [{**e, "sha256": "none"} for e in good["evidence"]]}, "GATE_EVIDENCE_MISSING: T19")):
        assert code in _check(_record(keys, **change), signers), change
    assert _check(good, signers, commit=None) == ["GATE_FOR_ANOTHER_RELEASE"]  # an installation without a manifest
    assert _check({"format": "x"}, signers) == ["GATE_RECORD_UNREADABLE"] and _check([], signers) == ["GATE_RECORD_UNREADABLE"]


def test_only_registered_different_people_open_it_and_a_changed_record_is_worthless(signed):
    keys, signers = signed
    good = _record(keys)
    assert _check(good, []) == [f"GATE_SIGNATURE_MISSING: {r}" for r in G.REQUIRED["production"]]
    assert _check({**good, "valid_until": (NOW + timedelta(days=60)).isoformat()}, signers)[0].startswith("GATE_SIGNATURE_MISSING")
    assert _check({**good, "signatures": good["signatures"][:2]}, signers) == ["GATE_SIGNATURE_MISSING: release_human"]
    assert "GATE_SIGNATURE_MISSING: account_owner" in _check(good, [{**signers[0], "revoked_at": NOW.isoformat()}, *signers[1:]])
    same = [{**s, "person_ref": "P1"} for s in signers]
    assert _check(good, same) == ["GATE_SIGNED_TWICE_BY_ONE_PERSON"]
    # a staging record needs no gate evidence, but two people; it never opens production
    two = {k: v for k, v in keys.items() if k != "release_human"}
    staging = _record(two, "staging", evidence=[])
    assert _check(staging, signers, env="staging") == [] and "GATE_FOR_ANOTHER_ENVIRONMENT" in _check(staging, signers)


def test_nobody_is_registered_and_every_missing_or_broken_file_refuses(tmp_path, signed):
    assert json.loads(G.SIGNERS.read_text(encoding="utf-8"))["signers"] == []  # people add keys by a reviewed change
    env = {"BN_ENV": "production"}
    assert G.problems(env) == ["GATE_RECORD_MISSING"]
    assert G.problems({**env, G.FILE_ENV: str(tmp_path / "none.json")}) == ["GATE_RECORD_UNREADABLE"]
    f = tmp_path / "gate.json"
    f.write_text(json.dumps(_record(signed[0])), encoding="utf-8")
    assert [x for x in G.problems({**env, G.FILE_ENV: str(f)}) if x.startswith("GATE_SIGNATURE_MISSING")]
    assert G.problems({"BN_ENV": "nowhere"}) == ["GATE_ENVIRONMENT_UNKNOWN"]


def _server(name, **more):
    return {"BN_ENV": name, "BN_GENERATION_WORKER_ENABLED": "1", "BN_PROVIDER_REAL_ENABLED": "1", "OPENAI_API_KEY": "x" * 20,
            "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "bn",
            **{k: "/run/x" for k in worker_main.TLS_FILES}, **more}


@pytest.mark.parametrize("name", ["staging", "production"])
def test_the_role_guard_opens_a_server_only_with_the_record(name, monkeypatch):
    refused = worker_main.guard("generation", _server(name))
    assert len(refused) == 1 and "GATE_RECORD_MISSING" in refused[0]
    monkeypatch.setattr(G, "problems", lambda env=None: [])
    assert worker_main.guard("generation", _server(name)) == []
    assert worker_main.guard("generation", _server(name, BN_GENERATION_WORKER_ENABLED="0"))  # the record switches nothing on
    assert worker_main.guard("generation", _server(name, BN_PROVIDER_REAL_ENABLED="0"))
    for role in ("core", "media", "publisher"):  # no other role ever holds the switch or a key
        out = " ".join(worker_main.guard(role, _server(name)))
        assert "BN_PROVIDER_REAL_ENABLED must be 0" in out and "OPENAI_API_KEY" in out


def test_production_settings_refuse_the_real_switch_without_the_record_and_outside_the_worker(monkeypatch):
    env = _server("production")
    hold = "production is on HOLD: BN_PROVIDER_REAL_ENABLED must be 0"
    assert hold in hardening.check(env)["refusals"]
    monkeypatch.setattr(G, "problems", lambda e=None: [])
    assert hold in hardening.check(env)["refusals"]  # the API, or any program that is not the generation worker
    monkeypatch.setattr(G, "_worker", True)
    assert hold not in hardening.check(env)["refusals"]
    assert hold in hardening.check({**env, "BN_GENERATION_WORKER_ENABLED": "0"})["refusals"]
    monkeypatch.setattr(G, "problems", lambda e=None: ["GATE_NOT_IN_FORCE"])
    assert hold in hardening.check(env)["refusals"]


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
