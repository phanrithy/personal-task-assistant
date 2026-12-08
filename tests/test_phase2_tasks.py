"""Phase 2 unit tests for validators, task service, multi-user isolation, and handlers."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import Settings
from app.database.models import PlanningScope, Task, TaskPriority, TaskStatus, User
from app.handlers.daily_tasks import _format_task_detail_text, handle_view_today_tasks
from app.services.task_service import DailyTasksPage, TaskService
from app.utils.validators import (
    parse_optional_time,
    parse_task_date,
    validate_task_title,
    validate_time_range,
)


def _make_fake_session_factory(session: MagicMock):
    """Build a mock async_sessionmaker returning the given mock session."""
    @asynccontextmanager
    async def _ctx():
        yield session

    session.begin = MagicMock(
        return_value=MagicMock(
            __aenter__=AsyncMock(return_value=None),
            __aexit__=AsyncMock(return_value=False),
        )
    )
    session.refresh = AsyncMock()
    return MagicMock(side_effect=_ctx)


def test_validators_dates_times_and_titles() -> None:
    assert validate_task_title("  Buy groceries  ") == "Buy groceries"
    with pytest.raises(ValueError):
        validate_task_title("   ")

    assert parse_task_date("2026-12-15") == date(2026, 12, 15)
    with pytest.raises(ValueError):
        parse_task_date("2026-02-30")
    with pytest.raises(ValueError):
        parse_task_date("15/12/2026")

    assert parse_optional_time("skip") is None
    assert parse_optional_time("09:30") == time(9, 30)
    with pytest.raises(ValueError):
        parse_optional_time("25:00")

    validate_time_range(time(9, 0), time(10, 0))
    with pytest.raises(ValueError):
        validate_time_range(time(10, 0), time(9, 0))
    with pytest.raises(ValueError):
        validate_time_range(None, time(10, 0))


@pytest.mark.asyncio
async def test_create_task_and_invalid_priority() -> None:
    session = MagicMock()
    factory = _make_fake_session_factory(session)
    service = TaskService(factory)

    fake_user = User(
        id=10,
        telegram_id=111222,
        username="dara",
        first_name="Dara",
        timezone="Asia/Phnom_Penh",
    )
    created_task = Task(
        id=1,
        user_id=10,
        title="Finish Phase 2",
        description="Test CRUD",
        task_date=date(2026, 12, 9),
        start_time=time(9, 0),
        end_time=time(10, 30),
        priority=TaskPriority.HIGH.value,
        status=TaskStatus.PENDING.value,
        category="Work",
        planning_scope=PlanningScope.DAILY.value,
    )

    with (
        patch("app.services.task_service.UserRepository") as mock_user_repo,
        patch("app.services.task_service.TaskRepository") as mock_task_repo,
    ):
        mock_user_repo.return_value.get_by_telegram_id = AsyncMock(return_value=fake_user)
        mock_task_repo.return_value.create = AsyncMock(return_value=created_task)

        task = await service.create_task(
            telegram_id=111222,
            title="Finish Phase 2",
            description="Test CRUD",
            task_date=date(2026, 12, 9),
            start_time=time(9, 0),
            end_time=time(10, 30),
            priority=TaskPriority.HIGH.value,
            category="Work",
        )
        assert task.id == 1
        assert task.user_id == 10
        mock_task_repo.return_value.create.assert_awaited_once()

    with pytest.raises(ValueError):
        await service.create_task(
            telegram_id=111222,
            title="Bad priority",
            description=None,
            task_date=date(2026, 12, 9),
            priority="urgent",
        )


@pytest.mark.asyncio
async def test_complete_reopen_and_postpone_task() -> None:
    session = MagicMock()
    factory = _make_fake_session_factory(session)
    service = TaskService(factory)

    fake_user = User(
        id=10,
        telegram_id=111222,
        username="dara",
        first_name="Dara",
        timezone="Asia/Phnom_Penh",
    )
    task = Task(
        id=42,
        user_id=10,
        title="Review PR",
        task_date=date(2026, 12, 8),
        priority=TaskPriority.MEDIUM.value,
        status=TaskStatus.PENDING.value,
        planning_scope=PlanningScope.DAILY.value,
    )

    with (
        patch("app.services.task_service.UserRepository") as mock_user_repo,
        patch("app.services.task_service.TaskRepository") as mock_task_repo,
    ):
        mock_user_repo.return_value.get_by_telegram_id = AsyncMock(return_value=fake_user)
        mock_task_repo.return_value.get_by_id_for_user = AsyncMock(return_value=task)

        completed = await service.set_task_status(
            telegram_id=111222,
            task_id=42,
            new_status=TaskStatus.COMPLETED.value,
        )
        assert completed is not None
        assert completed.status == TaskStatus.COMPLETED.value
        assert completed.completed_at is not None

        reopened = await service.set_task_status(
            telegram_id=111222,
            task_id=42,
            new_status=TaskStatus.PENDING.value,
        )
        assert reopened is not None
        assert reopened.status == TaskStatus.PENDING.value
        assert reopened.completed_at is None

        postponed = await service.postpone_task(
            telegram_id=111222,
            task_id=42,
            new_date=date(2026, 12, 10),
        )
        assert postponed is not None
        assert postponed.status == TaskStatus.POSTPONED.value
        assert postponed.postponed_from_date == date(2026, 12, 8)
        assert postponed.task_date == date(2026, 12, 10)


@pytest.mark.asyncio
async def test_multi_user_isolation_blocks_foreign_access() -> None:
    session = MagicMock()
    factory = _make_fake_session_factory(session)
    service = TaskService(factory)

    other_user = User(
        id=99,
        telegram_id=999888,
        username="other",
        first_name="Other",
        timezone="Asia/Phnom_Penh",
    )

    with (
        patch("app.services.task_service.UserRepository") as mock_user_repo,
        patch("app.services.task_service.TaskRepository") as mock_task_repo,
    ):
        mock_user_repo.return_value.get_by_telegram_id = AsyncMock(return_value=other_user)
        mock_task_repo.return_value.get_by_id_for_user = AsyncMock(return_value=None)
        mock_task_repo.return_value.delete_for_user = AsyncMock(return_value=False)

        assert await service.get_task_for_user(telegram_id=999888, task_id=42) is None
        assert await service.delete_task(telegram_id=999888, task_id=42) is False
        mock_task_repo.return_value.get_by_id_for_user.assert_awaited_with(42, 99)
        mock_task_repo.return_value.delete_for_user.assert_awaited_with(42, 99)


def test_task_detail_html_escaping() -> None:
    task = Task(
        id=5,
        user_id=1,
        title="Fix <script> & UI",
        description="Check a < b",
        task_date=date(2026, 12, 8),
        priority=TaskPriority.LOW.value,
        status=TaskStatus.PENDING.value,
        category="Dev & Ops",
        planning_scope=PlanningScope.DAILY.value,
    )
    rendered = _format_task_detail_text(task)
    assert "&lt;script&gt; &amp; UI" in rendered
    assert "Check a &lt; b" in rendered
    assert "Dev &amp; Ops" in rendered


@pytest.mark.asyncio
async def test_view_today_tasks_handler() -> None:
    message = MagicMock()
    message.from_user = SimpleNamespace(id=111222)
    message.answer = AsyncMock()
    state = AsyncMock()
    settings = Settings(
        bot_token="123:test",
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        default_timezone="Asia/Phnom_Penh",
        log_level="INFO",
    )
    fake_page = DailyTasksPage(
        target_date=date(2026, 12, 8),
        tasks=[],
        page=1,
        total_pages=1,
        total_count=0,
        status_counts={"total": 0, "completed": 0, "pending": 0, "in_progress": 0, "postponed": 0, "cancelled": 0},
    )

    with patch("app.handlers.daily_tasks.TaskService") as mock_svc_cls:
        mock_svc_cls.return_value.get_daily_tasks_page = AsyncMock(return_value=fake_page)
        await handle_view_today_tasks(message, state, MagicMock(), settings)

    state.clear.assert_awaited_once()
    assert "No tasks scheduled for this date yet" in message.answer.await_args.args[0]
