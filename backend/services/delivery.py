from math import asin, cos, radians, sin, sqrt


EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    start, end = radians(lat1), radians(lat2)
    delta_lat, delta_lng = end - start, radians(lng2 - lng1)
    value = sin(delta_lat / 2) ** 2 + cos(start) * cos(end) * sin(delta_lng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(min(1.0, max(0.0, value))))


def delivery_minutes(prep_minutes: int, restaurant_lat: float, restaurant_lng: float,
                     address_lat: float, address_lng: float) -> float:
    return prep_minutes + haversine_km(restaurant_lat, restaurant_lng, address_lat, address_lng) * 60 / 25
