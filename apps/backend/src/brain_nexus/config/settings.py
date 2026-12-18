"""Prototype settings. Secrets are never stored in the repo.

Local Postgres admin credentials are read at runtime from the compose ``.env``
(path from ``BN_COMPOSE_ENV_FILE``) or from the process environment. The
application role password, the audit HMAC key and the dev bearer tokens are
supplied via environment variables (tests generate ephemeral values in memory).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

# Monorepo layout: apps/backend/src/brain_nexus/config/settings.py -> repo root is parents[5].
REPO_ROOT = Path(__file__).resolve().parents[5]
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

ALLOWED_ENVS = {"dev", "test"}
DB_FOR_ENV = {"dev": SANDBOX_DB, "test": TEST_DB}


class SettingsError(RuntimeError):
    pass


def _read_env_file(path: str) -> dict[str, str]:
    p = Path(path)
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _pg(key: str, file_env: dict[str, str]) -> str | None:
    return os.environ.get(key) or file_env.get(key)


@dataclass(frozen=True)
class PlatformPolicy:
    """Publishing platform allowlist. Planning scope != live permission."""

    # Platform names verified in reference runtime/growth_v46.py `PLATFORMS`.
    known: frozenset[str] = frozenset(
        {"youtube", "whatsapp", "instagram", "facebook", "x", "telegram", "website", "google_seo"}
    )
    # Approved planning scope: 7 WhatsApp channels + 3 YouTube (current handoff); planning only.
    in_planning_scope: frozenset[str] = frozenset({"whatsapp", "youtube"})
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

    def admin_dsn(self, db: str | None = None) -> str:
        if not self.pg_admin_user or not self.pg_admin_password:
            raise SettingsError("Postgres admin credentials unavailable (compose .env or env vars)")
        return (
            f"postgresql+psycopg://{quote(self.pg_admin_user)}:{quote(self.pg_admin_password)}"
            f"@{self.pg_host}:{self.pg_port}/{quote(db or self.pg_admin_db or 'postgres')}"
        )

    def app_dsn(self) -> str:
        if not self.app_role_password:
            raise SettingsError("BN_PROTO_APP_PASSWORD not set (./dev.sh loads it from .local/sandbox.env)")
        return (
            f"postgresql+psycopg://{self.db.app_role}:{quote(self.app_role_password)}"
            f"@{self.pg_host}:{self.pg_port}/{self.db.name}"
        )


def load_settings() -> Settings:
    env = os.environ.get("BN_ENV", "dev")
    if env not in ALLOWED_ENVS:
        # Prototype is sandbox-only (T00 fallback: no live side effects).
        raise SettingsError(f"prototype refuses BN_ENV={env!r}; allowed: {sorted(ALLOWED_ENVS)}")
    if os.environ.get("BN_LIVE_PUBLISHING", "").lower() in {"1", "true", "on", "yes"}:
        raise SettingsError("live publishing cannot be enabled in the prototype")
    file_env = _read_env_file(os.environ.get("BN_COMPOSE_ENV_FILE", DEFAULT_COMPOSE_ENV))
    key_hex = os.environ.get("BN_PROTO_AUDIT_HMAC_KEY")
    key = bytes.fromhex(key_hex) if key_hex else None
    if key is not None and len(key) < 32:
        raise SettingsError("audit HMAC key must be >= 32 bytes")
    regulated = os.environ.get("BN_PROTO_REGULATED_PROPERTIES")
    return Settings(
        env=env,
        pg_host=os.environ.get("BN_PG_HOST", "127.0.0.1"),
        pg_port=int(_pg("POSTGRES_PORT", file_env) or 5432),
        pg_admin_user=_pg("POSTGRES_USER", file_env),
        pg_admin_password=_pg("POSTGRES_PASSWORD", file_env),
        pg_admin_db=_pg("POSTGRES_DB", file_env),
        db=DB_FOR_ENV[env],
        app_role_password=os.environ.get("BN_PROTO_APP_PASSWORD"),
        audit_hmac_key=key,
        audit_key_id=os.environ.get("BN_PROTO_AUDIT_KEY_ID", "dev-ephemeral"),
        synthetic_cap_microcredits=int(os.environ.get("BN_PROTO_SYNTHETIC_CAP", "1000000")),
        # ADR-0020 (PROPOSED): generic-trading, tradomo REGULATED; zeltafx fail-closed REGULATED.
        regulated_properties=frozenset(
            json.loads(regulated) if regulated else ["generic-trading", "tradomo", "zeltafx"]
        ),
        platforms=PlatformPolicy(),
        sandbox_state_file=os.environ.get("BN_SANDBOX_STATE_FILE") or None,
    )


TEMPORAL_TARGET = os.environ.get("BN_TEMPORAL_TARGET", "127.0.0.1:7233")
TEMPORAL_NAMESPACE = os.environ.get("BN_TEMPORAL_NAMESPACE", "brain-nexus-dev")
TASK_QUEUE_PREFIX = "proto-"
