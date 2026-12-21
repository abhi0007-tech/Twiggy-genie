from pathlib import Path

import pytest

from backend.config import ROOT_ENV_FILE, Settings


# Capture the real configured path before the fixture disables dotenv loading.
CONFIGURED_ENV_FILE = Settings.model_config["env_file"]

SECRET_FIELDS = (
    "database_url",
    "jwt_secret",
    "llm_api_key",
    "dev_mcp_token_1",
    "dev_mcp_token_2",
)


def test_defaults_do_not_supply_secrets_or_external_services():
    settings = Settings(_env_file=None)

    assert all(getattr(settings, name) is None for name in SECRET_FIELDS)
    assert settings.llm_provider is None
    assert settings.llm_model is None
    assert settings.app_env == "development"
    assert settings.frontend_url == "http://localhost:5173"
    assert settings.mcp_server_url == "http://127.0.0.1:8000/mcp"
    assert settings.mcp_allowed_hosts == ["localhost:*", "127.0.0.1:*"]


def test_root_env_path_is_absolute():
    assert CONFIGURED_ENV_FILE == ROOT_ENV_FILE
    assert ROOT_ENV_FILE == Path(__file__).resolve().parents[2] / ".env"
    assert ROOT_ENV_FILE.is_absolute()


def test_default_env_source_is_independent_of_working_directory(tmp_path, monkeypatch):
    # Substitute a temporary root so the developer's .env is never opened.
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=test\nFRONTEND_URL=http://localhost:4173\n", encoding="utf-8")
    elsewhere = tmp_path / "backend"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setitem(Settings.model_config, "env_file", env_file)

    settings = Settings()

    assert settings.app_env == "test"
    assert settings.frontend_url == "http://localhost:4173"


def test_environment_overrides_dotenv_and_dotenv_overrides_defaults(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=test\nLLM_MODEL=synthetic-file-model\n", encoding="utf-8")
    monkeypatch.setenv("APP_ENV", "staging")

    settings = Settings(_env_file=env_file)

    assert settings.app_env == "staging"
    assert settings.llm_model == "synthetic-file-model"


def test_environment_loads_requested_fields(monkeypatch):
    values = {
        "DATABASE_URL": "synthetic-database-url",
        "JWT_SECRET": "synthetic-jwt-secret",
        "LLM_PROVIDER": "synthetic-provider",
        "LLM_MODEL": "synthetic-model",
        "LLM_API_KEY": "synthetic-api-key",
        "MCP_SERVER_URL": "http://127.0.0.1:9000/mcp",
        "MCP_ALLOWED_HOSTS": '["localhost:9000"]',
        "MCP_ALLOWED_ORIGINS": '["http://localhost:4173"]',
        "DEV_MCP_TOKEN_1": "synthetic-token-one",
        "DEV_MCP_TOKEN_2": "synthetic-token-two",
        "FRONTEND_URL": "http://localhost:4173",
        "APP_ENV": "test",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)

    settings = Settings(_env_file=None)

    for name in SECRET_FIELDS:
        assert getattr(settings, name).get_secret_value() == values[name.upper()]
    assert settings.llm_provider == "synthetic-provider"
    assert settings.llm_model == "synthetic-model"
    assert settings.mcp_server_url == "http://127.0.0.1:9000/mcp"
    assert settings.mcp_allowed_hosts == ["localhost:9000"]
    assert settings.mcp_allowed_origins == ["http://localhost:4173"]
    assert settings.frontend_url == "http://localhost:4173"
    assert settings.app_env == "test"


def test_example_file_starts_with_empty_secrets():
    settings = Settings(_env_file=ROOT_ENV_FILE.with_name(".env.example"))

    assert all(getattr(settings, name) is None for name in SECRET_FIELDS)
    assert settings.llm_provider is None
    assert settings.llm_model is None
    assert settings.mcp_allowed_hosts == ["localhost:*", "127.0.0.1:*"]
    assert settings.mcp_allowed_origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


@pytest.mark.parametrize("field_name", SECRET_FIELDS)
def test_secrets_are_redacted(field_name):
    synthetic_value = "synthetic-test-value-only"
    settings = Settings(_env_file=None, **{field_name: synthetic_value})

    assert synthetic_value not in repr(settings)
    assert synthetic_value not in settings.model_dump_json()


def test_unknown_dotenv_values_do_not_block_startup(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("UNRELATED_SETTING=synthetic-value\n", encoding="utf-8")

    assert Settings(_env_file=env_file).app_env == "development"


def test_existing_cors_override_is_preserved(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:4173, http://127.0.0.1:4173")

    assert Settings(_env_file=None).frontend_origins == [
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]
