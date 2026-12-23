
import os
import sqlite3
import logging
from datetime import datetime, timezone

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

TOKEN = os.environ["BOT_TOKEN"]
COMMUNITY_ID = int(os.environ["COMMUNITY_ID"])
JOIN_URL = os.environ["COMMUNITY_JOIN_URL"]
ADMIN_ID = 775680088

logging.basicConfig(level=logging.INFO)

db = sqlite3.connect("mixochat.db", check_same_thread=False)
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    joined_at TEXT
);

CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user1 INTEGER NOT NULL,
    user2 INTEGER NOT NULL,
    active INTEGER DEFAULT 1,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter INTEGER,
    reported INTEGER,
    reason TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS ratings (
    chat_id INTEGER,
    rater INTEGER,
    rated INTEGER,
    rating TEXT,
    UNIQUE(chat_id, rater)
);
""")
db.commit()


def now():
    return datetime.now(timezone.utc).isoformat()


def register_user(uid):
    db.execute(
        "INSERT OR IGNORE INTO users VALUES (?,?)",
        (uid, now())
    )
    db.commit()


def active_chat(uid):
    return db.execute("""
        SELECT * FROM chats
        WHERE active=1 AND (user1=? OR user2=?)
        LIMIT 1
    """, (uid, uid)).fetchone()


def other_user(chat, uid):
    return chat["user2"] if chat["user1"] == uid else chat["user1"]


async def is_member(uid, context):
    try:
        member = await context.bot.get_chat_member(COMMUNITY_ID, uid)
        return member.status in ("member", "administrator", "creator") or (
            member.status == "restricted" and member.is_member
        )
    except Exception:
        return False


async def require_membership(update, context):
    uid = update.effective_user.id

    if await is_member(uid, context):
        return True

    keyboard = [
        [InlineKeyboardButton("Join Community", url=JOIN_URL)],
        [InlineKeyboardButton("Check Membership", callback_data="check")]
    ]

    await update.effective_message.reply_text(
        "Please join our community to use MixoChat.",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return False


def home_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Find Members", callback_data="members")],
        [InlineKeyboardButton("My Profile", callback_data="profile")],
        [InlineKeyboardButton("Help", callback_data="help")]
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_membership(update, context):
        return

    register_user(update.effective_user.id)

    await update.message.reply_text(
        "Welcome to MixoChat!\n\n"
        "Your anonymous profile is ready.\n"
        "No name or username registration is required.",
        reply_markup=home_keyboard()
    )


async def members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_membership(update, context):
        return

    uid = update.effective_user.id

    if not db.execute(
        "SELECT 1 FROM users WHERE user_id=?", (uid,)
    ).fetchone():
        await update.effective_message.reply_text("Please use /start first.")
        return

    if active_chat(uid):
        await update.effective_message.reply_text(
            "You already have an active chat. Use /stop first."
        )
        return

    rows = db.execute("""
        SELECT user_id FROM users
        WHERE user_id != ?
        ORDER BY joined_at DESC
        LIMIT 20
    """, (uid,)).fetchall()

    if not rows:
        await update.effective_message.reply_text(
            "No other registered members are available yet."
        )
        return

    keyboard = [
        [InlineKeyboardButton(
            f"Community Member {i + 1}",
            callback_data=f"select:{row['user_id']}"
        )]
        for i, row in enumerate(rows)
    ]

    await update.effective_message.reply_text(
        "Select a community member to send a connection invitation:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_membership(update, context):
        return

    uid = update.effective_user.id

    if db.execute(
        "SELECT 1 FROM users WHERE user_id=?", (uid,)
    ).fetchone():
        await update.effective_message.reply_text(
            "Your anonymous profile is active."
        )
    else:
        await update.effective_message.reply_text(
            "Please use /start first."
        )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text("You are not in an active chat.")
        return

    db.execute(
        "UPDATE chats SET active=0 WHERE id=?",
        (chat["id"],)
    )
    db.commit()

    for member_id in (chat["user1"], chat["user2"]):
        try:
            keyboard = [[
                InlineKeyboardButton(
                    "Like",
                    callback_data=f"rate:{chat['id']}:like"
                ),
                InlineKeyboardButton(
                    "Dislike",
                    callback_data=f"rate:{chat['id']}:dislike"
                )
            ]]

            await context.bot.send_message(
                member_id,
                "The chat has ended. Please rate your experience:",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        except Exception:
            pass


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text(
            "You must be in an active chat to submit a report."
        )
        return

    reason = " ".join(context.args) or "No reason provided"
    target = other_user(chat, uid)

    db.execute("""
        INSERT INTO reports(reporter,reported,reason,created_at)
        VALUES(?,?,?,?)
    """, (uid, target, reason, now()))
    db.commit()

    await update.message.reply_text(
        "Your report has been submitted for review."
    )

    await context.bot.send_message(
        ADMIN_ID,
        f"New community report\n"
        f"Reporter ID: {uid}\n"
        f"Reported ID: {target}\n"
        f"Reason: {reason}"
    )


async def admin_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("This command is for administrators only.")
        return

    rows = db.execute(
        "SELECT * FROM reports ORDER BY id DESC LIMIT 20"
    ).fetchall()

    if not rows:
        await update.message.reply_text("No reports found.")
        return

    for row in rows:
        await update.message.reply_text(
            f"Report #{row['id']}\n"
            f"Reporter: {row['reporter']}\n"
            f"Reported: {row['reported']}\n"
            f"Reason: {row['reason']}"
        )


async def text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    if not await require_membership(update, context):
        return

    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text(
            "You are not in an active chat. Use /members."
        )
        return

    target = other_user(chat, uid)

    if not await is_member(target, context):
        db.execute(
            "UPDATE chats SET active=0 WHERE id=?",
            (chat["id"],)
        )
        db.commit()
        await update.message.reply_text("The connection has ended.")
        return

    await context.bot.send_message(
        target,
        f"Community Member: {update.message.text}"
    )


async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    data = q.data

    if data == "check":
        if await is_member(uid, context):
            register_user(uid)
            await q.answer("Membership verified!")
            await q.message.reply_text(
                "Welcome to MixoChat!",
                reply_markup=home_keyboard()
            )
        else:
            await q.answer("Please join the community first.", show_alert=True)
        return

    if not await is_member(uid, context):
        await q.answer("Community membership required.", show_alert=True)
        return

    if data == "members":
        await q.answer()
        await members(update, context)
        return

    if data == "profile":
        await q.answer()
        await profile(update, context)
        return

    if data == "help":
        await q.answer()
        await q.message.reply_text(
            "/start - Start the bot\n"
            "/members - Browse community members\n"
            "/profile - View your profile\n"
            "/stop - End an active chat\n"
            "/report reason - Report a chat partner\n"
            "/admin_reports - Review reports"
        )
        return

    if data.startswith("select:"):
        await q.answer()
        target = int(data.split(":")[1])

        if target == uid:
            return

        if active_chat(uid) or active_chat(target):
            await q.message.reply_text("One member is currently busy.")
            return

        # This community build does not start a chat without
        # both members explicitly agreeing to connect.
        await q.message.reply_text(
            "Connection invitations are not enabled in this build."
        )
        return

    if data.startswith("rate:"):
        await q.answer()
        _, chat_id, rating = data.split(":")

        chat = db.execute(
            "SELECT * FROM chats WHERE id=?",
            (int(chat_id),)
        ).fetchone()

        if not chat or uid not in (chat["user1"], chat["user2"]):
            await q.answer("Invalid rating.", show_alert=True)
            return

        try:
            db.execute(
                "INSERT INTO ratings VALUES (?,?,?,?)",
                (int(chat_id), uid, other_user(chat, uid), rating)
            )
            db.commit()
            await q.edit_message_text("Thank you for your feedback!")
        except sqlite3.IntegrityError:
            await q.answer("You have already rated this chat.")


async def help_command(update, context):
    await update.message.reply_text(
        "MixoChat Help\n\n"
        "/start - Start\n"
        "/members - Browse members\n"
        "/profile - View profile\n"
        "/stop - End chat\n"
        "/report reason - Submit report\n"
        "/help - Help"
    )


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("members", members))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("admin_reports", admin_reports))
    app.add_handler(CommandHandler("help", help_command))

    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_message)
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        url_path="telegram",
        webhook_url=f"{os.environ['RENDER_EXTERNAL_URL'].rstrip('/')}/telegram",
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":
    main()
