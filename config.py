"""
Bot configuration constants.
All environment-based settings and magic numbers should be defined here.
"""
import os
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
ADMIN_ROLES = [ROLE_SUPER_ADMIN, ROLE_ADMIN]

# Task status constants — clean linear workflow
STATUS_IN_PROGRESS = "jarayonda"        # Assigned to employee, work in progress
STATUS_UNDER_REVIEW = "tekshiruvda"     # Employee submitted, awaiting reviewer
STATUS_APPROVED = "tasdiqlandi"         # Reviewer approved — terminal success
STATUS_REVISION = "qayta_ishlash"       # Reviewer rejected, returned to employee
STATUS_OVERDUE = "muddati_otgan"        # System: deadline passed while in progress
STATUS_CANCELLED = "bekor_qilindi"      # Admin/manager cancelled — terminal

# Active statuses (task is still "alive" and needs attention)
ACTIVE_STATUSES = [STATUS_IN_PROGRESS, STATUS_UNDER_REVIEW, STATUS_REVISION, STATUS_OVERDUE]

# Terminal statuses (task is done, no further action)
TERMINAL_STATUSES = [STATUS_APPROVED, STATUS_CANCELLED]

ALL_STATUSES = ACTIVE_STATUSES + TERMINAL_STATUSES

# FSM transitions: current_status → [allowed next statuses]
ALLOWED_TRANSITIONS = {
    STATUS_IN_PROGRESS:  [STATUS_UNDER_REVIEW, STATUS_OVERDUE, STATUS_CANCELLED],
    STATUS_UNDER_REVIEW: [STATUS_APPROVED, STATUS_REVISION, STATUS_CANCELLED],
    STATUS_REVISION:     [STATUS_UNDER_REVIEW, STATUS_CANCELLED],
    STATUS_OVERDUE:      [STATUS_UNDER_REVIEW, STATUS_CANCELLED],
    STATUS_APPROVED:     [],  # terminal
    STATUS_CANCELLED:    [],  # terminal
}

# Conversation states for multi-step /topshirish command
(TASK_TITLE, TASK_DESC, TASK_DEADLINE, TASK_ASSIGNEE, TASK_REVIEWER, TASK_CONFIRM) = range(6)

REJECT_REASON = 10  # separate conversation state for rejection flow

# Message limits
MAX_TASK_DESCRIPTION_LENGTH = 1000
MAX_TASKS_PER_LIST = 20

# Rate limiting (requests per minute/hour per user)
RATE_LIMIT_PER_MINUTE = 30
RATE_LIMIT_PER_HOUR = 100

# Reminder settings
REMINDER_START_HOUR = 9
REMINDER_END_HOUR = 20
REMINDER_INTERVAL_MINUTES = 120  # 2 hours between general reminders

# Pagination
TASKS_PER_PAGE = 10

# Cron/Interval settings
REMINDER_CHECK_INTERVAL_SECONDS = 300  # 5 minutes

# Error messages (Uzbek)
ERROR_GENERIC = "Xatolik yuz berdi. Iltimos, keyinroq urinib ko'ring."
ERROR_PERMISSION_DENIED = "⛔ Sizda bu amalni bajarish uchun ruxsat yo'q!"
ERROR_NOT_FOUND = "Ma'lumot topilmadi."
ERROR_INVALID_INPUT = "Noto'g'ri ma'lumot kiritildi."
ERROR_RATE_LIMIT = "⚠️ Juda ko'p so'rov. Iltimos, biroz kutib turing."
