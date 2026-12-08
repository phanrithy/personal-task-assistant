"""Daily task management business logic and user isolation enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
import math

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import PlanningScope, Task, TaskPriority, TaskStatus, User
from app.database.repositories import TaskRepository, UserRepository
from app.utils.datetime_utils import utc_now
from app.utils.validators import (
    validate_task_category,
    validate_task_description,
    validate_task_title,
    validate_time_range,
)


@dataclass(frozen=True, slots=True)
class DailyTasksPage:
    """Paginated slice of a user's tasks for a single date."""

    target_date: date
    tasks: list[Task]
    page: int
    total_pages: int
    total_count: int
    status_counts: dict[str, int]


class TaskService:
    """Coordinates user-scoped task operations inside async transactions."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def _require_or_register_user(
        self,
        session: AsyncSession,
        *,
        telegram_id: int,
        username: str | None = None,
        first_name: str = "Telegram User",
        last_name: str | None = None,
        default_timezone: str = "Asia/Phnom_Penh",
    ) -> User:
        """Fetch user inside an active session or register if missing."""
        user_repo = UserRepository(session)
        existing = await user_repo.get_by_telegram_id(telegram_id)
        if existing is not None:
            return existing
        user, _ = await user_repo.upsert_telegram_user(
            telegram_id=telegram_id,
            username=username,
            first_name=(first_name or "Telegram User").strip()[:128],
            last_name=last_name.strip()[:128] if last_name else None,
            timezone=default_timezone,
        )
        return user

    async def create_task(
        self,
        *,
        telegram_id: int,
        title: str,
        description: str | None,
        task_date: date,
        start_time: time | None = None,
        end_time: time | None = None,
        priority: str = TaskPriority.MEDIUM.value,
        category: str | None = None,
        username: str | None = None,
        first_name: str = "Telegram User",
        last_name: str | None = None,
        default_timezone: str = "Asia/Phnom_Penh",
    ) -> Task:
        """Validate inputs and create a daily task owned by the Telegram user."""
        clean_title = validate_task_title(title)
        clean_desc = validate_task_description(description) if description is not None else None
        clean_cat = validate_task_category(category) if category is not None else None
        validate_time_range(start_time, end_time)

        if priority not in {p.value for p in TaskPriority}:
            raise ValueError("Invalid task priority. Choose low, medium, or high.")

        async with self._session_factory() as session:
            async with session.begin():
                user = await self._require_or_register_user(
                    session,
                    telegram_id=telegram_id,
                    username=username,
                    first_name=first_name,
                    last_name=last_name,
                    default_timezone=default_timezone,
                )
                repo = TaskRepository(session)
                task = await repo.create(
                    user_id=user.id,
                    title=clean_title,
                    description=clean_desc,
                    task_date=task_date,
                    start_time=start_time,
                    end_time=end_time,
                    priority=priority,
                    category=clean_cat,
                    planning_scope=PlanningScope.DAILY.value,
                )
            await session.refresh(task)
            return task

    async def get_daily_tasks_page(
        self,
        *,
        telegram_id: int,
        target_date: date,
        page: int = 1,
        page_size: int = 5,
    ) -> DailyTasksPage:
        """Load one page of tasks and summary counts for the given user and date."""
        async with self._session_factory() as session:
            user_repo = UserRepository(session)
            user = await user_repo.get_by_telegram_id(telegram_id)
            if user is None:
                empty_counts = {s.value: 0 for s in TaskStatus}
                empty_counts["total"] = 0
                return DailyTasksPage(
                    target_date=target_date,
                    tasks=[],
                    page=1,
                    total_pages=1,
                    total_count=0,
                    status_counts=empty_counts,
                )

            task_repo = TaskRepository(session)
            status_counts = await task_repo.get_date_status_counts(user.id, target_date)
            total_count = status_counts["total"]
            total_pages = max(1, math.ceil(total_count / page_size))
            safe_page = max(1, min(page, total_pages))
            offset = (safe_page - 1) * page_size
            tasks = await task_repo.list_for_user_by_date(
                user.id,
                target_date,
                limit=page_size,
                offset=offset,
            )
            return DailyTasksPage(
                target_date=target_date,
                tasks=tasks,
                page=safe_page,
                total_pages=total_pages,
                total_count=total_count,
                status_counts=status_counts,
            )

    async def get_task_for_user(
        self,
        *,
        telegram_id: int,
        task_id: int,
    ) -> Task | None:
        """Fetch a task only if it belongs to the given Telegram user."""
        async with self._session_factory() as session:
            user_repo = UserRepository(session)
            user = await user_repo.get_by_telegram_id(telegram_id)
            if user is None:
                return None
            task_repo = TaskRepository(session)
            return await task_repo.get_by_id_for_user(task_id, user.id)

    async def set_task_status(
        self,
        *,
        telegram_id: int,
        task_id: int,
        new_status: str,
    ) -> Task | None:
        """Transition a task's status and maintain completed_at timestamp."""
        if new_status not in {s.value for s in TaskStatus}:
            raise ValueError(f"Invalid task status: {new_status}")

        async with self._session_factory() as session:
            async with session.begin():
                user = await UserRepository(session).get_by_telegram_id(telegram_id)
                if user is None:
                    return None
                task = await TaskRepository(session).get_by_id_for_user(task_id, user.id)
                if task is None:
                    return None
                task.status = new_status
                task.completed_at = (
                    utc_now() if new_status == TaskStatus.COMPLETED.value else None
                )
            await session.refresh(task)
            return task

    async def postpone_task(
        self,
        *,
        telegram_id: int,
        task_id: int,
        new_date: date,
    ) -> Task | None:
        """Move a task to a future date and mark it as postponed."""
        async with self._session_factory() as session:
            async with session.begin():
                user = await UserRepository(session).get_by_telegram_id(telegram_id)
                if user is None:
                    return None
                task = await TaskRepository(session).get_by_id_for_user(task_id, user.id)
                if task is None:
                    return None
                task.postponed_from_date = task.task_date
                task.task_date = new_date
                task.status = TaskStatus.POSTPONED.value
                task.completed_at = None
            await session.refresh(task)
            return task

    async def update_task_fields(
        self,
        *,
        telegram_id: int,
        task_id: int,
        title: str | None = None,
        description: str | None = None,
        clear_description: bool = False,
        task_date: date | None = None,
        start_time: time | None = None,
        end_time: time | None = None,
        update_times: bool = False,
        priority: str | None = None,
        category: str | None = None,
        clear_category: bool = False,
    ) -> Task | None:
        """Update selected fields on a user-owned task with full validation."""
        async with self._session_factory() as session:
            async with session.begin():
                user = await UserRepository(session).get_by_telegram_id(telegram_id)
                if user is None:
                    return None
                task = await TaskRepository(session).get_by_id_for_user(task_id, user.id)
                if task is None:
                    return None

                if title is not None:
                    task.title = validate_task_title(title)
                if clear_description:
                    task.description = None
                elif description is not None:
                    task.description = validate_task_description(description)

                if task_date is not None:
                    task.task_date = task_date

                if update_times:
                    validate_time_range(start_time, end_time)
                    task.start_time = start_time
                    task.end_time = end_time

                if priority is not None:
                    if priority not in {p.value for p in TaskPriority}:
                        raise ValueError("Invalid priority.")
                    task.priority = priority

                if clear_category:
                    task.category = None
                elif category is not None:
                    task.category = validate_task_category(category)

            await session.refresh(task)
            return task

    async def delete_task(self, *, telegram_id: int, task_id: int) -> bool:
        """Delete a task if owned by the Telegram user."""
        async with self._session_factory() as session:
            async with session.begin():
                user = await UserRepository(session).get_by_telegram_id(telegram_id)
                if user is None:
                    return False
                return await TaskRepository(session).delete_for_user(task_id, user.id)
