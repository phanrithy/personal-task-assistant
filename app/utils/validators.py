"""Input parsing and validation helpers for tasks, dates, and times."""

from __future__ import annotations

from datetime import date, time, timedelta
import re

from app.utils.datetime_utils import to_user_timezone, utc_now

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def get_user_today(tz_name: str = "Asia/Phnom_Penh") -> date:
    """Return today's local date in the user's timezone."""
    return to_user_timezone(utc_now(), tz_name).date()


def validate_task_title(raw_title: str) -> str:
    """Validate and normalize a task title (1 to 200 characters)."""
    title = raw_title.strip()
    if not title:
        raise ValueError("Task title cannot be empty.")
    if len(title) > 200:
        raise ValueError("Task title must be 200 characters or fewer.")
    return title


def validate_task_description(raw_description: str) -> str | None:
    """Validate optional task description (max 1000 characters)."""
    text = raw_description.strip()
    if not text or text.lower() in {"skip", "-", "none"}:
        return None
    if len(text) > 1000:
        raise ValueError("Task description must be 1000 characters or fewer.")
    return text


def validate_task_category(raw_category: str) -> str | None:
    """Validate optional task category (max 64 characters)."""
    text = raw_category.strip()
    if not text or text.lower() in {"skip", "-", "none"}:
        return None
    if len(text) > 64:
        raise ValueError("Category name must be 64 characters or fewer.")
    return text


def parse_task_date(raw_date: str, tz_name: str = "Asia/Phnom_Penh") -> date:
    """Parse 'today', 'tomorrow', or YYYY-MM-DD into a date object."""
    text = raw_date.strip().lower()
    today = get_user_today(tz_name)
    if text == "today":
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)

    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(
            "Invalid date format. Please use YYYY-MM-DD (e.g., 2026-12-10), "
            "'today', or 'tomorrow'."
        ) from exc


def parse_optional_time(raw_time: str) -> time | None:
    """Parse HH:MM (24-hour) time or 'skip' into a time object or None."""
    text = raw_time.strip().lower()
    if text in {"skip", "-", "none", ""}:
        return None

    match = _TIME_RE.match(text)
    if not match:
        raise ValueError(
            "Invalid time format. Please use 24-hour HH:MM format "
            "(e.g., 09:00 or 14:30), or type 'skip'."
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    return time(hour=hour, minute=minute)


def validate_time_range(start_time: time | None, end_time: time | None) -> None:
    """Ensure end_time is strictly after start_time when both are provided."""
    if end_time is not None and start_time is None:
        raise ValueError("Cannot set an end time without a start time.")
    if start_time is not None and end_time is not None and end_time <= start_time:
        raise ValueError("End time must be later than start time.")
