# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Telegram Task Management Bot (Vazifalarni Boshqarish Boti) written in Python. It manages tasks within Telegram groups with role-based permissions (Admin, Manager, Employee) and uses MongoDB for data persistence.

## Environment Setup

Required environment variables in `.env`:
- `BOT_TOKEN` - Telegram bot token from @BotFather
- `MONGO_URI` - MongoDB connection string (defaults to `mongodb://localhost:27017`)

## Running the Bot

```bash
python main.py
```

Dependencies (install via pip):
- `python-telegram-bot` - Telegram Bot API wrapper
- `motor` - Async MongoDB driver
- `apscheduler` - Task scheduling for reminders

## Architecture

### Database Structure (MongoDB)

**Database:** `task_bot`

**Collections:**
- `users` - User profiles (user_id, username, first_name, last_name, last_active)
- `tasks` - Task records (task_id, chat_id, assigned_by, assigned_to, description, status, created_at, deadline, completed_at, last_reminder)
- `groups` - Group settings (chat_id, title, type, added_at, roles)

### Role System

Three roles defined in code (not enums):
- `admin` - Can set roles, assign tasks, view all tasks, generate reports
- `menejer` (manager) - Can assign tasks, view all tasks, generate reports
- `xodim` (employee) - Can view own tasks, mark tasks complete

Roles are stored per-group in the `groups` collection under `roles.{user_id}` field.

### Task Status Values

- `kutilmoqda` (pending)
- `bajarildi` (completed)

### Command Handlers

All commands are methods of the `TaskBot` class registered in `main()`:
- `/boshlash` - Bot initialization and user/group registration
- `/yordam` - Display help (role-aware)
- `/rolbelgila @username role` - Set user role (admin only)
- `/topshirish @username description` - Assign task to user
- `/vazifalarim` - View user's pending tasks
- `/bajarildi task_id` - Mark task as complete
- `/vazifalar` - View all group tasks (admin/manager)
- `/statistika` - View user statistics
- `/hisobot` - Group task report (admin/manager)
- `/rollar` - List all roles in group (admin only)

### Key Implementation Details

1. **Task IDs**: Generated as `task_{timestamp}` using `int(datetime.now().timestamp())`

2. **Reminder System**: Uses `APScheduler` with `CronTrigger(hour="9-19/2")` to send reminders every 2 hours between 9 AM and 7 PM. Checks `last_reminder` field to avoid spamming (2-hour minimum interval).

3. **Permission Checks**:
   - Bot-level role check via `get_user_role()`
   - Telegram admin status check via `bot.get_chat_member()` for admin-only commands

4. **Inline Keyboards**: Task completion uses `InlineKeyboardButton` with callback data format `complete_{task_id}`

5. **User Registration**: Automatic upsert on `/boshlash` command for both users and groups

### Language

The bot interface is in Uzbek (e.g., "kutilmoqda" = pending, "bajarildi" = completed).
