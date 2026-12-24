"""Deterministic order timeline; no process-local timers or worker required."""
from datetime import datetime, timedelta, timezone


TIMELINE = ((0, "PLACED"), (15, "ACCEPTED"), (35, "PREPARING"),
            (90, "OUT_FOR_DELIVERY"), (150, "DELIVERED"))
TERMINAL_STATUSES = {"DELIVERED", "CANCELLED"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def due_transitions(placed_at: datetime, now: datetime) -> list[tuple[str, datetime]]:
    """Include every elapsed transition with its scheduled, timezone-aware time."""
    if placed_at.utcoffset() is None or now.utcoffset() is None:
        raise ValueError("The order clock must be timezone-aware.")
    return [(status, placed_at + timedelta(seconds=seconds))
            for seconds, status in TIMELINE if placed_at + timedelta(seconds=seconds) <= now]


def estimated_delivery_at(placed_at: datetime) -> datetime:
    """The simulator's delivery deadline, separate from commerce travel/prep ETA."""
    return placed_at + timedelta(seconds=TIMELINE[-1][0])


def next_status_at(placed_at: datetime, status: str) -> datetime | None:
    """When the simulator moves this order to its next stage; None once delivered or cancelled."""
    if status in TERMINAL_STATUSES:
        return None
    stages = [name for _, name in TIMELINE]
    return placed_at + timedelta(seconds=TIMELINE[stages.index(status) + 1][0])
