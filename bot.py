
import os
import sqlite3
import logging
import asyncio

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ChatMemberHandler,
    ContextTypes,
    filters,
)

TOKEN = os.environ["BOT_TOKEN"]
COMMUNITY_ID = int(os.environ["COMMUNITY_ID"])
COMMUNITY_JOIN_URL = os.environ["COMMUNITY_JOIN_URL"]
ADMIN_ID = 775680088

logging.basicConfig(level=logging.INFO)

db = sqlite3.connect("mixochat.db", check_same_thread=False)
db.row_factory = sqlite3.Row
lock = asyncio.Lock()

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

db.execute("DELETE FROM queue")
db.execute("UPDATE chats SET active = 0 WHERE active = 1")
db.commit()


def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Find Match", callback_data="find")]
    ])


def end_keyboard(chat_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Like", callback_data=f"rate:like:{chat_id}"),
            InlineKeyboardButton("Dislike", callback_data=f"rate:dislike:{chat_id}")
        ],
        [InlineKeyboardButton("Next Match", callback_data="find")],
        [InlineKeyboardButton("Main Menu", callback_data="menu")]
    ])


def active_chat(uid):
    return db.execute("""
        SELECT * FROM chats
        WHERE active=1 AND (user1=? OR user2=?)
        LIMIT 1
    """, (uid, uid)).fetchone()


def partner_of(chat, uid):
    return chat["user2"] if chat["user1"] == uid else chat["user1"]


async def is_member(context, uid):
    try:
        member = await context.bot.get_chat_member(COMMUNITY_ID, uid)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        return False


async def finish_chat(context, chat, message):
    db.execute(
        "UPDATE chats SET active=0 WHERE chat_id=?",
        (chat["chat_id"],)
    )
    db.commit()

    for uid in (chat["user1"], chat["user2"]):
        try:
            await context.bot.send_message(
                uid,
                message,
                reply_markup=end_keyboard(chat["chat_id"])
            )
        except Exception:
            pass


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    if not await is_member(context, uid):
        await update.message.reply_text(
            "Please join the community first.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("Join Community", url=COMMUNITY_JOIN_URL)]
            ])
        )
        return

    db.execute("INSERT OR IGNORE INTO users VALUES(?)", (uid,))
    db.commit()

    await update.message.reply_text(
        "Welcome!\n\n"
        "Find Match to search for an available community member.\n"
        "/stop - End search or chat\n"
        "/report reason - Report a problem",
        reply_markup=main_keyboard()
    )


async def find_match(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id

    if not await is_member(context, uid):
        await query.message.reply_text("Community membership required.")
        return

    async with lock:
        if active_chat(uid):
            await query.message.reply_text(
                "You are already connected. Use /stop first."
            )
            return

        candidates = db.execute("""
            SELECT user_id FROM queue
            WHERE user_id != ?
            ORDER BY joined_at
        """, (uid,)).fetchall()

        partner = None

        for row in candidates:
            other = row["user_id"]

            if active_chat(other):
                db.execute("DELETE FROM queue WHERE user_id=?", (other,))
                continue

            if await is_member(context, other):
                partner = other
                break

            db.execute("DELETE FROM queue WHERE user_id=?", (other,))

        if partner is None:
            db.execute(
                "INSERT OR IGNORE INTO queue(user_id) VALUES(?)",
                (uid,)
            )
            db.commit()

            await query.message.reply_text(
                "Searching for a member...",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("Cancel Search", callback_data="cancel")]
                ])
            )
            return

        db.execute(
            "DELETE FROM queue WHERE user_id IN (?,?)",
            (uid, partner)
        )

        db.execute(
            "INSERT INTO chats(user1,user2) VALUES(?,?)",
            (uid, partner)
        )
        db.commit()

        for person in (uid, partner):
            await context.bot.send_message(
                person,
                "Connected! You can start chatting now.\n"
                "Use /stop to end the chat."
            )


async def cancel_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    db.execute(
        "DELETE FROM queue WHERE user_id=?",
        (query.from_user.id,)
    )
    db.commit()

    await query.message.reply_text(
        "Search cancelled.",
        reply_markup=main_keyboard()
    )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id

    async with lock:
        db.execute("DELETE FROM queue WHERE user_id=?", (uid,))
        db.commit()

        chat = active_chat(uid)

        if chat:
            await finish_chat(
                context,
                chat,
                "Chat ended. Rate your experience or find another match."
            )
        else:
            await update.message.reply_text(
                "Search stopped.",
                reply_markup=main_keyboard()
            )


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    reason = " ".join(context.args).strip()
    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text("No active chat.")
        return

    if not reason:
        await update.message.reply_text(
            "Example: /report inappropriate messages"
        )
        return

    other = partner_of(chat, uid)

    db.execute("""
        INSERT INTO reports(chat_id,reporter,reported,reason)
        VALUES(?,?,?,?)
    """, (chat["chat_id"], uid, other, reason))
    db.commit()

    try:
        await context.bot.send_message(
            ADMIN_ID,
            f"New report\nChat: {chat['chat_id']}\n"
            f"Reporter: {uid}\nReported: {other}\nReason: {reason}"
        )
    except Exception:
        pass

    await finish_chat(
        context,
        chat,
        "Chat ended after your report. Thank you."
    )


async def rating(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        _, value, chat_id = query.data.split(":")
        chat_id = int(chat_id)
    except ValueError:
        return

    chat = db.execute(
        "SELECT * FROM chats WHERE chat_id=?",
        (chat_id,)
    ).fetchone()

    uid = query.from_user.id

    if not chat or uid not in (chat["user1"], chat["user2"]):
        return

    db.execute("""
        INSERT OR IGNORE INTO ratings(chat_id,from_user,rating)
        VALUES(?,?,?)
    """, (chat_id, uid, value))
    db.commit()

    await query.edit_message_text("Thank you for your feedback!")


async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    await query.message.reply_text(
        "Main Menu",
        reply_markup=main_keyboard()
    )


async def relay_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    chat = active_chat(uid)

    if not chat:
        await update.message.reply_text(
            "You are not connected.",
            reply_markup=main_keyboard()
        )
        return

    other = partner_of(chat, uid)

    if not await is_member(context, uid) or not await is_member(context, other):
        await finish_chat(context, chat, "Chat ended.")
        return

    await context.bot.send_message(other, update.message.text)


async def disabled_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Media sharing is currently disabled. Text messages only."
    )


async def membership_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    result = update.chat_member

    if not result or result.chat.id != COMMUNITY_ID:
        return

    uid = result.new_chat_member.user.id
    status = result.new_chat_member.status

    if status in ("left", "kicked"):
        db.execute("DELETE FROM queue WHERE user_id=?", (uid,))
        db.commit()

        chat = active_chat(uid)
        if chat:
            await finish_chat(context, chat, "Chat ended.")


def main():
    app = (
        Application.builder()
        .token(TOKEN)
        .concurrent_updates(False)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("report", report))

    app.add_handler(CallbackQueryHandler(find_match, pattern="^find$"))
    app.add_handler(CallbackQueryHandler(cancel_search, pattern="^cancel$"))
    app.add_handler(CallbackQueryHandler(rating, pattern="^rate:"))
    app.add_handler(CallbackQueryHandler(menu, pattern="^menu$"))

    app.add_handler(
        ChatMemberHandler(
            membership_update,
            ChatMemberHandler.CHAT_MEMBER
        )
    )

    app.add_handler(
        MessageHandler(
            filters.PHOTO | filters.VIDEO | filters.Sticker.ALL |
            filters.Document.ALL,
            disabled_media
        )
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
