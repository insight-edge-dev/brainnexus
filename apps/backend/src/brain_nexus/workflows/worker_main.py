"""Standalone Temporal worker process per role (home lane D, sandbox, pre-T00). Production HOLD.

  python -m brain_nexus.workflows.worker_main check --role core|media     # validate role + environment, no network
  python -m brain_nexus.workflows.worker_main run   --role core|media [--health-host H] [--health-port P]

Roles (explicit task queues; the ``proto-`` prefix stays enforced):
  core   queue ``proto-core``:  ContentTaskWorkflow + CentralBrainWorkflow (database, provider gateway in mock mode)
  media  queue ``proto-media``: MediaProbeWorkflow only (no database, no provider, no publish credential)

Deterministic guards (never an LLM) refuse to start a worker whose environment carries anything its role must not
hold. Names only are reported, never values. Every role refuses BN_PROVIDER_REAL_ENABLED != 0 and live publishing;
every role refuses publish/provider credentials (only the API's sole delivery gateway may ever hold those); the core
role refuses migration/admin database credentials and, at start, a database role that is superuser or BYPASSRLS
(forced RLS must apply to it); the media role refuses any database credential or address at all.

Not yet wired: the API still starts an in-process worker on a per-request queue (``proto-sandbox-<uuid>``,
``proto-central-brain-<uuid>``). Dispatching to ``proto-core`` / ``proto-media`` is an integration step
(docs/operations/DEPLOYMENT_INTEGRATION_HOME.md §4); until then the standalone core worker is idle by design.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import signal
import sys
import threading
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

QUEUE_PREFIX = "proto-"


@dataclass(frozen=True)
class RoleSpec:
    name: str
    queue: str
    needs_db: bool
    workflows: tuple[str, ...]


ROLES: dict[str, RoleSpec] = {
    "core": RoleSpec("core", "proto-core", True, ("ContentTaskWorkflow", "CentralBrainWorkflow")),
    "media": RoleSpec("media", "proto-media", False, ("MediaProbeWorkflow",)),
}

TRUTHY = frozenset({"1", "true", "on", "yes"})
# Publish / provider credentials: never in any worker (sole delivery gateway rule; provider keys are vault refs).
_CREDENTIAL_WORD = r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|CREDENTIALS?)"
PUBLISH_OR_PROVIDER = re.compile(
    r"^(?:.*_)?(YOUTUBE|WHATSAPP|META|FACEBOOK|INSTAGRAM|GOOGLE|OAUTH|PUBLISH|PUBLISHER|DELIVERY|TELEGRAM|X|TWITTER|"
    r"LINKEDIN|OPENAI|HEYGEN|ANTHROPIC|ELEVENLABS|AWS|S3)(?:_[A-Z0-9]+)*_" + _CREDENTIAL_WORD + r"(?:_[A-Z0-9]+)*$")
GENERIC_API_CREDENTIAL = re.compile(r"^.*_(API_KEY|ACCESS_TOKEN|REFRESH_TOKEN|CLIENT_SECRET|APP_SECRET)$")
# Database administration (migration job only): POSTGRES_* superuser bootstrap, libpq password, admin DSNs.
DB_ADMIN = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "PGPASSWORD", "PGUSER", "DATABASE_URL",
            "BN_DB_ADMIN_PASSWORD", "BN_DB_ADMIN_USER", "BN_PROTO_ADMIN_PASSWORD", "BN_PROTO_OWNER_PASSWORD")
# Anything that lets a process reach or log in to the application database (media must hold none of these).
DB_ANY = DB_ADMIN + ("BN_PROTO_APP_PASSWORD", "BN_PG_HOST", "BN_PG_PORT", "BN_DB_NAME", "BN_DB_OWNER_ROLE",
                     "BN_DB_APP_ROLE", "PGHOST", "PGDATABASE")
# The audit HMAC key signs the audit chain; only processes that write audit (API, core worker) hold it.
AUDIT_KEY = ("BN_PROTO_AUDIT_HMAC_KEY",)
DEV_ONLY = ("BN_PROTO_DEV_TOKENS", "BN_TEST_PG_DISPOSABLE", "BN_COMPOSE_ENV_FILE", "BN_SANDBOX_RESET_CONFIRMED")
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
DEPLOYED = frozenset({"staging", "production"})
# Worker -> Temporal frontend mutual TLS (T13 "service identity"): all three files or none; production requires them.
TLS_FILES = ("BN_TEMPORAL_TLS_CA_FILE", "BN_TEMPORAL_TLS_CERT_FILE", "BN_TEMPORAL_TLS_KEY_FILE")


class WorkerRefused(SystemExit):
    """Raised (exit code 3) when the role/environment guard refuses to start. Message carries names only."""

    def __init__(self, violations: list[str]):
        self.violations = violations
        super().__init__(3)


def _present(env: Mapping[str, str], name: str) -> bool:
    return (env.get(name) or "").strip() != ""


def _canonical_env(raw: str | None) -> str:
    from brain_nexus.config.environment import canonical_env

    return canonical_env(raw)


def guard(role: str, env: Mapping[str, str]) -> list[str]:
    """Return the violations (names only) for ``role`` under ``env``. Empty list = allowed. Pure and deterministic."""
    if role not in ROLES:
        return [f"unknown role {role!r} (expected one of {sorted(ROLES)})"]
    spec = ROLES[role]
    out: list[str] = []
    if not spec.queue.startswith(QUEUE_PREFIX):
        out.append(f"task queue must start with {QUEUE_PREFIX!r}")
    if (env.get("BN_PROVIDER_REAL_ENABLED") or "0").strip() != "0":
        out.append("BN_PROVIDER_REAL_ENABLED must be 0 (paid/real provider execution is OFF)")
    if (env.get("BN_LIVE_PUBLISHING") or "").strip().lower() in TRUTHY:
        out.append("BN_LIVE_PUBLISHING must be off (live publishing is OFF)")
    names = sorted(k for k in env if _present(env, k))
    cred = [k for k in names if PUBLISH_OR_PROVIDER.match(k.upper()) or GENERIC_API_CREDENTIAL.match(k.upper())]
    if cred:
        out.append("publish/provider credentials are not allowed in a worker: " + ", ".join(cred))
    forbidden = DB_ADMIN if spec.needs_db else DB_ANY + AUDIT_KEY
    held = [k for k in forbidden if _present(env, k)]
    if held:
        what = "database admin/migration credentials" if spec.needs_db else "database or audit settings"
        out.append(f"the {role} worker must not hold {what}: " + ", ".join(held))
    env_name = _canonical_env(env.get("BN_ENV"))
    if env_name in DEPLOYED:
        dev = [k for k in DEV_ONLY if _present(env, k)]
        if dev:
            out.append(f"{env_name} refuses development/test-only settings: " + ", ".join(dev))
        need = ["BN_TEMPORAL_TARGET", "BN_TEMPORAL_NAMESPACE"]
        missing = [k for k in need if not _present(env, k)]
        if missing:
            out.append(f"{env_name} is missing required settings: " + ", ".join(missing))
        tls_set = [k for k in TLS_FILES if _present(env, k)]
        if tls_set and len(tls_set) != len(TLS_FILES):
            out.append("Temporal mTLS needs all of " + ", ".join(TLS_FILES))
        if env_name == "production" and len(tls_set) != len(TLS_FILES):
            out.append("production workers require Temporal mTLS: set " + ", ".join(TLS_FILES))
        if env_name == "production":
            host = (env.get("BN_TEMPORAL_TARGET") or "").rpartition(":")[0].strip("[]").lower()
            if host in LOOPBACK:
                out.append("production refuses a loopback BN_TEMPORAL_TARGET")
    return out


def describe(role: str, env: Mapping[str, str]) -> dict[str, Any]:
    spec = ROLES.get(role)
    v = guard(role, env)
    return {"role": role, "queue": spec.queue if spec else None, "workflows": list(spec.workflows) if spec else [],
            "needs_db": spec.needs_db if spec else None, "environment": _canonical_env(env.get("BN_ENV")),
            "allowed": not v, "violations": v, "synthetic": True, "publish": "BLOCKED"}


# ---- health endpoint (container HEALTHCHECK and the watchdog) ------------------------------------------------
class _Health:
    def __init__(self, role: str, queue: str):
        self.role, self.queue = role, queue
        self.polling = False
        self.lock = threading.Lock()

    def body(self) -> tuple[int, dict[str, Any]]:
        with self.lock:
            ok = self.polling
        return (200 if ok else 503), {"status": "ok" if ok else "starting", "role": self.role, "queue": self.queue}


def _serve_health(health: _Health, host: str, port: int) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?")[0] not in ("/livez", "/readyz"):
                self.send_response(404)
                self.end_headers()
                return
            code, body = health.body()
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_a: Any) -> None:
            return

    srv = ThreadingHTTPServer((host, port), H)
    threading.Thread(target=srv.serve_forever, name="worker-health", daemon=True).start()
    return srv


# ---- workers ---------------------------------------------------------------------------------------------------
def _refuse_privileged_db_role(db: Any) -> None:
    from sqlalchemy import text

    with db.engine.connect() as conn:
        row = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).first()
    if row is None or row[0] or row[1]:
        raise WorkerRefused(["the core worker's database role must be neither superuser nor BYPASSRLS "
                             "(forced RLS must apply)"])


def tls_config(env: Mapping[str, str]):
    """mTLS to the Temporal frontend from files (paths only; the files are written by the secret manager).
    Returns None when no TLS file is configured. Partial configuration is refused by ``guard``."""
    if not any(_present(env, k) for k in TLS_FILES):
        return None
    from pathlib import Path

    from temporalio.service import TLSConfig

    return TLSConfig(server_root_ca_cert=Path(env["BN_TEMPORAL_TLS_CA_FILE"]).read_bytes(),
                     client_cert=Path(env["BN_TEMPORAL_TLS_CERT_FILE"]).read_bytes(),
                     client_private_key=Path(env["BN_TEMPORAL_TLS_KEY_FILE"]).read_bytes(),
                     domain=env.get("BN_TEMPORAL_TLS_SERVER_NAME") or None)


async def _connect(env: Mapping[str, str]):
    from temporalio.client import Client

    target = env.get("BN_TEMPORAL_TARGET") or "127.0.0.1:7233"
    namespace = env.get("BN_TEMPORAL_NAMESPACE") or "brain-nexus-dev"
    tls = tls_config(env)
    return await Client.connect(target, namespace=namespace, tls=tls if tls is not None else False)


def _build_workers(role: str, client: Any, executor: ThreadPoolExecutor) -> list[Any]:
    from temporalio.worker import Worker

    spec = ROLES[role]
    if role == "media":
        from brain_nexus.workflows.media_worker import MediaProbeWorkflow, media_worker_capabilities

        return [Worker(client, task_queue=spec.queue, workflows=[MediaProbeWorkflow],
                       activities=[media_worker_capabilities], activity_executor=executor)]
    # core: same factories the API uses (one task queue, both workflows' activities).
    from brain_nexus.agents.central_brain.service import CentralBrain
    from brain_nexus.config.settings import load_settings
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.infra.db import Database
    from brain_nexus.workflows.activities import ContentActivities
    from brain_nexus.workflows.central_brain import BrainActivities, CentralBrainWorkflow
    from brain_nexus.workflows.content_task import ContentTaskWorkflow

    settings = load_settings()
    db = Database(settings.app_dsn())
    _refuse_privileged_db_role(db)
    acts = ContentActivities(ProviderGateway(db, settings))
    brain = BrainActivities(CentralBrain(db, settings))
    return [Worker(client, task_queue=spec.queue, workflows=[ContentTaskWorkflow, CentralBrainWorkflow],
                   activities=[acts.reserve_spend, acts.generate_draft, acts.request_approval,
                               brain.cb_prepare, brain.cb_execute_step, brain.cb_finalize],
                   activity_executor=executor)]


async def _run(role: str, env: Mapping[str, str], health: _Health) -> None:
    client = await _connect(env)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows dev host
            signal.signal(sig, lambda *_a: loop.call_soon_threadsafe(stop.set))
    with ThreadPoolExecutor(max_workers=int(env.get("BN_WORKER_MAX_ACTIVITIES") or "4")) as ex:
        workers = _build_workers(role, client, ex)
        async with _all(workers):
            with health.lock:
                health.polling = True
            await stop.wait()
            with health.lock:
                health.polling = False


class _all:
    def __init__(self, workers: list[Any]):
        self.workers = workers

    async def __aenter__(self) -> None:
        for w in self.workers:
            await w.__aenter__()

    async def __aexit__(self, *exc: Any) -> None:
        for w in reversed(self.workers):
            await w.__aexit__(*exc)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m brain_nexus.workflows.worker_main")
    ap.add_argument("command", choices=["check", "run"])
    ap.add_argument("--role", required=True, choices=sorted(ROLES))
    ap.add_argument("--health-host", default="127.0.0.1")
    ap.add_argument("--health-port", type=int, default=8091)
    a = ap.parse_args(argv)
    env: Mapping[str, str] = os.environ
    if a.command == "run" and ROLES[a.role].needs_db:
        # The core worker uses the application's settings layer (development may read the root .env file).
        from brain_nexus.config.environment import bootstrap_environment

        bootstrap_environment()
    else:
        from brain_nexus.config.settings import refuse_external_tracing

        refuse_external_tracing(env.get)
    info = describe(a.role, env)
    if a.command == "check":
        print(json.dumps(info, indent=2))
        return 0 if info["allowed"] else 3
    if not info["allowed"]:
        print(json.dumps(info, indent=2), file=sys.stderr)
        raise WorkerRefused(info["violations"])
    health = _Health(a.role, ROLES[a.role].queue)
    srv = _serve_health(health, a.health_host, a.health_port)
    try:
        asyncio.run(_run(a.role, env, health))
    finally:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
