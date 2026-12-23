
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
    ContextTypes
)

# CONFIG
TOKEN = os.environ["BOT_TOKEN"]
COMMUNITY_ID = int(os.environ["COMMUNITY_ID"])
COMMUNITY_JOIN_URL = os.environ["COMMUNITY_JOIN_URL"]

ADMIN_ID = 775680088

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# DATABASE
db = sqlite3.connect("mixochat.db", check_same_thread=False)

db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT,
    registered INTEGER DEFAULT 0,
    joined_at INTEGER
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


def get_user(uid):
    return db.execute(
        "SELECT * FROM users WHERE user_id=?",
        (uid,)
    ).fetchone()


async def check_membership(bot, uid):
    try:
        member = await bot.get_chat_member(
            chat_id=COMMUNITY_ID,
            user_id=uid
        )

        return member.status in (
            "member",
            "administrator",
            "creator"
        )

    except Exception:
        logger.exception("Membership verification failed")
        return False


async def access_required(update, context):
    uid = update.effective_user.id

    if not await check_membership(context.bot, uid):
        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "Join MixoChat Community",
                    url=COMMUNITY_JOIN_URL
                )
            ],
            [
                InlineKeyboardButton(
                    "Check Membership",
                    callback_data="check_membership"
                )
            ]
        ])

        await update.effective_message.reply_text(
            "Welcome to MixoChat!\n\n"
            "Bot use karne ke liye pehle hamari "
            "community join karein.",
            reply_markup=keyboard
        )
        return False

    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    if not await access_required(update, context):
        return

    if not get_user(uid):
        db.execute(
            "INSERT INTO users(user_id, joined_at) VALUES(?, ?)",
            (uid, int(time.time()))
        )
        db.commit()

    user = get_user(uid)

    if not user[2]:
        await update.message.reply_text(
            "Welcome to MixoChat!\n\n"
            "Register using:\n"
            "/register YourName"
        )
        return

    await update.message.reply_text(
        "Welcome back to MixoChat!\n\n"
        "/profile - Your profile\n"
        "/report - Report a problem\n"
        "/help - Commands"
    )


async def check_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data != "check_membership":
        return

    if await check_membership(context.bot, query.from_user.id):
        await query.edit_message_text(
            "Membership verified!\nUse /start to continue."
        )
    else:
        await query.answer(
            "Please join the community first.",
            show_alert=True
        )


async def register(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    uid = update.effective_user.id
    name = " ".join(context.args).strip()

    if not re.fullmatch(r"[A-Za-z0-9_ ]{3,20}", name):
        await update.message.reply_text(
            "Use this format:\n/register YourName\n\n"
            "Name: 3–20 letters, numbers or underscores."
        )
        return

    db.execute(
        "INSERT OR IGNORE INTO users(user_id, joined_at) VALUES(?, ?)",
        (uid, int(time.time()))
    )

    db.execute(
        "UPDATE users SET display_name=?, registered=1 WHERE user_id=?",
        (name, uid)
    )

    db.commit()

    await update.message.reply_text(
        "Registration successful!\n"
        "Welcome to MixoChat."
    )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    user = get_user(update.effective_user.id)

    if not user or not user[2]:
        await update.message.reply_text(
            "Please register first using /register YourName"
        )
        return

    await update.message.reply_text(
        f"Your MixoChat Profile\n\n"
        f"Display Name: {user[1]}\n"
        f"Status: Community Member"
    )


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    uid = update.effective_user.id
    reason = " ".join(context.args).strip()

    if not reason:
        await update.message.reply_text(
            "Use:\n/report Your complaint"
        )
        return

    reason = reason[:500]

    db.execute(
        "INSERT INTO reports(reporter_id, reason, created_at) "
        "VALUES(?, ?, ?)",
        (uid, reason, int(time.time()))
    )
    db.commit()

    try:
        await context.bot.send_message(
            ADMIN_ID,
            "New MixoChat Report\n\n"
            f"Reporter ID: {uid}\n"
            f"Reason: {reason}"
        )
    except Exception:
        logger.exception("Could not send admin report")
        await update.message.reply_text(
            "Report saved, but admin notification failed."
        )
        return

    await update.message.reply_text(
        "Your report has been sent privately to the admin."
    )


async def admin_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Not authorized.")
        return

    rows = db.execute(
        "SELECT id, reporter_id, reason, created_at "
        "FROM reports ORDER BY id DESC LIMIT 10"
    ).fetchall()

    if not rows:
        await update.message.reply_text("No reports found.")
        return

    for row in rows:
        await update.message.reply_text(
            f"Report #{row[0]}\n"
            f"Reporter: {row[1]}\n"
            f"Reason: {row[2]}\n"
            f"Time: {time.ctime(row[3])}"
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    await update.message.reply_text(
        "MixoChat Commands\n\n"
        "/start - Start bot\n"
        "/register YourName - Register\n"
        "/profile - View profile\n"
        "/report reason - Submit report\n"
        "/help - Help"
    )


async def membership_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    member_update = update.chat_member

    if not member_update:
        return

    new_status = member_update.new_chat_member.status
    uid = member_update.new_chat_member.user.id

    if new_status in ("left", "kicked"):
        logger.info("User %s left the community", uid)


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("register", register))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin_reports", admin_reports))

    app.add_handler(
        __import__(
            "telegram.ext", fromlist=["CallbackQueryHandler"]
        ).CallbackQueryHandler(
            check_button,
            pattern="^check_membership$"
        )
    )

    app.add_handler(
        __import__(
            "telegram.ext", fromlist=["ChatMemberHandler"]
        ).ChatMemberHandler(
            membership_update,
            __import__(
                "telegram.ext", fromlist=["ChatMemberHandler"]
            ).ChatMemberHandler.CHAT_MEMBER
        )
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        webhook_url=os.environ["RENDER_EXTERNAL_URL"]
    )


if __name__ == "__main__":
    main()
