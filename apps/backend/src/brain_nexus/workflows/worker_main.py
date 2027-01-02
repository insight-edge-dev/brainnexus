"""Standalone Temporal worker process per role (home lane D, sandbox, pre-T00). Production HOLD.

  python -m brain_nexus.workflows.worker_main check --role core|media     # validate role + environment, no network
  python -m brain_nexus.workflows.worker_main run   --role core|media [--health-host H] [--health-port P]
                                                    [--status-file PATH]

Roles (explicit task queues, ``BN_TEMPORAL_CORE_QUEUE`` / ``BN_TEMPORAL_MEDIA_QUEUE``; the ``proto-`` prefix stays
enforced and the two queues must differ):
  core   default ``proto-core``:  ContentTaskWorkflow + CentralBrainWorkflow + DistributedRenderWorkflow +
         MediaJobWorkflow (Mission 38) and their core activities (database, provider gateway in mock mode,
         ``core_media_job_finalize``). Never registers a media activity.
  media  default ``proto-media``: MediaProbeWorkflow + media activities (``media_render_clip``, and Mission 38's
         ``media_job_execute`` for every media job type: FFmpeg/Pillow, heartbeating, cancellable).
         No database, no provider, no publish credential. Never registers a core workflow or core activity.

  publisher   default ``proto-publisher``, generation  default ``proto-generation`` (Mission 44): each off by default and
         the only role that may hold the token vault key, or the provider keys (development only).

Deterministic guards (never an LLM) refuse to start a worker whose environment carries anything its role must not
hold. Names only are reported, never values. Every role but ``generation`` refuses
BN_PROVIDER_REAL_ENABLED != 0; every role refuses live publishing;
every role refuses publish/provider credentials (only the API's sole delivery gateway may ever hold those); the core
role refuses migration/admin database credentials and, at start, a database role that is superuser or BYPASSRLS
(forced RLS must apply to it); the media role refuses any database credential or address at all.

Registration guard (Mission 37 A2): ``check_registration`` refuses (exit 3) a worker whose workflow/activity set does
not match its role, so rendering can never be registered on a core worker and core work never on a media worker.

Runtime (A2): bounded concurrency (``BN_WORKER_MAX_ACTIVITIES``, ``BN_WORKER_MAX_WORKFLOW_TASKS``), a stable worker
identity ``<role>:<pid>@<host>`` (visible in Temporal history), ``/livez`` (200 while the process serves or drains) and
``/readyz`` (200 only while polling), an optional JSON status file per role (state, pid, identity, queue, limits), and
graceful shutdown: SIGTERM/SIGINT (and SIGBREAK on Windows) stop polling and give in-flight activities
``BN_WORKER_GRACEFUL_SHUTDOWN_S`` to finish before they are cancelled (Temporal then retries them elsewhere).

API dispatch (I-2): ``BN_TEMPORAL_DISPATCH=queue`` makes the API start workflows on the core queue and wait for these
workers (``workflows/dispatch.py``); ``inprocess`` (development/test default) keeps the per-request in-process worker.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import signal
import socket
import sys
import threading
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

QUEUE_PREFIX = "proto-"
APPROVAL_SLOTS = 3  # one for a decision even while both passes of the Guardian run


@dataclass(frozen=True)
class RoleSpec:
    name: str
    queue: str
    needs_db: bool
    workflows: tuple[str, ...]


ROLES: dict[str, RoleSpec] = {
    "core": RoleSpec("core", "proto-core", True,
                     ("ContentTaskWorkflow", "CentralBrainWorkflow", "DistributedRenderWorkflow",
                      "AutomationScheduleWorkflow", "MediaJobWorkflow",  # Mission 38 lanes A + B
                      "ScheduleReconcileWorkflow",  # Mission 39 lane J: periodic schedule drift reconcile
                      "ResearchCollectionScheduleWorkflow",  # Mission 40 recovery PA: scheduled research
                      "KnowledgeCollectionScheduleWorkflow",  # Mission 41 Lane D: taxonomy-aware knowledge
                      "AutomationRunWorkflow",  # Mission 43: event runs and bounded retries
                      "GuardianChecksWorkflow", "GuardianEndingsWorkflow")),  # Mission 45: the two passes of the Guardian
    "media": RoleSpec("media", "proto-media", False, ("MediaProbeWorkflow",)),
    # Mission 44: publications only. The one worker that may hold the token vault key; off by default (see ``guard``).
    "publisher": RoleSpec("publisher", "proto-publisher", True, ("PublicationWorkflow",)),
    # Mission 44 (PROPOSED ADR-0073): real orders in development only. The one worker that may hold the provider keys.
    "generation": RoleSpec("generation", "proto-generation", True, ("GenerationRunWorkflow",)),
    # Mission 48 (PROPOSED ADR-0089): reads approved websites. The one worker with a way out to them; it holds no key of anybody.
    "research": RoleSpec("research", "proto-research", True, ("CompanyResearchPassWorkflow", "FeedCollectionWorkflow")),
}
# Activities each role may register (names; deterministic allowlists). Anything else is refused at start.
ROLE_ACTIVITIES: dict[str, frozenset[str]] = {
    "core": frozenset({"reserve_spend", "generate_draft", "request_approval", "cb_prepare", "cb_execute_step",
                       "cb_finalize", "core_plan_render", "core_accept_render",
                       "automation_fire_schedule", "core_media_job_finalize",  # Mission 38 lanes A + B
                       "automation_schedule_reconcile",  # Mission 39 lane J
                       "research_collect_fire",  # Mission 40 recovery PA (scheduler queue, own slots)
                       "knowledge_collect_fire",  # Mission 41 Lane D (scheduler queue, own slots)
                       "automation_execute_run", "automation_queue_event",  # Mission 43 (scheduler queue)
                       "automation_continue_run",
                       "production_execute_run",  # Mission 44: accepted production runs (scheduler queue)
                       "guardian_checks", "guardian_endings"}),  # Mission 45 (approvals queue)
    "media": frozenset({"media_worker_capabilities", "media_render_clip", "media_job_execute"}),
    "publisher": frozenset({"publication_attempt", "publication_reconcile"}),
    "generation": frozenset({"generation_execute_run"}),
    "research": frozenset({"company_research_due", "company_research_waiting", "company_research_batch", "feed_collect"}),
}
PUBLISHER_ENABLED_ENV, VAULT_KEY = "BN_PUBLISHER_WORKER_ENABLED", "BN_YOUTUBE_TOKEN_KEY"
# What the publisher needs to renew an access token of a connected channel. Nothing else, and no other role.
PUBLISHER_CREDENTIALS = (VAULT_KEY, "BN_YOUTUBE_TOKEN_KEY_ID", "GOOGLE_CLIENT_SECRET", "BN_PUBLISHER_KEYBOX_SECRET")
PUBLISH_ENV = "BN_YOUTUBE_PUBLISH_ENABLED"  # Mission 47 (PROPOSED): uploads by the application, on a server only
CHANNEL_PUBLISH_ENVS = ("BN_TELEGRAM_PUBLISH_ENABLED", "BN_FACEBOOK_PUBLISH_ENABLED")  # Mission 48 (PROPOSED): the same for these two platforms
CONNECT_ENVS = ("BN_YOUTUBE_CONNECT_ENABLED", "BN_TELEGRAM_CONNECT_ENABLED", "BN_FACEBOOK_CONNECT_ENABLED")
GENERATION_ENABLED_ENV = "BN_GENERATION_WORKER_ENABLED"
RESEARCH_ENABLED_ENV = "BN_RESEARCH_WORKER_ENABLED"
GENERATION_CREDENTIALS = ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY")
KEYBOX = "BN_PROVIDER_KEYBOX_SECRET"  # opens the provider keys that the Super Admin stored on the page (PROPOSED ADR-0085)
PUBLISHER_KEYBOX = "BN_PUBLISHER_KEYBOX_SECRET"  # opens the platform's own app at Google and Meta for the publisher worker
WEB_KEYBOX = "BN_WEB_KEYBOX_SECRET"              # the same for the API: no worker
# What the generation worker reads itself from the root .env: these names and no others (dev.sh never reads a secret).
GENERATION_SETTINGS = ("ELEVENLABS_VOICE_ID_EN", "ELEVENLABS_VOICE_ID_HI", "ELEVENLABS_MODEL_ID", "BN_PROVIDER_CONFIG",
                       "BN_PROVIDER_ACCOUNTS", "BN_HEYGEN_CATALOG", "BN_PROVIDER_PIPELINES")

TRUTHY = frozenset({"1", "true", "on", "yes"})
# Publish / provider credentials: never in the core or media worker (sole delivery gateway rule; provider keys are vault refs).
_CREDENTIAL_WORD = r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|CREDENTIALS?)"
PUBLISH_OR_PROVIDER = re.compile(
    r"^(?:.*_)?(YOUTUBE|WHATSAPP|META|FACEBOOK|INSTAGRAM|GOOGLE|OAUTH|PUBLISH|PUBLISHER|DELIVERY|TELEGRAM|X|TWITTER|"
    r"LINKEDIN|OPENAI|HEYGEN|ANTHROPIC|ELEVENLABS|AWS|S3|CLOUDINARY)(?:_[A-Z0-9]+)*_" + _CREDENTIAL_WORD +
    r"(?:_[A-Z0-9]+)*$")
# Mission 39 lane F (PROPOSED): the media artifact store's own S3 key pair is the ONE credential a worker may hold, and
# only when the S3 backend is selected AND the operator scoped it explicitly to media artifacts (a bucket-scoped,
# least-privilege key: no publish or provider authority). Every other S3/AWS credential name stays refused.
MEDIA_S3_CREDENTIALS = ("BN_MEDIA_S3_ACCESS_KEY_ID", "BN_MEDIA_S3_SECRET_ACCESS_KEY")
MEDIA_S3_SCOPE_ENV, MEDIA_S3_SCOPE = "BN_MEDIA_ARTIFACT_STORE_SCOPE", "media-artifacts"
# Mission 41 lane B (PROPOSED, same terms): the Cloudinary media store's key pair, only with
# BN_MEDIA_STORE_BACKEND=cloudinary AND the explicit media-artifacts scope. A Cloudinary API secret is account-wide (no
# bucket-scoped key exists): use a dedicated product environment for media (PENDING_OWNER). Real calls still need the
# live human activation (database-issued grant on the media worker); the key pair authorizes nothing by itself.
MEDIA_CLOUDINARY_CREDENTIALS = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")
GENERIC_API_CREDENTIAL = re.compile(r"^.*_(API_KEY|ACCESS_TOKEN|REFRESH_TOKEN|CLIENT_SECRET|APP_SECRET)$")
# Database administration (migration job only): POSTGRES_* superuser bootstrap, libpq password, admin DSNs.
DB_ADMIN = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "PGPASSWORD", "PGUSER", "DATABASE_URL",
            "BN_DB_ADMIN_PASSWORD", "BN_DB_ADMIN_USER", "BN_PROTO_ADMIN_PASSWORD", "BN_PROTO_OWNER_PASSWORD")
# Anything that lets a process reach or log in to the application database (media must hold none of these).
DB_ANY = DB_ADMIN + ("BN_PROTO_APP_PASSWORD", "BN_PG_HOST", "BN_PG_PORT", "BN_DB_NAME", "BN_DB_OWNER_ROLE",
                     "BN_DB_APP_ROLE", "PGHOST", "PGDATABASE")
# The audit HMAC key signs the audit chain; only processes that write audit (API, core worker) hold it.
AUDIT_KEY = ("BN_PROTO_AUDIT_HMAC_KEY",)
DEV_ONLY = ("BN_PROTO_DEV_TOKENS", "BN_TEST_PG_DISPOSABLE", "BN_COMPOSE_ENV_FILE", "BN_SANDBOX_RESET_CONFIRMED",
            "BN_SANDBOX_TOKEN", "BN_SANDBOX_APPROVER_TOKEN", "BN_SANDBOX_DEMO_TOKEN", "BN_SANDBOX_API_TOKEN",
            "BN_SANDBOX_API_PRINCIPALS")
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
DEPLOYED = frozenset({"staging", "production"})
# Worker -> Temporal frontend mutual TLS (T13 "service identity"): all three files or none; production requires them.
# Mission 39 lane I: one definition shared with the API-side client (config/temporal_tls.py).
from brain_nexus.config.temporal_tls import TLS_FILES  # noqa: E402  (stdlib + config.environment only)


class WorkerRefused(SystemExit):
    """Raised (exit code 3) when the role/environment guard refuses to start. Message carries names only."""

    def __init__(self, violations: list[str]):
        self.violations = violations
        super().__init__(3)


def _present(env: Mapping[str, str], name: str) -> bool:
    return (env.get(name) or "").strip() != ""


def _keybox_violations(role: str, env: Mapping[str, str]) -> list[str]:
    """Both halves belong together: with another public half every stored key would stay closed."""
    from brain_nexus.connectors import keybox

    try:
        secret, public = keybox.secret_half(env, role), keybox.public_half(env, role)
    except keybox.KeyboxError:
        return [f"{keybox.PUBLIC_ENV[role]} and {keybox.SECRET_ENV[role]} are 64 hexadecimal characters each"]
    if secret is not None and keybox.public_of(secret) != public:
        return [f"{keybox.PUBLIC_ENV[role]} is not the public half of {keybox.SECRET_ENV[role]}: run the installer again"]
    return []


def _canonical_env(raw: str | None) -> str:
    from brain_nexus.config.environment import canonical_env

    return canonical_env(raw)


def sends_here(env: Mapping[str, str]) -> bool:
    """One switch is enough: a server that posts only to Telegram uploads nothing to YouTube."""
    return any((env.get(k) or "0").strip() == "1" for k in (PUBLISH_ENV, *CHANNEL_PUBLISH_ENVS))


def guard(role: str, env: Mapping[str, str]) -> list[str]:
    """Return the violations (names only) for ``role`` under ``env``. Empty list = allowed. Pure and deterministic."""
    if role not in ROLES:
        return [f"unknown role {role!r} (expected one of {sorted(ROLES)})"]
    spec = ROLES[role]
    out: list[str] = []
    if not spec.queue.startswith(QUEUE_PREFIX):
        out.append(f"task queue must start with {QUEUE_PREFIX!r}")
    out += _config_violations(env)
    if role != "generation" and (env.get("BN_PROVIDER_REAL_ENABLED") or "0").strip() != "0":
        out.append("BN_PROVIDER_REAL_ENABLED must be 0 (paid/real provider execution is OFF)")
    if (env.get("BN_LIVE_PUBLISHING") or "").strip().lower() in TRUTHY:
        out.append("BN_LIVE_PUBLISHING must be off (live publishing is OFF)")
    names = sorted(k for k in env if _present(env, k))
    cred = [k for k in names if PUBLISH_OR_PROVIDER.match(k.upper()) or GENERIC_API_CREDENTIAL.match(k.upper())]
    backend = (env.get("BN_MEDIA_STORE_BACKEND") or "").strip().lower()
    scoped = (env.get(MEDIA_S3_SCOPE_ENV) or "").strip() == MEDIA_S3_SCOPE
    if backend == "s3" and scoped:
        cred = [k for k in cred if k not in MEDIA_S3_CREDENTIALS]
    if backend == "cloudinary" and scoped:
        cred = [k for k in cred if k not in MEDIA_CLOUDINARY_CREDENTIALS]
    out += [f"{k} belongs to the API alone (connecting a channel is a person's action)" for k in CONNECT_ENVS if (env.get(k) or "").strip().lower() in TRUTHY]
    for k in CHANNEL_PUBLISH_ENVS:
        said = (env.get(k) or "0").strip()
        if said not in ("0", "1"):
            out.append(f"{k} must be 0 or 1")
        elif said == "1" and role != "publisher":
            out.append(f"{k} belongs to the publisher worker (and to the API, which only shows what is missing)")
        elif said == "1":
            if not _present(env, "BN_ENV") or _canonical_env(env.get("BN_ENV")) not in DEPLOYED:
                out.append(f"{k}=1 is only for a staging or production server")
            if not _present(env, VAULT_KEY):
                out.append(f"{k}=1 needs {VAULT_KEY}")
            if k.startswith("BN_FACEBOOK") and not _present(env, PUBLISHER_KEYBOX):
                out.append(f"{k}=1 needs {PUBLISHER_KEYBOX}: the app at Meta is entered on the page Providers, never in the settings of this worker")
    publish = (env.get(PUBLISH_ENV) or "0").strip()
    if publish not in ("0", "1"):
        out.append(f"{PUBLISH_ENV} must be 0 or 1")
    elif publish == "1" and role != "publisher":
        out.append(f"{PUBLISH_ENV} belongs to the publisher worker (and to the API, which only shows what is missing)")
    elif publish == "1":
        if not _present(env, "BN_ENV") or _canonical_env(env.get("BN_ENV")) not in DEPLOYED:
            out.append(f"{PUBLISH_ENV}=1 is only for a staging or production server")
        if not _present(env, PUBLISHER_KEYBOX) and (gone := [k for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET") if not _present(env, k)]):
            out.append(f"{PUBLISH_ENV}=1 needs " + ", ".join(gone))
    if held := [k for k in names if k.upper().startswith("BN_CALLBACK_KEY_")]:
        out.append("the keys of reporting sources belong to the API alone: " + ", ".join(held))
    for name, owner in ((KEYBOX, "generation"), (PUBLISHER_KEYBOX, "publisher"), (WEB_KEYBOX, "web")):
        if role != owner and _present(env, name):
            out.append(f"{name} belongs to the {'API' if owner == 'web' else owner + ' worker'} alone")
        elif role == owner:
            out += _keybox_violations(role, env)
    if role == "publisher":
        cred = [k for k in cred if k not in PUBLISHER_CREDENTIALS]
        if (env.get(PUBLISHER_ENABLED_ENV) or "0").strip() != "1":
            out.append(f"the publisher worker is off by default: {PUBLISHER_ENABLED_ENV}=1 starts it (sandbox only)")
        if not _present(env, VAULT_KEY):
            out.append(f"the publisher worker needs {VAULT_KEY} (the existing key; never a new one)")
        if (env.get("BN_YOUTUBE_REAL_TRANSPORT") or "").strip().lower() in TRUTHY:
            out.append("BN_YOUTUBE_REAL_TRANSPORT must be off (real publishing is OFF)")
    if role == "research":
        if (env.get(RESEARCH_ENABLED_ENV) or "0").strip() != "1":
            out.append(f"the research worker is off by default: {RESEARCH_ENABLED_ENV}=1 starts it")
        if (env.get("BN_CONNECTOR_EGRESS_ENABLED") or "0").strip().lower() not in TRUTHY:
            out.append("the research worker needs BN_CONNECTOR_EGRESS_ENABLED=1 (every website still needs the approval of people)")
        held = [k for k in names if k in MEDIA_S3_CREDENTIALS + MEDIA_CLOUDINARY_CREDENTIALS]
        cred = sorted({*cred, *held})  # it reads what strangers wrote: not even the key of the media store
    if role == "generation":
        allowed = GENERATION_CREDENTIALS + (MEDIA_CLOUDINARY_CREDENTIALS if backend == "cloudinary" else ())
        cred = [k for k in cred if k not in allowed]
        if (env.get(GENERATION_ENABLED_ENV) or "0").strip() != "1":
            out.append(f"the generation worker is off by default: {GENERATION_ENABLED_ENV}=1 starts it")
        # on a server it may run before two people opened it: each order asks the database for their approval (PROPOSED ADR-0078)
        if not _present(env, "BN_ENV") or _canonical_env(env.get("BN_ENV")) not in ("development", *DEPLOYED):
            out.append("the generation worker runs only with BN_ENV=dev, on a development computer, or on a server")
        if (env.get("BN_PROVIDER_REAL_ENABLED") or "0").strip() != "1":
            out.append("the generation worker needs BN_PROVIDER_REAL_ENABLED=1 (every order still needs an "
                       "approval of people)")
        if not any(_present(env, k) for k in (*GENERATION_CREDENTIALS, KEYBOX)):
            out.append("the generation worker needs at least one of " + ", ".join(GENERATION_CREDENTIALS)
                       + f", or {KEYBOX} for the keys stored on the page Providers")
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


def role_queue(role: str, env: Mapping[str, str]) -> str:
    """The task queue ``role`` polls: ``BN_TEMPORAL_<ROLE>_QUEUE`` or the role default."""
    from brain_nexus.config.settings import load_worker_config

    wc = load_worker_config(env.get, for_api=False)
    return {"core": wc.core_queue, "media": wc.media_queue, "publisher": wc.publisher_queue,
            "generation": wc.generation_queue, "research": wc.research_queue}[role]


def _config_violations(env: Mapping[str, str]) -> list[str]:
    from brain_nexus.config.environment import ConfigError
    from brain_nexus.config.settings import load_worker_config

    try:
        load_worker_config(env.get, for_api=False)
    except ConfigError as e:
        return [str(e)]
    return []


def check_registration(role: str, workflow_names: list[str] | tuple[str, ...],
                       activity_names: list[str] | tuple[str, ...]) -> list[str]:
    """Deterministic role/registration guard. Media activities never on a core worker and vice versa."""
    if role not in ROLES:
        return [f"unknown role {role!r}"]
    others = sorted(r for r in ROLES if r != role)
    out: list[str] = []
    foreign_acts = [a for o in others for a in activity_names if a in ROLE_ACTIVITIES[o]]
    for o in others:
        if (theirs := sorted(a for a in activity_names if a in ROLE_ACTIVITIES[o])):
            out.append(f"the {role} worker must not register {o} activities: " + ", ".join(theirs))
    unknown_acts = sorted(a for a in activity_names if a not in ROLE_ACTIVITIES[role] and a not in foreign_acts)
    if unknown_acts:
        out.append(f"activities not allowlisted for the {role} role: " + ", ".join(unknown_acts))
    foreign_wf = [w for o in others for w in workflow_names if w in ROLES[o].workflows]
    for o in others:
        if (theirs := sorted(w for w in workflow_names if w in ROLES[o].workflows)):
            out.append(f"the {role} worker must not register {o} workflows: " + ", ".join(theirs))
    unknown_wf = sorted(w for w in workflow_names if w not in ROLES[role].workflows and w not in foreign_wf)
    if unknown_wf:
        out.append(f"workflows not allowlisted for the {role} role: " + ", ".join(unknown_wf))
    return out


def _names(workflows: list[Any], activities: list[Any]) -> tuple[list[str], list[str]]:
    from temporalio import activity as _a
    from temporalio import workflow as _w

    return ([_w._Definition.must_from_class(c).name for c in workflows],
            [_a._Definition.must_from_callable(f).name for f in activities])


def describe(role: str, env: Mapping[str, str]) -> dict[str, Any]:
    spec = ROLES.get(role)
    v = guard(role, env)
    queue = None
    if spec:
        from brain_nexus.config.environment import ConfigError

        try:
            queue = role_queue(role, env)
        except ConfigError:  # already reported in ``violations``
            queue = spec.queue
    return {"role": role, "queue": queue, "workflows": list(spec.workflows) if spec else [],
            "activities": sorted(ROLE_ACTIVITIES.get(role, ())),
            "needs_db": spec.needs_db if spec else None, "environment": _canonical_env(env.get("BN_ENV")),
            "allowed": not v, "violations": v, "synthetic": True, "publish": "BLOCKED"}


# ---- health endpoint (container HEALTHCHECK and the watchdog) ------------------------------------------------
STATES = ("starting", "polling", "draining", "stopped")


class _Health:
    """Worker health. ``/livez`` and ``/readyz``: 200 only while polling (unchanged home-lane-D contract, used by the
    container HEALTHCHECK); ``/status``: always 200 with the full snapshot (state starting|polling|draining|stopped,
    pid, identity, queue, limits). Optional JSON status file, atomically replaced on every state change, for the
    watchdog / operators. Names and numbers only."""

    def __init__(self, role: str, queue: str, *, status_file: str | None = None,
                 limits: dict[str, Any] | None = None):
        self.role, self.queue = role, queue
        self.state = "starting"
        self.polling = False  # back-compat alias of state == "polling"
        self.lock = threading.Lock()
        self.status_file = status_file
        self.identity = f"{role}:{os.getpid()}@{socket.gethostname()}"
        self.started_at = time.time()
        self.limits = dict(limits or {})
        self.health_port: int | None = None
        # Mission 39 lane I: Prometheus /metrics on the health port (internal networks only; no ids in labels).
        from brain_nexus.infra.metrics import Registry

        self.metrics = Registry()
        m = self.metrics
        self._m_state = m.gauge("bn_worker_state", "1 for the worker's current state", ("role", "state"))
        self._m_up = m.gauge("bn_worker_up", "1 while the worker polls its task queue", ("role", "queue"))
        self._m_inflight = m.gauge("bn_worker_activities_in_flight", "activities executing now (slots in use)",
                                   ("role", "queue"))
        self._m_slots = m.gauge("bn_worker_activity_slots", "configured activity slots", ("role", "queue"))
        self._m_done = m.counter("bn_worker_activities_total", "finished activities by result",
                                 ("role", "queue", "result"))
        m.gauge("bn_worker_start_time_seconds", "worker start (unix seconds)", ("role",)).set(self.started_at,
                                                                                              role=role)
        self._queues: set[str] = set()
        self.register_queue(queue, int(self.limits.get("max_concurrent_activities") or 0))
        self._export_state()
        self.write_status()

    def register_queue(self, queue: str, slots: int) -> None:
        """A task queue this process polls (core also polls ``<core>-scheduler`` with its own slots)."""
        with self.lock:
            self._queues.add(queue)
        self._m_slots.set(slots, role=self.role, queue=queue)
        self._m_inflight.add(0, role=self.role, queue=queue)

    def activity_started(self, queue: str) -> None:
        self._m_inflight.add(1, role=self.role, queue=queue)

    def activity_finished(self, queue: str, result: str) -> None:
        self._m_inflight.add(-1, role=self.role, queue=queue)
        self._m_done.inc(role=self.role, queue=queue, result=result)

    def _export_state(self) -> None:
        with self.lock:
            st, queues = self.state, sorted(self._queues)
        for s in STATES:
            self._m_state.set(1 if s == st else 0, role=self.role, state=s)
        for q in queues:
            self._m_up.set(1 if st == "polling" else 0, role=self.role, queue=q)

    def metrics_text(self) -> str:
        self._export_state()
        return self.metrics.render()

    def set_state(self, state: str) -> None:
        assert state in STATES
        with self.lock:
            self.state = state
            self.polling = state == "polling"
        self._export_state()
        self.write_status()
        import logging

        logging.getLogger("brain_nexus.worker").info(
            "worker state", extra={"event": "worker_state", "role": self.role, "queue": self.queue, "state": state})

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            st = self.state if not (self.polling and self.state == "starting") else "polling"
        return {"status": "ok" if st == "polling" else st, "state": st, "role": self.role, "queue": self.queue,
                "pid": os.getpid(), "identity": self.identity, "started_at": round(self.started_at, 3),
                "updated_at": round(time.time(), 3), "health_port": self.health_port, "limits": self.limits,
                "synthetic": True, "publish": "BLOCKED"}

    def write_status(self) -> None:
        if not self.status_file:
            return
        from pathlib import Path

        p = Path(self.status_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        try:  # best effort: a status file problem must never stop the worker
            tmp.write_text(json.dumps(self.snapshot(), sort_keys=True), encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            pass

    def body(self, path: str = "/livez") -> tuple[int, dict[str, Any]]:
        if path == "/status":
            return 200, self.snapshot()
        with self.lock:
            ok = self.polling
        return (200 if ok else 503), {"status": "ok" if ok else "starting", "role": self.role, "queue": self.queue}


def _serve_health(health: _Health, host: str, port: int) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/metrics":  # Mission 39 lane I
                from brain_nexus.infra.metrics import CONTENT_TYPE

                raw = health.metrics_text().encode()
                self.send_response(200)
                self.send_header("Content-Type", CONTENT_TYPE)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path not in ("/livez", "/readyz", "/status"):
                self.send_response(404)
                self.end_headers()
                return
            code, body = health.body(path)
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_a: Any) -> None:
            return

    srv = ThreadingHTTPServer((host, port), H)
    health.health_port = srv.server_address[1]  # port 0 = ephemeral (tests); recorded in the status file
    health.write_status()
    threading.Thread(target=srv.serve_forever, name="worker-health", daemon=True).start()
    return srv


# ---- workers ---------------------------------------------------------------------------------------------------
def _refuse_privileged_db_role(db: Any, role: str = "core") -> None:
    from sqlalchemy import text

    with db.engine.connect() as conn:
        row = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).first()
    if row is None or row[0] or row[1]:
        raise WorkerRefused([f"the {role} worker's database role must be neither superuser nor BYPASSRLS "
                             "(forced RLS must apply)"])
    from brain_nexus.infra import tables_version

    if (why := tables_version.problem(db)) is not None:  # Mission 48 (R3.13)
        raise WorkerRefused([f"{why}: migrate first, or restore the backup that belongs to this release"])


def tls_config(env: Mapping[str, str]):
    """mTLS to the Temporal frontend from files (paths only; the files are written by the secret manager).
    Returns None when no TLS file is configured (refused in production). Mission 39 lane I: validated by the shared
    loader (``config.temporal_tls``): partial configuration raises ``ConfigError``; in staging/production every file
    must exist with the expected PEM block and a private key that is not group/world readable."""
    from brain_nexus.config.temporal_tls import load_temporal_tls

    t = load_temporal_tls(env, _canonical_env(env.get("BN_ENV")))
    return t.tls_config() if t is not None else None


async def _connect(env: Mapping[str, str]):
    from temporalio.client import Client

    target = env.get("BN_TEMPORAL_TARGET") or "127.0.0.1:7233"
    namespace = env.get("BN_TEMPORAL_NAMESPACE") or "brain-nexus-dev"
    tls = tls_config(env)
    return await Client.connect(target, namespace=namespace, tls=tls if tls is not None else False)


def worker_options(role: str, env: Mapping[str, str]) -> dict[str, Any]:
    """Bounded concurrency + graceful shutdown + identity, from the settings layer (``load_worker_config``)."""
    from datetime import timedelta

    from brain_nexus.config.settings import load_worker_config

    wc = load_worker_config(env.get, for_api=False)
    return {"max_concurrent_activities": wc.max_concurrent_activities,
            "max_concurrent_workflow_tasks": wc.max_concurrent_workflow_tasks,
            "graceful_shutdown_timeout": timedelta(seconds=wc.graceful_shutdown_s),
            "identity": f"{role}:{os.getpid()}@{socket.gethostname()}"}


def _make_worker(role: str, client: Any, executor: ThreadPoolExecutor, workflows: list[Any], activities: list[Any],
                 env: Mapping[str, str], *, task_queue: str | None = None, **overrides: Any) -> Any:
    from temporalio.worker import Worker

    v = check_registration(role, *_names(workflows, activities))
    if v:
        raise WorkerRefused(v)
    return Worker(client, task_queue=task_queue or role_queue(role, env), workflows=workflows, activities=activities,
                  activity_executor=executor, **{**worker_options(role, env), **overrides})


def slot_interceptor(health: Any, queue: str) -> Any:
    """Temporal activity interceptor counting in-flight activities (slots in use) per queue for ``/metrics``."""
    from temporalio.worker import ActivityInboundInterceptor, Interceptor

    class _Inbound(ActivityInboundInterceptor):
        async def execute_activity(self, input: Any) -> Any:  # noqa: A002 - SDK signature
            health.activity_started(queue)
            result = "failed"
            try:
                out = await super().execute_activity(input)
                result = "completed"
                return out
            except asyncio.CancelledError:
                result = "cancelled"
                raise
            finally:
                health.activity_finished(queue, result)

    class _Slots(Interceptor):
        def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:  # noqa: A002
            return _Inbound(next)

    return _Slots()


def scheduler_fire_slots(env: Mapping[str, str]) -> int:
    from brain_nexus.config.settings import load_worker_config

    return load_worker_config(env.get, for_api=False).max_scheduler_fires


def _build_workers(role: str, client: Any, executor: ThreadPoolExecutor,
                   env: Mapping[str, str] | None = None, *, health: Any = None) -> list[Any]:
    env = os.environ if env is None else env

    def _ix(queue: str) -> dict[str, Any]:  # Mission 39 lane I: slot metrics when a health/metrics endpoint exists
        return {"interceptors": [slot_interceptor(health, queue)]} if health is not None else {}

    if role == "media":
        # media_job_execute binds the local-only flag in its own thread; the process-wide flag is set by _run
        # (the dedicated worker process), never here, so an in-process build cannot change the API's dispatch.
        from brain_nexus.workflows.media_activities import media_job_execute, media_render_clip
        from brain_nexus.workflows.media_worker import MediaProbeWorkflow, media_worker_capabilities

        return [_make_worker(role, client, executor, [MediaProbeWorkflow],
                             [media_worker_capabilities, media_render_clip, media_job_execute], env,
                             **_ix(role_queue(role, env)))]
    if role == "publisher":  # Mission 44
        from brain_nexus.config.settings import load_settings
        from brain_nexus.infra.db import Database
        from brain_nexus.publishing.engine import factory
        from brain_nexus.workflows.publication import PublicationActivities, PublicationWorkflow

        settings = load_settings()
        db = Database(settings.app_dsn())
        _refuse_privileged_db_role(db, role)
        if sends_here(env):
            from brain_nexus.publishing.youtube.transport import this_is_the_worker

            this_is_the_worker()  # Mission 47: this program, and no other, may start an upload or a post
        from brain_nexus.connectors import app_secrets

        app_secrets.install(app_secrets.AppSecrets(db, settings, "publisher", env))  # Mission 47: before anything reads the app of a platform
        services = factory.build_services(db, settings)
        acts = PublicationActivities(services)
        w = _make_worker(role, client, executor, [PublicationWorkflow],
                         [acts.publication_attempt, acts.publication_reconcile], env, **_ix(role_queue(role, env)))
        w._bn_services = services
        return [w]
    if role == "generation":  # Mission 44
        from brain_nexus.config.settings import load_settings
        from brain_nexus.infra.db import Database
        from brain_nexus.workflows.automation.temporal_schedules import AutomationSchedulerActivities
        from brain_nexus.workflows.generation import GenerationActivities, GenerationRunWorkflow

        db = Database(load_settings().app_dsn())
        _refuse_privileged_db_role(db, role)
        from brain_nexus.core import compliance_notices

        compliance_notices.install(db)  # Mission 47: the notices in force
        w = _make_worker(role, client, executor, [GenerationRunWorkflow],
                         [GenerationActivities(AutomationSchedulerActivities()).execute], env, **_ix(role_queue(role, env)))
        w._bn_db = db
        return [w]
    if role == "research":  # Mission 48
        from brain_nexus.config.settings import load_settings
        from brain_nexus.infra.db import Database
        from brain_nexus.workflows.company_research import CompanyResearchActivities, CompanyResearchPassWorkflow
        from brain_nexus.workflows.feed_collection import FeedActivities, FeedCollectionWorkflow

        db = Database(load_settings().app_dsn())
        _refuse_privileged_db_role(db, role)
        read, feeds = CompanyResearchActivities(lambda: db), FeedActivities(lambda: db)
        w = _make_worker(role, client, executor, [CompanyResearchPassWorkflow, FeedCollectionWorkflow],
                         [read.due, read.waiting, read.batch, feeds.feed_collect], env, **_ix(role_queue(role, env)))
        w._bn_db = db
        return [w]
    # core: same factories the API uses (one task queue, every core workflow's core-side activities).
    from brain_nexus.agents.central_brain.service import CentralBrain
    from brain_nexus.config.settings import load_settings
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.infra.db import Database
    from brain_nexus.workflows.activities import ContentActivities
    from brain_nexus.workflows.central_brain import BrainActivities, CentralBrainWorkflow
    from brain_nexus.workflows.content_task import ContentTaskWorkflow
    from brain_nexus.workflows.distributed import DistributedRenderWorkflow, core_accept_render, core_plan_render
    from brain_nexus.workflows.automation.temporal_schedules import (AutomationScheduleWorkflow,
                                                                     AutomationSchedulerActivities, APPROVALS_QUEUE_SUFFIX,
                                                                     scheduler_queue_for)
    from brain_nexus.workflows.automation.runs import AutomationRunActivities, AutomationRunWorkflow  # Mission 43
    from brain_nexus.workflows.media_job import MediaJobCore, MediaJobWorkflow
    from brain_nexus.workflows.automation.schedule_reconcile import (ScheduleReconcileActivities,
                                                                     ScheduleReconcileWorkflow)
    from brain_nexus.workflows.research_schedules import (ResearchCollectionScheduleWorkflow,
                                                          ResearchSchedulerActivities)
    from brain_nexus.workflows.knowledge_schedules import (KnowledgeCollectionScheduleWorkflow,  # Mission 41 LD
                                                           KnowledgeSchedulerActivities)

    from brain_nexus.workflows.guardian_schedule import (GuardianActivities, GuardianChecksWorkflow,  # Mission 45
                                                         GuardianEndingsWorkflow)

    settings = load_settings()
    db = Database(settings.app_dsn())
    _refuse_privileged_db_role(db)
    from brain_nexus.core import compliance_notices

    compliance_notices.install(db)  # Mission 47: the notices in force
    acts = ContentActivities(ProviderGateway(db, settings))
    brain = BrainActivities(CentralBrain(db, settings))
    sched = AutomationSchedulerActivities()  # builds its in-process app lazily (no bearer token is ever accepted)
    from brain_nexus.core.notifications import register_escalation_hook

    register_escalation_hook()  # Mission 38 lane E: escalations raised in this worker notify the client too
    core = _make_worker(role, client, executor,
                        [ContentTaskWorkflow, CentralBrainWorkflow, DistributedRenderWorkflow,
                         AutomationScheduleWorkflow, MediaJobWorkflow,
                         ScheduleReconcileWorkflow, ResearchCollectionScheduleWorkflow,
                         KnowledgeCollectionScheduleWorkflow,  # Mission 41 Lane D
                         AutomationRunWorkflow,  # Mission 43
                         GuardianChecksWorkflow, GuardianEndingsWorkflow],  # Mission 45
                        [acts.reserve_spend, acts.generate_draft, acts.request_approval,
                         brain.cb_prepare, brain.cb_execute_step, brain.cb_finalize,
                         core_plan_render, core_accept_render,
                         MediaJobCore(db).core_media_job_finalize, ScheduleReconcileActivities().reconcile], env, **_ix(role_queue(role, env)))
    # Mission 38: the scheduler fire activity on its own queue, slots and threads (see scheduler_queue_for). A fire
    # blocks while its run's activities execute on the core worker above, so it must never consume their slots.
    fires = scheduler_fire_slots(env)
    sched_ex = ThreadPoolExecutor(max_workers=fires, thread_name_prefix="bn-core-scheduler")
    sq = scheduler_queue_for(role_queue(role, env))
    if health is not None:
        health.register_queue(sq, fires)
    research = ResearchSchedulerActivities(lambda: db)  # Mission 40 recovery PA: scheduled research collection
    knowledge = KnowledgeSchedulerActivities(lambda: db)  # Mission 41 Lane D: scheduled knowledge collection
    event_runs = AutomationRunActivities(sched)  # Mission 43: event runs and retries, on the same host
    scheduler = _make_worker(role, client, sched_ex, [], [sched.fire, research.fire, knowledge.fire,
                                                          event_runs.execute, event_runs.queue_event,
                                                          event_runs.continue_decided, event_runs.execute_production], env,
                             task_queue=sq, max_concurrent_activities=fires,
                             identity=f"{role}-scheduler:{os.getpid()}@{socket.gethostname()}", **_ix(sq))
    # Mission 45 (T09): what follows a decision, and the Guardian checks, have their own slots: long runs cannot take them.
    aq = role_queue(role, env) + APPROVALS_QUEUE_SUFFIX
    if health is not None:
        health.register_queue(aq, APPROVAL_SLOTS)
    after_ex = ThreadPoolExecutor(max_workers=APPROVAL_SLOTS, thread_name_prefix="bn-core-approvals")
    guardian = GuardianActivities(lambda: db)
    after = _make_worker(role, client, after_ex, [], [event_runs.continue_decided, guardian.guardian_checks, guardian.guardian_endings],
                         env, task_queue=aq, max_concurrent_activities=APPROVAL_SLOTS,
                         identity=f"{role}-approvals:{os.getpid()}@{socket.gethostname()}", **_ix(aq))
    core._bn_db = db
    scheduler._bn_own_executor = sched_ex  # shut down with the worker (_all / _run)
    after._bn_own_executor = after_ex
    return [core, scheduler, after]


def _install_signals(loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> list[str]:
    """SIGTERM/SIGINT (+ SIGBREAK on Windows, i.e. CTRL_BREAK_EVENT) -> graceful stop. Returns the names installed."""
    names = ["SIGTERM", "SIGINT"] + (["SIGBREAK"] if hasattr(signal, "SIGBREAK") else [])
    done: list[str] = []
    for n in names:
        sig = getattr(signal, n)
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows: no loop signal handlers
            try:
                signal.signal(sig, lambda *_a: loop.call_soon_threadsafe(stop.set))
            except (OSError, ValueError):  # not the main thread / unsupported on this host
                continue
        done.append(n)
    return done


def load_generation_settings(environ: Any, root: Any = None) -> list[str]:
    """Take the provider keys and the voice settings of the root .env into this process: the names above, nothing else, and
    a value that is already set wins. Returns the names. The other keys of the file stay out of the worker."""
    from brain_nexus.config.environment import REPO_ROOT, ROOT_ENV_FILE, parse_env_file

    if (environ.get(GENERATION_ENABLED_ENV) or "0").strip() != "1" or _canonical_env(environ.get("BN_ENV")) != "development":
        return []
    names = GENERATION_CREDENTIALS + GENERATION_SETTINGS
    if (environ.get("BN_MEDIA_STORE_BACKEND") or "").strip().lower() == "cloudinary":
        names += MEDIA_CLOUDINARY_CREDENTIALS
    values = parse_env_file((root or REPO_ROOT) / ROOT_ENV_FILE)
    taken = [k for k in names if values.get(k) and not environ.get(k)]
    environ.update({k: values[k] for k in taken})
    return taken


async def _run(role: str, env: Mapping[str, str], health: _Health, stop: asyncio.Event | None = None) -> None:
    client = await _connect(env)
    stop = stop or asyncio.Event()
    _install_signals(asyncio.get_running_loop(), stop)
    opts = worker_options(role, env)
    if role == "media":
        from brain_nexus.media.render import remote

        remote.set_process_local_only()  # Mission 38 lane B: renders in this process run locally, never dispatch
    with ThreadPoolExecutor(max_workers=opts["max_concurrent_activities"],
                            thread_name_prefix=f"bn-{role}-activity") as ex:
        workers = _build_workers(role, client, ex, env, health=health)
        pulse_stop = threading.Event()  # Mission 43: live confirmation of the media workers' upload grants
        if role == "core":
            from brain_nexus.media.cloudinary_ops import start_pulse

            start_pulse(getattr(workers[0], "_bn_db", None), env, pulse_stop)
            from brain_nexus.agents.central_brain.production_b9c_handover import start_relay

            start_relay(getattr(workers[0], "_bn_db", None), pulse_stop, env.get)  # Mission 44: queued production runs
            from brain_nexus.workflows.guardian_schedule import ensure

            workers[0]._bn_guardian = asyncio.create_task(ensure(client, role_queue(role, env)))  # Mission 45
            from brain_nexus.config.settings import load_settings
            from brain_nexus.memory.feed_work import start_feed_loop
            from brain_nexus.sandbox.knowledge_collectors import handed_over

            if not handed_over(env.get):  # Mission 48: with collection on, the worker that may read a link takes in all fed knowledge
                start_feed_loop(getattr(workers[0], "_bn_db", None), load_settings(), pulse_stop, env.get)  # Mission 45: fed knowledge
            from brain_nexus.core.commercial.client_messages import start_interface_loop

            start_interface_loop(getattr(workers[0], "_bn_db", None), load_settings(), pulse_stop, env.get)  # Mission 45: off by default
        if role == "publisher":
            from brain_nexus.publishing.engine.receipts import start_receipt_loop

            start_receipt_loop(workers[0]._bn_services, pulse_stop, env.get)  # Mission 44: unknown outcomes
            from brain_nexus.publishing.engine.due import start_figures_loop, start_upload_loop

            start_upload_loop(workers[0]._bn_services, pulse_stop, env.get)  # Mission 47: does nothing unless uploads are open
            start_figures_loop(workers[0]._bn_services, pulse_stop, env.get)
        if role == "research":  # Mission 48
            from brain_nexus.config.settings import load_settings
            from brain_nexus.memory.feed_work import start_feed_loop
            from brain_nexus.workflows.company_research import ensure as ensure_research

            slots = max(1, opts["max_concurrent_activities"] - 1)  # one stays free for the short looks of a pass
            workers[0]._bn_research = asyncio.create_task(ensure_research(client, role_queue(role, env), slots))
            start_feed_loop(getattr(workers[0], "_bn_db", None), load_settings(), pulse_stop, env.get)
        if role == "generation":
            from brain_nexus.config.settings import load_settings
            from brain_nexus.connectors import app_secrets, keyring
            from brain_nexus.media.account_reading import start_loop

            app_secrets.install(app_secrets.AppSecrets(getattr(workers[0], "_bn_db", None), load_settings(), "generation", env))  # the keys of the media store
            await asyncio.to_thread(keyring.start, getattr(workers[0], "_bn_db", None), load_settings(), env, pulse_stop)  # PROPOSED ADR-0085
            start_loop(getattr(workers[0], "_bn_db", None), load_settings(), env, pulse_stop)  # a server only (PROPOSED ADR-0078)
            from brain_nexus.core.release_ai_reviews import start_loop as start_release_reviews

            start_release_reviews(getattr(workers[0], "_bn_db", None), load_settings(), pulse_stop)  # Mission 47: a server only
            from brain_nexus.intelligence.by_model import start_loop as start_company_reading

            start_company_reading(getattr(workers[0], "_bn_db", None), load_settings(), pulse_stop)  # Mission 48: ordered by a person, a server only
        runs = [asyncio.create_task(w.run()) for w in workers]
        health.set_state("polling")
        stopper = asyncio.create_task(stop.wait())
        await asyncio.wait([stopper, *runs], return_when=asyncio.FIRST_COMPLETED)
        # Graceful shutdown: stop polling, let in-flight activities finish within graceful_shutdown_timeout, then
        # cancel them (Temporal retries an activity whose heartbeat/start-to-close lapses on another worker).
        health.set_state("draining")
        await asyncio.gather(*(w.shutdown() for w in workers), return_exceptions=True)
        await asyncio.gather(*runs, return_exceptions=True)
        stopper.cancel()
        pulse_stop.set()
        _shutdown_own_executors(workers)
    health.set_state("stopped")


class _all:
    def __init__(self, workers: list[Any]):
        self.workers = workers

    async def __aenter__(self) -> None:
        for w in self.workers:
            await w.__aenter__()

    async def __aexit__(self, *exc: Any) -> None:
        for w in reversed(self.workers):
            await w.__aexit__(*exc)
        _shutdown_own_executors(self.workers)


def _shutdown_own_executors(workers: list[Any]) -> None:
    for w in workers:
        ex = getattr(w, "_bn_own_executor", None)
        if ex is not None:
            ex.shutdown(wait=False, cancel_futures=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m brain_nexus.workflows.worker_main")
    ap.add_argument("command", choices=["check", "run"])
    ap.add_argument("--role", required=True, choices=sorted(ROLES))
    ap.add_argument("--health-host", default="127.0.0.1")
    ap.add_argument("--health-port", type=int, default=8091, help="0 = ephemeral (recorded in the status file)")
    ap.add_argument("--status-file", default=None, help="JSON status file (default: BN_WORKER_STATUS_FILE)")
    a = ap.parse_args(argv)
    env: Mapping[str, str] = os.environ
    if a.role == "generation":
        load_generation_settings(os.environ)
    if a.command == "run" and ROLES[a.role].needs_db:
        # The core worker uses the application's settings layer (development may read the root .env file).
        from brain_nexus.config.environment import bootstrap_environment

        bootstrap_environment()
    else:
        from brain_nexus.config.settings import refuse_external_tracing

        refuse_external_tracing(env.get)
    if a.command == "run":
        # Mission 39 lane I (M38 gap): workers log through the same JSON formatter and redaction as the API.
        from brain_nexus.config.logs import configure_logging

        configure_logging(env, service=f"worker-{a.role}")
    info = describe(a.role, env)
    if a.command == "check":
        print(json.dumps(info, indent=2))
        return 0 if info["allowed"] else 3
    if not info["allowed"]:
        print(json.dumps(info, indent=2), file=sys.stderr)
        import logging

        logging.getLogger("brain_nexus.worker").error(
            "worker refused by the role guard", extra={"event": "worker_refused", "role": a.role,
                                                       "count": len(info["violations"])})
        raise WorkerRefused(info["violations"])
    if a.role == "generation":
        from brain_nexus.config import generation_worker

        generation_worker.this_is_the_worker()  # the one program that may hold the real switch on a server
    opts = worker_options(a.role, env)
    health = _Health(a.role, role_queue(a.role, env), status_file=a.status_file or env.get("BN_WORKER_STATUS_FILE"),
                     limits={"max_concurrent_activities": opts["max_concurrent_activities"],
                             "max_concurrent_workflow_tasks": opts["max_concurrent_workflow_tasks"],
                             "graceful_shutdown_s": opts["graceful_shutdown_timeout"].total_seconds()})
    srv = _serve_health(health, a.health_host, a.health_port)
    try:
        asyncio.run(_run(a.role, env, health))
    finally:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
