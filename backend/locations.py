from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Restaurant


def get_city_default_coordinates(session: Session) -> dict[str, tuple[Decimal, Decimal]]:
    """Average every restaurant in each city, including closed restaurants."""
    rows = session.execute(
        select(Restaurant.city, func.avg(Restaurant.lat), func.avg(Restaurant.lng))
        .group_by(Restaurant.city)
        .order_by(Restaurant.city)
    )
    return {city: (lat, lng) for city, lat, lng in rows}
