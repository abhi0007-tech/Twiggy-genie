from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.api.profile import address_values, no_query_parameters
from backend.auth import create_access_token, get_auth_settings
from backend.config import Settings
from backend.database import get_db
from backend.models import Address, User, UserProfile
from backend.schemas.eval import EvalTokenRequest, EvalTokenResponse
from backend.schemas.profile import AddressWrite


EVAL_TOKEN_TTL = timedelta(days=7)
router = APIRouter(prefix="/api/eval", tags=["eval"], dependencies=[Depends(no_query_parameters)])


@router.post("/token", response_model=EvalTokenResponse)
def eval_token(
    data: EvalTokenRequest,
    settings: Settings = Depends(get_auth_settings),
    session: Session = Depends(get_db),
) -> EvalTokenResponse:
    try:
        coordinates = address_values(AddressWrite(city=data.city), session)
        user = User()
        session.add(user)
        session.flush()
        session.add_all([
            UserProfile(user_id=user.id, diet=data.diet, allergens=data.allergens, default_budget=data.budget),
            Address(user_id=user.id, **coordinates),
        ])
        session.flush()
        response = EvalTokenResponse(token=create_access_token(user.id, settings, lifetime=EVAL_TOKEN_TTL))
        session.commit()
    except Exception:
        session.rollback()
        raise
    return response
