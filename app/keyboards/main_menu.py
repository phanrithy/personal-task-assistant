"""Main menu reply keyboard and inline helper keyboards."""

from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_DAILY_TASKS = "📋 Daily Tasks"
BTN_WEEKLY_PLAN = "📅 Weekly Plan"
BTN_ADD_TASK = "➕ Add New Task"
BTN_REMINDERS = "⏰ My Reminders"
BTN_REPORTS = "📊 Progress Reports"
BTN_SETTINGS = "⚙️ Settings"

# Buttons whose modules are scheduled for Phases 3–6.
MAIN_MENU_BUTTON_PHASE_MAP: dict[str, str] = {
    BTN_WEEKLY_PLAN: (
        "📅 <b>Weekly Plan</b>\n"
        "Weekly planning (Monday–Sunday) and progress tracking will be unlocked in <b>Phase 3</b>."
    ),
    BTN_REMINDERS: (
        "⏰ <b>My Reminders</b>\n"
        "Database-backed reminder scheduling and custom notifications will be unlocked in <b>Phase 4</b>."
    ),
    BTN_REPORTS: (
        "📊 <b>Progress Reports</b>\n"
        "Automated daily and weekly productivity reports will be unlocked in <b>Phase 6</b>."
    ),
    BTN_SETTINGS: (
        "⚙️ <b>Settings</b>\n"
        "User preferences for reminders and report schedules will be expanded in <b>Phases 4 &amp; 6</b>."
    ),
}


def build_main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Build the persistent Telegram reply keyboard for the main menu."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BTN_DAILY_TASKS),
                KeyboardButton(text=BTN_WEEKLY_PLAN),
            ],
            [
                KeyboardButton(text=BTN_ADD_TASK),
                KeyboardButton(text=BTN_REMINDERS),
            ],
            [
                KeyboardButton(text=BTN_REPORTS),
                KeyboardButton(text=BTN_SETTINGS),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Choose an option or type a command...",
    )


def build_menu_quick_inline_keyboard() -> InlineKeyboardMarkup:
    """Build inline buttons attached to /menu and /start responses."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🆔 My Profile & ID", callback_data="menu:id"),
                InlineKeyboardButton(text="❓ Help & Commands", callback_data="menu:help"),
            ],
        ]
    )
