from alembic import context

from backend.config import Settings
from backend.database import Base, create_database_engine, get_database_url
from backend import models  # noqa: F401 -- register metadata without issuing SQL


target_metadata = Base.metadata


def migration_settings() -> Settings:
    return context.config.attributes.get("settings") or Settings()


def run_migrations_offline() -> None:
    context.configure(
        url=get_database_url(migration_settings()),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    settings = migration_settings()
    if settings.app_env != "development":
        raise RuntimeError("Online migrations require APP_ENV=development. No migration was applied.")
    existing_connection = context.config.attributes.get("connection")
    if existing_connection is not None:
        context.configure(connection=existing_connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
