"""Mission 44, deployment gaps (docs/operations/M44_DEPLOYMENT_GAPS.md A1, A2, A6, B1; the
development sign-in never works on a server): PREPARED, nothing deployed."""

from __future__ import annotations

import importlib.util
import json
import re
from dataclasses import replace
from fnmatch import fnmatch
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from sqlalchemy import text

from brain_nexus.config import hardening
from brain_nexus.config.environment import ConfigError, ConfigSources, Layer
from brain_nexus.core import identity_admin, oidc
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.identity_store import DbMembershipStore
from brain_nexus.publishing.youtube.config import load_youtube_config
from brain_nexus.publishing.youtube.connections import YouTubeConnectionStore, YouTubeError
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.workflows import worker_main

BACKEND = Path(__file__).resolve().parents[3]
ISSUER = "https://idp.example.invalid/realms/bn"
OIDC = {"BN_OIDC_ISSUER": ISSUER, "BN_OIDC_CLIENT_ID": "bn", "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_DISCOVERY": "true",
        "BN_OIDC_ROLE_MAP": '{"bn-platform-admins": ["platform_admin"]}',
        "BN_OIDC_REDIRECT_ALLOWLIST": '["https://console.example.invalid/auth/callback"]'}


def _src(env: dict[str, str]) -> ConfigSources:
    return ConfigSources(env="staging", layers=(Layer("t", env),))


# ---- A2: the core worker never asks the identity provider ----------------------------------------------------------
class _NoNetwork:
    def handle_request(self, request):
        raise AssertionError(f"outbound request to {request.url}")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return None

    def close(self):
        return None


def test_worker_app_builds_without_discovery_and_keeps_every_rule():
    with pytest.raises(AssertionError, match="outbound"):  # the API does fetch it
        oidc.build_authenticator(_src(OIDC), memberships=oidc.InMemoryMembershipStore(), transport=_NoNetwork())
    auth = oidc.build_authenticator(_src(OIDC), memberships=oidc.InMemoryMembershipStore(), transport=_NoNetwork(),
                                    signs_in=False)
    assert auth.config.token_endpoint == f"{ISSUER}/.brain-nexus-no-sign-in"
    assert oidc.DEFAULT_PRIVILEGED_ROLES <= auth.config.mfa.privileged_roles
    explicit = {**OIDC, "BN_OIDC_TOKEN_ENDPOINT": f"{ISSUER}/token"}
    auth = oidc.build_authenticator(_src(explicit), memberships=oidc.InMemoryMembershipStore(), signs_in=False)
    assert auth.config.token_endpoint == f"{ISSUER}/token"
    with pytest.raises(ConfigError):  # still no start without a provider, or with a reduced MFA list
        oidc.build_authenticator(_src({}), memberships=oidc.InMemoryMembershipStore(), signs_in=False)
    with pytest.raises(ConfigError):
        oidc.build_authenticator(_src({**OIDC, "BN_OIDC_MFA_PRIVILEGED_ROLES": "[]"}),
                                 memberships=oidc.InMemoryMembershipStore(), signs_in=False)


# ---- A6 --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value,refused", [("", True), ("x" * 31, True), ("x" * 32, False)])
def test_config_check_requires_the_media_signing_key_on_a_server(value, refused):
    rep = hardening.check({"BN_ENV": "staging", "BN_MEDIA_ACCESS_SIGNING_KEY": value})
    assert any("BN_MEDIA_ACCESS_SIGNING_KEY" in r for r in rep["refusals"]) is refused
    assert not any("SIGNING_KEY" in r for r in hardening.check({"BN_ENV": "development"})["refusals"])


# ---- B1: the server image has no apps/ level (config/environment.py REPO_ROOT handles both layouts) -------------------
def test_no_module_counts_more_folders_than_the_image_has():
    bad = [p.name for p in (BACKEND / "src").rglob("*.py")
           if "tests" not in p.parts and re.search(r"parents\[([6-9]|\d\d)\]", p.read_text(encoding="utf-8"))]
    assert bad == []


# ---- A1: the first administrator --------------------------------------------------------------------------------------
def _script():
    spec = importlib.util.spec_from_file_location("bn_deploy_identity", BACKEND / "scripts" / "deploy_identity.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ARGS = ["bootstrap-admin", "--issuer", ISSUER, "--subject", "sub-first", "--actor", "first-admin"]


def test_script_refuses_outside_a_server(capsys):
    assert _script().main([*ARGS, "--confirm-first-admin"]) == 2
    assert "staging/production only" in capsys.readouterr().err


def test_first_administrator_is_created_once_and_audited(db, settings, monkeypatch):
    # a separate operator tenant: other tests of the session may hold platform administrators
    monkeypatch.setenv("BN_PLATFORM_OPERATOR_TENANT", "platform-operator-m44")
    op = operator_tenant()
    out = identity_admin.bootstrap_platform_admin(db, settings, issuer=ISSUER, subject="sub-first", actor_id="first-admin")
    m = DbMembershipStore(db).memberships_for(ISSUER, "sub-first", tenant_id=op)
    assert len(m) == 1 and m[0].roles == {"platform_admin"} and m[0].human and m[0].brand_id is None
    with db.scoped(op) as conn:
        events = [json.dumps(r[0]) for r in conn.execute(text("SELECT event FROM audit_log WHERE tenant_id = :t"), {"t": op})]
    assert len(events) == 1 and "identity.platform_admin_bootstrapped" in events[0] and "sub-first" not in events[0]
    DbMembershipStore(db).revoke(out["membership_id"], tenant_id=op, by="test")
    for subject, actor in (("sub-first", "first-admin"), ("sub-second", "second-admin")):  # also after a revocation
        with pytest.raises(identity_admin.AdminError) as e:
            identity_admin.bootstrap_platform_admin(db, settings, issuer=ISSUER, subject=subject, actor_id=actor)
        assert e.value.code == "PLATFORM_ADMIN_EXISTS"
    assert DbMembershipStore(db).memberships_for(ISSUER, "sub-second", tenant_id=op) == []


def test_no_audit_key_means_no_administrator(db, settings, monkeypatch):
    from dataclasses import replace

    from brain_nexus.core.audit import AuditUnavailable

    monkeypatch.setenv("BN_PLATFORM_OPERATOR_TENANT", "platform-operator-m44b")
    with pytest.raises(AuditUnavailable):
        identity_admin.bootstrap_platform_admin(db, replace(settings, audit_hmac_key=None), issuer=ISSUER,
                                                subject="sub-x", actor_id="x-admin")
    assert DbMembershipStore(db).memberships_for(ISSUER, "sub-x", tenant_id="platform-operator-m44b") == []


# ---- the development one-click sign-in (/sign-in?as=..., scripts/dev_oidc_provider.py) never works on a server --------
def _dev_idp():
    spec = importlib.util.spec_from_file_location("bn_dev_idp_m44", BACKEND / "scripts" / "dev_oidc_provider.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("env", ["staging", "production"])
def test_a_server_refuses_the_development_identity_provider(env):
    dev = _dev_idp()
    settings_ = dev.backend_env("http://127.0.0.1:8189")
    disc = {k: f"http://127.0.0.1:8189/{k}" for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")}
    assert oidc.load_oidc_config(ConfigSources(env="development", layers=(Layer("t", settings_),)), discovered=disc)
    server = ConfigSources(env=env, layers=(Layer("t", settings_),))
    with pytest.raises(ConfigError, match="https"):
        oidc.load_oidc_config(server, discovered=disc)
    with pytest.raises(ConfigError, match="https"):  # nor as one address behind a real issuer
        oidc.load_oidc_config(ConfigSources(env=env, layers=(Layer("t", {
            **OIDC, "BN_OIDC_AUTHORIZATION_ENDPOINT": "http://127.0.0.1:8189/authorize"}),)),
            discovered={"token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"})
    with pytest.raises(dev.RefusedToStart):
        dev.check_allowed("127.0.0.1", {"BN_ENV": env})
    with pytest.raises(dev.RefusedToStart):
        dev.check_allowed("0.0.0.0", {"BN_ENV": "dev"})


def test_the_development_sign_in_is_not_in_the_server_image():
    lines = [x.strip() for x in (BACKEND.parents[1] / ".dockerignore").read_text(encoding="utf-8").splitlines()]
    for name in ("dev_oidc_provider.py", "dev_identity_seed.py", "demo_clients.py", "demo_init.py"):
        assert (BACKEND / "scripts" / name).is_file()
        hits = [x for x in lines if x and not x.startswith("#") and fnmatch(f"apps/backend/scripts/{name}", x.lstrip("!").replace("**", "*"))]
        assert hits[-1].startswith("apps/backend/scripts/"), name  # the last matching line decides, and it leaves the file out
    users = [p.name for p in (BACKEND / "scripts").glob("*.py") if "dev_oidc_provider" in p.read_text(encoding="utf-8")]
    assert set(users) <= {"dev_oidc_provider.py", "dev_identity_seed.py", "demo_clients.py"}
    # the browser passes `as` on to a loopback address only
    view = (BACKEND.parent / "frontend/src/components/views/SignInView.tsx").read_text(encoding="utf-8")
    assert 'if (a.as && LOOPBACK.has(to.hostname)) to.searchParams.set("login_hint", a.as);' in view
    assert view.count('"login_hint"') == 1
    # and elsewhere nothing starts before the person presses the button
    assert "if (!LOOPBACK.has(to.hostname) && !pressed) return setReady(to.href);" in view


# ---- B2: the media image renders with an FFmpeg build that has no GPL parts --------------------------------------------
@pytest.mark.parametrize("kind", ["push_in", "pull_out", "drift_right", "drift_left", "rise"])
def test_a_picture_moves_without_the_gpl_only_filter(kind, tmp_path, monkeypatch):
    from PIL import Image, ImageChops, ImageStat

    from brain_nexus.media.creative.motion import PictureMotion
    from brain_nexus.media.render import engine
    from brain_nexus.tests import m44_media

    if engine.ffmpeg_path() is None:
        pytest.skip("FFmpeg is needed")
    (tmp_path / "p.png").write_bytes(m44_media.photo(1, (240, 400)))
    m = PictureMotion(tmp_path / "p.png", 0, 0, 240, 400, None, kind)
    caps = engine.capabilities()
    seen = {}
    for perspective in (True, False):
        monkeypatch.setattr(engine, "capabilities", lambda p=perspective: caps.model_copy(
            update={"filters": {**caps.filters, "perspective": p}}))
        f = m.filter(50, 25)
        assert ("perspective" in f) is perspective and ("zoompan" in f) is not perspective
        engine.run_ffmpeg(["-y", "-loop", "1", "-framerate", "25", "-t", "2", "-i", "p.png", "-vf", f"{f},scale=240:400,format=rgb24",
                           "-frames:v", "50", f"{perspective}_%02d.png"], cwd=tmp_path)
        seen[perspective] = [Image.open(tmp_path / f"{perspective}_{i:02d}.png").convert("RGB") for i in (1, 25, 50)]
    for a, b in zip(seen[True], seen[False], strict=True):  # the same picture at the same moment
        assert max(ImageStat.Stat(ImageChops.difference(a, b)).mean) < 2
    assert max(ImageStat.Stat(ImageChops.difference(seen[False][0], seen[False][2])).mean) > 4  # and it does move


def test_the_media_image_is_built_from_checked_sources_for_the_media_worker_only():
    text_ = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
    assert text_.rindex("\nFROM ") == text_.index("\nFROM ${RUNTIME_IMAGE} AS runtime")  # the API image stays the default
    for add in re.findall(r"^ADD (.*)$", text_, re.M):
        assert add.startswith("--checksum=sha256:")
    assert "--enable-gpl" not in re.search(r"\./configure.*?make -j", text_, re.S).group(0)
    lock = json.loads((BACKEND.parent / "frontend/package-lock.json").read_text(encoding="utf-8"))["packages"]
    assert all(lock[f"node_modules/{p}"]["integrity"].startswith("sha512-") for p in ("playwright", "playwright-core", "next"))
    workers = (BACKEND.parents[1] / "infra/deploy/topology/compose.workers.yml").read_text(encoding="utf-8")
    assert "${BN_MEDIA_WORKER_IMAGE:?" in workers  # never silently the image that cannot render


# ---- provider keys in app.env, and no simulated channel in production ------------------------------------------------
@pytest.mark.parametrize("overlay,service,role,extra", [
    ("compose.workers.yml", "worker-core", "core", {}),
    ("compose.publisher.yml", "worker-publisher", "publisher",
     {"BN_PUBLISHER_WORKER_ENABLED": "1", "BN_YOUTUBE_TOKEN_KEY": "x" * 64})])
def test_provider_keys_in_the_app_secrets_file_never_stop_a_worker(overlay, service, role, extra):
    """The API and the workers load the same file: every name of its template is withheld or allowed, none refused."""
    deploy = BACKEND.parents[1] / "infra" / "deploy"
    template = (deploy / "secrets" / "app.env.example").read_text(encoding="utf-8")
    names = re.findall(r"^#? ?([A-Z][A-Z0-9_]+)=$", template, re.M)
    keys = {"OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY", "HEYGEN_WEBHOOK_SECRET", "YOUTUBE_API_KEY"}
    assert keys | {"GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"} <= set(names) and "BN_YOUTUBE_TOKEN_KEY" not in names
    held = {n: "x" * 40 for n in names if not n.startswith("BN_MEDIA_S3_")}  # S3 is the other choice of media store
    own = yaml.safe_load((deploy / "topology" / overlay).read_text(encoding="utf-8"))["services"][service]["environment"]
    fixed = {k: str(v) for k, v in own.items() if "${" not in str(v)}
    env = {**held, **fixed, "BN_ENV": "staging", "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "bn", **extra}
    assert worker_main.guard(role, env) == []
    assert not [k for k in keys if env[k]]


def test_production_never_simulates_a_connected_channel(db, settings):
    who = SimpleNamespace(scope=SimpleNamespace(tenant_id="t"))
    cfg = load_youtube_config({}.get)
    yt = YouTubeConnectionStore(db, replace(settings, env="production"), cfg, MockGoogleTransport())
    for step in (lambda: yt.start(who, "a", redirect_uri=None), lambda: yt.mock_consent(who, "s" * 40)):
        with pytest.raises(YouTubeError) as e:
            step()
        assert e.value.code == "REAL_CONNECTION_OFF"
    rehearsal = YouTubeConnectionStore(db, replace(settings, env="staging"), cfg, MockGoogleTransport())
    with pytest.raises(YouTubeError) as e:  # a rehearsal on staging still reaches the ordinary checks
        rehearsal.mock_consent(who, "s" * 40)
    assert e.value.code == "OAUTH_STATE_INVALID"
