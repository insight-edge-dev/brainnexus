"""FM-7 security hardening (DB-free): external tracing refused, MFA policy cannot be weakened when deployed,
the vulnerable orjson (PYSEC-2026-4403..4406) is not installed, deployment templates complete and
value-free, container hardening and pinning."""

from __future__ import annotations

import ast
import importlib.metadata
import json
import re
import secrets
from pathlib import Path

import pytest
import yaml

from brain_nexus.config import environment as E
from brain_nexus.config.environment import ConfigError, ConfigSources, Layer
from brain_nexus.config.settings import SettingsError, TRACING_CREDENTIALS, TRACING_FLAGS, load_settings

REPO = E.REPO_ROOT
SRC = REPO / "apps" / "backend" / "src" / "brain_nexus"
DEPLOY = REPO / "infra" / "deploy"
SENTINEL = "sentinel-" + secrets.token_hex(12)


# ---- external tracing (LangSmith/LangChain) refused in every environment ------------------------------------
@pytest.fixture
def clean_tracing(monkeypatch):
    for k in (*TRACING_FLAGS, *TRACING_CREDENTIALS):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_default_test_environment_has_tracing_off(clean_tracing):
    assert load_settings().env == "test"


@pytest.mark.parametrize("flag", TRACING_FLAGS)
def test_tracing_flag_refused(clean_tracing, flag):
    clean_tracing.setenv(flag, "true")
    with pytest.raises(SettingsError, match=flag):
        load_settings()


@pytest.mark.parametrize("cred", TRACING_CREDENTIALS)
def test_tracing_credential_refused_and_never_echoed(clean_tracing, cred):
    clean_tracing.setenv(cred, SENTINEL)
    with pytest.raises(SettingsError) as e:
        load_settings()
    assert cred in str(e.value) and SENTINEL not in str(e.value)


@pytest.mark.parametrize("value", ["false", "0", "", "off"])
def test_tracing_explicitly_off_is_accepted(clean_tracing, value):
    for flag in TRACING_FLAGS:
        clean_tracing.setenv(flag, value)
    assert load_settings().env == "test"


# ---- MFA for privileged roles cannot be configured away when deployed ---------------------------------------
_ISS = "https://idp.example.test"
_BASE = {"BN_OIDC_ISSUER": _ISS, "BN_OIDC_CLIENT_ID": "bn-console",
         "BN_OIDC_AUTHORIZATION_ENDPOINT": f"{_ISS}/a", "BN_OIDC_TOKEN_ENDPOINT": f"{_ISS}/t",
         "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(["https://console.example.test/auth/callback"]),
         "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_JWKS": json.dumps({"keys": [{"kid": "x", "kty": "RSA"}]})}


def _cfg(env: str, **extra: str):
    from brain_nexus.core import oidc

    return oidc.load_oidc_config(ConfigSources(env=env, layers=(Layer("t", {**_BASE, **extra}),)))


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("roles", [[], ["sandbox_approver"], ["tenant_admin", "sandbox_approver"]])
def test_deployed_refuses_mfa_policy_that_exempts_a_privileged_role(env, roles):
    with pytest.raises(ConfigError, match="BN_OIDC_MFA_PRIVILEGED_ROLES"):
        _cfg(env, BN_OIDC_MFA_PRIVILEGED_ROLES=json.dumps(roles))


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_default_and_extended_mfa_policy_accepted(env):
    from brain_nexus.core.oidc import DEFAULT_PRIVILEGED_ROLES

    assert _cfg(env).mfa.privileged_roles == DEFAULT_PRIVILEGED_ROLES
    extended = sorted(DEFAULT_PRIVILEGED_ROLES | {"publisher"})
    assert _cfg(env, BN_OIDC_MFA_PRIVILEGED_ROLES=json.dumps(extended)).mfa.privileged_roles == set(extended)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_may_exempt_the_super_admin_and_nobody_else(env):
    from brain_nexus.core.oidc import DEFAULT_PRIVILEGED_ROLES

    got = _cfg(env, BN_OIDC_MFA_EXEMPT_ROLES='["platform_admin"]').mfa.privileged_roles
    assert got == DEFAULT_PRIVILEGED_ROLES - {"platform_admin"}
    for other in sorted(DEFAULT_PRIVILEGED_ROLES - {"platform_admin"}):
        with pytest.raises(ConfigError, match="BN_OIDC_MFA_EXEMPT_ROLES"):
            _cfg(env, BN_OIDC_MFA_EXEMPT_ROLES=json.dumps(["platform_admin", other]))


def test_password_only_super_admin_keeps_no_other_privileged_role():
    from brain_nexus.core.authz import Scope
    from brain_nexus.core.oidc import InMemoryMembershipStore, Membership, OidcError, resolve_claims

    cfg = _cfg("production", BN_OIDC_MFA_EXEMPT_ROLES='["platform_admin"]',
               BN_OIDC_ROLE_MAP='{"admins": ["platform_admin"], "clients": ["tenant_admin"]}')
    store = InMemoryMembershipStore([Membership(issuer=_ISS, subject=s, actor_id=s, tenant_id="t", brand_id=None, property_id=None, roles=frozenset(r))
                                     for s, r in (("super", {"platform_admin", "tenant_admin"}), ("client", {"tenant_admin"}))])

    def sign_in(sub, groups):
        return resolve_claims({"sub": sub, "groups": groups, "amr": ["pwd"]}, issuer=_ISS, mapping=cfg.role_mapping, memberships=store,
                              requested=Scope(tenant_id="t", brand_id=None, property_id=None), mfa=cfg.mfa)

    r = sign_in("super", ["admins", "clients"])
    assert r.principal.roles == {"platform_admin"} and r.stripped_roles == {"tenant_admin"} and r.mfa is False
    for sub, groups in (("client", ["clients"]), ("client", ["admins", "clients"]), ("super", [])):  # no role, not on record, not in the group
        with pytest.raises(OidcError):
            sign_in(sub, groups)


def test_deployed_mfa_strips_privileged_roles_without_mfa_claim():
    from brain_nexus.core.oidc import DEFAULT_PRIVILEGED_ROLES

    pol = _cfg("production").mfa
    assert not pol.satisfied({"amr": ["pwd"]}) and not pol.satisfied({}) and pol.satisfied({"amr": ["pwd", "mfa"]})
    assert {"tenant_admin", "sandbox_approver", "billing_approver"} <= DEFAULT_PRIVILEGED_ROLES


# ---- orjson advisories: the package is not installed; no BRAIN NEXUS code reaches its stand-in / the remote client --------
def test_orjson_is_neither_locked_nor_installed_and_the_graph_library_works_without_it():
    lock = (REPO / "apps" / "backend" / "uv.lock").read_text(encoding="utf-8")
    assert not re.search(r'name = "(orjson|meteorjson)"', lock) and 'excludes = ["orjson"]' in lock
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.distribution("orjson")
    import langgraph_sdk.client  # noqa: F401 - the module that needs the name to load
    import orjson
    from langgraph.graph import END, START, StateGraph
    from langsmith._internal import _orjson as smith

    assert Path(orjson.__file__) == REPO / "apps" / "backend" / "src" / "orjson.py"
    assert smith.dumps.__module__ == "langsmith._internal._orjson"  # its own json way, not our stand-in
    g = StateGraph(dict)
    g.add_node("one", lambda s: {"n": s["n"] + 1})
    g.add_edge(START, "one")
    g.add_edge("one", END)
    assert g.compile().invoke({"n": 1}) == {"n": 2}


def test_the_stand_in_answers_like_json():
    import orjson

    value = {"a": [1, 2.5, None, True, "\u0915\u093e"], "b": {"c": "x"}}
    assert orjson.loads(orjson.dumps(value)) == value and orjson.dumps({"a": 1}) == b'{"a":1}'
    assert orjson.dumps({"p": Path("x")}, default=str, option=orjson.OPT_SERIALIZE_NUMPY | orjson.OPT_NON_STR_KEYS) == b'{"p":"x"}'
    for bad in (b"{", b"", b"\xff"):
        with pytest.raises(ValueError):
            orjson.loads(bad)
    with pytest.raises(ValueError):
        orjson.dumps(float("nan"))


_FORBIDDEN_IMPORTS = ("orjson", "meteorjson", "langgraph_sdk", "langsmith", "langgraph.pregel.remote")


def test_no_project_module_imports_orjson_or_remote_clients():
    offenders = []
    for path in SRC.rglob("*.py"):
        if "tests" in path.relative_to(SRC).parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            for n in names:
                if any(n == f or n.startswith(f + ".") for f in _FORBIDDEN_IMPORTS):
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno}:{n}")
            if isinstance(node, ast.Name) and node.id == "RemoteGraph":
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}:RemoteGraph")
    assert offenders == []


# ---- deployment templates (staging + production) --------------------------------------------------------------
def _compose_required_vars() -> set[str]:
    text = (DEPLOY / "compose.yml").read_text(encoding="utf-8")
    return set(re.findall(r"\$\{([A-Z0-9_]+):\?", text))


@pytest.mark.parametrize("template,env", [("deploy.env.example", "staging"),
                                          ("deploy.production.env.example", "production")])
def test_deploy_templates_cover_every_required_compose_variable(template, env):
    values = E.parse_env_file(DEPLOY / template)
    assert values["BN_DEPLOY_ENV"] == env
    missing = _compose_required_vars() - set(values)
    assert not missing, f"{template} lacks {sorted(missing)}"
    for k, v in values.items():
        assert not re.search(r"(PASSWORD|SECRET|TOKEN|HMAC|API_KEY)", k) or k.endswith("_FILE"), k
        if k.endswith("_IMAGE") and k != "BN_TEMPORAL_SERVER_IMAGE":
            assert "@sha256:" in v and ":latest" not in v, k
    if env == "production":
        assert not any(h in values[k] for k in ("BN_PG_HOST", "BN_TEMPORAL_TARGET", "BN_OBJECTSTORE_ENDPOINT")
                       for h in ("127.0.0.1", "localhost"))


def test_secret_templates_hold_names_only():
    files = sorted((DEPLOY / "secrets").glob("*.env.example"))
    assert {f.name for f in files} >= {"app.env.example", "migration.env.example", "frontend.env.example",
                                       "db-server.env.example"}
    for f in files:
        values = E.parse_env_file(f)
        assert values and all(v == "" for v in values.values()), f.name
    app = E.parse_env_file(DEPLOY / "secrets" / "app.env.example")
    assert {"BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_PROTO_AUDIT_KEY_ID"} <= set(app)
    assert "POSTGRES_PASSWORD" not in app  # admin credentials only in the migration job's file


def test_backend_config_template_is_non_secret_and_commented():
    lines = [ln for ln in (DEPLOY / "backend.config.env.example").read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    assert lines == []  # every setting is an opt-in example; no default value is shipped
    text = (DEPLOY / "backend.config.env.example").read_text(encoding="utf-8")
    assert "BN_OIDC_CLIENT_SECRET=" not in text  # secrets by reference only


def test_compose_backend_pins_tracing_off_and_loads_config_before_secrets():
    doc = yaml.safe_load((DEPLOY / "compose.yml").read_text(encoding="utf-8"))
    for name in ("backend", "migrate"):
        svc = doc["services"][name]
        env = svc["environment"]
        assert env["LANGSMITH_TRACING"] == "false" and env["LANGCHAIN_TRACING_V2"] == "false"
        assert env["BN_PROVIDER_REAL_ENABLED"] == "0"
        files = svc["env_file"]
        assert "BN_BACKEND_CONFIG_FILE" in files[0] and "BN_APP_SECRETS_FILE" in files[1]


# ---- images and CI pinning ------------------------------------------------------------------------------------
def test_base_images_and_ci_actions_pinned():
    for df in ("apps/backend/Dockerfile", "apps/frontend/Dockerfile"):
        for ln in (REPO / df).read_text(encoding="utf-8").splitlines():
            if ln.startswith("ARG ") and ln.split("=")[0].endswith("_IMAGE"):
                assert re.search(r"@sha256:[0-9a-f]{64}$", ln), ln
    for ln in (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8").splitlines():
        m = re.search(r"uses:\s*(\S+)", ln)
        if m and not m.group(1).startswith("./"):
            assert re.search(r"@[0-9a-f]{40}$", m.group(1)), ln


def test_backend_runtime_stage_drops_pip_and_build_tooling():
    text = (REPO / "apps" / "backend" / "Dockerfile").read_text(encoding="utf-8")
    build, runtime = text.split("AS runtime", 1)
    # pip must be removed from the interpreter tree the runtime ships: in the runtime stage itself, or (Mission 39
    # lane I, distroless runtime) in the build stage whose /usr/local the runtime copies, BEFORE that copy is taken.
    where = runtime
    if "COPY --from=build /usr/local /usr/local" in runtime:
        where = build.split("AS build", 1)[1]
        assert "/usr/local/bin/uv" in where  # uv removed from the copied tree as well
    assert "/usr/local/lib/python3.12/site-packages/pip" in where and "/usr/local/bin/pip" in where
    assert "COPY --from=uv" not in runtime and "apt-get install" not in runtime
