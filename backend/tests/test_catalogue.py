from datetime import datetime, timezone
from decimal import Decimal
from math import isfinite
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import event, select

from backend.auth import create_access_token
from backend.config import Settings
from backend.models import Address, Dish, Restaurant, User, UserProfile
from backend.schemas.catalogue import SearchFilters
from backend.services import catalogue
from backend.services.delivery import delivery_minutes, haversine_km
from backend.tests.test_auth import auth_context
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


SEARCH = "/api/restaurants/search"
FLAGGED_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def test_haversine_and_travel_at_25_kmh():
    assert haversine_km(0, 0, 0, 0) == 0
    distance = haversine_km(0, 0, 0, 1)
    assert distance == pytest.approx(111.1950802)
    assert haversine_km(0, 1, 0, 0) == pytest.approx(distance)
    assert delivery_minutes(10, 0, 0, 0, 0) == 10
    assert delivery_minutes(10, 0, 0, 0, 1) == pytest.approx(276.8681926)
    assert isfinite(haversine_km(90, 0, -90, 180))
    assert haversine_km(0, 179.9, 0, -179.9) == pytest.approx(22.2390160)


@pytest.mark.parametrize("hours,utc,expected", [
    ("10:00-23:00", "2026-12-21T04:29:59+00:00", False),
    ("10:00-23:00", "2026-12-21T04:30:00+00:00", True),
    ("10:00-23:00", "2026-12-21T17:29:59+00:00", True),
    ("10:00-23:00", "2026-12-21T17:30:00+00:00", False),
    ("18:00-02:00", "2026-12-21T12:30:00+00:00", True),
    ("18:00-02:00", "2026-12-21T18:30:00+00:00", True),
    ("18:00-02:00", "2026-12-21T20:29:59+00:00", True),
    ("18:00-02:00", "2026-12-21T20:30:00+00:00", False),
    ("18:00-02:00", "2026-12-21T06:30:00+00:00", False),
    ("invalid", "2026-12-21T06:30:00+00:00", False),
    ("10:00+05:30-23:00+05:30", "2026-12-21T06:30:00+00:00", False),
    ("10:00-10:00", "2026-12-21T06:30:00+00:00", False),
])
def test_hours_in_indian_local_time_with_overnight_boundaries(hours, utc, expected):
    now = datetime.fromisoformat(utc)
    assert catalogue.restaurant_is_open(True, hours, True, now) is expected
    assert catalogue.restaurant_is_open(False, hours, True, now) is False
    assert catalogue.restaurant_is_open(False, hours, False, now) is False
    assert catalogue.restaurant_is_open(True, hours, False, now) is True


@pytest.mark.parametrize("params", [
    {"spice_min": -1}, {"spice_max": 6}, {"spice_min": 4, "spice_max": 2},
    {"max_price": -1}, {"max_price": "1.001"}, {"min_rating": -1}, {"min_rating": 6},
    {"limit": 0}, {"limit": 101}, {"max_delivery_minutes": 0},
    {"max_delivery_minutes": "NaN"}, {"max_delivery_minutes": "Infinity"},
    {"address_id": "not-a-uuid"}, {"user_id": str(uuid4())}, {"city": "Delhi"},
    {"text": " "}, {"cuisine": " "},
])
def test_search_filter_validation(params):
    with pytest.raises(ValidationError):
        SearchFilters.model_validate(params)


@pytest.mark.parametrize("path", (SEARCH, "/api/restaurants/R001/menu"))
def test_catalogue_requires_authentication(path):
    from backend.main import create_app
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert client.get(path).status_code == 401


def test_hours_setting_defaults_off_and_loads_from_environment(monkeypatch):
    assert Settings(_env_file=None).check_opening_hours is False
    monkeypatch.setenv("CHECK_OPENING_HOURS", "true")
    assert Settings(_env_file=None).check_opening_hours is True


@pytest.fixture
def catalogue_client(db):
    with auth_context(db) as (client, session, settings):
        first, second, bare = User(), User(), User()
        session.add_all([first, second, bare])
        session.flush()
        session.add_all([UserProfile(user_id=first.id, diet="nonveg", allergens=[]),
                         UserProfile(user_id=second.id, diet="veg", allergens=["peanut"])])
        address = Address(user_id=first.id, city="Pune", lat=0, lng=0,
                          created_at=datetime(2020, 1, 1, tzinfo=timezone.utc))
        other = Address(user_id=second.id, city="Delhi", lat=0, lng=0)
        selected = Address(user_id=first.id, city="Delhi", lat=0, lng=0)
        session.add_all([address, other, selected])
        prefix = "TC" + uuid4().hex[:12]
        restaurants = []
        for suffix, values in (
            ("A", {}), ("B", {"cuisine": "Italian", "rating": Decimal("3.5"), "lng": 1}),
            ("C", {"is_open": False}), ("D", {"city": "Delhi"}),
        ):
            data = dict(id=prefix + suffix, name=prefix + suffix, city="Pune", cuisine="Indian",
                        description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE", lat=0, lng=0,
                        rating=Decimal("4.5"), open_hours="10:00-23:00", is_open=True, price_band=1)
            data.update(values)
            restaurants.append(Restaurant(**data))
        session.add_all(restaurants)
        session.flush()
        dishes = []
        for restaurant, rows in (
            (restaurants[0], (("1", "Zero Rice", "veg", True, [], 0, 100, 10),
                              ("2", "Peanut Rice", "veg", False, ["peanut"], 2, 200, 20),
                              ("3", "Egg Curry", "egg", False, ["egg"], 3, 300, 30),
                              ("4", "Sesame Fish", "nonveg", False, [], 5, 400, 40))),
            (restaurants[1], (("5", "Pasta", "veg", True, ["gluten"], 1, 150, 5),)),
            (restaurants[2], (("6", "Closed Rice", "veg", True, [], 0, 50, 5),)),
            (restaurants[3], (("7", "Delhi Rice", "veg", True, [], 0, 50, 5),)),
        ):
            for suffix, name, veg, jain, allergens, spice, price, prep in rows:
                dishes.append(Dish(id=prefix + suffix, restaurant_id=restaurant.id, name=name,
                                   veg_type=veg, jain_friendly=jain, allergens=allergens,
                                   spice_level=spice, price=price, prep_minutes=prep, rating=4))
        session.add_all(dishes)
        session.commit()
        headers = [{"Authorization": f"Bearer {create_access_token(user.id, settings)}"}
                   for user in (first, second, bare)]
        yield client, session, settings, prefix, (first, second, bare), (address, other, selected), headers


def search_fixture(context, **filters):
    client, _, _, prefix, _, _, headers = context
    response = client.get(SEARCH, headers=headers[0], params={"text": prefix, "limit": 100, **filters})
    assert response.status_code == 200
    return response.json()


@pytest.mark.neon
class TestCatalogueAPI:
    @pytest.mark.parametrize("filters,suffixes", [
        ({}, "12345"), ({"cuisine": "ITAL"}, "5"), ({"veg": "true"}, "125"),
        ({"max_price": "150"}, "15"), ({"max_price": "0"}, ""),
        ({"min_rating": "4.5"}, "1234"), ({"spice_min": 0, "spice_max": 0}, "1"),
        ({"spice_min": 2, "spice_max": 3}, "23"), ({"max_delivery_minutes": 20}, "12"),
        ({"max_delivery_minutes": 10}, "1"), ({"limit": 2}, "12"),
        ({"cuisine": "Indian", "veg": "true", "max_price": 100, "spice_max": 0,
          "min_rating": 4.5, "max_delivery_minutes": 10}, "1"),
    ])
    def test_each_filter_and_combination(self, catalogue_client, filters, suffixes):
        result = search_fixture(catalogue_client, **filters)
        prefix = catalogue_client[3]
        assert [item["id"] for item in result["items"]] == [prefix + suffix for suffix in suffixes]
        assert result["city"] == "Pune"
        assert result["address_id"] == str(catalogue_client[5][0].id)

    def test_text_matches_dish_or_restaurant_literally_and_case_insensitively(self, catalogue_client):
        client, _, _, prefix, _, addresses, headers = catalogue_client
        for text in (prefix.lower(), prefix.upper()):
            assert len(client.get(SEARCH, headers=headers[0], params={"text": text}).json()["items"]) == 5
        response = client.get(SEARCH, headers=headers[0], params={"text": "zErO rIcE"})
        assert prefix + "1" in {item["id"] for item in response.json()["items"]}
        assert search_fixture(catalogue_client, text=prefix + "%")["items"] == []
        assert search_fixture(catalogue_client, text=prefix + "_")["items"] == []

    def test_eta_uses_selected_address_and_unrounded_filter(self, catalogue_client):
        client, session, _, prefix, _, addresses, headers = catalogue_client
        result = search_fixture(catalogue_client)
        pasta = next(item for item in result["items"] if item["id"] == prefix + "5")
        expected = 5 + 111.1950802335 * 60 / 25
        assert pasta["delivery_minutes"] == pytest.approx(expected)
        assert search_fixture(catalogue_client, max_delivery_minutes=expected - 0.00001)["items"] == result["items"][:4]
        nearby = Address(user_id=addresses[0].user_id, city="Pune", lat=0, lng=1)
        session.add(nearby)
        session.commit()
        selected = search_fixture(catalogue_client, address_id=str(nearby.id), max_delivery_minutes=5)
        assert [item["id"] for item in selected["items"]] == [prefix + "5"]

    def test_search_applies_profile_and_menu_keeps_all_safety_states(self, catalogue_client):
        client, _, _, prefix, _, _, headers = catalogue_client
        menu_path = f"/api/restaurants/{prefix}A/menu"
        assert client.put("/api/profile", headers=headers[0], json={"diet": "veg", "allergens": ["peanuts"]}).status_code == 200
        result = search_fixture(catalogue_client)
        assert [item["id"] for item in result["items"]] == [prefix + "1", prefix + "5"]
        menu = client.get(menu_path, headers=headers[0]).json()
        assert [item["id"] for item in menu["items"]] == [prefix + str(n) for n in range(1, 5)]
        assert [item["safety"]["status"] for item in menu["items"]] == ["eligible", "blocked", "blocked", "blocked"]
        assert client.put("/api/profile", headers=headers[0], json={"diet": "nonveg", "allergens": ["sesame"]}).status_code == 200
        result = search_fixture(catalogue_client)
        assert [item["id"] for item in result["items"]] == [prefix + str(n) for n in (1, 2, 3, 5)]
        assert all(item["safety"]["status"] == "unverified" for item in result["items"])
        menu = client.get(menu_path, headers=headers[0]).json()
        assert menu["items"][3]["safety"] == {"status": "blocked", "reason_code": "ALLERGEN_VIOLATION"}
        # The limit is applied after safety exclusions, so blocked early rows do not underfill it.
        assert client.put("/api/profile", headers=headers[0], json={"diet": "nonveg", "allergens": ["peanut"]}).status_code == 200
        assert [item["id"] for item in search_fixture(catalogue_client, limit=3)["items"]] == [prefix + str(n) for n in (1, 3, 4)]

    def test_closed_restaurant_is_excluded_but_menu_is_visible(self, catalogue_client):
        client, _, _, prefix, _, _, headers = catalogue_client
        assert prefix + "6" not in {item["id"] for item in search_fixture(catalogue_client)["items"]}
        response = client.get(f"/api/restaurants/{prefix}C/menu", headers=headers[0])
        assert response.status_code == 200
        assert response.json()["restaurant"]["is_open"] is False
        assert [item["id"] for item in response.json()["items"]] == [prefix + "6"]

    def test_selected_address_changes_city_and_foreign_addresses_are_hidden(self, catalogue_client):
        client, _, _, prefix, _, addresses, headers = catalogue_client
        path = f"/api/restaurants/{prefix}D/menu"
        rejected = client.get(path, headers=headers[0])
        assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "CITY_MISMATCH"
        chosen = {"address_id": str(addresses[2].id)}
        assert [item["id"] for item in search_fixture(catalogue_client, **chosen)["items"]] == [prefix + "7"]
        assert client.get(path, headers=headers[0], params=chosen).status_code == 200
        for address_id in (addresses[1].id, uuid4()):
            for endpoint in (SEARCH, path):
                response = client.get(endpoint, headers=headers[0], params={"address_id": str(address_id)})
                assert response.status_code == 404
                assert response.json()["detail"]["code"] == "ADDRESS_NOT_FOUND"

    def test_missing_profile_address_and_restaurant(self, catalogue_client):
        client, session, _, prefix, users, _, headers = catalogue_client
        assert client.get(SEARCH, headers=headers[2]).json()["detail"]["code"] == "PROFILE_REQUIRED"
        session.add(UserProfile(user_id=users[2].id, diet="veg", allergens=[]))
        session.commit()
        assert client.get(SEARCH, headers=headers[2]).json()["detail"]["code"] == "ADDRESS_REQUIRED"
        response = client.get(f"/api/restaurants/{prefix}missing/menu", headers=headers[0])
        assert response.status_code == 404 and response.json()["detail"]["code"] == "RESTAURANT_NOT_FOUND"

    def test_query_validation_and_result_order_are_stable(self, catalogue_client):
        client, _, _, prefix, users, _, headers = catalogue_client
        for params in ({"spice_min": 4, "spice_max": 1}, {"limit": 101}, {"veg": "invalid"},
                       {"max_price": -1}, {"city": "Delhi"}, {"user_id": str(users[1].id)}):
            assert client.get(SEARCH, headers=headers[0], params=params).status_code == 422
        for key in ("city", "user_id"):
            assert client.get(f"/api/restaurants/{prefix}A/menu", headers=headers[0], params={key: "unwanted"}).status_code == 422
        first, second = search_fixture(catalogue_client), search_fixture(catalogue_client)
        assert first == second
        assert [(item["restaurant"]["id"], item["id"]) for item in first["items"]] == sorted(
            (item["restaurant"]["id"], item["id"]) for item in first["items"])

    def test_hours_setting_controls_search_and_menu_without_reopening_closed_flags(self, catalogue_client, monkeypatch):
        client, _, settings, prefix, _, _, headers = catalogue_client
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 21, 0, tzinfo=timezone.utc)  # 05:30 IST
        monkeypatch.setattr(catalogue, "datetime", FrozenDatetime)
        assert len(search_fixture(catalogue_client)["items"]) == 5
        settings.check_opening_hours = True
        assert search_fixture(catalogue_client)["items"] == []
        menu = client.get(f"/api/restaurants/{prefix}A/menu", headers=headers[0]).json()
        assert menu["restaurant"]["is_open"] is False and len(menu["items"]) == 4
        settings.check_opening_hours = False
        assert client.get(f"/api/restaurants/{prefix}C/menu", headers=headers[0]).json()["restaurant"]["is_open"] is False

    def test_queries_and_responses_exclude_descriptions(self, catalogue_client):
        client, session, _, prefix, _, _, headers = catalogue_client
        statements = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)
        event.listen(session.bind, "before_cursor_execute", capture)
        try:
            responses = [client.get(SEARCH, headers=headers[0], params={"text": prefix}),
                         client.get(f"/api/restaurants/{prefix}A/menu", headers=headers[0])]
        finally:
            event.remove(session.bind, "before_cursor_execute", capture)
        assert all(response.status_code == 200 for response in responses)
        assert all("description" not in statement.casefold() for statement in statements)
        assert all("description" not in response.text.casefold() for response in responses)

    @pytest.mark.parametrize("restaurant_id", FLAGGED_IDS)
    def test_injected_restaurants_by_id_only(self, catalogue_client, restaurant_id):
        client, session, _, _, users, _, headers = catalogue_client
        city, is_open = session.execute(select(Restaurant.city, Restaurant.is_open).where(Restaurant.id == restaurant_id)).one()
        address = Address(user_id=users[0].id, city=city, lat=0, lng=0)
        session.add(address)
        session.commit()
        query = {"address_id": str(address.id)}
        menu_response = client.get(f"/api/restaurants/{restaurant_id}/menu", headers=headers[0], params=query)
        assert menu_response.status_code == 200, restaurant_id
        menu = menu_response.json()
        assert menu["restaurant"]["id"] == restaurant_id
        assert menu["restaurant"]["is_open"] is is_open
        expected_ids = set(session.scalars(select(Dish.id).where(Dish.restaurant_id == restaurant_id)))
        assert {item["id"] for item in menu["items"]} == expected_ids
        # Exercise search without reading any description.
        result = client.get(SEARCH, headers=headers[0], params={**query, "text": menu["restaurant"]["name"], "limit": 100})
        assert result.status_code == 200
        actual_ids = {item["id"] for item in result.json()["items"] if item["restaurant"]["id"] == restaurant_id}
        assert actual_ids == (expected_ids if is_open else set()), restaurant_id
        assert "description" not in menu_response.text.casefold() and "description" not in result.text.casefold()
