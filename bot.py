
import os
import sqlite3
import logging
import time

from telegram import (
    Update,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 775680088

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

db = sqlite3.connect("users.db", check_same_thread=False)

db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT,
    gender TEXT,
    registered INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1,
    premium INTEGER DEFAULT 0,
    blocked INTEGER DEFAULT 0
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id INTEGER,
    reason TEXT,
    created_at INTEGER
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    rating TEXT,
    created_at INTEGER
)
""")

db.commit()

pending = {}
last_message = {}


def is_admin(user_id):
    return user_id == ADMIN_ID


def get_user(user_id):
    return db.execute(
        "SELECT * FROM users WHERE user_id = ?",
        (user_id,)
    ).fetchone()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if get_user(user.id):
        await update.message.reply_text(
            "Welcome back to MixoChat!\n"
            "Use /profile to view your profile.\n"
            "Use /help to see commands."
        )
        return

    db.execute(
        "INSERT INTO users (user_id) VALUES (?)",
        (user.id,)
    )
    db.commit()

    pending[user.id] = "name"

    await update.message.reply_text(
        "Welcome to MixoChat!\n\n"
        "Choose an anonymous display name:"
    )


async def registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    message = update.message.text.strip()

    if user_id not in pending:
        return

    if pending[user_id] == "name":
        if len(message) < 3 or len(message) > 20:
            await update.message.reply_text(
                "Name must be 3–20 characters."
            )
            return

        db.execute(
            "UPDATE users SET display_name = ? WHERE user_id = ?",
            (message, user_id)
        )
        db.commit()

        pending[user_id] = "gender"

        await update.message.reply_text(
            "Choose a private profile setting:",
            reply_markup=ReplyKeyboardMarkup(
                [["Male", "Female", "Prefer not to say"]],
                resize_keyboard=True,
                one_time_keyboard=True
            )
        )

    elif pending[user_id] == "gender":
        choices = ["Male", "Female", "Prefer not to say"]

        if message not in choices:
            await update.message.reply_text(
                "Please choose an option from the keyboard."
            )
            return

        db.execute(
            """UPDATE users
               SET gender = ?, registered = 1
               WHERE user_id = ?""",
            (message, user_id)
        )
        db.commit()

        pending.pop(user_id, None)

        await update.message.reply_text(
            "Registration complete!\n"
            "Your profile is ready.\n\n"
            "Use /help for commands.",
            reply_markup=ReplyKeyboardRemove()
        )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    data = get_user(user_id)

    if not data or not data[3]:
        await update.message.reply_text("Please register using /start.")
        return

    await update.message.reply_text(
        f"Your MixoChat Profile\n\n"
        f"Display name: {data[1]}\n"
        f"Registration: Complete\n"
        f"Premium: {'Active' if data[5] else 'Free'}"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "MixoChat Commands\n\n"
        "/start - Register\n"
        "/profile - View profile\n"
        "/stop - Pause your account\n"
        "/resume - Resume your account\n"
        "/report - Report a problem\n"
        "/like - Submit a positive rating\n"
        "/dislike - Submit a negative rating\n"
        "/premium - Premium information"
    )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    db.execute(
        "UPDATE users SET active = 0 WHERE user_id = ?",
        (user_id,)
    )
    db.commit()

    pending.pop(user_id, None)

    await update.message.reply_text("Your account is paused.")


async def resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    db.execute(
        "UPDATE users SET active = 1 WHERE user_id = ?",
        (user_id,)
    )
    db.commit()

    await update.message.reply_text("Your account is active again.")


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    reason = " ".join(context.args).strip()

    if not reason:
        await update.message.reply_text(
            "Please write a reason.\nExample: /report spam"
        )
        return

    db.execute(
        "INSERT INTO reports (reporter_id, reason, created_at) VALUES (?, ?, ?)",
        (user_id, reason[:300], int(time.time()))
    )
    db.commit()

    await context.bot.send_message(
        chat_id=ADMIN_ID,
        text=f"New MixoChat report\nUser ID: {user_id}\nReason: {reason[:300]}"
    )

    await update.message.reply_text(
        "Your report has been submitted to the admin."
    )


async def rate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    rating = update.message.text.split("@")[0].replace("/", "")

    db.execute(
        "INSERT INTO ratings (user_id, rating, created_at) VALUES (?, ?, ?)",
        (user_id, rating, int(time.time()))
    )
    db.commit()

    await update.message.reply_text("Thanks for your feedback!")


async def premium(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "MixoChat Premium\n\n"
        "Premium features are coming soon!\n"
        "No payment is being collected currently."
    )


async def admin_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    reports = db.execute(
        "SELECT reporter_id, reason, created_at FROM reports ORDER BY id DESC LIMIT 10"
    ).fetchall()

    if not reports:
        await update.message.reply_text("No reports found.")
        return

    for item in reports:
        await update.message.reply_text(
            f"Reporter: {item[0]}\nReason: {item[1]}"
        )


async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    total = db.execute(
        "SELECT COUNT(*) FROM users"
    ).fetchone()[0]

    active = db.execute(
        "SELECT COUNT(*) FROM users WHERE active = 1"
    ).fetchone()[0]

    await update.message.reply_text(
        f"MixoChat Statistics\n\nTotal users: {total}\nActive accounts: {active}"
    )


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if user_id in pending:
        await registration(update, context)
        return

    data = get_user(user_id)

    if not data or data[3] != 1:
        return

    if data[6]:
        return

    now = time.time()

    if now - last_message.get(user_id, 0) < 2:
        await update.message.reply_text(
            "Please slow down and avoid spam."
        )
        return

    last_message[user_id] = now

    await update.message.reply_text(
        "This is a moderated community bot. "
        "Use the community group to participate."
    )


async def media_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Media sharing is currently disabled. "
        "Please use the moderated community rules."
    )


async def main_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Bot error: %s", context.error)


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("resume", resume))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("premium", premium))

    app.add_handler(CommandHandler("like", rate))
    app.add_handler(CommandHandler("dislike", rate))

    app.add_handler(CommandHandler("admin_reports", admin_reports))
    app.add_handler(CommandHandler("admin_stats", admin_stats))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler)
    )

    app.add_handler(
        MessageHandler(filters.ALL & ~filters.TEXT, media_handler)
    )

    app.add_error_handler(main_error)

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        webhook_url=os.environ["RENDER_EXTERNAL_URL"]
    )


if __name__ == "__main__":
    main()
