"""Timezone and datetime formatting utilities."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def to_user_timezone(dt: datetime, tz_name: str = "Asia/Phnom_Penh") -> datetime:
    """Convert a datetime to the user's IANA timezone."""
    try:
        target_tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        target_tz = ZoneInfo("Asia/Phnom_Penh")

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(target_tz)


def format_datetime_for_user(
    dt: datetime,
    tz_name: str = "Asia/Phnom_Penh",
    fmt: str = "%Y-%m-%d %H:%M:%S",
) -> str:
    """Format a UTC datetime string in the user's local timezone."""
    local_dt = to_user_timezone(dt, tz_name)
    return local_dt.strftime(fmt)
