
import os
import sqlite3
import logging
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ChatMemberHandler,
    ContextTypes, filters
)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 775680088
COMMUNITY_ID = int(os.environ["COMMUNITY_ID"])
JOIN_URL = os.environ["COMMUNITY_JOIN_URL"]
BASE_URL = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")

logging.basicConfig(level=logging.INFO)

db = sqlite3.connect("mixochat.db", check_same_thread=False)
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    joined_at TEXT
);

CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender INTEGER,
    recipient INTEGER,
    status TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user1 INTEGER,
    user2 INTEGER,
    active INTEGER DEFAULT 1,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS ratings (
    chat_id INTEGER,
    rater INTEGER,
    rated INTEGER,
    rating TEXT,
    UNIQUE(chat_id, rater)
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id INTEGER,
    reported_id INTEGER,
    reason TEXT,
    created_at TEXT
);
""")
db.commit()


def label(user_id):
    row = db.execute(
        "SELECT COUNT(*) AS n FROM users WHERE user_id <= ?",
        (user_id,)
    ).fetchone()
    return f"User {row['n']}"


def get_chat(uid):
    return db.execute("""
        SELECT * FROM chats
        WHERE active=1 AND (user1=? OR user2=?)
        ORDER BY id DESC LIMIT 1
    """, (uid, uid)).fetchone()


def partner(chat, uid):
    return chat["user2"] if chat["user1"] == uid else chat["user1"]


async def is_member(uid, context):
    try:
        m = await context.bot.get_chat_member(COMMUNITY_ID, uid)
        return m.status in ("member", "administrator", "creator") or (
            m.status == "restricted" and m.is_member
        )
    except Exception:
        return False


async def gate(update, context):
    uid = update.effective_user.id

    if await is_member(uid, context):
        return True

    keyboard = [[
        InlineKeyboardButton("Join Community", url=JOIN_URL)
    ], [
        InlineKeyboardButton("Check Membership", callback_data="check")
    ]]

    msg = update.effective_message
    if msg:
        await msg.reply_text(
            "Pehle community join karo.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    return False


def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Find Members", callback_data="members")],
        [InlineKeyboardButton("My Profile", callback_data="profile")],
        [InlineKeyboardButton("Help", callback_data="help")]
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context):
        return

    uid = update.effective_user.id

    db.execute(
        "INSERT OR IGNORE INTO users(user_id,joined_at) VALUES(?,?)",
        (uid, datetime.utcnow().isoformat())
    )
    db.commit()

    await update.message.reply_text(
        "Welcome to MixoChat!\n"
        "Your anonymous profile is ready.\n"
        "No name or username registration needed.",
        reply_markup=menu()
    )


async def members(update, context):
    if not await gate(update, context):
        return

    uid = update.effective_user.id

    if not db.execute(
        "SELECT 1 FROM users WHERE user_id=?", (uid,)
    ).fetchone():
        await update.effective_message.reply_text("Pehle /start karo.")
        return

    if get_chat(uid):
        await update.effective_message.reply_text(
            "Pehle /stop karke current chat end karo."
        )
        return

    rows = db.execute(
        "SELECT user_id FROM users WHERE user_id != ? ORDER BY joined_at LIMIT 30",
        (uid,)
    ).fetchall()

    if not rows:
        await update.effective_message.reply_text(
            "Abhi koi doosra member available nahi hai."
        )
        return

    keyboard = [
        [InlineKeyboardButton(
            label(r["user_id"]),
            callback_data=f"choose:{r['user_id']}"
        )]
        for r in rows
    ]

    await update.effective_message.reply_text(
        "Member select karo:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def profile(update, context):
    uid = update.effective_user.id
    if not await gate(update, context):
        return

    if db.execute(
        "SELECT 1 FROM users WHERE user_id=?", (uid,)
    ).fetchone():
        await update.effective_message.reply_text(
            f"Your anonymous ID: {label(uid)}"
        )
    else:
        await update.effective_message.reply_text("Pehle /start karo.")


async def callbacks(update, context):
    q = update.callback_query
    uid = q.from_user.id
    data = q.data

    if data == "check":
        if await is_member(uid, context):
            await q.answer("Membership verified!")
            await start(update, context)
        else:
            await q.answer("Pehle community join karo.", show_alert=True)
        return

    if not await gate(update, context):
        await q.answer()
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
            "/start - Activate profile\n"
            "/members - Browse members\n"
            "/stop - End chat\n"
            "/report reason - Report partner\n"
            "/help - Help"
        )
        return

    if data.startswith("choose:"):
        await q.answer()
        target = int(data.split(":")[1])

        if target == uid:
            return

        if get_chat(uid) or get_chat(target):
            await q.message.reply_text("One member is currently busy.")
            return

        pending = db.execute("""
            SELECT id FROM requests
            WHERE sender=? AND recipient=?
            AND status IN ('pending_admin','pending_recipient')
        """, (uid, target)).fetchone()

        if pending:
            await q.message.reply_text("Request already pending.")
            return

        cur = db.execute("""
            INSERT INTO requests(sender,recipient,status,created_at)
            VALUES(?,?,'pending_admin',?)
        """, (uid, target, datetime.utcnow().isoformat()))
        db.commit()

        rid = cur.lastrowid
        keyboard = [[
            InlineKeyboardButton("Approve", callback_data=f"approve:{rid}"),
            InlineKeyboardButton("Decline", callback_data=f"decline:{rid}")
        ]]

        await context.bot.send_message(
            ADMIN_ID,
            f"Connection request\nFrom: {label(uid)}\nTo: {label(target)}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        await q.message.reply_text("Request admin approval ke liye bhej di.")
        return

    if data.startswith(("approve:", "decline:")):
        await q.answer()

        if uid != ADMIN_ID:
            await q.answer("Admin only.", show_alert=True)
            return

        action, rid = data.split(":")
        req = db.execute(
            "SELECT * FROM requests WHERE id=?", (int(rid),)
        ).fetchone()

        if not req or req["status"] != "pending_admin":
            await q.message.reply_text("Request expired.")
            return

        if action == "decline":
            db.execute(
                "UPDATE requests SET status='declined' WHERE id=?",
                (int(rid),)
            )
            db.commit()
            await context.bot.send_message(
                req["sender"], "Request admin ne decline kar di."
            )
            await q.edit_message_text("Declined.")
            return

        if get_chat(req["sender"]) or get_chat(req["recipient"]):
            db.execute(
                "UPDATE requests SET status='unavailable' WHERE id=?",
                (int(rid),)
            )
            db.commit()
            await q.edit_message_text("A member is busy.")
            return

        db.execute(
            "UPDATE requests SET status='pending_recipient' WHERE id=?",
            (int(rid),)
        )
        db.commit()

        keyboard = [[
            InlineKeyboardButton("Accept", callback_data=f"accept:{rid}"),
            InlineKeyboardButton("Reject", callback_data=f"reject:{rid}")
        ]]

        try:
            await context.bot.send_message(
                req["recipient"],
                f"{label(req['sender'])} wants to connect.\nAccept?",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            await context.bot.send_message(
                req["sender"], "Admin approved. Waiting for recipient consent."
            )
            await q.edit_message_text("Approved. Consent requested.")
        except Exception:
            db.execute(
                "UPDATE requests SET status='unavailable' WHERE id=?",
                (int(rid),)
            )
            db.commit()
            await q.edit_message_text("Could not contact recipient.")
        return

    if data.startswith(("accept:", "reject:")):
        await q.answer()

        action, rid = data.split(":")
        req = db.execute(
            "SELECT * FROM requests WHERE id=?", (int(rid),)
        ).fetchone()

        if not req or req["recipient"] != uid:
            await q.answer("Not your request.", show_alert=True)
            return

        if req["status"] != "pending_recipient":
            await q.message.reply_text("Request expired.")
            return

        if action == "reject":
            db.execute(
                "UPDATE requests SET status='rejected' WHERE id=?",
                (int(rid),)
            )
            db.commit()
            await context.bot.send_message(
                req["sender"], "Recipient declined the request."
            )
            await q.edit_message_text("Rejected.")
            return

        if get_chat(req["sender"]) or get_chat(req["recipient"]):
            await q.edit_message_text("A member is busy.")
            return

        cur = db.execute("""
            INSERT INTO chats(user1,user2,active,created_at)
            VALUES(?,?,1,?)
        """, (req["sender"], req["recipient"], datetime.utcnow().isoformat()))

        db.execute(
            "UPDATE requests SET status='accepted' WHERE id=?",
            (int(rid),)
        )
        db.commit()

        await q.edit_message_text("Accepted!")

        for member_id in (req["sender"], req["recipient"]):
            await context.bot.send_message(
                member_id,
                "Chat started! Text messages only.\nUse /stop to end."
            )
        return

    if data.startswith("rate:"):
        await q.answer()
        _, cid, rating = data.split(":")
        chat = db.execute(
            "SELECT * FROM chats WHERE id=?", (int(cid),)
        ).fetchone()

        if not chat or uid not in (chat["user1"], chat["user2"]):
            await q.answer("Invalid rating.", show_alert=True)
            return

        try:
            db.execute(
                "INSERT INTO ratings VALUES(?,?,?,?)",
                (int(cid), uid, partner(chat, uid), rating)
            )
            db.commit()
            await q.edit_message_text("Thanks for rating!")
        except sqlite3.IntegrityError:
            await q.answer("Already rated.")
        return


async def text_message(update, context):
    uid = update.effective_user.id

    if not await gate(update, context):
        return

    if not db.execute(
        "SELECT 1 FROM users WHERE user_id=?", (uid,)
    ).fetchone():
        await update.message.reply_text("Pehle /start karo.")
        return

    chat = get_chat(uid)

    if not chat:
        await update.message.reply_text("No active chat. Use /members.")
        return

    target = partner(chat, uid)

    if not await is_member(target, context):
        db.execute("UPDATE chats SET active=0 WHERE id=?", (chat["id"],))
        db.commit()
        await update.message.reply_text("Connection ended.")
        return

    try:
        await context.bot.send_message(
            target,
            f"{label(uid)}: {update.message.text}"
        )
    except Exception:
        await update.message.reply_text("Message delivery failed.")


async def stop(update, context):
    uid = update.effective_user.id
    chat = get_chat(uid)

    if not chat:
        await update.message.reply_text("No active chat.")
        return

    db.execute("UPDATE chats SET active=0 WHERE id=?", (chat["id"],))
    db.commit()

    for member_id in (chat["user1"], chat["user2"]):
        keyboard = [[
            InlineKeyboardButton("Like", callback_data=f"rate:{chat['id']}:like"),
            InlineKeyboardButton("Dislike", callback_data=f"rate:{chat['id']}:dislike")
        ]]
        try:
            await context.bot.send_message(
                member_id,
                "Chat ended. Rate your experience:",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        except Exception:
            pass


async def report(update, context):
    uid = update.effective_user.id
    chat = get_chat(uid)

    if not chat:
        await update.message.reply_text("No active chat to report.")
        return

    target = partner(chat, uid)
    reason = " ".join(context.args) or "No reason provided"

    db.execute("""
        INSERT INTO reports(reporter_id,reported_id,reason,created_at)
        VALUES(?,?,?,?)
    """, (uid, target, reason, datetime.utcnow().isoformat()))
    db.commit()

    await update.message.reply_text("Report sent for admin review.")

    await context.bot.send_message(
        ADMIN_ID,
        f"Report received\nReporter: {label(uid)}\n"
        f"Reported: {label(target)}\nReason: {reason}"
    )


async def admin_reports(update, context):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Admin only.")
        return

    rows = db.execute(
        "SELECT * FROM reports ORDER BY id DESC LIMIT 20"
    ).fetchall()

    if not rows:
        await update.message.reply_text("No reports.")
        return

    for r in rows:
        await update.message.reply_text(
            f"Report #{r['id']}\n"
            f"Reporter: {label(r['reporter_id'])}\n"
            f"Reported: {label(r['reported_id'])}\n"
            f"Reason: {r['reason']}"
        )


async def membership_update(update, context):
    change = update.chat_member
    if not change or change.chat.id != COMMUNITY_ID:
        return

    if change.new_chat_member.status in ("left", "kicked"):
        uid = change.new_chat_member.user.id
        chat = get_chat(uid)

        if chat:
            db.execute(
                "UPDATE chats SET active=0 WHERE id=?", (chat["id"],)
            )
            db.commit()
            try:
                await context.bot.send_message(
                    partner(chat, uid),
                    "Connection ended because the other member left."
                )
            except Exception:
                pass


async def help_command(update, context):
    await update.message.reply_text(
        "/start - Start\n"
        "/members - Find members\n"
        "/profile - Anonymous profile\n"
        "/stop - End chat\n"
        "/report reason - Report partner\n"
        "/admin_reports - Admin reports\n"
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
        ChatMemberHandler(membership_update, ChatMemberHandler.CHAT_MEMBER)
    )
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_message)
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        url_path="telegram",
        webhook_url=f"{BASE_URL}/telegram",
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":
    main()
