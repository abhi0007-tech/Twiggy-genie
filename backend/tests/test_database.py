import traceback
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from backend import database
from backend.config import Settings
from backend.database import Base, DatabaseConfigurationError, get_database_url


def test_driver_conversion_preserves_tls_and_encoded_credentials():
    settings = Settings(
        _env_file=None,
        database_url="postgresql://synthetic:p%40ss@localhost:5432/example?sslmode=require&channel_binding=require",
    )

    url = get_database_url(settings)

    assert url.drivername == "postgresql+psycopg"
    assert url.password == "p@ss"
    assert url.query == {"sslmode": "require", "channel_binding": "require"}


def test_explicit_psycopg_driver_is_preserved():
    settings = Settings(_env_file=None, database_url="postgresql+psycopg://synthetic@localhost/example")
    assert get_database_url(settings).drivername == "postgresql+psycopg"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_missing_database_url_has_clear_error(value):
    with pytest.raises(DatabaseConfigurationError, match="DATABASE_URL is missing"):
        get_database_url(Settings(_env_file=None, database_url=value))


@pytest.mark.parametrize(
    "value",
    [
        "synthetic-private-value",
        "sqlite:///synthetic-private-value",
        "postgresql://user:synthetic-private-value@localhost:not-a-port/db",
        "postgresql://user:synthetic-private-value@localhost:70000/db",
        "postgresql://user:synthetic-private-value@localhost/",
        "postgresql://user:synthetic-private-value@/db",
        "postgresql+asyncpg://user:synthetic-private-value@localhost/db",
    ],
)
def test_invalid_database_urls_do_not_leak_credentials(value):
    try:
        get_database_url(Settings(_env_file=None, database_url=value))
    except DatabaseConfigurationError:
        message = traceback.format_exc()
    else:
        pytest.fail("Invalid database URL was accepted")

    assert "DATABASE_URL is invalid" in message
    assert "synthetic-private-value" not in message
    assert value not in message


def test_engine_is_synchronous_lazy_and_uses_pre_ping(monkeypatch):
    create_engine = Mock(wraps=database.create_engine)
    monkeypatch.setattr(database, "create_engine", create_engine)
    settings = Settings(_env_file=None, database_url="postgresql://synthetic@localhost/example?sslmode=require")

    engine = database.create_database_engine(settings)
    try:
        assert isinstance(engine, Engine)
        assert engine.dialect.driver == "psycopg"
        assert engine.url.query["sslmode"] == "require"
        assert engine.pool.checkedout() == 0
        assert create_engine.call_args.kwargs["pool_pre_ping"] is True
        assert create_engine.call_args.kwargs["hide_parameters"] is True
    finally:
        engine.dispose()


def test_engine_configuration_errors_are_sanitized(monkeypatch):
    monkeypatch.setattr(database, "create_engine", Mock(side_effect=ArgumentError("synthetic-private-value")))
    settings = Settings(_env_file=None, database_url="postgresql://synthetic@localhost/example")
    try:
        database.create_database_engine(settings)
    except DatabaseConfigurationError:
        message = traceback.format_exc()
    else:
        pytest.fail("Engine configuration error was not raised")
    assert "DATABASE_URL could not configure" in message
    assert "synthetic-private-value" not in message


def test_session_factory_uses_shared_engine(monkeypatch):
    engine = database.create_database_engine(
        Settings(_env_file=None, database_url="postgresql://synthetic@localhost/example")
    )
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.get_session_factory.cache_clear()
    try:
        factory = database.get_session_factory()
        assert database.get_session_factory() is factory
        with factory() as session:
            assert isinstance(session, Session)
            assert session.get_bind() is engine
            assert session.autoflush is False
    finally:
        database.get_session_factory.cache_clear()
        engine.dispose()


@pytest.mark.parametrize("handler_fails", [False, True])
def test_session_dependency_always_closes(monkeypatch, handler_fails):
    session = Mock(spec=Session)
    factory = Mock(return_value=session)
    monkeypatch.setattr(database, "get_session_factory", lambda: factory)
    dependency = database.get_db()

    assert next(dependency) is session
    if handler_fails:
        with pytest.raises(RuntimeError, match="synthetic handler failure"):
            dependency.throw(RuntimeError("synthetic handler failure"))
    else:
        with pytest.raises(StopIteration):
            next(dependency)

    session.close.assert_called_once()
    session.commit.assert_not_called()


def test_startup_does_not_connect_or_create_tables(monkeypatch):
    from backend.main import create_app

    create_engine = Mock(side_effect=AssertionError("Startup attempted to configure a database"))
    create_tables = Mock(side_effect=AssertionError("Startup attempted to create tables"))
    monkeypatch.setattr(database, "create_engine", create_engine)
    monkeypatch.setattr(Base.metadata, "create_all", create_tables)
    settings = Settings(_env_file=None, database_url="postgresql://synthetic@localhost/example")
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200

    create_engine.assert_not_called()
    create_tables.assert_not_called()
    # Metadata may contain registered models, but startup must never execute DDL.
