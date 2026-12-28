"""Opening real AI content on a server (PROPOSED ADR-0076): the tool that people sign with, and the form of the installer. Throwaway keys of
invented people; nothing here opens an installation."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from brain_nexus.config import generation_gate as G
from brain_nexus.core import release_manifest as RM

REPO = Path(__file__).resolve().parents[5]
SECRET = "throwaway-value-that-must-not-be-printed"


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, REPO / path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def desk(tmp_path, monkeypatch):
    tool = _load("bn_gate_tool", "tools/release/generation_gate.py")
    who = {"account_owner": "P1", "independent_reviewer": "P2", "release_human": "P3"}
    signers = []
    for role, person in who.items():
        k = Ed25519PrivateKey.generate()
        (tmp_path / f"{role}.pem").write_bytes(k.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
        signers.append({"key_id": f"k-{role}", "role": role, "person_ref": person, "public_key_pem":
                        k.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()})
    (tmp_path / "signers.json").write_text(json.dumps({"signers": signers}), encoding="utf-8")
    monkeypatch.setattr(G, "SIGNERS", tmp_path / "signers.json")
    m, _ = RM.build(REPO)
    body = {**{k: v for k, v in m.items() if k != "manifest_sha256"}, "source": {**m["source"], "uncommitted_files": 0}}
    (tmp_path / "release-manifest.json").write_text(json.dumps({**body, "manifest_sha256": RM._sha(RM.canonical(body))}), encoding="utf-8")
    tool.at = tmp_path
    tool.sign = lambda role, f="gate.json": tool.main(["sign", str(tmp_path / f), "--key", str(tmp_path / f"{role}.pem"), "--key-id", f"k-{role}",
                                                       "--role", role])
    tool.base = ["--manifest", str(tmp_path / "release-manifest.json")]
    return tool


def test_the_repository_itself_opens_nothing(desk):
    # both change only by a reviewed change that people make: then this test is changed with it
    assert not desk.decision_accepted()
    assert desk.main(["new", "--environment", "staging", *desk.base, "--out", str(desk.at / "gate.json")]) == 2
    assert not (desk.at / "gate.json").exists()


def test_two_people_open_staging_and_three_with_evidence_production(desk, monkeypatch, capsys):
    monkeypatch.setattr(desk, "decision_accepted", lambda: True)
    gate = str(desk.at / "gate.json")
    assert desk.main(["new", "--environment", "staging", *desk.base, "--out", gate, "--days", "93"]) == 2
    assert desk.main(["new", "--environment", "staging", *desk.base, "--out", gate]) == 0
    verify = ["verify", gate, "--environment", "staging", *desk.base]
    assert desk.sign("account_owner") == 0 and desk.main(verify) == 1
    assert "GATE_SIGNATURE_MISSING: independent_reviewer" in capsys.readouterr().out
    assert desk.sign("release_human") == 2  # this role has no part in a staging record
    assert desk.sign("independent_reviewer") == 0 and desk.main(verify) == 0
    assert desk.main([*verify[:3], "production", *desk.base]) == 1  # never for the other environment
    changed = json.loads(Path(gate).read_text(encoding="utf-8"))
    changed["valid_until"] = changed["valid_until"].replace("202", "203", 1)
    Path(gate).write_text(json.dumps(changed), encoding="utf-8")
    assert desk.main(verify) == 1
    new = ["new", "--environment", "production", *desk.base, "--out", str(desk.at / "p.json")]
    assert desk.main(new) == 2 and "T19, T47, T50" in capsys.readouterr().out
    (desk.at / "report.txt").write_text("evidence", encoding="utf-8")
    assert desk.main([*new, "--evidence", *(f"{g}={desk.at / 'report.txt'}" for g in ("T19", "T47", "T50"))]) == 0
    for role in ("account_owner", "independent_reviewer", "release_human"):
        assert desk.sign(role, "p.json") == 0
    assert desk.main(["verify", str(desk.at / "p.json"), "--environment", "production", *desk.base]) == 0


@pytest.fixture
def form(tmp_path, desk, monkeypatch, capsys):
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
    assert "GOOGLE_CLIENT_ID" in form(BN_YOUTUBE_CONNECT_ENABLED="1")[0]
    assert "gate.json, providers.json" in form(BN_REAL_CONTENT_ENABLED="1")[0]


def test_real_content_needs_the_files_of_exactly_this_release_and_server(form, desk, monkeypatch):
    monkeypatch.setattr(desk, "decision_accepted", lambda: True)
    a = form.dir / "activation"
    a.mkdir()
    for n in ("providers.json", "provider_gateway.json"):
        (a / n).write_text("{}", encoding="utf-8")
    shutil.copyfile(desk.at / "release-manifest.json", a / "release-manifest.json")
    desk.main(["new", "--environment", "staging", *desk.base, "--out", str(a / "gate.json")])
    rc, env, out = form(BN_REAL_CONTENT_ENABLED="1", BN_CLIENT_SPENDING_ENABLED="1")
    assert rc == 0 and "switched on: BN_REAL_CONTENT_ENABLED, BN_CLIENT_SPENDING_ENABLED" in out
    assert env["BN_GENERATION_WORKER_ENABLED"] == env["BN_GENERATION_REAL_ENABLED"] == env["BN_CLIENT_SPENDING_ENABLED"] == "1"
    assert env["BN_RELEASE_MANIFEST"] and env["BN_YOUTUBE_CONNECT_ENABLED"] == "0"
    assert "BN_MANUAL_RELEASE_ENABLED=0" in (form.root / "backend.config.env").read_text(encoding="utf-8")  # publishing stays shut
    assert {p.name for p in (form.root / "generation").iterdir()} == {"release-manifest.json", "gate.json", "providers.json", "provider_gateway.json"}
    good = json.loads((a / "gate.json").read_text(encoding="utf-8"))
    (a / "gate.json").write_text(json.dumps({**good, "environment": "production"}), encoding="utf-8")
    assert "this server is staging" in form(BN_REAL_CONTENT_ENABLED="1")[0]
    (a / "gate.json").write_text(json.dumps({**good, "release_commit": "a" * 40}), encoding="utf-8")
    assert "needs its own signed record" in form(BN_REAL_CONTENT_ENABLED="1")[0]
    rc, env, _ = form()  # switched off again: nothing of it stays
    assert rc == 0 and env["BN_GENERATION_REAL_ENABLED"] == "0" and not (form.root / "generation/gate.json").exists()


def test_every_file_the_paid_path_reads_reaches_the_programs_that_ask_for_it():
    """What was missing until 28 December 2026: without the release manifest every record was refused, without the gateway file every order."""
    d = REPO / "infra/deploy"
    gen = yaml.safe_load((d / "topology/compose.generation.yml").read_text(encoding="utf-8"))["services"]
    app = yaml.safe_load((d / "compose.yml").read_text(encoding="utf-8"))["services"]
    core = yaml.safe_load((d / "topology/compose.workers.yml").read_text(encoding="utf-8"))["services"]
    for name, parts in {"backend": (app["backend"], gen["backend"]), "worker-core": (core["worker-core"], gen["worker-core"]),
                        "worker-generation": (gen["worker-generation"],)}.items():
        env = {k: v for p in parts for k, v in p["environment"].items()}
        mounted = [str(v).split(":")[-2] if str(v).endswith(":ro") else str(v).split(":")[-1] for p in parts for v in p["volumes"]]
        for k in ("BN_GENERATION_GATE_FILE", "BN_PROVIDER_CONFIG", "BN_PROVIDER_GATEWAY_CONFIG", "BN_PROVIDER_ACCOUNTS", "BN_HEYGEN_CATALOG"):
            assert any(env[k] == m or env[k].startswith(m + "/") for m in mounted), (name, k)
        assert "/run/brain-nexus/release-manifest.json" in mounted and "BN_RELEASE_MANIFEST" in env, name
