import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, filters,
)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
with CONFIG_PATH.open("r", encoding="utf-8") as f:
    CONFIG = json.load(f)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", CONFIG.get("admin_id", 0)))
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "orders.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                customer_name TEXT NOT NULL,
                country TEXT NOT NULL,
                port TEXT NOT NULL,
                phone TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                notes TEXT DEFAULT '',
                status TEXT DEFAULT 'جديد',
                created_at TEXT NOT NULL
            )
        """)


def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🐄 مواصفات الأبقار والأسعار", callback_data="cattle")],
        [InlineKeyboardButton("📝 طلب عرض سعر / تقديم طلب", callback_data="new_order")],
        [InlineKeyboardButton("💳 شروط الدفع", callback_data="payment")],
        [InlineKeyboardButton("☎️ التواصل مع المؤسسة", callback_data="contact")],
    ])


def cattle_text():
    p = CONFIG["product"]
    return (
        "🐄 *الأبقار المتاحة للتصدير*\n\n"
        f"السلالة: {p['breed']}\n"
        f"العمر: {p['age']}\n"
        f"إنتاج الحليب: {p['milk_yield']}\n"
        f"السعر للرأس شامل الشحن والتخليص: *${p['price_usd']:,}*\n\n"
        "للحصول على عرض سعر حسب الكمية وبلد الوصول، اضغط على تقديم طلب."
    )


def payment_text():
    p = CONFIG["payment"]
    return (
        "💳 *شروط الدفع المعتمدة*\n\n"
        f"• دفعة مقدمة: {p['deposit_percent']}% من إجمالي قيمة الطلب.\n"
        f"• وسيلة الدفع: USDT على شبكة {p['network']}.\n"
        f"• المتبقي: {p['balance_percent']}% بعد وصول الأبقار إلى ميناء بلد العميل.\n\n"
        "يتم تثبيت تفاصيل الاستحقاق وميناء الوصول في العقد التجاري. "
        "لا تحوّل أي مبلغ قبل استلام فاتورة وتعليمات دفع رسمية من المؤسسة."
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "مرحباً بك في *مؤسسة أبو نواف للمواشي* 🐄\n\n"
        "نقدم خدمات توريد وتصدير الأبقار الحلوب.\n"
        "اختر الخدمة المطلوبة من القائمة:",
        reply_markup=main_keyboard(),
        parse_mode="Markdown",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = "الأوامر المتاحة:\n/start - القائمة الرئيسية\n/help - المساعدة"
    if update.effective_user and update.effective_user.id == ADMIN_ID:
        msg += "\n/admin - لوحة المدير\n/orders - عرض آخر الطلبات"
    await update.message.reply_text(msg)


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("هذا الأمر مخصص للإدارة فقط.")
        return
    await update.message.reply_text(
        "🛠 لوحة المدير\n\n/orders - عرض آخر الطلبات\n"
        "/count - عدد الطلبات المسجلة"
    )


async def orders_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("غير مصرح لك باستخدام هذا الأمر.")
        return
    with db_connect() as conn:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 10").fetchall()
    if not rows:
        await update.message.reply_text("لا توجد طلبات حتى الآن.")
        return
    for r in rows:
        text = (
            f"📦 طلب #{r['id']} | {r['status']}\n"
            f"الاسم: {r['customer_name']}\nالدولة: {r['country']}\n"
            f"الميناء: {r['port']}\nالهاتف: {r['phone']}\n"
            f"الكمية: {r['quantity']} رأس\nملاحظات: {r['notes'] or 'لا يوجد'}\n"
            f"معرّف العميل: {r['user_id']}"
        )
        await update.message.reply_text(text)


async def count_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("غير مصرح لك باستخدام هذا الأمر.")
        return
    with db_connect() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]
    await update.message.reply_text(f"إجمالي الطلبات المسجلة: {count}")


async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "home":
        context.user_data.clear()
        await query.edit_message_text(
            "القائمة الرئيسية - مؤسسة أبو نواف للمواشي 🐄",
            reply_markup=main_keyboard(),
        )
    elif query.data == "cattle":
        await query.edit_message_text(cattle_text(), parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]]))
    elif query.data == "payment":
        await query.edit_message_text(payment_text(), parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]]))
    elif query.data == "contact":
        contact = CONFIG.get("contact_text", "يرجى مراسلة إدارة المؤسسة عبر هذا البوت.")
        await query.edit_message_text(contact, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]]))
    elif query.data == "new_order":
        context.user_data.clear()
        context.user_data["order_step"] = "name"
        await query.edit_message_text("📝 لبدء الطلب، أرسل الاسم الكامل لصاحب الطلب:")


async def collect_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    step = context.user_data.get("order_step")
    if not step:
        return
    value = update.message.text.strip()
    if not value:
        await update.message.reply_text("يرجى إرسال نص واضح.")
        return
    prompts = {
        "name": ("customer_name", "أرسل الدولة التي سيتم التصدير إليها:" , "country"),
        "country": ("country", "أرسل اسم الميناء المطلوب وصول الأبقار إليه:", "port"),
        "port": ("port", "أرسل رقم هاتفك مع مفتاح الدولة:", "phone"),
        "phone": ("phone", "كم عدد رؤوس الأبقار المطلوبة؟ أرسل رقماً صحيحاً:", "quantity"),
    }
    if step in prompts:
        key, prompt, next_step = prompts[step]
        context.user_data[key] = value
        context.user_data["order_step"] = next_step
        await update.message.reply_text(prompt)
        return
    if step == "quantity":
        try:
            quantity = int(value)
            if quantity < 1 or quantity > 100000:
                raise ValueError
        except ValueError:
            await update.message.reply_text("أرسل كمية صحيحة أكبر من صفر.")
            return
        context.user_data["quantity"] = quantity
        context.user_data["order_step"] = "notes"
        await update.message.reply_text("أرسل أي ملاحظات إضافية، أو اكتب: لا يوجد")
        return
    if step == "notes":
        notes = "" if value == "لا يوجد" else value
        user = update.effective_user
        d = context.user_data
        with db_connect() as conn:
            cur = conn.execute(
                """INSERT INTO orders
                (user_id, username, customer_name, country, port, phone, quantity, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user.id, user.username or "", d["customer_name"], d["country"], d["port"], d["phone"], d["quantity"], notes, datetime.now(timezone.utc).isoformat()),
            )
            order_id = cur.lastrowid
        summary = (
            f"✅ تم استلام طلبك بنجاح. رقم الطلب: #{order_id}\n\n"
            f"الاسم: {d['customer_name']}\nالدولة: {d['country']}\n"
            f"الميناء: {d['port']}\nالكمية: {d['quantity']} رأس\n"
            "سيتواصل معك فريق المؤسسة لمراجعة التفاصيل وإرسال عرض السعر."
        )
        await update.message.reply_text(summary, reply_markup=main_keyboard())
        if ADMIN_ID:
            admin_msg = (
                f"🔔 طلب جديد #{order_id}\n"
                f"العميل: {d['customer_name']}\nالدولة: {d['country']}\n"
                f"الميناء: {d['port']}\nالهاتف: {d['phone']}\n"
                f"الكمية: {d['quantity']} رأس\nالملاحظات: {notes or 'لا يوجد'}\n"
                f"Telegram ID: {user.id} | Username: @{user.username or 'غير متوفر'}"
            )
            try:
                await context.bot.send_message(chat_id=ADMIN_ID, text=admin_msg)
            except Exception:
                logger.exception("Could not notify admin")
        context.user_data.clear()


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("تم إلغاء إدخال الطلب. أرسل /start للعودة للقائمة.")


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Add it in Render Environment Variables.")
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("orders", orders_command))
    app.add_handler(CommandHandler("count", count_command))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, collect_order))
    logger.info("Abu Nawaf cattle bot is starting")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
