"""
================================================================================
  Telegram Support Chat Bot  —  Single-file implementation
================================================================================
  Users  →  message the bot  →  forwarded to Admin's Telegram
  Admin  →  replies from own Telegram  →  reaches ONLY that user

  Install:  pip install python-telegram-bot
  Run:      python telegram_bot.py

  Features:
    ✓ Users can send text, images, documents, voice, video
    ✓ Admin sees every message with user info + inline buttons
    ✓ Admin replies via inline button or /reply command
    ✓ Block / unblock users
    ✓ Full message history stored in SQLite
    ✓ /broadcast to all users
    ✓ Stats dashboard (/stats)
    ✓ Message isolation: replies go to the exact user only
================================================================================
"""

import sqlite3
import logging
import asyncio
from datetime import datetime

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    BotCommand,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ============================================================================
# CONFIG  ← edit these two lines only
# ============================================================================
BOT_TOKEN = "8947078313:AAFrDV01df9vHPQCwzR0ohgdIZnxawpbjAo"
ADMIN_IDS = [8978886616]                      # leave empty on first run
# ============================================================================

DB_PATH = "telegram_chat.db"

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


# ============================================================================
# DATABASE
# ============================================================================
def now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def db_init() -> None:
    conn = get_db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id     INTEGER PRIMARY KEY,
            username    TEXT,
            first_name  TEXT,
            last_name   TEXT,
            is_blocked  INTEGER NOT NULL DEFAULT 0,
            is_admin    INTEGER NOT NULL DEFAULT 0,
            created_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS messages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            from_admin  INTEGER NOT NULL DEFAULT 0,
            content     TEXT,
            file_id     TEXT,
            file_type   TEXT,
            created_at  TEXT NOT NULL,
            is_read     INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_messages_user
            ON messages(user_id, id);
        """
    )
    conn.commit()
    conn.close()


def register_user(user) -> None:
    conn = get_db()
    row = conn.execute(
        "SELECT user_id FROM users WHERE user_id = ?", (user.id,)
    ).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (user_id, username, first_name, last_name, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user.id, user.username, user.first_name, user.last_name, now()),
        )
        conn.commit()
    conn.close()


def get_admin_ids() -> list[int]:
    conn = get_db()
    rows = conn.execute(
        "SELECT user_id FROM users WHERE is_admin = 1"
    ).fetchall()
    conn.close()
    return [r["user_id"] for r in rows]


def promote_admin(user_id: int) -> None:
    conn = get_db()
    conn.execute("UPDATE users SET is_admin = 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


def is_admin(user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    return user_id in get_admin_ids()


def is_blocked(user_id: int) -> bool:
    conn = get_db()
    row = conn.execute(
        "SELECT is_blocked FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn.close()
    return bool(row and row["is_blocked"])


def set_blocked(user_id: int, value: bool) -> None:
    conn = get_db()
    conn.execute(
        "UPDATE users SET is_blocked = ? WHERE user_id = ?",
        (1 if value else 0, user_id),
    )
    conn.commit()
    conn.close()


def save_message(user_id: int, from_admin: bool, content=None,
                 file_id=None, file_type=None) -> None:
    conn = get_db()
    conn.execute(
        "INSERT INTO messages (user_id, from_admin, content, file_id, file_type, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, 1 if from_admin else 0, content, file_id, file_type, now()),
    )
    conn.commit()
    conn.close()


def get_history(user_id: int, limit: int = 50):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM messages WHERE user_id = ? ORDER BY id ASC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    conn.close()
    return rows


def mark_read(user_id: int) -> None:
    conn = get_db()
    conn.execute(
        "UPDATE messages SET is_read = 1 WHERE user_id = ? AND from_admin = 0",
        (user_id,),
    )
    conn.commit()
    conn.close()


def get_all_users():
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM users WHERE is_admin = 0 ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    return rows


def get_stats() -> dict:
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) c FROM users WHERE is_admin = 0").fetchone()["c"]
    blocked = conn.execute(
        "SELECT COUNT(*) c FROM users WHERE is_blocked = 1"
    ).fetchone()["c"]
    msgs = conn.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]
    pending = conn.execute(
        "SELECT COUNT(*) c FROM messages WHERE from_admin = 0 AND is_read = 0"
    ).fetchone()["c"]
    conn.close()
    return {
        "total": total,
        "blocked": blocked,
        "messages": msgs,
        "pending": pending,
    }


# ============================================================================
# HELPERS
# ============================================================================
def extract_message_payload(msg):
    """Return (content, file_id, file_type) from a Telegram message."""
    content = msg.text or msg.caption or ""
    if msg.photo:
        return content, msg.photo[-1].file_id, "photo"
    if msg.document:
        return content, msg.document.file_id, "document"
    if msg.video:
        return content, msg.video.file_id, "video"
    if msg.voice:
        return content, msg.voice.file_id, "voice"
    if msg.audio:
        return content, msg.audio.file_id, "audio"
    if msg.video_note:
        return content, msg.video_note.file_id, "video_note"
    if msg.sticker:
        return content, msg.sticker.file_id, "sticker"
    return content, None, None


async def send_payload(bot, chat_id, content, file_id, file_type, prefix=""):
    """Send a text/file payload to a chat."""
    text = f"{prefix}{content}" if content else prefix.strip() or "📎 Attachment"
    if not file_id:
        await bot.send_message(chat_id, text)
        return

    kwargs = {"caption": text[:1024]} if text else {}
    if file_type == "photo":
        await bot.send_photo(chat_id, file_id, **kwargs)
    elif file_type == "document":
        await bot.send_document(chat_id, file_id, **kwargs)
    elif file_type == "video":
        await bot.send_video(chat_id, file_id, **kwargs)
    elif file_type == "voice":
        await bot.send_voice(chat_id, file_id, **kwargs)
    elif file_type == "audio":
        await bot.send_audio(chat_id, file_id, **kwargs)
    elif file_type == "video_note":
        await bot.send_video_note(chat_id, file_id)
    elif file_type == "sticker":
        await bot.send_sticker(chat_id, file_id)
    else:
        await bot.send_document(chat_id, file_id, **kwargs)


def user_display(user_id: int) -> str:
    conn = get_db()
    row = conn.execute(
        "SELECT first_name, username FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn.close()
    if not row:
        return f"User {user_id}"
    name = row["first_name"] or "User"
    if row["username"]:
        return f"{name} (@{row['username']})"
    return f"{name} (ID: {user_id})"


# ============================================================================
# USER HANDLERS
# ============================================================================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    # Bootstrap: if no admin exists yet, first user becomes admin
    if not get_admin_ids() and not ADMIN_IDS:
        register_user(user)
        promote_admin(user.id)
        await update.message.reply_text(
            "👑 You are now the ADMIN of this bot!\n\n"
            f"Your Telegram ID: `{user.id}`\n\n"
            "Save this ID — put it in ADMIN_IDS on the next restart so you keep admin rights.\n\n"
            "Use /admin to open the admin panel.",
            parse_mode="Markdown",
        )
        return

    if is_admin(user.id):
        await update.message.reply_text(
            "👑 Welcome back, Admin!\n\nUse /admin to open the admin panel."
        )
        return

    register_user(user)
    if is_blocked(user.id):
        await update.message.reply_text(
            "🚫 Your account has been blocked by the admin."
        )
        return

    await update.message.reply_text(
        f"👋 Hi {user.first_name}!\n\n"
        "Send me any message, photo, or file and our support team will reply.\n\n"
        "Commands:\n"
        "/history — see your conversation\n"
        "/help    — show this message"
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cmd_start(update, context)


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if is_admin(user.id):
        await update.message.reply_text(
            "Use /users → click History on a user to see their conversation."
        )
        return

    rows = get_history(user.id, limit=40)
    if not rows:
        await update.message.reply_text("You have no messages yet.")
        return

    lines = []
    for r in rows:
        who = "🛡 Support" if r["from_admin"] else "👤 You"
        body = r["content"] or f"[{r['file_type'] or 'file'}]"
        lines.append(f"{r['created_at'][:16]}  {who}: {body[:120]}")

    text = "📜 *Your conversation:*\n\n" + "\n".join(lines)
    if len(text) > 4000:
        text = text[:3990] + "\n…(truncated)"
    await update.message.reply_text(text, parse_mode="Markdown")


async def user_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """A regular user sent something → forward to all admins."""
    user = update.effective_user

    if is_blocked(user.id):
        await update.message.reply_text(
            "🚫 You are blocked and cannot send messages."
        )
        return

    register_user(user)

    content, file_id, file_type = extract_message_payload(update.message)
    if not content and not file_id:
        return

    save_message(user.id, from_admin=False,
                 content=content, file_id=file_id, file_type=file_type)

    await update.message.reply_text(
        "✅ Message delivered to support. You'll get a reply here."
    )

    header = (
        f"📩 *New message*\n"
        f"From: {user.first_name or ''} "
        f"{('@' + user.username) if user.username else ''}\n"
        f"ID: `{user.id}`\n\n"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💬 Reply", callback_data=f"reply:{user.id}"),
            InlineKeyboardButton("📜 History", callback_data=f"hist:{user.id}"),
        ],
        [
            InlineKeyboardButton("🚫 Block", callback_data=f"block:{user.id}"),
        ],
    ])

    admins = set(ADMIN_IDS) | set(get_admin_ids())
    for admin_id in admins:
        try:
            await send_payload(
                context.bot, admin_id, content, file_id, file_type, prefix=header
            )
            # Send buttons as a follow-up message so the file caption isn't cut off
            await context.bot.send_message(
                admin_id,
                "Choose an action:",
                reply_markup=kb,
            )
        except Exception as e:
            logger.error(f"Failed to deliver to admin {admin_id}: {e}")


# ============================================================================
# ADMIN HANDLERS
# ============================================================================
async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not is_admin(user.id):
        await update.message.reply_text("❌ Admin only command.")
        return

    stats = get_stats()
    text = (
        "🛠 *Admin Panel*\n\n"
        f"👥 Total users: *{stats['total']}*\n"
        f"🚫 Blocked:     *{stats['blocked']}*\n"
        f"📩 Messages:    *{stats['messages']}*\n"
        f"🔔 Unread:      *{stats['pending']}*\n\n"
        "*Commands:*\n"
        "/users — list all users\n"
        "/stats — same as above\n"
        "/reply `<user_id>` `<text>` — quick reply\n"
        "/block `<user_id>` — block a user\n"
        "/unblock `<user_id>` — unblock a user\n"
        "/broadcast `<text>` — message every user\n"
        "/cancel — exit reply mode"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cmd_admin(update, context)


async def cmd_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    users = get_all_users()
    if not users:
        await update.message.reply_text("No users yet.")
        return

    for u in users[:30]:
        status = "🚫 Blocked" if u["is_blocked"] else "✅ Active"
        text = (
            f"👤 *{u['first_name'] or 'Unknown'}*"
            f"{(' @' + u['username']) if u['username'] else ''}\n"
            f"ID: `{u['user_id']}`\n"
            f"Status: {status}\n"
            f"Joined: {u['created_at'][:16]}"
        )
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("💬 Reply", callback_data=f"reply:{u['user_id']}"),
                InlineKeyboardButton("📜 History", callback_data=f"hist:{u['user_id']}"),
            ],
            [
                InlineKeyboardButton(
                    "✅ Unblock" if u["is_blocked"] else "🚫 Block",
                    callback_data=(
                        f"unblock:{u['user_id']}" if u["is_blocked"] else f"block:{u['user_id']}"
                    ),
                ),
            ],
        ])
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")


async def cmd_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/reply <user_id> <message>"""
    if not is_admin(update.effective_user.id):
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("Usage: /reply <user_id> <message>")
        return
    try:
        target_id = int(args[0])
    except ValueError:
        await update.message.reply_text("Invalid user_id.")
        return

    message = " ".join(args[1:])
    await _deliver_to_user(context.bot, update, target_id,
                           content=message, file_id=None, file_type=None)


async def cmd_block(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text("Usage: /block <user_id>")
        return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid ID.")
        return
    set_blocked(target_id, True)
    await update.message.reply_text(f"🚫 User {target_id} blocked.")
    try:
        await context.bot.send_message(
            target_id, "🚫 You have been blocked by the administrator."
        )
    except Exception:
        pass


async def cmd_unblock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text("Usage: /unblock <user_id>")
        return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid ID.")
        return
    set_blocked(target_id, False)
    await update.message.reply_text(f"✅ User {target_id} unblocked.")
    try:
        await context.bot.send_message(
            target_id, "✅ You have been unblocked. You can message support again."
        )
    except Exception:
        pass


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    text = update.message.text.split(" ", 1)
    if len(text) < 2:
        await update.message.reply_text("Usage: /broadcast <message>")
        return
    message = text[1]
    users = get_all_users()
    sent = 0
    for u in users:
        try:
            await context.bot.send_message(u["user_id"], f"📢 *Announcement:*\n\n{message}",
                                           parse_mode="Markdown")
            sent += 1
        except Exception:
            pass
    await update.message.reply_text(f"✅ Broadcast sent to {sent} users.")


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    context.user_data.pop("reply_to", None)
    await update.message.reply_text("🔄 Reply mode cancelled.")


async def admin_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin sent a raw message — if in reply mode, deliver it."""
    user = update.effective_user
    if not is_admin(user.id):
        return
    target_id = context.user_data.get("reply_to")
    if not target_id:
        await update.message.reply_text(
            "Use /admin to see the panel, /users to browse users, "
            "or click Reply on a user's message."
        )
        return

    content, file_id, file_type = extract_message_payload(update.message)
    await _deliver_to_user(context.bot, update, target_id,
                           content=content, file_id=file_id, file_type=file_type)
    context.user_data.pop("reply_to", None)


# ============================================================================
# SHARED DELIVERY HELPER
# ============================================================================
async def _deliver_to_user(bot, update, target_id: int, content, file_id, file_type):
    """Send a message from admin to a specific user and save it."""
    if not content and not file_id:
        await update.message.reply_text("Empty message.")
        return
    try:
        await send_payload(
            bot, target_id, content, file_id, file_type, prefix="💬 *Support:*\n"
        )
        save_message(target_id, from_admin=True,
                     content=content, file_id=file_id, file_type=file_type)
        await update.message.reply_text(
            f"✅ Delivered to {user_display(target_id)}"
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Failed: {e}")


# ============================================================================
# CALLBACK HANDLER (inline buttons)
# ============================================================================
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = update.effective_user

    if not is_admin(user.id):
        await query.answer("Not authorized", show_alert=True)
        return

    await query.answer()
    data = query.data
    action, _, value = data.partition(":")
    if not value.isdigit():
        return
    target_id = int(value)

    if action == "reply":
        # Put admin in reply mode for this user
        context.user_data["reply_to"] = target_id
        mark_read(target_id)
        await query.message.reply_text(
            f"✍️ You are now replying to *{user_display(target_id)}*\n\n"
            f"Send your message (text, photo, file, voice…). "
            f"Use /cancel to exit reply mode.",
            parse_mode="Markdown",
        )
        # Notify user that support is typing
        try:
            await context.bot.send_message(
                target_id, "👀 Support is typing a reply…"
            )
        except Exception:
            pass

    elif action == "hist":
        rows = get_history(target_id, limit=30)
        if not rows:
            await query.message.reply_text("No history for this user.")
            return
        lines = []
        for r in rows:
            who = "🛡 Support" if r["from_admin"] else "👤 User"
            body = r["content"] or f"[{r['file_type'] or 'file'}]"
            lines.append(f"{r['created_at'][:16]}  {who}: {body[:100]}")
        text = f"📜 *History with {user_display(target_id)}:*\n\n" + "\n".join(lines)
        if len(text) > 4000:
            text = text[:3990] + "\n…(truncated)"
        await query.message.reply_text(text, parse_mode="Markdown")

    elif action == "block":
        set_blocked(target_id, True)
        await query.message.reply_text(f"🚫 Blocked {user_display(target_id)}.")
        try:
            await context.bot.send_message(
                target_id, "🚫 You have been blocked by the administrator."
            )
        except Exception:
            pass

    elif action == "unblock":
        set_blocked(target_id, False)
        await query.message.reply_text(f"✅ Unblocked {user_display(target_id)}.")
        try:
            await context.bot.send_message(
                target_id, "✅ You have been unblocked. You can message support again."
            )
        except Exception:
            pass


# ============================================================================
# ROUTER
# ============================================================================
async def route_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Dispatch text/file messages to admin or user handler."""
    if not update.message or not update.effective_user:
        return
    user = update.effective_user

    if is_admin(user.id):
        await admin_message(update, context)
    else:
        await user_message(update, context)


# ============================================================================
# POST-INIT
# ============================================================================
async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "Start the bot"),
        BotCommand("help", "Show help"),
        BotCommand("history", "Your message history"),
    ])
    logger.info("Bot commands registered.")


# ============================================================================
# MAIN
# ============================================================================
def main():
    if BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        print("\n❌ Please set BOT_TOKEN at the top of the file.\n")
        return

    db_init()

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    # Commands
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("users", cmd_users))
    app.add_handler(CommandHandler("reply", cmd_reply))
    app.add_handler(CommandHandler("block", cmd_block))
    app.add_handler(CommandHandler("unblock", cmd_unblock))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("cancel", cmd_cancel))

    # Inline buttons
    app.add_handler(CallbackQueryHandler(on_callback))

    # Any other message (text, photo, file, voice, video, sticker, …)
    app.add_handler(MessageHandler(~filters.COMMAND, route_message))

    print("\n" + "=" * 55)
    print("  🤖 Telegram Support Bot is running...")
    print("=" * 55)
    print("  Open your bot in Telegram and press /start")
    if not get_admin_ids() and not ADMIN_IDS:
        print("  ⚠️  No admin yet — first /start user becomes admin.")
    else:
        print(f"  Admin IDs: {set(ADMIN_IDS) | set(get_admin_ids())}")
    print("=" * 55 + "\n")

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
