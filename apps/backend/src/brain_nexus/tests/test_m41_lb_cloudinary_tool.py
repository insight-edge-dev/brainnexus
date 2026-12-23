"""Mission 41 lane B (DB-free): the Cloudinary operator tool (``./dev.sh cloudinary ...``), the human-only guard, the
activation CLI for ``--provider cloudinary``, the worker credential guard and the secret-scan rule.

No database, no network: the one "check" that completes goes to the fake (``tests/cloudinary_fake.py``) through an
injected transport. Credentials are test placeholders and must never appear in any output.
"""

from __future__ import annotations

import importlib.util
import io
import json
import time
from pathlib import Path

import pytest

from brain_nexus.media import cloudinary_store as cs
from brain_nexus.tests.cloudinary_fake import CLOUD, ENV, KEY, SECRET, FakeCloudinary

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"m41lb_{name}", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


tool = _load("cloudinary_tool")
activation = _load("openai_activation")


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def _io(environ: dict, *, tty: bool = True, typed: str | None = None, transport=None):
    calls: list[str] = []

    def db_factory():
        calls.append("db")
        raise AssertionError("the database must not be touched before a confirmed human action")

    out = _Tty() if tty else io.StringIO()

    def input_fn(prompt: str) -> str:
        line = next(x for x in out.getvalue().splitlines() if x.startswith("    I "))
        return line.strip() if typed is None else typed

    return {"stdin": _Tty() if tty else io.StringIO(), "stdout": out, "environ": environ, "input_fn": input_fn,
            "db_factory": db_factory, "transport": transport, "bootstrap": False}, calls


def _json_lines(buf: io.StringIO) -> list[dict]:
    return [json.loads(x) for x in buf.getvalue().splitlines() if x.startswith("{")]


def _no_secret(text: str) -> None:
    for v in (SECRET, KEY, CLOUD):
        assert v not in text


def _config(tmp_path: Path, **kw) -> Path:
    p = tmp_path / "cloudinary_store.json"
    data = {"environment": "test", "allowed_tenants": ["tenant-a"], "cost_basis": "OWNER_ATTESTED_FREE_PLAN", **kw}
    p.write_text(json.dumps(cs.StoreSettings.model_validate(data).model_dump(mode="json", by_alias=True)),
                 encoding="utf-8")
    return p


# ---- readiness + prepare-config (offline) ---------------------------------------------------------------------------
def test_readiness_is_offline_names_only_and_exits_2_while_anything_is_missing(tmp_path):
    iox, calls = _io({cs.CONFIG_ENV: str(tmp_path / "missing.json")})
    assert tool.main(["readiness"], io=iox) == tool.EXIT_REFUSED
    rep, = _json_lines(iox["stdout"])
    assert rep["ready"] is False and rep["network_calls"] == 0 and rep["real_calls_made"] == 0
    assert {"CREDENTIALS_MISSING", "CONFIG_MISSING", "BACKEND_NOT_SELECTED", "INDEX_ROOT_NOT_CONFIGURED",
            "ACTIVATION_NOT_CHECKED"} <= set(rep["blockers"])
    assert rep["credentials"] == {n: {"present": False, "source": None} for n in cs.CRED_ENV}
    env = {**ENV, cs.CONFIG_ENV: str(_config(tmp_path)), "BN_MEDIA_STORE_BACKEND": "cloudinary",
           "BN_MEDIA_STORE_DIR": str(tmp_path / "store")}
    iox, calls = _io(env)
    assert tool.main(["readiness"], io=iox) == tool.EXIT_REFUSED  # the records were not checked (offline)
    text = iox["stdout"].getvalue()
    rep, = _json_lines(iox["stdout"])
    assert rep["blockers"] == ["ACTIVATION_NOT_CHECKED"] and calls == []
    assert all(c["present"] for c in rep["credentials"].values()) and rep["config"]["valid"] is True
    assert rep["config"]["delivery_type"] == "authenticated" and rep["config"]["direct_download_urls"] is False
    assert all(u.startswith("https://cloudinary.com/documentation/") for u in rep["doc_sources"])
    _no_secret(text)


def test_prepare_config_writes_a_disabled_config_and_never_overwrites_without_force(tmp_path):
    path = tmp_path / "cfg" / "cloudinary_store.json"
    env = {cs.CONFIG_ENV: str(path)}
    iox, _ = _io(env)
    assert tool.main(["prepare-config", "--tenant", "tenant-a", "--tenant", "tenant-b"], io=iox) == tool.EXIT_OK
    out, = _json_lines(iox["stdout"])
    s = cs.StoreSettings.load(path)
    assert out["config_sha256"] == s.config_sha256() and out["network_calls"] == 0
    assert s.cost_basis == "PENDING_OWNER" and cs.settings_problems(s) == ["COST_BASIS_PENDING_OWNER"]
    assert s.allowed_tenants == ("tenant-a", "tenant-b") and s.delivery_type == "authenticated"
    iox, _ = _io(env)
    assert tool.main(["prepare-config", "--tenant", "tenant-a"], io=iox) == tool.EXIT_REFUSED
    assert _json_lines(iox["stdout"])[0]["codes"] == ["CONFIG_EXISTS"]
    iox, _ = _io(env)
    assert tool.main(["prepare-config", "--tenant", "tenant-c", "--force"], io=iox) == tool.EXIT_OK
    assert path.with_name(path.name + ".bak").is_file() and cs.StoreSettings.load(path).allowed_tenants == \
        ("tenant-c",)
    iox, _ = _io({**ENV, **env, "BN_MEDIA_STORE_BACKEND": "cloudinary", "BN_MEDIA_STORE_DIR": str(tmp_path)})
    assert tool.main(["readiness"], io=iox) == tool.EXIT_REFUSED
    assert "COST_BASIS_PENDING_OWNER" in _json_lines(iox["stdout"])[0]["blockers"]


def test_plan_lists_local_assets_without_uploading(tmp_path):
    from brain_nexus.media.rights import Provenance
    from brain_nexus.media.store import LocalAssetStore

    root = tmp_path / "store"
    rec = LocalAssetStore(root).put("tenant-a", "brand-a1", b"plain text caption file\n",
                                    Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True))
    iox, calls = _io({cs.CONFIG_ENV: str(_config(tmp_path)), "BN_MEDIA_STORE_DIR": str(root)})
    assert tool.main(["plan", "--tenant", "tenant-a", "--brand", "brand-a1"], io=iox) == tool.EXIT_OK
    plan, = _json_lines(iox["stdout"])
    assert plan["uploads_made"] == 0 and plan["network_calls"] == 0 and plan["execution"] == "NOT_IMPLEMENTED"
    item, = plan["items"]
    assert item["sha256"] == rec.sha256 and item["public_id"] == f"bn/test/tenant-a/brand-a1/{rec.sha256}"
    assert calls == []


# ---- HUMAN ONLY commands ---------------------------------------------------------------------------------------------
HUMAN_CMDS = [
    ["check", "--name", "Ada Owner"],
    ["reconcile", "--tenant", "tenant-a", "--name", "Ada Owner"],
    ["purge", "--tenant", "tenant-a", "--brand", "brand-a1", "--sha", "a" * 64, "--name", "Ada Owner",
     "--actor-id", "owner-1", "--reason", "test"],
]


@pytest.mark.parametrize("cmd", HUMAN_CMDS, ids=lambda c: c[0])
def test_human_only_commands_refuse_agents_ci_and_non_interactive_sessions(cmd, tmp_path):
    fake = FakeCloudinary(now=time.time)
    base = {**ENV, cs.CONFIG_ENV: str(_config(tmp_path)), "BN_MEDIA_STORE_DIR": str(tmp_path)}
    for environ, tty, code in (({**base, "CLAUDECODE": "1"}, True, "AGENT_OR_CI_SESSION"),
                               ({**base, "CI": "true"}, True, "AGENT_OR_CI_SESSION"),
                               (base, False, "INTERACTIVE_TERMINAL_REQUIRED")):
        iox, calls = _io(environ, tty=tty, transport=fake.transport())
        assert tool.main(cmd, io=iox) == tool.EXIT_REFUSED and calls == []
        assert code in _json_lines(iox["stdout"])[-1]["codes"]
    iox, calls = _io(base, typed="I Ada Owner SOMETHING ELSE", transport=fake.transport())
    assert tool.main(cmd, io=iox) == tool.EXIT_REFUSED and calls == []
    assert "CONFIRMATION_MISMATCH" in _json_lines(iox["stdout"])[-1]["codes"]
    assert fake.calls == []  # nothing was sent, whatever the refusal
    _no_secret(iox["stdout"].getvalue())


def test_check_after_the_typed_phrase_makes_exactly_one_ping(tmp_path):
    fake = FakeCloudinary(now=time.time)
    env = {**ENV, cs.CONFIG_ENV: str(_config(tmp_path))}
    iox, calls = _io(env, transport=fake.transport())
    assert tool.main(["check", "--name", "Ada Owner"], io=iox) == tool.EXIT_OK
    assert "MAKE ONE FREE READ-ONLY CLOUDINARY PING" in iox["stdout"].getvalue()
    res = _json_lines(iox["stdout"])[-1]
    assert (res["event"], res["http_status"], res["status"], res["network_calls"]) == ("cloudinary-check", 200, "ok", 1)
    assert fake.calls == [("GET", "ping")] and calls == []
    _no_secret(iox["stdout"].getvalue())
    iox, _ = _io({cs.CONFIG_ENV: env[cs.CONFIG_ENV]}, transport=fake.transport())  # no credentials: names only
    assert tool.main(["check", "--name", "Ada Owner"], io=iox) == tool.EXIT_REFUSED
    assert _json_lines(iox["stdout"])[-1]["codes"] == ["CLOUDINARY_NOT_CONFIGURED"] and len(fake.calls) == 1


# ---- the activation records CLI (--provider cloudinary) ------------------------------------------------------------
def _act_io(typed: str | None = None):
    iox, calls = _io({}, typed=typed)
    return {k: iox[k] for k in ("stdin", "stdout", "environ", "input_fn", "db_factory")}, calls


def test_owner_verify_cloudinary_refuses_pending_decisions_and_unlisted_tenants(tmp_path, monkeypatch, capsys):
    argv = ["--provider", "cloudinary", "--tenant", "tenant-a", "owner-verify", "--name", "Ada Owner",
            "--actor-id", "owner-1", "--evidence-ref", "decision-1"]
    monkeypatch.setenv(cs.CONFIG_ENV, str(tmp_path / "missing.json"))
    iox, calls = _act_io()
    assert activation.main(argv, io=iox) == 2 and calls == []
    assert "CLOUDINARY_NOT_CONFIGURED" in capsys.readouterr().out
    monkeypatch.setenv(cs.CONFIG_ENV, str(_config(tmp_path, cost_basis="PENDING_OWNER")))
    iox, calls = _act_io()
    assert activation.main(argv, io=iox) == 2 and calls == []
    assert "COST_BASIS_PENDING_OWNER" in capsys.readouterr().out
    monkeypatch.setenv(cs.CONFIG_ENV, str(_config(tmp_path, delivery_type="private")))
    iox, calls = _act_io()
    assert activation.main(argv, io=iox) == 2 and "PRIVATE_DERIVED_VERSIONS_PUBLIC" in capsys.readouterr().out
    monkeypatch.setenv(cs.CONFIG_ENV, str(_config(tmp_path, allowed_tenants=["tenant-b"])))
    iox, calls = _act_io()
    assert activation.main(argv, io=iox) == 2 and "TENANT_NOT_ALLOWLISTED" in capsys.readouterr().out
    monkeypatch.setenv(cs.CONFIG_ENV, str(_config(tmp_path)))
    iox, calls = _act_io(typed="I Ada Owner VERIFY SOMETHING ELSE")  # the review is shown; a wrong phrase cancels
    assert activation.main(argv, io=iox) == 2 and calls == []
    shown = iox["stdout"].getvalue()
    assert "VERIFY THIS CLOUDINARY MEDIA STORE CONFIG" in shown and cs.StoreSettings.load(
        tmp_path / "cloudinary_store.json").config_sha256() in shown
    assert "CONFIRMATION_MISMATCH" in capsys.readouterr().out


def test_owner_verify_cloudinary_records_the_store_config_hash_after_the_phrase(tmp_path, monkeypatch, capsys):
    seen: dict = {}

    def fake_owner_verify(db, settings, p, h, **kw):
        seen.update(p=p, h=h, **kw)
        return 11

    from brain_nexus.connectors import activation_b91 as act

    monkeypatch.setattr(act, "owner_verify", fake_owner_verify)
    cfg = _config(tmp_path)
    monkeypatch.setenv(cs.CONFIG_ENV, str(cfg))
    iox, _ = _act_io()
    iox["db_factory"] = lambda: (object(), object())
    argv = ["--provider", "cloudinary", "--tenant", "tenant-a", "owner-verify", "--name", "Ada Owner",
            "--actor-id", "owner-1", "--evidence-ref", "decision-1"]
    assert activation.main(argv, io=iox) == 0
    assert seen["provider_id"] == "cloudinary" and seen["models"] == [cs.CAPABILITY]
    assert seen["config_sha256"] == cs.StoreSettings.load(cfg).config_sha256()
    assert seen["h"].attestation == "TTY_TYPED_PHRASE" and seen["p"].scope.tenant_id == "tenant-a"
    assert '"owner-verified"' in capsys.readouterr().out


def test_authorize_cloudinary_accepts_only_the_store_capability(capsys):
    iox, calls = _act_io()
    argv = ["--provider", "cloudinary", "authorize", "--models", "gpt-4o,cloudinary-media-store", "--name",
            "Ada Owner", "--actor-id", "owner-1", "--evidence-ref", "decision-1"]
    assert activation.main(argv, io=iox) == 2 and calls == []
    assert "MODEL_NOT_ALLOWLISTED" in capsys.readouterr().out


# ---- worker credential guard + secret scan ---------------------------------------------------------------------------
def test_worker_guard_refuses_cloudinary_credentials_unless_selected_and_scoped():
    from brain_nexus.workflows.worker_main import guard

    env = {"CLOUDINARY_CLOUD_NAME": "c", "CLOUDINARY_API_KEY": "k", "CLOUDINARY_API_SECRET": "s"}
    for role in ("media", "core"):
        refused = " ".join(guard(role, env))
        assert "CLOUDINARY_API_SECRET" in refused and "CLOUDINARY_API_KEY" in refused
    env["BN_MEDIA_STORE_BACKEND"] = "cloudinary"
    assert any("CLOUDINARY_API_SECRET" in v for v in guard("media", env))  # selected but not scoped: refused
    env["BN_MEDIA_ARTIFACT_STORE_SCOPE"] = "media-artifacts"
    assert not any("credential" in v for v in guard("media", env))
    env["OPENAI_API_KEY"] = "x"  # the scope admits the store's own key pair only
    assert any("OPENAI_API_KEY" in v for v in guard("media", env))
    env.pop("OPENAI_API_KEY")
    env["BN_MEDIA_STORE_BACKEND"] = "s3"  # the S3 exception never admits Cloudinary credentials
    assert any("CLOUDINARY_API_SECRET" in v for v in guard("media", env))


def test_secret_scan_flags_the_cloudinary_url_form_but_not_storage_refs():
    path = Path(__file__).resolve().parents[5] / "tools" / "ci" / "secret_scan.py"
    if not path.is_file():
        pytest.skip("tools/ci is not part of this checkout")
    spec = importlib.util.spec_from_file_location("m41lb_secret_scan", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(mod)
    rule = mod.RULES["cloudinary-url"]
    url = "cloudinary" + "://" + "1234567890" + ":" + "abcdefghijKLMNOP" + "@" + "democloud"  # built at runtime
    assert rule.search(f"CLOUDINARY_URL={url}")
    assert not rule.search("cloudinary://image/authenticated/bn/sandbox/tenant-a/brand-a1/" + "a" * 64)
