"""Core navigation handlers: /start, /help, /menu, /id, unbuilt menu items, and fallback."""

from __future__ import annotations

import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.keyboards.main_menu import (
    MAIN_MENU_BUTTON_PHASE_MAP,
    build_main_menu_keyboard,
    build_menu_quick_inline_keyboard,
)
from app.services.user_service import UserService
from app.utils.datetime_utils import format_datetime_for_user

logger = logging.getLogger(__name__)

router = Router(name="start_and_navigation")


def _build_help_text() -> str:
    """Return formatted help text for implemented commands and menu options."""
    return (
        "<b>🤖 Personal Task &amp; Productivity Assistant</b>\n\n"
        "<b>Available Commands:</b>\n"
        "• /start — Register your account and open the main menu\n"
        "• /menu — Show the interactive main menu\n"
        "• /today — View today's tasks and browse other dates\n"
        "• /add — Create a new daily task step by step\n"
        "• /cancel — Cancel an active task creation/edit flow\n"
        "• /help — Show this help guide\n"
        "• /id — View your Telegram ID, chat ID, and profile status\n\n"
        "<b>Main Menu Buttons:</b>\n"
        "Use <b>📋 Daily Tasks</b> and <b>➕ Add New Task</b> to manage your daily tasks."
    )


def _format_profile_text(
    *,
    telegram_id: int,
    chat_id: int,
    username: str | None,
    first_name: str,
    timezone: str,
    registered_at_str: str,
) -> str:
    """Format user identity and PostgreSQL registration details safely."""
    safe_name = html.escape(first_name)
    username_display = f"@{html.escape(username)}" if username else "Not set"
    return (
        "<b>🆔 Your Account &amp; Telegram IDs</b>\n\n"
        f"• <b>Name:</b> {safe_name}\n"
        f"• <b>Username:</b> {username_display}\n"
        f"• <b>Telegram User ID:</b> <code>{telegram_id}</code>\n"
        f"• <b>Current Chat ID:</b> <code>{chat_id}</code>\n"
        f"• <b>Timezone:</b> <code>{html.escape(timezone)}</code>\n"
        f"• <b>Registered At:</b> <code>{registered_at_str}</code>"
    )


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    state: FSMContext | None = None,
) -> None:
    """Register the Telegram user in PostgreSQL and display the main menu."""
    if state is not None:
        await state.clear()
    tg_user = message.from_user
    if tg_user is None:
        return

    user_service = UserService(session_factory)
    try:
        result = await user_service.register_or_update_user(
            telegram_id=tg_user.id,
            username=tg_user.username,
            first_name=tg_user.first_name,
            last_name=tg_user.last_name,
            default_timezone=settings.default_timezone,
        )
    except SQLAlchemyError:
        logger.exception("Database error during /start for telegram_id=%s", tg_user.id)
        await message.answer(
            "⚠️ I could not connect to the database right now. "
            "Please check that PostgreSQL is running and try /start again."
        )
        return

    safe_name = html.escape(result.user.first_name)
    if result.is_new_user:
        greeting = (
            f"👋 Welcome, <b>{safe_name}</b>!\n\n"
            "Your Personal Task &amp; Productivity Assistant account has been created.\n"
            f"Default timezone: <code>{html.escape(result.user.timezone)}</code>"
        )
        logger.info("Registered new user telegram_id=%s", tg_user.id)
    else:
        greeting = (
            f"👋 Welcome back, <b>{safe_name}</b>!\n\n"
            "Your account is active and synced.\n"
            f"Timezone: <code>{html.escape(result.user.timezone)}</code>"
        )
        logger.info("Returning user telegram_id=%s started bot", tg_user.id)

    await message.answer(
        f"{greeting}\n\nUse the menu buttons below or send /help to view commands.",
        reply_markup=build_main_menu_keyboard(),
    )
    await message.answer(
        "Quick actions:",
        reply_markup=build_menu_quick_inline_keyboard(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext | None = None) -> None:
    """Send help instructions and available commands."""
    if state is not None:
        await state.clear()
    await message.answer(
        _build_help_text(),
        reply_markup=build_main_menu_keyboard(),
    )


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext | None = None) -> None:
    """Display the main menu keyboard and inline quick actions."""
    if state is not None:
        await state.clear()
    await message.answer(
        "📌 <b>Main Menu</b>\nChoose an action from the keyboard below:",
        reply_markup=build_main_menu_keyboard(),
    )
    await message.answer(
        "Quick actions:",
        reply_markup=build_menu_quick_inline_keyboard(),
    )


@router.message(Command("id"))
async def cmd_id(
    message: Message,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Display the user's Telegram ID, chat ID, and database registration info."""
    tg_user = message.from_user
    if tg_user is None:
        return

    user_service = UserService(session_factory)
    try:
        result = await user_service.register_or_update_user(
            telegram_id=tg_user.id,
            username=tg_user.username,
            first_name=tg_user.first_name,
            last_name=tg_user.last_name,
            default_timezone=settings.default_timezone,
        )
    except SQLAlchemyError:
        logger.exception("Database error during /id for telegram_id=%s", tg_user.id)
        await message.answer(
            "🆔 <b>Telegram IDs (Offline Fallback)</b>\n\n"
            f"• <b>Telegram User ID:</b> <code>{tg_user.id}</code>\n"
            f"• <b>Current Chat ID:</b> <code>{message.chat.id}</code>\n\n"
            "⚠️ Database profile lookup failed; check PostgreSQL connection."
        )
        return

    registered_at_str = format_datetime_for_user(
        result.user.created_at,
        result.user.timezone,
    )
    await message.answer(
        _format_profile_text(
            telegram_id=result.user.telegram_id,
            chat_id=message.chat.id,
            username=result.user.username,
            first_name=result.user.first_name,
            timezone=result.user.timezone,
            registered_at_str=registered_at_str,
        ),
        reply_markup=build_main_menu_keyboard(),
    )


@router.callback_query(F.data == "menu:help")
async def cb_menu_help(callback: CallbackQuery) -> None:
    """Handle inline Help button press."""
    try:
        if callback.message is not None:
            await callback.message.answer(_build_help_text())
        await callback.answer()
    except TelegramAPIError:
        logger.exception("Failed to send help message from inline callback")


@router.callback_query(F.data == "menu:id")
async def cb_menu_id(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Handle inline Profile & ID button press."""
    tg_user = callback.from_user
    if callback.message is None:
        await callback.answer()
        return

    user_service = UserService(session_factory)
    try:
        result = await user_service.register_or_update_user(
            telegram_id=tg_user.id,
            username=tg_user.username,
            first_name=tg_user.first_name,
            last_name=tg_user.last_name,
            default_timezone=settings.default_timezone,
        )
        registered_at_str = format_datetime_for_user(
            result.user.created_at,
            result.user.timezone,
        )
        await callback.message.answer(
            _format_profile_text(
                telegram_id=result.user.telegram_id,
                chat_id=callback.message.chat.id,
                username=result.user.username,
                first_name=result.user.first_name,
                timezone=result.user.timezone,
                registered_at_str=registered_at_str,
            )
        )
    except SQLAlchemyError:
        logger.exception("Database error in menu:id callback for telegram_id=%s", tg_user.id)
        await callback.message.answer(
            "⚠️ Database is temporarily unavailable. Please try again shortly."
        )
    finally:
        await callback.answer()


@router.message(F.text.in_(MAIN_MENU_BUTTON_PHASE_MAP.keys()))
async def handle_main_menu_buttons(message: Message) -> None:
    """Respond clearly when a user taps a main menu button for a future phase."""
    if message.text is None:
        return
    response_text = MAIN_MENU_BUTTON_PHASE_MAP[message.text]
    await message.answer(response_text, reply_markup=build_main_menu_keyboard())


@router.message(F.text.startswith("/"))
async def handle_unknown_command(message: Message) -> None:
    """Handle unrecognized slash commands gracefully."""
    command_token = (message.text or "").split()[0]
    await message.answer(
        f"❓ Unknown command: <code>{html.escape(command_token)}</code>\n\n"
        "Send /help to see the supported commands or /menu to open the main menu.",
        reply_markup=build_main_menu_keyboard(),
    )


@router.message()
async def handle_fallback_message(message: Message) -> None:
    """Handle unexpected non-command messages gracefully."""
    await message.answer(
        "💡 Please use the Main Menu buttons below, or send /help to see available commands.",
        reply_markup=build_main_menu_keyboard(),
    )
