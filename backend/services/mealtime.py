"""India local time and its meal-time bucket. Pure: no database, no model.

All six dataset cities are in India, which keeps one offset all year (no daylight
saving), so a fixed UTC+05:30 is exact and needs no time-zone database.
"""
from datetime import datetime, timedelta, timezone

INDIA = timezone(timedelta(hours=5, minutes=30), "IST")

# (first hour, hour it ends before, bucket, label). Any other hour is late night.
BUCKETS = (
    (6, 11, "breakfast", "Breakfast"),
    (11, 15, "lunch", "Lunch"),
    (15, 18, "snacks", "Snacks"),
    (18, 23, "dinner", "Dinner"),
)
LATE_NIGHT = ("late_night", "Late night")


def india_now(now: datetime) -> datetime:
    """`now` (timezone-aware) as India local time."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("A timezone-aware time is required.")
    return now.astimezone(INDIA)


def meal_bucket(local: datetime) -> tuple[str, str]:
    """(bucket, label) for an India local time: breakfast 6-11, lunch 11-15,
    snacks 15-18, dinner 18-23, late night otherwise."""
    for start, end, bucket, label in BUCKETS:
        if start <= local.hour < end:
            return bucket, label
    return LATE_NIGHT
