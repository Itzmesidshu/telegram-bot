
import os
import re
import time
import sqlite3
import logging

from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 775680088
GROUP_ID = int(os.environ["GROUP_ID"])

logging.basicConfig(level=logging.INFO)
db = sqlite3.connect("users.db", check_same_thread=False)

db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT,
    gender TEXT,
    registered INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1,
    premium INTEGER DEFAULT 0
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
db.commit()

pending = {}
last_message = {}


def get_user(uid):
    return db.execute(
        "SELECT * FROM users WHERE user_id=?",
        (uid,)
    ).fetchone()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    if not get_user(uid):
        db.execute(
            "INSERT INTO users (user_id) VALUES (?)",
            (uid,)
        )
        db.commit()
        pending[uid] = "name"

        await update.message.reply_text(
            "Welcome to MixoChat!\nChoose an anonymous display name:"
        )
    else:
        await update.message.reply_text(
            "Welcome back!\n/profile - Profile\n/help - Commands"
        )


async def registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    msg = update.message.text.strip()

    if pending.get(uid) == "name":
        if not re.fullmatch(r"[A-Za-z0-9_ ]{3,20}", msg):
            await update.message.reply_text(
                "Use 3–20 letters, numbers or underscores."
            )
            return

        db.execute(
            "UPDATE users SET display_name=? WHERE user_id=?",
            (msg, uid)
        )
        db.commit()
        pending[uid] = "gender"

        await update.message.reply_text(
            "Choose a private profile setting:",
            reply_markup=ReplyKeyboardMarkup(
                [["Male", "Female", "Prefer not to say"]],
                resize_keyboard=True,
                one_time_keyboard=True
            )
        )

    elif pending.get(uid) == "gender":
        if msg not in ["Male", "Female", "Prefer not to say"]:
            await update.message.reply_text("Choose an available option.")
            return

        db.execute(
            "UPDATE users SET gender=?, registered=1 WHERE user_id=?",
            (msg, uid)
        )
        db.commit()
        pending.pop(uid, None)

        await update.message.reply_text(
            "Registration complete! Send a text to the community.",
            reply_markup=ReplyKeyboardRemove()
        )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid)

    if not user or not user[3]:
        await update.message.reply_text("Please use /start first.")
        return

    await update.message.reply_text(
        f"Your profile\nDisplay name: {user[1]}\n"
        f"Premium: {'Active' if user[5] else 'Free'}"
    )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    db.execute("UPDATE users SET active=0 WHERE user_id=?", (uid,))
    db.commit()
    await update.message.reply_text("Posting paused.")


async def resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    db.execute("UPDATE users SET active=1 WHERE user_id=?", (uid,))
    db.commit()
    await update.message.reply_text("Posting resumed.")


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    reason = " ".join(context.args).strip()

    if not reason:
        await update.message.reply_text("Example: /report spam")
        return

    db.execute(
        "INSERT INTO reports (reporter_id, reason, created_at) VALUES (?, ?, ?)",
        (uid, reason[:300], int(time.time()))
    )
    db.commit()

    await context.bot.send_message(
        ADMIN_ID,
        f"New report\nReporter ID: {uid}\nReason: {reason[:300]}"
    )
    await update.message.reply_text("Report sent to admin.")


async def premium(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "MixoChat Premium\nPremium profile themes and extra reactions "
        "are planned. Payments are not active yet."
    )


async def admin_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    rows = db.execute(
        "SELECT reporter_id, reason FROM reports ORDER BY id DESC LIMIT 10"
    ).fetchall()

    if not rows:
        await update.message.reply_text("No reports.")
        return

    for row in rows:
        await update.message.reply_text(
            f"Reporter: {row[0]}\nReason: {row[1]}"
        )


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    msg = update.message.text.strip()

    if uid in pending:
        await registration(update, context)
        return

    user = get_user(uid)

    if not user or not user[3]:
        await update.message.reply_text("Please register using /start.")
        return

    if not user[4]:
        await update.message.reply_text("Posting is paused. Use /resume.")
        return

    if len(msg) < 1 or len(msg) > 500:
        await update.message.reply_text("Message limit: 500 characters.")
        return

    now = time.time()
    if now - last_message.get(uid, 0) < 5:
        await update.message.reply_text("Please wait before posting again.")
        return

    if msg.count("http://") + msg.count("https://") > 0:
        await update.message.reply_text("Links are not allowed.")
        return

    last_message[uid] = now

    display_name = user[1] or "Community Member"

    try:
        await context.bot.send_message(
            chat_id=GROUP_ID,
            text=f"🗨️ {display_name}\n\n{msg}"
        )
        await update.message.reply_text("Your message was posted.")
    except Exception:
        logging.exception("Group publishing failed")
        await update.message.reply_text(
            "Could not publish. Check that the bot is an admin in the group."
        )


async def media_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Only text messages are supported.")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "/start - Register\n"
        "/profile - View profile\n"
        "/stop - Pause posting\n"
        "/resume - Resume posting\n"
        "/report reason - Report a problem\n"
        "/premium - Premium details\n"
        "/admin_reports - Admin reports"
    )


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("resume", resume))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("premium", premium))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin_reports", admin_reports))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler)
    )
    app.add_handler(
        MessageHandler(filters.ALL & ~filters.TEXT, media_handler)
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        webhook_url=os.environ["RENDER_EXTERNAL_URL"]
    )


if __name__ == "__main__":
    main()
