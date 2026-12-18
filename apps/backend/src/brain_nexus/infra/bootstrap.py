"""Database lifecycle for the two targets in ``config.settings`` (PROTOTYPE).

* ``init_database``  — NON-destructive. Creates whatever is missing (roles, database, extension,
  grants) and never drops or changes existing objects or passwords. Used for the persistent
  sandbox (``bn_sandbox_dev``) and is safe to run on every start.
* ``recreate_database`` / ``teardown`` — DESTRUCTIVE, test target only. They run only when
  ``assert_disposable_cluster`` passes: non-persistent target, ``BN_TEST_PG_DISPOSABLE=1`` (set by
  ``./dev.sh test backend`` for its throwaway container) and no protected database present on the
  cluster. Running pytest against the dev stack therefore fails closed instead of dropping data.
* ``reset_database`` — DESTRUCTIVE reset of the persistent sandbox. Needs the database name as an
  explicit confirmation twice (argument and ``BN_SANDBOX_RESET_CONFIRMED``); ``./dev.sh sandbox reset``
  asks interactively and takes a backup first.

Roles are cluster-global; each target has its own pair, with CONNECT only on its own database.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
from psycopg import sql

from brain_nexus.config.settings import PERSISTENT_MARKER, PROTECTED_DATABASES, Settings

BACKEND_ROOT = Path(__file__).resolve().parents[3]


class DestructiveOperationRefused(RuntimeError):
    """A drop/recreate/reset was blocked by a safety guard. Nothing was changed."""


def _admin_conn(settings: Settings, db: str) -> psycopg.Connection:
    if not settings.pg_admin_user or not settings.pg_admin_password:
        raise RuntimeError("Postgres admin credentials unavailable")
    return psycopg.connect(
        host=settings.pg_host,
        port=settings.pg_port,
        user=settings.pg_admin_user,
        password=settings.pg_admin_password,
        dbname=db,
        autocommit=True,
    )


def _maint_db(settings: Settings) -> str:
    return settings.pg_admin_db or "postgres"


def _role_exists(cur: psycopg.Cursor, role: str) -> bool:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    return cur.fetchone() is not None


def _db_exists(cur: psycopg.Cursor, name: str) -> bool:
    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
    return cur.fetchone() is not None


ROLE_ATTRS = " NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT"


def _ensure_role(cur: psycopg.Cursor, role: str, login: bool) -> None:
    attrs = ("LOGIN" if login else "NOLOGIN") + ROLE_ATTRS
    stmt = "CREATE ROLE {} " if not _role_exists(cur, role) else "ALTER ROLE {} "
    cur.execute(sql.SQL(stmt + attrs).format(sql.Identifier(role)))


def protected_databases_present(cur: psycopg.Cursor) -> list[str]:
    """Databases on this cluster that destructive code must never run next to."""
    cur.execute(
        "SELECT datname FROM pg_database d WHERE datname = ANY(%s)"
        " OR coalesce(shobj_description(d.oid, 'pg_database'), '') LIKE %s ORDER BY 1",
        (sorted(PROTECTED_DATABASES), PERSISTENT_MARKER + "%"),
    )
    return [r[0] for r in cur.fetchall()]


def assert_disposable_cluster(settings: Settings) -> None:
    """Fail closed unless this is a throwaway cluster holding only disposable test data."""
    target = settings.db
    if target.persistent or target.name in PROTECTED_DATABASES:
        raise DestructiveOperationRefused(f"{target.name} is a persistent database; tests never drop it")
    if os.environ.get("BN_TEST_PG_DISPOSABLE") != "1":
        raise DestructiveOperationRefused(
            "destructive test setup needs a throwaway Postgres: run `./dev.sh test backend` "
            "(it starts one and sets BN_TEST_PG_DISPOSABLE=1). Never run pytest against the dev stack."
        )
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        present = protected_databases_present(cur)
    if present:
        raise DestructiveOperationRefused(
            f"cluster {settings.pg_host}:{settings.pg_port} holds persistent database(s) {present}; "
            "refusing destructive test setup on it"
        )


def _create_db_and_grants(cur: psycopg.Cursor, settings: Settings) -> None:
    t = settings.db
    cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(t.name)))
    cur.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(t.name)))
    cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(t.name), sql.Identifier(t.app_role)))
    if t.persistent:
        cur.execute(
            sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                sql.Identifier(t.name),
                sql.Literal(f"{PERSISTENT_MARKER} BRAIN NEXUS development sandbox; never dropped by tests"),
            )
        )


def _schema_setup(settings: Settings) -> None:
    t = settings.db
    with _admin_conn(settings, t.name) as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(sql.Identifier(t.owner_role)))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(t.app_role)))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")


def recreate_database(settings: Settings, app_password: str) -> None:
    """DESTRUCTIVE (test target only): drop + create the test database and reset its app password."""
    assert_disposable_cluster(settings)
    t = settings.db
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(t.name)))
        _ensure_role(cur, t.owner_role, login=False)
        _ensure_role(cur, t.app_role, login=True)
        cur.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(t.app_role), sql.Literal(app_password)))
        _create_db_and_grants(cur, settings)
    _schema_setup(settings)


def init_database(settings: Settings, app_password: str | None) -> dict[str, bool]:
    """NON-destructive: create missing roles/database/grants. Existing objects and passwords are kept."""
    t = settings.db
    created = {"owner_role": False, "app_role": False, "database": False}
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        if not _role_exists(cur, t.owner_role):
            _ensure_role(cur, t.owner_role, login=False)
            created["owner_role"] = True
        if not _role_exists(cur, t.app_role):
            if not app_password:
                raise RuntimeError(f"role {t.app_role} is missing and no app password was supplied")
            _ensure_role(cur, t.app_role, login=True)
            cur.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(t.app_role), sql.Literal(app_password)))
            created["app_role"] = True
        if not _db_exists(cur, t.name):
            _create_db_and_grants(cur, settings)
            created["database"] = True
    _schema_setup(settings)
    if t.persistent:  # dev cluster: app roles may connect only to their own database
        harden_cluster(settings)
    return created


def harden_cluster(settings: Settings) -> list[str]:
    """NON-destructive: remove PostgreSQL's default CONNECT-for-PUBLIC on the shared databases
    (postgres, template1, the compose admin DB) so application roles can reach only the database
    they were granted. Superusers are unaffected. Undo: GRANT CONNECT ON DATABASE <db> TO PUBLIC."""
    names = sorted({"postgres", "template1", _maint_db(settings)})
    done = []
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        for name in names:
            if _db_exists(cur, name):
                cur.execute(sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
                done.append(name)
    return done


def database_exists(settings: Settings) -> bool:
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        return _db_exists(cur, settings.db.name)


def reset_database(settings: Settings, confirm: str | None) -> None:
    """DESTRUCTIVE reset of the persistent sandbox. Roles and passwords are kept; data is lost."""
    t = settings.db
    if not t.persistent:
        raise DestructiveOperationRefused("reset is only for the persistent sandbox; tests recreate their own DB")
    if confirm != t.name or os.environ.get("BN_SANDBOX_RESET_CONFIRMED") != t.name:
        raise DestructiveOperationRefused(
            f"reset of {t.name} needs explicit confirmation: use `./dev.sh sandbox reset` and type the name"
        )
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(t.name)))
        _create_db_and_grants(cur, settings)
    _schema_setup(settings)


def migrate(settings: Settings) -> None:
    """Alembic upgrade to head (idempotent; never drops data). Targets settings.db only."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    command.upgrade(cfg, "head")


def current_revision(settings: Settings) -> str | None:
    with _admin_conn(settings, settings.db.name) as conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.alembic_version') IS NOT NULL")
        if not cur.fetchone()[0]:
            return None
        cur.execute("SELECT version_num FROM alembic_version")
        row = cur.fetchone()
        return row[0] if row else None


def teardown(settings: Settings) -> None:
    """DESTRUCTIVE (test target only): drop the test database and its roles."""
    assert_disposable_cluster(settings)
    t = settings.db
    with _admin_conn(settings, _maint_db(settings)) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(t.name)))
        for role in (t.app_role, t.owner_role):
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
