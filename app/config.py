"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


def normalize_database_url(raw_url: str) -> str:
    """Normalize PostgreSQL URLs to use the asyncpg driver for SQLAlchemy."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    return url


@dataclass(frozen=True, slots=True)
class Settings:
    """Immutable application settings."""

    bot_token: str
    database_url: str
    default_timezone: str
    log_level: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and validate application settings from .env and environment."""
    load_dotenv()

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if not bot_token or bot_token == "your_telegram_bot_token_here":
        raise ValueError(
            "BOT_TOKEN is missing or still set to the placeholder value. "
            "Set your real Telegram bot token in .env."
        )

    raw_database_url = os.getenv("DATABASE_URL", "").strip()
    if not raw_database_url:
        raise ValueError(
            "DATABASE_URL is missing. Set a valid PostgreSQL connection URL in .env."
        )
    database_url = normalize_database_url(raw_database_url)

    default_timezone = os.getenv("DEFAULT_TIMEZONE", "Asia/Phnom_Penh").strip()
    try:
        ZoneInfo(default_timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(
            f"Invalid DEFAULT_TIMEZONE '{default_timezone}'. "
            "Use a valid IANA timezone such as 'Asia/Phnom_Penh'."
        ) from exc

    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    if log_level not in valid_levels:
        raise ValueError(
            f"Invalid LOG_LEVEL '{log_level}'. Choose one of: {', '.join(sorted(valid_levels))}."
        )

    return Settings(
        bot_token=bot_token,
        database_url=database_url,
        default_timezone=default_timezone,
        log_level=log_level,
    )
