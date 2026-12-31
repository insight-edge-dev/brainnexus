"""Home lane D: role-separated Temporal workers + distributed deployment topology (sandbox, pre-T00).

Pure guard/validator tests need no database; the Temporal tests use the throwaway Temporal/Postgres of
``./dev.sh test backend``. No provider, no network beyond the throwaway containers, no publication.
Credential-looking fixtures are built at runtime (secret scan stays at zero findings).
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from brain_nexus.workflows import worker_main as wm

BACKEND = Path(__file__).resolve().parents[3]
REPO = BACKEND.parents[1]
TOPO = REPO / "infra" / "deploy" / "topology"


def _fake(prefix: str) -> str:
    return prefix + "x" * 24


def _staging(**extra: str) -> dict[str, str]:
    env = {"BN_ENV": "staging", "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "brain-nexus-staging",
           "BN_PROVIDER_REAL_ENABLED": "0"}
    env.update(extra)
    return env


def _tc():
    spec = importlib.util.spec_from_file_location("bn_topology_check", REPO / "tools" / "ci" / "topology_check.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bn_topology_check"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---- role guard (deterministic; names only) ------------------------------------------------------------------
def test_roles_have_explicit_prefixed_queues():
    assert wm.ROLES["core"].queue == "proto-core" and wm.ROLES["media"].queue == "proto-media"
    assert all(r.queue.startswith(wm.QUEUE_PREFIX) for r in wm.ROLES.values())
    assert wm.ROLES["media"].needs_db is False and "MediaProbeWorkflow" in wm.ROLES["media"].workflows
    assert "CentralBrainWorkflow" not in wm.ROLES["media"].workflows


def test_clean_environments_are_allowed():
    assert wm.guard("media", _staging()) == []
    core = _staging(BN_PG_HOST="postgres", BN_PROTO_APP_PASSWORD=_fake("pw-"), BN_PROTO_AUDIT_HMAC_KEY="ab" * 32)
    assert wm.guard("core", core) == []


@pytest.mark.parametrize("name", ["BN_PROTO_APP_PASSWORD", "BN_PG_HOST", "POSTGRES_PASSWORD", "PGPASSWORD",
                                  "DATABASE_URL", "BN_PROTO_AUDIT_HMAC_KEY"])
def test_media_worker_refuses_any_database_or_audit_setting(name):
    v = wm.guard("media", _staging(**{name: _fake("v-")}))
    assert len(v) == 1 and name in v[0] and "media worker must not hold" in v[0]


@pytest.mark.parametrize("name", ["YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN", "WHATSAPP_ACCESS_TOKEN",
                                  "OPENAI_API_KEY", "HEYGEN_API_KEY", "BN_PUBLISH_TOKEN", "META_APP_SECRET",
                                  "AWS_SECRET_ACCESS_KEY", "SOME_VENDOR_API_KEY"])
@pytest.mark.parametrize("role", ["core", "media"])
def test_every_worker_refuses_publish_and_provider_credentials(role, name):
    v = wm.guard(role, _staging(**{name: _fake("sk-")}))
    assert any("publish/provider credentials" in x and name in x for x in v)


def test_credential_check_ignores_empty_values_and_reports_names_never_values():
    secret = _fake("sk-")
    assert wm.guard("media", _staging(OPENAI_API_KEY="")) == []
    info = wm.describe("media", _staging(OPENAI_API_KEY=secret, BN_PROTO_APP_PASSWORD=secret))
    assert info["allowed"] is False and secret not in json.dumps(info)


def test_core_worker_refuses_migration_admin_credentials():
    v = wm.guard("core", _staging(POSTGRES_USER="admin", POSTGRES_PASSWORD=_fake("pw-")))
    assert any("admin/migration" in x and "POSTGRES_PASSWORD" in x for x in v)


@pytest.mark.parametrize("role", ["core", "media"])
def test_paid_execution_and_live_publishing_are_refused(role):
    assert any("BN_PROVIDER_REAL_ENABLED" in x for x in wm.guard(role, _staging(BN_PROVIDER_REAL_ENABLED="1")))
    assert any("BN_LIVE_PUBLISHING" in x for x in wm.guard(role, _staging(BN_LIVE_PUBLISHING="true")))


def test_deployed_environment_rules():
    assert any("dev" in x for x in wm.guard("media", _staging(BN_PROTO_DEV_TOKENS="{}")))
    missing = {k: v for k, v in _staging().items() if k != "BN_TEMPORAL_TARGET"}
    assert any("missing required" in x for x in wm.guard("media", missing))
    prod = _staging(BN_ENV="production")
    assert any("require Temporal mTLS" in x for x in wm.guard("media", prod))
    tls = {k: f"/run/brain-nexus/temporal-tls/{k.lower()}" for k in wm.TLS_FILES}
    assert wm.guard("media", {**prod, **tls}) == []
    assert any("loopback" in x for x in wm.guard("media", {**prod, **tls, "BN_TEMPORAL_TARGET": "127.0.0.1:7233"}))
    partial = {wm.TLS_FILES[0]: "/run/x/ca.crt"}
    assert any("needs all of" in x for x in wm.guard("media", _staging(**partial)))
    assert wm.guard("bogus", _staging())[0].startswith("unknown role")


def test_check_cli_exit_codes(monkeypatch, capsys):
    for k in list(__import__("os").environ):
        if wm.GENERIC_API_CREDENTIAL.match(k) or wm.PUBLISH_OR_PROVIDER.match(k):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "0")
    # test process holds BN_PROTO_APP_PASSWORD + audit key (conftest): the media check must refuse them
    assert wm.main(["check", "--role", "media"]) == 3
    out = json.loads(capsys.readouterr().out)
    assert out["allowed"] is False and any("BN_PROTO_APP_PASSWORD" in x for x in out["violations"])
    assert __import__("os").environ["BN_PROTO_APP_PASSWORD"] not in json.dumps(out)
    monkeypatch.delenv("BN_PROTO_APP_PASSWORD")
    monkeypatch.delenv("BN_PROTO_AUDIT_HMAC_KEY")
    for k in [k for k in __import__("os").environ if k == "BN_COMPOSE_ENV_FILE" or k.startswith(("BN_PG_", "BN_DB_"))]:
        monkeypatch.delenv(k)  # the machine that runs the tests may name its database there
    assert wm.main(["check", "--role", "media"]) == 0
    with pytest.raises(wm.WorkerRefused):
        monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "1")
        wm.main(["run", "--role", "media"])


def test_health_endpoint_reports_polling_state_only():
    h = wm._Health("media", "proto-media")
    srv = wm._serve_health(h, "127.0.0.1", 0)
    port = srv.server_address[1]
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/livez", timeout=3)
        assert e.value.code == 503
        h.polling = True
        r = urllib.request.urlopen(f"http://127.0.0.1:{port}/livez", timeout=3)
        assert r.status == 200 and json.loads(r.read()) == {"status": "ok", "role": "media", "queue": "proto-media"}
        with pytest.raises(urllib.error.HTTPError) as e2:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/other", timeout=3)
        assert e2.value.code == 404
    finally:
        srv.shutdown()


# ---- topology templates + validator -------------------------------------------------------------------------
def _minimal_app() -> dict:
    hard = {"security_opt": ["no-new-privileges:true"], "cap_drop": ["ALL"], "read_only": True,
            "deploy": {"resources": {"limits": {"cpus": 1, "memory": "1g"}}},
            "healthcheck": {"test": ["CMD", "true"]}}
    img = "brain-nexus-backend@sha256:" + "0" * 64
    return {
        "networks": {"edge": {}, "data": {"internal": True}, "db": {"internal": True}, "rpc": {"internal": True}},
        "services": {
            "backend": {**copy.deepcopy(hard), "image": img, "networks": {"edge": None, "data": None},
                        "environment": {"BN_PROVIDER_REAL_ENABLED": "0"}},
            "postgres": {**copy.deepcopy(hard), "image": "pgvector/pgvector@sha256:" + "1" * 64,
                         "networks": {"data": None, "db": None}},
            "worker-core": {**copy.deepcopy(hard), "image": img, "networks": {"db": None, "rpc": None},
                            "environment": {"BN_PROVIDER_REAL_ENABLED": "0", "BN_ENV": "staging",
                                            "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "n"}},
            "worker-media": {**copy.deepcopy(hard), "image": img, "networks": {"rpc": None},
                             "environment": {"BN_PROVIDER_REAL_ENABLED": "0", "BN_ENV": "staging",
                                             "BN_TEMPORAL_TARGET": "temporal:7233", "BN_TEMPORAL_NAMESPACE": "n"}},
        },
    }


def test_validator_accepts_the_minimal_compliant_topology():
    assert _tc().check_project(_minimal_app(), kind="app") == []


@pytest.mark.parametrize("mutate,code", [
    (lambda c: c["services"]["postgres"].__setitem__("ports", [{"published": "5432", "host_ip": "0.0.0.0"}]), "P2"),
    (lambda c: c["services"]["backend"].__setitem__("ports", [{"published": "8000", "host_ip": "0.0.0.0"}]), "P1"),
    (lambda c: c["networks"]["data"].pop("internal"), "P2"),
    (lambda c: c["services"]["worker-media"]["networks"].__setitem__("data", None), "P3"),
    (lambda c: c["services"]["worker-media"]["networks"].__setitem__("edge", None), "P3"),
    (lambda c: c["services"]["worker-media"].__setitem__("env_file", [{"path": "/etc/brain-nexus/secrets/app.env"}]),
     "P3"),
    (lambda c: c["services"]["worker-media"]["environment"].__setitem__("YOUTUBE_REFRESH_TOKEN", "x" * 8), "P3"),
    (lambda c: c["services"]["worker-core"]["networks"].__setitem__("edge", None), "P4"),
    (lambda c: c["services"]["worker-core"].__setitem__("env_file", [{"path": "/x/BN_MIGRATION_SECRETS_FILE.env"}]),
     "P4"),
    (lambda c: c["services"]["worker-core"].pop("healthcheck"), "P5"),
    (lambda c: c["services"]["worker-media"]["deploy"]["resources"].pop("limits"), "P5"),
    (lambda c: c["services"]["worker-media"].__setitem__("read_only", False), "P5"),
    (lambda c: c["services"]["worker-media"].__setitem__("cap_add", ["SYS_ADMIN"]), "P5"),
    (lambda c: c["services"]["worker-media"].__setitem__("user", "root"), "P5"),
    (lambda c: c["services"]["worker-media"].__setitem__("security_opt", []), "P5"),
    (lambda c: c["services"]["backend"]["environment"].__setitem__("BN_PROTO_APP_PASSWORD", "x" * 8), "P6"),
    (lambda c: c["services"]["backend"]["environment"].__setitem__("BN_PROVIDER_REAL_ENABLED", "1"), "P7"),
    (lambda c: c["services"]["backend"].__setitem__("image", "brain-nexus-backend:latest"), "P7"),
    (lambda c: c["services"]["backend"].__setitem__("volumes", [{"source": "/var/run/docker.sock"}]), "P8"),
    (lambda c: c["services"]["worker-core"]["networks"].__setitem__("guardian-egress", None), "P17"),
    (lambda c: c["services"]["worker-core"]["environment"].__setitem__("BN_ALERT_SENDER", "x" * 8), "P17"),
])
def test_validator_rejects_each_invariant_violation(mutate, code):
    cfg = _minimal_app()
    mutate(cfg)
    found = _tc().check_project(cfg, kind="app")
    assert any(x.startswith(code) for x in found), found


def test_the_way_out_of_the_guardian_checks_belongs_to_the_core_worker_and_is_off():
    cfg = _minimal_app()
    cfg["networks"]["guardian-egress"] = {"enable_ipv6": False, "driver_opts": {"com.docker.network.bridge.name": "bng-staging"}}
    cfg["services"]["worker-core"]["networks"]["guardian-egress"] = None
    core = cfg["services"]["worker-core"]["environment"]
    core.update({"BN_DESTINATION_CHECKS_ENABLED": "0", "BN_ALERT_DELIVERY_ENABLED": "0"})
    assert _tc().check_project(cfg, kind="app", guardian=False) == []
    core["BN_DESTINATION_CHECKS_ENABLED"] = "1"
    assert any(x.startswith("P17") for x in _tc().check_project(cfg, kind="app", guardian=False))
    assert _tc().check_project(cfg, kind="app", guardian=True) == []
    cfg["services"]["worker-media"]["environment"]["BN_ALERT_SENDER"] = "x" * 8
    assert any(x.startswith("P17") for x in _tc().check_project(cfg, kind="app", guardian=True))


def test_validator_media_host_rules():
    tc = _tc()
    cfg = {"networks": {"media": {}}, "services": {"worker-media": _minimal_app()["services"]["worker-media"]}}
    cfg["services"]["worker-media"]["networks"] = {"media": None}
    cfg["services"]["worker-media"]["ports"] = [{"published": "8091", "host_ip": "10.0.0.13"}]
    assert tc.check_project(cfg, kind="media-host", mesh_addr="10.0.0.13") == []
    cfg["services"]["worker-media"]["ports"] = [{"published": "8091", "host_ip": "0.0.0.0"}]
    assert any(x.startswith("P1") for x in tc.check_project(cfg, kind="media-host", mesh_addr="10.0.0.13"))
    cfg["services"]["worker-media"]["ports"] = []
    cfg["services"]["worker-media"]["environment"]["BN_ENV"] = "production"
    found = tc.check_project(cfg, kind="media-host", env_name="production")
    assert any(x.startswith("P9") for x in found)


def test_repository_dockerfiles_and_env_templates_pass_static_checks():
    tc = _tc()
    assert tc.check_dockerfiles() == []
    assert tc.template_paths_outside_repo() == []


def test_dockerfile_check_detects_a_root_runtime(tmp_path):
    tc = _tc()
    for rel in ("apps/backend/Dockerfile", "apps/frontend/Dockerfile"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        text = (REPO / rel).read_text(encoding="utf-8")
        if rel.startswith("apps/backend"):
            # M39 lane I: the distroless runtime user is numeric (USER 10001:10001); mutate whatever USER is set
            text, n = re.subn(r"(?m)^USER \S+$", "USER root", text)
            assert n, "backend Dockerfile has no USER line to mutate"
        (tmp_path / rel).write_text(text, encoding="utf-8")
    assert any("non-root USER" in x and "backend" in x for x in tc.check_dockerfiles(tmp_path))


def test_worker_overlay_static_shape():
    y = yaml.safe_load((TOPO / "compose.workers.yml").read_text(encoding="utf-8"))
    media, core = y["services"]["worker-media"], y["services"]["worker-core"]
    assert "env_file" not in media and media["networks"] == ["temporal-rpc"]
    assert "--role" in media["command"] and media["command"][media["command"].index("--role") + 1] == "media"
    assert "data" not in core["networks"] and "edge" not in core["networks"]
    assert all(y["networks"][n].get("internal") for n in ("db", "temporal-rpc"))
    assert not any("MIGRATION" in f for f in core["env_file"])


def test_external_watchdog_template_meets_reference_shape(monkeypatch):
    from brain_nexus.analytics.watchdog import notify
    from brain_nexus.analytics.watchdog.__main__ import load_config

    monkeypatch.setenv("BN_WATCHDOG_PROBE_HOSTS", "console.example.invalid,sv02.mesh.invalid,sv03.mesh.invalid")
    cfg = load_config(str(TOPO / "watchdog.external.json.example"))
    svcs = {s.service_id: s for s in cfg["_services"]}
    assert set(svcs) == {"core", "data", "media"}  # A8 expectedServices ⊇ {core, data, media}
    for s in svcs.values():
        s.validate()
        assert s.cadence_s == 60 and s.grace_s == 2 * s.cadence_s and s.severity == "SEV1" and s.ack_timeout_s == 300
    assert cfg["sinks"][0] == {"kind": "mock", "name": "local"} and not notify.enabled()  # off as shipped; the rest only names settings
    assert {k for s in cfg["sinks"] for k in s} == {"kind", "name", "secret_name", "target_name", "step"}


# ---- Temporal: queue isolation with the real worker factories ---------------------------------------------------
def _run_with(role: str, starter):
    async def main():
        client = await wm._connect(__import__("os").environ)
        with ThreadPoolExecutor(max_workers=4) as ex:
            workers = wm._build_workers(role, client, ex)
            async with wm._all(workers):
                return await starter(client)
    return asyncio.run(main())


def test_media_worker_serves_only_the_media_queue():
    from temporalio.client import WorkflowFailureError

    from brain_nexus.workflows.content_task import ContentTaskWorkflow
    from brain_nexus.workflows.media_worker import MediaProbeInput, MediaProbeResult, MediaProbeWorkflow
    from brain_nexus.workflows.types import ContentTaskInput

    async def probe(client):
        return await client.execute_workflow(MediaProbeWorkflow.run, MediaProbeInput("corr-home-d"),
                                             id=f"home-d-media-{uuid.uuid4()}", task_queue="proto-media",
                                             result_type=MediaProbeResult)

    res = _run_with("media", probe)
    assert res.role == "media" and res.synthetic is True and res.publish == "BLOCKED"
    assert res.renderer_status in {"AVAILABLE", "RENDERER_UNAVAILABLE"}

    async def core_on_media(client):
        inp = ContentTaskInput(task_id=f"task-{uuid.uuid4()}", tenant_id="tenant-a", brand_id="brand-a1",
                               property_id="prop-a1-std", actor_id="agent-A", brief="x",
                               idempotency_key=f"idem-{uuid.uuid4()}")
        return await client.execute_workflow(ContentTaskWorkflow.run, inp, id=f"home-d-x-{uuid.uuid4()}",
                                             task_queue="proto-media", execution_timeout=timedelta(seconds=6))

    with pytest.raises(WorkflowFailureError):  # the media worker does not register core workflows
        _run_with("media", core_on_media)


def test_core_worker_runs_content_workflow_on_core_queue(db, settings, admin_engine):
    from brain_nexus.tests.conftest import B1, P_STD, T1
    from brain_nexus.workflows.content_task import ContentTaskWorkflow
    from brain_nexus.workflows.types import ContentTaskInput, ContentTaskResult

    inp = ContentTaskInput(task_id=f"task-{uuid.uuid4()}", tenant_id=T1, brand_id=B1, property_id=P_STD,
                           actor_id="agent-A", brief="Weekly explainer on index funds for beginners",
                           idempotency_key=f"idem-{uuid.uuid4()}")

    async def start(client):
        return await client.execute_workflow(ContentTaskWorkflow.run, inp, id=f"home-d-core-{uuid.uuid4()}",
                                             task_queue="proto-core", result_type=ContentTaskResult)

    res = _run_with("core", start)
    assert res.status == "APPROVAL_PENDING" and res.synthetic is True


def test_core_worker_refuses_a_superuser_or_bypassrls_role(admin_engine):
    class _Db:
        engine = admin_engine  # the throwaway cluster's admin (superuser) connection

    with pytest.raises(wm.WorkerRefused) as e:
        wm._refuse_privileged_db_role(_Db())
    assert "superuser" in e.value.violations[0]


def test_core_worker_app_role_is_not_privileged(db):
    wm._refuse_privileged_db_role(db)  # must not raise: forced RLS applies to the application role
