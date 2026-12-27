from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from backend.api.suggestions import suggestion_clock, suggestion_weather
from backend.auth import create_access_token
from backend.config import Settings
from backend.models import Address, Dish, Restaurant, User, UserProfile
from backend.services import suggestions
from backend.services import weather as weather_module
from backend.services.suggestions import (
    BREAKFAST_KEYWORDS, CUISINE_BUCKETS, bucket_cuisines, fits_bucket, pick, suggest_dishes,
)
from backend.services.weather import CITY_COORDINATES, Weather, WeatherSource, classify, parse
from backend.tests.test_auth import auth_context


PATH = "/api/suggestions"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test in this file may reach Open-Meteo."""
    def refuse(*_, **__):
        raise AssertionError("Tests must not call the weather API.")
    monkeypatch.setattr(weather_module.httpx, "get", refuse)
IST = timezone(timedelta(hours=5, minutes=30))


def at(hour: int, minute: int = 0) -> datetime:
    """A UTC time that is hour:minute in India on 21 Dec 2026."""
    return datetime(2026, 12, 21, hour, minute, tzinfo=IST).astimezone(timezone.utc)


def restaurant(rid, cuisine, *, rating="4.0", hours="10:00-23:00", is_open=True, city="Pune"):
    return SimpleNamespace(id=rid, name=rid, city=city, cuisine=cuisine, rating=Decimal(rating),
                           is_open=is_open, open_hours=hours, lat=0, lng=0)


def dish(did, name, *, veg="veg", allergens=()):
    return SimpleNamespace(id=did, name=name, veg_type=veg, jain_friendly=False, allergens=list(allergens),
                           spice_level=1, price=Decimal("100"), prep_minutes=10)


PROFILE = SimpleNamespace(diet="veg", allergens=["peanut"])
ADDRESS = SimpleNamespace(city="Pune", lat=0, lng=0)
SETTINGS = Settings(_env_file=None)


def names(items):
    return [item.name for item in items]


# Offline: buckets, mapping, keywords, hours, diet and allergens, ordering and caps.

@pytest.mark.parametrize("hour,minute,bucket,label", [
    (5, 59, "late_night", "Picks for late night"), (6, 0, "breakfast", "Picks for breakfast"),
    (10, 59, "breakfast", "Picks for breakfast"), (11, 0, "lunch", "Picks for lunch"),
    (14, 59, "lunch", "Picks for lunch"), (15, 0, "snacks", "Picks for snacks"),
    (17, 59, "snacks", "Picks for snacks"), (18, 0, "dinner", "Picks for dinner"),
    (22, 59, "dinner", "Picks for dinner"), (23, 0, "late_night", "Picks for late night"),
    (0, 30, "late_night", "Picks for late night"),
])
def test_bucket_and_label_follow_the_injected_india_clock(monkeypatch, hour, minute, bucket, label):
    profile, address = SimpleNamespace(diet="nonveg", allergens=[]), SimpleNamespace(city="Pune", lat=0, lng=0)
    monkeypatch.setattr(suggestions, "user_context", lambda *_: (profile, address))
    session = SimpleNamespace(execute=lambda statement: SimpleNamespace(all=lambda: []))
    result = suggest_dishes(session, uuid4(), SETTINGS, now=at(hour, minute))
    assert (result.bucket, result.label, result.dishes) == (bucket, label, [])


def test_naive_clock_is_rejected():
    with pytest.raises(ValueError):
        suggest_dishes(None, uuid4(), SETTINGS, now=datetime(2026, 12, 21, 12))


def test_cuisine_mapping_is_the_approved_table():
    assert CUISINE_BUCKETS == {
        "South Indian": ("breakfast", "lunch", "dinner"), "North Indian": ("lunch", "dinner"),
        "Biryani": ("lunch", "dinner", "late_night"), "Seafood": ("lunch", "dinner"),
        "Chinese": ("lunch", "dinner", "late_night"), "Healthy": ("lunch",),
        "Street Food": ("snacks", "late_night"), "Desserts": ("snacks",),
    }
    assert bucket_cuisines("breakfast") == ("South Indian",)
    assert bucket_cuisines("snacks") == ("Street Food", "Desserts")
    assert bucket_cuisines("late_night") == ("Biryani", "Chinese", "Street Food")
    assert set(bucket_cuisines("lunch")) == set(CUISINE_BUCKETS) - {"Street Food", "Desserts"}
    assert bucket_cuisines("unknown") == ()
    assert not fits_bucket("lunch", "Italian", "Pasta")


@pytest.mark.parametrize("name,expected", [
    ("Idli Sambar", True), ("Idli Sambar (Combo)", True), ("Masala Dosa", True),
    ("Mysore Masala Dosa (Large)", True), ("Medu Vada", True), ("Rava Upma (Special)", True),
    ("Lemon Rice", False), ("Chettinad Chicken", False), ("IDLI", True),
])
def test_breakfast_keywords_apply_to_south_indian_breakfast_only(name, expected):
    assert BREAKFAST_KEYWORDS == ("idli", "dosa", "upma", "vada")
    assert fits_bucket("breakfast", "South Indian", name) is expected
    assert fits_bucket("lunch", "South Indian", name) is True
    assert fits_bucket("dinner", "South Indian", name) is True


@pytest.mark.parametrize("hour,minute,expected", [
    (17, 59, []), (18, 0, ["Late Noodles"]), (23, 30, ["Late Noodles"]),
    (1, 59, ["Late Noodles"]), (2, 0, []), (4, 0, []),
])
def test_overnight_hours_wrap_is_checked_even_with_the_setting_off(hour, minute, expected):
    assert SETTINGS.check_opening_hours is False
    late = restaurant("RL", "Chinese", hours="18:00-02:00")
    now = at(hour, minute)
    bucket = "dinner" if 18 <= hour < 23 else ("snacks" if hour == 17 else "late_night")
    rows = [(dish("D1", "Late Noodles"), late)]
    if bucket == "snacks":
        rows = [(dish("D1", "Late Noodles"), restaurant("RL", "Street Food", hours="18:00-02:00"))]
    assert names(pick(rows, bucket, PROFILE, ADDRESS, SETTINGS, now)) == expected


def test_daytime_hours_and_closed_flag_exclude_restaurants():
    day = restaurant("RD", "Street Food")
    shut = restaurant("RS", "Street Food", is_open=False)
    rows = [(dish("D1", "Bhel"), day), (dish("D2", "Pani Puri"), shut)]
    assert names(pick(rows, "snacks", PROFILE, ADDRESS, SETTINGS, at(16))) == ["Bhel"]
    assert names(pick(rows, "late_night", PROFILE, ADDRESS, SETTINGS, at(23, 30))) == []


def test_diet_allergen_and_city_rules_match_search():
    home = restaurant("RA", "South Indian")
    away = restaurant("RB", "South Indian", city="Delhi")
    rows = [(dish("D1", "Idli Sambar"), home), (dish("D2", "Masala Dosa", allergens=["peanut"]), home),
            (dish("D3", "Egg Dosa", veg="egg"), home), (dish("D4", "Medu Vada"), away)]
    picked = pick(rows, "breakfast", PROFILE, ADDRESS, SETTINGS, at(10, 30))
    assert names(picked) == ["Idli Sambar"]
    assert picked[0].safety.status == "eligible"
    assert picked[0].restaurant.is_open is True
    nonveg = SimpleNamespace(diet="nonveg", allergens=[])
    assert names(pick(rows, "breakfast", nonveg, ADDRESS, SETTINGS, at(10, 30))) == [
        "Egg Dosa", "Idli Sambar"]


def test_order_by_rating_then_name_with_caps():
    rows = []
    for index in range(6):
        place = restaurant(f"R{index}", "Healthy", rating=str(4 + index / 10))
        rows += [(dish(f"D{index}{letter}", f"{letter} Bowl {index}"), place) for letter in "cba"]
    picked = pick(rows, "lunch", PROFILE, ADDRESS, SETTINGS, at(12))
    assert len(picked) == 8
    assert names(picked) == ["a Bowl 5", "b Bowl 5", "a Bowl 4", "b Bowl 4",
                             "a Bowl 3", "b Bowl 3", "a Bowl 2", "b Bowl 2"]
    assert pick([], "lunch", PROFILE, ADDRESS, SETTINGS, at(12)) == []


def test_suggestions_require_authentication():
    from backend.main import create_app
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert client.get(PATH).status_code == 401


def test_suggestions_never_import_the_agent_or_model():
    import backend.api.suggestions as api
    import backend.services.suggestions as service
    for module in (api, service):
        source = open(module.__file__, encoding="utf-8").read()
        assert "backend.agent" not in source and "langchain" not in source


# Neon: the real endpoint over the catalogue, with rows rolled back.

@pytest.fixture
def suggest_client(db, monkeypatch):
    def no_model(*_, **__):
        raise AssertionError("Suggestions must not call a model.")
    monkeypatch.setattr("backend.agent.model.build_chat_model", no_model)
    monkeypatch.setattr("backend.api.chat.build_chat_model", no_model)
    with auth_context(db) as (client, session, settings):
        user, bare = User(), User()
        session.add_all([user, bare])
        session.flush()
        session.add(UserProfile(user_id=user.id, diet="veg", allergens=["peanut"]))
        session.add(UserProfile(user_id=bare.id, diet="veg", allergens=[]))
        session.add(Address(user_id=user.id, city="Pune", lat=0, lng=0,
                            created_at=datetime(2020, 1, 1, tzinfo=timezone.utc)))
        session.add(Address(user_id=user.id, city="Delhi", lat=0, lng=0))
        prefix = "TS" + uuid4().hex[:12]
        places = {
            "S": ("South Indian", "Pune", "10:00-23:00", True),
            "L": ("Chinese", "Pune", "18:00-02:00", True),
            "F": ("Street Food", "Pune", "10:00-23:00", True),
            "C": ("Street Food", "Pune", "10:00-23:00", False),
            "D": ("Street Food", "Delhi", "10:00-23:00", True),
        }
        session.add_all([Restaurant(id=prefix + key, name=prefix + key, city=city, cuisine=cuisine,
                                    description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE", lat=0, lng=0,
                                    rating=Decimal("5.0"), open_hours=hours, is_open=is_open, price_band=1)
                         for key, (cuisine, city, hours, is_open) in places.items()])
        session.flush()
        menu = (("S", "1", "0 Idli Sambar", "veg", []), ("S", "2", "0 Lemon Rice", "veg", []),
                ("S", "3", "0 Masala Dosa", "veg", ["peanut"]), ("S", "4", "0 Chettinad Chicken", "nonveg", []),
                ("S", "5", "0 Rava Upma", "veg", []), ("L", "6", "0 Hakka Noodles", "veg", []),
                ("F", "7", "0 Bhel", "veg", []), ("C", "8", "0 Pani Puri", "veg", []),
                ("D", "9", "0 Delhi Chaat", "veg", []))
        session.add_all([Dish(id=prefix + did, restaurant_id=prefix + key, name=name, veg_type=veg,
                              jain_friendly=False, allergens=allergens, spice_level=1, price=100,
                              prep_minutes=10, rating=4) for key, did, name, veg, allergens in menu])
        session.commit()
        headers = [{"Authorization": f"Bearer {create_access_token(person.id, settings)}"}
                   for person in (user, bare)]

        def get(now, who=0, weather=None):
            client.app.dependency_overrides[suggestion_clock] = lambda: now
            client.app.dependency_overrides[suggestion_weather] = lambda: (lambda city: weather)
            return client.get(PATH, headers=headers[who])

        yield get, prefix


def ours(body, prefix):
    return [item["name"] for item in body["dishes"] if item["restaurant"]["id"].startswith(prefix)]


@pytest.mark.neon
class TestSuggestionsAPI:
    def test_breakfast_keywords_diet_and_allergens(self, suggest_client):
        get, prefix = suggest_client
        body = get(at(10, 30)).json()
        assert (body["bucket"], body["label"]) == ("breakfast", "Picks for breakfast")
        assert ours(body, prefix) == ["0 Idli Sambar", "0 Rava Upma"]
        for item in body["dishes"]:
            assert item["restaurant"]["cuisine"] == "South Indian"
            assert item["restaurant"]["city"] == "Pune"
            assert any(word in item["name"].lower() for word in BREAKFAST_KEYWORDS)
            assert item["veg_type"] == "veg" and "peanut" not in item["allergens"]
            assert item["safety"]["status"] != "blocked"

    def test_lunch_caps_two_per_restaurant_and_excludes_late_opening(self, suggest_client):
        get, prefix = suggest_client
        body = get(at(12)).json()
        assert body["bucket"] == "lunch"
        assert ours(body, prefix) == ["0 Idli Sambar", "0 Lemon Rice"]
        assert len(body["dishes"]) <= 8
        counts = {}
        for item in body["dishes"]:
            counts[item["restaurant"]["id"]] = counts.get(item["restaurant"]["id"], 0) + 1
        assert max(counts.values()) <= 2
        ratings = [Decimal(item["restaurant"]["rating"]) for item in body["dishes"]]
        assert ratings == sorted(ratings, reverse=True)

    def test_snacks_exclude_closed_and_other_city(self, suggest_client):
        get, prefix = suggest_client
        body = get(at(16)).json()
        assert (body["bucket"], ours(body, prefix)) == ("snacks", ["0 Bhel"])
        assert {item["restaurant"]["cuisine"] for item in body["dishes"]} <= {"Street Food", "Desserts"}
        assert {item["restaurant"]["city"] for item in body["dishes"]} == {"Pune"}

    def test_late_night_wrap_and_empty_after_two(self, suggest_client):
        get, prefix = suggest_client
        body = get(at(0, 30)).json()
        assert (body["bucket"], ours(body, prefix)) == ("late_night", ["0 Hakka Noodles"])
        assert {item["restaurant"]["cuisine"] for item in body["dishes"]} <= {"Biryani", "Chinese", "Street Food"}
        assert get(at(3)).json() == {"bucket": "late_night", "label": "Picks for late night", "dishes": [], "weather": None}

    def test_shape_matches_search_and_hides_descriptions(self, suggest_client):
        get, _ = suggest_client
        response = get(at(12))
        assert response.status_code == 200
        assert "SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE" not in response.text
        item = response.json()["dishes"][0]
        assert set(item) == {"id", "name", "veg_type", "jain_friendly", "allergens", "spice_level", "price",
                             "prep_minutes", "delivery_minutes", "safety", "restaurant"}
        assert set(item["restaurant"]) == {"id", "name", "city", "cuisine", "rating", "is_open"}

    def test_weather_mode_over_http_keeps_allergens_out(self, suggest_client):
        get, prefix = suggest_client
        body = get(at(12), weather=Weather("hot", 34)).json()
        assert body["weather"] == {"condition": "hot", "temp_c": 34}
        assert body["label"] == "Hot day picks"
        cuisines = [item["restaurant"]["cuisine"] for item in body["dishes"]]
        preferred = [c in {"Desserts", "Healthy", "South Indian"} for c in cuisines]
        assert sum(preferred) >= 3 and preferred == sorted(preferred, reverse=True)
        assert "0 Masala Dosa" not in ours(body, prefix)  # Peanut: blocked for this user, weather or not.
        assert all("peanut" not in item["allergens"] and item["veg_type"] == "veg" for item in body["dishes"])
        unknown = get(at(12), weather=None).json()
        assert unknown["weather"] is None and unknown["label"] == "Picks for lunch"

    def test_user_without_address_gets_the_catalogue_error(self, suggest_client):
        get, _ = suggest_client
        response = get(at(12), who=1)
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "ADDRESS_REQUIRED"


# Weather: classes, parsing, the cache and fallbacks (offline, the HTTP call is replaced).

@pytest.mark.parametrize("temp,rain,code,expected", [
    (28, 0.0, 3, "normal"), (32, 0.0, 0, "hot"), (31.9, 0.0, 0, "normal"), (18, 0.0, 1, "cold"),
    (18.1, 0.0, 1, "normal"), (25, 0.2, 3, "rain"), (34, 0.0, 61, "rain"), (16, 0.0, 53, "rain"),
    (30, 0.0, 95, "rain"), (30, 0.0, 81, "rain"), (30, 0.0, 45, "normal"),
])
def test_weather_classes(temp, rain, code, expected):
    assert classify(temp, rain, code) == expected


def reply(temp=28.5, rain=0.0, code=3):
    return {"current": {"time": "2026-12-25T17:45", "temperature_2m": temp, "precipitation": rain, "weather_code": code}}


def test_parse_the_open_meteo_reply():
    assert parse(reply()) == Weather("normal", 28)
    assert parse(reply(temp=33.6)) == Weather("hot", 34)
    for bad in (None, {}, {"current": None}, reply(temp=None), reply(temp="28"), reply(rain=True),
                reply(temp=float("nan")), reply(code=None), [], "text"):
        assert parse(bad) is None


class FakeHttp:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, params):
        self.calls.append(params)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_weather_is_cached_per_city_for_fifteen_minutes():
    clock = [1000.0]
    http = FakeHttp(reply(temp=33), reply(temp=17), reply(temp=25))
    source = WeatherSource(get=http, clock=lambda: clock[0])
    assert source("Pune") == Weather("hot", 33) and source("Pune") == Weather("hot", 33)
    assert len(http.calls) == 1  # One call for two requests.
    assert http.calls[0] == {"latitude": 18.51, "longitude": 73.87, "current": "temperature_2m,precipitation,weather_code"}
    assert source("Delhi") == Weather("cold", 17) and len(http.calls) == 2  # Each city has its own entry.
    clock[0] += 15 * 60 - 1
    assert source("Pune") == Weather("hot", 33) and len(http.calls) == 2
    clock[0] += 1
    assert source("Pune") == Weather("normal", 25) and len(http.calls) == 3


@pytest.mark.parametrize("failure", [
    httpx.TimeoutException("slow"), httpx.ConnectError("down"), ValueError("not json"), RuntimeError("other"),
])
def test_weather_failure_or_timeout_means_none_and_is_retried_after_a_minute(failure):
    clock = [0.0]
    http = FakeHttp(failure, reply(temp=20))
    source = WeatherSource(get=http, clock=lambda: clock[0])
    assert source("Mumbai") is None and source("Mumbai") is None and len(http.calls) == 1
    clock[0] += 60
    assert source("Mumbai") == Weather("normal", 20) and len(http.calls) == 2


def test_weather_failures_log_one_warning_with_the_reason_only(caplog):
    import logging
    from backend.services import weather
    assert weather.TIMEOUT_SECONDS == 5.0 and weather.FAILURE_CACHE_SECONDS == 60
    status = httpx.HTTPStatusError("bad", request=httpx.Request("GET", "https://example.invalid/?secret=x"),
                                   response=httpx.Response(503))
    clock = [0.0]
    source = WeatherSource(get=FakeHttp(httpx.TimeoutException("slow detail"), status, {"odd": True}),
                           clock=lambda: clock[0])
    with caplog.at_level(logging.WARNING, logger="backend.services.weather"):
        for _ in range(3):
            assert source("Pune") is None
            clock[0] += 60
    lines = [r.getMessage() for r in caplog.records if r.name == "backend.services.weather"]
    assert lines == ["Weather lookup for Pune failed: TimeoutException", "Weather lookup for Pune failed: HTTP 503",
                     "Weather lookup for Pune failed: unexpected reply"]
    assert not any("slow detail" in line or "secret" in line for line in lines)


def test_unknown_city_has_no_weather_and_makes_no_call():
    http = FakeHttp()
    assert WeatherSource(get=http)("Kolkata") is None and http.calls == []
    assert set(CITY_COORDINATES) == {"Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"}


def test_the_real_http_call_uses_a_five_second_timeout(monkeypatch):
    seen = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return reply()

    def fake_get(url, params, timeout):
        seen.update(url=url, params=params, timeout=timeout)
        return Response()

    monkeypatch.setattr(weather_module.httpx, "get", fake_get)
    assert weather_module.http_get({"latitude": 1}) == reply()
    assert seen == {"url": "https://api.open-meteo.com/v1/forecast", "params": {"latitude": 1}, "timeout": 5.0}


def weather_rows():
    rows = []
    for index, cuisine in enumerate(("North Indian", "North Indian", "Seafood", "Healthy", "Healthy", "South Indian")):
        place = restaurant(f"W{index}", cuisine, rating=str(4.9 - index / 10))
        rows += [(dish(f"W{index}a", f"Dish {index}a"), place), (dish(f"W{index}b", f"Dish {index}b"), place)]
    peanut = restaurant("WP", "Healthy", rating="5.0")
    rows.append((dish("WPa", "Peanut Bowl", allergens=["peanut"]), peanut))
    return rows


def suggest_with(monkeypatch, weather, rows=None, hour=12):
    profile = SimpleNamespace(diet="veg", allergens=["peanut"])
    address = SimpleNamespace(city="Pune", lat=0, lng=0)
    monkeypatch.setattr(suggestions, "user_context", lambda *_: (profile, address))
    data = weather_rows() if rows is None else rows
    session = SimpleNamespace(execute=lambda statement: SimpleNamespace(all=lambda: data))
    return suggest_dishes(session, uuid4(), SETTINGS, now=at(hour),
                          weather_for=weather if callable(weather) else (lambda city: weather))


def test_weather_mode_puts_preferred_cuisines_first_and_keeps_the_safety_filter(monkeypatch):
    result = suggest_with(monkeypatch, Weather("hot", 34))
    assert result.label == "Hot day picks" and result.weather.model_dump() == {"condition": "hot", "temp_c": 34}
    cuisines = [item.restaurant.cuisine for item in result.dishes]
    assert cuisines[:6] == ["Healthy"] * 4 + ["South Indian"] * 2
    assert "Peanut Bowl" not in names(result.dishes)  # The allergen stays excluded in weather mode.
    assert len(result.dishes) == 8


def test_weather_without_three_matches_keeps_the_time_result(monkeypatch):
    plain = suggest_with(monkeypatch, None)
    assert plain.label == "Picks for lunch" and plain.weather is None
    # Two North Indian dishes and the rest Seafood and Healthy: cold weather finds only two matches.
    few = [row for row in weather_rows() if row[1].id in {"W0", "W2", "W3", "W4"}]
    cold = suggest_with(monkeypatch, Weather("cold", 16), rows=few)
    assert cold.label == "Picks for lunch" and cold.weather.condition == "cold"
    normal = suggest_with(monkeypatch, Weather("normal", 26))
    assert normal.label == "Picks for lunch" and names(normal.dishes) == names(plain.dishes)
    assert normal.weather.model_dump() == {"condition": "normal", "temp_c": 26}


def test_rain_label_and_a_failing_lookup(monkeypatch):
    rain = suggest_with(monkeypatch, Weather("rain", 24))  # Four North Indian dishes: enough for rain.
    assert rain.label == "Rainy day picks" and [i.restaurant.cuisine for i in rain.dishes[:4]] == ["North Indian"] * 4
    def broken(city):
        raise RuntimeError("weather down")
    result = suggest_with(monkeypatch, broken)
    assert result.weather is None and result.label == "Picks for lunch"
