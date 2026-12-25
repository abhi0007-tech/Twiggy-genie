from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.auth import get_auth_settings, get_current_user
from backend.config import Settings
from backend.database import get_db
from backend.models import User
from backend.schemas.suggestions import SuggestionsResponse
from backend.services.suggestions import suggest_dishes
from backend.services.weather import weather_source


router = APIRouter(tags=["catalogue"])


def suggestion_clock() -> datetime:
    """The current time. A dependency so tests can fix the clock."""
    return datetime.now(timezone.utc)


def suggestion_weather():
    """The weather lookup. A dependency so tests never reach the network."""
    return weather_source


@router.get("/api/suggestions", response_model=SuggestionsResponse)
def get_suggestions(
    user: User = Depends(get_current_user), session: Session = Depends(get_db),
    settings: Settings = Depends(get_auth_settings), now: datetime = Depends(suggestion_clock),
    weather=Depends(suggestion_weather),
) -> SuggestionsResponse:
    return suggest_dishes(session, user.id, settings, now=now, weather_for=weather)
