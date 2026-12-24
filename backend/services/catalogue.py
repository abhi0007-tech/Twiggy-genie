from datetime import datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, load_only

from backend.config import Settings
from backend.guardrails import assess_dish
from backend.models import Address, Conversation, Dish, Restaurant, UserProfile
from backend.schemas.catalogue import (
    DishRead, MenuResponse, RestaurantRead, SearchDishRead, SearchFilters, SearchResponse,
)
from backend.services.delivery import delivery_minutes


INDIA_TIMEZONE = timezone(timedelta(hours=5, minutes=30))
# Descriptions are deliberately excluded from queries as well as response DTOs.
RESTAURANT_FIELDS = (Restaurant.id, Restaurant.name, Restaurant.city, Restaurant.cuisine,
                     Restaurant.rating, Restaurant.lat, Restaurant.lng, Restaurant.is_open, Restaurant.open_hours)


class CatalogueError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 404):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def restaurant_is_open(is_open: bool, open_hours: str, check_hours: bool,
                       now: datetime | None = None) -> bool:
    if not is_open:
        return False
    if not check_hours:
        return True
    try:
        start, end = (time.fromisoformat(value) for value in open_hours.split("-"))
    except ValueError:
        return False
    if start.tzinfo is not None or end.tzinfo is not None:
        return False
    current = (now or datetime.now(timezone.utc)).astimezone(INDIA_TIMEZONE).time()
    if start < end:
        return start <= current < end
    if start > end:
        return current >= start or current < end
    return False


def require_owned_address(session: Session, user_id: UUID, address_id: UUID) -> None:
    """Reject an address that is not one of this user's saved addresses (404, like any unknown one)."""
    if session.scalar(select(Address.id).where(Address.id == address_id, Address.user_id == user_id)) is None:
        raise CatalogueError("ADDRESS_NOT_FOUND", "Select one of your saved addresses.")


def user_context(session: Session, user_id: UUID, address_id: UUID | None) -> tuple[UserProfile, Address]:
    profile = session.get(UserProfile, user_id)
    if profile is None:
        raise CatalogueError("PROFILE_REQUIRED", "Save a profile before browsing the catalogue.")
    statement = select(Address).where(Address.user_id == user_id)
    if address_id is not None:
        statement = statement.where(Address.id == address_id)
    address = session.scalar(statement.order_by(Address.created_at, Address.id).limit(1))
    if address is None:
        code = "ADDRESS_NOT_FOUND" if address_id is not None else "ADDRESS_REQUIRED"
        raise CatalogueError(code, "Select one of your saved addresses before browsing the catalogue.")
    return profile, address


def conversation_allergies(session: Session, user_id: UUID, conversation_id: UUID | None) -> list[str]:
    """Allergies said in an owned conversation. They only ever add restrictions."""
    if conversation_id is None:
        return []
    conversation = session.scalar(select(Conversation).where(
        Conversation.id == conversation_id, Conversation.user_id == user_id,
    ).execution_options(populate_existing=True))
    if conversation is None:
        raise CatalogueError("CONVERSATION_NOT_FOUND", "Conversation not found.")
    return list(conversation.chat_allergies)


def restaurant_read(restaurant: Restaurant, settings: Settings, now: datetime | None) -> RestaurantRead:
    return RestaurantRead(id=restaurant.id, name=restaurant.name, city=restaurant.city,
                          cuisine=restaurant.cuisine, rating=restaurant.rating,
                          is_open=restaurant_is_open(restaurant.is_open, restaurant.open_hours,
                                                     settings.check_opening_hours, now))


def dish_read(dish: Dish, restaurant: Restaurant, profile: UserProfile, address: Address,
              allergens: list[str] | None = None) -> DishRead:
    return DishRead(
        id=dish.id, name=dish.name, veg_type=dish.veg_type, jain_friendly=dish.jain_friendly,
        allergens=dish.allergens, spice_level=dish.spice_level, price=dish.price,
        prep_minutes=dish.prep_minutes,
        delivery_minutes=delivery_minutes(dish.prep_minutes, float(restaurant.lat), float(restaurant.lng),
                                          float(address.lat), float(address.lng)),
        safety=assess_dish(diet=profile.diet, name=dish.name, veg_type=dish.veg_type,
                           jain_friendly=dish.jain_friendly, dish_allergens=dish.allergens,
                           user_allergens=profile.allergens if allergens is None else allergens),
    )


def search_restaurants(session: Session, user_id: UUID, filters: SearchFilters,
                       settings: Settings, *, now: datetime | None = None,
                       conversation_id: UUID | None = None) -> SearchResponse:
    now = now or datetime.now(timezone.utc)
    profile, address = user_context(session, user_id, filters.address_id)
    allergens = [*profile.allergens, *conversation_allergies(session, user_id, conversation_id)]
    statement = (select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
                 .options(load_only(*RESTAURANT_FIELDS, raiseload=True))
                 .where(Restaurant.city == address.city, Restaurant.is_open.is_(True),
                        Dish.spice_level >= filters.spice_min, Dish.spice_level <= filters.spice_max))
    if filters.text is not None:
        statement = statement.where(or_(Dish.name.icontains(filters.text, autoescape=True),
                                        Restaurant.name.icontains(filters.text, autoescape=True)))
    if filters.cuisine is not None:
        statement = statement.where(Restaurant.cuisine.icontains(filters.cuisine, autoescape=True))
    if filters.veg:
        statement = statement.where(Dish.veg_type == "veg")
    if filters.max_price is not None:
        statement = statement.where(Dish.price <= filters.max_price)
    if filters.min_rating is not None:
        statement = statement.where(Restaurant.rating >= filters.min_rating)
    items = []
    for dish, restaurant in session.execute(statement.order_by(Restaurant.id, Dish.id)):
        summary = restaurant_read(restaurant, settings, now)
        if not summary.is_open:
            continue
        item = dish_read(dish, restaurant, profile, address, allergens)
        if item.safety.status == "blocked":
            continue
        if filters.max_delivery_minutes is not None and item.delivery_minutes > filters.max_delivery_minutes:
            continue
        items.append(SearchDishRead(**item.model_dump(), restaurant=summary))
        if len(items) == filters.limit:
            break
    return SearchResponse(address_id=address.id, city=address.city, items=items)


def get_menu(session: Session, user_id: UUID, restaurant_id: str, settings: Settings,
             address_id: UUID | None = None, *, now: datetime | None = None,
             conversation_id: UUID | None = None) -> MenuResponse:
    now = now or datetime.now(timezone.utc)
    profile, address = user_context(session, user_id, address_id)
    allergens = [*profile.allergens, *conversation_allergies(session, user_id, conversation_id)]
    restaurant = session.scalar(select(Restaurant).options(load_only(*RESTAURANT_FIELDS, raiseload=True))
                                .where(Restaurant.id == restaurant_id))
    if restaurant is None:
        raise CatalogueError("RESTAURANT_NOT_FOUND", "Restaurant not found.")
    if restaurant.city != address.city:
        raise CatalogueError("CITY_MISMATCH", "Restaurant is outside the selected address city.", 409)
    dishes = session.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id))
    return MenuResponse(address_id=address.id, restaurant=restaurant_read(restaurant, settings, now),
                        items=[dish_read(dish, restaurant, profile, address, allergens) for dish in dishes])
