
import os
import re
import time
import uuid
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
    ChatMemberHandler,
    ContextTypes,
    filters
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
db.execute("PRAGMA foreign_keys = ON")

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
    reported_id INTEGER,
    reason TEXT,
    created_at INTEGER
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender INTEGER,
    recipient INTEGER,
    status TEXT DEFAULT 'pending',
    created_at INTEGER
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    user1 INTEGER,
    user2 INTEGER,
    active INTEGER DEFAULT 1,
    created_at INTEGER
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT,
    rater INTEGER,
    rated INTEGER,
    rating TEXT,
    created_at INTEGER,
    UNIQUE(chat_id, rater)
)
""")

db.commit()

# Active sessions in memory
sessions = {}


def get_user(uid):
    return db.execute(
        "SELECT * FROM users WHERE user_id=?",
        (uid,)
    ).fetchone()


def get_active_chat(uid):
    return sessions.get(uid)


async def check_membership(bot, uid):
    try:
        member = await bot.get_chat_member(
            chat_id=COMMUNITY_ID,
            user_id=uid
        )
        return member.status in (
            "member", "administrator", "creator"
        )
    except Exception:
        logger.exception("Membership check failed")
        return False


async def access_required(update, context):
    uid = update.effective_user.id

    if not await check_membership(context.bot, uid):
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "Join Community",
                url=COMMUNITY_JOIN_URL
            )],
            [InlineKeyboardButton(
                "Check Membership",
                callback_data="check_membership"
            )]
        ])

        await update.effective_message.reply_text(
            "Join MixoChat Community to use the bot.",
            reply_markup=keyboard
        )
        return False

    return True


async def check_button(update, context):
    q = update.callback_query
    await q.answer()

    if await check_membership(context.bot, q.from_user.id):
        await q.edit_message_text(
            "Membership verified! Send /start."
        )
    else:
        await q.answer(
            "Please join the community first.",
            show_alert=True
        )


async def start(update, context):
    uid = update.effective_user.id

    if not await access_required(update, context):
        return

    db.execute(
        "INSERT OR IGNORE INTO users(user_id, joined_at) VALUES(?, ?)",
        (uid, int(time.time()))
    )
    db.commit()

    user = get_user(uid)

    if not user[2]:
        await update.message.reply_text(
            "Welcome to MixoChat!\n\n"
            "Register:\n/register YourName"
        )
        return

    await update.message.reply_text(
        "Welcome to MixoChat!\n\n"
        "/connect USER_ID - Request a connection\n"
        "/stop - End chat\n"
        "/report reason - Report partner\n"
        "/profile - View profile\n"
        "/help - Commands"
    )


async def register(update, context):
    if not await access_required(update, context):
        return

    uid = update.effective_user.id
    name = " ".join(context.args).strip()

    if not re.fullmatch(r"[A-Za-z0-9_ ]{3,20}", name):
        await update.message.reply_text(
            "Use /register YourName\n"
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
        "Registration successful!"
    )


async def profile(update, context):
    if not await access_required(update, context):
        return

    user = get_user(update.effective_user.id)

    if not user or not user[2]:
        await update.message.reply_text(
            "Register first using /register YourName"
        )
        return

    await update.message.reply_text(
        f"Your profile\nDisplay name: {user[1]}"
    )


async def connect(update, context):
    if not await access_required(update, context):
        return

    uid = update.effective_user.id

    if not get_user(uid) or not get_user(uid)[2]:
        await update.message.reply_text(
            "Please register first."
        )
        return

    if get_active_chat(uid):
        await update.message.reply_text(
            "You already have an active chat. Use /stop."
        )
        return

    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text(
            "Use /connect USER_ID"
        )
        return

    target = int(context.args[0])

    if target == uid:
        await update.message.reply_text(
            "You cannot connect to yourself."
        )
        return

    target_user = get_user(target)

    if not target_user or not target_user[2]:
        await update.message.reply_text(
            "This user is not registered."
        )
        return

    if not await check_membership(context.bot, target):
        await update.message.reply_text(
            "This user is not currently a community member."
        )
        return

    if get_active_chat(target):
        await update.message.reply_text(
            "This user is already in a chat."
        )
        return

    existing = db.execute(
        "SELECT id FROM requests WHERE sender=? "
        "AND recipient=? AND status IN ('pending','approved')",
        (uid, target)
    ).fetchone()

    if existing:
        await update.message.reply_text(
            "You already have a pending request."
        )
        return

    cur = db.execute(
        "INSERT INTO requests(sender, recipient, created_at) "
        "VALUES(?,?,?)",
        (uid, target, int(time.time()))
    )
    request_id = cur.lastrowid
    db.commit()

    sender_name = get_user(uid)[1] or "Member"

    await context.bot.send_message(
        ADMIN_ID,
        f"Connection request #{request_id}\n"
        f"From: {uid} ({sender_name})\n"
        f"To: {target}",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "Approve",
                callback_data=f"approve:{request_id}"
            ),
            InlineKeyboardButton(
                "Decline",
                callback_data=f"decline:{request_id}"
            )
        ]])
    )

    await update.message.reply_text(
        "Your connection request has been sent for admin review."
    )


async def request_callback(update, context):
    q = update.callback_query
    await q.answer()

    if q.from_user.id != ADMIN_ID:
        await q.answer("Admin only.", show_alert=True)
        return

    action, request_id = q.data.split(":")
    request_id = int(request_id)

    row = db.execute(
        "SELECT sender, recipient, status FROM requests WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row or row[2] != "pending":
        await q.edit_message_text("Request is no longer pending.")
        return

    sender, recipient, status = row

    if action == "decline":
        db.execute(
            "UPDATE requests SET status='declined' WHERE id=?",
            (request_id,)
        )
        db.commit()

        await context.bot.send_message(
            sender, "Your connection request was declined."
        )
        await q.edit_message_text("Request declined.")
        return

    if not await check_membership(context.bot, sender):
        await q.edit_message_text("Sender is no longer a member.")
        return

    if not await check_membership(context.bot, recipient):
        await q.edit_message_text("Recipient is no longer a member.")
        return

    db.execute(
        "UPDATE requests SET status='approved' WHERE id=?",
        (request_id,)
    )
    db.commit()

    await context.bot.send_message(
        recipient,
        "A community member wants to connect with you.\n"
        "Do you agree?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "Accept",
                callback_data=f"accept:{request_id}"
            ),
            InlineKeyboardButton(
                "Decline",
                callback_data=f"reject:{request_id}"
            )
        ]])
    )

    await context.bot.send_message(
        sender,
        "Admin approved your request. Waiting for recipient consent."
    )

    await q.edit_message_text("Approved. Recipient consent requested.")


async def consent_callback(update, context):
    q = update.callback_query
    await q.answer()

    action, request_id = q.data.split(":")
    request_id = int(request_id)

    row = db.execute(
        "SELECT sender, recipient, status FROM requests WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row or row[2] != "approved":
        await q.edit_message_text("Request is no longer available.")
        return

    sender, recipient, status = row

    if q.from_user.id != recipient:
        await q.answer("This request is not for you.", show_alert=True)
        return

    if action == "reject":
        db.execute(
            "UPDATE requests SET status='rejected' WHERE id=?",
            (request_id,)
        )
        db.commit()

        await context.bot.send_message(
            sender, "Recipient declined the connection."
        )
        await q.edit_message_text("Connection declined.")
        return

    if not await check_membership(context.bot, sender):
        await q.edit_message_text("Sender is no longer a member.")
        return

    if get_active_chat(sender) or get_active_chat(recipient):
        await q.edit_message_text("One user is already in a chat.")
        return

    chat_id = uuid.uuid4().hex

    db.execute(
        "INSERT INTO chats(id,user1,user2,created_at) VALUES(?,?,?,?)",
        (chat_id, sender, recipient, int(time.time()))
    )
    db.execute(
        "UPDATE requests SET status='connected' WHERE id=?",
        (request_id,)
    )
    db.commit()

    sessions[sender] = {
        "partner": recipient,
        "chat_id": chat_id
    }
    sessions[recipient] = {
        "partner": sender,
        "chat_id": chat_id
    }

    await context.bot.send_message(
        sender,
        "Connection accepted! You are now connected anonymously.\n"
        "Use /stop to end the chat."
    )
    await context.bot.send_message(
        recipient,
        "Connection accepted! You are now connected anonymously.\n"
        "Use /stop to end the chat."
    )

    await q.edit_message_text("Connection started.")


async def stop(update, context):
    if not await access_required(update, context):
        return

    uid = update.effective_user.id
    session = get_active_chat(uid)

    if not session:
        await update.message.reply_text("You have no active chat.")
        return

    other = session["partner"]
    chat_id = session["chat_id"]

    sessions.pop(uid, None)
    sessions.pop(other, None)

    db.execute(
        "UPDATE chats SET active=0 WHERE id=?",
        (chat_id,)
    )
    db.commit()

    await update.message.reply_text(
        "Chat ended. Please rate your experience:",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "👍 Like",
                callback_data=f"rate:{chat_id}:like"
            ),
            InlineKeyboardButton(
                "👎 Dislike",
                callback_data=f"rate:{chat_id}:dislike"
            )
        ]])
    )

    try:
        await context.bot.send_message(
            other,
            "Your chat has ended. Please rate your experience:",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "👍 Like",
                    callback_data=f"rate:{chat_id}:like"
                ),
                InlineKeyboardButton(
                    "👎 Dislike",
                    callback_data=f"rate:{chat_id}:dislike"
                )
            ]])
        )
    except Exception:
        logger.exception("Could not notify chat partner")


async def rating_callback(update, context):
    q = update.callback_query
    await q.answer()

    _, chat_id, rating = q.data.split(":")

    if rating not in ("like", "dislike"):
        return

    row = db.execute(
        "SELECT user1,user2 FROM chats WHERE id=? AND active=0",
        (chat_id,)
    ).fetchone()

    if not row or q.from_user.id not in row:
        await q.edit_message_text("Rating unavailable.")
        return

    other = row[1] if row[0] == q.from_user.id else row[0]

    try:
        db.execute(
            "INSERT INTO ratings(chat_id,rater,rated,rating,created_at) "
            "VALUES(?,?,?,?,?)",
            (chat_id, q.from_user.id, other, rating, int(time.time()))
        )
        db.commit()
    except sqlite3.IntegrityError:
        await q.edit_message_text("You have already rated this chat.")
        return

    await q.edit_message_text("Thank you for your feedback!")


async def report(update, context):
    if not await access_required(update, context):
        return

    uid = update.effective_user.id
    session = get_active_chat(uid)

    if not session:
        await update.message.reply_text(
            "You need an active chat to report a partner."
        )
        return

    reason = " ".join(context.args).strip()

    if not reason:
        await update.message.reply_text(
            "Use /report followed by your reason."
        )
        return

    other = session["partner"]

    db.execute(
        "INSERT INTO reports(reporter_id,reported_id,reason,created_at) "
        "VALUES(?,?,?,?)",
        (uid, other, reason[:500], int(time.time()))
    )
    db.commit()

    await context.bot.send_message(
        ADMIN_ID,
        "New partner report\n"
        f"Reported user ID: {other}\n"
        f"Reporter ID: {uid}\n"
        f"Reason: {reason[:500]}"
    )

    await update.message.reply_text(
        "Your report has been sent privately to the admin."
    )


async def text_handler(update, context):
    uid = update.effective_user.id

    if not await check_membership(context.bot, uid):
        await update.message.reply_text(
            "Please join the community to use MixoChat."
        )
        return

    session = get_active_chat(uid)

    if not session:
        await update.message.reply_text(
            "No active chat. Use /connect USER_ID."
        )
        return

    msg = update.message.text.strip()

    if not msg or len(msg) > 500:
        await update.message.reply_text(
            "Message limit: 500 characters."
        )
        return

    other = session["partner"]

    if not await check_membership(context.bot, other):
        sessions.pop(uid, None)
        sessions.pop(other, None)
        await update.message.reply_text(
            "Your partner is no longer a community member."
        )
        return

    try:
        await context.bot.send_message(
            other,
            f"Anonymous message:\n{msg}"
        )
    except Exception:
        await update.message.reply_text(
            "Message could not be delivered."
        )
        logger.exception("Message delivery failed")


async def admin_reports(update, context):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Not authorized.")
        return

    rows = db.execute(
        "SELECT id,reporter_id,reported_id,reason,created_at "
        "FROM reports ORDER BY id DESC LIMIT 10"
    ).fetchall()

    if not rows:
        await update.message.reply_text("No reports.")
        return

    for row in rows:
        await update.message.reply_text(
            f"Report #{row[0]}\n"
            f"Reporter: {row[1]}\n"
            f"Reported: {row[2]}\n"
            f"Reason: {row[3]}\n"
            f"Time: {time.ctime(row[4])}"
        )


async def help_command(update, context):
    if not await access_required(update, context):
        return

    await update.message.reply_text(
        "MixoChat Commands\n\n"
        "/start - Start\n"
        "/register YourName - Register\n"
        "/connect USER_ID - Request connection\n"
        "/stop - End chat\n"
        "/report reason - Report partner\n"
        "/profile - Profile\n"
        "/help - Help"
    )


async def membership_update(update, context):
    change = update.chat_member

    if not change:
        return

    status = change.new_chat_member.status
    uid = change.new_chat_member.user.id

    if status in ("left", "kicked"):
        session = get_active_chat(uid)

        if session:
            other = session["partner"]
            sessions.pop(uid, None)
            sessions.pop(other, None)

            db.execute(
                "UPDATE chats SET active=0 WHERE id=?",
                (session["chat_id"],)
            )
            db.commit()

            try:
                await context.bot.send_message(
                    other,
                    "Chat ended because your partner left the community."
                )
            except Exception:
                logger.exception("Partner notification failed")


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("register", register))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("connect", connect))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin_reports", admin_reports))

    app.add_handler(
        CallbackQueryHandler(
            check_button,
            pattern="^check_membership$"
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            request_callback,
            pattern=r"^(approve|decline):"
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            consent_callback,
            pattern=r"^(accept|reject):"
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            rating_callback,
            pattern=r"^rate:"
        )
    )

    app.add_handler(
        ChatMemberHandler(
            membership_update,
            ChatMemberHandler.CHAT_MEMBER
        )
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            text_handler
        )
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        webhook_url=os.environ["RENDER_EXTERNAL_URL"]
    )


if __name__ == "__main__":
    main()
