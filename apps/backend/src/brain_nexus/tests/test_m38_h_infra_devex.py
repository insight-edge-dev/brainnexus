"""Mission 38 lane H (sandbox, pre-T00): infrastructure and developer experience.

* structured JSON logs: correlation_id + tenant/brand context, nothing token- or key-looking ever logged;
* dev.sh self-test (dev IdP env parser, worker environments, dispatch mode) runs offline;
* K-S4: compose refuses BN_DEPLOY_ENV other than staging|production (static structure; deploy_check renders it);
* K-S6: recovery evidence bound to the release ledger (tools/ci/recovery_evidence.py --self-test);
* watchdog independence: no database, no backend, own health endpoint, alerts while the backend is down.
Fixture secrets are FICTIONAL and assembled at runtime (the repository secret scan stays un-allow-listed).
"""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from brain_nexus.config import logs

REPO = Path(__file__).resolve().parents[5]
TOOLS = REPO / "tools" / "ci"


def _rev():
    spec = importlib.util.spec_from_file_location("recovery_evidence_h", TOOLS / "recovery_evidence.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Fictional secret-looking values, built at runtime.
SK = "sk-" + "proj" + "A1b2C3d4E5f6G7h8I9j0K1l2"
JWT = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiJ4In0aaaa" + "." + "c2lnbmF0dXJlYWJjZGVm"
HEX_KEY = "ab" * 32  # looks like a sha256 digest: only exact-value redaction can catch it
DEV_TOKEN = "Zq" + "9xLmN2pQrS7tUvW1yZ3bC5dE8fGhJkL0"
APP_PW = "pw-" + "Fixture" + "Only-77"


def _logger_with(stream: io.StringIO, environ: dict[str, str]) -> tuple[logging.Logger, logging.Handler]:
    h = logging.StreamHandler(stream)
    h.setFormatter(logs.JsonFormatter(env="development", secrets=logs.secret_values(environ)))
    lg = logging.getLogger("bn.test.m38h")
    lg.handlers, lg.propagate = [h], False
    lg.setLevel(logging.DEBUG)
    return lg, h


def _lines(stream: io.StringIO) -> list[dict]:
    return [json.loads(x) for x in stream.getvalue().splitlines() if x.strip()]


ENV = {"BN_PROTO_AUDIT_HMAC_KEY": HEX_KEY, "BN_PROTO_APP_PASSWORD": APP_PW,
       "BN_PROTO_DEV_TOKENS": json.dumps({DEV_TOKEN: {"actor_id": "a"}}), "BN_ENV": "dev"}


def test_json_lines_carry_correlation_and_tenant_context():
    s = io.StringIO()
    lg, _ = _logger_with(s, ENV)
    tok = logs.begin_request("corr-m38h-1")
    try:
        logs.bind(tenant_id="tenant-synthetic-1", brand_id="brand-synthetic-a", actor_id="ignored")
        lg.info("hello %s", "world", extra={"event": "unit", "status": 200, "payload": {"x": 1}})
    finally:
        logs.end_request(tok)
    lg.info("outside")
    first, second = _lines(s)
    assert first["msg"] == "hello world" and first["level"] == "INFO" and first["logger"] == "bn.test.m38h"
    assert first["correlation_id"] == "corr-m38h-1" and first["tenant_id"] == "tenant-synthetic-1"
    assert first["brand_id"] == "brand-synthetic-a" and "actor_id" not in first
    assert first["event"] == "unit" and first["status"] == 200 and "payload" not in first  # allowlisted extras only
    assert first["ts"].endswith("Z") and first["env"] == "development"
    assert "correlation_id" not in second and "tenant_id" not in second  # context does not leak across requests


@pytest.mark.parametrize("message", [
    f"provider said {SK}", f"Authorization: Bearer {DEV_TOKEN}", f"jwt {JWT}", "password=hunter2-fixture",
    f"audit key {HEX_KEY}", f"dev token {DEV_TOKEN}", f"db pw {APP_PW}", "postgresql://bn:" + "s3cr3t" + "@db:5432/x",
    "-----BEGIN " + "PRIVATE KEY-----",
])
def test_no_token_or_key_looking_value_is_ever_logged(message):
    s = io.StringIO()
    lg, _ = _logger_with(s, ENV)
    lg.warning(message)
    lg.warning("%s", message)  # through args as well
    try:
        raise RuntimeError(message)
    except RuntimeError:
        lg.exception("failed")
    lg.info("x", extra={"path": "/a?" + message, "event": message})
    out = s.getvalue()
    for secret in (SK, JWT, HEX_KEY, DEV_TOKEN, APP_PW, "hunter2-fixture", "s3cr3t", "PRIVATE KEY-----"):
        assert secret not in out, secret[:6]
    assert "[REDACTED]" in out


def test_secret_named_fields_are_dropped_and_digests_survive():
    s = io.StringIO()
    lg, _ = _logger_with(s, {})
    digest = "cd" * 32
    lg.info("artifact %s", digest, extra={"workflow_id": "wf-1"})
    lg.info("x", extra={"event": "e"})
    rec = logging.LogRecord("n", logging.INFO, __file__, 1, "m", None, None)
    f = logs.JsonFormatter(secrets=frozenset())
    assert f._value("authorization", "anything") == "[REDACTED]" and f._value("session_cookie", "v") == "[REDACTED]"
    assert f._value("count", 3) == 3
    assert json.loads(f.format(rec))["msg"] == "m"
    assert digest in s.getvalue()  # ordinary sha256 digests are not secrets unless they are this process's own key


def test_configure_logging_is_idempotent_and_keeps_other_handlers():
    root = logging.getLogger()
    foreign = logging.NullHandler()
    root.addHandler(foreign)
    before_level = root.level
    try:
        s = io.StringIO()
        h1 = logs.configure_logging({"BN_ENV": "dev"}, stream=s)
        h2 = logs.configure_logging({"BN_ENV": "dev"}, stream=s)
        assert h1 is not None and h2 is not None and h1 not in root.handlers and h2 in root.handlers
        assert foreign in root.handlers
        assert sum(1 for h in root.handlers if getattr(h, "_bn_structured", False)) == 1
        assert logging.getLogger("uvicorn.access").disabled  # replaced by the query-string-free access line
        logs.log_request("GET", "/sandbox/v1/context?code=abc", 200, 1.25)
        line = [json.loads(x) for x in s.getvalue().splitlines()][-1]
        assert line["path"] == "/sandbox/v1/context" and line["event"] == "http_request" and line["status"] == 200
        assert logs.configure_logging({"BN_ENV": "test"}) is None  # test runs install nothing unless asked
        assert logs.configure_logging({"BN_ENV": "dev", "BN_LOG_FORMAT": "text"}) is None
        with pytest.raises(Exception, match="BN_LOG_FORMAT"):
            logs.configure_logging({"BN_ENV": "dev", "BN_LOG_FORMAT": "xml"})
        with pytest.raises(Exception, match="BN_LOG_LEVEL"):
            logs.configure_logging({"BN_ENV": "dev", "BN_LOG_LEVEL": "LOUD"})
    finally:
        for h in list(root.handlers):
            if getattr(h, "_bn_structured", False):
                root.removeHandler(h)
        root.removeHandler(foreign)
        root.setLevel(before_level)
        logging.getLogger("uvicorn.access").disabled = False


def test_api_access_log_has_correlation_and_tenant(db, settings):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.tests.conftest import B1, T1, TOKEN_TABLE, TOKENS

    s = io.StringIO()
    handler = logging.StreamHandler(s)
    handler.setFormatter(logs.JsonFormatter(env="test", secrets=frozenset(TOKENS.values())))
    access = logging.getLogger("brain_nexus.access")
    access.addHandler(handler)
    access.setLevel(logging.DEBUG)
    try:
        client = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE)))
        r = client.get("/sandbox/v1/context?x=1", headers={"Authorization": f"Bearer {TOKENS['publisher']}",
                                                           "X-Correlation-ID": "corr-m38h-api"})
        assert r.status_code == 200
        denied = client.get("/sandbox/v1/context", headers={"Authorization": "Bearer " + DEV_TOKEN})
        assert denied.status_code == 401
    finally:
        access.removeHandler(handler)
    lines = [json.loads(x) for x in s.getvalue().splitlines()]
    ok = next(x for x in lines if x.get("correlation_id") == "corr-m38h-api")
    assert ok["path"] == "/sandbox/v1/context" and ok["status"] == 200 and ok["method"] == "GET"
    assert ok["tenant_id"] == T1 and ok["brand_id"] == B1
    assert any(x["status"] == 401 and "tenant_id" not in x for x in lines)
    out = s.getvalue()
    assert DEV_TOKEN not in out and all(t not in out for t in TOKENS.values())


# ---- dev.sh, deployment templates, recovery evidence ---------------------------------------------------------
def _bash() -> str | None:
    for c in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe"):
        if c and Path(c).exists() and "System32" not in c:
            return c
    return None


@pytest.mark.skipif(_bash() is None, reason="bash not available")
def test_dev_sh_selftest_passes():
    r = subprocess.run([_bash(), str(REPO / "dev.sh"), "selftest"], capture_output=True, text=True, timeout=120,
                       cwd=REPO, env={k: v for k, v in __import__("os").environ.items()
                                      if k not in {"BN_ENV", "BN_TEMPORAL_DISPATCH"}})
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "FAIL" not in r.stdout and "selftest: all checks passed" in (r.stdout + r.stderr)
    assert r.stdout.count("  ok   ") >= 20


def test_compose_includes_only_staging_and_production_guards():
    compose = (REPO / "infra" / "deploy" / "compose.yml").read_text(encoding="utf-8")
    assert "include:\n  - path: env-guard/${BN_DEPLOY_ENV}.yml" in compose
    guards = sorted(p.name for p in (REPO / "infra" / "deploy" / "env-guard").iterdir())
    assert guards == ["production.yml", "staging.yml"]  # never a dev/development/test guard (K-S4)
    for g in guards:
        assert "services: {}" in (REPO / "infra" / "deploy" / "env-guard" / g).read_text(encoding="utf-8")
    check = (TOOLS / "deploy_check.sh").read_text(encoding="utf-8")
    assert "for bad in dev development test" in check


def test_recovery_evidence_ledger_binding_self_test():
    rev = _rev()
    assert rev.self_test() == []
    assert rev.main(["--self-test"]) == 0


def test_recovery_evidence_ledger_refusals():
    rev = _rev()
    bd, fd = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    led = rev.parse_ledger(f"r\tbrain-nexus-backend@{bd}\tbrain-nexus-frontend@{fd}\t0029\tAPPROVED-1\n"
                           f"r\tbrain-nexus-backend@{bd}\tbrain-nexus-frontend@{fd}\t0029\tAPPROVED-2\n"
                           f"z\tbrain-nexus-backend@sha256:{'0' * 64}\tbrain-nexus-frontend@{fd}\t0029\tAPPROVED-3\n")
    with pytest.raises(rev.Refused, match="more than once"):
        rev._check_ledger({"rollback_to": {"release_id": "r", "backend_digest": bd, "frontend_digest": fd}}, led)
    with pytest.raises(rev.Refused, match="placeholder digest"):
        rev._check_ledger({"rollback_to": {"release_id": "z", "backend_digest": "sha256:" + "0" * 64,
                                           "frontend_digest": fd}}, led)
    with pytest.raises(rev.Refused, match="5 TAB"):
        rev.parse_ledger("r brain-nexus-backend@x\n")
    # The committed example ledger is placeholders only: never a valid rollback target.
    example = rev.parse_ledger((REPO / "infra" / "deploy" / "release" / "releases.tsv.example")
                               .read_text(encoding="utf-8"))
    with pytest.raises(rev.Refused):
        rev._check_ledger({"rollback_to": {"release_id": "example-0001", "backend_digest": "sha256:" + "0" * 64,
                                           "frontend_digest": "sha256:" + "0" * 64}}, example)


def test_gitattributes_keeps_deploy_files_lf():
    ga = (REPO / ".gitattributes").read_text(encoding="utf-8")
    for rule in ("infra/** text eol=lf", "tools/ci/** text eol=lf", "**/Dockerfile text eol=lf",
                 "*.env.example text eol=lf"):
        assert rule in ga


# ---- watchdog independence (T22) ------------------------------------------------------------------------------
def _free_port() -> int:
    import socket

    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def test_watchdog_alerts_with_backend_down_in_a_clean_environment(tmp_path):
    """The watchdog runs as its own process with an environment holding NO database, Temporal, provider or audit
    setting, probes a backend port where nothing listens, serves its own health/status page and raises an alert
    (incident + mock notification receipt) in its own SQLite state."""
    import os
    import sqlite3
    import time
    import urllib.request

    dead, port = _free_port(), _free_port()
    cfg = {"tick_s": 1, "sinks": [{"kind": "mock", "name": "m38h"}], "services": [
        {"service_id": "backend-api", "target": f"http://127.0.0.1:{dead}/healthz", "cadence_s": 1, "grace_s": 1,
         "start_delay_s": 0, "owner_role": "L01 on-call", "severity": "SEV1", "scope": "global",
         "escalation": ["L01 lead"], "ack_timeout_s": 60}]}
    cfg_path, state = tmp_path / "wd.json", tmp_path / "wd.sqlite"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    keep = {"PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update({"PYTHONPATH": str(REPO / "apps" / "backend" / "src"), "BN_ENV": "dev", "BN_CONFIG_FILES": "0"})
    assert not [k for k in env if k.startswith(("BN_PG", "BN_DB", "POSTGRES", "BN_TEMPORAL", "BN_PROTO"))]
    proc = subprocess.Popen([sys.executable, "-m", "brain_nexus.analytics.watchdog", "run", "--config", str(cfg_path),
                             "--state", str(state), "--port", str(port)], cwd=tmp_path, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        body: dict = {}
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                    assert r.status == 200  # its own health/status endpoint (compose healthcheck probes this)
                    body = json.loads(r.read())
                if body.get("open_incidents"):
                    break
            except OSError:
                pass
            time.sleep(0.5)
        assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
        assert [i["service_id"] for i in body["open_incidents"]] == ["backend-api"]
        assert body["monitoring_only"] is True and body["auto_restart"] is False
    finally:
        proc.terminate()
        proc.wait(timeout=15)
    with sqlite3.connect(state) as conn:  # the alert went out through the (mock) sink, recorded in its OWN state
        rows = conn.execute("SELECT sink, event FROM notifications").fetchall()
    assert rows and all(sink == "mock:m38h" for sink, _ in rows)


def test_deployed_watchdog_shares_no_database_and_has_its_own_healthcheck():
    """Static: in infra/deploy/compose.yml the watchdog is on the edge network only (no route to postgres/temporal
    on the internal data network), has no env_file (no DB or app secrets), probes its own :8090 and keeps its state
    in its own volume."""
    text = (REPO / "infra" / "deploy" / "compose.yml").read_text(encoding="utf-8")
    block = text[text.index("\n  watchdog:\n"):text.index("\n  postgres:\n")]
    assert "networks: [edge]" in block and "data" not in block.split("networks:")[1].split("\n")[0]
    assert "env_file" not in block
    for name in ("BN_PG_", "BN_DB_", "POSTGRES_", "BN_PROTO_APP_PASSWORD", "BN_TEMPORAL"):
        assert name not in block
    hc = block[block.index("healthcheck:"):block.index("deploy:")]
    assert "127.0.0.1:8090/" in hc and "8000" not in hc
    assert "watchdog-state:/var/lib/brainnexus/watchdog" in block


@pytest.mark.parametrize("name", ["BN_YOUTUBE_TOKEN_KEY", "BN_WA_SESSION_KEY", "BN_MEDIA_ACCESS_SIGNING_KEY",
                                  "BN_MEDIA_S3_SECRET_ACCESS_KEY", "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY",
                                  "BN_WA_GATEWAY_SECRET"])
def test_every_configured_key_is_redacted_by_its_exact_value(name):
    out = logs.JsonFormatter(secrets=logs.secret_values({name: HEX_KEY})).scrub(f"config value {HEX_KEY} rejected")
    assert HEX_KEY not in out and "config value" in out


def test_a_password_inside_a_url_is_redacted_alone_and_identifiers_stay_readable():
    pw = "Fixture" + "%2F" + "Url99"
    f = logs.JsonFormatter(secrets=logs.secret_values({
        "CLOUDINARY_URL": f"cloudinary://1234567890:{pw}@cloud", "BN_YOUTUBE_TOKEN_KEY_ID": "key-2026-12",
        "BN_X_PUBLIC_KEY": "public-value-1", "SOME_URL": "http://127.0.0.1:3100/a:b@c"}))
    out = f.scrub(f"login with {pw} or {pw.replace('%2F', '/')} using key-2026-12 public-value-1 a:b@c 127.0.0.1:3100")
    assert "Url99" not in out
    assert "key-2026-12" in out and "public-value-1" in out and "127.0.0.1:3100" in out
