"""
Base database service with common functionality.
"""
from typing import Optional, Dict, Any, List
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase


class BaseService:
    """Base service for database operations."""

    def __init__(self, client: AsyncIOMotorClient, db_name: str):
        self.client = client
        self.db: AsyncIOMotorDatabase = client[db_name]

    async def ensure_indexes(self):
        """
        Create database indexes.
        Override in child classes to define specific indexes.
        """
        pass

    async def close(self):
        """Close database connection."""
        self.client.close()

    def _id_to_str(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        """Convert MongoDB ObjectId to string in document."""
        if doc and '_id' in doc:
            doc['id'] = str(doc['_id'])
        return doc

    def _ids_to_str(self, docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert MongoDB ObjectIds to strings in list of documents."""
        return [self._id_to_str(doc) for doc in docs]
