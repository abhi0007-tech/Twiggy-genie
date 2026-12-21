import os

import pytest

from backend.config import Settings


def pytest_addoption(parser):
    parser.addoption(
        "--run-neon",
        action="store_true",
        help="Run development Neon tests: SELECT 1 and constraint writes inside rollback transactions.",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "neon: opt-in development Neon tests; constraint writes are rolled back")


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
