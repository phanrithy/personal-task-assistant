"""Application entry point for the Personal Task & Productivity Assistant Bot."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings, get_settings
from app.database.connection import (
    check_db_connection,
    create_engine_and_sessionmaker,
    dispose_db,
)
from app.handlers.daily_tasks import router as daily_tasks_router
from app.handlers.start import router as start_router


def configure_logging(log_level: str) -> None:
    """Configure structured console logging."""
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )


async def set_bot_commands(bot: Bot) -> None:
    """Register bot commands in Telegram's command menu."""
    commands = [
        BotCommand(command="start", description="Register and open main menu"),
        BotCommand(command="menu", description="Show the interactive main menu"),
        BotCommand(command="today", description="View today's daily tasks"),
        BotCommand(command="add", description="Add a new daily task"),
        BotCommand(command="cancel", description="Cancel active task input"),
        BotCommand(command="help", description="Show help and command list"),
        BotCommand(command="id", description="View your Telegram ID and profile"),
    ]
    await bot.set_my_commands(commands)


async def run_bot(settings: Settings) -> None:
    """Initialize dependencies, verify PostgreSQL, and start Telegram polling."""
    logger = logging.getLogger(__name__)
    engine: AsyncEngine
    engine, session_factory = create_engine_and_sessionmaker(settings.database_url)

    try:
        await check_db_connection(engine)
    except Exception:
        logger.exception(
            "Startup failed: unable to connect to PostgreSQL. "
            "Check DATABASE_URL and verify PostgreSQL is running."
        )
        await dispose_db(engine)
        raise

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp["session_factory"] = session_factory
    dp["settings"] = settings
    # Include daily_tasks_router before start_router so FSM states and task commands
    # are matched before start_router's catch-all fallback handlers.
    dp.include_router(daily_tasks_router)
    dp.include_router(start_router)

    @dp.startup()
    async def on_startup() -> None:
        await bot.delete_webhook(drop_pending_updates=False)
        await set_bot_commands(bot)
        me = await bot.get_me()
        logger.info("Bot started as @%s (id=%s)", me.username, me.id)

    @dp.shutdown()
    async def on_shutdown() -> None:
        logger.info("Shutting down bot and releasing resources...")
        await dispose_db(engine)

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        await bot.session.close()
        await dispose_db(engine)


def main() -> None:
    """Synchronous CLI wrapper to start the async bot."""
    try:
        settings = get_settings()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        sys.exit(1)

    configure_logging(settings.log_level)
    try:
        asyncio.run(run_bot(settings))
    except (KeyboardInterrupt, SystemExit):
        logging.getLogger(__name__).info("Bot stopped by user or system signal.")


if __name__ == "__main__":
    main()
