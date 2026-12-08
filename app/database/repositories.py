"""Data access repositories for PostgreSQL entities."""

from __future__ import annotations

from datetime import date, time

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import PlanningScope, Task, TaskPriority, TaskStatus, User


class UserRepository:
    """Encapsulates all database queries for the User model."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        """Fetch a user by their unique Telegram user ID."""
        stmt = select(User).where(User.telegram_id == telegram_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_telegram_user(
        self,
        *,
        telegram_id: int,
        username: str | None,
        first_name: str,
        last_name: str | None,
        timezone: str = "Asia/Phnom_Penh",
    ) -> tuple[User, bool]:
        """Register a new Telegram user or update an existing user's profile.

        Uses a savepoint to handle concurrent /start race conditions safely
        without creating duplicate records.
        """
        existing = await self.get_by_telegram_id(telegram_id)
        if existing is not None:
            self._sync_profile_fields(
                existing,
                username=username,
                first_name=first_name,
                last_name=last_name,
            )
            return existing, False

        user = User(
            telegram_id=telegram_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
            timezone=timezone,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(user)
                await self._session.flush()
            return user, True
        except IntegrityError:
            # Another concurrent request inserted this telegram_id first.
            winner = await self.get_by_telegram_id(telegram_id)
            if winner is None:
                raise
            self._sync_profile_fields(
                winner,
                username=username,
                first_name=first_name,
                last_name=last_name,
            )
            return winner, False

    @staticmethod
    def _sync_profile_fields(
        user: User,
        *,
        username: str | None,
        first_name: str,
        last_name: str | None,
    ) -> None:
        """Update mutable Telegram profile fields when they change."""
        if user.username != username:
            user.username = username
        if user.first_name != first_name:
            user.first_name = first_name
        if user.last_name != last_name:
            user.last_name = last_name
        if not user.is_active:
            user.is_active = True


class TaskRepository:
    """Encapsulates user-scoped database queries for the Task model."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        user_id: int,
        title: str,
        description: str | None,
        task_date: date,
        start_time: time | None = None,
        end_time: time | None = None,
        priority: str = TaskPriority.MEDIUM.value,
        category: str | None = None,
        planning_scope: str = PlanningScope.DAILY.value,
    ) -> Task:
        """Create and flush a new task owned by user_id."""
        task = Task(
            user_id=user_id,
            title=title,
            description=description,
            task_date=task_date,
            start_time=start_time,
            end_time=end_time,
            priority=priority,
            status=TaskStatus.PENDING.value,
            category=category,
            planning_scope=planning_scope,
        )
        self._session.add(task)
        await self._session.flush()
        return task

    async def get_by_id_for_user(self, task_id: int, user_id: int) -> Task | None:
        """Fetch a single task only if it belongs to the specified user."""
        stmt = select(Task).where(Task.id == task_id, Task.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user_by_date(
        self,
        user_id: int,
        target_date: date,
        *,
        limit: int,
        offset: int,
    ) -> list[Task]:
        """Return paginated tasks for a user on a specific date ordered by start_time."""
        priority_rank = case(
            (Task.priority == TaskPriority.HIGH.value, 1),
            (Task.priority == TaskPriority.MEDIUM.value, 2),
            else_=3,
        )
        stmt = (
            select(Task)
            .where(Task.user_id == user_id, Task.task_date == target_date)
            .order_by(
                Task.start_time.asc().nulls_last(),
                priority_rank.asc(),
                Task.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def count_for_user_by_date(self, user_id: int, target_date: date) -> int:
        """Count total tasks for a user on a given date."""
        stmt = select(func.count(Task.id)).where(
            Task.user_id == user_id,
            Task.task_date == target_date,
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def get_date_status_counts(
        self, user_id: int, target_date: date
    ) -> dict[str, int]:
        """Return task counts grouped by status for a user on a specific date."""
        stmt = (
            select(Task.status, func.count(Task.id))
            .where(Task.user_id == user_id, Task.task_date == target_date)
            .group_by(Task.status)
        )
        result = await self._session.execute(stmt)
        counts = {status.value: 0 for status in TaskStatus}
        total = 0
        for status_val, count in result.all():
            counts[status_val] = int(count)
            total += int(count)
        counts["total"] = total
        return counts

    async def delete_for_user(self, task_id: int, user_id: int) -> bool:
        """Delete a task only if it belongs to the specified user."""
        task = await self.get_by_id_for_user(task_id, user_id)
        if task is None:
            return False
        await self._session.delete(task)
        await self._session.flush()
        return True
