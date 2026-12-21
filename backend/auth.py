from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.database import get_db
from backend.models import User


ACCESS_TOKEN_TTL = timedelta(minutes=30)
JWT_ALGORITHM = "HS256"
_password_hasher = PasswordHasher()
# Missing users still pay the password verification cost. No stored credential.
_dummy_hash = _password_hasher.hash(token_urlsafe(32))
_bearer = HTTPBearer(auto_error=False)


class AuthenticationConfigurationError(RuntimeError):
    pass


def signing_key(settings: Settings) -> str:
    key = settings.jwt_secret.get_secret_value() if settings.jwt_secret is not None else ""
    if not key.strip() or len(key.encode("utf-8")) < 32:
        raise AuthenticationConfigurationError("JWT_SECRET must contain at least 32 bytes for authentication.")
    return key


def get_auth_settings(request: Request) -> Settings:
    settings = request.app.state.settings
    try:
        signing_key(settings)
    except AuthenticationConfigurationError:
        raise HTTPException(status_code=503, detail="Authentication is not configured.") from None
    return settings


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        matched = _password_hasher.verify(password_hash or _dummy_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    return bool(password_hash) and matched


def create_access_token(user_id: UUID, settings: Settings, *, lifetime: timedelta = ACCESS_TOKEN_TTL) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + lifetime},
        signing_key(settings), algorithm=JWT_ALGORITHM,
    )


def unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Invalid or expired bearer token.",
                         headers={"WWW-Authenticate": "Bearer"})


def resolve_current_user(token: str, session: Session, settings: Settings) -> User:
    """Shared token-to-user resolver for REST and MCP callers."""
    key = signing_key(settings)
    try:
        payload = jwt.decode(token, key, algorithms=[JWT_ALGORITHM], options={"require": ["sub", "iat", "exp"]})
        user_id = UUID(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise unauthorized() from None
    user = session.get(User, user_id)
    if user is None:
        raise unauthorized()
    return user


def require_bearer_token(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    return credentials.credentials


def get_current_user(
    token: str = Depends(require_bearer_token),
    settings: Settings = Depends(get_auth_settings),
    session: Session = Depends(get_db),
) -> User:
    return resolve_current_user(token, session, settings)
