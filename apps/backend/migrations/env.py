"""Alembic env (PROTOTYPE): targets ONLY the database selected by BN_ENV (dev -> bn_sandbox_dev,
test -> bn_proto_test); runs DDL as that target's non-superuser owner role. Upgrades never drop data."""

from alembic import context
from sqlalchemy import create_engine, text

from brain_nexus.config.settings import load_settings


def run_migrations_online() -> None:
    settings = load_settings()
    target = settings.db
    engine = create_engine(settings.admin_dsn(target.name), future=True)
    with engine.connect() as connection:
        db = connection.execute(text("SELECT current_database()")).scalar_one()
        if db != target.name:
            raise RuntimeError(f"refusing to migrate {db!r}")
        connection.execute(text(f'SET ROLE "{target.owner_role}"'))
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("offline mode not supported in the prototype")
run_migrations_online()
