import os
import time

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.pool import Pool

from backend.config import Settings
from backend.database import create_database_engine, get_database_url


def pytest_addoption(parser):
    parser.addoption(
        "--run-neon",
        action="store_true",
        help="Run development Neon tests: SELECT 1 and constraint writes inside rollback transactions.",
    )
    parser.addoption("--db-stats", action="store_true",
                     help="Count real database connections opened by the tests and report the peak.")


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch, request):
    """Isolate local tests; only explicitly requested Neon tests use real settings."""
    if request.node.get_closest_marker("neon") is not None:
        if not request.config.getoption("--run-neon"):
            pytest.skip("Use --run-neon for opt-in development database tests.")
        return

    field_names = set(Settings.model_fields)
    for name in list(os.environ):
        if name.lower() in field_names:
            monkeypatch.delenv(name)
    # This runs before tests import backend.main and construct its default app.
    monkeypatch.setitem(Settings.model_config, "env_file", None)


# One engine for the whole test session: one TLS connect to Neon instead of one per
# test file, a small pool, liveness checks on checkout (pool_pre_ping) and disposal
# at the end. Every test still owns an outer transaction that is rolled back.
TEST_POOL = {"pool_size": 2, "max_overflow": 0, "pool_timeout": 30}
CONNECT_ATTEMPTS = 3


@pytest.fixture(scope="session")
def schema_engine(request):
    if not request.config.getoption("--run-neon"):
        pytest.skip("Use --run-neon for development database constraint tests.")
    from backend.tests.test_schema import EXPECTED_TABLES

    engine = None
    failure = None
    try:
        settings = Settings()
        if settings.app_env != "development":
            failure = "Constraint tests require APP_ENV=development."
        elif not get_database_url(settings).host.lower().endswith(".neon.tech"):
            failure = "Constraint tests require a Neon hostname. Connection details are hidden."
        else:
            engine = create_database_engine(settings, **TEST_POOL)
            for attempt in range(1, CONNECT_ATTEMPTS + 1):
                try:
                    with engine.connect() as connection:
                        if not EXPECTED_TABLES.issubset(inspect(connection).get_table_names()):
                            failure = "Apply the reviewed initial migration before running constraint tests."
                    break
                except Exception:
                    if attempt == CONNECT_ATTEMPTS:
                        raise
                    time.sleep(2 * attempt)  # Neon may be waking from auto-suspend.
    except Exception:
        failure = "Cannot connect to the development database; connection details are hidden."
    if failure:
        if engine is not None:
            engine.dispose()
        pytest.fail(failure, pytrace=False)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db(schema_engine):
    # Every test owns an outer transaction. Even successful writes are rolled back.
    with schema_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


class ConnectionStats:
    """Counts DBAPI connections across every engine/pool in the process."""

    def __init__(self):
        self.open = self.peak_open = self.opened = 0
        self.checked_out = self.peak_checked_out = 0

    def connected(self, *_):
        self.opened += 1
        self.open += 1
        self.peak_open = max(self.peak_open, self.open)

    def closed(self, *_):
        self.open -= 1

    def checkout(self, *_):
        self.checked_out += 1
        self.peak_checked_out = max(self.peak_checked_out, self.checked_out)

    def checkin(self, *_):
        self.checked_out -= 1


def pytest_configure(config):
    config.addinivalue_line("markers", "neon: opt-in development Neon tests; constraint writes are rolled back")
    if config.getoption("--db-stats", default=False):
        stats = config._db_stats = ConnectionStats()
        event.listen(Pool, "connect", stats.connected)
        event.listen(Pool, "close", stats.closed)
        event.listen(Pool, "close_detached", stats.closed)
        event.listen(Pool, "checkout", stats.checkout)
        event.listen(Pool, "checkin", stats.checkin)


def pytest_terminal_summary(terminalreporter, config):
    stats = getattr(config, "_db_stats", None)
    if stats is not None:
        terminalreporter.write_line(
            f"Database connections: peak open {stats.peak_open}, peak checked out {stats.peak_checked_out}, "
            f"opened in total {stats.opened}, still open at end {stats.open}.")
