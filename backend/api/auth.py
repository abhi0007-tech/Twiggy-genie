from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import ACCESS_TOKEN_TTL, create_access_token, get_auth_settings, hash_password, verify_password
from backend.config import Settings
from backend.database import get_db
from backend.models import User
from backend.schemas.auth import AuthTokens, Credentials, Registration, UserRead


router = APIRouter(prefix="/api/auth", tags=["auth"])


def token_response(user: User, settings: Settings) -> AuthTokens:
    return AuthTokens(access_token=create_access_token(user.id, settings),
                      expires_in=int(ACCESS_TOKEN_TTL.total_seconds()), user=UserRead.model_validate(user))


@router.post("/register", status_code=201, response_model=AuthTokens)
def register(
    credentials: Registration,
    settings: Settings = Depends(get_auth_settings),
    session: Session = Depends(get_db),
) -> AuthTokens:
    existing = session.scalar(select(User.id).where(func.lower(User.email) == credentials.email))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email is already registered.")
    user = User(email=credentials.email, password_hash=hash_password(credentials.password.get_secret_value()))
    try:
        session.add(user)
        session.flush()
        response = token_response(user, settings)
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Email is already registered.") from None
    return response


@router.post("/login", response_model=AuthTokens)
def login(
    credentials: Credentials,
    settings: Settings = Depends(get_auth_settings),
    session: Session = Depends(get_db),
) -> AuthTokens:
    user = session.scalar(select(User).where(func.lower(User.email) == credentials.email))
    valid = verify_password(credentials.password.get_secret_value(), user.password_hash if user else None)
    if not valid or user is None:
        raise HTTPException(status_code=401, detail="Incorrect email or password.",
                            headers={"WWW-Authenticate": "Bearer"})
    return token_response(user, settings)
