
import os
import sqlite3

from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

TOKEN = os.environ["BOT_TOKEN"]

db = sqlite3.connect("users.db", check_same_thread=False)

db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    name TEXT,
    age_verified INTEGER DEFAULT 0,
    gender TEXT,
    registered INTEGER DEFAULT 0
)
""")
db.commit()

# Add missing columns for existing databases
columns = [row[1] for row in db.execute("PRAGMA table_info(users)")]

if "age_verified" not in columns:
    db.execute("ALTER TABLE users ADD COLUMN age_verified INTEGER DEFAULT 0")

if "gender" not in columns:
    db.execute("ALTER TABLE users ADD COLUMN gender TEXT")

if "registered" not in columns:
    db.execute("ALTER TABLE users ADD COLUMN registered INTEGER DEFAULT 0")

db.commit()

pending = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    db.execute("""
    INSERT OR IGNORE INTO users (user_id, name)
    VALUES (?, ?)
    """, (user.id, user.first_name))
    db.commit()

    pending[user.id] = "age"

    await update.message.reply_text(
        "Welcome! ❤️\n\n"
        "Please enter your age in numbers.\n"
        "Minimum age required: 18"
    )


async def registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    message = update.message.text.strip()

    if pending.get(user_id) == "age":

        if not message.isdigit():
            await update.message.reply_text(
                "Please enter your age using numbers only."
            )
            return

        age = int(message)

        if age < 1 or age > 120:
            await update.message.reply_text(
                "Please enter a valid age."
            )
            return

        if age < 18:
            pending.pop(user_id, None)
            await update.message.reply_text(
                "Sorry, this bot is available only for users aged 18+.",
                reply_markup=ReplyKeyboardRemove()
            )
            return

        db.execute("""
        UPDATE users SET age_verified = 1 WHERE user_id = ?
        """, (user_id,))
        db.commit()

        pending[user_id] = "gender"

        await update.message.reply_text(
            "Age verification successful! ✅\n\nSelect your gender:",
            reply_markup=ReplyKeyboardMarkup(
                [["Male", "Female", "Other"]],
                resize_keyboard=True,
                one_time_keyboard=True
            )
        )
        return

    if pending.get(user_id) == "gender":

        if message not in ["Male", "Female", "Other"]:
            await update.message.reply_text(
                "Please select Male, Female or Other."
            )
            return

        db.execute("""
        UPDATE users
        SET gender = ?, registered = 1
        WHERE user_id = ?
        """, (message, user_id))
        db.commit()

        pending.pop(user_id, None)

        await update.message.reply_text(
            "Registration completed successfully! ❤️",
            reply_markup=ReplyKeyboardRemove()
        )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    data = db.execute("""
    SELECT name, age_verified, gender, registered
    FROM users WHERE user_id = ?
    """, (user_id,)).fetchone()

    if not data or not data[3]:
        await update.message.reply_text("Please register using /start.")
        return

    await update.message.reply_text(
        f"Your Profile ❤️\n\n"
        f"Name: {data[0]}\n"
        f"Age verification: Verified ✅\n"
        f"Gender: {data[2]}"
    )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pending.pop(update.effective_user.id, None)
    await update.message.reply_text("Session stopped.")


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("profile", profile))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, registration)
    )

    app.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        webhook_url=os.environ["RENDER_EXTERNAL_URL"]
    )


if __name__ == "__main__":
    main()
