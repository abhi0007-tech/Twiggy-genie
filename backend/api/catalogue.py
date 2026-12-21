from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from backend.auth import get_auth_settings, get_current_user
from backend.config import Settings
from backend.database import get_db
from backend.models import User
from backend.schemas.catalogue import MenuQuery, MenuResponse, SearchFilters, SearchResponse
from backend.services import catalogue


router = APIRouter(prefix="/api/restaurants", tags=["catalogue"])


@router.get("/search", response_model=SearchResponse)
def search_restaurants(
    filters: Annotated[SearchFilters, Query()],
    user: User = Depends(get_current_user), session: Session = Depends(get_db),
    settings: Settings = Depends(get_auth_settings),
) -> SearchResponse:
    return catalogue.search_restaurants(session, user.id, filters, settings)


@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
def get_menu(
    restaurant_id: Annotated[str, Path(min_length=1, max_length=32)],
    query: Annotated[MenuQuery, Query()],
    user: User = Depends(get_current_user), session: Session = Depends(get_db),
    settings: Settings = Depends(get_auth_settings),
) -> MenuResponse:
    return catalogue.get_menu(session, user.id, restaurant_id, settings, query.address_id)
