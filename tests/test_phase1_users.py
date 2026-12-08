"""Phase 1 unit tests for configuration, user repository, and core handlers."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError

from app.config import Settings, normalize_database_url
from app.database.models import User
from app.database.repositories import UserRepository
from app.handlers.start import (
    cmd_help,
    cmd_id,
    cmd_menu,
    cmd_start,
    handle_main_menu_buttons,
    handle_unknown_command,
)
from app.keyboards.main_menu import BTN_WEEKLY_PLAN
from app.services.user_service import RegistrationResult
from app.utils.datetime_utils import format_datetime_for_user


def test_normalize_database_url() -> None:
    assert (
        normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql+asyncpg://user:pass@host:5432/db"
    )
    assert (
        normalize_database_url("postgresql://user:pass@host:5432/db")
        == "postgresql+asyncpg://user:pass@host:5432/db"
    )
    assert (
        normalize_database_url("postgresql+asyncpg://user:pass@host:5432/db")
        == "postgresql+asyncpg://user:pass@host:5432/db"
    )


def test_format_datetime_for_phnom_penh() -> None:
    utc_dt = datetime(2026, 12, 8, 14, 30, 0, tzinfo=timezone.utc)
    # Asia/Phnom_Penh is UTC+7 -> 21:30:00
    assert format_datetime_for_user(utc_dt, "Asia/Phnom_Penh") == "2026-12-08 21:30:00"


@pytest.mark.asyncio
async def test_upsert_creates_new_user_when_not_found() -> None:
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.begin_nested = MagicMock(
        return_value=MagicMock(
            __aenter__=AsyncMock(return_value=None),
            __aexit__=AsyncMock(return_value=False),
        )
    )

    repo = UserRepository(session)
    repo.get_by_telegram_id = AsyncMock(return_value=None)  # type: ignore[method-assign]

    user, is_new = await repo.upsert_telegram_user(
        telegram_id=123456789,
        username="dara_dev",
        first_name="Dara",
        last_name="Sok",
        timezone="Asia/Phnom_Penh",
    )

    assert is_new is True
    assert user.telegram_id == 123456789
    assert user.username == "dara_dev"
    assert user.timezone == "Asia/Phnom_Penh"
    session.add.assert_called_once()
    session.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_upsert_updates_existing_user_without_duplicate() -> None:
    existing_user = User(
        id=1,
        telegram_id=123456789,
        username="old_name",
        first_name="Old",
        last_name=None,
        timezone="Asia/Phnom_Penh",
        is_active=True,
    )
    session = MagicMock()
    session.add = MagicMock()

    repo = UserRepository(session)
    repo.get_by_telegram_id = AsyncMock(return_value=existing_user)  # type: ignore[method-assign]

    user, is_new = await repo.upsert_telegram_user(
        telegram_id=123456789,
        username="new_name",
        first_name="New",
        last_name="User",
        timezone="Asia/Phnom_Penh",
    )

    assert is_new is False
    assert user is existing_user
    assert user.username == "new_name"
    assert user.first_name == "New"
    assert user.last_name == "User"
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_upsert_handles_concurrent_integrity_error() -> None:
    winner = User(
        id=1,
        telegram_id=987654321,
        username="race_user",
        first_name="Race",
        last_name=None,
        timezone="Asia/Phnom_Penh",
        is_active=True,
    )
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate key"))
    )
    session.begin_nested = MagicMock(
        return_value=MagicMock(
            __aenter__=AsyncMock(return_value=None),
            __aexit__=AsyncMock(return_value=False),
        )
    )

    repo = UserRepository(session)
    repo.get_by_telegram_id = AsyncMock(side_effect=[None, winner])  # type: ignore[method-assign]

    user, is_new = await repo.upsert_telegram_user(
        telegram_id=987654321,
        username="race_user",
        first_name="Race",
        last_name=None,
    )

    assert is_new is False
    assert user is winner


@pytest.mark.asyncio
async def test_cmd_start_registers_and_escapes_html() -> None:
    fake_user = User(
        id=1,
        telegram_id=555000111,
        username="sok_test",
        first_name="<Sok>",
        last_name=None,
        timezone="Asia/Phnom_Penh",
        is_active=True,
        created_at=datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc),
    )
    message = MagicMock()
    message.from_user = SimpleNamespace(
        id=555000111,
        username="sok_test",
        first_name="<Sok>",
        last_name=None,
    )
    message.answer = AsyncMock()
    settings = Settings(
        bot_token="123:test",
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        default_timezone="Asia/Phnom_Penh",
        log_level="INFO",
    )

    with patch("app.handlers.start.UserService") as mock_service_cls:
        mock_service_cls.return_value.register_or_update_user = AsyncMock(
            return_value=RegistrationResult(user=fake_user, is_new_user=True)
        )
        await cmd_start(message, MagicMock(), settings)

    assert message.answer.await_count == 2
    first_reply = message.answer.await_args_list[0].args[0]
    assert "&lt;Sok&gt;" in first_reply
    assert "Welcome," in first_reply


@pytest.mark.asyncio
async def test_cmd_help_menu_id_and_unknown_commands() -> None:
    message = MagicMock()
    message.chat = SimpleNamespace(id=555000111)
    message.from_user = SimpleNamespace(
        id=555000111,
        username="dara",
        first_name="Dara",
        last_name=None,
    )
    message.text = "/unknowncmd"
    message.answer = AsyncMock()

    await cmd_help(message)
    assert "/start" in message.answer.await_args.args[0]

    await cmd_menu(message)
    assert message.answer.await_count == 3

    await handle_unknown_command(message)
    assert "Unknown command" in message.answer.await_args.args[0]

    message.text = BTN_WEEKLY_PLAN
    await handle_main_menu_buttons(message)
    assert "Phase 3" in message.answer.await_args.args[0]

    fake_user = User(
        id=1,
        telegram_id=555000111,
        username="dara",
        first_name="Dara",
        last_name=None,
        timezone="Asia/Phnom_Penh",
        is_active=True,
        created_at=datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc),
    )
    settings = Settings(
        bot_token="123:test",
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        default_timezone="Asia/Phnom_Penh",
        log_level="INFO",
    )
    with patch("app.handlers.start.UserService") as mock_service_cls:
        mock_service_cls.return_value.register_or_update_user = AsyncMock(
            return_value=RegistrationResult(user=fake_user, is_new_user=False)
        )
        await cmd_id(message, MagicMock(), settings)

    id_reply = message.answer.await_args.args[0]
    assert "555000111" in id_reply
    assert "Asia/Phnom_Penh" in id_reply
