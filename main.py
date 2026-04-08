
import os
import asyncio
from datetime import datetime, timedelta
from typing import Optional
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters
)
from motor.motor_asyncio import AsyncIOMotorClient
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

# .env faylni yuklash
load_dotenv()

# MongoDB sozlamalari
MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "task_bot"
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Ma'lumotlar bazasi mijozi
mongo_client = AsyncIOMotorClient(MONGO_URI)
db = mongo_client[DB_NAME]

# To'plamlar
users_col = db.users
tasks_col = db.tasks
groups_col = db.groups

# Rollar
ROLE_ADMIN = "admin"
ROLE_MANAGER = "menejer"
ROLE_EMPLOYEE = "xodim"


class TaskBot:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()

    async def register_user(self, user_id: int, username: str, first_name: str, last_name: str = None):
        """Foydalanuvchini ma'lumotlar bazasiga ro'yxatdan o'tkazish"""
        await users_col.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "user_id": user_id,
                    "username": username,
                    "first_name": first_name,
                    "last_name": last_name,
                    "last_active": datetime.now()
                }
            },
            upsert=True
        )

    async def track_user(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Har qanday xabar yoki interaksiya uchun foydalanuvchini kuzatib borish"""
        user = update.effective_user
        if user and not user.is_bot:
            await self.register_user(user.id, user.username, user.first_name, user.last_name)

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Botni boshlash /start buyrug'i"""
        user = update.effective_user
        chat = update.effective_chat
        message = update.effective_message

        # Foydalanuvchini ro'yxatdan o'tkazish
        await self.register_user(user.id, user.username, user.first_name, user.last_name)
        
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
            
            # Guruhni ro'yxatdan o'tkazish
            await groups_col.update_one(
                {"chat_id": chat.id},
                {
                    "$set": {
                        "chat_id": chat.id,
                        "title": chat.title,
                        "type": chat.type,
                        "added_at": datetime.now()
                    }
                },
                upsert=True
            )
        
        await message.reply_text(welcome_msg)
    
    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Yordam xabari"""
        user_id = update.effective_user.id
        chat_id = update.effective_chat.id
        message = update.effective_message
        
        # Foydalanuvchi rolini tekshirish
        user_role = await self.get_user_role(user_id, chat_id)
        
        help_text = "📚 <b>Vazifalarni Boshqarish Boti Buyruqlari</b>\n\n"

        help_text += "<b>Barcha foydalanuvchilar:</b>\n"
        help_text += "/start - Botni ishga tushirish\n"
        help_text += "/yordam - Ushbu yordamni ko'rsatish\n"
        help_text += "/vazifalarim - Sizning vazifalaringizni ko'rish\n"
        help_text += "/bajarildi - Vazifani bajarilgan deb belgilash\n"
        help_text += "/statistika - Sizning statistikangiz\n\n"
        
        if user_role in [ROLE_ADMIN, ROLE_MANAGER]:
            help_text += "<b>Admin/Menejer:</b>\n"
            help_text += "/topshirish - Vazifa topshirish\n"
            help_text += "/vazifalar - Barcha vazifalarni ko'rish\n"
            help_text += "/hisobot - Vazifalar hisoboti\n\n"
        
        if user_role == ROLE_ADMIN:
            help_text += "<b>Faqat Admin:</b>\n"
            help_text += "/rolbelgila - Foydalanuvchi rolini belgilash\n"
            help_text += "/rollar - Barcha rollarni ko'rish\n"
            help_text += "/sozlamalar - Bot sozlamalari\n"
        
        await message.reply_text(help_text, parse_mode="HTML")
    
    async def get_user_role(self, user_id: int, chat_id: int) -> str:
        """Foydalanuvchi rolini olish"""
        group = await groups_col.find_one({"chat_id": chat_id})
        
        if not group:
            return ROLE_EMPLOYEE
        
        roles = group.get("roles", {})
        return roles.get(str(user_id), ROLE_EMPLOYEE)
    
    async def set_role(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Foydalanuvchi rolini belgilash (Faqat Admin)"""
        chat = update.effective_chat
        user_id = update.effective_user.id
        message = update.effective_message

        if chat.type == "private":
            await message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return
        
        # Foydalanuvchi admin ekanligini tekshirish
        user_role = await self.get_user_role(user_id, chat.id)
        
        # Telegram admin maqomini ham tekshirish
        member = await context.bot.get_chat_member(chat.id, user_id)
        is_tg_admin = member.status in ["creator", "administrator"]
        
        if user_role != ROLE_ADMIN and not is_tg_admin:
            await message.reply_text("⛔ Faqat adminlar rollarni belgilashi mumkin!")
            return
        
        # Foydalanish: /rolbelgila @username rol
        if len(context.args) < 2:
            await message.reply_text(
                "Foydalanish: /rolbelgila @username rol\n"
                "Rollar: admin, menejer, xodim"
            )
            return
        
        username = context.args[0].replace("@", "")
        role = context.args[1].lower()
        
        if role not in [ROLE_ADMIN, ROLE_MANAGER, ROLE_EMPLOYEE]:
            await message.reply_text("Noto'g'ri rol! Foydalaning: admin, menejer yoki xodim")
            return
        
        # Foydalanuvchini username bo'yicha topish
        target_user = await users_col.find_one({"username": username})
        
        if not target_user:
            await message.reply_text(f"Foydalanuvchi @{username} ma'lumotlar bazasida topilmadi!")
            return
        
        # Rolni yangilash
        await groups_col.update_one(
            {"chat_id": chat.id},
            {"$set": {f"roles.{target_user['user_id']}": role}},
            upsert=True
        )

        await message.reply_text(
            f"✅ Rol yangilandi!\n"
            f"Foydalanuvchi: @{username}\n"
            f"Rol: {role}"
        )
    
    async def assign_task(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Xodimga vazifa topshirish"""
        chat = update.effective_chat
        user_id = update.effective_user.id
        message = update.effective_message

        if chat.type == "private":
            await message.reply_text("Vazifalar faqat guruhlarda topshirilishi mumkin!")
            return

        # Ruxsatlarni tekshirish
        user_role = await self.get_user_role(user_id, chat.id)
        if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
            await message.reply_text("⛔ Faqat adminlar va menejerlar vazifa topshirishi mumkin!")
            return

        # Foydalanish: /topshirish @username Vazifa tavsifi
        if len(context.args) < 2:
            await message.reply_text(
                "Foydalanish: /topshirish @username Vazifa tavsifi\n"
                "Misol: /topshirish @ali Oylik hisobotni tayyorlash"
            )
            return

        username = context.args[0].replace("@", "")
        task_description = " ".join(context.args[1:])

        # Topshiriluvchini topish
        assignee = await users_col.find_one({"username": username})

        if not assignee:
            await message.reply_text(f"Foydalanuvchi @{username} topilmadi!")
            return

        # Vazifa yaratish
        task = {
            "task_id": f"task_{int(datetime.now().timestamp())}",
            "chat_id": chat.id,
            "assigned_by": user_id,
            "assigned_to": assignee["user_id"],
            "description": task_description,
            "status": "kutilmoqda",
            "created_at": datetime.now(),
            "deadline": None,
            "completed_at": None,
            "last_reminder": None
        }

        await tasks_col.insert_one(task)

        keyboard = [
            [InlineKeyboardButton("✅ Bajarildi", callback_data=f"complete_{task['task_id']}")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await message.reply_text(
            f"📋 <b>Vazifa Topshirildi</b>\n\n"
            f"Kimga: @{username}\n"
            f"Vazifa: {task_description}\n"
            f"Holat: Kutilmoqda\n"
            f"Vazifa ID: <code>{task['task_id']}</code>\n\n"
            f"Xodim bajarib bo'lguncha eslatmalar oladi.",
            parse_mode="HTML",
            reply_markup=reply_markup
        )
        
        # Topshiriluvchiga xabar yuborish
        try:
            await context.bot.send_message(
                chat_id=assignee["user_id"],
                text=(
                    f"📋 <b>Yangi Vazifa Topshirildi</b>\n\n"
                    f"Guruh: {chat.title}\n"
                    f"Vazifa: {task_description}\n"
                    f"Vazifa ID: <code>{task['task_id']}</code>\n\n"
                    f"Vazifa bajarilgunga qadar eslatmalar olasiz."
                ),
                parse_mode="HTML"
            )
        except Exception as e:
            print(f"Foydalanuvchiga xabar yuborib bo'lmadi: {e}")
    
    async def my_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Foydalanuvchi vazifalarini ko'rsatish"""
        user_id = update.effective_user.id
        message = update.effective_message

        tasks = await tasks_col.find({
            "assigned_to": user_id,
            "status": "kutilmoqda"
        }).sort("created_at", -1).to_list(length=50)

        if not tasks:
            await message.reply_text("✅ Sizda kutilayotgan vazifalar yo'q!")
            return

        text = "📋 <b>Sizning Kutilayotgan Vazifalaringiz:</b>\n\n"

        for i, task in enumerate(tasks, 1):
            group = await groups_col.find_one({"chat_id": task["chat_id"]})
            group_name = group["title"] if group else "Noma'lum Guruh"

            age = datetime.now() - task["created_at"]

            text += (
                f"{i}. {task['description']}\n"
                f"   Guruh: {group_name}\n"
                f"   Vaqt: {age.days} kun\n"
                f"   ID: <code>{task['task_id']}</code>\n\n"
            )

        keyboard = [[InlineKeyboardButton("✅ Vazifani Bajarish", callback_data="complete_task")]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await message.reply_text(
            text,
            parse_mode="HTML",
            reply_markup=reply_markup
        )
    
    async def complete_task_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Vazifa bajarilganligi tugmasini boshqarish"""
        query = update.callback_query
        await query.answer()
        
        if query.data == "complete_task":
            await query.edit_message_text(
                "Vazifani bajarish uchun:\n"
                "/bajarildi vazifa_id\n\n"
                "Vazifa ID larini /vazifalarim da topishingiz mumkin"
            )
            return
        
        if query.data.startswith("complete_"):
            task_id = query.data.replace("complete_", "")
            user_id = query.from_user.id
            
            # Vazifani bajarilgan deb belgilash
            result = await tasks_col.update_one(
                {"task_id": task_id, "assigned_to": user_id},
                {
                    "$set": {
                        "status": "bajarildi",
                        "completed_at": datetime.now()
                    }
                }
            )
            
            if result.modified_count > 0:
                task = await tasks_col.find_one({"task_id": task_id})
                
                await query.edit_message_text(
                    f"✅ Vazifa bajarilgan deb belgilandi!\n\n"
                    f"Vazifa: {task['description']}\n"
                    f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
                )

                # Guruhga xabar yuborish
                if task:
                    try:
                        await context.bot.send_message(
                            chat_id=task["chat_id"],
                            text=(
                                f"✅ <b>Vazifa Bajarildi!</b>\n\n"
                                f"Kim tomonidan: @{query.from_user.username}\n"
                                f"Vazifa: {task['description']}\n"
                                f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
                            ),
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        print(f"Guruhga xabar yuborib bo'lmadi: {e}")
            else:
                await query.edit_message_text("Vazifa topilmadi yoki allaqachon bajarilgan.")
    
    async def complete_task(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Vazifani ID bo'yicha bajarish"""
        message = update.effective_message

        if len(context.args) < 1:
            await message.reply_text(
                "Foydalanish: /bajarildi vazifa_id\n\n"
                "Vazifa ID larini /vazifalarim buyrug'i orqali topishingiz mumkin."
            )
            return

        task_id = context.args[0]
        user_id = update.effective_user.id

        # Vazifani bajarilgan deb belgilash
        result = await tasks_col.update_one(
            {"task_id": task_id, "assigned_to": user_id},
            {
                "$set": {
                    "status": "bajarildi",
                    "completed_at": datetime.now()
                }
            }
        )

        if result.modified_count > 0:
            task = await tasks_col.find_one({"task_id": task_id})

            await message.reply_text(
                f"✅ Vazifa bajarilgan deb belgilandi!\n\n"
                f"Vazifa: {task['description']}\n"
                f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
            )

            # Guruhga xabar yuborish
            if task:
                try:
                    await context.bot.send_message(
                        chat_id=task["chat_id"],
                        text=(
                            f"✅ <b>Vazifa Bajarildi!</b>\n\n"
                            f"Kim tomonidan: @{update.effective_user.username}\n"
                            f"Vazifa: {task['description']}\n"
                            f"Bajarildi: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
                        ),
                        parse_mode="HTML"
                    )
                except Exception as e:
                    print(f"Guruhga xabar yuborib bo'lmadi: {e}")
        else:
            await message.reply_text("Vazifa topilmadi yoki allaqachon bajarilgan.")
    
    async def view_all_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Guruhdagi barcha vazifalarni ko'rish (Menejer/Admin)"""
        chat = update.effective_chat
        user_id = update.effective_user.id
        message = update.effective_message

        if chat.type == "private":
            await message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Ruxsatlarni tekshirish
        user_role = await self.get_user_role(user_id, chat.id)
        if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
            await message.reply_text("⛔ Faqat adminlar va menejerlar barcha vazifalarni ko'rishi mumkin!")
            return

        tasks = await tasks_col.find({
            "chat_id": chat.id,
            "status": "kutilmoqda"
        }).sort("created_at", 1).to_list(length=100)

        if not tasks:
            await message.reply_text("✅ Bu guruhda kutilayotgan vazifalar yo'q!")
            return

        text = f"📋 <b>{chat.title} dagi Kutilayotgan Vazifalar:</b>\n\n"

        for i, task in enumerate(tasks, 1):
            assignee = await users_col.find_one({"user_id": task["assigned_to"]})
            assignee_name = f"@{assignee['username']}" if assignee else "Noma'lum"

            age = datetime.now() - task["created_at"]

            text += (
                f"{i}. {task['description']}\n"
                f"   Topshirilgan: {assignee_name}\n"
                f"   Vaqt: {age.days} kun, {age.seconds // 3600} soat\n\n"
            )

        await message.reply_text(text, parse_mode="HTML")
    
    async def send_reminders(self, context: ContextTypes.DEFAULT_TYPE):
        """Kutilayotgan vazifalar uchun eslatmalar yuborish (har 2-3 soatda)"""
        current_hour = datetime.now().hour
        
        # Faqat soat 9 dan 20 gacha yuborish
        if current_hour < 9 or current_hour >= 20:
            return
        
        # Eslatma kerak bo'lgan vazifalarni topish
        tasks = await tasks_col.find({"status": "kutilmoqda"}).to_list(length=1000)
        
        for task in tasks:
            last_reminder = task.get("last_reminder")
            
            # Eslatma yuborish kerakmi tekshirish
            should_remind = (
                last_reminder is None or
                datetime.now() - last_reminder > timedelta(hours=2)
            )
            
            if should_remind:
                assignee = await users_col.find_one({"user_id": task["assigned_to"]})
                if not assignee:
                    continue
                
                group = await groups_col.find_one({"chat_id": task["chat_id"]})
                group_name = group["title"] if group else "Noma'lum Guruh"
                
                age = datetime.now() - task["created_at"]
                
                keyboard = [
                    [InlineKeyboardButton("✅ Bajarildi", callback_data=f"complete_{task['task_id']}")]
                ]
                reply_markup = InlineKeyboardMarkup(keyboard)
                
                try:
                    await context.bot.send_message(
                        chat_id=task["assigned_to"],
                        text=(
                            f"⏰ <b>Vazifa Eslatmasi</b>\n\n"
                            f"Guruh: {group_name}\n"
                            f"Vazifa: {task['description']}\n"
                            f"Kutilmoqda: {age.days} kun, {age.seconds // 3600} soat\n\n"
                            f"Iltimos, bu vazifani tezroq bajaring!"
                        ),
                        parse_mode="HTML",
                        reply_markup=reply_markup
                    )
                    
                    # Oxirgi eslatma vaqtini yangilash
                    await tasks_col.update_one(
                        {"task_id": task["task_id"]},
                        {"$set": {"last_reminder": datetime.now()}}
                    )
                except Exception as e:
                    print(f"Eslatma yuborib bo'lmadi: {e}")
    
    async def stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Foydalanuvchi statistikasini ko'rsatish"""
        user_id = update.effective_user.id
        message = update.effective_message

        total_tasks = await tasks_col.count_documents({"assigned_to": user_id})
        completed = await tasks_col.count_documents({
            "assigned_to": user_id,
            "status": "bajarildi"
        })
        pending = await tasks_col.count_documents({
            "assigned_to": user_id,
            "status": "kutilmoqda"
        })

        completion_rate = (completed / total_tasks * 100) if total_tasks > 0 else 0

        # O'rtacha bajarilish vaqtini hisoblash
        completed_tasks = await tasks_col.find({
            "assigned_to": user_id,
            "status": "bajarildi"
        }).to_list(length=1000)

        avg_time = 0
        if completed_tasks:
            total_time = sum([
                (t["completed_at"] - t["created_at"]).total_seconds()
                for t in completed_tasks if t.get("completed_at")
            ])
            avg_time = total_time / len(completed_tasks) / 3600  # soatlarda

        text = (
            f"📊 <b>Sizning Statistikangiz</b>\n\n"
            f"Jami Vazifalar: {total_tasks}\n"
            f"✅ Bajarilgan: {completed}\n"
            f"⏳ Kutilmoqda: {pending}\n"
            f"📈 Bajarilish Darajasi: {completion_rate:.1f}%\n"
            f"⏱ O'rtacha Bajarilish Vaqti: {avg_time:.1f} soat"
        )

        await message.reply_text(text, parse_mode="HTML")
    
    async def report(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Vazifalar hisobotini yaratish (Menejer/Admin)"""
        chat = update.effective_chat
        user_id = update.effective_user.id
        message = update.effective_message

        if chat.type == "private":
            await message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Ruxsatlarni tekshirish
        user_role = await self.get_user_role(user_id, chat.id)
        if user_role not in [ROLE_ADMIN, ROLE_MANAGER]:
            await message.reply_text("⛔ Faqat adminlar va menejerlar hisobot yaratishi mumkin!")
            return

        # Bu guruh uchun barcha vazifalarni olish
        all_tasks = await tasks_col.find({"chat_id": chat.id}).to_list(length=1000)

        # Statistikani hisoblash
        total = len(all_tasks)
        completed = len([t for t in all_tasks if t["status"] == "bajarildi"])
        pending = len([t for t in all_tasks if t["status"] == "kutilmoqda"])

        # Xodimlar statistikasi
        employee_stats = {}
        for task in all_tasks:
            emp_id = task["assigned_to"]
            if emp_id not in employee_stats:
                employee_stats[emp_id] = {"total": 0, "completed": 0, "pending": 0}

            employee_stats[emp_id]["total"] += 1
            if task["status"] == "bajarildi":
                employee_stats[emp_id]["completed"] += 1
            else:
                employee_stats[emp_id]["pending"] += 1

        text = f"📊 <b>{chat.title} uchun Vazifalar Hisoboti</b>\n\n"
        text += f"Jami Vazifalar: {total}\n"
        text += f"✅ Bajarilgan: {completed}\n"
        text += f"⏳ Kutilmoqda: {pending}\n"
        text += f"📈 Bajarilish Darajasi: {(completed/total*100 if total > 0 else 0):.1f}%\n\n"

        text += "<b>Xodimlar Ko'rsatkichlari:</b>\n"
        for emp_id, stats in employee_stats.items():
            employee = await users_col.find_one({"user_id": emp_id})
            emp_name = f"@{employee['username']}" if employee else "Noma'lum"
            rate = (stats["completed"]/stats["total"]*100 if stats["total"] > 0 else 0)
            text += f"\n{emp_name}:\n"
            text += f"  Vazifalar: {stats['total']} | Bajarilgan: {stats['completed']} | Kutilmoqda: {stats['pending']} | Daraja: {rate:.1f}%\n"

        await message.reply_text(text, parse_mode="HTML")
    
    async def list_roles(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Guruhdagi barcha foydalanuvchilar va ularning rollarini ko'rsatish"""
        chat = update.effective_chat
        user_id = update.effective_user.id
        message = update.effective_message

        if chat.type == "private":
            await message.reply_text("Bu buyruq faqat guruhlarda ishlaydi!")
            return

        # Ruxsatlarni tekshirish
        user_role = await self.get_user_role(user_id, chat.id)
        if user_role != ROLE_ADMIN:
            await message.reply_text("⛔ Faqat adminlar rollarni ko'rishi mumkin!")
            return

        group = await groups_col.find_one({"chat_id": chat.id})

        if not group or "roles" not in group:
            await message.reply_text("Bu guruhda hech kim rol belgilanmagan!")
            return

        text = f"👥 <b>{chat.title} dagi Rollar:</b>\n\n"

        roles = group.get("roles", {})
        for user_id_str, role in roles.items():
            user = await users_col.find_one({"user_id": int(user_id_str)})
            if user:
                text += f"@{user['username']}: <b>{role}</b>\n"

        await message.reply_text(text, parse_mode="HTML")


def main():
    """Botni ishga tushirish"""
    bot = TaskBot()

    # Applicationni yaratish
    application = Application.builder().token(BOT_TOKEN).build()

    # Handlerlarni qo'shish
    application.add_handler(CommandHandler("start", bot.start))
    application.add_handler(CommandHandler("yordam", bot.help_command))
    application.add_handler(CommandHandler("rolbelgila", bot.set_role))
    application.add_handler(CommandHandler("topshirish", bot.assign_task))
    application.add_handler(CommandHandler("vazifalarim", bot.my_tasks))
    application.add_handler(CommandHandler("bajarildi", bot.complete_task))
    application.add_handler(CommandHandler("vazifalar", bot.view_all_tasks))
    application.add_handler(CommandHandler("statistika", bot.stats))
    application.add_handler(CommandHandler("hisobot", bot.report))
    application.add_handler(CommandHandler("rollar", bot.list_roles))
    application.add_handler(CallbackQueryHandler(bot.complete_task_callback))

    # Barcha foydalanuvchilarni kuzatib borish uchun message handler (eng oxirida)
    application.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, bot.track_user), group=-1)

    # Eslatmalar uchun scheduler sozlash (event loop ishga tushgandan keyin)
    async def post_init(application: Application) -> None:
        bot.scheduler.add_job(
            bot.send_reminders,
            trigger=CronTrigger(hour="9-19/2"),
            args=[application]
        )
        bot.scheduler.start()

    application.post_init = post_init

    # Botni ishga tushurish
    print("Bot ishga tushdi...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()