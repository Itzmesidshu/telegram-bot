
import os
import re
import time
import sqlite3
import logging

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters
)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 775680088

logging.basicConfig(level=logging.INFO)
db = sqlite3.connect("users.db", check_same_thread=False)

db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT,
    registered INTEGER DEFAULT 0
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS requests (
    user_id INTEGER PRIMARY KEY,
    created_at INTEGER
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter INTEGER,
    reported INTEGER,
    reason TEXT,
    created_at INTEGER
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rater INTEGER,
    rated INTEGER,
    rating TEXT,
    created_at INTEGER,
    UNIQUE(rater, rated, created_at)
)
""")

db.commit()

# Active supervised sessions
sessions = {}
pending_media = {}
admin_requests = {}


def get_user(uid):
    return db.execute(
        "SELECT * FROM users WHERE user_id=?",
        (uid,)
    ).fetchone()


def partner(uid):
    return sessions.get(uid)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    if not get_user(uid):
        db.execute(
            "INSERT INTO users(user_id) VALUES(?)", (uid,)
        )
        db.commit()

    await update.message.reply_text(
        "Welcome to MixoChat!\n\n"
        "Commands:\n"
        "/register YourName\n"
        "/request - Request a supervised chat\n"
        "/stop - End chat\n"
        "/report reason - Report partner\n"
        "/help - Help"
    )


async def register(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    name = " ".join(context.args).strip()

    if not re.fullmatch(r"[A-Za-z0-9_ ]{3,20}", name):
        await update.message.reply_text(
            "Use /register YourName\n"
            "Name must be 3–20 characters."
        )
        return

    db.execute(
        "INSERT OR IGNORE INTO users(user_id) VALUES(?)", (uid,)
    )
    db.execute(
        "UPDATE users SET display_name=?, registered=1 WHERE user_id=?",
        (name, uid)
    )
    db.commit()

    await update.message.reply_text("Registration complete!")


async def request_chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid)

    if not user or not user[2]:
        await update.message.reply_text(
            "First register: /register YourName"
        )
        return

    if partner(uid):
        await update.message.reply_text("You are already in a chat.")
        return

    await context.bot.send_message(
        ADMIN_ID,
        f"New supervised chat request\nUser ID: {uid}\n"
        f"Name: {user[1]}",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "Approve request",
                callback_data=f"approve:{uid}"
            ),
            InlineKeyboardButton(
                "Decline",
                callback_data=f"decline:{uid}"
            )
        ]])
    )

    await update.message.reply_text(
        "Your request has been sent for admin review."
    )


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    if q.from_user.id != ADMIN_ID:
        await q.edit_message_text("Not authorized.")
        return

    action, target = q.data.split(":")
    target = int(target)

    if action == "decline":
        await context.bot.send_message(
            target, "Your chat request was declined."
        )
        await q.edit_message_text("Request declined.")
        return

    admin_requests[target] = True

    await context.bot.send_message(
        target,
        "Your request is approved. A supervised connection "
        "will be arranged when another approved user is available."
    )
    await q.edit_message_text(
        f"Request approved for user {target}."
    )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    other = partner(uid)

    if not other:
        await update.message.reply_text("No active chat.")
        return

    sessions.pop(uid, None)
    sessions.pop(other, None)

    pending_media.pop(uid, None)
    pending_media.pop(other, None)

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("👍 Like", callback_data=f"rate:{other}:like"),
        InlineKeyboardButton("👎 Dislike", callback_data=f"rate:{other}:dislike")
    ]])

    await update.message.reply_text(
        "Chat ended. Rate your partner:",
        reply_markup=keyboard
    )

    try:
        await context.bot.send_message(
            other,
            "Chat ended. You can rate your partner:",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "👍 Like", callback_data=f"rate:{uid}:like"
                ),
                InlineKeyboardButton(
                    "👎 Dislike", callback_data=f"rate:{uid}:dislike"
                )
            ]])
        )
    except Exception:
        pass


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    other = partner(uid)
    reason = " ".join(context.args).strip()

    if not other:
        await update.message.reply_text("No active partner to report.")
        return

    if not reason:
        await update.message.reply_text(
            "Use /report followed by a reason."
        )
        return

    db.execute(
        "INSERT INTO reports(reporter, reported, reason, created_at) "
        "VALUES(?,?,?,?)",
        (uid, other, reason[:300], int(time.time()))
    )
    db.commit()

    await context.bot.send_message(
        ADMIN_ID,
        f"Partner report\nReported user ID: {other}\n"
        f"Reason: {reason[:300]}"
    )

    await update.message.reply_text(
        "Report sent privately to admin."
    )


async def rating_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    try:
        _, target, rating = q.data.split(":")
        target = int(target)
    except ValueError:
        return

    if rating not in ("like", "dislike"):
        return

    exists = db.execute(
        "SELECT id FROM ratings WHERE rater=? AND rated=?",
        (q.from_user.id, target)
    ).fetchone()

    if exists:
        await q.edit_message_text("You have already rated this user.")
        return

    db.execute(
        "INSERT INTO ratings(rater,rated,rating,created_at) "
        "VALUES(?,?,?,?)",
        (q.from_user.id, target, rating, int(time.time()))
    )
    db.commit()

    await q.edit_message_text("Thanks for your feedback!")


async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    other = partner(uid)

    if not other:
        await update.message.reply_text(
            "No active chat. Use /request."
        )
        return

    if update.message.text:
        msg = update.message.text.strip()

        if len(msg) > 500:
            await update.message.reply_text("Maximum 500 characters.")
            return

        await context.bot.send_message(
            other,
            f"Anonymous message:\n{msg}"
        )
        return

    if update.message.photo or update.message.video or update.message.sticker or update.message.voice:
        media_id = update.message.message_id

        pending_media[(uid, media_id)] = {
            "sender": uid,
            "recipient": other,
            "chat_id": update.effective_chat.id
        }

        await context.bot.send_message(
            other,
            "A media item is waiting for your approval.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "Approve",
                    callback_data=f"media_yes:{uid}:{media_id}"
                ),
                InlineKeyboardButton(
                    "Reject",
                    callback_data=f"media_no:{uid}:{media_id}"
                )
            ]])
        )


async def media_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    parts = q.data.split(":")
    action = parts[0]
    sender = int(parts[1])
    media_id = int(parts[2])

    key = (sender, media_id)
    item = pending_media.get(key)

    if not item or q.from_user.id != item["recipient"]:
        await q.edit_message_text("This approval is no longer available.")
        return

    if action == "media_yes":
        try:
            await context.bot.copy_message(
                chat_id=item["recipient"],
                from_chat_id=item["chat_id"],
                message_id=media_id
            )
            await context.bot.send_message(
                sender, "Recipient approved your media."
            )
            await q.edit_message_text("Media approved.")
        except Exception:
            await q.edit_message_text("Could not deliver media.")
    else:
        await context.bot.send_message(
            sender, "Recipient declined your media."
        )
        await q.edit_message_text("Media declined.")

    pending_media.pop(key, None)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "/start - Start\n"
        "/register YourName - Register\n"
        "/request - Request supervised connection\n"
        "/stop - End chat\n"
        "/report reason - Report current partner\n"
        "/help - Help"
    )


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("register", register))
    app.add_handler(CommandHandler("request", request_chat))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("help", help_command))

    app.add_handler(
        CallbackQueryHandler(admin_callback, pattern=r"^(approve|decline):")
    )
    app.add_handler(
        CallbackQueryHandler(rating_callback, pattern=r"^rate:")
    )
    app.add_handler(
        CallbackQueryHandler(media_callback, pattern=r"^media_(yes|no):")
    )

    app.add_handler(
        MessageHandler(
            (filters.TEXT & ~filters.COMMAND) | filters.PHOTO |
            filters.VIDEO | filters.Sticker.ALL | filters.VOICE,
            message_handler
        )
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        webhook_url=os.environ["RENDER_EXTERNAL_URL"]
    )


if __name__ == "__main__":
    main()
