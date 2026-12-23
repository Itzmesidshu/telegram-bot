
import os
import sqlite3
import logging
from datetime import datetime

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

# ---------------- CONFIG ----------------

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 775680088
COMMUNITY_ID = int(os.environ["COMMUNITY_ID"])
COMMUNITY_JOIN_URL = os.environ["COMMUNITY_JOIN_URL"]
RENDER_URL = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

# Fresh database, separate from the old users.db
db = sqlite3.connect("mixochat.db", check_same_thread=False)
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL,
    registered INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender INTEGER NOT NULL,
    recipient INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user1 INTEGER NOT NULL,
    user2 INTEGER NOT NULL,
    active INTEGER DEFAULT 1,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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


# ---------------- HELPERS ----------------

async def is_member(user_id, context):
    try:
        member = await context.bot.get_chat_member(
            COMMUNITY_ID, user_id
        )
        return member.status in ("member", "administrator", "creator") or (
            member.status == "restricted" and member.is_member
        )
    except Exception:
        return False


async def access_required(update, context):
    user_id = update.effective_user.id

    if await is_member(user_id, context):
        return True

    keyboard = [
        [InlineKeyboardButton(
            "Join Community",
            url=COMMUNITY_JOIN_URL
        )],
        [InlineKeyboardButton(
            "Check Membership",
            callback_data="check_membership"
        )]
    ]

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(
            "Community join karne ke baad dobara try karo.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    else:
        await update.effective_message.reply_text(
            "MixoChat use karne ke liye pehle community join karo.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    return False


def get_user(user_id):
    return db.execute(
        "SELECT * FROM users WHERE user_id=? AND registered=1",
        (user_id,)
    ).fetchone()


def active_chat(user_id):
    return db.execute("""
        SELECT * FROM chats
        WHERE active=1 AND (user1=? OR user2=?)
        ORDER BY id DESC LIMIT 1
    """, (user_id, user_id)).fetchone()


def other_user(chat, user_id):
    return chat["user2"] if chat["user1"] == user_id else chat["user1"]


def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Find Members", callback_data="members")],
        [InlineKeyboardButton("My Profile", callback_data="profile")],
        [InlineKeyboardButton("Help", callback_data="help")]
    ])


# ---------------- START ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    await update.message.reply_text(
        "Welcome to MixoChat!\n\n"
        "Pehle apna profile register karo:\n"
        "/register YourName",
        reply_markup=main_keyboard()
    )


# ---------------- REGISTER ----------------

async def register(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    if not context.args:
        await update.message.reply_text(
            "Use: /register YourName"
        )
        return

    name = " ".join(context.args).strip()

    if len(name) > 30:
        await update.message.reply_text(
            "Name maximum 30 characters ka hona chahiye."
        )
        return

    user_id = update.effective_user.id

    db.execute("""
        INSERT INTO users(user_id, display_name, registered)
        VALUES(?,?,1)
        ON CONFLICT(user_id)
        DO UPDATE SET display_name=excluded.display_name,
                      registered=1
    """, (user_id, name))
    db.commit()

    await update.message.reply_text(
        f"Profile registered: {name}",
        reply_markup=main_keyboard()
    )


# ---------------- PROFILE ----------------

async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    user = get_user(update.effective_user.id)

    if not user:
        await update.effective_message.reply_text(
            "Pehle /register YourName karo."
        )
        return

    await update.effective_message.reply_text(
        f"Your profile\nName: {user['display_name']}"
    )


# ---------------- MEMBERS ----------------

async def members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await access_required(update, context):
        return

    user_id = update.effective_user.id

    if not get_user(user_id):
        await update.effective_message.reply_text(
            "Pehle /register YourName karo."
        )
        return

    if active_chat(user_id):
        await update.effective_message.reply_text(
            "Tumhari ek chat already active hai. Pehle /stop karo."
        )
        return

    rows = db.execute("""
        SELECT user_id, display_name
        FROM users
        WHERE registered=1 AND user_id != ?
        ORDER BY display_name
        LIMIT 30
    """, (user_id,)).fetchall()

    if not rows:
        await update.effective_message.reply_text(
            "Abhi koi registered member nahi hai."
        )
        return

    keyboard = [
        [InlineKeyboardButton(
            row["display_name"],
            callback_data=f"choose:{row['user_id']}"
        )]
        for row in rows
    ]

    await update.effective_message.reply_text(
        "Connection request ke liye member select karo:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# ---------------- CALLBACKS ----------------

async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user_id = q.from_user.id
    data = q.data

    if data == "check_membership":
        if await is_member(user_id, context):
            await q.answer("Membership verified!")
            await q.message.reply_text(
                "Welcome to MixoChat!",
                reply_markup=main_keyboard()
            )
        else:
            await q.answer("Pehle community join karo.", show_alert=True)
        return

    if not await access_required(update, context):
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
            "/register YourName - Register profile\n"
            "/members - Browse members\n"
            "/stop - End active chat\n"
            "/report reason - Report current chat partner"
        )
        return

    # Select a member
    if data.startswith("choose:"):
        await q.answer()
        target_id = int(data.split(":")[1])

        if target_id == user_id or not get_user(target_id):
            await q.message.reply_text("Member available nahi hai.")
            return

        if active_chat(user_id):
            await q.message.reply_text("Pehle apni current chat end karo.")
            return

        if active_chat(target_id):
            await q.message.reply_text("Ye member abhi busy hai.")
            return

        pending = db.execute("""
            SELECT id FROM requests
            WHERE sender=? AND recipient=? AND status IN
            ('pending_admin','pending_recipient')
        """, (user_id, target_id)).fetchone()

        if pending:
            await q.message.reply_text("Request already pending hai.")
            return

        cur = db.execute("""
            INSERT INTO requests(sender, recipient, status, created_at)
            VALUES(?,?,'pending_admin',?)
        """, (user_id, target_id, datetime.utcnow().isoformat()))
        db.commit()

        request_id = cur.lastrowid
        sender = get_user(user_id)
        recipient = get_user(target_id)

        keyboard = [[
            InlineKeyboardButton("Approve", callback_data=f"approve:{request_id}"),
            InlineKeyboardButton("Decline", callback_data=f"decline:{request_id}")
        ]]

        await context.bot.send_message(
            ADMIN_ID,
            f"New connection request\n"
            f"From: {sender['display_name']}\n"
            f"To: {recipient['display_name']}\n"
            f"Request: {request_id}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

        await q.message.reply_text(
            "Request admin approval ke liye bhej di gayi hai."
        )
        return

    # Admin approval
    if data.startswith(("approve:", "decline:")):
        await q.answer()

        if user_id != ADMIN_ID:
            await q.answer("Only admin can do this.", show_alert=True)
            return

        action, request_id = data.split(":")
        request_id = int(request_id)

        req = db.execute(
            "SELECT * FROM requests WHERE id=?",
            (request_id,)
        ).fetchone()

        if not req or req["status"] != "pending_admin":
            await q.message.reply_text("Request expired.")
            return

        if action == "decline":
            db.execute(
                "UPDATE requests SET status='declined' WHERE id=?",
                (request_id,)
            )
            db.commit()
            await context.bot.send_message(
                req["sender"], "Admin ne connection request decline kar di."
            )
            await q.edit_message_text("Request declined.")
            return

        db.execute(
            "UPDATE requests SET status='pending_recipient' WHERE id=?",
            (request_id,)
        )
        db.commit()

        sender = get_user(req["sender"])
        keyboard = [[
            InlineKeyboardButton("Accept", callback_data=f"accept:{request_id}"),
            InlineKeyboardButton("Reject", callback_data=f"reject:{request_id}")
        ]]

        try:
            await context.bot.send_message(
                req["recipient"],
                f"{sender['display_name']} wants to connect with you.\n"
                "Do you accept this connection?",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            await context.bot.send_message(
                req["sender"], "Admin approved. Recipient ki permission ka wait karo."
            )
            await q.edit_message_text("Approved. Recipient consent requested.")
        except Exception:
            db.execute(
                "UPDATE requests SET status='unavailable' WHERE id=?",
                (request_id,)
            )
            db.commit()
            await q.edit_message_text("Recipient ko message nahi bhej paye.")

        return

    # Recipient consent
    if data.startswith(("accept:", "reject:")):
        await q.answer()

        action, request_id = data.split(":")
        request_id = int(request_id)

        req = db.execute(
            "SELECT * FROM requests WHERE id=?",
            (request_id,)
        ).fetchone()

        if not req or req["recipient"] != user_id:
            await q.answer("This request is not for you.", show_alert=True)
            return

        if req["status"] != "pending_recipient":
            await q.message.reply_text("Request expired.")
            return

        if action == "reject":
            db.execute(
                "UPDATE requests SET status='rejected' WHERE id=?",
                (request_id,)
            )
            db.commit()
            await context.bot.send_message(
                req["sender"], "Recipient ne request accept nahi ki."
            )
            await q.edit_message_text("Request rejected.")
            return

        if active_chat(req["sender"]) or active_chat(req["recipient"]):
            db.execute(
                "UPDATE requests SET status='unavailable' WHERE id=?",
                (request_id,)
            )
            db.commit()
            await q.edit_message_text("One member is currently busy.")
            return

        cur = db.execute("""
            INSERT INTO chats(user1,user2,active,created_at)
            VALUES(?,?,1,?)
        """, (
            req["sender"],
            req["recipient"],
            datetime.utcnow().isoformat()
        ))

        db.execute(
            "UPDATE requests SET status='accepted' WHERE id=?",
            (request_id,)
        )
        db.commit()

        await q.edit_message_text("Connection accepted!")

        for uid in (req["sender"], req["recipient"]):
            await context.bot.send_message(
                uid,
                "Your connection is active!\n"
                "Messages are text-only. Use /stop to end the chat."
            )
        return

    # Ratings
    if data.startswith("rate:"):
        await q.answer()
        _, chat_id, rating = data.split(":")
        chat_id = int(chat_id)

        chat = db.execute(
            "SELECT * FROM chats WHERE id=?",
            (chat_id,)
        ).fetchone()

        if not chat or user_id not in (chat["user1"], chat["user2"]):
            await q.answer("Invalid rating.", show_alert=True)
            return

        rated = other_user(chat, user_id)

        try:
            db.execute("""
                INSERT INTO ratings(chat_id,rater,rated,rating)
                VALUES(?,?,?,?)
            """, (chat_id, user_id, rated, rating))
            db.commit()
            await q.edit_message_text("Thanks for your feedback!")
        except sqlite3.IntegrityError:
            await q.answer("You already rated this chat.")
        return


# ---------------- TEXT CHAT ----------------

async def chat_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not await access_required(update, context):
        return

    if not get_user(user_id):
        await update.message.reply_text(
            "Pehle /register YourName karo."
        )
        return

    chat = active_chat(user_id)

    if not chat:
        await update.message.reply_text(
            "Abhi koi active chat nahi hai. /members use karo."
        )
        return

    recipient = other_user(chat, user_id)

    if not await is_member(recipient, context):
        await update.message.reply_text(
            "Connection end ho gayi. Member community mein available nahi hai."
        )
        db.execute(
            "UPDATE chats SET active=0 WHERE id=?",
            (chat["id"],)
        )
        db.commit()
        return

    try:
        await context.bot.send_message(
            recipient,
            f"Message:\n{update.message.text}"
        )
    except Exception:
        await update.message.reply_text(
            "Message deliver nahi hua. Chat end ho sakti hai."
        )


# ---------------- STOP + RATING ----------------

async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat = active_chat(user_id)

    if not chat:
        await update.message.reply_text("Koi active chat nahi hai.")
        return

    db.execute(
        "UPDATE chats SET active=0 WHERE id=?",
        (chat["id"],)
    )
    db.commit()

    for uid in (chat["user1"], chat["user2"]):
        keyboard = [[
            InlineKeyboardButton(
                "👍 Like",
                callback_data=f"rate:{chat['id']}:like"
            ),
            InlineKeyboardButton(
                "👎 Dislike",
                callback_data=f"rate:{chat['id']}:dislike"
            )
        ]]

        await context.bot.send_message(
            uid,
            "Chat ended. Please rate your experience:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )


# ---------------- REPORT ----------------

async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat = active_chat(user_id)

    if not chat:
        await update.message.reply_text(
            "Report karne ke liye active chat zaroori hai."
        )
        return

    reason = " ".join(context.args).strip() if context.args else "No reason provided"
    reported_id = other_user(chat, user_id)

    db.execute("""
        INSERT INTO reports(reporter_id,reported_id,reason,created_at)
        VALUES(?,?,?,?)
    """, (
        user_id,
        reported_id,
        reason,
        datetime.utcnow().isoformat()
    ))
    db.commit()

    await update.message.reply_text(
        "Report submit ho gayi. Admin review karega."
    )

    await context.bot.send_message(
        ADMIN_ID,
        f"New report\n"
        f"Reporter ID: {user_id}\n"
        f"Reported ID: {reported_id}\n"
        f"Reason: {reason}"
    )


async def admin_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Admin only.")
        return

    rows = db.execute(
        "SELECT * FROM reports ORDER BY id DESC LIMIT 20"
    ).fetchall()

    if not rows:
        await update.message.reply_text("No reports.")
        return

    for row in rows:
        await update.message.reply_text(
            f"Report #{row['id']}\n"
            f"Reporter: {row['reporter_id']}\n"
            f"Reported: {row['reported_id']}\n"
            f"Reason: {row['reason']}"
        )


# ---------------- MEMBERSHIP UPDATE ----------------

async def membership_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    member_update = update.chat_member

    if not member_update or member_update.chat.id != COMMUNITY_ID:
        return

    status = member_update.new_chat_member.status
    user_id = member_update.new_chat_member.user.id

    if status in ("left", "kicked"):
        chat = active_chat(user_id)

        if chat:
            db.execute(
                "UPDATE chats SET active=0 WHERE id=?",
                (chat["id"],)
            )
            db.commit()

            partner = other_user(chat, user_id)
            await context.bot.send_message(
                partner,
                "Connection ended because the other member left the community."
            )


# ---------------- HELP ----------------

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "MixoChat Commands\n\n"
        "/start - Start bot\n"
        "/register YourName - Register profile\n"
        "/members - Browse members\n"
        "/profile - View profile\n"
        "/stop - End chat\n"
        "/report reason - Report current partner\n"
        "/help - Help"
    )


# ---------------- MAIN ----------------

def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("register", register))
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
        MessageHandler(filters.TEXT & ~filters.COMMAND, chat_message)
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        url_path="telegram",
        webhook_url=f"{RENDER_URL}/telegram",
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":
    main()
