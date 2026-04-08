"""
Task service for managing task operations.
"""
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timedelta
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

from .base_service import BaseService
from config import (
    STATUS_PENDING,
    STATUS_COMPLETED,
    STATUS_CANCELLED,
    STATUS_IN_PROGRESS,
    ALLOWED_TRANSITIONS,
    MAX_TASKS_PER_LIST
)


class TaskService(BaseService):
    """Service for task-related operations."""

    # Extended task document schema:
    # {
    #   task_id:       str (uuid4),
    #   title:         str,
    #   description:   str,
    #   deadline:      datetime,
    #   assigned_to:   int,   # Telegram user_id
    #   assigned_by:   int,
    #   reviewer_id:   int,
    #   chat_id:       int,
    #   status:        str,   # one of STATUS_* constants
    #   revision_note: str | None,
    #   created_at:    datetime,
    #   updated_at:    datetime,
    # }

    def __init__(self, client: AsyncIOMotorClient, db_name: str):
        super().__init__(client, db_name)
        self.tasks_col = self.db.tasks

    async def ensure_indexes(self):
        """Create indexes for tasks collection."""
        # Unique task_id index (MongoDB ObjectId)
        await self.tasks_col.create_index("task_id", unique=True)
        # Index for user's pending tasks
        await self.tasks_col.create_index([("assigned_to", 1), ("status", 1)])
        # Index for group tasks
        await self.tasks_col.create_index([("chat_id", 1), ("status", 1)])
        # Index for reminder queries
        await self.tasks_col.create_index([("status", 1), ("last_reminder", 1)])
        # TTL index for completed tasks (optional - auto-delete after 1 year)
        await self.tasks_col.create_index(
            "completed_at",
            expireAfterSeconds=365 * 24 * 60 * 60,
            partialFilterExpression={"status": STATUS_COMPLETED}
        )

    async def create_task(
        self,
        title: str,
        description: str,
        deadline: datetime,
        assigned_to: int,
        assigned_by: int,
        reviewer_id: int,
        chat_id: int
    ) -> str:
        """
        Create a new task with extended schema.

        Args:
            title: Task title
            description: Task description
            deadline: Task deadline datetime
            assigned_to: Telegram user_id of assignee
            assigned_by: Telegram user_id of assigner
            reviewer_id: Telegram user_id of reviewer
            chat_id: Telegram chat ID

        Returns:
            The new task's ID (MongoDB ObjectId as string)
        """
        task_id = str(ObjectId())
        now = datetime.now()

        task = {
            "task_id": task_id,
            "title": title,
            "description": description,
            "deadline": deadline,
            "assigned_to": assigned_to,
            "assigned_by": assigned_by,
            "reviewer_id": reviewer_id,
            "chat_id": chat_id,
            "status": STATUS_IN_PROGRESS,
            "revision_note": None,
            "created_at": now,
            "updated_at": now,
        }

        await self.tasks_col.insert_one(task)
        return task_id

    async def transition_status(
        self,
        task_id: str,
        new_status: str,
        extra: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Transition a task to a new status with FSM validation.

        Validates against ALLOWED_TRANSITIONS before writing.
        Raises ValueError if transition is illegal.

        Args:
            task_id: Task ID (MongoDB ObjectId as string)
            new_status: The target status
            extra: Optional extra fields to update (e.g., revision_note)

        Returns:
            The updated task document

        Raises:
            ValueError: If the transition is not allowed
        """
        task = await self.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        current_status = task["status"]

        # Validate transition is allowed
        if current_status not in ALLOWED_TRANSITIONS:
            raise ValueError(f"Invalid current status: {current_status}")

        if new_status not in ALLOWED_TRANSITIONS[current_status]:
            raise ValueError(
                f"Cannot transition from {current_status} to {new_status}. "
                f"Allowed: {ALLOWED_TRANSITIONS[current_status]}"
            )

        # Build update document
        update_doc = {
            "$set": {
                "status": new_status,
                "updated_at": datetime.now()
            }
        }

        if extra:
            update_doc["$set"].update(extra)

        result = await self.tasks_col.update_one(
            {"task_id": task_id},
            update_doc
        )

        if result.modified_count == 0:
            raise ValueError(f"Failed to update task {task_id}")

        return await self.get_task(task_id)

    async def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a task by ID.

        Args:
            task_id: Task ID (MongoDB ObjectId as string)

        Returns:
            Task document or None
        """
        return await self.tasks_col.find_one({"task_id": task_id})

    async def get_user_pending_tasks(
        self,
        user_id: int,
        limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        """
        Get a user's pending tasks.

        Args:
            user_id: Telegram user ID
            limit: Maximum number of tasks to return

        Returns:
            List of task documents
        """
        return await self.tasks_col.find({
            "assigned_to": user_id,
            "status": STATUS_PENDING
        }).sort("created_at", -1).to_list(length=limit)

    async def get_user_tasks(
        self,
        user_id: int,
        status: Optional[str] = None,
        limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        """
        Get a user's tasks with optional status filter.

        Args:
            user_id: Telegram user ID
            status: Filter by status (None for all)
            limit: Maximum number of tasks to return

        Returns:
            List of task documents
        """
        query = {"assigned_to": user_id}
        if status:
            query["status"] = status

        return await self.tasks_col.find(query).sort("created_at", -1).to_list(length=limit)

    async def get_group_pending_tasks(
        self,
        chat_id: int,
        limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        """
        Get a group's pending tasks.

        Args:
            chat_id: Telegram chat ID
            limit: Maximum number of tasks to return

        Returns:
            List of task documents
        """
        return await self.tasks_col.find({
            "chat_id": chat_id,
            "status": STATUS_PENDING
        }).sort("created_at", 1).to_list(length=limit)

    async def get_group_all_tasks(
        self,
        chat_id: int,
        limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        """
        Get all tasks for a group.

        Args:
            chat_id: Telegram chat ID
            limit: Maximum number of tasks to return

        Returns:
            List of task documents
        """
        return await self.tasks_col.find({
            "chat_id": chat_id
        }).sort("created_at", -1).to_list(length=limit)

    async def complete_task(
        self,
        task_id: str,
        user_id: int
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Mark a task as completed.

        Args:
            task_id: Task ID
            user_id: User ID attempting to complete

        Returns:
            Tuple of (success, message, task_document)
        """
        # First, get the task to verify ownership
        task = await self.get_task(task_id)

        if not task:
            return False, "Vazifa topilmadi.", None

        # Check if already completed
        if task["status"] == STATUS_COMPLETED:
            return False, "Vazifa allaqachon bajarilgan.", task

        # Check if cancelled
        if task["status"] == STATUS_CANCELLED:
            return False, "Vazifa bekor qilingan.", task

        # Verify the task is assigned to this user
        if task["assigned_to"] != user_id:
            return False, "Bu vazifa sizga topshirilmagan.", task

        # Mark as completed
        result = await self.tasks_col.update_one(
            {
                "task_id": task_id,
                "status": STATUS_PENDING  # Only update if still pending
            },
            {
                "$set": {
                    "status": STATUS_COMPLETED,
                    "completed_at": datetime.now()
                }
            }
        )

        if result.modified_count > 0:
            # Fetch updated task
            updated_task = await self.get_task(task_id)
            return True, "Vazifa bajarilgan deb belgilandi.", updated_task

        return False, "Vazifa holati o'zgargan (boshqa tomonidan bajarilgan yoki bekor qilingan).", task

    async def cancel_task(
        self,
        task_id: str,
        cancelled_by: int
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Cancel a task (admin/manager only).

        Args:
            task_id: Task ID
            cancelled_by: User ID cancelling the task

        Returns:
            Tuple of (success, message, task_document)
        """
        task = await self.get_task(task_id)

        if not task:
            return False, "Vazifa topilmadi.", None

        if task["status"] == STATUS_CANCELLED:
            return False, "Vazifa allaqachon bekor qilingan.", task

        if task["status"] == STATUS_COMPLETED:
            return False, "Bajarilgan vazifani bekor qilib bo'lmaydi.", task

        await self.tasks_col.update_one(
            {"task_id": task_id},
            {
                "$set": {
                    "status": STATUS_CANCELLED,
                    "cancelled_at": datetime.now(),
                    "cancelled_by": cancelled_by
                }
            }
        )

        updated_task = await self.get_task(task_id)
        return True, "Vazifa bekor qilindi.", updated_task

    async def get_tasks_due_for_reminder(
        self,
        interval_minutes: int = 120
    ) -> List[Dict[str, Any]]:
        """
        Get tasks that need reminders.

        Args:
            interval_minutes: Minimum minutes between reminders

        Returns:
            List of tasks needing reminders
        """
        cutoff_time = datetime.now() - timedelta(minutes=interval_minutes)

        return await self.tasks_col.find({
            "status": STATUS_PENDING,
            "$or": [
                {"last_reminder": None},
                {"last_reminder": {"$lt": cutoff_time}}
            ]
        }).to_list(length=1000)

    async def update_last_reminder(self, task_id: str) -> bool:
        """
        Update the last reminder timestamp for a task.

        Args:
            task_id: Task ID

        Returns:
            True if successful
        """
        result = await self.tasks_col.update_one(
            {"task_id": task_id},
            {"$set": {"last_reminder": datetime.now()}}
        )
        return result.modified_count > 0

    async def get_user_stats(self, user_id: int) -> Dict[str, Any]:
        """
        Get task statistics for a user.

        Args:
            user_id: Telegram user ID

        Returns:
            Dictionary with statistics
        """
        total = await self.tasks_col.count_documents({"assigned_to": user_id})
        completed = await self.tasks_col.count_documents({
            "assigned_to": user_id,
            "status": STATUS_COMPLETED
        })
        pending = await self.tasks_col.count_documents({
            "assigned_to": user_id,
            "status": STATUS_PENDING
        })
        cancelled = await self.tasks_col.count_documents({
            "assigned_to": user_id,
            "status": STATUS_CANCELLED
        })

        # Calculate average completion time
        completed_tasks = await self.tasks_col.find({
            "assigned_to": user_id,
            "status": STATUS_COMPLETED,
            "completed_at": {"$ne": None}
        }).to_list(length=1000)

        avg_time_hours = 0
        if completed_tasks:
            total_seconds = sum(
                (t["completed_at"] - t["created_at"]).total_seconds()
                for t in completed_tasks
            )
            avg_time_hours = total_seconds / len(completed_tasks) / 3600

        completion_rate = (completed / total * 100) if total > 0 else 0

        return {
            "total": total,
            "completed": completed,
            "pending": pending,
            "cancelled": cancelled,
            "completion_rate": completion_rate,
            "avg_time_hours": avg_time_hours
        }

    async def get_group_stats(self, chat_id: int) -> Dict[str, Any]:
        """
        Get task statistics for a group.

        Args:
            chat_id: Telegram chat ID

        Returns:
            Dictionary with statistics
        """
        all_tasks = await self.tasks_col.find({"chat_id": chat_id}).to_list(length=1000)

        total = len(all_tasks)
        completed = len([t for t in all_tasks if t["status"] == STATUS_COMPLETED])
        pending = len([t for t in all_tasks if t["status"] == STATUS_PENDING])
        cancelled = len([t for t in all_tasks if t["status"] == STATUS_CANCELLED])

        # Employee stats
        employee_stats = {}
        for task in all_tasks:
            emp_id = task["assigned_to"]
            if emp_id not in employee_stats:
                employee_stats[emp_id] = {
                    "total": 0,
                    "completed": 0,
                    "pending": 0,
                    "cancelled": 0
                }

            employee_stats[emp_id]["total"] += 1
            employee_stats[emp_id][task["status"]] = (
                employee_stats[emp_id].get(task["status"], 0) + 1
            )

        completion_rate = (completed / total * 100) if total > 0 else 0

        return {
            "total": total,
            "completed": completed,
            "pending": pending,
            "cancelled": cancelled,
            "completion_rate": completion_rate,
            "employee_stats": employee_stats
        }

    async def get_overdue_tasks(self) -> List[Dict[str, Any]]:
        """
        Get tasks that are overdue (deadline < now) and still in progress.

        Returns:
            List of overdue task documents
        """
        return await self.tasks_col.find({
            "status": STATUS_IN_PROGRESS,
            "deadline": {"$lt": datetime.now()}
        }).to_list(length=1000)

    async def get_tasks_due_soon(self, hours: int = 24) -> List[Dict[str, Any]]:
        """
        Get tasks with deadline within specified hours from now.

        Args:
            hours: Hours threshold (default 24)

        Returns:
            List of tasks due soon
        """
        now = datetime.now()
        cutoff = now + timedelta(hours=hours)

        return await self.tasks_col.find({
            "status": STATUS_IN_PROGRESS,
            "deadline": {"$gte": now, "$lte": cutoff}
        }).to_list(length=1000)
