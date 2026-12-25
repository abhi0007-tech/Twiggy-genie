"""Time-of-day dish suggestions for the signed-in user. No model is involved.

The meal bucket comes from India local time. Each bucket maps to restaurant cuisines
(the dataset has no meal or category field). Breakfast only suggests South Indian
dishes whose names are breakfast items. Diet, allergen, city and open-restaurant
rules are the catalogue service's, as in search. In this endpoint only, opening hours
are always checked, whatever CHECK_OPENING_HOURS says.
"""
from collections.abc import Iterable
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from backend.config import Settings
from backend.models import Address, Dish, Restaurant, UserProfile
from backend.schemas.catalogue import SearchDishRead
from backend.schemas.suggestions import SuggestionsResponse
from backend.services.catalogue import (
    RESTAURANT_FIELDS, dish_read, restaurant_is_open, restaurant_read, user_context,
)
from backend.services.mealtime import india_now, meal_bucket

CUISINE_BUCKETS = {
    "South Indian": ("breakfast", "lunch", "dinner"),
    "North Indian": ("lunch", "dinner"),
    "Biryani": ("lunch", "dinner", "late_night"),
    "Seafood": ("lunch", "dinner"),
    "Chinese": ("lunch", "dinner", "late_night"),
    "Healthy": ("lunch",),
    "Street Food": ("snacks", "late_night"),
    "Desserts": ("snacks",),
}
# Only words that occur in the dataset's South Indian dish names.
BREAKFAST_KEYWORDS = ("idli", "dosa", "upma", "vada")
MAX_DISHES = 8
MAX_PER_RESTAURANT = 2


def bucket_cuisines(bucket: str) -> tuple[str, ...]:
    return tuple(cuisine for cuisine, buckets in CUISINE_BUCKETS.items() if bucket in buckets)


def fits_bucket(bucket: str, cuisine: str, dish_name: str) -> bool:
    if bucket not in CUISINE_BUCKETS.get(cuisine, ()):
        return False
    if bucket == "breakfast" and cuisine == "South Indian":
        name = dish_name.casefold()
        return any(keyword in name for keyword in BREAKFAST_KEYWORDS)
    return True


def pick(rows: Iterable[tuple[Dish, Restaurant]], bucket: str, profile: UserProfile, address: Address,
         settings: Settings, now: datetime) -> list[SearchDishRead]:
    """Keep dishes that fit the bucket and pass the catalogue rules, best rated first."""
    candidates = []
    for dish, restaurant in rows:
        if restaurant.city != address.city or not fits_bucket(bucket, restaurant.cuisine, dish.name):
            continue
        if not restaurant_is_open(restaurant.is_open, restaurant.open_hours, True, now):
            continue
        item = dish_read(dish, restaurant, profile, address, list(profile.allergens))
        if item.safety.status == "blocked":
            continue
        candidates.append(SearchDishRead(**item.model_dump(), restaurant=restaurant_read(restaurant, settings, now)))
    candidates.sort(key=lambda item: (-item.restaurant.rating, item.name.casefold(), item.id))
    picked, per_restaurant = [], {}
    for item in candidates:
        count = per_restaurant.get(item.restaurant.id, 0)
        if count == MAX_PER_RESTAURANT:
            continue
        per_restaurant[item.restaurant.id] = count + 1
        picked.append(item)
        if len(picked) == MAX_DISHES:
            break
    return picked


def suggest_dishes(session: Session, user_id: UUID, settings: Settings, *,
                   now: datetime | None = None) -> SuggestionsResponse:
    now = now or datetime.now(timezone.utc)
    bucket, label = meal_bucket(india_now(now))
    profile, address = user_context(session, user_id, None)
    rows = session.execute(
        select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .options(load_only(*RESTAURANT_FIELDS, raiseload=True))
        .where(Restaurant.city == address.city, Restaurant.is_open.is_(True),
               Restaurant.cuisine.in_(bucket_cuisines(bucket)))
        .order_by(Restaurant.id, Dish.id)
    ).all()
    return SuggestionsResponse(bucket=bucket, label=f"Picks for {label.lower()}",
                               dishes=pick(rows, bucket, profile, address, settings, now))
