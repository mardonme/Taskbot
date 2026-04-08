# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Telegram Task Management Bot (Vazifalarni Boshqarish Boti) in Python. Manages tasks within Telegram groups with role-based permissions and MongoDB persistence. The bot interface is entirely in **Uzbek**.

## Running the Bot

```bash
pip install -r requirements.txt
python bot_main.py
```

Required `.env` variables: `BOT_TOKEN`, `MONGO_URI` (defaults to `mongodb://localhost:27017`), `DB_NAME` (defaults to `task_bot`), `SUPER_ADMIN_ID`.

## Architecture

- **`bot_main.py`** — Main bot entry point. `TaskBot` class with all command/callback handlers, `send_reminders()` job, and `main()` wiring.
- **`config.py`** — Single source of truth for constants: roles, statuses, FSM transitions, conversation states, rate limits, error messages.
- **`services/`** — Database layer. `BaseService` → `UserService`, `GroupService`, `TaskService`. Each owns its collection and indexes.
- **`utils/`** — `rate_limiter.py` (per-user request throttling), `validators.py` (input validation, deadline parsing, `format_task_card` HTML formatter).
- **`main.py`** — Legacy monolithic version (not used).

### Task Workflow (FSM)

Clean linear flow with reviewer gate:

```
Admin assigns → jarayonda (In Progress)
Employee submits → tekshiruvda (Under Review)
Reviewer approves → tasdiqlandi (Approved) ← TERMINAL
Reviewer rejects → qayta_ishlash (Revision) → employee resubmits → tekshiruvda
System auto: → muddati_otgan (Overdue) when deadline passes
Admin/Manager: → bekor_qilindi (Cancelled) ← TERMINAL
```

FSM transitions enforced in `TaskService.transition_status()` via `config.ALLOWED_TRANSITIONS`.

### Task Assignment Flow

`/topshirish` uses a `ConversationHandler` with 6 states: `TASK_TITLE → TASK_DESC → TASK_DEADLINE → TASK_ASSIGNEE → TASK_REVIEWER → TASK_CONFIRM`. Rejection uses a separate `ConversationHandler` with `REJECT_REASON` state.

### Role System

Four roles (constants in `config.py`): `super_admin`, `admin`, `menejer` (manager), `xodim` (employee). Roles stored per-group in `groups.roles.{user_id}`.

### Handler Registration Order

Critical: ConversationHandlers first, then CommandHandlers, then pattern-specific CallbackQueryHandlers. No catch-all callback handler — every callback uses a pattern filter.

### Parse Mode

All user-facing messages use `parse_mode="HTML"` consistently. `format_task_card()` returns HTML.

### Reminders

Uses `python-telegram-bot` `JobQueue.run_repeating`. Three tiers: overdue detection (always), 24h warnings (always), general reminders (business hours 9-20 UTC only).
