"""Phase 2 handlers for Daily Task Management (CRUD, completion, postponement, pagination)."""

from __future__ import annotations

from datetime import date, time, timedelta
import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import Task, TaskPriority, TaskStatus
from app.keyboards.main_menu import BTN_ADD_TASK, BTN_DAILY_TASKS, build_main_menu_keyboard
from app.keyboards.task_menu import (
    PRIORITY_BADGE,
    STATUS_BADGE,
    build_cancel_only_keyboard,
    build_daily_tasks_keyboard,
    build_delete_confirm_keyboard,
    build_edit_fields_keyboard,
    build_edit_priority_keyboard,
    build_edit_status_keyboard,
    build_fsm_category_keyboard,
    build_fsm_date_keyboard,
    build_fsm_priority_keyboard,
    build_postpone_keyboard,
    build_skip_cancel_keyboard,
    build_task_detail_keyboard,
)
from app.services.task_service import DailyTasksPage, TaskService
from app.utils.validators import (
    get_user_today,
    parse_optional_time,
    parse_task_date,
    validate_task_category,
    validate_task_description,
    validate_task_title,
    validate_time_range,
)

logger = logging.getLogger(__name__)

router = Router(name="daily_tasks")


class AddTaskStates(StatesGroup):
    """FSM states for creating a new daily task."""

    waiting_title = State()
    waiting_description = State()
    waiting_date = State()
    waiting_start_time = State()
    waiting_end_time = State()
    waiting_priority = State()
    waiting_category = State()


class ViewDateStates(StatesGroup):
    """FSM state for jumping to a chosen calendar date."""

    waiting_date = State()


class EditTaskStates(StatesGroup):
    """FSM states for editing individual task fields."""

    waiting_title = State()
    waiting_description = State()
    waiting_date = State()
    waiting_times = State()
    waiting_category = State()


class PostponeTaskStates(StatesGroup):
    """FSM state for entering a custom postpone target date."""

    waiting_custom_date = State()


def _format_daily_list_text(page_data: DailyTasksPage, today: date) -> str:
    """Format the daily task overview header."""
    date_label = page_data.target_date.strftime("%a, %d %b %Y")
    if page_data.target_date == today:
        day_tag = " (Today)"
    elif page_data.target_date == today + timedelta(days=1):
        day_tag = " (Tomorrow)"
    elif page_data.target_date == today - timedelta(days=1):
        day_tag = " (Yesterday)"
    else:
        day_tag = ""

    counts = page_data.status_counts
    total = counts.get("total", 0)
    completed = counts.get(TaskStatus.COMPLETED.value, 0)
    pending_like = (
        counts.get(TaskStatus.PENDING.value, 0)
        + counts.get(TaskStatus.IN_PROGRESS.value, 0)
        + counts.get(TaskStatus.POSTPONED.value, 0)
    )

    header = (
        f"📋 <b>Tasks for {date_label}{day_tag}</b>\n"
        f"Total: <b>{total}</b> | ✅ Done: <b>{completed}</b> | ⏳ Open: <b>{pending_like}</b>"
    )
    if total == 0:
        return (
            f"{header}\n\n"
            "No tasks scheduled for this date yet.\n"
            "Tap <b>➕ Add Task for This Date</b> below to create one."
        )
    return f"{header}\n\nTap any task below to view details, complete, edit, postpone, or delete:"


def _format_task_detail_text(task: Task) -> str:
    """Format a complete task card safely with HTML escaping."""
    s_icon = STATUS_BADGE.get(task.status, "•")
    p_icon = PRIORITY_BADGE.get(task.priority, "")
    status_label = task.status.replace("_", " ").title()
    priority_label = task.priority.title()

    if task.start_time and task.end_time:
        time_display = f"{task.start_time.strftime('%H:%M')} - {task.end_time.strftime('%H:%M')}"
    elif task.start_time:
        time_display = task.start_time.strftime("%H:%M")
    else:
        time_display = "All day / Not set"

    category_display = html.escape(task.category) if task.category else "None"
    desc_display = html.escape(task.description) if task.description else "<i>No description</i>"

    lines = [
        f"📌 <b>{html.escape(task.title)}</b>",
        "",
        f"• <b>Status:</b> {s_icon} {status_label}",
        f"• <b>Priority:</b> {p_icon} {priority_label}",
        f"• <b>Date:</b> <code>{task.task_date.isoformat()}</code>",
        f"• <b>Time:</b> <code>{time_display}</code>",
        f"• <b>Category:</b> {category_display}",
    ]
    if task.postponed_from_date is not None:
        lines.append(
            f"• <b>Postponed From:</b> <code>{task.postponed_from_date.isoformat()}</code>"
        )
    lines.extend(["", f"<b>Description:</b>\n{desc_display}"])
    return "\n".join(lines)


async def _safe_edit_or_send(
    callback: CallbackQuery,
    text: str,
    reply_markup,
) -> None:
    """Update an existing inline message or fall back to sending a new message."""
    if callback.message is None:
        return
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            await callback.message.answer(text, reply_markup=reply_markup)


async def _show_daily_tasks_message(
    *,
    message: Message,
    telegram_id: int,
    target_date: date,
    page: int,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Fetch and send a paginated daily tasks message."""
    service = TaskService(session_factory)
    try:
        page_data = await service.get_daily_tasks_page(
            telegram_id=telegram_id,
            target_date=target_date,
            page=page,
        )
    except SQLAlchemyError:
        logger.exception("Database error loading tasks for telegram_id=%s", telegram_id)
        await message.answer("⚠️ Could not load tasks from PostgreSQL. Please try again.")
        return

    today = get_user_today(settings.default_timezone)
    await message.answer(
        _format_daily_list_text(page_data, today),
        reply_markup=build_daily_tasks_keyboard(page_data),
    )


async def _show_daily_tasks_callback(
    *,
    callback: CallbackQuery,
    target_date: date,
    page: int,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Fetch and render a paginated daily tasks inline view from a callback."""
    service = TaskService(session_factory)
    try:
        page_data = await service.get_daily_tasks_page(
            telegram_id=callback.from_user.id,
            target_date=target_date,
            page=page,
        )
    except SQLAlchemyError:
        logger.exception(
            "Database error loading tasks callback for telegram_id=%s",
            callback.from_user.id,
        )
        await callback.answer("Database error. Please try again.", show_alert=True)
        return

    today = get_user_today(settings.default_timezone)
    await _safe_edit_or_send(
        callback,
        _format_daily_list_text(page_data, today),
        build_daily_tasks_keyboard(page_data),
    )


# ---------------------------------------------------------------------------
# Entry points: /cancel, /today, Daily Tasks button, /add, Add New Task button
# ---------------------------------------------------------------------------


@router.message(Command("cancel"), StateFilter("*"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    """Cancel any active task creation, editing, or date-picking wizard."""
    current_state = await state.get_state()
    if current_state is None:
        await message.answer(
            "No active operation to cancel.",
            reply_markup=build_main_menu_keyboard(),
        )
        return
    await state.clear()
    await message.answer(
        "❌ Current action cancelled.",
        reply_markup=build_main_menu_keyboard(),
    )


@router.callback_query(F.data == "fsm:cancel", StateFilter("*"))
async def cb_fsm_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    """Cancel an active FSM workflow via inline Cancel button."""
    await state.clear()
    if callback.message is not None:
        await callback.message.answer(
            "❌ Cancelled. Use the Main Menu below anytime.",
            reply_markup=build_main_menu_keyboard(),
        )
    await callback.answer("Cancelled")


@router.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery) -> None:
    """Acknowledge informational pagination indicator buttons."""
    await callback.answer()


@router.message(Command("today"))
@router.message(F.text == BTN_DAILY_TASKS)
async def handle_view_today_tasks(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Display today's tasks in Asia/Phnom_Penh timezone."""
    if message.from_user is None:
        return
    await state.clear()
    today = get_user_today(settings.default_timezone)
    await _show_daily_tasks_message(
        message=message,
        telegram_id=message.from_user.id,
        target_date=today,
        page=1,
        session_factory=session_factory,
        settings=settings,
    )


@router.message(Command("add"))
@router.message(F.text == BTN_ADD_TASK)
async def handle_start_add_task(
    message: Message,
    state: FSMContext,
) -> None:
    """Start interactive daily task creation."""
    await state.clear()
    await state.set_state(AddTaskStates.waiting_title)
    await message.answer(
        "➕ <b>Create a New Task</b>\n\n"
        "Step 1/7 — Send the <b>task title</b> (1–200 characters).\n"
        "<i>Send /cancel anytime to abort.</i>",
        reply_markup=build_cancel_only_keyboard(),
    )


@router.callback_query(F.data.startswith("tadd:"))
async def cb_start_add_task_for_date(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Start task creation pre-filled with the currently viewed date."""
    if callback.data is None or callback.message is None:
        await callback.answer()
        return
    preset_date = callback.data.split(":", maxsplit=1)[1]
    await state.clear()
    await state.update_data(preset_date=preset_date)
    await state.set_state(AddTaskStates.waiting_title)
    await callback.message.answer(
        f"➕ <b>Create a New Task for <code>{preset_date}</code></b>\n\n"
        "Send the <b>task title</b> (1–200 characters).\n"
        "<i>Send /cancel anytime to abort.</i>",
        reply_markup=build_cancel_only_keyboard(),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# AddTaskStates FSM wizard
# ---------------------------------------------------------------------------


@router.message(AddTaskStates.waiting_title, F.text, ~F.text.startswith("/"))
async def process_add_title(message: Message, state: FSMContext) -> None:
    if message.text is None:
        return
    try:
        title = validate_task_title(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}\nPlease enter a valid task title:")
        return

    await state.update_data(title=title)
    await state.set_state(AddTaskStates.waiting_description)
    await message.answer(
        "Step 2/7 — Send an optional <b>description</b>, or tap <b>Skip</b>:",
        reply_markup=build_skip_cancel_keyboard(),
    )


@router.message(AddTaskStates.waiting_description, F.text, ~F.text.startswith("/"))
async def process_add_description_text(
    message: Message,
    state: FSMContext,
    settings: Settings,
) -> None:
    if message.text is None:
        return
    try:
        description = validate_task_description(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}\nPlease enter a shorter description or tap Skip:")
        return

    await _advance_after_description(message, state, description, settings)


@router.callback_query(AddTaskStates.waiting_description, F.data == "fsm:skip")
async def process_add_description_skip(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
) -> None:
    if callback.message is not None:
        await _advance_after_description(callback.message, state, None, settings)
    await callback.answer()


async def _advance_after_description(
    message: Message,
    state: FSMContext,
    description: str | None,
    settings: Settings,
) -> None:
    await state.update_data(description=description)
    data = await state.get_data()
    preset_date_str = data.get("preset_date")
    if preset_date_str:
        # Date was pre-selected from "Add Task for This Date"
        try:
            parsed = parse_task_date(preset_date_str, settings.default_timezone)
            await state.update_data(task_date=parsed.isoformat())
            await state.set_state(AddTaskStates.waiting_start_time)
            await message.answer(
                f"📅 Date set to <code>{parsed.isoformat()}</code>.\n\n"
                "Step 4/7 — Send an optional <b>start time</b> in 24-hour <code>HH:MM</code> "
                "format (e.g., <code>09:00</code> or <code>14:30</code>), or tap <b>Skip</b>:",
                reply_markup=build_skip_cancel_keyboard(),
            )
            return
        except ValueError:
            pass

    await state.set_state(AddTaskStates.waiting_date)
    await message.answer(
        "Step 3/7 — Choose the <b>task date</b> or type <code>YYYY-MM-DD</code> "
        "(e.g., <code>2026-12-10</code>):",
        reply_markup=build_fsm_date_keyboard(),
    )


@router.message(AddTaskStates.waiting_date, F.text, ~F.text.startswith("/"))
async def process_add_date_text(
    message: Message,
    state: FSMContext,
    settings: Settings,
) -> None:
    if message.text is None:
        return
    try:
        parsed_date = parse_task_date(message.text, settings.default_timezone)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return

    await state.update_data(task_date=parsed_date.isoformat())
    await state.set_state(AddTaskStates.waiting_start_time)
    await message.answer(
        f"📅 Date: <code>{parsed_date.isoformat()}</code>\n\n"
        "Step 4/7 — Send an optional <b>start time</b> (<code>HH:MM</code>, e.g. <code>09:00</code>), "
        "or tap <b>Skip</b>:",
        reply_markup=build_skip_cancel_keyboard(),
    )


@router.callback_query(AddTaskStates.waiting_date, F.data.startswith("fsm:date:"))
async def process_add_date_button(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
) -> None:
    if callback.data is None or callback.message is None:
        await callback.answer()
        return
    choice = callback.data.split(":")[-1]
    parsed_date = parse_task_date(choice, settings.default_timezone)
    await state.update_data(task_date=parsed_date.isoformat())
    await state.set_state(AddTaskStates.waiting_start_time)
    await callback.message.answer(
        f"📅 Date: <code>{parsed_date.isoformat()}</code>\n\n"
        "Step 4/7 — Send an optional <b>start time</b> (<code>HH:MM</code>, e.g. <code>09:00</code>), "
        "or tap <b>Skip</b>:",
        reply_markup=build_skip_cancel_keyboard(),
    )
    await callback.answer()


@router.message(AddTaskStates.waiting_start_time, F.text, ~F.text.startswith("/"))
async def process_add_start_time_text(message: Message, state: FSMContext) -> None:
    if message.text is None:
        return
    try:
        start_time = parse_optional_time(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return

    if start_time is None:
        await state.update_data(start_time=None, end_time=None)
        await state.set_state(AddTaskStates.waiting_priority)
        await message.answer(
            "Step 6/7 — Select the <b>task priority</b>:",
            reply_markup=build_fsm_priority_keyboard(),
        )
        return

    await state.update_data(start_time=start_time.strftime("%H:%M"))
    await state.set_state(AddTaskStates.waiting_end_time)
    await message.answer(
        f"🕒 Start time: <code>{start_time.strftime('%H:%M')}</code>\n\n"
        "Step 5/7 — Send an optional <b>end time</b> (<code>HH:MM</code>, after start time), "
        "or tap <b>Skip</b>:",
        reply_markup=build_skip_cancel_keyboard(),
    )


@router.callback_query(AddTaskStates.waiting_start_time, F.data == "fsm:skip")
async def process_add_start_time_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(start_time=None, end_time=None)
    await state.set_state(AddTaskStates.waiting_priority)
    if callback.message is not None:
        await callback.message.answer(
            "Step 6/7 — Select the <b>task priority</b>:",
            reply_markup=build_fsm_priority_keyboard(),
        )
    await callback.answer()


@router.message(AddTaskStates.waiting_end_time, F.text, ~F.text.startswith("/"))
async def process_add_end_time_text(message: Message, state: FSMContext) -> None:
    if message.text is None:
        return
    try:
        end_time = parse_optional_time(message.text)
        data = await state.get_data()
        start_str = data.get("start_time")
        start_time = parse_optional_time(start_str) if start_str else None
        validate_time_range(start_time, end_time)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return

    await state.update_data(
        end_time=end_time.strftime("%H:%M") if end_time else None
    )
    await state.set_state(AddTaskStates.waiting_priority)
    await message.answer(
        "Step 6/7 — Select the <b>task priority</b>:",
        reply_markup=build_fsm_priority_keyboard(),
    )


@router.callback_query(AddTaskStates.waiting_end_time, F.data == "fsm:skip")
async def process_add_end_time_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(end_time=None)
    await state.set_state(AddTaskStates.waiting_priority)
    if callback.message is not None:
        await callback.message.answer(
            "Step 6/7 — Select the <b>task priority</b>:",
            reply_markup=build_fsm_priority_keyboard(),
        )
    await callback.answer()


@router.callback_query(AddTaskStates.waiting_priority, F.data.startswith("fsm:prio:"))
async def process_add_priority_button(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.data is None or callback.message is None:
        await callback.answer()
        return
    priority = callback.data.split(":")[-1]
    await state.update_data(priority=priority)
    await state.set_state(AddTaskStates.waiting_category)
    await callback.message.answer(
        "Step 7/7 — Choose a <b>category</b>, type a custom one, or tap <b>Skip</b>:",
        reply_markup=build_fsm_category_keyboard(),
    )
    await callback.answer()


@router.message(AddTaskStates.waiting_priority, F.text, ~F.text.startswith("/"))
async def process_add_priority_text(message: Message, state: FSMContext) -> None:
    if message.text is None:
        return
    val = message.text.strip().lower()
    if val not in {p.value for p in TaskPriority}:
        await message.answer(
            "⚠️ Please choose <code>low</code>, <code>medium</code>, or <code>high</code>, "
            "or tap one of the priority buttons."
        )
        return
    await state.update_data(priority=val)
    await state.set_state(AddTaskStates.waiting_category)
    await message.answer(
        "Step 7/7 — Choose a <b>category</b>, type a custom one, or tap <b>Skip</b>:",
        reply_markup=build_fsm_category_keyboard(),
    )


@router.callback_query(AddTaskStates.waiting_category, F.data == "fsm:skip")
async def process_add_category_skip(
    callback: CallbackQuery,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if callback.message is not None:
        await _finalize_add_task(
            message=callback.message,
            telegram_user=callback.from_user,
            state=state,
            category=None,
            session_factory=session_factory,
            settings=settings,
        )
    await callback.answer()


@router.callback_query(AddTaskStates.waiting_category, F.data.startswith("fsm:cat:"))
async def process_add_category_button(
    callback: CallbackQuery,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if callback.data is None or callback.message is None:
        await callback.answer()
        return
    category = callback.data.split(":", maxsplit=2)[2]
    await _finalize_add_task(
        message=callback.message,
        telegram_user=callback.from_user,
        state=state,
        category=category,
        session_factory=session_factory,
        settings=settings,
    )
    await callback.answer()


@router.message(AddTaskStates.waiting_category, F.text, ~F.text.startswith("/"))
async def process_add_category_text(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        category = validate_task_category(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    await _finalize_add_task(
        message=message,
        telegram_user=message.from_user,
        state=state,
        category=category,
        session_factory=session_factory,
        settings=settings,
    )


async def _finalize_add_task(
    *,
    message: Message,
    telegram_user,
    state: FSMContext,
    category: str | None,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Persist the completed FSM task payload into PostgreSQL."""
    data = await state.get_data()
    task_date = date.fromisoformat(data["task_date"])
    start_time = parse_optional_time(data["start_time"]) if data.get("start_time") else None
    end_time = parse_optional_time(data["end_time"]) if data.get("end_time") else None

    service = TaskService(session_factory)
    try:
        task = await service.create_task(
            telegram_id=telegram_user.id,
            title=data["title"],
            description=data.get("description"),
            task_date=task_date,
            start_time=start_time,
            end_time=end_time,
            priority=data.get("priority", TaskPriority.MEDIUM.value),
            category=category,
            username=telegram_user.username,
            first_name=telegram_user.first_name,
            last_name=telegram_user.last_name,
            default_timezone=settings.default_timezone,
        )
    except (SQLAlchemyError, ValueError) as exc:
        logger.exception("Failed to create task for telegram_id=%s", telegram_user.id)
        await state.clear()
        await message.answer(
            f"⚠️ Could not save the task: {html.escape(str(exc))}",
            reply_markup=build_main_menu_keyboard(),
        )
        return

    await state.clear()
    await message.answer(
        "✅ <b>Task created successfully!</b>",
        reply_markup=build_main_menu_keyboard(),
    )
    await message.answer(
        _format_task_detail_text(task),
        reply_markup=build_task_detail_keyboard(task, task.task_date, page=1),
    )


# ---------------------------------------------------------------------------
# List navigation, date picker, and task detail views
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("dlist:"))
async def cb_daily_list(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Navigate across dates and pages of daily tasks."""
    if callback.data is None:
        await callback.answer()
        return
    _, date_iso, page_str = callback.data.split(":", maxsplit=2)
    target_date = date.fromisoformat(date_iso)
    page = max(1, int(page_str))
    await _show_daily_tasks_callback(
        callback=callback,
        target_date=target_date,
        page=page,
        session_factory=session_factory,
        settings=settings,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("dpick:"))
async def cb_pick_date(callback: CallbackQuery, state: FSMContext) -> None:
    """Prompt user to type any calendar date to view."""
    await state.clear()
    await state.set_state(ViewDateStates.waiting_date)
    if callback.message is not None:
        await callback.message.answer(
            "📅 Enter the date to view in <code>YYYY-MM-DD</code> format "
            "(or type <code>today</code> / <code>tomorrow</code>):",
            reply_markup=build_cancel_only_keyboard(),
        )
    await callback.answer()


@router.message(ViewDateStates.waiting_date, F.text, ~F.text.startswith("/"))
async def process_view_date_input(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        target_date = parse_task_date(message.text, settings.default_timezone)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return

    await state.clear()
    await _show_daily_tasks_message(
        message=message,
        telegram_id=message.from_user.id,
        target_date=target_date,
        page=1,
        session_factory=session_factory,
        settings=settings,
    )


@router.callback_query(F.data.startswith("tview:"))
async def cb_view_task_detail(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Show full task details and inline action buttons."""
    if callback.data is None:
        await callback.answer()
        return
    _, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=3)
    task_id = int(task_id_str)
    list_date = date.fromisoformat(date_iso)
    page = int(page_str)

    service = TaskService(session_factory)
    try:
        task = await service.get_task_for_user(
            telegram_id=callback.from_user.id,
            task_id=task_id,
        )
    except SQLAlchemyError:
        logger.exception("Database error loading task_id=%s", task_id)
        await callback.answer("Database error.", show_alert=True)
        return

    if task is None:
        await callback.answer("Task not found.", show_alert=True)
        return

    await _safe_edit_or_send(
        callback,
        _format_task_detail_text(task),
        build_task_detail_keyboard(task, list_date, page),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# Task actions: Complete / Mark Pending / Edit / Postpone / Delete
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("tact:"))
async def cb_task_action(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Handle Complete, Mark Pending, Edit menu, and Postpone menu actions."""
    if callback.data is None:
        await callback.answer()
        return
    _, action, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=4)
    task_id = int(task_id_str)
    list_date = date.fromisoformat(date_iso)
    page = int(page_str)
    service = TaskService(session_factory)

    try:
        if action in {"complete", "pending"}:
            new_status = (
                TaskStatus.COMPLETED.value
                if action == "complete"
                else TaskStatus.PENDING.value
            )
            task = await service.set_task_status(
                telegram_id=callback.from_user.id,
                task_id=task_id,
                new_status=new_status,
            )
            if task is None:
                await callback.answer("Task not found.", show_alert=True)
                return
            await _safe_edit_or_send(
                callback,
                _format_task_detail_text(task),
                build_task_detail_keyboard(task, list_date, page),
            )
            await callback.answer(
                "✅ Marked completed!" if action == "complete" else "🔄 Marked pending!"
            )
            return

        task = await service.get_task_for_user(
            telegram_id=callback.from_user.id,
            task_id=task_id,
        )
        if task is None:
            await callback.answer("Task not found.", show_alert=True)
            return

        if action == "edit":
            await _safe_edit_or_send(
                callback,
                f"✏️ <b>Editing:</b> {html.escape(task.title)}\n\nChoose a field to update:",
                build_edit_fields_keyboard(task.id, list_date, page),
            )
            await callback.answer()
            return

        if action == "postpone":
            await _safe_edit_or_send(
                callback,
                f"⏭ <b>Postpone Task:</b> {html.escape(task.title)}\n"
                f"Current date: <code>{task.task_date.isoformat()}</code>\n\n"
                "Choose a new date:",
                build_postpone_keyboard(task.id, list_date, page),
            )
            await callback.answer()
            return
    except SQLAlchemyError:
        logger.exception("Database error on task action=%s task_id=%s", action, task_id)
        await callback.answer("Database error. Please try again.", show_alert=True)


@router.callback_query(F.data.startswith("tdel:"))
async def cb_delete_task(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Confirm and execute user-scoped task deletion."""
    if callback.data is None:
        await callback.answer()
        return
    _, stage, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=4)
    task_id = int(task_id_str)
    list_date = date.fromisoformat(date_iso)
    page = int(page_str)
    service = TaskService(session_factory)

    try:
        if stage == "ask":
            task = await service.get_task_for_user(
                telegram_id=callback.from_user.id,
                task_id=task_id,
            )
            if task is None:
                await callback.answer("Task not found.", show_alert=True)
                return
            await _safe_edit_or_send(
                callback,
                f"🗑 <b>Delete Task?</b>\n\n"
                f"Are you sure you want to permanently delete:\n"
                f"<b>{html.escape(task.title)}</b>?",
                build_delete_confirm_keyboard(task.id, list_date, page),
            )
            await callback.answer()
            return

        if stage == "confirm":
            deleted = await service.delete_task(
                telegram_id=callback.from_user.id,
                task_id=task_id,
            )
            if not deleted:
                await callback.answer("Task already deleted or not found.", show_alert=True)
                return
            await callback.answer("🗑 Task deleted.")
            await _show_daily_tasks_callback(
                callback=callback,
                target_date=list_date,
                page=page,
                session_factory=session_factory,
                settings=settings,
            )
    except SQLAlchemyError:
        logger.exception("Database error deleting task_id=%s", task_id)
        await callback.answer("Database error. Please try again.", show_alert=True)


# ---------------------------------------------------------------------------
# Edit field handlers
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("tedit:"))
async def cb_edit_field_select(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Start editing a chosen task field."""
    if callback.data is None or callback.message is None:
        await callback.answer()
        return
    _, field, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=4)
    task_id = int(task_id_str)
    list_date = date.fromisoformat(date_iso)
    page = int(page_str)

    if field == "priority":
        await _safe_edit_or_send(
            callback,
            "🎯 Select the new <b>priority</b>:",
            build_edit_priority_keyboard(task_id, list_date, page),
        )
        await callback.answer()
        return

    if field == "status":
        await _safe_edit_or_send(
            callback,
            "🔄 Select the new <b>status</b>:",
            build_edit_status_keyboard(task_id, list_date, page),
        )
        await callback.answer()
        return

    await state.clear()
    await state.update_data(
        edit_task_id=task_id,
        edit_list_date=date_iso,
        edit_page=page,
    )

    prompts = {
        "title": (EditTaskStates.waiting_title, "📝 Send the new <b>task title</b> (1–200 chars):"),
        "desc": (
            EditTaskStates.waiting_description,
            "📄 Send the new <b>description</b> (or type <code>skip</code> to clear it):",
        ),
        "date": (
            EditTaskStates.waiting_date,
            "📅 Send the new <b>date</b> (<code>YYYY-MM-DD</code>, <code>today</code>, or <code>tomorrow</code>):",
        ),
        "time": (
            EditTaskStates.waiting_times,
            "🕒 Send the new time as <code>HH:MM - HH:MM</code> (e.g., <code>09:00 - 10:30</code>), "
            "a single start time <code>HH:MM</code>, or <code>skip</code> to clear times:",
        ),
        "category": (
            EditTaskStates.waiting_category,
            "🏷 Send the new <b>category</b> (or type <code>skip</code> to clear it):",
        ),
    }
    target_state, prompt_text = prompts[field]
    await state.set_state(target_state)
    await callback.message.answer(prompt_text, reply_markup=build_cancel_only_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("tprio:"))
async def cb_apply_edit_priority(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    if callback.data is None:
        await callback.answer()
        return
    _, priority, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=4)
    service = TaskService(session_factory)
    task = await service.update_task_fields(
        telegram_id=callback.from_user.id,
        task_id=int(task_id_str),
        priority=priority,
    )
    if task is None:
        await callback.answer("Task not found.", show_alert=True)
        return
    await _safe_edit_or_send(
        callback,
        _format_task_detail_text(task),
        build_task_detail_keyboard(task, date.fromisoformat(date_iso), int(page_str)),
    )
    await callback.answer("🎯 Priority updated!")


@router.callback_query(F.data.startswith("tstat:"))
async def cb_apply_edit_status(
    callback: CallbackQuery,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    if callback.data is None:
        await callback.answer()
        return
    _, status_val, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=4)
    service = TaskService(session_factory)
    task = await service.set_task_status(
        telegram_id=callback.from_user.id,
        task_id=int(task_id_str),
        new_status=status_val,
    )
    if task is None:
        await callback.answer("Task not found.", show_alert=True)
        return
    await _safe_edit_or_send(
        callback,
        _format_task_detail_text(task),
        build_task_detail_keyboard(task, date.fromisoformat(date_iso), int(page_str)),
    )
    await callback.answer("🔄 Status updated!")


async def _finish_edit_reply(message: Message, state: FSMContext, task: Task | None, list_date: date, page: int) -> None:
    await state.clear()
    if task is None:
        await message.answer(
            "⚠️ Task not found or no longer accessible.",
            reply_markup=build_main_menu_keyboard(),
        )
        return
    await message.answer(
        "✅ <b>Task updated!</b>",
        reply_markup=build_main_menu_keyboard(),
    )
    await message.answer(
        _format_task_detail_text(task),
        reply_markup=build_task_detail_keyboard(task, list_date, page),
    )


@router.message(EditTaskStates.waiting_title, F.text, ~F.text.startswith("/"))
async def process_edit_title(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        new_title = validate_task_title(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    data = await state.get_data()
    task = await TaskService(session_factory).update_task_fields(
        telegram_id=message.from_user.id,
        task_id=data["edit_task_id"],
        title=new_title,
    )
    await _finish_edit_reply(
        message, state, task, date.fromisoformat(data["edit_list_date"]), data["edit_page"]
    )


@router.message(EditTaskStates.waiting_description, F.text, ~F.text.startswith("/"))
async def process_edit_description(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        new_desc = validate_task_description(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    data = await state.get_data()
    task = await TaskService(session_factory).update_task_fields(
        telegram_id=message.from_user.id,
        task_id=data["edit_task_id"],
        description=new_desc,
        clear_description=(new_desc is None),
    )
    await _finish_edit_reply(
        message, state, task, date.fromisoformat(data["edit_list_date"]), data["edit_page"]
    )


@router.message(EditTaskStates.waiting_date, F.text, ~F.text.startswith("/"))
async def process_edit_date(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        new_date = parse_task_date(message.text, settings.default_timezone)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    data = await state.get_data()
    task = await TaskService(session_factory).update_task_fields(
        telegram_id=message.from_user.id,
        task_id=data["edit_task_id"],
        task_date=new_date,
    )
    await _finish_edit_reply(
        message, state, task, new_date, page=1
    )


@router.message(EditTaskStates.waiting_times, F.text, ~F.text.startswith("/"))
async def process_edit_times(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    if message.text is None or message.from_user is None:
        return
    raw = message.text.strip()
    start_time: time | None = None
    end_time: time | None = None
    try:
        if raw.lower() in {"skip", "clear", "none", "-"}:
            start_time = None
            end_time = None
        elif "-" in raw:
            parts = [p.strip() for p in raw.split("-", maxsplit=1)]
            start_time = parse_optional_time(parts[0])
            end_time = parse_optional_time(parts[1])
            validate_time_range(start_time, end_time)
        else:
            start_time = parse_optional_time(raw)
            end_time = None
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return

    data = await state.get_data()
    task = await TaskService(session_factory).update_task_fields(
        telegram_id=message.from_user.id,
        task_id=data["edit_task_id"],
        start_time=start_time,
        end_time=end_time,
        update_times=True,
    )
    await _finish_edit_reply(
        message, state, task, date.fromisoformat(data["edit_list_date"]), data["edit_page"]
    )


@router.message(EditTaskStates.waiting_category, F.text, ~F.text.startswith("/"))
async def process_edit_category(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        new_cat = validate_task_category(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return
    data = await state.get_data()
    task = await TaskService(session_factory).update_task_fields(
        telegram_id=message.from_user.id,
        task_id=data["edit_task_id"],
        category=new_cat,
        clear_category=(new_cat is None),
    )
    await _finish_edit_reply(
        message, state, task, date.fromisoformat(data["edit_list_date"]), data["edit_page"]
    )


# ---------------------------------------------------------------------------
# Postpone task handlers
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("tpost:"))
async def cb_postpone_task(
    callback: CallbackQuery,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Postpone a task by quick offset or prompt for custom date."""
    if callback.data is None or callback.message is None:
        await callback.answer()
        return
    _, offset_str, task_id_str, date_iso, page_str = callback.data.split(":", maxsplit=4)
    task_id = int(task_id_str)

    if offset_str == "custom":
        await state.clear()
        await state.update_data(postpone_task_id=task_id)
        await state.set_state(PostponeTaskStates.waiting_custom_date)
        await callback.message.answer(
            "📅 Send the new date to postpone this task to (<code>YYYY-MM-DD</code>):",
            reply_markup=build_cancel_only_keyboard(),
        )
        await callback.answer()
        return

    days = int(offset_str)
    service = TaskService(session_factory)
    existing = await service.get_task_for_user(
        telegram_id=callback.from_user.id,
        task_id=task_id,
    )
    if existing is None:
        await callback.answer("Task not found.", show_alert=True)
        return

    today = get_user_today(settings.default_timezone)
    base_date = max(existing.task_date, today)
    new_date = base_date + timedelta(days=days)
    updated = await service.postpone_task(
        telegram_id=callback.from_user.id,
        task_id=task_id,
        new_date=new_date,
    )
    if updated is None:
        await callback.answer("Task not found.", show_alert=True)
        return

    await _safe_edit_or_send(
        callback,
        _format_task_detail_text(updated),
        build_task_detail_keyboard(updated, updated.task_date, page=1),
    )
    await callback.answer(f"⏭ Postponed to {updated.task_date.isoformat()}")


@router.message(PostponeTaskStates.waiting_custom_date, F.text, ~F.text.startswith("/"))
async def process_postpone_custom_date(
    message: Message,
    state: FSMContext,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.text is None or message.from_user is None:
        return
    try:
        new_date = parse_task_date(message.text, settings.default_timezone)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}")
        return

    data = await state.get_data()
    task = await TaskService(session_factory).postpone_task(
        telegram_id=message.from_user.id,
        task_id=data["postpone_task_id"],
        new_date=new_date,
    )
    await _finish_edit_reply(message, state, task, new_date, page=1)
