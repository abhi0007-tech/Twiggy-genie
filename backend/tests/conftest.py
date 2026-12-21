import os

import pytest

from backend.config import Settings


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch):
    """Keep every test independent of the developer's environment and .env."""
    field_names = set(Settings.model_fields)
    for name in list(os.environ):
        if name.lower() in field_names:
            monkeypatch.delenv(name)
    # This runs before tests import backend.main and construct its default app.
    monkeypatch.setitem(Settings.model_config, "env_file", None)
