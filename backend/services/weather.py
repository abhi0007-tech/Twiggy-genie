"""Current weather for the dataset's cities, for GET /api/suggestions only.

Open-Meteo's forecast API needs no key. Only a city's fixed coordinates are sent,
never anything about the user. Any failure, timeout, odd reply or unknown city
means no weather, and suggestions behave exactly as without it.
"""
from collections.abc import Callable
from dataclasses import dataclass
import logging
import math
import threading
import time

import httpx

logger = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_SECONDS = 5.0
CACHE_SECONDS = 15 * 60
# A failure is remembered briefly, so a slow or down API does not add the timeout to every request.
FAILURE_CACHE_SECONDS = 60

# The six cities in the dataset; each point is the average of that city's restaurant
# coordinates in the data, rounded to two decimals.
CITY_COORDINATES = {
    "Bengaluru": (12.97, 77.59),
    "Chennai": (13.07, 80.27),
    "Delhi": (28.62, 77.21),
    "Hyderabad": (17.39, 78.48),
    "Mumbai": (19.06, 72.88),
    "Pune": (18.51, 73.87),
}

HOT_C = 32
COLD_C = 18
# WMO weather codes: drizzle 51-57, rain 61-67, rain showers 80-82, thunderstorm 95-99.
RAIN_CODES = frozenset([*range(51, 58), *range(61, 68), 80, 81, 82, 95, 96, 99])


@dataclass(frozen=True)
class Weather:
    condition: str  # "rain", "hot", "cold" or "normal"
    temp_c: int


def classify(temp_c: float, precipitation_mm: float, code: int) -> str:
    """Rain first (any precipitation, drizzle or thunderstorm), then hot, then cold."""
    if precipitation_mm > 0 or code in RAIN_CODES:
        return "rain"
    if temp_c >= HOT_C:
        return "hot"
    if temp_c <= COLD_C:
        return "cold"
    return "normal"


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def parse(payload) -> Weather | None:
    """The `current` block of an Open-Meteo reply, or None when anything is missing or odd."""
    current = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(current, dict):
        return None
    temp = _number(current.get("temperature_2m"))
    rain = _number(current.get("precipitation"))
    code = _number(current.get("weather_code"))
    if temp is None or rain is None or code is None:
        return None
    return Weather(condition=classify(temp, rain, int(code)), temp_c=round(temp))


def http_get(params: dict) -> dict:
    response = httpx.get(URL, params=params, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


class WeatherSource:
    """Looks up a city's current weather, cached per city for 15 minutes."""

    def __init__(self, get: Callable[[dict], dict] = http_get, clock: Callable[[], float] = time.monotonic):
        self._get = get
        self._clock = clock
        self._cache: dict[str, tuple[float, Weather | None]] = {}
        self._lock = threading.Lock()

    def __call__(self, city: str) -> Weather | None:
        point = CITY_COORDINATES.get(city)
        if point is None:
            return None
        with self._lock:
            # One lookup per city at a time; others wait and then read the cache.
            cached = self._cache.get(city)
            if cached is not None and self._clock() < cached[0]:
                return cached[1]
            try:
                weather = parse(self._get({"latitude": point[0], "longitude": point[1],
                                           "current": "temperature_2m,precipitation,weather_code"}))
                if weather is None:
                    logger.warning("Weather lookup for %s failed: unexpected reply", city)
            except Exception as error:  # Timeout, network, HTTP status or a reply that is not JSON.
                weather = None
                # Only the exception class or the HTTP status: never the URL, reply or message.
                reason = (f"HTTP {error.response.status_code}" if isinstance(error, httpx.HTTPStatusError)
                          else type(error).__name__)
                logger.warning("Weather lookup for %s failed: %s", city, reason)
            ttl = CACHE_SECONDS if weather is not None else FAILURE_CACHE_SECONDS
            self._cache[city] = (self._clock() + ttl, weather)
            return weather


weather_source = WeatherSource()
