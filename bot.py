import os
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from pymongo import MongoClient
from datetime import datetime, timedelta
from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask
from threading import Thread

# --- KEEP ALIVE ---
app = Flask('')

@app.route('/')
def home():
    return "Bot is running!"

def run_web():
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    Thread(target=run_web).start()

# --- CONFIG ---
BOT_TOKEN = os.getenv('BOT_TOKEN')
MONGO_URI = os.getenv('MONGO_URI')
ADMIN_ID = int(os.getenv('ADMIN_ID'))
UPI_ID = os.getenv('UPI_ID')
CONTACT_USERNAME = os.getenv('CONTACT_USERNAME')

bot = telebot.TeleBot(BOT_TOKEN)
client = MongoClient(MONGO_URI)

db = client['sub_management']
channels_col = db['channels']
users_col = db['users']

# --- START ---
@bot.message_handler(commands=['start'])
def start_handler(message):
    user_id = message.from_user.id
    text = message.text.split()

    if len(text) > 1:
        try:
            ch_id = int(text[1])
            ch_data = channels_col.find_one({"channel_id": ch_id})

            if ch_data:
                markup = InlineKeyboardMarkup()

                for p_time, p_price in ch_data['plans'].items():
                    label = f"{p_time} Min" if int(p_time) < 60 else f"{int(p_time)//1440} Days"
                    markup.add(InlineKeyboardButton(
                        f"💳 {label} - ₹{p_price}",
                        callback_data=f"select_{ch_id}_{p_time}"
                    ))

                markup.add(InlineKeyboardButton(
                    "📞 Contact Admin",
                    url=f"https://t.me/{CONTACT_USERNAME}"
                ))

                bot.send_message(
                    message.chat.id,
                    f"Welcome!\n\nYou are joining: *{ch_data['name']}*\n\nSelect a plan:",
                    reply_markup=markup,
                    parse_mode="Markdown"
                )
                return
        except:
            pass

    if user_id == ADMIN_ID:
        bot.send_message(message.chat.id, "✅ Admin Panel\n\n/add - Add Channel\n/channels - Manage")
    else:
        bot.send_message(message.chat.id, "Use invite link to join channels.")

# --- CHANNEL MANAGEMENT ---
@bot.message_handler(commands=['channels'], func=lambda m: m.from_user.id == ADMIN_ID)
def list_channels(message):
    markup = InlineKeyboardMarkup()
    cursor = channels_col.find({"admin_id": ADMIN_ID})

    count = 0
    for ch in cursor:
        markup.add(InlineKeyboardButton(
            ch['name'],
            callback_data=f"manage_{ch['channel_id']}"
        ))
        count += 1

    markup.add(InlineKeyboardButton("➕ Add New", callback_data="add_new"))

    bot.send_message(
        ADMIN_ID,
        "Your Channels:" if count else "No channels yet:",
        reply_markup=markup
    )

@bot.message_handler(commands=['add'], func=lambda m: m.from_user.id == ADMIN_ID)
def add_channel_start(message):
    msg = bot.send_message(ADMIN_ID, "Forward a message from your channel.")
    bot.register_next_step_handler(msg, get_plans)

@bot.callback_query_handler(func=lambda call: call.data == "add_new")
def cb_add_new(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(ADMIN_ID, "Forward a message from your channel.")
    bot.register_next_step_handler(msg, get_plans)

def get_plans(message):
    if message.forward_from_chat:
        ch_id = message.forward_from_chat.id
        ch_name = message.forward_from_chat.title

        msg = bot.send_message(
            ADMIN_ID,
            f"Channel: *{ch_name}*\n\nEnter plans:\n`1440:99, 43200:199`",
            parse_mode="Markdown"
        )
        bot.register_next_step_handler(msg, finalize_channel, ch_id, ch_name)
    else:
        bot.send_message(ADMIN_ID, "❌ Forward message only.")

def finalize_channel(message, ch_id, ch_name):
    try:
        plans_dict = {}
        for p in message.text.split(','):
            t, pr = p.strip().split(':')
            plans_dict[t] = pr

        channels_col.update_one(
            {"channel_id": ch_id},
            {"$set": {
                "name": ch_name,
                "plans": plans_dict,
                "admin_id": ADMIN_ID
            }},
            upsert=True
        )

        bot_username = bot.get_me().username
        bot.send_message(
            ADMIN_ID,
            f"✅ Done!\n\nLink:\nhttps://t.me/{bot_username}?start={ch_id}"
        )
    except:
        bot.send_message(ADMIN_ID, "❌ Invalid format.")

# --- PAYMENT FLOW ---
@bot.callback_query_handler(func=lambda call: call.data.startswith('select_'))
def user_pays(call):
    _, ch_id, mins = call.data.split('_')
    ch_data = channels_col.find_one({"channel_id": int(ch_id)})
    price = ch_data['plans'][mins]

    qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data=upi://pay?pa={UPI_ID}%26am={price}%26cu=INR"

    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("✅ I Have Paid", callback_data=f"paid_{ch_id}_{mins}"))
    markup.add(InlineKeyboardButton("📞 Contact Admin", url=f"https://t.me/{CONTACT_USERNAME}"))

    caption = f"""
Plan: {mins} Minutes
Price: ₹{price} / 1 USDT

💳 Payment Methods:

🔹 UPI: `{UPI_ID}`

🔹 USDT (ERC20 ONLY):
`0xb15c6b413a37b62203cda2809f779b455a06a54e`

💰 USDT Price: 1 USDT

⚠️ Important:
• Send exact amount
• Use ERC20 network only
• After payment, send screenshot or TXID to admin

Then click 'I Have Paid'
"""

    bot.send_photo(call.message.chat.id, qr_url, caption=caption, reply_markup=markup, parse_mode="Markdown")

@bot.callback_query_handler(func=lambda call: call.data.startswith('paid_'))
def admin_notify(call):
    _, ch_id, mins = call.data.split('_')
    user = call.from_user
    ch_data = channels_col.find_one({"channel_id": int(ch_id)})
    price = ch_data['plans'][mins]

    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("✅ Approve", callback_data=f"app_{user.id}_{ch_id}_{mins}"))
    markup.add(InlineKeyboardButton("❌ Reject", callback_data=f"rej_{user.id}"))

    bot.send_message(
        ADMIN_ID,
        f"User: {user.first_name}\nChannel: {ch_data['name']}\nPlan: {mins}\nPrice: ₹{price}",
        reply_markup=markup
    )

    bot.send_message(call.message.chat.id, "Waiting for approval...")

# --- APPROVAL ---
@bot.callback_query_handler(func=lambda call: call.data.startswith('app_'))
def approve_now(call):
    _, u_id, ch_id, mins = call.data.split('_')
    u_id, ch_id, mins = int(u_id), int(ch_id), int(mins)

    expiry = datetime.now() + timedelta(minutes=mins)

    link = bot.create_chat_invite_link(
        ch_id,
        member_limit=1,
        expire_date=int(expiry.timestamp())
    )

    users_col.update_one(
        {"user_id": u_id, "channel_id": ch_id},
        {"$set": {"expiry": expiry.timestamp()}},
        upsert=True
    )

    bot.send_message(u_id, f"Join Link:\n{link.invite_link}")
    bot.edit_message_text("Approved", call.message.chat.id, call.message.message_id)

# --- AUTO KICK ---
def kick_expired_users():
    now = datetime.now().timestamp()
    expired = users_col.find({"expiry": {"$lte": now}})

    for user in expired:
        try:
            bot.ban_chat_member(user['channel_id'], user['user_id'])
            bot.unban_chat_member(user['channel_id'], user['user_id'])
            users_col.delete_one({"_id": user['_id']})
        except:
            pass

# --- RUN ---
if __name__ == '__main__':
    keep_alive()

    scheduler = BackgroundScheduler()
    scheduler.add_job(kick_expired_users, 'interval', minutes=1)
    scheduler.start()

    bot.remove_webhook()
    print("Bot running...")
    bot.infinity_polling()
