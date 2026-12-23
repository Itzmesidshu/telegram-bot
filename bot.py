
import os
import sqlite3
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

TOKEN = os.environ["BOT_TOKEN"]

# Database
db = sqlite3.connect("users.db", check_same_thread=False)

db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    name TEXT,
    gender TEXT,
    registered INTEGER DEFAULT 0
)
""")
db.commit()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user

    db.execute("""
    INSERT OR IGNORE INTO users (user_id, name)
    VALUES (?, ?)
    """, (user.id, user.first_name))

    db.commit()

    keyboard = [["Male", "Female", "Other"]]

    await update.message.reply_text(
        "Welcome! ❤️\n\nLet's complete your registration.\nSelect your gender:",
        reply_markup=ReplyKeyboardMarkup(
            keyboard,
            resize_keyboard=True,
            one_time_keyboard=True
        )
    )


async def registration(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user
    gender = update.message.text

    if gender not in ["Male", "Female", "Other"]:
        return

    db.execute("""
    UPDATE users
    SET gender = ?, registered = 1
    WHERE user_id = ?
    """, (gender, user.id))

    db.commit()

    await update.message.reply_text(
        "Registration successful! ✅\n\n"
        "Your profile is ready.\n"
        "Your gender will remain private."
    )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user

    data = db.execute(
        "SELECT name, gender, registered FROM users WHERE user_id = ?",
        (user.id,)
    ).fetchone()

    if not data or not data[2]:
        await update.message.reply_text(
            "Please complete registration using /start."
        )
        return

    await update.message.reply_text(
        f"Your Profile ❤️\n\nName: {data[0]}\nGender: {data[1]}"
    )


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_text(
        "Your session has been stopped."
    )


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
