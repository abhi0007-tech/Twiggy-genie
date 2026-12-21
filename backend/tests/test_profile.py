from decimal import Decimal, ROUND_HALF_UP
from typing import get_args
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import func, select

from backend.auth import create_access_token
from backend.config import Settings
from backend.models import Address, Cart, OrderConfirmation, Restaurant, User, UserProfile
from backend.schemas.profile import AddressWrite, DatasetCity, ProfileWrite
from backend.tests.test_auth import auth_context
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_valid_diets_and_unknown_allergen_tags(diet):
    profile = ProfileWrite(diet=diet, allergens=["sesame", "dairy"], default_budget="0.00")
    assert profile.allergens == ["sesame", "dairy"]
    assert profile.default_budget == Decimal("0")


@pytest.mark.parametrize("data", [
    {}, {"diet": "vegan"}, {"diet": "VEG"}, {"diet": None},
    {"diet": "veg", "allergens": "dairy"}, {"diet": "veg", "allergens": [1]},
    {"diet": "veg", "allergens": [""]}, {"diet": "veg", "allergens": ["  "]},
    {"diet": "veg", "allergens": None}, {"diet": "veg", "default_budget": -1},
    {"diet": "veg", "default_budget": "1.001"}, {"diet": "veg", "default_budget": "10000000000.00"},
    {"diet": "veg", "default_budget": "NaN"}, {"diet": "veg", "default_budget": True},
    {"diet": "veg", "user_id": str(uuid4())},
])
def test_profile_validation(data):
    with pytest.raises(ValidationError):
        ProfileWrite.model_validate(data)


@pytest.mark.parametrize("city", get_args(DatasetCity))
def test_only_dataset_cities_are_supported(city):
    assert AddressWrite(city=city).city == city


@pytest.mark.parametrize("data", [
    {}, {"city": "Bangalore"}, {"city": "Kolkata"}, {"city": "pune"}, {"city": None},
    {"city": "Pune", "lat": 91}, {"city": "Pune", "lat": -91},
    {"city": "Pune", "lng": 181}, {"city": "Pune", "lng": -181},
    {"city": "Pune", "lat": "1.0000001"}, {"city": "Pune", "lng": "NaN"},
    {"city": "Pune", "lat": True}, {"city": "Pune", "label": ""},
    {"city": "Pune", "label": "   "}, {"city": "Pune", "label": "x" * 101},
    {"city": "Pune", "user_id": str(uuid4())},
    {"city": "Pune", "id": str(uuid4())},
])
def test_address_validation(data):
    with pytest.raises(ValidationError):
        AddressWrite.model_validate(data)


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/api/profile", None), ("PUT", "/api/profile", {"diet": "veg"}),
    ("GET", "/api/addresses", None), ("POST", "/api/addresses", {"city": "Pune"}),
    ("PUT", f"/api/addresses/{uuid4()}", {"city": "Pune"}),
    ("DELETE", f"/api/addresses/{uuid4()}", None),
])
def test_all_endpoints_require_a_bearer_token(method, path, body):
    from backend.main import create_app

    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.request(method, path, json=body)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.fixture
def profile_client(db):
    with auth_context(db) as (client, session, settings):
        # Nullable eval-style users avoid unrelated password setup in these tests.
        users = [User(), User()]
        session.add_all(users)
        session.flush()
        ids = tuple(user.id for user in users)
        headers = tuple({"Authorization": f"Bearer {create_access_token(user_id, settings)}"} for user_id in ids)
        yield client, session, ids, headers


def save_address(client, headers, **values):
    response = client.post("/api/addresses", headers=headers, json={"city": "Pune", "lat": 0, "lng": 0, **values})
    assert response.status_code == 201
    return response.json()


@pytest.mark.neon
class TestProfileAddressAPI:
    def test_profile_put_creates_replaces_and_reads_only_current_user(self, profile_client):
        client, session, ids, headers = profile_client
        assert client.get("/api/profile", headers=headers[0]).status_code == 404
        first = {"diet": "veg", "allergens": ["sesame", "dairy"], "default_budget": "150.25"}
        response = client.put("/api/profile", headers=headers[0], json=first)
        assert response.status_code == 200
        assert response.json() == first
        assert client.get("/api/profile", headers=headers[1]).status_code == 404
        second = {"diet": "jain", "allergens": [], "default_budget": None}
        assert client.put("/api/profile", headers=headers[1], json=second).status_code == 200
        assert client.get("/api/profile", headers=headers[0]).json() == first
        assert client.get("/api/profile", headers=headers[1]).json() == second
        replacement = client.put("/api/profile", headers=headers[0], json={"diet": "eggetarian"})
        assert replacement.status_code == 200
        assert replacement.json() == {"diet": "eggetarian", "allergens": [], "default_budget": None}
        assert client.get("/api/profile", headers=headers[1]).json() == second
        assert session.scalar(select(func.count()).select_from(UserProfile).where(UserProfile.user_id.in_(ids))) == 2

    def test_profile_validation_does_not_change_saved_values(self, profile_client):
        client, _, ids, headers = profile_client
        saved = client.put("/api/profile", headers=headers[0], json={"diet": "nonveg", "default_budget": "0.00"}).json()
        for data in ({"diet": "vegan"}, {"diet": "veg", "default_budget": -1},
                     {"diet": "veg", "allergens": "dairy"}, {"diet": "veg", "user_id": str(ids[1])}):
            assert client.put("/api/profile", headers=headers[0], json=data).status_code == 422
        assert client.get("/api/profile", headers=headers[0]).json() == saved
        assert client.get("/api/profile", headers=headers[1]).status_code == 404

    def test_address_crud_is_scoped_to_token_user(self, profile_client):
        client, _, _, headers = profile_client
        first = save_address(client, headers[0], label="Home")
        second = save_address(client, headers[1], city="Delhi", label="Other user's address")
        assert set(first) == {"id", "label", "address_line", "city", "lat", "lng"}
        assert client.get("/api/addresses", headers=headers[0]).json() == [first]
        assert client.get("/api/addresses", headers=headers[1]).json() == [second]
        foreign = f"/api/addresses/{first['id']}"
        unknown = f"/api/addresses/{uuid4()}"
        for method in ("PUT", "DELETE"):
            body = {"city": "Mumbai", "lat": 1, "lng": 2} if method == "PUT" else None
            response = client.request(method, foreign, headers=headers[1], json=body)
            missing = client.request(method, unknown, headers=headers[1], json=body)
            assert response.status_code == missing.status_code == 404
            assert response.json() == missing.json()
        assert client.get("/api/addresses", headers=headers[0]).json() == [first]
        updated = client.put(foreign, headers=headers[0], json={"city": "Mumbai", "lat": 1, "lng": 2, "label": "Work"})
        assert updated.status_code == 200
        assert updated.json()["id"] == first["id"]
        assert updated.json()["label"] == "Work"
        deleted = client.delete(foreign, headers=headers[0])
        assert deleted.status_code == 204 and deleted.content == b""
        assert client.get("/api/addresses", headers=headers[0]).json() == []
        assert client.get("/api/addresses", headers=headers[1]).json() == [second]

    def test_city_defaults_match_dataset_restaurant_averages(self, profile_client):
        client, session, _, headers = profile_client
        for city in get_args(DatasetCity):
            lat, lng = session.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == city)).one()
            assert lat is not None and lng is not None
            response = client.post("/api/addresses", headers=headers[0], json={"city": city})
            assert response.status_code == 201
            address = response.json()
            assert address["city"] == city
            assert Decimal(address["lat"]) == lat.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            assert Decimal(address["lng"]) == lng.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

    def test_partial_coordinates_fill_only_the_missing_component(self, profile_client):
        client, session, _, headers = profile_client
        lat, lng = session.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == "Pune")).one()
        for provided, expected in (({"lat": 0}, (Decimal(0), lng)), ({"lng": 0}, (lat, Decimal(0)))):
            response = client.post("/api/addresses", headers=headers[0], json={"city": "Pune", **provided})
            assert response.status_code == 201
            result = response.json()
            assert tuple(Decimal(result[name]) for name in ("lat", "lng")) == tuple(
                value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP) for value in expected)

    def test_update_city_without_coordinates_uses_new_city_defaults(self, profile_client):
        client, session, _, headers = profile_client
        address = save_address(client, headers[0])
        response = client.put(f"/api/addresses/{address['id']}", headers=headers[0], json={"city": "Chennai"})
        assert response.status_code == 200
        lat, lng = session.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == "Chennai")).one()
        assert Decimal(response.json()["lat"]) == lat.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        assert Decimal(response.json()["lng"]) == lng.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

    def test_missing_city_defaults_fail_without_writing_or_guessing(self, profile_client, monkeypatch):
        from backend.api import profile

        client, session, ids, headers = profile_client
        monkeypatch.setattr(profile, "get_city_default_coordinates", lambda session: {})
        response = client.post("/api/addresses", headers=headers[0], json={"city": "Pune"})
        assert response.status_code == 503
        assert session.scalar(select(func.count()).select_from(Address).where(Address.user_id == ids[0])) == 0
        # Explicit coordinates need no catalogue fallback and preserve zeroes.
        explicit = save_address(client, headers[0])
        assert Decimal(explicit["lat"]) == Decimal(explicit["lng"]) == 0

    def test_address_http_validation_and_ownership_fields(self, profile_client):
        client, _, ids, headers = profile_client
        address = save_address(client, headers[0])
        for data in ({"city": "Kolkata"}, {"city": "Pune", "lat": 91},
                     {"city": "Pune", "lng": -181}, {"city": "Pune", "label": ""},
                     {"city": "Pune", "user_id": str(ids[1])}, {"city": "Pune", "id": str(uuid4())}):
            assert client.post("/api/addresses", headers=headers[0], json=data).status_code == 422
            assert client.put(f"/api/addresses/{address['id']}", headers=headers[0], json=data).status_code == 422
        assert client.put("/api/addresses/not-a-uuid", headers=headers[0], json={"city": "Pune"}).status_code == 422
        assert client.delete("/api/addresses/not-a-uuid", headers=headers[0]).status_code == 422
        assert client.get("/api/addresses", headers=headers[0]).json() == [address]

    def test_user_id_query_parameters_are_rejected_on_every_endpoint(self, profile_client):
        client, _, ids, headers = profile_client
        address = save_address(client, headers[0])
        paths = [("GET", "/api/profile", None), ("PUT", "/api/profile", {"diet": "veg"}),
                 ("GET", "/api/addresses", None), ("POST", "/api/addresses", {"city": "Pune"}),
                 ("PUT", f"/api/addresses/{address['id']}", {"city": "Pune"}),
                 ("DELETE", f"/api/addresses/{address['id']}", None)]
        for method, path, body in paths:
            response = client.request(method, path, headers=headers[0], params={"user_id": str(ids[1])}, json=body)
            assert response.status_code == 422
        assert client.get("/api/addresses", headers=headers[0]).json() == [address]

    def test_referenced_address_delete_returns_conflict_and_preserves_it(self, profile_client):
        client, session, ids, headers = profile_client
        address = save_address(client, headers[0])
        cart = Cart(user_id=ids[0])
        session.add(cart)
        session.flush()
        confirmation = OrderConfirmation(
            user_id=ids[0], cart_id=cart.id, cart_version=0, address_id=UUID(address["id"]),
            items_snapshot=[], prices_snapshot={}, address_snapshot={}, limits_snapshot={}, total_amount=0,
        )
        session.add(confirmation)
        session.commit()
        response = client.delete(f"/api/addresses/{address['id']}", headers=headers[0])
        assert response.status_code == 409
        assert client.get("/api/addresses", headers=headers[0]).json() == [address]

    @pytest.mark.parametrize("method", ["PUT", "DELETE"])
    def test_frontend_preflight_supports_update_and_delete(self, profile_client, method):
        client, _, _, _ = profile_client
        response = client.options(f"/api/addresses/{uuid4()}", headers={
            "Origin": "http://localhost:5173", "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        })
        assert response.status_code == 200
        assert method in response.headers["access-control-allow-methods"]
