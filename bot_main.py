"""
Telegram Task Management Bot - Refactored Version

Key improvements:
1. Secure task IDs using MongoDB ObjectId
2. Protected callbacks with user verification
3. Batch queries to eliminate N+1 problems
4. Proper database indexes
5. Rate limiting
6. Improved error handling
7. UTC-based reminder system
8. Separated service layer
"""

import os
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional
from traceback import format_exc

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
    ApplicationBuilder,
    ConversationHandler,
)
from telegram.error import BadRequest, Forbidden
from motor.motor_asyncio import AsyncIOMotorClient

# Config and services
from config import (
    STATUS_IN_PROGRESS,
    STATUS_UNDER_REVIEW,
    STATUS_APPROVED,
    STATUS_REVISION,
    STATUS_OVERDUE,
    STATUS_PENDING,
    STATUS_COMPLETED,
    STATUS_CANCELLED,
    TASK_TITLE,
    TASK_DESC,
    TASK_DEADLINE,
    TASK_ASSIGNEE,
    TASK_REVIEWER,
    TASK_CONFIRM,
    REJECT_REASON,
    ROLE_SUPER_ADMIN,
    ROLE_ADMIN,
    ROLE_MANAGER,
    ROLE_EMPLOYEE,
    MAX_TASKS_PER_LIST,
    REMINDER_START_HOUR,
    REMINDER_END_HOUR,
    REMINDER_INTERVAL_MINUTES,
    REMINDER_CHECK_INTERVAL_SECONDS,
    ERROR_RATE_LIMIT,
    ERROR_PERMISSION_DENIED,
    DB_NAME,
    SUPER_ADMIN_ID,
    ADMIN_ROLES,
)
from services import UserService, GroupService, TaskService
from utils import (
    rate_limiter,
    validate_role,
    validate_username,
    validate_task_description,
    validate_task_id,
    truncate_text,
    format_task_id,
    safe_username,
    safe_name,
)
from utils.validators import parse_deadline, format_task_card

# Setup logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Load environment
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")

# Database connection
mongo_client = AsyncIOMotorClient(MONGO_URI)


class TaskBot:
    """
    Main bot class with all command handlers.
    """

    def __init__(self):
        self.user_service = UserService(mongo_client, DB_NAME)
        self.group_service = GroupService(mongo_client, DB_NAME)
        self.task_service = TaskService(mongo_client, DB_NAME)
        self.scheduler_running = False

    def is_super_admin(self, user_id: int) -> bool:
        """Check if user is the Super Admin."""
        return user_id == SUPER_ADMIN_ID

    async def has_admin_privileges(self, user_id: int, chat_id: int) -> bool:
        """Check if user has admin privileges (Admin or Super Admin)."""
        if self.is_super_admin(user_id):
            return True

        user_role = await self.group_service.get_user_role(user_id, chat_id)
        return user_role in [ROLE_ADMIN, ROLE_MANAGER]

    async def initialize(self, application):
        """Initialize database indexes and start services."""
        await self.user_service.ensure_indexes()
        await self.group_service.ensure_indexes()
        await self.task_service.ensure_indexes()
        await rate_limiter.start()
        logger.info("Bot services initialized")

    async def shutdown(self):
        """Cleanup on shutdown."""
        await rate_limiter.stop()
        mongo_client.close()
        logger.info("Bot shutdown complete")

    # ========================================================================
    # TRACKING & REGISTRATION
    # ========================================================================

    async def track_user(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Track user activity on any interaction."""
        user = update.effective_user
        if user and not user.is_bot:
            await self.user_service.update_last_active(user.id)

    # ========================================================================
    # COMMAND HANDLERS
    # ========================================================================

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /start command."""
        user = update.effective_user
        chat = update.effective_chat

        # Rate limit check
        allowed, retry_after = rate_limiter.check(user.id)
        if not allowed:
            await update.message.reply_text(
                f"{ERROR_RATE_LIMIT} {retry_after} soniyadan so'ng urinib ko'ring."
            )
            return

        # Register user
        await self.user_service.register_or_update_user(
            user.id, user.username, user.first_name, user.last_name
        )

        if chat.type == "private":
            welcome_msg = (
                f"👋 Xush kelibsiz {user.first_name}!\n\n"
                "Bu Vazifalarni Boshqarish Boti.\n\n"
                "📋 Buyruqlar:\n"
                "/yordam - Barcha buyruqlarni ko'rsatish\n"
                "/vazifalarim - Sizning vazifalaringiz\n"
                "/statistika - Sizning statistikangiz\n\n"
                "Vazifalarni boshqarishni boshlash uchun meni guruhga qo'shing!"
            )
        else:
            welcome_msg = (
                "👋 Vazifalarni Boshqarish Boti faollashtirildi!\n\n"
                "Adminlar foydalanishi mumkin:\n"
                "/rolbelgila - Foydalanuvchi rollarini belgilash\n"
                "/topshirish - Vazifa topshirish\n\n"
                "Barcha buyruqlar uchun /yordam yozing"
            )

            # Register group
            await self.group_service.register_group(
                chat.id, chat.title or "Unknown", chat.type
            )

        await update.message.reply_text(welcome_msg)
        logger.info(f"User {user.id} started bot in {chat.type}")

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /yordam command."""
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        user_role = await self.group_service.get_user_role(user_id, chat_id)

        help_text = "📚 *Vazifalarni Boshqarish Boti Buyruqlari*\n\n"

        help_text += "*Barcha foydalanuvchilar:*\n"
        help_text += "/start - Botni ishga tushirish\n"
        help_text += "/yordam - Ushbu yordamni ko'rsatish\n"
        help_text += "/vazifalarim - Sizning vazifalaringizni ko'rish\n"
        help_text += "/bajarildi - Vazifani bajarilgan deb belgilash\n"
        help_text += "/statistika - Sizning statistikangiz\n\n"

        if user_role in [ROLE_ADMIN, ROLE_MANAGER]:
            help_text += "*Admin/Menejer:*\n"
            help_text += "/topshirish - Vazifa topshirish\n"
            help_text += "/vazifalar - Barcha vazifalarni ko'rish\n"
            help_text += "/hisobot - Vazifalar hisoboti\n\n"

        if user_role == ROLE_ADMIN:
            help_text += "*Faqat Admin:*\n"
            help_text += "/rolbelgila - Foydalanuvchi rolini belgilash (faqat xodim/menejer)\n"
            help_text += "/rollar - Barcha rollarni ko'rish\n"

        if user_role == ROLE_SUPER_ADMIN:
            help_text += "*Super Admin:*\n"
            help_text += "/rolbelgila - Barcha rollarni belgilash (admin, menejer, xodim)\n"
            help_text += "/rollar - Barcha rollarni ko'rish\n"

        try:
            await update.message.reply_text(help_text, parse_mode="Markdown")
        except BadRequest:
            await update.message.reply_text(help_text)  # Fallback without markdown

    async def set_role(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /rolbelgila command (admin/super admin only)."""
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Validate input first
        if len(context.args) < 2:
            await update.message.reply_text(
                "Foydalanish: /rolbelgila @username rol\n"
                "Rollar: super_admin, admin, menejer, xodim"
            )
            return

        username_input = context.args[0]
        role_input = context.args[1]

        # Validate username
        is_valid, error = validate_username(username_input)
        if not is_valid:
            await update.message.reply_text(error)
            return

        # Validate role
        is_valid, error = validate_role(role_input)
        if not is_valid:
            await update.message.reply_text(error)
            return

        username = username_input.lstrip("@")
        role = role_input.lower()

        # Check permissions - Super Admin has full privileges everywhere
        is_super_admin = (user_id == SUPER_ADMIN_ID)

        if not is_super_admin:
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            member = await context.bot.get_chat_member(chat.id, user_id)
            is_tg_admin = member.status in ["creator", "administrator"]

            if user_role != ROLE_ADMIN and not is_tg_admin:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

            # Regular Admin can only assign employee and manager roles
            if role in [ROLE_ADMIN, ROLE_SUPER_ADMIN]:
                await update.message.reply_text(
                    "⛔ Faqat Super Admin admin rolini belgilashi mumkin!"
                )
                return

        # Find user by username
        target_user = await self.user_service.get_user_by_username(username)

        if not target_user:
            await update.message.reply_text(
                f"Foydalanuvchi @{username} ma'lumotlar bazasida topilmadi!\n"
                "U botni /start bilan boshlaganiga ishonch hosil qiling."
            )
            return

        # Set role
        await self.group_service.set_user_role(chat.id, target_user["user_id"], role)

        await update.message.reply_text(
            f"✅ Rol yangilandi!\n"
            f"Foydalanuvchi: @{username}\n"
            f"Rol: {role}"
        )
        logger.info(f"User {target_user['user_id']} role set to {role} in group {chat.id}")

    async def assign_task(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /topshirish command."""
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Vazifalar faqat guruhlarda topshirilishi mumkin!")
            return

        # Check permissions - Super Admin has full privileges
        if not self.is_super_admin(user_id):
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

        # Validate input
        if len(context.args) < 2:
            await update.message.reply_text(
                "Foydalanish: /topshirish @username Vazifa tavsifi\n"
                "Misol: /topshirish @ali Oylik hisobotni tayyorlash"
            )
            return

        username_input = context.args[0]
        description = " ".join(context.args[1:])

        # Validate username
        is_valid, error = validate_username(username_input)
        if not is_valid:
            await update.message.reply_text(error)
            return

        # Validate description
        is_valid, error = validate_task_description(description)
        if not is_valid:
            await update.message.reply_text(error)
            return

        username = username_input.lstrip("@")

        # Find assignee
        assignee = await self.user_service.get_user_by_username(username)

        if not assignee:
            await update.message.reply_text(
                f"Foydalanuvchi @{username} topilmadi!\n"
                "U botni /start bilan boshlaganiga ishonch hosil qiling."
            )
            return

        # Create task
        task_id = await self.task_service.create_task(
            chat_id=chat.id,
            assigned_by=user_id,
            assigned_to=assignee["user_id"],
            description=description
        )

        # Get task details
        task = await self.task_service.get_task(task_id)

        # Create inline keyboard (task-specific button)
        keyboard = [
            [InlineKeyboardButton("✅ Bajarildi", callback_data=f"complete_{task_id}")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        # Send confirmation in group
        await update.message.reply_text(
            f"📋 *Vazifa Topshirildi*\n\n"
            f"Kimga: {safe_username(assignee.get('username'))}\n"
            f"Vazifa: {truncate_text(description, 200)}\n"
            f"Holat: Kutilmoqda\n"
            f"ID: `{format_task_id(task_id)}`\n\n"
            f"Xodim bajarib bo'lguncha eslatmalar oladi.",
            parse_mode="Markdown",
            reply_markup=reply_markup
        )

        # Try to send DM to assignee
        try:
            await context.bot.send_message(
                chat_id=assignee["user_id"],
                text=(
                    f"📋 *Yangi Vazifa Topshirildi*\n\n"
                    f"Guruh: {chat.title}\n"
                    f"Vazifa: {truncate_text(description, 300)}\n"
                    f"ID: `{format_task_id(task_id)}`\n\n"
                    f"Vazifani tezroq bajaring! 👨‍💻"
                ),
                parse_mode="Markdown",
                reply_markup=reply_markup
            )
            logger.info(f"DM sent to assignee {assignee['user_id']}")
        except Forbidden:
            logger.warning(f"Cannot send DM to user {assignee['user_id']} (bot not started)")
        except Exception as e:
            logger.error(f"Error sending DM: {e}")

        logger.info(f"Task {task_id} created by {user_id} for {assignee['user_id']}")

    async def my_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /vazifalarim command."""
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        tasks = await self.task_service.get_user_pending_tasks(user_id)

        if not tasks:
            await update.message.reply_text("✅ Sizda kutilayotgan vazifalar yo'q!")
            return

        # Batch fetch all groups and assigners
        chat_ids = list(set(t["chat_id"] for t in tasks))
        assigner_ids = list(set(t["assigned_by"] for t in tasks))

        groups = {}
        for chat_id in chat_ids:
            group = await self.group_service.get_group(chat_id)
            if group:
                groups[chat_id] = group

        assigners = await self.user_service.get_users_by_ids(assigner_ids)

        # Build message
        message = "📋 *Sizning Kutilayotgan Vazifalaringiz:*\n\n"

        for i, task in enumerate(tasks[:MAX_TASKS_PER_LIST], 1):
            group_name = groups.get(task["chat_id"], {}).get("title", "Noma'lum Guruh")
            assigner_name = assigners.get(task["assigned_by"], {})
            assigner_display = safe_username(assigner_name.get("username"))

            age = datetime.now() - task["created_at"]
            age_str = f"{age.days} kun"

            message += (
                f"{i}. *{truncate_text(task['description'], 50)}*\n"
                f"   Guruh: {group_name}\n"
                f"   Topshiruvchi: {assigner_display}\n"
                f"   Vaqt: {age_str}\n"
                f"   ID: `{format_task_id(task['task_id'])}`\n\n"
            )

        if len(tasks) > MAX_TASKS_PER_LIST:
            message += f"\n... va yana {len(tasks) - MAX_TASKS_PER_LIST} ta vazifa"

        await update.message.reply_text(message, parse_mode="Markdown")

    async def complete_task(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /bajarildi command."""
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if len(context.args) < 1:
            await update.message.reply_text(
                "Foydalanish: /bajarildi task_id\n\n"
                "Vazifa ID larini /vazifalarim buyrug'i orqali topishingiz mumkin."
            )
            return

        task_id = context.args[0]

        # Validate task ID format
        is_valid, error = validate_task_id(task_id)
        if not is_valid:
            await update.message.reply_text(error)
            return

        # Complete task
        success, message, task = await self.task_service.complete_task(task_id, user_id)

        if success:
            await update.message.reply_text(
                f"✅ Vazifa bajarilgan deb belgilandi!\n\n"
                f"Vazifa: {truncate_text(task['description'], 200)}\n"
                f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
            )

            # Notify group
            try:
                await context.bot.send_message(
                    chat_id=task["chat_id"],
                    text=(
                        f"✅ *Vazifa Bajarildi!*\n\n"
                        f"Vazifa: {truncate_text(task['description'], 200)}\n"
                        f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
                    ),
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Error notifying group: {e}")

            logger.info(f"Task {task_id} completed by {user_id}")
        else:
            await update.message.reply_text(message)

    async def view_all_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /vazifalar command (admin/manager only)."""
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Check permissions - Super Admin has full privileges
        if not self.is_super_admin(user_id):
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

        tasks = await self.task_service.get_group_pending_tasks(chat.id)

        if not tasks:
            await update.message.reply_text("✅ Bu guruhda kutilayotgan vazifalar yo'q!")
            return

        # Batch fetch assignees
        assignee_ids = list(set(t["assigned_to"] for t in tasks))
        assignees = await self.user_service.get_users_by_ids(assignee_ids)

        message = f"📋 *{chat.title} dagi Kutilayotgan Vazifalar:*\n\n"

        for i, task in enumerate(tasks[:MAX_TASKS_PER_LIST], 1):
            assignee = assignees.get(task["assigned_to"], {})
            assignee_display = safe_username(assignee.get("username"))

            age = datetime.now() - task["created_at"]
            age_str = f"{age.days} kun, {age.seconds // 3600} soat"

            message += (
                f"{i}. {truncate_text(task['description'], 50)}\n"
                f"   Topshirilgan: {assignee_display}\n"
                f"   Vaqt: {age_str}\n"
                f"   ID: `{format_task_id(task['task_id'])}`\n\n"
            )

        if len(tasks) > MAX_TASKS_PER_LIST:
            message += f"\n... va yana {len(tasks) - MAX_TASKS_PER_LIST} ta vazifa"

        await update.message.reply_text(message, parse_mode="Markdown")

    async def stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /statistika command."""
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        stats = await self.task_service.get_user_stats(user_id)

        message = (
            f"📊 *Sizning Statistikangiz*\n\n"
            f"Jami Vazifalar: {stats['total']}\n"
            f"✅ Bajarilgan: {stats['completed']}\n"
            f"⏳ Kutilmoqda: {stats['pending']}\n"
            f"❌ Bekor qilingan: {stats['cancelled']}\n"
            f"📈 Bajarilish Darajasi: {stats['completion_rate']:.1f}%\n"
            f"⏱ O'rtacha Bajarilish Vaqti: {stats['avg_time_hours']:.1f} soat"
        )

        await update.message.reply_text(message, parse_mode="Markdown")

    async def report(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /hisobot command (admin/manager only)."""
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Check permissions - Super Admin has full privileges
        if not self.is_super_admin(user_id):
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

        stats = await self.task_service.get_group_stats(chat.id)

        # Batch fetch employees
        employee_ids = list(stats["employee_stats"].keys())
        employees = await self.user_service.get_users_by_ids(
            [int(eid) for eid in employee_ids]
        )

        message = f"📊 *{chat.title} uchun Vazifalar Hisoboti*\n\n"
        message += f"Jami Vazifalar: {stats['total']}\n"
        message += f"✅ Bajarilgan: {stats['completed']}\n"
        message += f"⏳ Kutilmoqda: {stats['pending']}\n"
        message += f"❌ Bekor qilingan: {stats['cancelled']}\n"
        message += f"📈 Bajarilish Darajasi: {stats['completion_rate']:.1f}%\n\n"

        message += "*Xodimlar Ko'rsatkichlari:*\n"
        for emp_id, emp_stats in stats["employee_stats"].items():
            employee = employees.get(int(emp_id), {})
            emp_name = safe_username(employee.get("username"))
            rate = (
                emp_stats["completed"] / emp_stats["total"] * 100
                if emp_stats["total"] > 0 else 0
            )
            message += (
                f"\n{emp_name}:\n"
                f"  Jami: {emp_stats['total']} | "
                f"✅ {emp_stats['completed']} | "
                f"⏳ {emp_stats['pending']} | "
                f"📈 {rate:.1f}%\n"
            )

        await update.message.reply_text(message, parse_mode="Markdown")

    async def list_roles(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /rollar command (admin/super admin only)."""
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Check permissions - Super Admin can always view roles
        if not self.is_super_admin(user_id):
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            if user_role != ROLE_ADMIN:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

        roles = await self.group_service.get_all_roles(chat.id)

        if not roles:
            await update.message.reply_text("Bu guruhda hech kim rol belgilanmagan!")
            return

        # Batch fetch users
        user_ids = [int(uid) for uid in roles.keys()]
        users = await self.user_service.get_users_by_ids(user_ids)

        message = f"👥 *{chat.title} dagi Rollar:*\n\n"

        for user_id_str, role in roles.items():
            user = users.get(int(user_id_str))
            if user:
                username = safe_username(user.get("username"))
                # Display Super Admin with special icon
                role_display = f"👑 {role}" if role == ROLE_SUPER_ADMIN else role
                message += f"{username}: *{role_display}*\n"

        await update.message.reply_text(message, parse_mode="Markdown")

    # ========================================================================
    # CALLBACK HANDLERS
    # ========================================================================

    async def callback_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle inline keyboard callbacks."""
        query = update.callback_query
        await query.answer()

        user_id = query.from_user.id

        # Rate limit check for callbacks (more lenient)
        # (Skipping rate limit for better UX on buttons)

        callback_data = query.data

        if callback_data == "complete_task":
            await query.edit_message_text(
                "Vazifani bajarish uchun:\n"
                "/bajarildi task_id\n\n"
                "Vazifa ID larini /vazifalarim da topishingiz mumkin"
            )
            return

        if callback_data.startswith("complete_"):
            task_id = callback_data.replace("complete_", "")

            # Validate task ID format
            is_valid, error = validate_task_id(task_id)
            if not is_valid:
                await query.edit_message_text(f"Xato: {error}")
                return

            # Complete task with user verification
            success, message, task = await self.task_service.complete_task(
                task_id, user_id
            )

            if success:
                # Disable the button by editing message
                new_markup = InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ Bajarildi", callback_data="already_completed")]
                ])

                await query.edit_message_text(
                    f"✅ Vazifa bajarilgan deb belgilandi!\n\n"
                    f"Vazifa: {truncate_text(task['description'], 200)}\n"
                    f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}",
                    reply_markup=new_markup
                )

                # Notify group
                try:
                    await context.bot.send_message(
                        chat_id=task["chat_id"],
                        text=(
                            f"✅ *Vazifa Bajarildi!*\n\n"
                            f"Vazifa: {truncate_text(task['description'], 200)}\n"
                            f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
                        ),
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.error(f"Error notifying group: {e}")

                logger.info(f"Task {task_id} completed via callback by {user_id}")
            else:
                await query.edit_message_text(message)

        elif callback_data == "already_completed":
            await query.answer("Bu vazifa allaqachon bajarilgan.", show_alert=True)

    # ========================================================================
    # MULTI-STEP /topshirish CONVERSATION HANDLERS
    # ========================================================================

    async def assign_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Start the multi-step task assignment conversation."""
        chat = update.effective_chat
        user_id = update.effective_user.id

        if chat.type == "private":
            await update.message.reply_text("Vazifalar faqat guruhlarda topshirilishi mumkin!")
            return ConversationHandler.END

        # Check permissions - Super Admin has full privileges
        if not self.is_super_admin(user_id):
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return ConversationHandler.END

        # Store chat_id for later use
        context.user_data["assign_chat_id"] = chat.id
        context.user_data["assign_user_id"] = user_id

        await update.message.reply_text(
            "📋 *Yangi vazifa yaratish*\n\n"
            "Vazifa sarlavhasini kiriting:",
            parse_mode="Markdown"
        )
        return TASK_TITLE

    async def assign_title(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task title input."""
        title = update.message.text.strip()
        if not title:
            await update.message.reply_text("❌ Sarlavha bo'sh bo'lmasligi kerak. Qayta kiriting:")
            return TASK_TITLE

        context.user_data["assign_title"] = title
        await update.message.reply_text("✅ Sarlavha qabul qilindi.\n\nVazifa tavsifini kiriting:")
        return TASK_DESC

    async def assign_description(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task description input."""
        description = update.message.text.strip()
        if not description:
            await update.message.reply_text("❌ Tavsif bo'sh bo'lmasligi kerak. Qayta kiriting:")
            return TASK_DESC

        context.user_data["assign_description"] = description
        await update.message.reply_text(
            "✅ Tavsif qabul qilindi.\n\n"
            "Muddatni kiriting (DD.MM.YYYY yoki DD.MM.YYYY HH:MM formatida):\n"
            "Misol: 15.04.2026 yoki 15.04.2026 18:00"
        )
        return TASK_DEADLINE

    async def assign_deadline(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task deadline input."""
        deadline_text = update.message.text.strip()
        deadline = parse_deadline(deadline_text)

        if deadline is None:
            await update.message.reply_text(
                "❌ Noto'g'ri format! Iltimos, quyidagi formatlardan foydalaning:\n"
                "• DD.MM.YYYY\n"
                "• DD.MM.YYYY HH:MM\n\n"
                "Misol: 15.04.2026 yoki 15.04.2026 18:00"
            )
            return TASK_DEADLINE

        context.user_data["assign_deadline"] = deadline
        chat_id = context.user_data["assign_chat_id"]

        # Get group members from Telegram API
        try:
            # Fetch administrators and members with roles
            members = await self.group_service.get_group_members(chat_id)

            # Build inline keyboard with group members
            keyboard = []
            for member in members:
                user_id = member.get("user_id")
                name = member.get("display_name", "Noma'lum")
                keyboard.append([InlineKeyboardButton(name, callback_data=f"assignee_{user_id}")])

            if not keyboard:
                await update.message.reply_text(
                    "❌ Guruhda a'zolar topilmadi. Iltimos, /rollar buyrug'i bilan rollarni tekshiring."
                )
                return ConversationHandler.END

            reply_markup = InlineKeyboardMarkup(keyboard)
            await update.message.reply_text(
                "✅ Muddat qabul qilindi.\n\n"
                "Kimga vazifa topshirasiz?",
                reply_markup=reply_markup
            )
            return TASK_ASSIGNEE

        except Exception as e:
            logger.error(f"Error fetching group members: {e}")
            await update.message.reply_text(
                f"❌ A'zolarni olishda xatolik yuz berdi: {e}"
            )
            return ConversationHandler.END

    async def assign_assignee(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle assignee selection."""
        query = update.callback_query
        await query.answer()

        callback_data = query.data
        if not callback_data.startswith("assignee_"):
            await query.edit_message_text("❌ Noto'g'ri tanlov.")
            return ConversationHandler.END

        assignee_id = int(callback_data.replace("assignee_", ""))
        context.user_data["assign_assignee_id"] = assignee_id

        chat_id = context.user_data["assign_chat_id"]

        # Get group members for reviewer selection
        try:
            members = await self.group_service.get_group_members(chat_id)
            user_id = context.user_data["assign_user_id"]

            # Build keyboard with "Men" (Me) option pre-selected as default
            keyboard = []
            # Add "Men" option first
            keyboard.append([InlineKeyboardButton("👤 Men", callback_data=f"reviewer_{user_id}")])
            keyboard.append([InlineKeyboardButton("---", callback_data="separator")])

            for member in members:
                member_id = member.get("user_id")
                name = member.get("display_name", "Noma'lum")
                keyboard.append([InlineKeyboardButton(name, callback_data=f"reviewer_{member_id}")])

            reply_markup = InlineKeyboardMarkup(keyboard)
            await query.edit_message_text(
                "✅ Ijrochi tanlandi.\n\n"
                "Kim tekshiradi?",
                reply_markup=reply_markup
            )
            return TASK_REVIEWER

        except Exception as e:
            logger.error(f"Error fetching group members: {e}")
            await query.edit_message_text(f"❌ Xatolik: {e}")
            return ConversationHandler.END

    async def assign_reviewer(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle reviewer selection."""
        query = update.callback_query
        await query.answer()

        callback_data = query.data
        if callback_data == "separator":
            return TASK_REVIEWER

        if not callback_data.startswith("reviewer_"):
            await query.edit_message_text("❌ Noto'g'ri tanlov.")
            return ConversationHandler.END

        reviewer_id = int(callback_data.replace("reviewer_", ""))
        context.user_data["assign_reviewer_id"] = reviewer_id

        # Build task preview
        title = context.user_data.get("assign_title", "")
        description = context.user_data.get("assign_description", "")
        deadline = context.user_data.get("assign_deadline")
        assignee_id = context.user_data.get("assign_assignee_id")

        # Get assignee name
        assignee_user = await self.user_service.get_user(assignee_id)
        assignee_name = assignee_user.get("username") or assignee_user.get("first_name", "Noma'lum")

        # Create preview task dict
        preview_task = {
            "task_id": "PREVIEW",
            "title": title,
            "description": description,
            "deadline": deadline,
            "status": STATUS_IN_PROGRESS,
            "assigned_to": assignee_id,
            "reviewer_id": reviewer_id,
            "chat_id": context.user_data.get("assign_chat_id"),
        }

        # Build keyboard with Confirm/Cancel buttons
        keyboard = [
            [InlineKeyboardButton("✅ Tasdiqlash", callback_data="confirm_assign")],
            [InlineKeyboardButton("❌ Bekor qilish", callback_data="cancel_assign")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await query.edit_message_text(
            f"📋 *Vazifa Ko'rib Chiqish*\n\n{format_task_card(preview_task, f'@{assignee_name}')}",
            parse_mode="HTML",
            reply_markup=reply_markup
        )
        return TASK_CONFIRM

    async def assign_confirm(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task confirmation."""
        query = update.callback_query
        await query.answer()

        callback_data = query.data

        if callback_data == "cancel_assign":
            await query.edit_message_text("❌ Vazifa bekor qilindi.")
            context.user_data.clear()
            return ConversationHandler.END

        if callback_data == "confirm_assign":
            # Extract task data
            title = context.user_data.get("assign_title")
            description = context.user_data.get("assign_description")
            deadline = context.user_data.get("assign_deadline")
            assignee_id = context.user_data.get("assign_assignee_id")
            reviewer_id = context.user_data.get("assign_reviewer_id")
            assigned_by = context.user_data.get("assign_user_id")
            chat_id = context.user_data.get("assign_chat_id")

            # Create task
            task_id = await self.task_service.create_task(
                title=title,
                description=description,
                deadline=deadline,
                assigned_to=assignee_id,
                assigned_by=assigned_by,
                reviewer_id=reviewer_id,
                chat_id=chat_id
            )

            # Get task details
            task = await self.task_service.get_task(task_id)
            assignee_user = await self.user_service.get_user(assignee_id)
            assignee_name = assignee_user.get("username") or assignee_user.get("first_name", "Noma'lum")

            # Build keyboard for assignee
            keyboard = [
                [InlineKeyboardButton("✅ Bajarildi", callback_data=f"task_done_{task_id}")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            # Send confirmation in group
            await query.edit_message_text(
                f"✅ Vazifa muvaffaqiyatli yaratildi!\n\n"
                f"Vazifa ID: {task_id[:8]}\n"
                f"Ijrochi: @{assignee_name}\n"
                f"Holat: Jarayonda",
                parse_mode="HTML"
            )

            # Notify assignee via private message
            try:
                await context.bot.send_message(
                    chat_id=assignee_id,
                    text=format_task_card(task, f"@{assignee_name}"),
                    parse_mode="HTML",
                    reply_markup=reply_markup
                )
                logger.info(f"Task notification sent to assignee {assignee_id}")
            except Forbidden:
                logger.warning(f"Cannot send DM to assignee {assignee_id} (bot not started)")
            except Exception as e:
                logger.error(f"Error sending DM to assignee: {e}")

            # Clear context
            context.user_data.clear()
            return ConversationHandler.END

        return ConversationHandler.END

    async def cancel_assign(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Cancel the task assignment conversation."""
        await update.message.reply_text("❌ Vazifa bekor qilindi.")
        context.user_data.clear()
        return ConversationHandler.END

    async def reject_reason_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle rejection reason input."""
        reason = update.message.text.strip()
        if not reason:
            await update.message.reply_text("❌ Sabab bo'sh bo'lmasligi kerak. Qayta kiriting:")
            return REJECT_REASON

        task_id = context.user_data.get("pending_rejection")
        if not task_id:
            await update.message.reply_text("❌ Vazifa topilmadi.")
            return ConversationHandler.END

        try:
            # Transition task to REVISION status with reason
            task = await self.task_service.transition_status(
                task_id,
                STATUS_REVISION,
                extra={"revision_note": reason}
            )

            # Get assignee
            assignee_id = task.get("assigned_to")
            assignee_user = await self.user_service.get_user(assignee_id)
            assignee_name = assignee_user.get("username") or assignee_user.get("first_name", "Noma'lum")

            # Build keyboard for resubmit
            keyboard = [
                [InlineKeyboardButton("🔄 Qayta yuborish", callback_data=f"task_resubmit_{task_id}")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            # Notify assignee
            try:
                await context.bot.send_message(
                    chat_id=assignee_id,
                    text=(
                        f"❌ *Vazifa qayta ishlashga qaytarildi*\n\n"
                        f"Sabab: {reason}\n\n"
                        f"{format_task_card(task, f'@{assignee_name}')}"
                    ),
                    parse_mode="HTML",
                    reply_markup=reply_markup
                )
            except Forbidden:
                logger.warning(f"Cannot send DM to assignee {assignee_id}")

            await update.message.reply_text("✅ Vazifa qayta ishlashga qaytarildi.")

        except ValueError as e:
            await update.message.reply_text(f"❌ Xatolik: {e}")
        except Exception as e:
            logger.error(f"Error in reject_reason_handler: {e}")
            await update.message.reply_text("❌ Xatolik yuz berdi.")

        # Clear context
        context.user_data.pop("pending_rejection", None)
        return ConversationHandler.END

    # ========================================================================
    # NEW CALLBACK HANDLERS
    # ========================================================================

    async def cb_task_done(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task done callback."""
        query = update.callback_query
        await query.answer("✅ Topshirildi!", show_alert=False)

        user_id = query.from_user.id
        task_id = query.data.replace("task_done_", "")

        # Get task
        task = await self.task_service.get_task(task_id)
        if not task:
            await query.edit_message_text("❌ Vazifa topilmadi.")
            return

        # Verify user is the assignee
        if task.get("assigned_to") != user_id:
            await query.edit_message_text("❌ Siz bu vazifani bajarish uchun ruxsatga ega emassiz.")
            return

        try:
            # Transition to UNDER_REVIEW
            updated_task = await self.task_service.transition_status(task_id, STATUS_UNDER_REVIEW)

            # Get reviewer info
            reviewer_id = task.get("reviewer_id")
            reviewer_user = await self.user_service.get_user(reviewer_id)
            reviewer_name = reviewer_user.get("username") or reviewer_user.get("first_name", "Noma'lum")

            # Update the assignee's message
            await query.edit_message_text(
                "✅ Vazifa tekshiruvga yuborildi!\n\n"
                f"Tekshiruvchi: @{reviewer_name}"
            )

            # Notify reviewer
            keyboard = [
                [InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"task_approve_{task_id}")],
                [InlineKeyboardButton("❌ Rad etish", callback_data=f"task_reject_{task_id}")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            try:
                await context.bot.send_message(
                    chat_id=reviewer_id,
                    text=f"🔍 *Yangi vazifa tekshiruvda*\n\n{format_task_card(updated_task)}",
                    parse_mode="HTML",
                    reply_markup=reply_markup
                )
            except Forbidden:
                logger.warning(f"Cannot send DM to reviewer {reviewer_id}")

            logger.info(f"Task {task_id} submitted for review by {user_id}")

        except ValueError as e:
            await query.edit_message_text(f"❌ Xatolik: {e}")
        except Exception as e:
            logger.error(f"Error in cb_task_done: {e}")
            await query.edit_message_text("❌ Xatolik yuz berdi.")

    async def cb_task_approve(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task approve callback."""
        query = update.callback_query
        await query.answer("✅ Tasdiqlandi!", show_alert=False)

        user_id = query.from_user.id
        task_id = query.data.replace("task_approve_", "")

        # Get task
        task = await self.task_service.get_task(task_id)
        if not task:
            await query.edit_message_text("❌ Vazifa topilmadi.")
            return

        # Verify user is the reviewer
        if task.get("reviewer_id") != user_id:
            await query.edit_message_text("❌ Siz bu vazifani tasdiqlash uchun ruxsatga ega emassiz.")
            return

        try:
            # Transition to APPROVED
            await self.task_service.transition_status(task_id, STATUS_APPROVED)

            # Get assignee
            assignee_id = task.get("assigned_to")

            # Update reviewer's message
            await query.edit_message_text("✅ Vazifa tasdiqlandi!")

            # Notify assignee
            try:
                await context.bot.send_message(
                    chat_id=assignee_id,
                    text="✅ *Vazifangiz tasdiqlandi!*\n\n"
                         "Tabriklaymiz, vazifa muvaffaqiyatli yakunlandi! 🎉",
                    parse_mode="Markdown"
                )
            except Forbidden:
                logger.warning(f"Cannot send DM to assignee {assignee_id}")

            logger.info(f"Task {task_id} approved by reviewer {user_id}")

        except ValueError as e:
            await query.edit_message_text(f"❌ Xatolik: {e}")
        except Exception as e:
            logger.error(f"Error in cb_task_approve: {e}")
            await query.edit_message_text("❌ Xatolik yuz berdi.")

    async def cb_task_reject(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task reject callback."""
        query = update.callback_query
        await query.answer()

        user_id = query.from_user.id
        task_id = query.data.replace("task_reject_", "")

        # Get task
        task = await self.task_service.get_task(task_id)
        if not task:
            await query.edit_message_text("❌ Vazifa topilmadi.")
            return

        # Verify user is the reviewer
        if task.get("reviewer_id") != user_id:
            await query.edit_message_text("❌ Siz bu vazifani rad etish uchun ruxsatga ega emassiz.")
            return

        # Store task_id and ask for reason
        context.user_data["pending_rejection"] = task_id

        await query.edit_message_text("❌ Rad etish sababini yozing:")

        # Enter REJECT_REASON state (return special marker)
        # We'll handle this via a separate conversation handler
        return REJECT_REASON

    async def cb_task_resubmit(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle task resubmit callback."""
        query = update.callback_query
        await query.answer()

        user_id = query.from_user.id
        task_id = query.data.replace("task_resubmit_", "")

        # Get task
        task = await self.task_service.get_task(task_id)
        if not task:
            await query.edit_message_text("❌ Vazifa topilmadi.")
            return

        # Verify user is the assignee
        if task.get("assigned_to") != user_id:
            await query.edit_message_text("❌ Siz bu vazifani qayta yuborish uchun ruxsatga ega emassiz.")
            return

        try:
            # Transition to UNDER_REVIEW
            updated_task = await self.task_service.transition_status(task_id, STATUS_UNDER_REVIEW)

            # Get reviewer
            reviewer_id = task.get("reviewer_id")
            reviewer_user = await self.user_service.get_user(reviewer_id)
            reviewer_name = reviewer_user.get("username") or reviewer_user.get("first_name", "Noma'lum")

            # Update assignee's message
            await query.edit_message_text(
                "🔄 Vazifa qayta yuborildi!\n\n"
                f"Tekshiruvchi: @{reviewer_name}"
            )

            # Notify reviewer
            keyboard = [
                [InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"task_approve_{task_id}")],
                [InlineKeyboardButton("❌ Rad etish", callback_data=f"task_reject_{task_id}")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            try:
                await context.bot.send_message(
                    chat_id=reviewer_id,
                    text=f"🔄 *Vazifa qayta yuborildi*\n\n{format_task_card(updated_task)}",
                    parse_mode="HTML",
                    reply_markup=reply_markup
                )
            except Forbidden:
                logger.warning(f"Cannot send DM to reviewer {reviewer_id}")

            logger.info(f"Task {task_id} resubmitted by {user_id}")

        except ValueError as e:
            await query.edit_message_text(f"❌ Xatolik: {e}")
        except Exception as e:
            logger.error(f"Error in cb_task_resubmit: {e}")
            await query.edit_message_text("❌ Xatolik yuz berdi.")

    # ========================================================================
    # ERROR HANDLER
    # ========================================================================

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        """Handle errors from the bot."""
        logger.error(f"Exception while handling update: {context.error}")

        # Log traceback
        logger.error(format_exc())


# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

async def send_reminders(context: ContextTypes.DEFAULT_TYPE):
    """
    Send reminders for pending tasks.
    Runs on interval schedule (every 5 minutes checks for tasks needing reminders).
    Also handles overdue tasks and imminent deadline warnings.
    """
    bot = context.bot_data.get("bot_instance")
    if not bot:
        logger.warning("Bot instance not found in context")
        return

    # Check current hour in UTC
    current_hour = datetime.utcnow().hour

    # Only send during business hours (9 AM - 8 PM UTC) for regular reminders
    # But always check for overdue and due-soon tasks
    is_business_hours = REMINDER_START_HOUR <= current_hour < REMINDER_END_HOUR

    # ========================================================================
    # 1. Handle overdue tasks (always run, regardless of business hours)
    # ========================================================================
    overdue_tasks = await bot.task_service.get_overdue_tasks()

    if overdue_tasks:
        logger.info(f"Found {len(overdue_tasks)} overdue tasks")

        for task in overdue_tasks:
            task_id = task.get("task_id")
            title = task.get("title", task.get("description", "Noma'lum"))
            reviewer_id = task.get("reviewer_id")

            # Transition to OVERDUE status
            try:
                await bot.task_service.transition_status(task_id, STATUS_OVERDUE)
                logger.info(f"Task {task_id} marked as overdue")
            except ValueError as e:
                logger.error(f"Error transitioning overdue task {task_id}: {e}")
                continue

            # Notify reviewer
            if reviewer_id:
                try:
                    await context.bot.send_message(
                        chat_id=reviewer_id,
                        text=f"🚨 *Vazifa muddati o'tdi: {truncate_text(title, 100)}*",
                        parse_mode="Markdown"
                    )
                except Forbidden:
                    logger.warning(f"Cannot send DM to reviewer {reviewer_id}")

    # ========================================================================
    # 2. Handle tasks due within 24 hours (always run)
    # ========================================================================
    tasks_due_soon = await bot.task_service.get_tasks_due_soon(hours=24)

    if tasks_due_soon:
        logger.info(f"Found {len(tasks_due_soon)} tasks due within 24 hours")

        for task in tasks_due_soon:
            task_id = task.get("task_id")
            title = task.get("title", task.get("description", "Noma'lum"))
            assignee_id = task.get("assigned_to")
            deadline = task.get("deadline")

            if not assignee_id or not deadline:
                continue

            # Calculate remaining time
            remaining = deadline - datetime.now()
            hours_left = remaining.total_seconds() / 3600

            # Check if we've recently warned about this task (use last_reminder field)
            cutoff_time = datetime.now() - timedelta(hours=1)  # Warn at most once per hour
            if task.get("last_reminder") and task["last_reminder"] > cutoff_time:
                continue

            # Send warning to assignee
            try:
                await context.bot.send_message(
                    chat_id=assignee_id,
                    text=(
                        f"⚠️ *Vazifa muddati 24 soatdan kam qoldi*\n\n"
                        f"Vazifa: {truncate_text(title, 150)}\n"
                        f"Muddat: {deadline.strftime('%d.%m.%Y %H:%M')}\n"
                        f"Qolgan vaqt: {int(hours_left)} soat"
                    ),
                    parse_mode="Markdown"
                )

                # Update last_reminder to avoid spamming
                await bot.task_service.update_last_reminder(task_id)
                logger.info(f"Due-soon warning sent for task {task_id}")

            except Forbidden:
                logger.warning(f"Cannot send DM to assignee {assignee_id}")

    # ========================================================================
    # 3. Existing logic for general pending reminders (business hours only)
    # ========================================================================
    if not is_business_hours:
        logger.debug("Outside business hours, skipping general reminders")
        return

    tasks = await bot.task_service.get_tasks_due_for_reminder(
        interval_minutes=REMINDER_INTERVAL_MINUTES
    )

    if not tasks:
        logger.debug("No tasks needing general reminders")
        return

    logger.info(f"Sending general reminders for {len(tasks)} tasks")

    # Batch fetch users and groups
    assignee_ids = list(set(t["assigned_to"] for t in tasks))
    chat_ids = list(set(t["chat_id"] for t in tasks))

    users = await bot.user_service.get_users_by_ids(assignee_ids)
    groups = {}
    for chat_id in chat_ids:
        group = await bot.group_service.get_group(chat_id)
        if group:
            groups[chat_id] = group

    # Send reminders
    for task in tasks:
        assignee = users.get(task["assigned_to"])
        if not assignee:
            logger.warning(f"Assignee not found for task {task['task_id']}")
            continue

        group = groups.get(task["chat_id"])
        group_name = group.get("title", "Noma'lum Guruh") if group else "Noma'lum Guruh"

        age = datetime.utcnow() - task["created_at"]
        age_str = f"{age.days} kun, {age.seconds // 3600} soat"

        # Create keyboard (disabled if already completed)
        keyboard = [
            [InlineKeyboardButton("✅ Bajarildi", callback_data=f"complete_{task['task_id']}")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        try:
            await context.bot.send_message(
                chat_id=task["assigned_to"],
                text=(
                    f"⏰ *Vazifa Eslatmasi*\n\n"
                    f"Guruh: {group_name}\n"
                    f"Vazifa: {truncate_text(task['description'], 200)}\n"
                    f"Kutilmoqda: {age_str}\n\n"
                    f"Iltimos, bu vazifani tezroq bajaring!"
                ),
                parse_mode="Markdown",
                reply_markup=reply_markup
            )

            # Update last reminder time
            await bot.task_service.update_last_reminder(task["task_id"])
            logger.info(f"Reminder sent for task {task['task_id']}")

        except Forbidden:
            logger.warning(f"Cannot send DM to user {task['assigned_to']}")
        except Exception as e:
            logger.error(f"Error sending reminder: {e}")


def main():
    """Main entry point."""
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN not set in environment variables")
        return

    # Create bot instance
    bot = TaskBot()

    # Build application
    application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .post_init(bot.initialize)
        .build()
    )

    # Store bot instance in application for scheduler access
    application.bot_data["bot_instance"] = bot

    # Register handlers
    application.add_handler(CommandHandler("start", bot.start))
    application.add_handler(CommandHandler("boshlash", bot.start))  # Alias
    application.add_handler(CommandHandler("yordam", bot.help_command))
    application.add_handler(CommandHandler("help", bot.help_command))  # Alias
    application.add_handler(CommandHandler("rolbelgila", bot.set_role))
    application.add_handler(CommandHandler("vazifalarim", bot.my_tasks))
    application.add_handler(CommandHandler("bajarildi", bot.complete_task))
    application.add_handler(CommandHandler("vazifalar", bot.view_all_tasks))
    application.add_handler(CommandHandler("statistika", bot.stats))
    application.add_handler(CommandHandler("hisobot", bot.report))
    application.add_handler(CommandHandler("rollar", bot.list_roles))

    # Multi-step /topshirish ConversationHandler
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("topshirish", bot.assign_start)],
        states={
            TASK_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.assign_title)],
            TASK_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.assign_description)],
            TASK_DEADLINE: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.assign_deadline)],
            TASK_ASSIGNEE: [CallbackQueryHandler(bot.assign_assignee)],
            TASK_REVIEWER: [CallbackQueryHandler(bot.assign_reviewer)],
            TASK_CONFIRM: [CallbackQueryHandler(bot.assign_confirm)],
        },
        fallbacks=[CommandHandler("bekor", bot.cancel_assign)],
    )
    application.add_handler(conv_handler)

    # REJECT_REASON conversation handler (separate, for rejection flow)
    reject_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(bot.cb_task_reject, pattern=r"^task_reject_.+$")],
        states={
            REJECT_REASON: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.reject_reason_handler)],
        },
        fallbacks=[CommandHandler("bekor", bot.cancel_assign)],
    )
    application.add_handler(reject_conv_handler)

    # Callback handlers for task workflow
    application.add_handler(CallbackQueryHandler(bot.callback_handler))
    application.add_handler(CallbackQueryHandler(bot.cb_task_done, pattern=r"^task_done_.+$"))
    application.add_handler(CallbackQueryHandler(bot.cb_task_approve, pattern=r"^task_approve_.+$"))
    application.add_handler(CallbackQueryHandler(bot.cb_task_resubmit, pattern=r"^task_resubmit_.+$"))

    # Track user activity on all messages
    application.add_handler(
        MessageHandler(filters.ALL & ~filters.COMMAND, bot.track_user),
        group=-1
    )

    # Add error handler
    application.add_error_handler(bot.error_handler)

    # Schedule reminder job (interval-based instead of cron)
    application.job_queue.run_repeating(
        send_reminders,
        interval=timedelta(seconds=REMINDER_CHECK_INTERVAL_SECONDS),
        first=10  # Start 10 seconds after bot starts
    )

    # Start bot
    logger.info("Bot ishga tushdi...")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        asyncio.run(bot.shutdown())


if __name__ == "__main__":
    main()
