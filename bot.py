
import os
import sqlite3
from datetime import date, datetime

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

# Registration steps
pending = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    db.execute("""
    INSERT OR IGNORE INTO users (user_id, name)
    VALUES (?, ?)
    """, (user.id, user.first_name))
    db.commit()

    pending[user.id] = "dob"

    await update.message.reply_text(
        "Welcome! ❤️\n\n"
        "Age verification is required.\n"
        "Enter your date of birth in DD/MM/YYYY format."
    )


async def registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    message = update.message.text.strip()

    if pending.get(user_id) == "dob":

        try:
            dob = datetime.strptime(message, "%d/%m/%Y").date()

            if dob > date.today():
                raise ValueError

            age = date.today().year - dob.year
            if (date.today().month, date.today().day) < (dob.month, dob.day):
                age -= 1

        except ValueError:
            await update.message.reply_text(
                "Invalid date! Please enter DD/MM/YYYY."
            )
            return

        if age < 18:
            pending.pop(user_id, None)
            await update.message.reply_text(
                "Sorry, this bot is available only to users aged 18 or above.",
                reply_markup=ReplyKeyboardRemove()
            )
            return

        db.execute("""
        UPDATE users SET age_verified = 1 WHERE user_id = ?
        """, (user_id,))
        db.commit()

        pending[user_id] = "gender"

        keyboard = [["Male", "Female", "Other"]]

        await update.message.reply_text(
            "Age verification successful! ✅\n\nSelect your gender:",
            reply_markup=ReplyKeyboardMarkup(
                keyboard,
                resize_keyboard=True,
                one_time_keyboard=True
            )
        )
        return

    if pending.get(user_id) == "gender":

        if message not in ["Male", "Female", "Other"]:
            await update.message.reply_text("Please select a valid option.")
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
        return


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

    await update.message.reply_text(
        "Your session has been stopped."
    )


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("stop", stop))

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

