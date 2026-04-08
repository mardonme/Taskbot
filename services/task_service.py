"""
Task service for managing task operations.
"""
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timedelta
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

from .base_service import BaseService
from config import (
    STATUS_IN_PROGRESS,
    STATUS_APPROVED,
    STATUS_CANCELLED,
    STATUS_OVERDUE,
    ACTIVE_STATUSES,
    ALLOWED_TRANSITIONS,
    MAX_TASKS_PER_LIST,
)


class TaskService(BaseService):
    """Service for task-related operations."""

    def __init__(self, client: AsyncIOMotorClient, db_name: str):
        super().__init__(client, db_name)
        self.tasks_col = self.db.tasks

    async def ensure_indexes(self):
        await self.tasks_col.create_index("task_id", unique=True)
        await self.tasks_col.create_index([("assigned_to", 1), ("status", 1)])
        await self.tasks_col.create_index([("chat_id", 1), ("status", 1)])
        await self.tasks_col.create_index([("status", 1), ("last_reminder", 1)])
        await self.tasks_col.create_index([("status", 1), ("deadline", 1)])

    async def create_task(
        self,
        title: str,
        description: str,
        deadline: datetime,
        assigned_to: int,
        assigned_by: int,
        reviewer_id: int,
        chat_id: int,
    ) -> str:
        """Create a new task. Returns the task_id."""
        task_id = str(ObjectId())
        now = datetime.utcnow()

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
            "last_reminder": None,
        }

        await self.tasks_col.insert_one(task)
        return task_id

    async def transition_status(
        self,
        task_id: str,
        new_status: str,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        FSM-validated status transition.
        Raises ValueError if the transition is illegal or task not found.
        Returns the updated task document.
        """
        task = await self.get_task(task_id)
        if not task:
            raise ValueError(f"Vazifa topilmadi: {task_id}")

        current = task["status"]
        allowed = ALLOWED_TRANSITIONS.get(current, [])
        if new_status not in allowed:
            raise ValueError(
                f"'{current}' → '{new_status}' o'tish mumkin emas. "
                f"Ruxsat etilgan: {allowed}"
            )

        update = {"$set": {"status": new_status, "updated_at": datetime.utcnow()}}
        if extra:
            update["$set"].update(extra)

        await self.tasks_col.update_one({"task_id": task_id}, update)
        return await self.get_task(task_id)

    async def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        return await self.tasks_col.find_one({"task_id": task_id})

    async def get_user_active_tasks(
        self, user_id: int, limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        """Get a user's active (non-terminal) tasks."""
        return await (
            self.tasks_col.find({"assigned_to": user_id, "status": {"$in": ACTIVE_STATUSES}})
            .sort("created_at", -1)
            .to_list(length=limit)
        )

    async def get_user_tasks(
        self,
        user_id: int,
        status: Optional[str] = None,
        limit: int = MAX_TASKS_PER_LIST,
    ) -> List[Dict[str, Any]]:
        query: Dict[str, Any] = {"assigned_to": user_id}
        if status:
            query["status"] = status
        return await self.tasks_col.find(query).sort("created_at", -1).to_list(length=limit)

    async def get_reviewer_pending_tasks(
        self, reviewer_id: int, limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        """Get tasks awaiting this reviewer's decision."""
        from config import STATUS_UNDER_REVIEW
        return await (
            self.tasks_col.find({"reviewer_id": reviewer_id, "status": STATUS_UNDER_REVIEW})
            .sort("updated_at", -1)
            .to_list(length=limit)
        )

    async def get_group_active_tasks(
        self, chat_id: int, limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        return await (
            self.tasks_col.find({"chat_id": chat_id, "status": {"$in": ACTIVE_STATUSES}})
            .sort("created_at", -1)
            .to_list(length=limit)
        )

    async def get_group_all_tasks(
        self, chat_id: int, limit: int = MAX_TASKS_PER_LIST
    ) -> List[Dict[str, Any]]:
        return await (
            self.tasks_col.find({"chat_id": chat_id})
            .sort("created_at", -1)
            .to_list(length=limit)
        )

    async def cancel_task(
        self, task_id: str, cancelled_by: int
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Cancel a task via FSM transition."""
        task = await self.get_task(task_id)
        if not task:
            return False, "Vazifa topilmadi.", None

        current = task["status"]
        if current in (STATUS_APPROVED, STATUS_CANCELLED):
            return False, f"'{current}' holатdagi vazifani bekor qilib bo'lmaydi.", task

        try:
            updated = await self.transition_status(
                task_id, STATUS_CANCELLED,
                extra={"cancelled_at": datetime.utcnow(), "cancelled_by": cancelled_by},
            )
            return True, "Vazifa bekor qilindi.", updated
        except ValueError as e:
            return False, str(e), task

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    async def get_tasks_due_for_reminder(
        self, interval_minutes: int = 120
    ) -> List[Dict[str, Any]]:
        """Get active tasks that haven't been reminded recently."""
        cutoff = datetime.utcnow() - timedelta(minutes=interval_minutes)
        return await self.tasks_col.find({
            "status": {"$in": [STATUS_IN_PROGRESS]},
            "$or": [
                {"last_reminder": None},
                {"last_reminder": {"$lt": cutoff}},
            ],
        }).to_list(length=1000)

    async def update_last_reminder(self, task_id: str) -> bool:
        result = await self.tasks_col.update_one(
            {"task_id": task_id},
            {"$set": {"last_reminder": datetime.utcnow()}},
        )
        return result.modified_count > 0

    async def get_overdue_tasks(self) -> List[Dict[str, Any]]:
        """Tasks past deadline that are still in progress."""
        return await self.tasks_col.find({
            "status": STATUS_IN_PROGRESS,
            "deadline": {"$lt": datetime.utcnow()},
        }).to_list(length=1000)

    async def get_tasks_due_soon(self, hours: int = 24) -> List[Dict[str, Any]]:
        now = datetime.utcnow()
        return await self.tasks_col.find({
            "status": STATUS_IN_PROGRESS,
            "deadline": {"$gte": now, "$lte": now + timedelta(hours=hours)},
        }).to_list(length=1000)

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    async def get_user_stats(self, user_id: int) -> Dict[str, Any]:
        total = await self.tasks_col.count_documents({"assigned_to": user_id})
        approved = await self.tasks_col.count_documents(
            {"assigned_to": user_id, "status": STATUS_APPROVED}
        )
        active = await self.tasks_col.count_documents(
            {"assigned_to": user_id, "status": {"$in": ACTIVE_STATUSES}}
        )
        cancelled = await self.tasks_col.count_documents(
            {"assigned_to": user_id, "status": STATUS_CANCELLED}
        )
        overdue = await self.tasks_col.count_documents(
            {"assigned_to": user_id, "status": STATUS_OVERDUE}
        )
        rate = (approved / total * 100) if total > 0 else 0

        return {
            "total": total,
            "approved": approved,
            "active": active,
            "cancelled": cancelled,
            "overdue": overdue,
            "completion_rate": rate,
        }

    async def get_group_stats(self, chat_id: int) -> Dict[str, Any]:
        all_tasks = await self.tasks_col.find({"chat_id": chat_id}).to_list(length=1000)

        total = len(all_tasks)
        approved = sum(1 for t in all_tasks if t["status"] == STATUS_APPROVED)
        active = sum(1 for t in all_tasks if t["status"] in ACTIVE_STATUSES)
        cancelled = sum(1 for t in all_tasks if t["status"] == STATUS_CANCELLED)
        rate = (approved / total * 100) if total > 0 else 0

        employee_stats: Dict[int, Dict[str, int]] = {}
        for task in all_tasks:
            eid = task["assigned_to"]
            if eid not in employee_stats:
                employee_stats[eid] = {"total": 0, "approved": 0, "active": 0, "cancelled": 0}
            employee_stats[eid]["total"] += 1
            if task["status"] == STATUS_APPROVED:
                employee_stats[eid]["approved"] += 1
            elif task["status"] in ACTIVE_STATUSES:
                employee_stats[eid]["active"] += 1
            elif task["status"] == STATUS_CANCELLED:
                employee_stats[eid]["cancelled"] += 1

        return {
            "total": total,
            "approved": approved,
            "active": active,
            "cancelled": cancelled,
            "completion_rate": rate,
            "employee_stats": employee_stats,
        }
