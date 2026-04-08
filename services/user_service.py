"""
User service for managing user data.
"""
from typing import Optional, Dict, Any, List
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorClient

from .base_service import BaseService


class UserService(BaseService):
    """Service for user-related operations."""

    def __init__(self, client: AsyncIOMotorClient, db_name: str):
        super().__init__(client, db_name)
        self.users_col = self.db.users

    async def ensure_indexes(self):
        """Create indexes for users collection."""
        await self.users_col.create_index("user_id", unique=True)
        await self.users_col.create_index("username")

    async def register_or_update_user(
        self,
        user_id: int,
        username: Optional[str],
        first_name: Optional[str],
        last_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Register or update a user.

        Args:
            user_id: Telegram user ID
            username: Telegram username (can be None)
            first_name: User's first name
            last_name: User's last name (optional)

        Returns:
            The user document
        """
        # Normalize username (remove @, lowercase) for consistent storage
        normalized_username = username.lstrip("@").lower() if username else None

        update_data = {
            "$set": {
                "user_id": user_id,
                "username": normalized_username,
                "first_name": first_name,
                "last_name": last_name,
                "last_active": datetime.now()
            }
        }

        await self.users_col.update_one(
            {"user_id": user_id},
            update_data,
            upsert=True
        )

        return await self.get_user(user_id)

    async def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        """
        Get a user by user ID.

        Args:
            user_id: Telegram user ID

        Returns:
            User document or None
        """
        return await self.users_col.find_one({"user_id": user_id})

    async def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        """
        Get a user by username.

        Args:
            username: Username (with or without @)

        Returns:
            User document or None

        Note:
            Username is not unique and can change. Use user_id when possible.
        """
        # Normalize username (remove @, lowercase)
        normalized = username.lstrip("@").lower()
        return await self.users_col.find_one({"username": normalized})

    async def get_users_by_ids(self, user_ids: List[int]) -> Dict[int, Dict[str, Any]]:
        """
        Get multiple users by their IDs (batched for performance).

        Args:
            user_ids: List of Telegram user IDs

        Returns:
            Dictionary mapping user_id to user document
        """
        if not user_ids:
            return {}

        cursor = self.users_col.find({"user_id": {"$in": user_ids}})
        users = await cursor.to_list(length=len(user_ids))

        return {user["user_id"]: user for user in users}

    async def get_display_name(self, user_id: int) -> str:
        """
        Get a user's display name safely.

        Args:
            user_id: Telegram user ID

        Returns:
            Display name (username or full name or fallback)
        """
        user = await self.get_user(user_id)
        if not user:
            return f"User_{user_id}"

        if user.get("username"):
            return f"@{user['username']}"

        parts = []
        if user.get("first_name"):
            parts.append(user["first_name"])
        if user.get("last_name"):
            parts.append(user["last_name"])

        return " ".join(parts) if parts else f"User_{user_id}"

    async def get_display_name_with_fallback(
        self,
        user_id: int,
        fallback: str = "Noma'lum"
    ) -> str:
        """
        Get a user's display name with fallback.

        Args:
            user_id: Telegram user ID
            fallback: Fallback string if user not found

        Returns:
            Display name or fallback
        """
        user = await self.get_user(user_id)
        if not user:
            return fallback

        if user.get("username"):
            return f"@{user['username']}"

        parts = []
        if user.get("first_name"):
            parts.append(user["first_name"])
        if user.get("last_name"):
            parts.append(user["last_name"])

        return " ".join(parts) if parts else fallback

    async def update_last_active(self, user_id: int) -> None:
        """
        Update user's last active timestamp.

        Args:
            user_id: Telegram user ID
        """
        await self.users_col.update_one(
            {"user_id": user_id},
            {"$set": {"last_active": datetime.now()}}
        )
