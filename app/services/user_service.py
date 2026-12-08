"""User registration and profile retrieval service."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import User
from app.database.repositories import UserRepository


@dataclass(frozen=True, slots=True)
class RegistrationResult:
    """Result returned when registering or fetching a Telegram user."""

    user: User
    is_new_user: bool


class UserService:
    """Handles user lifecycle operations inside database transactions."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def register_or_update_user(
        self,
        *,
        telegram_id: int,
        username: str | None,
        first_name: str,
        last_name: str | None,
        default_timezone: str = "Asia/Phnom_Penh",
    ) -> RegistrationResult:
        """Register a Telegram user on first interaction or sync profile updates."""
        safe_first_name = (first_name or "Telegram User").strip()[:128]
        safe_last_name = last_name.strip()[:128] if last_name else None
        safe_username = username.strip()[:64] if username else None

        async with self._session_factory() as session:
            async with session.begin():
                repo = UserRepository(session)
                user, is_new = await repo.upsert_telegram_user(
                    telegram_id=telegram_id,
                    username=safe_username,
                    first_name=safe_first_name,
                    last_name=safe_last_name,
                    timezone=default_timezone,
                )
            await session.refresh(user)
            return RegistrationResult(user=user, is_new_user=is_new)

    async def get_user_by_telegram_id(self, telegram_id: int) -> User | None:
        """Fetch an existing user by Telegram ID without modifying records."""
        async with self._session_factory() as session:
            repo = UserRepository(session)
            return await repo.get_by_telegram_id(telegram_id)
