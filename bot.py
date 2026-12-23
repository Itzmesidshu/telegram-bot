
import os
import sqlite3
import logging
import asyncio

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ChatMemberHandler,
    ContextTypes,
    filters,
)

# ---------------- CONFIG ----------------

TOKEN = os.environ["BOT_TOKEN"]
COMMUNITY_ID = int(os.environ["COMMUNITY_ID"])
COMMUNITY_JOIN_URL = os.environ["COMMUNITY_JOIN_URL"]
ADMIN_ID = 775680088

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

db = sqlite3.connect("mixochat.db", check_same_thread=False)
db.row_factory = sqlite3.Row

lock = asyncio.Lock()

# ---------------- DATABASE ----------------

db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS queue (
    user_id INTEGER PRIMARY KEY,
    joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chats (
    chat_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user1 INTEGER NOT NULL,
    user2 INTEGER NOT NULL,
    active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS ratings (
    chat_id INTEGER,
    from_user INTEGER,
    rating TEXT,
    UNIQUE(chat_id, from_user)
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    reporter INTEGER,
    reported INTEGER,
    reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
""")

# Clear stale searches after a bot restart.
db.execute("DELETE FROM queue")
db.execute("UPDATE chats SET active = 0 WHERE active = 1")
db.commit()


# ---------------- HELPERS ----------------

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔎 Find Match", callback_data="find")]
    ])


def searching_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Cancel Search", callback_data="cancel")]
    ])


def active_chat(user_id):
    return db.execute("""
        SELECT * FROM chats
        WHERE active = 1 AND (user1 = ? OR user2 = ?)
        ORDER BY chat_id DESC LIMIT 1
    """, (user_id, user_id)).fetchone()


def partner_of(chat, user_id):
    return chat["user2"] if chat["user1"] == user_id else chat["user1"]


async def is_member(context, user_id):
    try:
        member = await context.bot.get_chat_member(
            COMMUNITY_ID, user_id
        )
        return member.status in ("member", "administrator", "creator")
    except Exception:
        return False


async def membership_required(update, context):
    user_id = update.effective_user.id

    if await is_member(context, user_id):
        return True

    await update.effective_message.reply_text(
        "Please join our community before using the bot.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "Join Community",
                url=COMMUNITY_JOIN_URL
            )],
            [InlineKeyboardButton(
                "Check Membership",
                callback_data="check"
            )]
        ])
    )
    return False


async def finish_chat(context, chat, message):
    chat_id = chat["chat_id"]
    user1 = chat["user1"]
    user2 = chat["user2"]

    db.execute(
        "UPDATE chats SET active = 0 WHERE chat_id = ?",
        (chat_id,)
    )
    db.commit()

    rating_keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("👍 Like", callback_data=f"rate:like:{chat_id}"),
        InlineKeyboardButton("👎 Dislike", callback_data=f"rate:dislike:{chat_id}")
    ]])

    for uid in (user1, user2):
        try:
            await context.bot.send_message(
                uid,
                message,
                reply_markup=rating_keyboard
            )
        except Exception:
            pass


# ---------------- START ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await membership_required(update, context):
        return

    uid = update.effective_user.id

    db.execute(
        "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
        (uid,)
    )
    db.commit()

    await update.message.reply_text(
        "Welcome!\n\n"
        "Tap Find Match to connect with another available community member.\n\n"
        "Use /stop to end a search or chat.\n"
        "Use /report followed by a reason to report a problem.",
        reply_markup=main_keyboard()
    )


# ---------------- FIND MATCH ----------------

async def find_match(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    uid = query.from_user.id

    if not await is_member(context, uid):
        await query.message.reply_text(
            "Please join the community first.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(
                    "Join Community",
                    url=COMMUNITY_JOIN_URL
                )]
            ])
        )
        return

    async with lock:
        if active_chat(uid):
            await query.message.reply_text(
                "You are already connected. Use /stop to end the chat."
            )
            return

        db.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
            (uid,)
        )

        db.execute("DELETE FROM queue WHERE user_id = ?", (uid,))

        candidates = db.execute("""
            SELECT user_id FROM queue
            WHERE user_id != ?
            ORDER BY joined_at ASC
        """, (uid,)).fetchall()

        partner = None

        for candidate in candidates:
            other = candidate["user_id"]

            if active_chat(other):
                db.execute(
                    "DELETE FROM queue WHERE user_id = ?", (other,)
                )
                continue

            if not await is_member(context, other):
                db.execute(
                    "DELETE FROM queue WHERE user_id = ?", (other,)
                )
                continue

            partner = other
            break

        if partner is None:
            db.execute(
                "INSERT OR IGNORE INTO queue(user_id) VALUES(?)",
                (uid,)
            )
            db.commit()

            await query.message.reply_text(
                "🔎 Searching for a member...\n"
                "You will be connected automatically when someone is available.",
                reply_markup=searching_keyboard()
            )
            return

        db.execute("DELETE FROM queue WHERE user_id IN (?, ?)", (uid, partner))

        cursor = db.execute("""
            INSERT INTO chats(user1, user2, active)
            VALUES(?, ?, 1)
        """, (uid, partner))

        db.commit()

        await context.bot.send_message(
            uid,
            "✅ Connected! You can start chatting now.\n"
            "Use /stop to end the chat."
        )

        await context.bot.send_message(
            partner,
            "✅ Connected! You can start chatting now.\n"
            "Use /stop to end the chat."
        )


# ---------------- CANCEL SEARCH ----------------

async def cancel_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    uid = query.from_user.id

    db.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
    db.commit()

    await query.message.reply_text(
        "Search cancelled.",
        reply_markup=main_keyboard()
    )


# ---------------- STOP ----------------

async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    async with lock:
        db.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
        db.commit()

        chat = active_chat(uid)

        if not chat:
            await update.message.reply_text(
                "Search stopped.",
                reply_markup=main_keyboard()
            )
            return

        await finish_chat(
            context,
            chat,
            "The chat has ended. Please rate your experience."
        )


# ---------------- REPORT ----------------

async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    reason = " ".join(context.args).strip()

    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text(
            "You are not in an active chat."
        )
        return

    if not reason:
        await update.message.reply_text(
            "Please provide a reason.\nExample: /report inappropriate messages"
        )
        return

    other = partner_of(chat, uid)

    db.execute("""
        INSERT INTO reports(chat_id, reporter, reported, reason)
        VALUES(?, ?, ?, ?)
    """, (chat["chat_id"], uid, other, reason))
    db.commit()

    try:
        await context.bot.send_message(
            ADMIN_ID,
            "⚠️ New report\n"
            f"Chat ID: {chat['chat_id']}\n"
            f"Reporter ID: {uid}\n"
            f"Reported user ID: {other}\n"
            f"Reason: {reason}"
        )
    except Exception:
        pass

    await finish_chat(
        context,
        chat,
        "The chat has ended after your report. Thank you for helping keep the community safe."
    )


# ---------------- RATINGS ----------------

async def rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        _, value, chat_id = query.data.split(":")
        chat_id = int(chat_id)
    except (ValueError, TypeError):
        return

    uid = query.from_user.id

    chat = db.execute(
        "SELECT * FROM chats WHERE chat_id = ?",
        (chat_id,)
    ).fetchone()

    if not chat or uid not in (chat["user1"], chat["user2"]):
        return

    db.execute("""
        INSERT OR IGNORE INTO ratings(chat_id, from_user, rating)
        VALUES(?, ?, ?)
    """, (chat_id, uid, value))
    db.commit()

    await query.edit_message_text("Thank you for your feedback!")


# ---------------- MEMBERSHIP CHECK ----------------

async def check_membership(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if await is_member(context, query.from_user.id):
        await query.message.reply_text(
            "Membership verified. Tap Find Match to begin.",
            reply_markup=main_keyboard()
        )
    else:
        await query.message.reply_text(
            "Membership not found. Please join the community first."
        )


async def membership_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    result = update.chat_member

    if not result or result.chat.id != COMMUNITY_ID:
        return

    status = result.new_chat_member.status
    uid = result.new_chat_member.user.id

    if status in ("left", "kicked"):
        db.execute("DELETE FROM queue WHERE user_id = ?", (uid,))
        db.commit()

        chat = active_chat(uid)
        if chat:
            await finish_chat(
                context,
                chat,
                "The chat has ended because a participant is no longer a community member."
            )


# ---------------- MESSAGE RELAY ----------------

async def relay_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text(
            "You are not connected. Tap Find Match to start searching.",
            reply_markup=main_keyboard()
        )
        return

    if not await is_member(context, uid):
        await finish_chat(
            context,
            chat,
            "The chat has ended because a participant is no longer a community member."
        )
        return

    other = partner_of(chat, uid)

    if not await is_member(context, other):
        await finish_chat(
            context,
            chat,
            "The chat has ended because a participant is no longer a community member."
        )
        return

    try:
        await context.bot.send_message(
            other,
            update.message.text
        )
    except Exception:
        await update.message.reply_text(
            "Message could not be delivered."
        )


# ---------------- MAIN ----------------

def main():
    app = (
        Application.builder()
        .token(TOKEN)
        .concurrent_updates(False)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("find", start))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("report", report))

    app.add_handler(CallbackQueryHandler(find_match, pattern="^find$"))
    app.add_handler(CallbackQueryHandler(cancel_search, pattern="^cancel$"))
    app.add_handler(CallbackQueryHandler(check_membership, pattern="^check$"))
    app.add_handler(CallbackQueryHandler(rating, pattern="^rate:"))

    app.add_handler(
        ChatMemberHandler(membership_update, ChatMemberHandler.CHAT_MEMBER)
    )

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, relay_message)
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        url_path="telegram",
        webhook_url=(
            f"{os.environ['RENDER_EXTERNAL_URL'].rstrip('/')}/telegram"
        ),
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":
    main()

