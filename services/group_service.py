"""
Group service for managing group data and roles.
"""
from typing import Optional, Dict, Any, List
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorClient

from .base_service import BaseService
from config import ROLE_EMPLOYEE


class GroupService(BaseService):
    """Service for group-related operations."""

    def __init__(self, client: AsyncIOMotorClient, db_name: str):
        super().__init__(client, db_name)
        self.groups_col = self.db.groups

    async def ensure_indexes(self):
        """Create indexes for groups collection."""
        await self.groups_col.create_index("chat_id", unique=True)
        await self.groups_col.create_index("title")

    async def register_group(
        self,
        chat_id: int,
        title: str,
        chat_type: str,
        timezone: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Register or update a group.

        Args:
            chat_id: Telegram chat ID
            title: Group title
            chat_type: Type of chat (group, supergroup)
            timezone: Group timezone (optional)

        Returns:
            The upserted document
        """
        update_data = {
            "$set": {
                "chat_id": chat_id,
                "title": title,
                "type": chat_type,
                "updated_at": datetime.now()
            },
            "$setOnInsert": {
                "added_at": datetime.now(),
                "timezone": timezone or "UTC",
                "roles": {}
            }
        }

        result = await self.groups_col.update_one(
            {"chat_id": chat_id},
            update_data,
            upsert=True
        )

        group = await self.get_group(chat_id)
        if group is None:
            raise RuntimeError("Failed to retrieve group after registration")
        return group

    async def get_group(self, chat_id: int) -> Optional[Dict[str, Any]]:
        """
        Get a group by chat ID.

        Args:
            chat_id: Telegram chat ID

        Returns:
            Group document or None
        """
        return await self.groups_col.find_one({"chat_id": chat_id})

    async def get_user_role(self, user_id: int, chat_id: int) -> str:
        """
        Get user's role in a group.

        Args:
            user_id: Telegram user ID
            chat_id: Telegram chat ID

        Returns:
            Role string (defaults to ROLE_EMPLOYEE)
        """
        group = await self.get_group(chat_id)

        if not group:
            return ROLE_EMPLOYEE

        roles = group.get("roles", {})
        # Use string key for consistency
        return roles.get(str(user_id), ROLE_EMPLOYEE)

    async def set_user_role(
        self,
        chat_id: int,
        user_id: int,
        role: str
    ) -> bool:
        """
        Set a user's role in a group.

        Args:
            chat_id: Telegram chat ID
            user_id: Telegram user ID (as int)
            role: Role to assign

        Returns:
            True if successful
        """
        await self.groups_col.update_one(
            {"chat_id": chat_id},
            {"$set": {f"roles.{user_id}": role}},  # Store as string key
            upsert=True
        )
        return True

    async def get_all_roles(self, chat_id: int) -> Dict[str, str]:
        """
        Get all roles in a group.

        Args:
            chat_id: Telegram chat ID

        Returns:
            Dictionary of {user_id_str: role}
        """
        group = await self.get_group(chat_id)
        if not group:
            return {}
        return group.get("roles", {})

    async def update_group_timezone(self, chat_id: int, timezone: str) -> bool:
        """
        Update group timezone.

        Args:
            chat_id: Telegram chat ID
            timezone: Timezone string (e.g., "Asia/Tashkent")

        Returns:
            True if successful
        """
        await self.groups_col.update_one(
            {"chat_id": chat_id},
            {"$set": {"timezone": timezone}}
        )
        return True

    async def get_group_timezone(self, chat_id: int) -> str:
        """
        Get group timezone.

        Args:
            chat_id: Telegram chat ID

        Returns:
            Timezone string (defaults to UTC)
        """
        group = await self.get_group(chat_id)
        if not group:
            return "UTC"
        return group.get("timezone", "UTC")

    async def get_group_members(self, chat_id: int) -> List[Dict[str, Any]]:
        """
        Get all members with roles in a group.

        Args:
            chat_id: Telegram chat ID

        Returns:
            List of members with their roles (from users collection with group roles)
        """
        # Get all roles for this group
        group = await self.get_group(chat_id)
        if not group:
            return []

        roles = group.get("roles", {})
        if not roles:
            return []

        # Import UserService here to avoid circular import
        from .user_service import UserService

        # Create a temporary UserService instance to fetch users
        users_col = self.db.users
        members = []

        for user_id_str, role in roles.items():
            user_id = int(user_id_str)
            user = await users_col.find_one({"user_id": user_id})

            if user:
                # Create display name from username or first_name
                username = user.get("username")
                first_name = user.get("first_name", "")
                last_name = user.get("last_name", "")

                if username:
                    display_name = f"@{username}"
                else:
                    display_name = f"{first_name} {last_name}".strip() or f"User {user_id}"

                members.append({
                    "user_id": user_id,
                    "display_name": display_name,
                    "role": role,
                    "username": username,
                    "first_name": first_name,
                    "last_name": last_name
                })

        return members
