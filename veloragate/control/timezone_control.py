"""Timezone conversion helpers for presentation-only timestamps."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo


SINGAPORE_TIME_ZONE = ZoneInfo("Asia/Singapore")


def utc_to_singapore(value: datetime) -> datetime:
    """Treat naive database datetimes as UTC and return an aware SGT value."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.astimezone(SINGAPORE_TIME_ZONE)
