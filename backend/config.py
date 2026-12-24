from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr | None = None
    jwt_secret: SecretStr | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    mcp_server_url: str = "http://127.0.0.1:8000/mcp"
    mcp_allowed_hosts: list[str] = ["localhost:*", "127.0.0.1:*"]
    mcp_allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    frontend_url: str = "http://localhost:5173"
    app_env: str = "development"
    check_opening_hours: bool = False
    # Seconds between SSE comment heartbeats on /api/chat/stream while Genie works.
    chat_stream_heartbeat_seconds: float = Field(default=15.0, gt=0)

    # Retain the original comma-separated CORS override for existing setups.
    cors_origins: str | None = None

    @property
    def frontend_origins(self) -> list[str]:
        if self.cors_origins is not None:
            return [
                origin.strip()
                for origin in self.cors_origins.split(",")
                if origin.strip()
            ]
        origin = self.frontend_url.rstrip("/")
        if origin == "http://localhost:5173":
            return [origin, "http://127.0.0.1:5173"]
        return [origin]
