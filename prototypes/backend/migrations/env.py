"""Alembic env (PROTOTYPE): targets ONLY bn_proto_test; runs DDL as the non-superuser owner role."""

from alembic import context
from sqlalchemy import create_engine, text

from brain_nexus.config.settings import OWNER_ROLE, TEST_DB_NAME, load_settings


def run_migrations_online() -> None:
    settings = load_settings()
    engine = create_engine(settings.admin_dsn(TEST_DB_NAME), future=True)
    with engine.connect() as connection:
        db = connection.execute(text("SELECT current_database()")).scalar_one()
        if db != TEST_DB_NAME:
            raise RuntimeError(f"refusing to migrate {db!r}")
        connection.execute(text(f"SET ROLE {OWNER_ROLE}"))
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("offline mode not supported in the prototype")
run_migrations_online()
