"""
Rate limiter for preventing command spam.
Uses in-memory storage with automatic cleanup.
"""
import time
import asyncio
from typing import Dict, Tuple
from collections import defaultdict

from config import RATE_LIMIT_PER_MINUTE, RATE_LIMIT_PER_HOUR


class RateLimiter:
    """
    Token bucket rate limiter implementation.
    Tracks requests per user with automatic cleanup of old entries.
    """

    def __init__(self):
        # {user_id: [(timestamp, count)]}
        self._requests: Dict[int, list] = defaultdict(list)
        self._cleanup_interval = 300  # 5 minutes
        self._max_age_seconds = 3600  # 1 hour
        self._cleanup_task = None

    async def start(self):
        """Start the automatic cleanup task."""
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())

    async def stop(self):
        """Stop the cleanup task."""
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass

    async def _cleanup_loop(self):
        """Periodically clean up old request records."""
        while True:
            await asyncio.sleep(self._cleanup_interval)
            await self._cleanup()

    async def _cleanup(self):
        """Remove request records older than max_age."""
        now = time.time()
        for user_id in list(self._requests.keys()):
            # Remove entries older than max_age
            self._requests[user_id] = [
                (ts, count) for ts, count in self._requests[user_id]
                if now - ts < self._max_age_seconds
            ]
            # Remove empty user records
            if not self._requests[user_id]:
                del self._requests[user_id]

    def check(self, user_id: int) -> Tuple[bool, int]:
        """
        Check if user is within rate limits.

        Args:
            user_id: Telegram user ID

        Returns:
            Tuple of (is_allowed, retry_after_seconds)
        """
        now = time.time()
        user_requests = self._requests[user_id]

        # Filter to only recent requests (within time windows)
        one_minute_ago = now - 60
        one_hour_ago = now - 3600

        recent_minute = [r for r in user_requests if r[0] > one_minute_ago]
        recent_hour = [r for r in user_requests if r[0] > one_hour_ago]

        # Check per-minute limit
        if len(recent_minute) >= RATE_LIMIT_PER_MINUTE:
            # Calculate retry after
            oldest_recent = min(r[0] for r in recent_minute)
            retry_after = int(60 - (now - oldest_recent)) + 1
            return False, retry_after

        # Check per-hour limit
        if len(recent_hour) >= RATE_LIMIT_PER_HOUR:
            oldest_recent = min(r[0] for r in recent_hour)
            retry_after = int(3600 - (now - oldest_recent)) + 1
            return False, retry_after

        # User is within limits, record this request
        self._requests[user_id].append((now, 1))
        return True, 0

    def reset_user(self, user_id: int):
        """Reset rate limit for a specific user (admin use)."""
        if user_id in self._requests:
            del self._requests[user_id]


# Global rate limiter instance
rate_limiter = RateLimiter()
