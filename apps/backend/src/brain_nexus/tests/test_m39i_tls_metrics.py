"""Mission 39 lane I: Temporal client mTLS (API + workers), Prometheus metrics, worker JSON logs, watchdog launcher.

Sandbox, pre-T00. The mTLS tests use a throwaway CA generated in the test (``cryptography``) and a local TLS
listener that REQUIRES a client certificate: they prove that the Temporal SDK presents the configured identity and
verifies the server against the configured CA. No TLS-enabled Temporal server is used (the pinned dev server image
has no TLS mode); the manual procedure against a real mTLS frontend is in docs/operations/MONITORING.md §mTLS.
DB/Temporal-backed tests run via ``./dev.sh test backend`` (throwaway Postgres + Temporal)."""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

from brain_nexus.config import temporal_tls as tt
from brain_nexus.config.environment import ConfigError
from brain_nexus.infra import metrics as M

REPO = Path(__file__).resolve().parents[5]
SRC = Path(__file__).resolve().parents[2]


# ---- throwaway PKI ---------------------------------------------------------------------------------------------
def _pki(tmp: Path) -> dict[str, Path]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = dt.datetime.now(dt.timezone.utc)

    def key():
        return ec.generate_private_key(ec.SECP256R1())

    def name(cn):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    def pem_key(k):
        return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())

    def cert(subject, k, issuer, ik, *, ca=False, eku=None, san=None):
        b = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer)).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
             .not_valid_after(now + dt.timedelta(hours=1))
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
        if ca:
            b = b.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                              content_commitment=False, key_encipherment=False, data_encipherment=False,
                                              key_agreement=False, encipher_only=False, decipher_only=False),
                                critical=True)
        if eku:
            b = b.add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
        if san:
            b = b.add_extension(x509.SubjectAlternativeName(san), critical=False)
        return b.sign(ik, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)

    out = {}
    for label in ("ca", "rogue_ca"):
        k = key()
        out[label + "_key_obj"] = k
        (tmp / f"{label}.crt").write_bytes(cert(f"bn-test-{label}", k, f"bn-test-{label}", k, ca=True))
        out[label] = tmp / f"{label}.crt"
    ca_k = out.pop("ca_key_obj")
    rogue_k = out.pop("rogue_ca_key_obj")
    sk, ck, rk = key(), key(), key()
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    (tmp / "server.crt").write_bytes(cert("localhost", sk, "bn-test-ca", ca_k, eku=ExtendedKeyUsageOID.SERVER_AUTH,
                                          san=san))
    (tmp / "server.key").write_bytes(pem_key(sk))
    (tmp / "client.crt").write_bytes(cert("bn-worker-core", ck, "bn-test-ca", ca_k,
                                          eku=ExtendedKeyUsageOID.CLIENT_AUTH))
    (tmp / "client.key").write_bytes(pem_key(ck))
    (tmp / "rogue_client.crt").write_bytes(cert("bn-rogue", rk, "bn-test-rogue_ca", rogue_k,
                                                eku=ExtendedKeyUsageOID.CLIENT_AUTH))
    (tmp / "rogue_client.key").write_bytes(pem_key(rk))
    for f in ("server.key", "client.key", "rogue_client.key"):
        os.chmod(tmp / f, 0o600)
    out.update({"server_crt": tmp / "server.crt", "server_key": tmp / "server.key", "client_crt": tmp / "client.crt",
                "client_key": tmp / "client.key", "rogue_client_crt": tmp / "rogue_client.crt",
                "rogue_client_key": tmp / "rogue_client.key"})
    return out


class _MTLSListener:
    """TLS listener on 127.0.0.1 that REQUIRES a client certificate signed by ``ca`` and records verified peers."""

    def __init__(self, pki: dict[str, Path]):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self.ctx.load_cert_chain(pki["server_crt"], pki["server_key"])
        self.ctx.load_verify_locations(pki["ca"])
        self.ctx.verify_mode = ssl.CERT_REQUIRED
        self.ctx.set_alpn_protocols(["h2"])
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.5)
        self.port = self.sock.getsockname()[1]
        self.peers: list[str] = []
        self.failures: list[str] = []
        self.stop = threading.Event()
        self.t = threading.Thread(target=self._loop, daemon=True)
        self.t.start()

    def _loop(self) -> None:
        while not self.stop.is_set():
            try:
                c, _ = self.sock.accept()
            except (TimeoutError, OSError):
                continue
            c.settimeout(5)
            try:
                with self.ctx.wrap_socket(c, server_side=True) as s:
                    cert = s.getpeercert()
                    cn = dict(x[0] for x in cert["subject"]).get("commonName", "") if cert else ""
                    self.peers.append(cn)
            except (ssl.SSLError, OSError) as e:
                self.failures.append(type(e).__name__)
                c.close()

    def close(self) -> None:
        self.stop.set()
        self.t.join(timeout=5)
        self.sock.close()


def _env(pki, *, cert="client_crt", key="client_key", ca="ca", **extra) -> dict[str, str]:
    return {"BN_TEMPORAL_TLS_CA_FILE": str(pki[ca]), "BN_TEMPORAL_TLS_CERT_FILE": str(pki[cert]),
            "BN_TEMPORAL_TLS_KEY_FILE": str(pki[key]), **extra}


def _try_connect(port: int, tls) -> None:
    from temporalio.client import Client

    async def go():
        try:
            await asyncio.wait_for(Client.connect(f"localhost:{port}", namespace="bn-tls-test", tls=tls), 15)
        except Exception:  # noqa: BLE001 - not a Temporal server: the RPC fails after the handshake
            pass

    asyncio.run(go())


# ---- settings ---------------------------------------------------------------------------------------------------
def test_tls_settings_none_partial_production_vault_and_server_name(tmp_path):
    assert tt.load_temporal_tls({"BN_ENV": "development"}) is None
    assert tt.load_temporal_tls({"BN_ENV": "staging"}) is None  # staging may run without (reported as a warning)
    with pytest.raises(ConfigError, match="production requires Temporal mTLS"):
        tt.load_temporal_tls({"BN_ENV": "production"})
    for k in tt.TLS_FILES:  # every partial combination, in every environment
        for env in ("development", "staging", "production", "test"):
            with pytest.raises(ConfigError, match="incompletely"):
                tt.load_temporal_tls({"BN_ENV": env, k: "/run/x/f.pem"})
    with pytest.raises(ConfigError, match="vault references"):
        tt.load_temporal_tls({"BN_ENV": "development", **{k: "vault://sandbox/a/b/c/d" for k in tt.TLS_FILES}})
    with pytest.raises(ConfigError, match="mTLS is not configured"):
        tt.load_temporal_tls({"BN_ENV": "development", tt.SERVER_NAME: "temporal.internal"})
    base = {k: "/nonexistent/f.pem" for k in tt.TLS_FILES}
    for bad in ("https://temporal", "temporal:7233", "*.internal", "a/b"):
        with pytest.raises(ConfigError, match="DNS name"):
            tt.load_temporal_tls({"BN_ENV": "development", **base, tt.SERVER_NAME: bad})
    t = tt.load_temporal_tls({"BN_ENV": "development", **base, tt.SERVER_NAME: "temporal.internal"})
    assert t is not None and "BEGIN" not in repr(t)  # development: paths only, files not checked


def test_tls_files_checked_when_deployed(tmp_path):
    pki = _pki(tmp_path)
    ok = tt.load_temporal_tls({"BN_ENV": "production", **_env(pki)})
    assert ok is not None and ok.describe()["files"] == {k: True for k in tt.TLS_FILES}
    with pytest.raises(ConfigError, match="does not name a readable file"):
        tt.load_temporal_tls({"BN_ENV": "staging", **_env(pki), "BN_TEMPORAL_TLS_CA_FILE": str(tmp_path / "no.crt")})
    swapped = {**_env(pki), "BN_TEMPORAL_TLS_KEY_FILE": str(pki["client_crt"])}  # a certificate is not a key
    with pytest.raises(ConfigError, match="expected PEM block"):
        tt.load_temporal_tls({"BN_ENV": "production", **swapped})
    (tmp_path / "empty.crt").write_bytes(b"")
    with pytest.raises(ConfigError, match="empty"):
        tt.load_temporal_tls({"BN_ENV": "production", **_env(pki), "BN_TEMPORAL_TLS_CA_FILE": str(tmp_path / "empty.crt")})
    if os.name == "posix":
        os.chmod(pki["client_key"], 0o644)
        with pytest.raises(ConfigError, match="group/world"):
            tt.load_temporal_tls({"BN_ENV": "production", **_env(pki)})
        os.chmod(pki["client_key"], 0o600)


def test_worker_guard_and_worker_tls_share_the_loader(tmp_path):
    from brain_nexus.workflows import worker_main as wm

    assert wm.TLS_FILES == tt.TLS_FILES
    pki = _pki(tmp_path)
    assert wm.tls_config({"BN_ENV": "development"}) is None
    cfg = wm.tls_config({"BN_ENV": "production", **_env(pki)})
    assert cfg.client_cert == pki["client_crt"].read_bytes() and cfg.server_root_ca_cert == pki["ca"].read_bytes()
    with pytest.raises(ConfigError):
        wm.tls_config({"BN_ENV": "development", "BN_TEMPORAL_TLS_CA_FILE": str(pki["ca"])})


# ---- real TLS handshakes against a client-cert-requiring listener ----------------------------------------------
def test_temporal_sdk_presents_the_configured_client_identity_and_verifies_the_server(tmp_path):
    pki = _pki(tmp_path)
    srv = _MTLSListener(pki)
    try:
        _try_connect(srv.port, tt.client_tls({"BN_ENV": "production", **_env(pki, BN_TEMPORAL_TLS_SERVER_NAME="localhost")}))
        deadline = time.time() + 5
        while not srv.peers and time.time() < deadline:
            time.sleep(0.1)
        assert "bn-worker-core" in srv.peers, (srv.peers, srv.failures)  # mutual TLS completed with our identity
    finally:
        srv.close()


def test_mtls_refused_without_client_cert_with_a_rogue_identity_or_a_wrong_ca(tmp_path):
    from temporalio.service import TLSConfig

    pki = _pki(tmp_path)
    srv = _MTLSListener(pki)
    try:
        # 1. server-auth TLS only (no client certificate): the listener refuses the handshake
        _try_connect(srv.port, TLSConfig(server_root_ca_cert=pki["ca"].read_bytes(), domain="localhost"))
        # 2. a client certificate from another CA: refused
        _try_connect(srv.port, tt.client_tls({"BN_ENV": "development",
                                              **_env(pki, cert="rogue_client_crt", key="rogue_client_key")}))
        # 3. the client trusts another CA: it refuses the server (no completed handshake either)
        _try_connect(srv.port, tt.client_tls({"BN_ENV": "development", **_env(pki, ca="rogue_ca")}))
        time.sleep(0.5)
        assert srv.peers == [], srv.peers
        assert srv.failures, "the listener never saw a handshake attempt"
    finally:
        srv.close()


def test_api_side_connect_uses_the_same_tls_settings(monkeypatch, tmp_path):
    from temporalio.client import Client

    from brain_nexus.workflows import worker

    seen: dict = {}

    async def fake_connect(target, **kw):
        seen.update(kw, target=target)
        return "client"

    monkeypatch.setattr(Client, "connect", staticmethod(fake_connect))
    for k in tt.TLS_FILES + (tt.SERVER_NAME,):
        monkeypatch.delenv(k, raising=False)
    assert asyncio.run(worker.connect()) == "client" and seen["tls"] is False  # test env, not configured
    pki = _pki(tmp_path)
    for k, v in _env(pki).items():
        monkeypatch.setenv(k, v)
    asyncio.run(worker.connect())
    assert seen["tls"].client_cert == pki["client_crt"].read_bytes()
    monkeypatch.delenv("BN_TEMPORAL_TLS_KEY_FILE")
    with pytest.raises(ConfigError, match="incompletely"):  # partial: fail closed, never plaintext
        asyncio.run(worker.connect())


# ---- metrics library -----------------------------------------------------------------------------------------
def test_metrics_registry_refuses_client_ids_caps_series_and_reports_unavailable():
    r = M.Registry()
    for bad in ("tenant_id", "brand_id", "correlation_id", "user", "job_id", "anything_else"):
        with pytest.raises(ValueError):
            r.counter(f"bn_x_{bad}_total", "x", (bad,))
    c = r.counter("bn_req_total", "requests", ("route",))
    for i in range(M.MAX_SERIES + 25):
        c.inc(route=f"/r/{i}")
    g = r.gauge("bn_g", "g", ("state",))
    g.set(3, state='a"b\nc')
    h = r.histogram("bn_lat_seconds", "lat", ("route",), buckets=(0.1, 1.0))
    h.observe(0.05, route="/x")
    h.observe(5, route="/x")

    def broken():
        raise M.Unavailable("temporal:RPCError")

    r.collector([M.Family("bn_backlog", "b", "gauge", ("queue",))], broken)
    r.collector([M.Family("bn_ok", "ok", "gauge", ("queue",)), M.Family("bn_missing", "m", "gauge", ())],
                lambda: [M.Sample("bn_ok", 2, (("queue", "proto-core"),)), M.Sample("bn_undeclared", 1)])
    text = r.render()
    v = M.parse(text)
    assert sum(1 for k in v if k.startswith("bn_req_total{")) == M.MAX_SERIES
    assert v['bn_metrics_series_dropped_total{metric="bn_req_total"}'] == 25
    assert v['bn_lat_seconds_bucket{route="/x",le="0.1"}'] == 1 and v['bn_lat_seconds_count{route="/x"}'] == 2
    assert v['bn_metric_unavailable{metric="bn_backlog",reason="temporal:RPCError"}'] == 1
    assert v['bn_metric_unavailable{metric="bn_missing",reason="not_reported"}'] == 1
    assert not any(k.startswith("bn_backlog{") for k in v)  # absent, never 0
    assert "bn_undeclared" not in text and 'state="a\\"bc"' in text
    clock = [0.0]
    calls = []

    def expensive():
        calls.append(1)
        return [M.Sample("bn_ok", 1)]

    cached = M.Cached(expensive, ttl_s=30, clock=lambda: clock[0])
    cached(), cached()
    clock[0] = 31
    cached()
    assert len(calls) == 2


# ---- backend /metrics --------------------------------------------------------------------------------------------
@pytest.fixture
def app_client(settings, db, monkeypatch):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.tests.conftest import TOKEN_TABLE

    monkeypatch.delenv("BN_METRICS_TOKEN", raising=False)
    monkeypatch.setenv("BN_METRICS_CACHE_S", "5")
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE)))


def test_backend_metrics_route_templates_media_jobs_queues_and_no_ids(app_client):
    from brain_nexus.tests.conftest import TOKENS

    h = {"Authorization": f"Bearer {TOKENS['publisher']}"}
    app_client.get("/sandbox/v1/context", headers=h)
    app_client.get("/sandbox/v1/brands/brand-a1/does-not-exist-xyz", headers=h)
    app_client.get("/livez")
    r = app_client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain; version=0.0.4"), r.text[:500]
    v = M.parse(r.text)
    assert any(k.startswith('bn_http_requests_total{method="GET",route="/livez",status_class="2xx"}') for k in v)
    assert any('route="unmatched"' in k or "{brand_id}" in k for k in v if k.startswith("bn_http_requests_total"))
    for state in ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"):
        assert f'bn_media_jobs{{state="{state}"}}' in v, r.text[-2000:]
    # queue depth: pollers always (Temporal reachable in the test harness); backlog only when the server reports it
    pollers = [k for k in v if k.startswith("bn_temporal_task_queue_pollers{")]
    if pollers:
        for k in [k for k in v if k.startswith("bn_temporal_task_queue_stats_reported{")]:
            backlog = k.replace("stats_reported", "backlog")
            assert (backlog in v) == (v[k] == 1), (k, backlog)
    else:
        assert any('metric="bn_temporal_task_queue_backlog"' in k for k in v)
    for ident in ("tenant-a", "tenant-b", "brand-a1", "actor-a1", "tenant_id", "brand_id=", "correlation_id"):
        assert ident not in r.text, ident
    assert "/metrics" not in app_client.get("/openapi.json").json()["paths"]  # contract unchanged


def test_backend_metrics_token_protection(settings, db, monkeypatch):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.tests.conftest import TOKEN_TABLE

    tok = "m" * 40
    monkeypatch.setenv("BN_METRICS_TOKEN", tok)
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE)))
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer " + "x" * 40}).status_code == 401
    assert c.get("/metrics", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    monkeypatch.setenv("BN_METRICS_ENABLED", "0")
    c2 = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE)))
    assert c2.get("/metrics").status_code == 404


def test_metrics_config_refuses_unprotected_deployed_exposure():
    from brain_nexus.config.observability import load_metrics_config

    assert load_metrics_config({"BN_ENV": "production"}.get).enabled is False  # default off when deployed
    for env in ("staging", "production"):
        with pytest.raises(ConfigError, match="BN_METRICS_TOKEN"):
            load_metrics_config({"BN_ENV": env, "BN_METRICS_ENABLED": "1"}.get)
    with pytest.raises(ConfigError, match="at least"):
        load_metrics_config({"BN_ENV": "production", "BN_METRICS_ENABLED": "1", "BN_METRICS_TOKEN": "short"}.get)
    ok = load_metrics_config({"BN_ENV": "production", "BN_METRICS_ENABLED": "1", "BN_METRICS_TOKEN": "t" * 32}.get)
    assert ok.enabled and ok.protected and "t" * 32 not in repr(ok)


# ---- workers: /metrics on the health port, slot interceptor, JSON logs ------------------------------------------
def test_worker_health_port_serves_metrics_and_counts_activity_slots():
    from temporalio.client import Client

    from brain_nexus.workflows import worker_main as wm
    from brain_nexus.workflows.media_worker import MediaProbeInput, MediaProbeResult, MediaProbeWorkflow

    env = {**os.environ, "BN_ENV": "test"}
    h = wm._Health("media", "proto-m39-media-" + uuid.uuid4().hex[:6], limits={"max_concurrent_activities": 2})
    srv = wm._serve_health(h, "127.0.0.1", 0)
    queue = h.queue

    async def go():
        from concurrent.futures import ThreadPoolExecutor

        client = await Client.connect(os.environ["BN_TEMPORAL_TARGET"], namespace=os.environ["BN_TEMPORAL_NAMESPACE"])
        with ThreadPoolExecutor(max_workers=4) as ex:
            env2 = {**env, "BN_TEMPORAL_MEDIA_QUEUE": queue, "BN_WORKER_MAX_ACTIVITIES": "2"}
            workers = wm._build_workers("media", client, ex, env2, health=h)
            async with wm._all(workers):
                h.set_state("polling")
                return await client.execute_workflow(MediaProbeWorkflow.run, MediaProbeInput("m39-metrics"),
                                                     id=f"m39-probe-{uuid.uuid4()}", task_queue=queue,
                                                     result_type=MediaProbeResult)

    try:
        res = asyncio.run(go())
        assert res.role == "media"
        with urllib.request.urlopen(f"http://127.0.0.1:{h.health_port}/metrics", timeout=5) as r:
            text = r.read().decode()
        v = M.parse(text)
        assert v[f'bn_worker_up{{role="media",queue="{queue}"}}'] == 1
        assert v['bn_worker_state{role="media",state="polling"}'] == 1
        assert v[f'bn_worker_activity_slots{{role="media",queue="{queue}"}}'] == 2
        assert v[f'bn_worker_activities_in_flight{{role="media",queue="{queue}"}}'] == 0
        assert v[f'bn_worker_activities_total{{role="media",queue="{queue}",result="completed"}}'] >= 1
        h.set_state("draining")
        with urllib.request.urlopen(f"http://127.0.0.1:{h.health_port}/metrics", timeout=5) as r:
            v = M.parse(r.read().decode())
        assert v[f'bn_worker_up{{role="media",queue="{queue}"}}'] == 0
    finally:
        srv.shutdown()


def test_worker_logs_are_structured_json_and_redacted(tmp_path):
    secret = "zq" + uuid.uuid4().hex + "Q9"
    keep = {"PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    # production without mTLS (and with a forbidden provider credential): the role guard refuses; the refusal is
    # logged as JSON through config/logs.py and the credential VALUE appears nowhere.
    env.update({"PYTHONPATH": str(SRC), "BN_ENV": "production", "BN_CONFIG_FILES": "0",
                "BN_TEMPORAL_TARGET": "temporal.internal:7233", "BN_TEMPORAL_NAMESPACE": "bn",
                "OPENAI_API_KEY": secret, "BN_PROVIDER_REAL_ENABLED": "0"})
    p = subprocess.run([sys.executable, "-m", "brain_nexus.workflows.worker_main", "run", "--role", "media",
                        "--health-port", "0"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 3, p.stderr[-2000:]
    lines = [ln for ln in p.stderr.splitlines() if ln.startswith('{"ts"')]
    assert lines, p.stderr[-2000:]
    rec = json.loads(lines[-1])
    assert rec["service"] == "worker-media" and rec["event"] == "worker_refused" and rec["env"] == "production"
    assert secret not in p.stderr and secret not in p.stdout


# ---- watchdog: single-process launcher + /metrics --------------------------------------------------------------
def _wd_cfg(tmp_path, port_dead):
    cfg = {"tick_s": 1, "sinks": [{"kind": "mock", "name": "m39"}], "services": [
        {"service_id": "backend-api", "target": f"http://127.0.0.1:{port_dead}/healthz", "cadence_s": 1,
         "grace_s": 1, "start_delay_s": 0, "owner_role": "L01 on-call", "severity": "SEV1", "scope": "global",
         "escalation": ["L01 lead"], "ack_timeout_s": 60}]}
    p = tmp_path / "wd.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return p


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_watchdog_serve_registers_then_runs_in_one_process_and_exports_metrics(tmp_path):
    keep = {"PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update({"PYTHONPATH": str(SRC), "BN_ENV": "dev", "BN_CONFIG_FILES": "0"})
    port = _free_port()
    cfg = _wd_cfg(tmp_path, _free_port())
    proc = subprocess.Popen([sys.executable, "-m", "brain_nexus.analytics.watchdog", "serve", "--config", str(cfg),
                             "--state", str(tmp_path / "wd.sqlite"), "--port", str(port)], cwd=tmp_path, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        first = proc.stdout.readline()
        assert json.loads(first) == {"event": "watchdog.registered", "registered": ["backend-api"],
                                     "services": ["backend-api"]}
        text, deadline = "", time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=2) as r:
                    text = r.read().decode()
                if "bn_watchdog_last_tick_timestamp_seconds" in text and "bn_watchdog_open_incidents 1" in text:
                    break
            except OSError:
                pass
            time.sleep(0.3)
        v = M.parse(text)
        assert v["bn_watchdog_up"] == 1 and v["bn_watchdog_open_incidents"] == 1, text
        assert abs(v["bn_watchdog_last_tick_timestamp_seconds"] - time.time()) < 30
        assert v['bn_watchdog_service_state{service="backend-api",state="ABSENT_INITIAL_HEARTBEAT"}'] == 1
    finally:
        proc.terminate()
        proc.wait(timeout=15)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"services": [{"service_id": "x", "target": "http://example.com/"}]}), encoding="utf-8")
    p = subprocess.run([sys.executable, "-m", "brain_nexus.analytics.watchdog", "serve", "--config", str(bad),
                        "--state", str(tmp_path / "b.sqlite"), "--once"], cwd=tmp_path, env=env, capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 2 and "watchdog.serve_refused" in p.stderr


def test_no_shell_entrypoints_remain_in_deploy_templates():
    """The images of this project have no shell. One exception (Mission 44): the one-time set-up of the bundled Temporal
    runs in Temporal's own admin-tools image, which has one, outside every normal start (profile, no restart)."""
    compose = (REPO / "infra" / "deploy" / "compose.yml").read_text(encoding="utf-8")
    setup = re.search(r"^  temporal-schema:.*?(?=^  \S)", compose, re.S | re.M).group(0)
    line = 'entrypoint: ["sh", "/setup/temporal-setup.sh"]'
    for needed in (line, "profiles: [temporal-setup]", 'restart: "no"', "image: ${BN_TEMPORAL_ADMIN_TOOLS_IMAGE:?",
                   "./topology/temporal-setup.sh:/setup/temporal-setup.sh:ro"):
        assert needed in setup, needed
    for f in sorted((REPO / "infra" / "deploy").rglob("*.yml")):
        text = f.read_text(encoding="utf-8")
        if f == REPO / "infra" / "deploy" / "compose.yml":
            text = text.replace(setup, "")
        assert not re.search(r'(entrypoint|command):\s*\[\s*"(/bin/)?(ba)?sh"', text), f
    assert '"brain_nexus.analytics.watchdog", "serve"' in compose
    host = (REPO / "infra" / "deploy" / "topology" / "compose.watchdog-host.yml").read_text(encoding="utf-8")
    assert '"brain_nexus.analytics.watchdog", "serve"' in host


def test_alert_rules_cover_the_mission_39_signals():
    rules = (REPO / "infra" / "deploy" / "monitoring" / "alert-rules.yml.example").read_text(encoding="utf-8")
    for name in ("BrainNexusWorkerMetricsDown", "BrainNexusTaskQueueBacklog", "BrainNexusProviderCircuitOpen",
                 "BrainNexusMediaJobFailures", "BrainNexusWatchdogSilent"):
        assert f"alert: {name}" in rules, name
    assert "tenant" not in re.sub(r"#.*", "", rules)
