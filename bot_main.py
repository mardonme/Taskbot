"""
Telegram Task Management Bot

Workflow:
  Admin assigns task → Employee works → Employee submits → Reviewer approves/rejects
  Status flow: jarayonda → tekshiruvda → tasdiqlandi | qayta_ishlash → tekshiruvda
"""

import asyncio
import logging
from datetime import datetime, timedelta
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

from config import (
    BOT_TOKEN,
    MONGO_URI,
    DB_NAME,
    SUPER_ADMIN_ID,
    STATUS_IN_PROGRESS,
    STATUS_UNDER_REVIEW,
    STATUS_APPROVED,
    STATUS_REVISION,
    STATUS_OVERDUE,
    STATUS_CANCELLED,
    ACTIVE_STATUSES,
    ROLE_SUPER_ADMIN,
    ROLE_ADMIN,
    ROLE_MANAGER,
    ROLE_EMPLOYEE,
    ADMIN_ROLES,
    TASK_TITLE,
    TASK_DESC,
    TASK_DEADLINE,
    TASK_ASSIGNEE,
    TASK_REVIEWER,
    TASK_CONFIRM,
    REJECT_REASON,
    MAX_TASKS_PER_LIST,
    REMINDER_START_HOUR,
    REMINDER_END_HOUR,
    REMINDER_INTERVAL_MINUTES,
    REMINDER_CHECK_INTERVAL_SECONDS,
    ERROR_RATE_LIMIT,
    ERROR_PERMISSION_DENIED,
)
from services import UserService, GroupService, TaskService
from utils import (
    rate_limiter,
    validate_role,
    validate_username,
    validate_task_description,
    truncate_text,
    format_task_id,
    safe_username,
    safe_name,
)
from utils.validators import parse_deadline, format_task_card

# Logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Load environment
load_dotenv()

# Database
mongo_client = AsyncIOMotorClient(MONGO_URI)


# ============================================================================
# STATUS EMOJI MAP
# ============================================================================

STATUS_EMOJI = {
    STATUS_IN_PROGRESS: "⏳",
    STATUS_UNDER_REVIEW: "🔍",
    STATUS_APPROVED: "✅",
    STATUS_REVISION: "🔄",
    STATUS_OVERDUE: "🚨",
    STATUS_CANCELLED: "❌",
}

STATUS_LABEL = {
    STATUS_IN_PROGRESS: "Jarayonda",
    STATUS_UNDER_REVIEW: "Tekshiruvda",
    STATUS_APPROVED: "Tasdiqlandi",
    STATUS_REVISION: "Qayta ishlash",
    STATUS_OVERDUE: "Muddati o'tgan",
    STATUS_CANCELLED: "Bekor qilindi",
}


# ============================================================================
# BOT CLASS
# ============================================================================


class TaskBot:
    def __init__(self):
        self.user_service = UserService(mongo_client, DB_NAME)
        self.group_service = GroupService(mongo_client, DB_NAME)
        self.task_service = TaskService(mongo_client, DB_NAME)

    def is_super_admin(self, user_id: int) -> bool:
        return user_id == SUPER_ADMIN_ID

    async def has_admin_privileges(self, user_id: int, chat_id: int) -> bool:
        if self.is_super_admin(user_id):
            return True
        role = await self.group_service.get_user_role(user_id, chat_id)
        return role in [ROLE_ADMIN, ROLE_MANAGER]

    async def initialize(self, application):
        await self.user_service.ensure_indexes()
        await self.group_service.ensure_indexes()
        await self.task_service.ensure_indexes()
        await rate_limiter.start()
        logger.info("Bot services initialized")

    async def shutdown(self):
        await rate_limiter.stop()
        mongo_client.close()
        logger.info("Bot shutdown complete")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _get_display(self, user_id: int) -> str:
        """Get @username or first_name for display."""
        user = await self.user_service.get_user(user_id)
        if not user:
            return f"User_{user_id}"
        if user.get("username"):
            return f"@{user['username']}"
        return safe_name(user.get("first_name"), user.get("last_name"))

    def _status_text(self, status: str) -> str:
        emoji = STATUS_EMOJI.get(status, "📋")
        label = STATUS_LABEL.get(status, status)
        return f"{emoji} {label}"

    # ------------------------------------------------------------------
    # TRACKING
    # ------------------------------------------------------------------

    async def track_user(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user and not user.is_bot:
            await self.user_service.update_last_active(user.id)

    # ========================================================================
    # COMMAND HANDLERS
    # ========================================================================

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        chat = update.effective_chat

        allowed, retry_after = rate_limiter.check(user.id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        await self.user_service.register_or_update_user(
            user.id, user.username, user.first_name, user.last_name
        )

        if chat.type == "private":
            await update.message.reply_text(
                f"👋 Xush kelibsiz {user.first_name}!\n\n"
                "Bu Vazifalarni Boshqarish Boti.\n\n"
                "📋 Buyruqlar:\n"
                "/yordam - Barcha buyruqlarni ko'rsatish\n"
                "/vazifalarim - Sizning vazifalaringiz\n"
                "/statistika - Sizning statistikangiz\n\n"
                "Vazifalarni boshqarishni boshlash uchun meni guruhga qo'shing!"
            )
        else:
            await self.group_service.register_group(
                chat.id, chat.title or "Unknown", chat.type
            )
            await update.message.reply_text(
                "👋 Vazifalarni Boshqarish Boti faollashtirildi!\n\n"
                "Adminlar: /topshirish - Vazifa topshirish\n"
                "Barcha buyruqlar uchun /yordam yozing"
            )

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        role = await self.group_service.get_user_role(user_id, chat_id)

        lines = [
            "📚 <b>Buyruqlar</b>\n",
            "<b>Barcha foydalanuvchilar:</b>",
            "/start - Botni ishga tushirish",
            "/yordam - Yordam",
            "/vazifalarim - Faol vazifalaringiz",
            "/statistika - Statistika\n",
        ]

        if role in [ROLE_ADMIN, ROLE_MANAGER, ROLE_SUPER_ADMIN]:
            lines += [
                "<b>Admin/Menejer:</b>",
                "/topshirish - Vazifa topshirish",
                "/vazifalar - Guruhdagi barcha vazifalar",
                "/hisobot - Vazifalar hisoboti\n",
            ]

        if role in [ROLE_ADMIN, ROLE_SUPER_ADMIN]:
            lines += [
                "<b>Admin:</b>",
                "/rolbelgila @username rol - Rol belgilash",
                "/rollar - Barcha rollarni ko'rish",
            ]

        lines += [
            "\n<b>Vazifa jarayoni:</b>",
            "1. Admin vazifa topshiradi → ⏳ Jarayonda",
            "2. Xodim bajarib yuboradi → 🔍 Tekshiruvda",
            "3. Tekshiruvchi tasdiqlaydi → ✅ Tasdiqlandi",
            "   yoki rad etadi → 🔄 Qayta ishlash",
        ]

        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def set_role(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        if len(context.args) < 2:
            await update.message.reply_text(
                "Foydalanish: /rolbelgila @username rol\n"
                "Rollar: admin, menejer, xodim"
            )
            return

        username_input = context.args[0]
        role_input = context.args[1]

        is_valid, error = validate_username(username_input)
        if not is_valid:
            await update.message.reply_text(error)
            return

        is_valid, error = validate_role(role_input)
        if not is_valid:
            await update.message.reply_text(error)
            return

        username = username_input.lstrip("@")
        role = role_input.lower()

        is_sa = self.is_super_admin(user_id)

        if not is_sa:
            user_role = await self.group_service.get_user_role(user_id, chat.id)
            member = await context.bot.get_chat_member(chat.id, user_id)
            is_tg_admin = member.status in ["creator", "administrator"]

            if user_role != ROLE_ADMIN and not is_tg_admin:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

            if role in [ROLE_ADMIN, ROLE_SUPER_ADMIN]:
                await update.message.reply_text(
                    "⛔ Faqat Super Admin admin rolini belgilashi mumkin!"
                )
                return

        target = await self.user_service.get_user_by_username(username)
        if not target:
            await update.message.reply_text(
                f"Foydalanuvchi @{username} topilmadi!\n"
                "U botni /start bilan boshlaganiga ishonch hosil qiling."
            )
            return

        await self.group_service.set_user_role(chat.id, target["user_id"], role)
        await update.message.reply_text(
            f"✅ Rol yangilandi!\nFoydalanuvchi: @{username}\nRol: {role}"
        )

    async def my_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        tasks = await self.task_service.get_user_active_tasks(user_id)
        if not tasks:
            await update.message.reply_text("✅ Sizda faol vazifalar yo'q!")
            return

        assigners = await self.user_service.get_users_by_ids(
            list({t["assigned_by"] for t in tasks})
        )

        lines = ["📋 <b>Sizning Faol Vazifalaringiz:</b>\n"]
        for i, task in enumerate(tasks[:MAX_TASKS_PER_LIST], 1):
            assigner = assigners.get(task["assigned_by"], {})
            status = self._status_text(task["status"])
            deadline = task.get("deadline")
            deadline_str = deadline.strftime("%d.%m.%Y %H:%M") if deadline else "—"

            lines.append(
                f"{i}. <b>{truncate_text(task.get('title', task['description']), 50)}</b>\n"
                f"   Holat: {status}\n"
                f"   Muddat: {deadline_str}\n"
                f"   Topshiruvchi: {safe_username(assigner.get('username'))}\n"
                f"   ID: <code>{task['task_id'][:8]}</code>\n"
            )

        if len(tasks) > MAX_TASKS_PER_LIST:
            lines.append(f"\n... va yana {len(tasks) - MAX_TASKS_PER_LIST} ta vazifa")

        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def view_all_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        if not await self.has_admin_privileges(user_id, chat.id):
            await update.message.reply_text(ERROR_PERMISSION_DENIED)
            return

        tasks = await self.task_service.get_group_active_tasks(chat.id)
        if not tasks:
            await update.message.reply_text("✅ Bu guruhda faol vazifalar yo'q!")
            return

        assignees = await self.user_service.get_users_by_ids(
            list({t["assigned_to"] for t in tasks})
        )

        lines = [f"📋 <b>{chat.title} — Faol Vazifalar:</b>\n"]
        for i, task in enumerate(tasks[:MAX_TASKS_PER_LIST], 1):
            assignee = assignees.get(task["assigned_to"], {})
            status = self._status_text(task["status"])

            lines.append(
                f"{i}. {truncate_text(task.get('title', task['description']), 50)}\n"
                f"   Ijrochi: {safe_username(assignee.get('username'))}\n"
                f"   Holat: {status}\n"
                f"   ID: <code>{task['task_id'][:8]}</code>\n"
            )

        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        s = await self.task_service.get_user_stats(user_id)
        await update.message.reply_text(
            f"📊 <b>Sizning Statistikangiz</b>\n\n"
            f"Jami: {s['total']}\n"
            f"✅ Tasdiqlangan: {s['approved']}\n"
            f"⏳ Faol: {s['active']}\n"
            f"🚨 Muddati o'tgan: {s['overdue']}\n"
            f"❌ Bekor qilingan: {s['cancelled']}\n"
            f"📈 Bajarilish: {s['completion_rate']:.1f}%",
            parse_mode="HTML",
        )

    async def report(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        if not await self.has_admin_privileges(user_id, chat.id):
            await update.message.reply_text(ERROR_PERMISSION_DENIED)
            return

        s = await self.task_service.get_group_stats(chat.id)
        employees = await self.user_service.get_users_by_ids(
            [int(eid) for eid in s["employee_stats"].keys()]
        )

        lines = [
            f"📊 <b>{chat.title} — Hisobot</b>\n",
            f"Jami: {s['total']}",
            f"✅ Tasdiqlangan: {s['approved']}",
            f"⏳ Faol: {s['active']}",
            f"❌ Bekor qilingan: {s['cancelled']}",
            f"📈 Bajarilish: {s['completion_rate']:.1f}%\n",
            "<b>Xodimlar:</b>",
        ]

        for eid, es in s["employee_stats"].items():
            emp = employees.get(int(eid), {})
            name = safe_username(emp.get("username"))
            rate = (es["approved"] / es["total"] * 100) if es["total"] > 0 else 0
            lines.append(
                f"\n{name}:\n"
                f"  Jami: {es['total']} | ✅ {es['approved']} | ⏳ {es['active']} | 📈 {rate:.0f}%"
            )

        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def list_roles(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        user_id = update.effective_user.id

        allowed, retry_after = rate_limiter.check(user_id)
        if not allowed:
            await update.message.reply_text(f"{ERROR_RATE_LIMIT} {retry_after} soniya.")
            return

        if chat.type == "private":
            await update.message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        if not self.is_super_admin(user_id):
            role = await self.group_service.get_user_role(user_id, chat.id)
            if role != ROLE_ADMIN:
                await update.message.reply_text(ERROR_PERMISSION_DENIED)
                return

        roles = await self.group_service.get_all_roles(chat.id)
        if not roles:
            await update.message.reply_text("Bu guruhda hech kim rol belgilanmagan!")
            return

        users = await self.user_service.get_users_by_ids([int(uid) for uid in roles.keys()])
        lines = [f"👥 <b>{chat.title} — Rollar:</b>\n"]
        for uid_str, role in roles.items():
            user = users.get(int(uid_str))
            if user:
                name = safe_username(user.get("username"))
                icon = "👑 " if role == ROLE_SUPER_ADMIN else ""
                lines.append(f"{name}: <b>{icon}{role}</b>")

        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    # ========================================================================
    # MULTI-STEP TASK ASSIGNMENT  (/topshirish)
    # ========================================================================

    async def assign_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        user_id = update.effective_user.id

        if chat.type == "private":
            await update.message.reply_text("Vazifalar faqat guruhlarda topshirilishi mumkin!")
            return ConversationHandler.END

        if not await self.has_admin_privileges(user_id, chat.id):
            await update.message.reply_text(ERROR_PERMISSION_DENIED)
            return ConversationHandler.END

        context.user_data["assign_chat_id"] = chat.id
        context.user_data["assign_user_id"] = user_id

        await update.message.reply_text(
            "📋 <b>Yangi vazifa yaratish</b>\n\nVazifa sarlavhasini kiriting:",
            parse_mode="HTML",
        )
        return TASK_TITLE

    async def assign_title(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        title = update.message.text.strip()
        if not title:
            await update.message.reply_text("❌ Sarlavha bo'sh bo'lmasligi kerak. Qayta kiriting:")
            return TASK_TITLE

        context.user_data["assign_title"] = title
        await update.message.reply_text("✅ Sarlavha qabul qilindi.\n\nVazifa tavsifini kiriting:")
        return TASK_DESC

    async def assign_description(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        desc = update.message.text.strip()
        if not desc:
            await update.message.reply_text("❌ Tavsif bo'sh bo'lmasligi kerak. Qayta kiriting:")
            return TASK_DESC

        is_valid, error = validate_task_description(desc)
        if not is_valid:
            await update.message.reply_text(f"❌ {error}")
            return TASK_DESC

        context.user_data["assign_description"] = desc
        await update.message.reply_text(
            "✅ Tavsif qabul qilindi.\n\n"
            "Muddatni kiriting (DD.MM.YYYY yoki DD.MM.YYYY HH:MM):\n"
            "Misol: 15.04.2026 yoki 15.04.2026 18:00"
        )
        return TASK_DEADLINE

    async def assign_deadline(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        deadline = parse_deadline(update.message.text.strip())
        if deadline is None:
            await update.message.reply_text(
                "❌ Noto'g'ri format!\n"
                "DD.MM.YYYY yoki DD.MM.YYYY HH:MM formatida kiriting.\n"
                "Misol: 15.04.2026 yoki 15.04.2026 18:00"
            )
            return TASK_DEADLINE

        if deadline < datetime.now():
            await update.message.reply_text("❌ Muddat o'tmishda bo'lishi mumkin emas! Qayta kiriting:")
            return TASK_DEADLINE

        context.user_data["assign_deadline"] = deadline
        chat_id = context.user_data["assign_chat_id"]

        members = await self.group_service.get_group_members(chat_id)
        if not members:
            await update.message.reply_text(
                "❌ Guruhda a'zolar topilmadi. Avval /rolbelgila bilan rol belgilang."
            )
            return ConversationHandler.END

        keyboard = [
            [InlineKeyboardButton(m["display_name"], callback_data=f"assignee_{m['user_id']}")]
            for m in members
        ]
        await update.message.reply_text(
            "✅ Muddat qabul qilindi.\n\nKimga vazifa topshirasiz?",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return TASK_ASSIGNEE

    async def assign_assignee(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()

        if not query.data.startswith("assignee_"):
            await query.edit_message_text("❌ Noto'g'ri tanlov.")
            return ConversationHandler.END

        assignee_id = int(query.data.replace("assignee_", ""))
        context.user_data["assign_assignee_id"] = assignee_id
        chat_id = context.user_data["assign_chat_id"]
        assigner_id = context.user_data["assign_user_id"]

        members = await self.group_service.get_group_members(chat_id)

        keyboard = [
            [InlineKeyboardButton("👤 Men (o'zim)", callback_data=f"reviewer_{assigner_id}")]
        ]
        for m in members:
            if m["user_id"] != assigner_id:
                keyboard.append(
                    [InlineKeyboardButton(m["display_name"], callback_data=f"reviewer_{m['user_id']}")]
                )

        await query.edit_message_text(
            "✅ Ijrochi tanlandi.\n\nKim tekshiradi?",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return TASK_REVIEWER

    async def assign_reviewer(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()

        if not query.data.startswith("reviewer_"):
            return TASK_REVIEWER

        reviewer_id = int(query.data.replace("reviewer_", ""))
        context.user_data["assign_reviewer_id"] = reviewer_id

        # Build preview
        title = context.user_data["assign_title"]
        desc = context.user_data["assign_description"]
        deadline = context.user_data["assign_deadline"]
        assignee_id = context.user_data["assign_assignee_id"]

        assignee_name = await self._get_display(assignee_id)
        reviewer_name = await self._get_display(reviewer_id)

        preview = (
            f"📋 <b>Vazifa — Tasdiqlash</b>\n\n"
            f"<b>Sarlavha:</b> {title}\n"
            f"<b>Tavsif:</b> {truncate_text(desc, 200)}\n"
            f"<b>Muddat:</b> {deadline.strftime('%d.%m.%Y %H:%M')}\n"
            f"<b>Ijrochi:</b> {assignee_name}\n"
            f"<b>Tekshiruvchi:</b> {reviewer_name}"
        )

        keyboard = [
            [InlineKeyboardButton("✅ Tasdiqlash", callback_data="confirm_assign")],
            [InlineKeyboardButton("❌ Bekor qilish", callback_data="cancel_assign")],
        ]
        await query.edit_message_text(preview, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(keyboard))
        return TASK_CONFIRM

    async def assign_confirm(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()

        if query.data == "cancel_assign":
            await query.edit_message_text("❌ Vazifa bekor qilindi.")
            context.user_data.clear()
            return ConversationHandler.END

        if query.data != "confirm_assign":
            return ConversationHandler.END

        # Create task
        d = context.user_data
        task_id = await self.task_service.create_task(
            title=d["assign_title"],
            description=d["assign_description"],
            deadline=d["assign_deadline"],
            assigned_to=d["assign_assignee_id"],
            assigned_by=d["assign_user_id"],
            reviewer_id=d["assign_reviewer_id"],
            chat_id=d["assign_chat_id"],
        )

        task = await self.task_service.get_task(task_id)
        assignee_name = await self._get_display(d["assign_assignee_id"])

        # Confirm in group
        await query.edit_message_text(
            f"✅ <b>Vazifa yaratildi!</b>\n\n"
            f"<b>Sarlavha:</b> {d['assign_title']}\n"
            f"<b>Ijrochi:</b> {assignee_name}\n"
            f"<b>Muddat:</b> {d['assign_deadline'].strftime('%d.%m.%Y %H:%M')}\n"
            f"<b>Holat:</b> ⏳ Jarayonda\n"
            f"<b>ID:</b> <code>{task_id[:8]}</code>",
            parse_mode="HTML",
        )

        # Notify assignee via DM
        keyboard = [
            [InlineKeyboardButton("✅ Bajarildi — yuborish", callback_data=f"task_done_{task_id}")]
        ]
        try:
            await context.bot.send_message(
                chat_id=d["assign_assignee_id"],
                text=format_task_card(task, assignee_name),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Forbidden:
            logger.warning(f"Cannot DM assignee {d['assign_assignee_id']}")
        except Exception as e:
            logger.error(f"Error sending DM: {e}")

        context.user_data.clear()
        return ConversationHandler.END

    async def cancel_assign(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text("❌ Vazifa bekor qilindi.")
        context.user_data.clear()
        return ConversationHandler.END

    # ========================================================================
    # TASK WORKFLOW CALLBACKS
    # ========================================================================

    async def cb_task_done(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Employee submits task for review: jarayonda → tekshiruvda"""
        query = update.callback_query
        user_id = query.from_user.id
        task_id = query.data.replace("task_done_", "")

        task = await self.task_service.get_task(task_id)
        if not task:
            await query.answer("Vazifa topilmadi.", show_alert=True)
            return

        if task["assigned_to"] != user_id:
            await query.answer("Bu sizning vazifangiz emas!", show_alert=True)
            return

        if task["status"] not in (STATUS_IN_PROGRESS, STATUS_REVISION, STATUS_OVERDUE):
            await query.answer(
                f"Vazifa hozirda '{STATUS_LABEL.get(task['status'], task['status'])}' holatida. "
                "Faqat jarayondagi vazifani yuborish mumkin.",
                show_alert=True,
            )
            return

        try:
            # If overdue or revision, it's still allowed → tekshiruvda
            updated = await self.task_service.transition_status(task_id, STATUS_UNDER_REVIEW)
        except ValueError as e:
            await query.answer(str(e), show_alert=True)
            return

        reviewer_name = await self._get_display(task["reviewer_id"])

        await query.answer("✅ Tekshiruvga yuborildi!")
        await query.edit_message_text(
            f"✅ Vazifa tekshiruvga yuborildi!\n\nTekshiruvchi: {reviewer_name}"
        )

        # Notify reviewer with approve/reject buttons
        keyboard = [
            [InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"task_approve_{task_id}")],
            [InlineKeyboardButton("❌ Rad etish", callback_data=f"task_reject_{task_id}")],
        ]

        assignee_name = await self._get_display(user_id)
        try:
            await context.bot.send_message(
                chat_id=task["reviewer_id"],
                text=(
                    f"🔍 <b>Vazifa tekshiruvga keldi</b>\n\n"
                    f"{format_task_card(updated, assignee_name)}"
                ),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Forbidden:
            logger.warning(f"Cannot DM reviewer {task['reviewer_id']}")

    async def cb_task_approve(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Reviewer approves: tekshiruvda → tasdiqlandi"""
        query = update.callback_query
        user_id = query.from_user.id
        task_id = query.data.replace("task_approve_", "")

        task = await self.task_service.get_task(task_id)
        if not task:
            await query.answer("Vazifa topilmadi.", show_alert=True)
            return

        if task["reviewer_id"] != user_id:
            await query.answer("Siz bu vazifaning tekshiruvchisi emassiz!", show_alert=True)
            return

        if task["status"] != STATUS_UNDER_REVIEW:
            await query.answer("Bu vazifa hozirda tekshiruvda emas.", show_alert=True)
            return

        try:
            await self.task_service.transition_status(task_id, STATUS_APPROVED)
        except ValueError as e:
            await query.answer(str(e), show_alert=True)
            return

        await query.answer("✅ Tasdiqlandi!")
        await query.edit_message_text(
            f"✅ <b>Vazifa tasdiqlandi!</b>\n\n"
            f"<b>Sarlavha:</b> {task.get('title', '—')}\n"
            f"<b>Holat:</b> ✅ Tasdiqlandi",
            parse_mode="HTML",
        )

        # Notify assignee
        try:
            await context.bot.send_message(
                chat_id=task["assigned_to"],
                text=(
                    f"✅ <b>Vazifangiz tasdiqlandi!</b>\n\n"
                    f"<b>Sarlavha:</b> {task.get('title', '—')}\n\n"
                    "Tabriklaymiz! 🎉"
                ),
                parse_mode="HTML",
            )
        except Forbidden:
            pass

        # Notify group
        try:
            assignee_name = await self._get_display(task["assigned_to"])
            await context.bot.send_message(
                chat_id=task["chat_id"],
                text=(
                    f"✅ <b>Vazifa tasdiqlandi!</b>\n\n"
                    f"<b>Sarlavha:</b> {task.get('title', '—')}\n"
                    f"<b>Ijrochi:</b> {assignee_name}"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass

    async def cb_task_reject(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Reviewer rejects — ask for reason, then transition tekshiruvda → qayta_ishlash"""
        query = update.callback_query
        user_id = query.from_user.id
        task_id = query.data.replace("task_reject_", "")

        task = await self.task_service.get_task(task_id)
        if not task:
            await query.answer("Vazifa topilmadi.", show_alert=True)
            return

        if task["reviewer_id"] != user_id:
            await query.answer("Siz bu vazifaning tekshiruvchisi emassiz!", show_alert=True)
            return

        if task["status"] != STATUS_UNDER_REVIEW:
            await query.answer("Bu vazifa hozirda tekshiruvda emas.", show_alert=True)
            return

        context.user_data["pending_rejection"] = task_id
        await query.answer()
        await query.edit_message_text(
            f"❌ <b>Rad etish</b>\n\n"
            f"<b>Vazifa:</b> {task.get('title', '—')}\n\n"
            "Rad etish sababini yozing:",
            parse_mode="HTML",
        )
        return REJECT_REASON

    async def reject_reason_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Process rejection reason text."""
        reason = update.message.text.strip()
        if not reason:
            await update.message.reply_text("❌ Sabab bo'sh bo'lmasligi kerak. Qayta kiriting:")
            return REJECT_REASON

        task_id = context.user_data.get("pending_rejection")
        if not task_id:
            await update.message.reply_text("❌ Vazifa topilmadi.")
            return ConversationHandler.END

        try:
            task = await self.task_service.transition_status(
                task_id, STATUS_REVISION, extra={"revision_note": reason}
            )
        except ValueError as e:
            await update.message.reply_text(f"❌ Xatolik: {e}")
            context.user_data.pop("pending_rejection", None)
            return ConversationHandler.END

        assignee_name = await self._get_display(task["assigned_to"])
        await update.message.reply_text(
            f"🔄 Vazifa qayta ishlashga qaytarildi.\nIjrochi: {assignee_name}"
        )

        # Notify assignee with resubmit button
        keyboard = [
            [InlineKeyboardButton("✅ Qayta yuborish", callback_data=f"task_resubmit_{task_id}")]
        ]
        try:
            await context.bot.send_message(
                chat_id=task["assigned_to"],
                text=(
                    f"🔄 <b>Vazifa qayta ishlashga qaytarildi</b>\n\n"
                    f"<b>Sarlavha:</b> {task.get('title', '—')}\n"
                    f"<b>Sabab:</b> {reason}\n\n"
                    "Tuzatib, qayta yuboring."
                ),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Forbidden:
            logger.warning(f"Cannot DM assignee {task['assigned_to']}")

        context.user_data.pop("pending_rejection", None)
        return ConversationHandler.END

    async def cb_task_resubmit(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Employee resubmits after revision: qayta_ishlash → tekshiruvda"""
        query = update.callback_query
        user_id = query.from_user.id
        task_id = query.data.replace("task_resubmit_", "")

        task = await self.task_service.get_task(task_id)
        if not task:
            await query.answer("Vazifa topilmadi.", show_alert=True)
            return

        if task["assigned_to"] != user_id:
            await query.answer("Bu sizning vazifangiz emas!", show_alert=True)
            return

        if task["status"] != STATUS_REVISION:
            await query.answer("Bu vazifa qayta ishlash holatida emas.", show_alert=True)
            return

        try:
            updated = await self.task_service.transition_status(task_id, STATUS_UNDER_REVIEW)
        except ValueError as e:
            await query.answer(str(e), show_alert=True)
            return

        reviewer_name = await self._get_display(task["reviewer_id"])
        await query.answer("✅ Qayta yuborildi!")
        await query.edit_message_text(
            f"🔄 Vazifa qayta yuborildi!\nTekshiruvchi: {reviewer_name}"
        )

        # Notify reviewer
        keyboard = [
            [InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"task_approve_{task_id}")],
            [InlineKeyboardButton("❌ Rad etish", callback_data=f"task_reject_{task_id}")],
        ]
        assignee_name = await self._get_display(user_id)
        try:
            await context.bot.send_message(
                chat_id=task["reviewer_id"],
                text=(
                    f"🔄 <b>Vazifa qayta yuborildi</b>\n\n"
                    f"{format_task_card(updated, assignee_name)}"
                ),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Forbidden:
            logger.warning(f"Cannot DM reviewer {task['reviewer_id']}")

    # ========================================================================
    # ERROR HANDLER
    # ========================================================================

    async def error_handler(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        logger.error(f"Exception while handling update: {context.error}")
        logger.error(format_exc())


# ============================================================================
# REMINDERS
# ============================================================================


async def send_reminders(context: ContextTypes.DEFAULT_TYPE):
    bot = context.bot_data.get("bot_instance")
    if not bot:
        return

    current_hour = datetime.utcnow().hour
    is_business_hours = REMINDER_START_HOUR <= current_hour < REMINDER_END_HOUR

    # 1. Mark overdue tasks (always run)
    overdue_tasks = await bot.task_service.get_overdue_tasks()
    for task in overdue_tasks:
        task_id = task["task_id"]
        try:
            await bot.task_service.transition_status(task_id, STATUS_OVERDUE)
        except ValueError:
            continue

        # Warn assignee
        title = task.get("title", task.get("description", "—"))
        try:
            keyboard = [
                [InlineKeyboardButton("✅ Bajarildi — yuborish", callback_data=f"task_done_{task_id}")]
            ]
            await context.bot.send_message(
                chat_id=task["assigned_to"],
                text=f"🚨 <b>Vazifa muddati o'tdi!</b>\n\n<b>Sarlavha:</b> {truncate_text(title, 100)}\n\nIltimos, tezroq bajaring!",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Forbidden:
            pass

        # Warn reviewer
        if task.get("reviewer_id"):
            try:
                await context.bot.send_message(
                    chat_id=task["reviewer_id"],
                    text=f"🚨 <b>Vazifa muddati o'tdi</b>\n\n<b>Sarlavha:</b> {truncate_text(title, 100)}",
                    parse_mode="HTML",
                )
            except Forbidden:
                pass

    # 2. Warn about tasks due within 24 hours (always run)
    due_soon = await bot.task_service.get_tasks_due_soon(hours=24)
    for task in due_soon:
        deadline = task.get("deadline")
        if not deadline:
            continue

        cutoff = datetime.utcnow() - timedelta(hours=1)
        if task.get("last_reminder") and task["last_reminder"] > cutoff:
            continue

        hours_left = (deadline - datetime.utcnow()).total_seconds() / 3600
        title = task.get("title", task.get("description", "—"))
        try:
            await context.bot.send_message(
                chat_id=task["assigned_to"],
                text=(
                    f"⚠️ <b>Muddat yaqinlashmoqda!</b>\n\n"
                    f"<b>Vazifa:</b> {truncate_text(title, 150)}\n"
                    f"<b>Muddat:</b> {deadline.strftime('%d.%m.%Y %H:%M')}\n"
                    f"<b>Qoldi:</b> {int(hours_left)} soat"
                ),
                parse_mode="HTML",
            )
            await bot.task_service.update_last_reminder(task["task_id"])
        except Forbidden:
            pass

    # 3. General reminders (business hours only)
    if not is_business_hours:
        return

    tasks = await bot.task_service.get_tasks_due_for_reminder(
        interval_minutes=REMINDER_INTERVAL_MINUTES
    )
    if not tasks:
        return

    for task in tasks:
        title = task.get("title", task.get("description", "—"))
        keyboard = [
            [InlineKeyboardButton("✅ Bajarildi — yuborish", callback_data=f"task_done_{task['task_id']}")]
        ]
        try:
            await context.bot.send_message(
                chat_id=task["assigned_to"],
                text=(
                    f"⏰ <b>Vazifa eslatmasi</b>\n\n"
                    f"<b>Vazifa:</b> {truncate_text(title, 200)}\n\n"
                    "Iltimos, tezroq bajaring!"
                ),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
            await bot.task_service.update_last_reminder(task["task_id"])
        except Forbidden:
            pass
        except Exception as e:
            logger.error(f"Reminder error: {e}")


# ============================================================================
# MAIN
# ============================================================================


def main():
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN not set!")
        return

    bot = TaskBot()

    application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .post_init(bot.initialize)
        .build()
    )

    application.bot_data["bot_instance"] = bot

    # --- Conversation handlers (must be registered FIRST) ---

    # Multi-step task assignment
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("topshirish", bot.assign_start)],
        states={
            TASK_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.assign_title)],
            TASK_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.assign_description)],
            TASK_DEADLINE: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.assign_deadline)],
            TASK_ASSIGNEE: [CallbackQueryHandler(bot.assign_assignee, pattern=r"^assignee_")],
            TASK_REVIEWER: [CallbackQueryHandler(bot.assign_reviewer, pattern=r"^reviewer_")],
            TASK_CONFIRM: [CallbackQueryHandler(bot.assign_confirm, pattern=r"^(confirm|cancel)_assign$")],
        },
        fallbacks=[CommandHandler("bekor", bot.cancel_assign)],
    )
    application.add_handler(conv_handler)

    # Rejection reason flow
    reject_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(bot.cb_task_reject, pattern=r"^task_reject_")],
        states={
            REJECT_REASON: [MessageHandler(filters.TEXT & ~filters.COMMAND, bot.reject_reason_handler)],
        },
        fallbacks=[CommandHandler("bekor", bot.cancel_assign)],
    )
    application.add_handler(reject_conv)

    # --- Simple command handlers ---
    application.add_handler(CommandHandler("start", bot.start))
    application.add_handler(CommandHandler("boshlash", bot.start))
    application.add_handler(CommandHandler("yordam", bot.help_command))
    application.add_handler(CommandHandler("help", bot.help_command))
    application.add_handler(CommandHandler("rolbelgila", bot.set_role))
    application.add_handler(CommandHandler("vazifalarim", bot.my_tasks))
    application.add_handler(CommandHandler("vazifalar", bot.view_all_tasks))
    application.add_handler(CommandHandler("statistika", bot.stats))
    application.add_handler(CommandHandler("hisobot", bot.report))
    application.add_handler(CommandHandler("rollar", bot.list_roles))

    # --- Callback handlers (pattern-specific, no catch-all) ---
    application.add_handler(CallbackQueryHandler(bot.cb_task_done, pattern=r"^task_done_"))
    application.add_handler(CallbackQueryHandler(bot.cb_task_approve, pattern=r"^task_approve_"))
    application.add_handler(CallbackQueryHandler(bot.cb_task_resubmit, pattern=r"^task_resubmit_"))

    # --- Track user activity ---
    application.add_handler(
        MessageHandler(filters.ALL & ~filters.COMMAND, bot.track_user),
        group=-1,
    )

    application.add_error_handler(bot.error_handler)

    # --- Reminders ---
    application.job_queue.run_repeating(
        send_reminders,
        interval=timedelta(seconds=REMINDER_CHECK_INTERVAL_SECONDS),
        first=10,
    )

    logger.info("Bot ishga tushdi...")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        asyncio.run(bot.shutdown())


if __name__ == "__main__":
    main()
