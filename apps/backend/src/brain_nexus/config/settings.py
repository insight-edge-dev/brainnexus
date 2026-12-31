"""Typed application settings: the single configuration layer for every BRAIN NEXUS process.

Values are resolved by ``config.environment`` (one loader, deterministic precedence: runtime env > root ``.env``
> legacy local files > safe defaults; files are read only in development). This module validates them at
startup and fails closed. Secrets are never stored in the repo, never in ``repr`` and never in error messages.

* development: local sandbox. Defaults point at loopback services; generated secrets come from ``./dev.sh``
  (``.local/sandbox.env``) and provider credentials from the root ``.env``.
* staging / production: every address, database identity and secret must be injected explicitly; production
  additionally refuses loopback addresses and any enablement of paid execution (Production HOLD).
* test: disposable database only.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from urllib.parse import quote

from brain_nexus.config import generation_worker
from brain_nexus.config.environment import (
    DEPLOYED,
    DEVELOPMENT,
    PRODUCTION,
    REPO_ROOT,
    TEST,
    ConfigError,
    ConfigSources,
    bootstrap_environment,
)

# Git-ignored, repo-relative. Override with BN_COMPOSE_ENV_FILE (e.g. a throwaway test Postgres).
DEFAULT_COMPOSE_ENV = str(REPO_ROOT / "infra" / "compose" / ".env")


@dataclass(frozen=True)
class DbTarget:
    """One database plus its two roles. Roles are cluster-global, so each target has its own."""

    name: str
    owner_role: str  # NOLOGIN, NOSUPERUSER, NOBYPASSRLS; owns the tables
    app_role: str  # LOGIN, NOSUPERUSER, NOBYPASSRLS; used by the application
    persistent: bool  # True: never dropped by tests or bootstrap; reset only via an explicit, confirmed command


# Persistent development sandbox (BN_ENV=dev). Survives restarts; holds the demo data.
SANDBOX_DB = DbTarget("bn_sandbox_dev", "bn_sandbox_owner", "bn_sandbox_app", persistent=True)
# Disposable automated-test database (BN_ENV=test). Dropped and recreated by the test suite, and
# only on a cluster that passes infra.bootstrap.assert_disposable_cluster (throwaway container).
TEST_DB = DbTarget("bn_proto_test", "bn_proto_owner", "bn_proto_app", persistent=False)
# Databases that destructive code must never touch, whatever the configuration says.
PROTECTED_DATABASES = frozenset({SANDBOX_DB.name})
# COMMENT ON DATABASE marker written by `sandbox init`; any database carrying it is protected too.
PERSISTENT_MARKER = "bn:persistent"

# Back-compat names for the disposable test target (used by the test suite).
TEST_DB_NAME = TEST_DB.name
OWNER_ROLE = TEST_DB.owner_role
APP_ROLE = TEST_DB.app_role

# Environments in which the static dev-token authenticator may exist (canonical names; BN_ENV=dev is an alias).
ALLOWED_ENVS = {DEVELOPMENT, TEST}
DB_FOR_ENV = {DEVELOPMENT: SANDBOX_DB, TEST: TEST_DB}

# Same class as config.environment.ConfigError, so callers catch one type.
SettingsError = ConfigError

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
TRUTHY = frozenset({"1", "true", "on", "yes"})
# Present in a deployed environment => refuse to start (development/test-only mechanisms).
DEV_SIGN_IN = ("BN_PROTO_DEV_TOKENS", "BN_SANDBOX_TOKEN", "BN_SANDBOX_APPROVER_TOKEN", "BN_SANDBOX_DEMO_TOKEN",
               "BN_SANDBOX_API_TOKEN", "BN_SANDBOX_API_PRINCIPALS")
FORBIDDEN_WHEN_DEPLOYED = (*DEV_SIGN_IN, "BN_TEST_PG_DISPOSABLE", "BN_COMPOSE_ENV_FILE", "BN_SANDBOX_RESET_CONFIRMED")
# The other direction (Mission 45): names that only a server's configuration has. Together with BN_ENV=development or
# test they mean that BN_ENV is wrong, so nothing starts; the development sign-in never runs beside a server's database.
ONLY_WHEN_DEPLOYED = ("BN_DB_NAME", "BN_DB_OWNER_ROLE", "BN_DB_APP_ROLE")
# Must be injected explicitly in staging and production (no defaults apply there).
REQUIRED_WHEN_DEPLOYED = ("BN_PG_HOST", "BN_PG_PORT", "BN_DB_NAME", "BN_DB_OWNER_ROLE", "BN_DB_APP_ROLE",
                          "BN_PROTO_APP_PASSWORD", "BN_PROTO_AUDIT_HMAC_KEY", "BN_PROTO_AUDIT_KEY_ID",
                          "BN_TEMPORAL_TARGET", "BN_TEMPORAL_NAMESPACE", "BN_OBJECTSTORE_ENDPOINT",
                          "BN_WATCHDOG_URL")


# FM-7: third-party tracing exporters (LangSmith / LangChain). Enabling one would send prompts and state to an
# external service (an unauthorized external request). Refused in EVERY environment; names only in the error.
TRACING_FLAGS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")
TRACING_CREDENTIALS = ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY")


def refuse_external_tracing(get) -> None:
    """Fail closed if an external tracing exporter is enabled or credentialed (``get(name) -> str | None``)."""
    on = [k for k in TRACING_FLAGS if (get(k) or "").strip().lower() in TRUTHY]
    creds = [k for k in TRACING_CREDENTIALS if (get(k) or "").strip()]
    if on or creds:
        raise SettingsError("external tracing is not authorized; unset " + ", ".join(on + creds))


def _host_port(value: str, key: str) -> tuple[str, int]:
    host, sep, port = value.rpartition(":")
    if not sep or not host or not port.isdigit() or not (1 <= int(port) <= 65535):
        raise SettingsError(f"{key} must be host:port")
    return host.strip("[]"), int(port)


@dataclass(frozen=True)
class RuntimeConfig:
    """Non-secret service addressing shared by the API, workers and health checks."""

    env: str
    temporal_target: str
    temporal_namespace: str
    objectstore_endpoint: str
    watchdog_url: str
    sources_read: tuple[str, ...] = ()

    def temporal_host_port(self) -> tuple[str, int]:
        return _host_port(self.temporal_target, "BN_TEMPORAL_TARGET")

    def objectstore_host_port(self) -> tuple[str, int]:
        return _host_port(self.objectstore_endpoint, "BN_OBJECTSTORE_ENDPOINT")

    def watchdog_host_port(self) -> tuple[str, int]:
        from urllib.parse import urlparse

        u = urlparse(self.watchdog_url)
        if u.scheme not in {"http", "https"} or not u.hostname:
            raise SettingsError("BN_WATCHDOG_URL must be an http(s) URL")
        return u.hostname, u.port or (443 if u.scheme == "https" else 80)


def _deployed_checks(src: ConfigSources) -> None:
    """Fail closed for staging/production: explicit values only, no dev mechanisms, no paid enablement."""
    forbidden = [k for k in FORBIDDEN_WHEN_DEPLOYED if src.present(k)]
    if forbidden:
        raise SettingsError(f"{src.env} refuses development/test-only settings: {', '.join(forbidden)}")
    missing = [k for k in REQUIRED_WHEN_DEPLOYED if not src.present(k)]
    if missing:
        raise SettingsError(f"{src.env} is missing required settings: {', '.join(missing)}")
    if src.get("BN_PROTO_AUDIT_KEY_ID", "").startswith("dev-"):
        raise SettingsError("BN_PROTO_AUDIT_KEY_ID must not be a development key id")
    if src.env == PRODUCTION:
        loopback = [k for k, v in (("BN_PG_HOST", src.get("BN_PG_HOST")),
                                   ("BN_TEMPORAL_TARGET", src.get("BN_TEMPORAL_TARGET", "").rpartition(":")[0]),
                                   ("BN_OBJECTSTORE_ENDPOINT",
                                    src.get("BN_OBJECTSTORE_ENDPOINT", "").rpartition(":")[0]))
                    if (v or "").strip("[]").lower() in LOOPBACK]
        if loopback:
            raise SettingsError(f"production refuses loopback addresses for: {', '.join(loopback)}")
        if src.get("BN_PROVIDER_REAL_ENABLED", "0") != "0" and not generation_worker.real_allowed():
            raise SettingsError("production is on HOLD: BN_PROVIDER_REAL_ENABLED must be 0")


def _local_checks(src: ConfigSources) -> None:
    """Development and test: this computer's own database only, and no setting of a server."""
    mixed = [k for k in ONLY_WHEN_DEPLOYED if src.present(k)]
    if mixed:
        raise SettingsError(f"BN_ENV={src.env} beside settings of a server ({', '.join(mixed)}): refused, "
                            "correct BN_ENV or remove them")
    if (src.get("BN_PG_HOST") or "127.0.0.1").strip("[]").lower() not in LOOPBACK:
        raise SettingsError(f"BN_ENV={src.env} uses a database on this computer only: BN_PG_HOST names another one")


def load_runtime_config(sources: ConfigSources | None = None) -> RuntimeConfig:
    src = sources or bootstrap_environment()
    if src.deployed:
        _deployed_checks(src)
    else:
        _local_checks(src)
    rc = RuntimeConfig(
        env=src.env,
        temporal_target=src.get("BN_TEMPORAL_TARGET", "127.0.0.1:7233"),
        temporal_namespace=src.get("BN_TEMPORAL_NAMESPACE", "brain-nexus-dev"),
        objectstore_endpoint=src.get("BN_OBJECTSTORE_ENDPOINT", "127.0.0.1:3900"),
        watchdog_url=src.get("BN_WATCHDOG_URL", "http://127.0.0.1:8090/"),
        sources_read=src.files_read,
    )
    rc.temporal_host_port(), rc.objectstore_host_port(), rc.watchdog_host_port()  # validate formats
    return rc


@dataclass(frozen=True)
class PlatformPolicy:
    """Publishing platform allowlist. Planning scope != live permission."""

    # Platform names verified in reference runtime/growth_v46.py `PLATFORMS`.
    known: frozenset[str] = frozenset(
        {"youtube", "whatsapp", "instagram", "facebook", "x", "telegram", "website", "google_seo"}
    )
    # Approved planning scope: 7 WhatsApp channels + 3 YouTube (current handoff); planning only. Mission 48: Telegram and Facebook by the
    # owner's decision; both stay closed until a Super Admin opens them (``publishing.platforms.switches``).
    in_planning_scope: frozenset[str] = frozenset({"whatsapp", "youtube", "telegram", "facebook"})
    # Live/paid OFF (AGENTS.md, current handoff). Not configurable in the prototype.
    live_publishing_enabled: bool = False


@dataclass(frozen=True)
class Settings:
    env: str
    pg_host: str
    pg_port: int
    pg_admin_user: str | None
    pg_admin_password: str | None = field(repr=False)
    pg_admin_db: str | None
    db: DbTarget
    app_role_password: str | None = field(repr=False)
    audit_hmac_key: bytes | None = field(repr=False)
    audit_key_id: str
    synthetic_cap_microcredits: int
    regulated_properties: frozenset[str]
    platforms: PlatformPolicy
    # JSON file for the sandbox API's process state (Studio requests, draft assets, receipts,
    # workflow records, idempotency). None = in memory only (tests). See sandbox.service.SandboxState.
    sandbox_state_file: str | None = None
    runtime: RuntimeConfig | None = None

    def admin_dsn(self, db: str | None = None) -> str:
        if not self.pg_admin_user or not self.pg_admin_password:
            raise SettingsError("Postgres admin credentials unavailable (compose .env or env vars)")
        return (
            f"postgresql+psycopg://{quote(self.pg_admin_user)}:{quote(self.pg_admin_password)}"
            f"@{self.pg_host}:{self.pg_port}/{quote(db or self.pg_admin_db or 'postgres')}"
        )

    def app_dsn(self) -> str:
        if not self.app_role_password:
            raise SettingsError("BN_PROTO_APP_PASSWORD not set (development: ./dev.sh loads it from "
                                ".local/sandbox.env; staging/production: inject it from the secret manager)")
        return (
            f"postgresql+psycopg://{self.db.app_role}:{quote(self.app_role_password)}"
            f"@{self.pg_host}:{self.pg_port}/{self.db.name}"
        )


def load_settings() -> Settings:
    """Resolve, validate and return the settings. Raises ``SettingsError`` (names only, never values)."""
    src = bootstrap_environment()
    env = src.env
    if (src.get("BN_LIVE_PUBLISHING") or "").lower() in TRUTHY:
        raise SettingsError("live publishing cannot be enabled (Production HOLD)")
    refuse_external_tracing(src.get)
    runtime = load_runtime_config(src)
    key_hex = src.get("BN_PROTO_AUDIT_HMAC_KEY")
    try:
        key = bytes.fromhex(key_hex) if key_hex else None
    except ValueError:
        raise SettingsError("BN_PROTO_AUDIT_HMAC_KEY must be hex") from None
    if key is not None and len(key) < 32:
        raise SettingsError("audit HMAC key must be >= 32 bytes")
    regulated = src.get("BN_PROTO_REGULATED_PROPERTIES")
    if env in DEPLOYED:
        db = DbTarget(src.get("BN_DB_NAME"), src.get("BN_DB_OWNER_ROLE"), src.get("BN_DB_APP_ROLE"),
                      persistent=True)
        if db.name in {TEST_DB.name}:
            raise SettingsError(f"{env} must not use the disposable test database")
        pg_host = src.get("BN_PG_HOST")
        if not (src.get("BN_PG_PORT") or "").isdigit():
            raise SettingsError("BN_PG_PORT must be a port number")
        pg_port = int(src.get("BN_PG_PORT"))
    else:
        db = DB_FOR_ENV[env]
        pg_host = src.get("BN_PG_HOST", "127.0.0.1")
        pg_port = int(src.get("BN_PG_PORT") or src.get("POSTGRES_PORT") or 5432)
    return Settings(
        env=env,
        pg_host=pg_host,
        pg_port=pg_port,
        pg_admin_user=src.get("POSTGRES_USER"),
        pg_admin_password=src.get("POSTGRES_PASSWORD"),
        pg_admin_db=src.get("POSTGRES_DB"),
        db=db,
        app_role_password=src.get("BN_PROTO_APP_PASSWORD"),
        audit_hmac_key=key,
        audit_key_id=src.get("BN_PROTO_AUDIT_KEY_ID", "dev-ephemeral"),
        synthetic_cap_microcredits=int(src.get("BN_PROTO_SYNTHETIC_CAP", "1000000")),
        # ADR-0020 (PROPOSED): generic-trading, tradomo REGULATED; zeltafx fail-closed REGULATED.
        regulated_properties=frozenset(
            json.loads(regulated) if regulated else ["generic-trading", "tradomo", "zeltafx"]
        ),
        platforms=PlatformPolicy(),
        sandbox_state_file=src.get("BN_SANDBOX_STATE_FILE") or None,
        runtime=runtime,
    )


# Back-compat module constants (read at import; processes should prefer load_runtime_config()).
TEMPORAL_TARGET = os.environ.get("BN_TEMPORAL_TARGET", "127.0.0.1:7233")
TEMPORAL_NAMESPACE = os.environ.get("BN_TEMPORAL_NAMESPACE", "brain-nexus-dev")
TASK_QUEUE_PREFIX = "proto-"


# ---- distributed workers (Mission 37 lane A2: I-2 / I-3) ------------------------------------------------------
DISPATCH_MODES = frozenset({"inprocess", "queue"})
DEFAULT_CORE_QUEUE = "proto-core"
DEFAULT_PUBLISHER_QUEUE = "proto-publisher"
DEFAULT_GENERATION_QUEUE = "proto-generation"
DEFAULT_MEDIA_QUEUE = "proto-media"
DEFAULT_RESEARCH_QUEUE = "proto-research"


@dataclass(frozen=True)
class WorkerConfig:
    """Temporal task queues, API dispatch mode and worker limits. Non-secret; read from the environment only.

    * ``dispatch`` ``inprocess``: the API runs a throwaway in-process worker per request (development/test default,
      no separate worker process needed). ``queue``: the API only *starts* workflows on ``core_queue`` and waits for
      the result; the long-lived ``worker_main --role core|media`` processes execute them (staging/production default).
    * Queue names keep the enforced ``proto-`` prefix; core and media queues must differ (rendering never on core).
    """

    core_queue: str = DEFAULT_CORE_QUEUE
    media_queue: str = DEFAULT_MEDIA_QUEUE
    # Mission 44: publications run on a worker of their own, the only worker that may hold the token vault key. It is
    # off until an operator sets BN_PUBLISHER_WORKER_ENABLED=1 (sandbox deliveries only, live publishing stays OFF).
    publisher_queue: str = DEFAULT_PUBLISHER_QUEUE
    publisher_enabled: bool = False
    # Mission 44 (PROPOSED ADR-0073, development only): real orders run on a worker of their own, the only worker that may
    # hold the provider keys. Off until an operator sets BN_GENERATION_WORKER_ENABLED=1.
    generation_queue: str = DEFAULT_GENERATION_QUEUE
    generation_enabled: bool = False
    # Mission 48 (PROPOSED ADR-0089): reading approved websites runs on a worker of its own, the only one with a way out to them.
    research_queue: str = DEFAULT_RESEARCH_QUEUE
    research_enabled: bool = False
    dispatch: str = "inprocess"
    dispatch_timeout_s: float = 120.0  # API wait for a queue-dispatched result; the workflow keeps running after
    max_concurrent_activities: int = 4
    max_concurrent_workflow_tasks: int = 8
    # Mission 38: scheduler fires run on their own queue ("<core>-scheduler") with their own slots and threads. A fire
    # blocks for the whole automation run while the pipeline's own activities (Central Brain, media finalize) run on
    # the core queue; sharing one slot pool deadlocks once fires >= slots.
    max_scheduler_fires: int = 2
    graceful_shutdown_s: float = 30.0  # SIGTERM/SIGINT: in-flight activities get this long to finish
    media_heartbeat_s: float = 2.0  # media activity heartbeat interval
    media_heartbeat_timeout_s: float = 30.0  # missed heartbeats -> Temporal retries the activity elsewhere


def _bounded(get, key: str, default: float, lo: float, hi: float, *, integer: bool = False) -> float:
    raw = (get(key) or "").strip()
    if not raw:
        return default
    try:
        v = int(raw) if integer else float(raw)
    except ValueError:
        raise SettingsError(f"{key} must be a {'whole ' if integer else ''}number") from None
    if not (lo <= v <= hi):
        raise SettingsError(f"{key} must be between {lo:g} and {hi:g}")
    return v


def load_worker_config(get=None, env_name: str | None = None, *, for_api: bool = True) -> WorkerConfig:
    """Pure: ``get(name) -> str | None`` (default ``os.environ.get``). Fails closed with names only.

    ``for_api=False`` (worker processes) skips the API-only dispatch-mode rule."""
    get = get or os.environ.get
    from brain_nexus.config.environment import canonical_env

    env = canonical_env(env_name if env_name is not None else get("BN_ENV"))
    core = (get("BN_TEMPORAL_CORE_QUEUE") or DEFAULT_CORE_QUEUE).strip()
    media = (get("BN_TEMPORAL_MEDIA_QUEUE") or DEFAULT_MEDIA_QUEUE).strip()
    publisher = (get("BN_TEMPORAL_PUBLISHER_QUEUE") or DEFAULT_PUBLISHER_QUEUE).strip()
    generation = (get("BN_TEMPORAL_GENERATION_QUEUE") or DEFAULT_GENERATION_QUEUE).strip()
    research = (get("BN_RESEARCH_QUEUE") or DEFAULT_RESEARCH_QUEUE).strip()
    for key, q in (("BN_TEMPORAL_CORE_QUEUE", core), ("BN_TEMPORAL_MEDIA_QUEUE", media),
                   ("BN_TEMPORAL_PUBLISHER_QUEUE", publisher), ("BN_TEMPORAL_GENERATION_QUEUE", generation),
                   ("BN_RESEARCH_QUEUE", research)):
        if not q.startswith(TASK_QUEUE_PREFIX) or len(q) > 200 or any(c.isspace() for c in q):
            raise SettingsError(f"{key} must start with {TASK_QUEUE_PREFIX!r} and contain no whitespace")
    if core == media:
        raise SettingsError("BN_TEMPORAL_CORE_QUEUE and BN_TEMPORAL_MEDIA_QUEUE must differ")
    if publisher in (core, media):
        raise SettingsError("BN_TEMPORAL_PUBLISHER_QUEUE must differ from the core and media queues")
    if generation in (core, media, publisher):
        raise SettingsError("BN_TEMPORAL_GENERATION_QUEUE must differ from the core, media and publisher queues")
    if research in (core, media, publisher, generation):
        raise SettingsError("BN_RESEARCH_QUEUE must differ from the queues of the other workers")
    dispatch = (get("BN_TEMPORAL_DISPATCH") or ("queue" if env in DEPLOYED else "inprocess")).strip().lower()
    if dispatch not in DISPATCH_MODES:
        raise SettingsError(f"BN_TEMPORAL_DISPATCH must be one of {sorted(DISPATCH_MODES)}")
    if for_api and env in DEPLOYED and dispatch != "queue":
        raise SettingsError(f"{env} requires BN_TEMPORAL_DISPATCH=queue (no in-process workers in the API)")
    acts = int(_bounded(get, "BN_WORKER_MAX_ACTIVITIES", 4, 1, 64, integer=True))
    return WorkerConfig(
        core_queue=core, media_queue=media, dispatch=dispatch, publisher_queue=publisher,
        publisher_enabled=(get("BN_PUBLISHER_WORKER_ENABLED") or "0").strip() == "1", generation_queue=generation,
        generation_enabled=(get("BN_GENERATION_WORKER_ENABLED") or "0").strip() == "1",
        research_queue=research, research_enabled=(get("BN_RESEARCH_WORKER_ENABLED") or "0").strip() == "1",
        dispatch_timeout_s=_bounded(get, "BN_TEMPORAL_DISPATCH_TIMEOUT_S", 120.0, 1, 3600),
        max_concurrent_activities=acts,
        max_concurrent_workflow_tasks=int(_bounded(get, "BN_WORKER_MAX_WORKFLOW_TASKS", 8, 2, 256, integer=True)),
        max_scheduler_fires=int(_bounded(get, "BN_WORKER_MAX_SCHEDULER_FIRES", 2, 1, 64, integer=True)),
        graceful_shutdown_s=_bounded(get, "BN_WORKER_GRACEFUL_SHUTDOWN_S", 30.0, 0, 600),
        media_heartbeat_s=_bounded(get, "BN_WORKER_HEARTBEAT_S", 2.0, 0.1, 60),
        media_heartbeat_timeout_s=_bounded(get, "BN_WORKER_HEARTBEAT_TIMEOUT_S", 30.0, 1, 600),
    )
