"""
Bot configuration constants.
All environment-based settings and magic numbers should be defined here.
"""
import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

# Bot credentials
BOT_TOKEN = os.getenv("BOT_TOKEN")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
DB_NAME = os.getenv("DB_NAME", "task_bot")

# Super Admin configuration
SUPER_ADMIN_ID = int(os.getenv("SUPER_ADMIN_ID", "0"))

# Role constants
ROLE_SUPER_ADMIN = "super_admin"
ROLE_ADMIN = "admin"
ROLE_MANAGER = "menejer"
ROLE_EMPLOYEE = "xodim"
ALL_ROLES = [ROLE_SUPER_ADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_EMPLOYEE]
ADMIN_ROLES = [ROLE_SUPER_ADMIN, ROLE_ADMIN]  # Roles that can assign admin roles

# Task status constants
STATUS_PENDING = "kutilmoqda"
STATUS_COMPLETED = "bajarildi"
STATUS_CANCELLED = "bekor_qilindi"
STATUS_IN_PROGRESS = "jarayonda"
STATUS_UNDER_REVIEW = "tekshiruvda"
STATUS_APPROVED = "tasdiqlandi"
STATUS_REVISION = "qayta_ishlash"
STATUS_OVERDUE = "muddati_otgan"
ALL_STATUSES = [STATUS_PENDING, STATUS_COMPLETED, STATUS_CANCELLED, STATUS_IN_PROGRESS, STATUS_UNDER_REVIEW, STATUS_APPROVED, STATUS_REVISION, STATUS_OVERDUE]

# Allowed FSM transitions (state machine enforcement)
ALLOWED_TRANSITIONS = {
    STATUS_IN_PROGRESS: [STATUS_UNDER_REVIEW, STATUS_OVERDUE],
    STATUS_UNDER_REVIEW: [STATUS_APPROVED, STATUS_REVISION],
    STATUS_REVISION: [STATUS_UNDER_REVIEW],
    STATUS_APPROVED: [],
    STATUS_OVERDUE: [STATUS_UNDER_REVIEW],
}

# Conversation states for multi-step /topshirish command
(TASK_TITLE, TASK_DESC, TASK_DEADLINE,
 TASK_ASSIGNEE, TASK_REVIEWER, TASK_CONFIRM) = range(6)

REJECT_REASON = 10   # separate conversation state for rejection flow

# Message limits
MAX_TASK_DESCRIPTION_LENGTH = 1000
MAX_TASKS_PER_LIST = 20
MAX_REMINDER_TASKS = 1000

# Rate limiting (requests per minute per user)
RATE_LIMIT_PER_MINUTE = 30
RATE_LIMIT_PER_HOUR = 100

# Reminder settings
REMINDER_START_HOUR = 9
REMINDER_END_HOUR = 20
REMINDER_INTERVAL_MINUTES = 120  # 2 hours
DEFAULT_TIMEZONE = "UTC"

# Pagination
TASKS_PER_PAGE = 10

# Cron/Interval settings
REMINDER_CHECK_INTERVAL_SECONDS = 300  # Check every 5 minutes

# Error messages
ERROR_GENERIC = "Xatolik yuz berdi. Iltimos, keyinroq urinib ko'ring."
ERROR_PERMISSION_DENIED = "⛔ Sizda bu amalni bajarish uchun ruxsat yo'q!"
ERROR_NOT_FOUND = "Ma'lumot topilmadi."
ERROR_INVALID_INPUT = "Noto'g'ri ma'lumot kiritildi."
ERROR_RATE_LIMIT = "⚠️ Juda ko'p so'rov. Iltimos, biroz kutib turing."
