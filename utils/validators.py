"""
Input validation utilities for the bot.
"""
import re
from typing import Optional, Tuple
from datetime import datetime
from config import (
    MAX_TASK_DESCRIPTION_LENGTH,
    ALL_ROLES,
    STATUS_IN_PROGRESS,
    STATUS_UNDER_REVIEW,
    STATUS_APPROVED,
    STATUS_REVISION,
    STATUS_OVERDUE,
    STATUS_CANCELLED,
)


def validate_role(role: str) -> Tuple[bool, Optional[str]]:
    if not role:
        return False, "Rol kiritilmadi."
    if role.lower() not in ALL_ROLES:
        return False, f"Noto'g'ri rol! Mavjud rollar: {', '.join(ALL_ROLES)}"
    return True, None


def validate_username(username: str) -> Tuple[bool, Optional[str]]:
    if not username:
        return False, "Foydalanuvchi nomi kiritilmadi."
    clean = username.lstrip("@")
    if not re.match(r'^[a-zA-Z0-9_]{5,32}$', clean):
        return False, "Noto'g'ri foydalanuvchi nomi formati."
    return True, None


def validate_task_description(description: str) -> Tuple[bool, Optional[str]]:
    if not description or not description.strip():
        return False, "Vazifa tavsifi bo'sh bo'lishi mumkin emas."
    if len(description.strip()) > MAX_TASK_DESCRIPTION_LENGTH:
        return False, f"Vazifa tavsifi juda uzun! Maksimum {MAX_TASK_DESCRIPTION_LENGTH} belgi."
    return True, None


def validate_task_id(task_id: str) -> Tuple[bool, Optional[str]]:
    if not task_id:
        return False, "Vazifa ID kiritilmadi."
    if not re.match(r'^[0-9a-fA-F]{24}$', task_id):
        return False, "Noto'g'ri vazifa ID formati."
    return True, None


def truncate_text(text: str, max_length: int = 100, suffix: str = "...") -> str:
    if not text:
        return ""
    if len(text) <= max_length:
        return text
    return text[:max_length - len(suffix)] + suffix


def format_task_id(task_id: str) -> str:
    if len(task_id) >= 8:
        return f"#{task_id[:8]}"
    return f"#{task_id}"


def escape_markdown(text: str) -> str:
    special_chars = r'_*[]()~`>#+-=|{}.!'
    return ''.join(f'\\{char}' if char in special_chars else char for char in text)


def safe_username(username: Optional[str]) -> str:
    if not username:
        return "Noma'lum"
    return f"@{username.lstrip('@')}"


def safe_name(first_name: Optional[str], last_name: Optional[str] = None) -> str:
    parts = []
    if first_name:
        parts.append(first_name)
    if last_name:
        parts.append(last_name)
    return " ".join(parts) if parts else "Noma'lum"


def parse_deadline(text: str) -> Optional[datetime]:
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


_STATUS_EMOJI = {
    STATUS_IN_PROGRESS: "⏳",
    STATUS_UNDER_REVIEW: "🔍",
    STATUS_APPROVED: "✅",
    STATUS_REVISION: "🔄",
    STATUS_OVERDUE: "🚨",
    STATUS_CANCELLED: "❌",
}

_STATUS_LABEL = {
    STATUS_IN_PROGRESS: "Jarayonda",
    STATUS_UNDER_REVIEW: "Tekshiruvda",
    STATUS_APPROVED: "Tasdiqlandi",
    STATUS_REVISION: "Qayta ishlash",
    STATUS_OVERDUE: "Muddati o'tgan",
    STATUS_CANCELLED: "Bekor qilindi",
}


def format_task_card(task: dict, assignee_name: str = "") -> str:
    """Format a task as an HTML-formatted Telegram message."""
    task_id = task.get("task_id", "")
    title = task.get("title", "")
    description = task.get("description", "")
    deadline = task.get("deadline")
    status = task.get("status", "")
    revision_note = task.get("revision_note")

    short_id = task_id[:8] if len(task_id) >= 8 else task_id
    emoji = _STATUS_EMOJI.get(status, "📋")
    label = _STATUS_LABEL.get(status, status)

    deadline_str = ""
    if deadline:
        if isinstance(deadline, datetime):
            deadline_str = deadline.strftime("%d.%m.%Y %H:%M")
        else:
            deadline_str = str(deadline)

    parts = [f"<b>Vazifa #{short_id}</b>", ""]
    if title:
        parts.append(f"<b>Sarlavha:</b> {title}")
    if description:
        parts.append(f"<b>Tavsif:</b> {truncate_text(description, 300)}")
    if deadline_str:
        parts.append(f"<b>Muddat:</b> {deadline_str}")
    parts.append(f"<b>Holat:</b> {emoji} {label}")
    if assignee_name:
        parts.append(f"<b>Ijrochi:</b> {assignee_name}")
    if revision_note:
        parts.append(f"<b>Rad etish sababi:</b> {revision_note}")

    return "\n".join(p for p in parts if p or p == "")
