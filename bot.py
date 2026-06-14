import os
import json
import logging
import time
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from telegram.error import TelegramError

# ─── تنظیمات ───────────────────────────────────────────────────────────────
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8798931644:AAFZuN72MAdBvviAvUlbw51dQ8LZSlDOmDM")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "2075320502"))
BOT_USERNAME = os.environ.get("BOT_USERNAME", "STAFootball_bot")

STORAGE_FILE = "storage.json"
MIN_INTERVAL = 5 * 60  # ۵ دقیقه به ثانیه

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ─── ساختار storage.json ────────────────────────────────────────────────────
# {
#   "channels": ["@ch1", "@ch2"],          ← کانال‌های عضویت اجباری
#   "pending": {"user_id": "file_key"},    ← کاربرانی که منتظر تأیید عضویتن
#   "file_xxx": {                          ← اطلاعات فایل
#     "type": "video",
#     "file_id": "...",
#     "caption": "...",
#     "downloads": [                       ← لیست دریافت‌ها
#       {"user_id": 123, "username": "ali", "first_name": "Ali", "time": 1718000000},
#     ]
#   }
# }

def load_storage() -> dict:
    if os.path.exists(STORAGE_FILE):
        with open(STORAGE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"channels": [], "pending": {}}

def save_storage(data: dict):
    with open(STORAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def get_channels(storage: dict) -> list:
    return storage.get("channels", [])

# ─── چک عضویت کانال‌ها ────────────────────────────────────────────────────
async def check_membership(bot, user_id: int, channels: list) -> list:
    """برمی‌گردونه لیست کانال‌هایی که کاربر عضو نیست"""
    not_joined = []
    for ch in channels:
        try:
            member = await bot.get_chat_member(ch, user_id)
            if member.status in ("left", "kicked", "banned"):
                not_joined.append(ch)
        except TelegramError:
            not_joined.append(ch)
    return not_joined

def build_join_keyboard(not_joined: list, file_key: str) -> InlineKeyboardMarkup:
    """کیبورد با دکمه‌های عضویت + دکمه تأیید"""
    buttons = []
    for ch in not_joined:
        name = ch if ch.startswith("@") else ch
        buttons.append([InlineKeyboardButton(f"📢 عضویت در {name}", url=f"https://t.me/{ch.lstrip('@')}")])
    buttons.append([InlineKeyboardButton("✅ عضو شدم، بده!", callback_data=f"check_{file_key}")])
    return InlineKeyboardMarkup(buttons)

# ─── ثبت دریافت ────────────────────────────────────────────────────────────
def record_download(storage: dict, file_key: str, user: object) -> bool:
    """
    ثبت دریافت. True برمی‌گردونه اگه باید فایل فرستاده بشه.
    اگه همین کاربر کمتر از ۵ دقیقه پیش گرفته → False (نفرست)
    """
    item = storage.get(file_key, {})
    downloads = item.get("downloads", [])
    now = time.time()

    # چک آخرین دریافت این کاربر
    user_downloads = [d for d in downloads if d["user_id"] == user.id]
    if user_downloads:
        last_time = max(d["time"] for d in user_downloads)
        if now - last_time < MIN_INTERVAL:
            return False  # خیلی زود است

    # ثبت دریافت جدید
    downloads.append({
        "user_id": user.id,
        "username": user.username or "",
        "first_name": user.first_name or "",
        "time": now,
        "time_str": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M"),
    })
    item["downloads"] = downloads
    storage[file_key] = item
    save_storage(storage)
    return True

# ─── /start ────────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    user = update.effective_user

    if args:
        file_key = args[0]
        storage = load_storage()

        if file_key not in storage or "type" not in storage[file_key]:
            await update.message.reply_text("❌ این لینک منقضی شده یا وجود ندارد.")
            return

        channels = get_channels(storage)

        if channels:
            not_joined = await check_membership(context.bot, user.id, channels)
            if not_joined:
                # ذخیره pending
                storage.setdefault("pending", {})[str(user.id)] = file_key
                save_storage(storage)
                kb = build_join_keyboard(not_joined, file_key)
                await update.message.reply_text(
                    "⚠️ برای دریافت فایل، لطفاً اول توی کانال‌های زیر عضو شو:\n"
                    "بعد از عضویت دکمه ✅ رو بزن.",
                    reply_markup=kb,
                )
                return

        # عضو هست یا کانالی وجود نداره → بفرست
        await deliver_file(update, context, storage, file_key, user)

    else:
        if user.id == ADMIN_ID:
            await update.message.reply_text(
                "👋 سلام ادمین!\n\n"
                "📤 فایل یا متن بفرست → لینک می‌گیری\n\n"
                "دستورات:\n"
                "/list — لیست فایل‌ها\n"
                "/channels — مدیریت کانال‌های عضویت اجباری\n"
                "/stats <file_key> — آمار دریافت فایل\n"
                "/delete <file_key> — حذف فایل"
            )
        else:
            await update.message.reply_text(
                "👋 سلام!\n"
                "اگه لینکی داری، ازش استفاده کن."
            )

# ─── تأیید عضویت (callback) ────────────────────────────────────────────────
async def check_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    data = query.data  # check_file_xxx

    file_key = data[len("check_"):]
    storage = load_storage()

    if file_key not in storage or "type" not in storage[file_key]:
        await query.edit_message_text("❌ این لینک منقضی شده.")
        return

    channels = get_channels(storage)
    not_joined = await check_membership(context.bot, user.id, channels)

    if not_joined:
        kb = build_join_keyboard(not_joined, file_key)
        await query.edit_message_text(
            "❌ هنوز عضو همه کانال‌ها نشدی!\nدوباره عضو شو و بعد بزن ✅",
            reply_markup=kb,
        )
        return

    # عضو شده → ارسال فایل
    await query.edit_message_text("✅ تأیید شد! داره فرستاده می‌شه...")
    await deliver_file(update, context, storage, file_key, user, via_callback=True)

# ─── ارسال فایل به کاربر ───────────────────────────────────────────────────
async def deliver_file(update, context, storage, file_key, user, via_callback=False):
    chat_id = update.effective_chat.id
    item = storage[file_key]
    caption = item.get("caption", "")
    file_id = item.get("file_id")
    t = item.get("type")

    should_send = record_download(storage, file_key, user)

    try:
        if t == "video":
            await context.bot.send_video(chat_id=chat_id, video=file_id, caption=caption)
        elif t == "photo":
            await context.bot.send_photo(chat_id=chat_id, photo=file_id, caption=caption)
        elif t == "document":
            await context.bot.send_document(chat_id=chat_id, document=file_id, caption=caption)
        elif t == "audio":
            await context.bot.send_audio(chat_id=chat_id, audio=file_id, caption=caption)
        elif t == "voice":
            await context.bot.send_voice(chat_id=chat_id, voice=file_id, caption=caption)
        elif t == "text":
            await context.bot.send_message(chat_id=chat_id, text=caption)
    except Exception as e:
        logger.error(f"Error delivering file: {e}")
        msg = "❌ خطا در ارسال فایل."
        if via_callback:
            await context.bot.send_message(chat_id=chat_id, text=msg)
        else:
            await update.message.reply_text(msg)

# ─── آپلود فایل توسط ادمین ─────────────────────────────────────────────────
async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ فقط ادمین می‌تونه آپلود کنه.")
        return

    msg = update.message
    storage = load_storage()
    file_key = f"file_{int(time.time())}"

    item = {
        "type": None,
        "file_id": None,
        "caption": msg.caption or msg.text or "",
        "downloads": [],
        "uploaded_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    if msg.video:
        item["type"] = "video"; item["file_id"] = msg.video.file_id
    elif msg.photo:
        item["type"] = "photo"; item["file_id"] = msg.photo[-1].file_id
    elif msg.document:
        item["type"] = "document"; item["file_id"] = msg.document.file_id
    elif msg.audio:
        item["type"] = "audio"; item["file_id"] = msg.audio.file_id
    elif msg.voice:
        item["type"] = "voice"; item["file_id"] = msg.voice.file_id
    elif msg.text:
        item["type"] = "text"; item["caption"] = msg.text
    else:
        await msg.reply_text("❌ این نوع فایل پشتیبانی نمی‌شه.")
        return

    storage[file_key] = item
    save_storage(storage)

    share_link = f"https://t.me/{BOT_USERNAME}?start={file_key}"
    keyboard = [[InlineKeyboardButton("🔗 کپی لینک", url=share_link)]]

    await msg.reply_text(
        f"✅ ذخیره شد!\n\n"
        f"🔑 کلید: `{file_key}`\n"
        f"🔗 لینک:\n`{share_link}`",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )

# ─── مدیریت کانال‌ها ───────────────────────────────────────────────────────
async def channels_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """نمایش و مدیریت کانال‌های اجباری"""
    if update.effective_user.id != ADMIN_ID:
        return

    storage = load_storage()
    channels = get_channels(storage)

    if not channels:
        ch_text = "هیچ کانالی تنظیم نشده."
    else:
        ch_text = "\n".join(f"  {i+1}. {ch}" for i, ch in enumerate(channels))

    buttons = [
        [InlineKeyboardButton("➕ افزودن کانال", callback_data="ch_add")],
        [InlineKeyboardButton("➖ حذف کانال", callback_data="ch_remove")],
    ]

    await update.message.reply_text(
        f"📢 *کانال‌های عضویت اجباری:*\n\n{ch_text}\n\n"
        f"برای افزودن: /addchannel @username\n"
        f"برای حذف: /removechannel @username",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(buttons),
    )

async def add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/addchannel @username"""
    if update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.message.reply_text("استفاده: /addchannel @username")
        return

    ch = context.args[0]
    if not ch.startswith("@"):
        ch = "@" + ch

    storage = load_storage()
    channels = get_channels(storage)

    if ch in channels:
        await update.message.reply_text(f"⚠️ {ch} قبلاً اضافه شده.")
        return

    channels.append(ch)
    storage["channels"] = channels
    save_storage(storage)
    await update.message.reply_text(f"✅ کانال {ch} اضافه شد.\nالان {len(channels)} کانال داری.")

async def remove_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/removechannel @username"""
    if update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.message.reply_text("استفاده: /removechannel @username")
        return

    ch = context.args[0]
    if not ch.startswith("@"):
        ch = "@" + ch

    storage = load_storage()
    channels = get_channels(storage)

    if ch not in channels:
        await update.message.reply_text(f"❌ {ch} توی لیست نیست.")
        return

    channels.remove(ch)
    storage["channels"] = channels
    save_storage(storage)
    await update.message.reply_text(f"✅ کانال {ch} حذف شد.\nالان {len(channels)} کانال داری.")

# ─── آمار فایل ─────────────────────────────────────────────────────────────
async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/stats file_xxx"""
    if update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.message.reply_text("استفاده: /stats <file_key>")
        return

    file_key = context.args[0]
    storage = load_storage()

    if file_key not in storage or "type" not in storage[file_key]:
        await update.message.reply_text("❌ فایل پیدا نشد.")
        return

    item = storage[file_key]
    downloads = item.get("downloads", [])
    total = len(downloads)

    if total == 0:
        await update.message.reply_text(f"📊 فایل `{file_key}`\n\nهنوز کسی دریافت نکرده.", parse_mode="Markdown")
        return

    # جمع‌بندی یوزرها
    user_counts = {}
    for d in downloads:
        uid = d["user_id"]
        if uid not in user_counts:
            user_counts[uid] = {
                "username": d.get("username", ""),
                "first_name": d.get("first_name", ""),
                "count": 0,
                "last": d["time_str"],
            }
        user_counts[uid]["count"] += 1
        user_counts[uid]["last"] = d["time_str"]

    lines = []
    for uid, info in user_counts.items():
        name = f"@{info['username']}" if info['username'] else info['first_name'] or str(uid)
        lines.append(f"• {name} — {info['count']} بار (آخرین: {info['last']})")

    users_text = "\n".join(lines[:30])  # حداکثر ۳۰ نفر
    if len(user_counts) > 30:
        users_text += f"\n... و {len(user_counts)-30} نفر دیگه"

    cap_preview = item.get("caption", "")[:40] or "(بدون کپشن)"
    share_link = f"https://t.me/{BOT_USERNAME}?start={file_key}"

    await update.message.reply_text(
        f"📊 *آمار فایل:* `{file_key}`\n"
        f"📝 {cap_preview}\n"
        f"🔗 `{share_link}`\n\n"
        f"📥 *کل دریافت:* {total}\n"
        f"👥 *تعداد کاربران یکتا:* {len(user_counts)}\n\n"
        f"*لیست کاربران:*\n{users_text}",
        parse_mode="Markdown",
    )

# ─── لیست فایل‌ها ──────────────────────────────────────────────────────────
async def list_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    storage = load_storage()
    files = {k: v for k, v in storage.items() if k.startswith("file_")}

    if not files:
        await update.message.reply_text("📂 هیچ فایلی ذخیره نشده.")
        return

    text = f"📂 *{len(files)} فایل ذخیره‌شده:*\n\n"
    for key, item in list(files.items())[-15:]:
        downloads = len(item.get("downloads", []))
        cap = item.get("caption", "")[:25] or "(بدون متن)"
        text += f"• `{key}`\n  📥 {downloads} دریافت | {item['type']} | {cap}\n  /stats {key}\n\n"

    await update.message.reply_text(text, parse_mode="Markdown")

# ─── حذف فایل ─────────────────────────────────────────────────────────────
async def delete_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.message.reply_text("استفاده: /delete <file_key>")
        return

    key = context.args[0]
    storage = load_storage()

    if key in storage:
        del storage[key]
        save_storage(storage)
        await update.message.reply_text(f"✅ فایل `{key}` حذف شد.", parse_mode="Markdown")
    else:
        await update.message.reply_text("❌ فایل پیدا نشد.")

# ─── اجرا ─────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("list", list_files))
    app.add_handler(CommandHandler("delete", delete_file))
    app.add_handler(CommandHandler("channels", channels_cmd))
    app.add_handler(CommandHandler("addchannel", add_channel))
    app.add_handler(CommandHandler("removechannel", remove_channel))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CallbackQueryHandler(check_callback, pattern="^check_"))
    app.add_handler(
        MessageHandler(
            filters.VIDEO | filters.PHOTO | filters.Document.ALL |
            filters.AUDIO | filters.VOICE | filters.TEXT & ~filters.COMMAND,
            handle_media,
        )
    )

    logger.info("🤖 Bot started!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
