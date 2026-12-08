"""Inline keyboards for Phase 2 Daily Task Management."""

from __future__ import annotations

from datetime import date, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.models import Task, TaskPriority, TaskStatus
from app.services.task_service import DailyTasksPage

STATUS_BADGE: dict[str, str] = {
    TaskStatus.PENDING.value: "⏳",
    TaskStatus.IN_PROGRESS.value: "▶️",
    TaskStatus.COMPLETED.value: "✅",
    TaskStatus.POSTPONED.value: "⏭",
    TaskStatus.CANCELLED.value: "🚫",
}

PRIORITY_BADGE: dict[str, str] = {
    TaskPriority.LOW.value: "🟢",
    TaskPriority.MEDIUM.value: "🟡",
    TaskPriority.HIGH.value: "🔴",
}


def build_daily_tasks_keyboard(page_data: DailyTasksPage) -> InlineKeyboardMarkup:
    """Build clickable task rows, pagination, and date navigation buttons."""
    rows: list[list[InlineKeyboardButton]] = []
    date_iso = page_data.target_date.isoformat()

    for idx, task in enumerate(page_data.tasks, start=1 + (page_data.page - 1) * 5):
        s_icon = STATUS_BADGE.get(task.status, "•")
        p_icon = PRIORITY_BADGE.get(task.priority, "")
        short_title = task.title if len(task.title) <= 28 else task.title[:25] + "..."
        time_prefix = f"{task.start_time.strftime('%H:%M')} " if task.start_time else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{idx}. {s_icon}{p_icon} {time_prefix}{short_title}",
                    callback_data=f"tview:{task.id}:{date_iso}:{page_data.page}",
                )
            ]
        )

    if page_data.total_pages > 1:
        nav_row: list[InlineKeyboardButton] = []
        if page_data.page > 1:
            nav_row.append(
                InlineKeyboardButton(
                    text="⬅️ Prev",
                    callback_data=f"dlist:{date_iso}:{page_data.page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"📄 {page_data.page}/{page_data.total_pages}",
                callback_data="noop",
            )
        )
        if page_data.page < page_data.total_pages:
            nav_row.append(
                InlineKeyboardButton(
                    text="Next ➡️",
                    callback_data=f"dlist:{date_iso}:{page_data.page + 1}",
                )
            )
        rows.append(nav_row)

    prev_day = (page_data.target_date - timedelta(days=1)).isoformat()
    next_day = (page_data.target_date + timedelta(days=1)).isoformat()
    rows.append(
        [
            InlineKeyboardButton(text="◀️ Prev Day", callback_data=f"dlist:{prev_day}:1"),
            InlineKeyboardButton(text="📅 Pick Date", callback_data=f"dpick:{date_iso}"),
            InlineKeyboardButton(text="Next Day ▶️", callback_data=f"dlist:{next_day}:1"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="➕ Add Task for This Date",
                callback_data=f"tadd:{date_iso}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_task_detail_keyboard(
    task: Task,
    list_date: date,
    page: int,
) -> InlineKeyboardMarkup:
    """Build Complete/Pending, Edit, Postpone, Delete, and Back inline buttons."""
    date_iso = list_date.isoformat()
    if task.status == TaskStatus.COMPLETED.value:
        toggle_btn = InlineKeyboardButton(
            text="🔄 Mark Pending",
            callback_data=f"tact:pending:{task.id}:{date_iso}:{page}",
        )
    else:
        toggle_btn = InlineKeyboardButton(
            text="✅ Complete",
            callback_data=f"tact:complete:{task.id}:{date_iso}:{page}",
        )

    rows = [
        [
            toggle_btn,
            InlineKeyboardButton(
                text="✏️ Edit",
                callback_data=f"tact:edit:{task.id}:{date_iso}:{page}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="⏭ Postpone",
                callback_data=f"tact:postpone:{task.id}:{date_iso}:{page}",
            ),
            InlineKeyboardButton(
                text="🗑 Delete",
                callback_data=f"tdel:ask:{task.id}:{date_iso}:{page}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="⬅️ Back to List",
                callback_data=f"dlist:{date_iso}:{page}",
            )
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_edit_fields_keyboard(
    task_id: int,
    list_date: date,
    page: int,
) -> InlineKeyboardMarkup:
    """Build inline buttons to choose which task field to edit."""
    date_iso = list_date.isoformat()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📝 Title",
                    callback_data=f"tedit:title:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="📄 Description",
                    callback_data=f"tedit:desc:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📅 Date",
                    callback_data=f"tedit:date:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="🕒 Start/End Time",
                    callback_data=f"tedit:time:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🎯 Priority",
                    callback_data=f"tedit:priority:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="🏷 Category",
                    callback_data=f"tedit:category:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Status",
                    callback_data=f"tedit:status:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Back to Task",
                    callback_data=f"tview:{task_id}:{date_iso}:{page}",
                ),
            ],
        ]
    )


def build_edit_priority_keyboard(
    task_id: int,
    list_date: date,
    page: int,
) -> InlineKeyboardMarkup:
    """Inline priority selector for editing an existing task."""
    date_iso = list_date.isoformat()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🟢 Low",
                    callback_data=f"tprio:low:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="🟡 Medium",
                    callback_data=f"tprio:medium:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="🔴 High",
                    callback_data=f"tprio:high:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Back",
                    callback_data=f"tact:edit:{task_id}:{date_iso}:{page}",
                )
            ],
        ]
    )


def build_edit_status_keyboard(
    task_id: int,
    list_date: date,
    page: int,
) -> InlineKeyboardMarkup:
    """Inline status selector for editing an existing task."""
    date_iso = list_date.isoformat()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏳ Pending",
                    callback_data=f"tstat:pending:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="▶️ In Progress",
                    callback_data=f"tstat:in_progress:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="✅ Completed",
                    callback_data=f"tstat:completed:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="🚫 Cancelled",
                    callback_data=f"tstat:cancelled:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Back",
                    callback_data=f"tact:edit:{task_id}:{date_iso}:{page}",
                )
            ],
        ]
    )


def build_postpone_keyboard(
    task_id: int,
    list_date: date,
    page: int,
) -> InlineKeyboardMarkup:
    """Build quick postpone offset buttons plus custom date entry."""
    date_iso = list_date.isoformat()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📆 Tomorrow (+1d)",
                    callback_data=f"tpost:1:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="📅 +2 Days",
                    callback_data=f"tpost:2:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🗓 Next Week (+7d)",
                    callback_data=f"tpost:7:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="✍️ Custom Date",
                    callback_data=f"tpost:custom:{task_id}:{date_iso}:{page}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Back to Task",
                    callback_data=f"tview:{task_id}:{date_iso}:{page}",
                )
            ],
        ]
    )


def build_delete_confirm_keyboard(
    task_id: int,
    list_date: date,
    page: int,
) -> InlineKeyboardMarkup:
    """Ask confirmation before deleting a task."""
    date_iso = list_date.isoformat()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚠️ Yes, Delete Task",
                    callback_data=f"tdel:confirm:{task_id}:{date_iso}:{page}",
                ),
                InlineKeyboardButton(
                    text="❌ Cancel",
                    callback_data=f"tview:{task_id}:{date_iso}:{page}",
                ),
            ]
        ]
    )


def build_skip_cancel_keyboard() -> InlineKeyboardMarkup:
    """Keyboard with Skip and Cancel buttons for optional FSM steps."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⏭ Skip", callback_data="fsm:skip"),
                InlineKeyboardButton(text="❌ Cancel", callback_data="fsm:cancel"),
            ]
        ]
    )


def build_cancel_only_keyboard() -> InlineKeyboardMarkup:
    """Keyboard with Cancel button for required FSM steps."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Cancel", callback_data="fsm:cancel")]]
    )


def build_fsm_date_keyboard() -> InlineKeyboardMarkup:
    """Quick date options during task creation."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Today", callback_data="fsm:date:today"),
                InlineKeyboardButton(text="📆 Tomorrow", callback_data="fsm:date:tomorrow"),
            ],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="fsm:cancel")],
        ]
    )


def build_fsm_priority_keyboard() -> InlineKeyboardMarkup:
    """Priority selector during task creation."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🟢 Low", callback_data="fsm:prio:low"),
                InlineKeyboardButton(text="🟡 Medium", callback_data="fsm:prio:medium"),
                InlineKeyboardButton(text="🔴 High", callback_data="fsm:prio:high"),
            ],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="fsm:cancel")],
        ]
    )


def build_fsm_category_keyboard() -> InlineKeyboardMarkup:
    """Suggested category buttons plus Skip during task creation."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💼 Work", callback_data="fsm:cat:Work"),
                InlineKeyboardButton(text="📚 Study", callback_data="fsm:cat:Study"),
            ],
            [
                InlineKeyboardButton(text="🏠 Personal", callback_data="fsm:cat:Personal"),
                InlineKeyboardButton(text="💪 Health", callback_data="fsm:cat:Health"),
            ],
            [
                InlineKeyboardButton(text="⏭ Skip", callback_data="fsm:skip"),
                InlineKeyboardButton(text="❌ Cancel", callback_data="fsm:cancel"),
            ],
        ]
    )
