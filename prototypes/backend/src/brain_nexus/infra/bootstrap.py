"""Create/drop ONLY the prototype database ``bn_proto_test`` and its roles.

Roles are cluster-global in PostgreSQL; they are prefixed ``bn_proto_`` and only receive
CONNECT on ``bn_proto_test``. ``teardown`` drops the database and both roles. Nothing else
on the running compose stack is touched.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg import sql

from brain_nexus.config.settings import APP_ROLE, OWNER_ROLE, TEST_DB_NAME, Settings

BACKEND_ROOT = Path(__file__).resolve().parents[3]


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


def _ensure_role(cur: psycopg.Cursor, role: str, login: bool) -> None:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    attrs = "LOGIN" if login else "NOLOGIN"
    stmt = "CREATE ROLE {} " if cur.fetchone() is None else "ALTER ROLE {} "
    cur.execute(
        sql.SQL(stmt + attrs + " NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT").format(
            sql.Identifier(role)
        )
    )


def recreate_database(settings: Settings, app_password: str) -> None:
    assert TEST_DB_NAME == "bn_proto_test"  # hard guard: never any other database
    maint_db = settings.pg_admin_db or "postgres"
    with _admin_conn(settings, maint_db) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DB_NAME)))
        _ensure_role(cur, OWNER_ROLE, login=False)
        _ensure_role(cur, APP_ROLE, login=True)
        cur.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(APP_ROLE), sql.Literal(app_password))
        )
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB_NAME)))
        cur.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(TEST_DB_NAME)))
        cur.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(TEST_DB_NAME), sql.Identifier(APP_ROLE)
            )
        )
    with _admin_conn(settings, TEST_DB_NAME) as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(sql.Identifier(OWNER_ROLE)))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(APP_ROLE)))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")


def migrate(settings: Settings) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    command.upgrade(cfg, "head")


def teardown(settings: Settings) -> None:
    maint_db = settings.pg_admin_db or "postgres"
    with _admin_conn(settings, maint_db) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DB_NAME)))
        for role in (APP_ROLE, OWNER_ROLE):
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
