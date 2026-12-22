from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import Settings


class DatabaseConfigurationError(RuntimeError):
    """A configuration error whose message contains no connection credentials."""


class Base(DeclarativeBase):
    pass


def get_database_url(settings: Settings) -> URL:
    if settings.database_url is None or not settings.database_url.get_secret_value().strip():
        raise DatabaseConfigurationError(
            "DATABASE_URL is missing. Set it in the root .env or environment before using the database."
        )

    try:
        url = make_url(settings.database_url.get_secret_value().strip())
        if (
            url.drivername not in {"postgresql", "postgresql+psycopg"}
            or not url.username
            or not url.host
            or not url.database
            or (url.port is not None and not 1 <= url.port <= 65535)
        ):
            raise ValueError
        # URL.set preserves sslmode and every other connection query parameter.
        return url.set(drivername="postgresql+psycopg")
    except (ArgumentError, TypeError, ValueError):
        raise DatabaseConfigurationError(
            "DATABASE_URL is invalid. Use postgresql:// or postgresql+psycopg:// "
            "with a username, host, database, and valid port. Connection details are hidden."
        ) from None


def create_database_engine(settings: Settings, **pool_options) -> Engine:
    """Build the engine. `pool_options` (e.g. pool_size) are for tests; the app passes none."""
    url = get_database_url(settings)
    try:
        return create_engine(
            url,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={"connect_timeout": 10},
            **pool_options,
        )
    except (ArgumentError, TypeError, ValueError):
        raise DatabaseConfigurationError(
            "DATABASE_URL could not configure the PostgreSQL engine. Connection details are hidden."
        ) from None


@lru_cache
def get_engine() -> Engine:
    """Create the shared engine on first database use, without opening a connection."""
    return create_database_engine(Settings())


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: yield one session and always close it; never auto-commit."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
