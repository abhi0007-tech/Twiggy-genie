import pytest
from fastapi.testclient import TestClient

from backend.config import Settings


@pytest.fixture
def app():
    # Import after the isolation fixture has disabled the real root .env.
    from backend.main import create_app

    return create_app(Settings(_env_file=None))


def test_health(app):
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "http://127.0.0.1:5173"]
)
def test_local_frontend_cors(app, origin):
    with TestClient(app) as client:
        response = client.options(
            "/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_unlisted_origin_is_not_allowed(app):
    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": "https://example.com"})

    assert "access-control-allow-origin" not in response.headers


def test_app_starts_without_database_or_llm_configuration(app):
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "healthy"}
    assert app.state.settings.database_url is None
    assert app.state.settings.llm_provider is None
    assert app.state.settings.llm_model is None
    assert app.state.settings.llm_api_key is None


def test_frontend_setting_configures_cors(monkeypatch):
    from backend.main import create_app

    monkeypatch.setenv("FRONTEND_URL", "http://localhost:4173")
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:4173"})
        old_origin = client.get("/health", headers={"Origin": "http://localhost:5173"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:4173"
    assert "access-control-allow-origin" not in old_origin.headers
