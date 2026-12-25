"""Time-of-day dish suggestions for the signed-in user. No model is involved.

The meal bucket comes from India local time. Each bucket maps to restaurant cuisines
(the dataset has no meal or category field). Breakfast only suggests South Indian
dishes whose names are breakfast items. Diet, allergen, city and open-restaurant
rules are the catalogue service's, as in search. In this endpoint only, opening hours
are always checked, whatever CHECK_OPENING_HOURS says.

Weather (when known) only reorders that same filtered list: dishes from the
weather's preferred cuisines come first, and the label changes, if at least three
of them make the final picks. It never adds a dish the rules above leave out.
"""
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from backend.config import Settings
from backend.models import Address, Dish, Restaurant, UserProfile
from backend.schemas.catalogue import SearchDishRead
from backend.schemas.suggestions import SuggestionsResponse, WeatherRead
from backend.services.catalogue import (
    RESTAURANT_FIELDS, dish_read, restaurant_is_open, restaurant_read, user_context,
)
from backend.services.mealtime import india_now, meal_bucket
from backend.services.weather import Weather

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
WEATHER_CUISINES = {
    "rain": frozenset({"Street Food", "Chinese", "North Indian", "Biryani"}),
    "hot": frozenset({"Desserts", "Healthy", "South Indian"}),
    "cold": frozenset({"North Indian", "Biryani", "Chinese"}),
}
WEATHER_LABELS = {"rain": "Rainy day picks", "hot": "Hot day picks", "cold": "Cool weather picks"}
MIN_WEATHER_MATCHES = 3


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
         settings: Settings, now: datetime, prefer: frozenset[str] = frozenset()) -> list[SearchDishRead]:
    """Keep dishes that fit the bucket and pass the catalogue rules, best rated first.
    Dishes from `prefer` cuisines (weather) come before the rest."""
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
    candidates.sort(key=lambda item: (item.restaurant.cuisine not in prefer, -item.restaurant.rating,
                                      item.name.casefold(), item.id))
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
                   now: datetime | None = None,
                   weather_for: Callable[[str], Weather | None] | None = None) -> SuggestionsResponse:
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
    dishes = pick(rows, bucket, profile, address, settings, now)
    text = f"Picks for {label.lower()}"
    weather = None
    if weather_for is not None:
        try:
            weather = weather_for(address.city)
        except Exception:  # Weather is optional; without it the time-based picks stand.
            weather = None
    preferred = WEATHER_CUISINES.get(weather.condition) if weather else None
    if preferred:
        reordered = pick(rows, bucket, profile, address, settings, now, prefer=preferred)
        if sum(item.restaurant.cuisine in preferred for item in reordered) >= MIN_WEATHER_MATCHES:
            dishes, text = reordered, WEATHER_LABELS[weather.condition]
    return SuggestionsResponse(
        bucket=bucket, label=text, dishes=dishes,
        weather=WeatherRead(condition=weather.condition, temp_c=weather.temp_c) if weather else None)
