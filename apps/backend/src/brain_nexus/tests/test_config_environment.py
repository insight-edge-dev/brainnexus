"""Central configuration layer, environment separation, secret hygiene and deployment artifacts (DB-free)."""

from __future__ import annotations

import json
import secrets
from pathlib import Path

import pytest
import yaml

from brain_nexus.config import environment as E
from brain_nexus.config.settings import SettingsError, load_settings

REPO = E.REPO_ROOT
SENTINEL = "sentinel-" + secrets.token_hex(12)  # a unique "secret" that must never appear in any output


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


DEPLOYED_OK = {
    "BN_PG_HOST": "db.internal", "BN_PG_PORT": "5432", "BN_DB_NAME": "brain_nexus_staging",
    "BN_DB_OWNER_ROLE": "bn_owner", "BN_DB_APP_ROLE": "bn_app", "BN_PROTO_APP_PASSWORD": SENTINEL,
    "BN_PROTO_AUDIT_HMAC_KEY": "ab" * 32, "BN_PROTO_AUDIT_KEY_ID": "staging-2026-12",
    "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "brain-nexus-staging",
    "BN_OBJECTSTORE_ENDPOINT": "s3.internal:443", "BN_WATCHDOG_URL": "http://watchdog:8090/",
}


@pytest.fixture
def deployed_env(monkeypatch):
    """A clean process environment for staging/production checks (restored afterwards)."""
    for k in list(DEPLOYED_OK) + ["BN_PROTO_DEV_TOKENS", "BN_TEST_PG_DISPOSABLE", "BN_COMPOSE_ENV_FILE",
                                  "BN_PROVIDER_REAL_ENABLED", "BN_LIVE_PUBLISHING"]:
        monkeypatch.delenv(k, raising=False)

    def apply(env: str, **overrides: str | None):
        monkeypatch.setenv("BN_ENV", env)
        for k, v in {**DEPLOYED_OK, **overrides}.items():
            if v is None:
                monkeypatch.delenv(k, raising=False)
            else:
                monkeypatch.setenv(k, v)
    return apply


# ---- environment names and file parsing -------------------------------------------------------------------------

@pytest.mark.parametrize("raw,canon", [(None, "development"), ("dev", "development"), ("DEVELOPMENT", "development"),
                                       ("staging", "staging"), ("production", "production"), ("test", "test")])
def test_environment_names(raw, canon):
    assert E.canonical_env(raw) == canon


def test_unknown_environment_refused():
    with pytest.raises(E.ConfigError):
        E.canonical_env("prod-ish")


def test_env_file_parser(tmp_path):
    f = _write(tmp_path, ".env", '# c\n\nexport A=1\nB="two words"\nC=\'x\'\nD=\nE=a=b\n')
    assert E.parse_env_file(f) == {"A": "1", "B": "two words", "C": "x", "D": "", "E": "a=b"}
    bad = _write(tmp_path, "bad.env", f"lower={SENTINEL}\n")
    with pytest.raises(E.ConfigError) as e:
        E.parse_env_file(bad)
    assert SENTINEL not in str(e.value)


# ---- precedence -----------------------------------------------------------------------------------------------------

def test_precedence_runtime_over_root_env_over_legacy(tmp_path):
    _write(tmp_path, ".env", "A=root\nB=root\nOPENAI_API_KEY=from-root\n")
    _write(tmp_path, ".local/provider.env", "A=legacy\nB=legacy\nC=legacy\nOPENAI_API_KEY=from-legacy\n")
    _write(tmp_path, "infra/compose/.env", "POSTGRES_PORT=6543\nGARAGE_ADMIN_TOKEN=x\n")
    environ = {"BN_ENV": "development", "A": "runtime"}
    src = E.bootstrap_environment(environ, tmp_path, refresh=True)
    assert (src.get("A"), src.source("A")) == ("runtime", "runtime")
    assert (src.get("B"), src.source("B")) == ("root", "runtime")  # exported, so it is now in the process env
    assert environ["B"] == "root" and environ["C"] == "legacy" and environ["OPENAI_API_KEY"] == "from-root"
    assert src.get("POSTGRES_PORT") == "6543" and "POSTGRES_PORT" not in environ  # compose layer: read, not exported
    assert src.get("GARAGE_ADMIN_TOKEN") is None  # only Postgres keys are taken from the compose file
    assert set(src.files_read) == {".env", ".local/provider.env", "infra/compose/.env"}


def test_empty_values_do_not_override(tmp_path):
    _write(tmp_path, ".env", "OPENAI_API_KEY=\n")
    _write(tmp_path, ".local/provider.env", "OPENAI_API_KEY=legacy-value\n")
    environ = {"BN_ENV": "development"}
    E.bootstrap_environment(environ, tmp_path, refresh=True)
    assert environ["OPENAI_API_KEY"] == "legacy-value"


@pytest.mark.parametrize("env", ["staging", "production", "test"])
def test_deployed_and_test_never_read_local_secret_files(tmp_path, env):
    _write(tmp_path, ".env", f"OPENAI_API_KEY={SENTINEL}\n")
    _write(tmp_path, ".local/provider.env", f"OPENAI_API_KEY={SENTINEL}\n")
    environ = {"BN_ENV": env}
    src = E.bootstrap_environment(environ, tmp_path, refresh=True)
    assert "OPENAI_API_KEY" not in environ and src.get("OPENAI_API_KEY") is None
    assert ".env" not in src.files_read and ".local/provider.env" not in src.files_read


def test_a_local_file_cannot_switch_to_production(tmp_path):
    _write(tmp_path, ".env", "BN_ENV=production\n")
    with pytest.raises(E.ConfigError):
        E.resolve_sources({"BN_ENV": "development"}, tmp_path)


@pytest.mark.parametrize("env", ["development", "test"])
def test_a_named_compose_file_that_is_missing_is_an_error_not_another_port(tmp_path, env):
    """D-55: an untranslated Git Bash path was "missing", the default port was used, and the connection timed out."""
    with pytest.raises(E.ConfigError, match="BN_COMPOSE_ENV_FILE"):
        E.resolve_sources({"BN_ENV": env, "BN_COMPOSE_ENV_FILE": "/c/Users/nobody/infra/compose/.env"}, tmp_path)
    assert E.resolve_sources({"BN_ENV": env}, tmp_path).get("POSTGRES_PORT") is None  # none named: the defaults, as before


def test_config_files_switch_disables_repository_files():
    src = E.resolve_sources({"BN_ENV": "development", "BN_CONFIG_FILES": "0"})
    assert ".env" not in src.files_read and ".local/provider.env" not in src.files_read


# ---- staging / production validation (fail closed, names only) -----------------------------------------------------

def test_staging_requires_explicit_injected_values(deployed_env):
    deployed_env("staging", BN_PG_HOST=None, BN_TEMPORAL_TARGET=None)
    with pytest.raises(SettingsError) as e:
        load_settings()
    assert "BN_PG_HOST" in str(e.value) and "BN_TEMPORAL_TARGET" in str(e.value) and SENTINEL not in str(e.value)


def test_staging_valid_configuration(deployed_env):
    deployed_env("staging")
    s = load_settings()
    assert s.env == "staging" and s.db.name == "brain_nexus_staging" and s.db.persistent
    assert s.runtime.temporal_target == "temporal:7233" and s.runtime.watchdog_host_port() == ("watchdog", 8090)
    assert SENTINEL not in repr(s)


@pytest.mark.parametrize("key,value", [("BN_PROTO_DEV_TOKENS", "{}"), ("BN_TEST_PG_DISPOSABLE", "1"),
                                       ("BN_COMPOSE_ENV_FILE", "/x/.env")])
def test_deployed_refuses_development_mechanisms(deployed_env, key, value):
    deployed_env("staging", **{key: value})
    with pytest.raises(SettingsError, match=key):
        load_settings()


def test_deployed_refuses_development_audit_key_id(deployed_env):
    deployed_env("staging", BN_PROTO_AUDIT_KEY_ID="dev-ephemeral")
    with pytest.raises(SettingsError):
        load_settings()


@pytest.mark.parametrize("key,value", [("BN_PG_HOST", "127.0.0.1"), ("BN_TEMPORAL_TARGET", "localhost:7233"),
                                       ("BN_OBJECTSTORE_ENDPOINT", "127.0.0.1:3900")])
def test_production_refuses_loopback(deployed_env, key, value):
    deployed_env("production", **{key: value})
    with pytest.raises(SettingsError, match=key):
        load_settings()


def test_production_hold_refuses_real_provider_enablement(deployed_env):
    deployed_env("production", BN_PROVIDER_REAL_ENABLED="1")
    with pytest.raises(SettingsError, match="HOLD"):
        load_settings()


def test_live_publishing_refused_everywhere(deployed_env):
    deployed_env("staging", BN_LIVE_PUBLISHING="true")
    with pytest.raises(SettingsError):
        load_settings()


@pytest.mark.parametrize("env", ["staging", "production"])
def test_dev_token_authenticator_refused_when_deployed(monkeypatch, env):
    from brain_nexus.core.authz import DevTokenAuthenticator

    monkeypatch.setenv("BN_ENV", env)
    with pytest.raises(RuntimeError):
        DevTokenAuthenticator({})


# ---- verification output never carries a value ---------------------------------------------------------------------

def test_config_check_reports_presence_never_values(monkeypatch):
    from brain_nexus.config import check

    monkeypatch.setenv("OPENAI_API_KEY", SENTINEL)
    result, code = check.report()
    text = json.dumps(result)
    assert SENTINEL not in text
    assert result["provider"]["credential"] == "present" and result["variables"]["OPENAI_API_KEY"]["secret"]
    assert result["network_calls"] == 0 and result["provider"]["real_enabled_flag"] is False


def test_config_check_reports_heygen_presence_never_values(monkeypatch):
    from brain_nexus.config import check

    monkeypatch.setenv("HEYGEN_API_KEY", SENTINEL)
    monkeypatch.delenv("HEYGEN_WEBHOOK_SECRET", raising=False)
    result, _ = check.report()
    assert SENTINEL not in json.dumps(result)
    assert result["variables"]["HEYGEN_API_KEY"]["secret"] and result["variables"]["HEYGEN_WEBHOOK_SECRET"]["secret"]
    assert result["providers"]["heygen"] == {"credential_env": "HEYGEN_API_KEY", "credential": "present",
                                             "credential_source": result["providers"]["heygen"]["credential_source"]}
    assert result["providers"]["heygen_webhook"]["credential"] == "absent"
    example = E.parse_env_file(REPO / ".env.example")
    assert example["HEYGEN_API_KEY"] == "" and example["HEYGEN_WEBHOOK_SECRET"] == ""


def test_probes_are_outside_the_api_contract():
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator

    app = create_app(settings=load_settings(), authn=DevTokenAuthenticator({}))
    paths = app.openapi()["paths"]
    assert "/livez" not in paths and "/readyz" not in paths
    client = TestClient(app)
    assert client.get("/livez").json() == {"status": "ok"}
    r = client.get("/readyz")  # the unit-test process has no database: not ready, reported (never raised)
    assert r.status_code in (200, 503) and r.json()["status"] in ("ready", "not_ready")


# ---- watchdog probe allow-list ---------------------------------------------------------------------------------------

def test_watchdog_probes_only_loopback_or_allow_listed_hosts(monkeypatch):
    from brain_nexus.analytics.watchdog.registry import RegistrationError, require_loopback

    monkeypatch.delenv("BN_WATCHDOG_PROBE_HOSTS", raising=False)
    require_loopback("http://127.0.0.1:8000/livez")
    with pytest.raises(RegistrationError):
        require_loopback("http://backend:8000/livez")
    monkeypatch.setenv("BN_WATCHDOG_PROBE_HOSTS", "backend,frontend")
    require_loopback("http://backend:8000/livez")
    with pytest.raises(RegistrationError):
        require_loopback("http://evil.example:80/")
    monkeypatch.setenv("BN_WATCHDOG_PROBE_HOSTS", "bad host!")
    with pytest.raises(RegistrationError):
        require_loopback("http://backend:8000/livez")


# ---- committed templates and deployment artifacts ------------------------------------------------------------------

def test_env_example_is_safe_and_documented():
    example = E.parse_env_file(REPO / ".env.example")
    assert example["BN_ENV"] == "development" and example["BN_PROVIDER_REAL_ENABLED"] == "0"
    assert example["OPENAI_API_KEY"] == ""
    doc = (REPO / "docs" / "operations" / "CONFIGURATION.md").read_text(encoding="utf-8")
    from brain_nexus.config.check import VARIABLES
    from brain_nexus.config.settings import REQUIRED_WHEN_DEPLOYED

    for name in set(example) | set(VARIABLES) | set(REQUIRED_WHEN_DEPLOYED):
        assert f"`{name}`" in doc, f"{name} is not documented in docs/operations/CONFIGURATION.md"


@pytest.mark.parametrize("dockerfile", ["apps/backend/Dockerfile", "apps/frontend/Dockerfile"])
def test_dockerfiles_multistage_nonroot_healthcheck_no_secrets(dockerfile):
    text = (REPO / dockerfile).read_text(encoding="utf-8")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    assert sum(ln.startswith("FROM ") for ln in lines) >= 2
    users = [ln for ln in lines if ln.startswith("USER ")]
    assert users and all("root" not in u.split()[1] and u.split()[1] not in ("0", "0:0") for u in users)
    assert any(ln.startswith("HEALTHCHECK") for ln in lines)
    for ln in lines:
        if ln.startswith(("COPY", "ADD")):
            assert ".env" not in ln and ".local" not in ln
        if ln.startswith(("ENV", "ARG")):
            assert not any(w in ln.upper() for w in ("PASSWORD", "SECRET", "API_KEY", "TOKEN="))


def test_dockerignore_is_an_allowlist():
    body = [ln.strip() for ln in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")]
    assert body[0] == "**" and "**/.env" in body and "**/.local" in body
    assert not any(ln.startswith("!") and ("reference" in ln or ".local" in ln or ".env" in ln) for ln in body)


def test_deploy_compose_network_and_secret_boundaries():
    doc = yaml.safe_load((REPO / "infra" / "deploy" / "compose.yml").read_text(encoding="utf-8"))
    services = doc["services"]
    published = {name: svc["ports"] for name, svc in services.items() if svc.get("ports")}
    assert list(published) == ["frontend"] and all(p.startswith("127.0.0.1:") for p in published["frontend"])
    assert doc["networks"]["data"]["internal"] is True
    for name, svc in services.items():
        env = svc.get("environment") or {}
        assert not any(w in k for k in env for w in ("PASSWORD", "SECRET", "API_KEY", "HMAC", "TOKEN")), name
        assert svc.get("restart") in ("unless-stopped", "no"), name
    assert services["backend"]["environment"]["BN_PROVIDER_REAL_ENABLED"] == "0"
    for name in ("backend", "frontend", "watchdog"):
        assert services[name]["read_only"] is True and "ALL" in services[name]["cap_drop"]
        assert services[name]["deploy"]["resources"]["limits"], name
    assert "env_file" not in services["frontend"] or all("BN_APP_SECRETS_FILE" not in f
                                                         for f in services["frontend"]["env_file"])
