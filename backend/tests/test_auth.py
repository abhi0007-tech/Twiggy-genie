from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi import Depends
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.auth import (
    ACCESS_TOKEN_TTL, AuthenticationConfigurationError,
    get_current_user, resolve_current_user, verify_password,
)
from backend.config import Settings
from backend.database import get_db
from backend.models import User
from backend.schemas.auth import UserRead
from backend.tests.test_neon_constraints import schema_engine  # noqa: F401


PASSWORD = "Synthetic password for tests only"


@contextmanager
def auth_context(connection):
    from backend.main import create_app

    settings = Settings(_env_file=None, app_env="test", jwt_secret=token_urlsafe(48))
    with Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
        app = create_app(settings)

        def override_db():
            yield session

        app.dependency_overrides[get_db] = override_db

        # This route belongs to this test app only; no extra product endpoint.
        @app.get("/_test/user", response_model=UserRead)
        def current_user(user: User = Depends(get_current_user)):
            return user

        with TestClient(app) as client:
            yield client, session, settings


@pytest.fixture
def auth_client():
    # A new in-memory database has no existing data. Only the reused User table
    # is created here; application startup never creates a schema.
    engine = create_engine("sqlite://", poolclass=StaticPool, hide_parameters=True,
                           connect_args={"check_same_thread": False})
    User.__table__.create(engine)
    try:
        with engine.connect() as connection:
            outer = connection.begin()
            # SQLite's legacy driver otherwise commits released savepoints.
            connection.exec_driver_sql("BEGIN")
            try:
                with auth_context(connection) as context:
                    yield context
            finally:
                outer.rollback()
            assert connection.scalar(select(func.count()).select_from(User)) == 0
    finally:
        engine.dispose()


def register(client, email=None):
    email = email or f"test-{uuid4().hex}@example.com"
    response = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    return email, response.json()


def assert_no_password_material(response, stored_hash=None):
    text = response.text
    exposed = PASSWORD in text or "password_hash" in text or "$argon2" in text
    if stored_hash:
        exposed = exposed or stored_hash in text
    assert not exposed


def test_register_hashes_password_and_issues_expiring_jwt(auth_client, caplog):
    client, session, settings = auth_client
    email, result = register(client)
    user = session.get(User, UUID(result["user"]["id"]))
    assert user.email == email
    is_argon2 = bool(user.password_hash) and user.password_hash.startswith("$argon2id$")
    assert is_argon2
    valid_password = verify_password(PASSWORD, user.password_hash)
    assert valid_password
    assert set(result["user"]) == {"id", "email"}
    assert result["token_type"] == "bearer"
    assert result["expires_in"] == 1800
    claims = jwt.decode(result["access_token"], settings.jwt_secret.get_secret_value(), algorithms=["HS256"])
    assert claims["sub"] == str(user.id)
    assert claims["exp"] - claims["iat"] == int(ACCESS_TOKEN_TTL.total_seconds())
    exposed = PASSWORD in caplog.text or user.password_hash in caplog.text or "$argon2" in json.dumps(result)
    assert not exposed


def test_login_and_shared_current_user(auth_client):
    client, session, settings = auth_client
    email, registered = register(client)
    response = client.post("/api/auth/login", json={"email": email.upper(), "password": PASSWORD})
    assert response.status_code == 200
    result = response.json()
    assert_no_password_material(response)
    assert result["user"] == registered["user"]
    token = result["access_token"]
    direct = resolve_current_user(token, session, settings)
    response = client.get("/_test/user", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["id"] == str(direct.id)
    assert_no_password_material(response, direct.password_hash)


def test_wrong_password_and_unknown_email_have_same_safe_error(auth_client, caplog):
    client, session, _ = auth_client
    email, registered = register(client)
    bad_password = client.post("/api/auth/login", json={"email": email, "password": "wrong"})
    unknown = client.post("/api/auth/login", json={"email": f"missing-{uuid4().hex}@example.com", "password": "wrong"})
    assert bad_password.status_code == unknown.status_code == 401
    assert bad_password.json() == unknown.json()
    assert bad_password.headers["www-authenticate"] == "Bearer"
    user = session.get(User, UUID(registered["user"]["id"]))
    assert_no_password_material(bad_password, user.password_hash)
    exposed = user.password_hash in caplog.text or PASSWORD in caplog.text
    assert not exposed


def test_duplicate_email_is_case_insensitive(auth_client):
    client, session, _ = auth_client
    email, _ = register(client)
    response = client.post("/api/auth/register", json={"email": email.upper(), "password": PASSWORD})
    assert response.status_code == 409
    assert_no_password_material(response)
    assert session.scalar(select(func.count()).select_from(User)) == 1


def test_duplicate_race_uses_database_constraint_and_session_recovers(auth_client, monkeypatch):
    client, session, _ = auth_client
    email, _ = register(client)
    with monkeypatch.context() as patch:
        patch.setattr(session, "scalar", lambda statement: None)
        response = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 409
    assert_no_password_material(response)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200


@pytest.mark.parametrize("header", [None, "Bearer", "Basic synthetic", "Bearer not-a-token"])
def test_missing_or_malformed_tokens_are_rejected(auth_client, header):
    client, _, _ = auth_client
    response = client.get("/_test/user", headers={"Authorization": header} if header else {})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert_no_password_material(response)


@pytest.mark.parametrize("kind", ["expired", "tampered", "missing-expiry", "unknown-user", "invalid-subject"])
def test_invalid_tokens_are_rejected(auth_client, kind):
    client, _, settings = auth_client
    _, registered = register(client)
    now = datetime.now(timezone.utc)
    claims = {"sub": registered["user"]["id"], "iat": now, "exp": now + ACCESS_TOKEN_TTL}
    if kind == "expired":
        claims.update(iat=now - timedelta(hours=2), exp=now - timedelta(hours=1))
    elif kind == "missing-expiry":
        del claims["exp"]
    elif kind == "unknown-user":
        claims["sub"] = str(uuid4())
    elif kind == "invalid-subject":
        claims["sub"] = "not-a-uuid"
    token = jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm="HS256")
    if kind == "tampered":
        body, signature = token.rsplit(".", 1)
        token = body + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
    response = client.get("/_test/user", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert_no_password_material(response)


@pytest.mark.parametrize("body", [
    {"email": "not-an-email", "password": PASSWORD},
    {"email": "test@example.com", "password": "Tiny!"},
    {"email": "test@example.com", "password": PASSWORD, "password_hash": "synthetic-sensitive-marker"},
    {"password": PASSWORD},
])
def test_invalid_registration_does_not_echo_sensitive_input(auth_client, body):
    client, _, _ = auth_client
    response = client.post("/api/auth/register", json=body)
    assert response.status_code == 422
    sensitive_values = [PASSWORD, "Tiny!", "synthetic-sensitive-marker"]
    exposed = any(value in response.text for value in sensitive_values)
    assert not exposed
    assert all("input" not in error and "ctx" not in error for error in response.json()["detail"])


@pytest.mark.parametrize("environment", ["production", "prod"])
@pytest.mark.parametrize("secret", [None, "", "too-short"])
def test_production_refuses_missing_or_short_jwt_secret(environment, secret):
    from backend.main import create_app

    settings = Settings(_env_file=None, app_env=environment, jwt_secret=secret)
    with pytest.raises(AuthenticationConfigurationError, match="JWT_SECRET must contain at least 32 bytes"):
        create_app(settings)


def test_production_starts_without_connecting_to_database_or_llm():
    from backend.main import create_app

    app = create_app(Settings(_env_file=None, app_env="production", jwt_secret=token_urlsafe(48),
                              database_url="postgresql://synthetic@database.invalid/test?sslmode=require"))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


def test_development_health_works_but_unconfigured_auth_returns_503():
    from backend.main import create_app

    app = create_app(Settings(_env_file=None))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        response = client.post("/api/auth/login", json={"email": "test@example.com", "password": PASSWORD})
    assert response.status_code == 503
    assert_no_password_material(response)


def test_frontend_can_preflight_registration(auth_client):
    client, _, _ = auth_client
    response = client.options("/api/auth/register", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Content-Type, Authorization",
    })
    assert response.status_code == 200
    assert "POST" in response.headers["access-control-allow-methods"]


def test_token_identity_cannot_be_replaced_by_query_argument(auth_client):
    client, _, _ = auth_client
    _, first = register(client)
    _, second = register(client)
    response = client.get("/_test/user", params={"user_id": second["user"]["id"]},
                          headers={"Authorization": f"Bearer {first['access_token']}"})
    assert response.json()["id"] == first["user"]["id"]


@pytest.mark.neon
def test_neon_auth_flow_rolls_back_committed_requests(schema_engine):
    email = f"auth-{uuid4().hex}@example.com"
    with schema_engine.connect() as connection:
        outer = connection.begin()
        try:
            with auth_context(connection) as (client, session, settings):
                _, registered = register(client, email)
                user_id = UUID(registered["user"]["id"])
                response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
                assert response.status_code == 200
                user = resolve_current_user(response.json()["access_token"], session, settings)
                assert user.id == user_id
                assert_no_password_material(response, user.password_hash)
                assert client.post("/api/auth/login", json={"email": email, "password": "wrong"}).status_code == 401
                assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD}).status_code == 409
                assert client.get("/_test/user").status_code == 401
        finally:
            outer.rollback()
        # No cleanup DELETE: the outer rollback must undo even route commits.
        assert connection.scalar(select(User.id).where(User.email == email)) is None
