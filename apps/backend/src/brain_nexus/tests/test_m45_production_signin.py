"""Mission 45, section 6: the development sign-in cannot exist on a server (no database needed).

One test for every way it could come back: the API, the workers, the deployment files and the images. The page server
has its own in ``apps/frontend/e2e/m38-auth-hardening.spec.ts``, ``./dev.sh`` in its selftest and the finished images in
``tools/ci/image_auth_check.sh``. Token-looking values are made at run time."""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

import pytest
import yaml

from brain_nexus.config import environment as E
from brain_nexus.config import settings as S
from brain_nexus.core.authz import AuthError, DevTokenAuthenticator
from brain_nexus.sandbox.auth_router import RefuseBearerAuthenticator
from brain_nexus.workflows import worker_main as wm

REPO = E.REPO_ROOT
DEPLOY = REPO / "infra" / "deploy"
TOKEN = "t" * 40
TABLE = json.dumps({TOKEN: {"actor_id": "p1", "roles": ["admin"], "tenant_id": "t1", "human": True}})
SERVER = {
    "BN_PG_HOST": "db.internal", "BN_PG_PORT": "5432", "BN_DB_NAME": "brain_nexus_production",
    "BN_DB_OWNER_ROLE": "bn_owner", "BN_DB_APP_ROLE": "bn_app", "BN_PROTO_APP_PASSWORD": "p" * 24,
    "BN_PROTO_AUDIT_HMAC_KEY": "ab" * 32, "BN_PROTO_AUDIT_KEY_ID": "production-2026-12",
    "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "brain-nexus",
    "BN_OBJECTSTORE_ENDPOINT": "s3.internal:443", "BN_WATCHDOG_URL": "http://watchdog:8090/",
}


@pytest.fixture
def server(monkeypatch):
    for k in (*S.FORBIDDEN_WHEN_DEPLOYED, "BN_PROVIDER_REAL_ENABLED", "BN_LIVE_PUBLISHING"):
        monkeypatch.delenv(k, raising=False)
    for k, v in SERVER.items():
        monkeypatch.setenv(k, v)

    def named(value: str | None) -> None:
        monkeypatch.delenv("BN_ENV", raising=False) if value is None else monkeypatch.setenv("BN_ENV", value)
    return named


# ---- the API --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [None, "", "  ", "prod", "Prod", "produktion", "live", "stagin", "production", "Production",
                                  " STAGING "])
def test_no_development_token_unless_the_environment_names_development(monkeypatch, name):
    monkeypatch.setenv("BN_PROTO_DEV_TOKENS", TABLE)
    monkeypatch.delenv("BN_ENV", raising=False) if name is None else monkeypatch.setenv("BN_ENV", name)
    with pytest.raises(RuntimeError) as e:
        DevTokenAuthenticator.from_env()
    assert TOKEN not in str(e.value)


@pytest.mark.parametrize("name", ["dev", "Development", "test"])
def test_development_keeps_its_sign_in(monkeypatch, name):
    monkeypatch.setenv("BN_PROTO_DEV_TOKENS", TABLE)
    monkeypatch.setenv("BN_ENV", name)
    assert DevTokenAuthenticator.from_env().authenticate(f"Bearer {TOKEN}").actor_id == "p1"


@pytest.mark.parametrize("name", [None, "", "dev", "development", "test", "prod", "Prodction"])
def test_a_server_whose_environment_is_missing_or_wrong_does_not_start(server, name):
    """Everything else of the server is right; the name alone is missing, empty, misspelt or that of a developer."""
    server(name)
    with pytest.raises(S.SettingsError) as e:
        S.load_settings()
    assert "p" * 24 not in str(e.value)


def test_development_does_not_start_beside_a_database_of_another_computer(monkeypatch, server):
    for k in S.ONLY_WHEN_DEPLOYED:
        monkeypatch.delenv(k)
    server("development")
    with pytest.raises(S.SettingsError, match="BN_PG_HOST"):
        S.load_settings()


@pytest.mark.parametrize("name", ["production", "Production", "staging"])
@pytest.mark.parametrize("setting", S.DEV_SIGN_IN)
def test_a_server_with_a_development_sign_in_setting_does_not_start(monkeypatch, server, name, setting):
    server(name)
    assert S.load_settings().env in E.DEPLOYED
    monkeypatch.setenv(setting, TOKEN)
    with pytest.raises(S.SettingsError, match=setting) as e:
        S.load_settings()
    assert TOKEN not in str(e.value)


def test_a_server_refuses_every_bearer_token():
    for value in (None, "", f"Bearer {TOKEN}", "Bearer ", "Basic eDp5"):
        with pytest.raises(AuthError):
            RefuseBearerAuthenticator().authenticate(value)


# ---- the workers ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("setting", S.DEV_SIGN_IN)
def test_a_worker_on_a_server_refuses_the_same_settings(setting):
    env = {"BN_ENV": "production", "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "x", setting: TOKEN}
    problems = " ".join(wm.guard("media", env))
    assert setting in problems and TOKEN not in problems


# ---- the deployment files -------------------------------------------------------------------------------------------

def test_no_deployment_file_sets_a_development_sign_in():
    assert sorted(p.name for p in (DEPLOY / "env-guard").glob("*.yml")) == ["production.yml", "staging.yml"]
    class Loader(yaml.SafeLoader):
        """compose's own tags (``!reset null`` takes a setting away)"""

    Loader.add_multi_constructor("!", lambda loader, tag, node: None)
    offline = re.compile(r"offline-demo|mock", re.I)
    for path in [DEPLOY / "compose.yml", *sorted((DEPLOY / "topology").glob("compose*.yml"))]:
        for name, service in (yaml.load(path.read_text(encoding="utf-8"), Loader).get("services") or {}).items():
            env = service.get("environment") or {}
            env = dict(x.partition("=")[::2] for x in env) if isinstance(env, list) else env
            where = f"{path.name}:{name}"
            assert not set(env) & set(S.FORBIDDEN_WHEN_DEPLOYED), where
            assert not offline.search(str(env.get("BN_API_MODE", ""))), where
            named = env.get("BN_ENV")
            assert named is None or str(named) in ("staging", "production") or str(named).startswith("${BN_DEPLOY_ENV"), where
    for path in DEPLOY.rglob("*.example"):
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key in S.FORBIDDEN_WHEN_DEPLOYED:
                assert not value.strip(), f"{path.name}: {key}"
            if sep and key in ("BN_ENV", "BN_DEPLOY_ENV"):
                assert value.strip() in E.DEPLOYED, f"{path.name}: {key}"


# ---- the images -----------------------------------------------------------------------------------------------------

def _in_image(rel: str, rules: list[str]) -> bool:
    """The last matching rule decides, as Docker does it (``**`` crosses folders, a folder covers what is in it)."""
    keep = True
    for rule in rules:
        back, pattern = rule.startswith("!"), rule.lstrip("!").rstrip("/")
        pattern = pattern[3:] if pattern.startswith("**/") else pattern
        parts = rel.split("/")
        names = [rel, *("/".join(parts[:i]) for i in range(1, len(parts)))]
        if rule.lstrip("!").startswith("**/"):
            names += parts
        if pattern == "**" or any(fnmatch.fnmatch(n, pattern) and (n.count("/") == pattern.count("/") or "**" in pattern)
                                  for n in names):
            keep = back
    return keep


def test_the_images_hold_no_demo_account_and_no_development_sign_in():
    rules = [x.strip() for x in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
             if x.strip() and not x.startswith("#")]
    backend = REPO / "apps" / "backend"
    files = [p for d in ("scripts", "src") for p in (backend / d).rglob("*.*") if p.is_file() and "__pycache__" not in p.parts]
    sent = {p.relative_to(REPO).as_posix() for p in files if _in_image(p.relative_to(REPO).as_posix(), rules)}
    assert {"apps/backend/scripts/deploy_db.py", "apps/backend/scripts/deploy_identity.py",
            "apps/backend/scripts/restore_verify.py", "apps/backend/src/brain_nexus/app.py"} <= sent
    names = {Path(p).name for p in sent if "/scripts/" in p}
    assert not [n for n in names if n.startswith(("dev_", "demo_", "seed_")) or n in ("sandbox_db.py", "bootstrap_db.py")]
    assert not [p for p in sent if "/tests/" in p or p.endswith("scenarios/demo.py")]
    # nothing that stays needs what was left out
    out = {p.stem for p in files if p.relative_to(REPO).as_posix() not in sent and p.parent.name == "scripts"}
    for p in sorted(sent):
        if p.endswith(".py"):
            text = (REPO / p).read_text(encoding="utf-8")
            assert not re.search(rf"^\s*(?:import|from) (?:{'|'.join(sorted(out))})\b", text, re.M), p
            assert "scenarios import demo" not in text and "scenarios.demo" not in text, p
