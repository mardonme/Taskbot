"""
Input validation utilities for the bot.
"""
import re
from typing import Optional, Tuple
from datetime import datetime
from config import (
    MAX_TASK_DESCRIPTION_LENGTH,
    ALL_ROLES,
    ROLE_SUPER_ADMIN,
    ROLE_ADMIN,
    ROLE_MANAGER,
    ROLE_EMPLOYEE
)


def validate_role(role: str) -> Tuple[bool, Optional[str]]:
    """
    Validate a role string.

    Args:
        role: Role string to validate

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not role:
        return False, "Rol kiritilmadi."

    role_lower = role.lower()
    if role_lower not in ALL_ROLES:
        return False, f"Noto'g'ri rol! Quyidagilardan foydalaning: {', '.join(ALL_ROLES)}"

    return True, None


def validate_username(username: str) -> Tuple[bool, Optional[str]]:
    """
    Validate a Telegram username.

    Args:
        username: Username string (with or without @)

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not username:
        return False, "Foydalanuvchi nomi kiritilmadi."

    # Remove @ prefix if present
    clean_username = username.lstrip("@")

    # Username validation: 5-32 chars, alphanumeric and underscore
    if not re.match(r'^[a-zA-Z0-9_]{5,32}$', clean_username):
        return False, "Noto'g'ri foydalanuvchi nomi formati."

    return True, None


def validate_task_description(description: str) -> Tuple[bool, Optional[str]]:
    """
    Validate a task description.

    Args:
        description: Task description text

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not description or not description.strip():
        return False, "Vazifa tavsifi bo'sh bo'lishi mumkin emas."

    description = description.strip()

    if len(description) > MAX_TASK_DESCRIPTION_LENGTH:
        return False, f"Vazifa tavsifi juda uzun! Maksimum {MAX_TASK_DESCRIPTION_LENGTH} belgi."

    return True, None


def validate_task_id(task_id: str) -> Tuple[bool, Optional[str]]:
    """
    Validate a task ID format.

    Args:
        task_id: Task ID string

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not task_id:
        return False, "Vazifa ID kiritilmadi."

    # MongoDB ObjectId is 24 hex characters
    if not re.match(r'^[0-9a-fA-F]{24}$', task_id):
        return False, "Noto'g'ri vazifa ID formati."

    return True, None


def truncate_text(text: str, max_length: int = 100, suffix: str = "...") -> str:
    """
    Safely truncate text to a maximum length.

    Args:
        text: Text to truncate
        max_length: Maximum length
        suffix: Suffix to add if truncated

    Returns:
        Truncated text
    """
    if not text:
        return ""

    if len(text) <= max_length:
        return text

    return text[:max_length - len(suffix)] + suffix


def format_task_id(task_id: str) -> str:
    """
    Format a task ID for display (shorter version).

    Args:
        task_id: Full task ID (MongoDB ObjectId)

    Returns:
        Shortened display ID
    """
    if len(task_id) >= 8:
        return f"#{task_id[:8]}"
    return f"#{task_id}"


def escape_markdown(text: str) -> str:
    """
    Escape special characters for Telegram MarkdownV2.

    Args:
        text: Text to escape

    Returns:
        Escaped text
    """
    special_chars = r'_*[]()~`>#+-=|{}.!'
    return ''.join(f'\\{char}' if char in special_chars else char for char in text)


def safe_username(username: Optional[str]) -> str:
    """
    Get a safe display username.

    Args:
        username: Username string or None

    Returns:
        Safe username for display
    """
    if not username:
        return "Noma'lum"
    return f"@{username.lstrip('@')}"


def safe_name(first_name: Optional[str], last_name: Optional[str] = None) -> str:
    """
    Get a safe display full name.

    Args:
        first_name: First name
        last_name: Last name (optional)

    Returns:
        Safe full name for display
    """
    parts = []
    if first_name:
        parts.append(first_name)
    if last_name:
        parts.append(last_name)

    if not parts:
        return "Noma'lum"

    return " ".join(parts)


def parse_deadline(text: str) -> Optional[datetime]:
    """
    Parse deadline from text.

    Accepts: "DD.MM.YYYY" or "DD.MM.YYYY HH:MM"

    Args:
        text: Deadline string to parse

    Returns:
        datetime object or None if parsing fails
    """
    try:
        # Try parsing with time (HH:MM)
        dt = datetime.strptime(text.strip(), "%d.%m.%Y %H:%M")
        return dt
    except ValueError:
        try:
            # Try parsing without time (defaults to 00:00)
            dt = datetime.strptime(text.strip(), "%d.%m.%Y")
            return dt
        except ValueError:
            return None


def format_task_card(task: dict, assignee_name: str = "") -> str:
    """
    Format a task as an HTML-formatted Telegram message.

    Args:
        task: Task document dictionary
        assignee_name: Name of the assignee for display

    Returns:
        HTML-formatted message string
    """
    status_emojis = {
        "jarayonda": "⏳",
        "tekshiruvda": "🔍",
        "tasdiqlandi": "✅",
        "qayta_ishlash": "🔄",
        "muddati_otgan": "🚨",
        "kutilmoqda": "⏳",  # Legacy status
        "bajarildi": "✅",   # Legacy status
    }

    task_id = task.get("task_id", "")
    title = task.get("title", "")
    description = task.get("description", "")
    deadline = task.get("deadline")
    status = task.get("status", "")
    assignee_display = assignee_name or "Noma'lum"

    # Short ID for display
    short_id = task_id[:8] if len(task_id) >= 8 else task_id

    # Format deadline
    deadline_str = ""
    if deadline:
        if isinstance(deadline, datetime):
            deadline_str = deadline.strftime("%d.%m.%Y %H:%M")
        else:
            deadline_str = str(deadline)

    # Get status emoji
    emoji = status_emojis.get(status, "📋")

    # Build HTML message
    parts = [
        f"<b>Vazifa #{short_id}</b>",
        f"",
        f"<b>Sarlavha:</b> {title}" if title else "",
        f"<b>Tavsif:</b> {description}" if description else "",
        f"<b>Muddat:</b> {deadline_str}" if deadline_str else "",
        f"<b>Holat:</b> {emoji} {status}",
        f"<b>Ijrochi:</b> {assignee_display}",
    ]

    # Remove empty lines
    parts = [p for p in parts if p]

    return "\n".join(parts)
