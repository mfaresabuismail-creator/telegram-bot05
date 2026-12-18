
import logging
import os
import sqlite3
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

# ============================================================
# 1. إعدادات التشغيل - يجب أن تسبق جميع الدوال
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBHOOK_SECRET_TOKEN = os.getenv("WEBHOOK_SECRET_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "7490736362"))
PORT = int(os.getenv("PORT", "10000"))

RENDER_EXTERNAL_URL = os.getenv(
    "RENDER_EXTERNAL_URL", ""
).strip().rstrip("/")

WEBHOOK_PATH = os.getenv(
    "WEBHOOK_PATH", "abu-nawaf-webhook"
).strip().strip("/")

# ============================================================
# 2. بيانات المؤسسة
# ============================================================

PRODUCT_NAME = "أبقار هولشتاين حلوب"
PRODUCT_ORIGIN = "هولندا وفرنسا وألمانيا"
PRODUCT_AGE = "سنتان"
PRODUCT_MILK = "40–45 لتر يومياً"

PRICE_PER_HEAD = 1100
ADVANCE_PER_HEAD = 220
BALANCE_PER_HEAD = 880

PAYMENT_METHOD = "USDT عبر Binance على شبكة TRC20"
BINANCE_ID = "303509639"
USDT_WALLET = "TAu5pBhNKJzsK83Tp6Ta9uYqGc3TYndzbh"

COUNTRIES = [
    "السعودية", "الأردن", "العراق", "مصر", "ليبيا",
    "الجزائر", "تونس", "المغرب", "سوريا", "دولة أخرى"
]

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(
    os.getenv("DATABASE_PATH", str(DATA_DIR / "orders.db"))
)

NAME, COUNTRY, PORT_NAME, QUANTITY, CONTACT = range(5)

# ============================================================
# 3. تسجيل الأحداث
# ============================================================

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger("abu_nawaf_bot")

# ============================================================
# 4. التحقق من الإعدادات
# ============================================================

def validate_configuration():

    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN غير موجود في Render Environment.")

    if not WEBHOOK_SECRET_TOKEN:
        raise RuntimeError("WEBHOOK_SECRET_TOKEN غير موجود.")

    if len(WEBHOOK_SECRET_TOKEN) < 16:
        raise RuntimeError("WEBHOOK_SECRET_TOKEN يجب أن يكون 16 حرفاً على الأقل.")

    allowed = (
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "0123456789_-"
    )

    if not all(c in allowed for c in WEBHOOK_SECRET_TOKEN):
        raise RuntimeError("WEBHOOK_SECRET_TOKEN يحتوي أحرفاً غير مسموحة.")

    if not RENDER_EXTERNAL_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL غير موجود.")

    if not WEBHOOK_PATH:
        raise RuntimeError("WEBHOOK_PATH فارغ.")

    logger.info("تم التحقق من إعدادات التشغيل.")

# ============================================================
# 5. قاعدة البيانات
# ============================================================

def db_connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init_db():

    with db_connect() as con:

        con.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                username TEXT,
                customer_name TEXT NOT NULL,
                country TEXT NOT NULL,
                port_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                contact TEXT NOT NULL,
                unit_price INTEGER NOT NULL,
                total_price INTEGER NOT NULL,
                advance_amount INTEGER NOT NULL,
                balance_amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'جديد',
                created_at TEXT NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                last_seen TEXT NOT NULL
            )
        """)

        con.commit()

    logger.info("قاعدة البيانات جاهزة.")


def save_customer(user):

    with db_connect() as con:

        con.execute("""
            INSERT INTO customers
            (telegram_id, username, first_name, last_name, last_seen)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name,
                last_name=excluded.last_name,
                last_seen=excluded.last_seen
        """, (
            user.id,
            user.username,
            user.first_name,
            user.last_name,
            datetime.now(timezone.utc).isoformat()
        ))

        con.commit()


def create_order(user, data):

    quantity = int(data["quantity"])
    total = quantity * PRICE_PER_HEAD
    advance = quantity * ADVANCE_PER_HEAD
    balance = quantity * BALANCE_PER_HEAD

    with db_connect() as con:

        cursor = con.execute("""
            INSERT INTO orders (
                telegram_id, username, customer_name,
                country, port_name, quantity, contact,
                unit_price, total_price, advance_amount,
                balance_amount, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'جديد', ?)
        """, (
            user.id,
            user.username,
            data["name"],
            data["country"],
            data["port"],
            quantity,
            data["contact"],
            PRICE_PER_HEAD,
            total,
            advance,
            balance,
            datetime.now(timezone.utc).isoformat()
        ))

        con.commit()

        return cursor.lastrowid, total, advance, balance


def get_recent_orders(limit=20):

    with db_connect() as con:

        return con.execute(
            "SELECT * FROM orders ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()


def get_order(order_id):

    with db_connect() as con:

        return con.execute(
            "SELECT * FROM orders WHERE id=?",
            (order_id,)
        ).fetchone()


def update_order_status(order_id, status):

    with db_connect() as con:

        con.execute(
            "UPDATE orders SET status=? WHERE id=?",
            (status, order_id)
        )

        con.commit()

# ============================================================
# 6. الأزرار
# ============================================================

def main_keyboard():

    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🐄 عرض الأبقار والأسعار", callback_data="product")],
        [InlineKeyboardButton("📝 طلب تصدير / عرض سعر", callback_data="new_order")],
        [InlineKeyboardButton("💳 شروط الدفع", callback_data="payment")],
        [InlineKeyboardButton("🌍 الدول التي نخدمها", callback_data="countries")],
        [InlineKeyboardButton("☎️ التواصل مع المؤسسة", callback_data="contact")]
    ])


def back_keyboard():

    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]
    ])


def admin_keyboard(order_id):

    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ قيد المعالجة",
                callback_data=f"status:{order_id}:قيد المعالجة"
            ),
            InlineKeyboardButton(
                "📦 تم التأكيد",
                callback_data=f"status:{order_id}:تم التأكيد"
            )
        ],
        [
            InlineKeyboardButton(
                "❌ مرفوض",
                callback_data=f"status:{order_id}:مرفوض"
            )
        ]
    ])

# ============================================================
# 7. القائمة الرئيسية
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    save_customer(update.effective_user)
    context.user_data.clear()

    await update.effective_message.reply_text(
        "🐄 <b>مرحباً بك في مؤسسة أبو نواف للمواشي</b>\n\n"
        "متخصصون في تصدير الأبقار من أوروبا إلى الدول العربية.\n\n"
        "اختر الخدمة المطلوبة:",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard()
    )


async def show_home(query):

    await query.edit_message_text(
        "🐄 <b>مؤسسة أبو نواف للمواشي</b>\n\nاختر الخدمة المطلوبة:",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard()
    )


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    data = query.data

    if data == "home":
        await show_home(query)

    elif data == "product":

        text = (
            f"🐄 <b>{PRODUCT_NAME}</b>\n\n"
            f"• بلد المنشأ: {PRODUCT_ORIGIN}\n"
            f"• العمر: {PRODUCT_AGE}\n"
            f"• إنتاج الحليب: {PRODUCT_MILK}\n\n"
            f"💰 <b>السعر للرأس: {PRICE_PER_HEAD:,} دولار</b>\n"
            "السعر يشمل الشحن والتخليص وفق العرض المعتمد.\n\n"
            "🐮 عجول التسمين: غير متوفرة حالياً."
        )

        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )

    elif data == "payment":

        text = (
            "💳 <b>شروط الدفع المعتمدة</b>\n\n"
            f"• إجمالي سعر الرأس: {PRICE_PER_HEAD:,}$\n"
            f"• الدفعة المقدمة 20%: {ADVANCE_PER_HEAD:,}$ للرأس.\n"
            f"• المتبقي 80%: {BALANCE_PER_HEAD:,}$ للرأس، "
            "بعد وصول الأبقار إلى ميناء بلد العميل.\n\n"
            f"طريقة الدفع: <b>{PAYMENT_METHOD}</b>\n"
            f"Binance ID: <code>{BINANCE_ID}</code>\n"
            f"عنوان المحفظة:\n<code>{USDT_WALLET}</code>\n\n"
            "يرجى عدم إرسال الدفعة قبل اعتماد الطلب وإصدار تأكيد رسمي."
        )

        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )

    elif data == "countries":

        text = (
            "🌍 <b>وجهات التصدير</b>\n\n"
            + "\n".join(f"• {escape(c)}" for c in COUNTRIES)
        )

        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )

    elif data == "contact":

        await query.edit_message_text(
            "☎️ <b>التواصل مع مؤسسة أبو نواف للمواشي</b>\n\n"
            "للاستفسار أو متابعة الطلب، أرسل طلبك من زر "
            "«طلب تصدير / عرض سعر» وسيتم إشعار إدارة المؤسسة.",
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )

# ============================================================
# 8. إنشاء طلب التصدير
# ============================================================

async def order_start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    context.user_data["order"] = {}

    await query.edit_message_text(
        "📝 <b>طلب تصدير جديد</b>\n\nاكتب الاسم الكامل لصاحب الطلب:",
        parse_mode=ParseMode.HTML
    )

    return NAME


async def order_name(update: Update, context: ContextTypes.DEFAULT_TYPE):

    name = update.message.text.strip()

    if len(name) < 2 or len(name) > 100:
        await update.message.reply_text("يرجى إدخال اسم صحيح.")
        return NAME

    context.user_data["order"]["name"] = name

    buttons = [
        [InlineKeyboardButton(c, callback_data=f"country:{c}")]
        for c in COUNTRIES
    ]

    await update.message.reply_text(
        "🌍 اختر دولة الوصول:",
        reply_markup=InlineKeyboardMarkup(buttons)
    )

    return COUNTRY


async def order_country(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    country = query.data.split(":", 1)[1]

    if country not in COUNTRIES:
        await query.edit_message_text("الدولة غير صحيحة.")
        context.user_data.pop("order", None)
        return ConversationHandler.END

    context.user_data["order"]["country"] = country

    await query.edit_message_text("⚓ اكتب اسم ميناء الوصول في بلدك:")

    return PORT_NAME


async def order_port(update: Update, context: ContextTypes.DEFAULT_TYPE):

    port = update.message.text.strip()

    if len(port) < 2 or len(port) > 120:
        await update.message.reply_text("يرجى كتابة اسم ميناء صحيح.")
        return PORT_NAME

    context.user_data["order"]["port"] = port

    await update.message.reply_text("🐄 كم عدد الأبقار المطلوبة؟")

    return QUANTITY


async def order_quantity(update: Update, context: ContextTypes.DEFAULT_TYPE):

    raw = update.message.text.strip()

    if not raw.isdigit() or not (1 <= int(raw) <= 10000):
        await update.message.reply_text("أدخل عدداً صحيحاً بين 1 و10000.")
        return QUANTITY

    context.user_data["order"]["quantity"] = int(raw)

    await update.message.reply_text(
        "📞 أرسل رقم هاتفك مع مفتاح الدولة أو وسيلة التواصل المناسبة:"
    )

    return CONTACT


async def order_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):

    contact = update.message.text.strip()

    if len(contact) < 5 or len(contact) > 100:
        await update.message.reply_text("يرجى إدخال وسيلة تواصل صحيحة.")
        return CONTACT

    data = context.user_data["order"]
    data["contact"] = contact

    order_id, total, advance, balance = create_order(
        update.effective_user,
        data
    )

    summary = (
        f"✅ <b>تم تسجيل طلبك بنجاح</b>\n\n"
        f"رقم الطلب: <code>#{order_id}</code>\n"
        f"الاسم: {escape(data['name'])}\n"
        f"الدولة: {escape(data['country'])}\n"
        f"ميناء الوصول: {escape(data['port'])}\n"
        f"الكمية: {data['quantity']} رأس\n"
        f"السعر الإجمالي: {total:,}$\n"
        f"الدفعة المقدمة (20%): {advance:,}$\n"
        f"المتبقي بعد الوصول (80%): {balance:,}$\n\n"
        "سيقوم فريق المؤسسة بمراجعة الطلب والتواصل معك."
    )

    await update.message.reply_text(
        summary,
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard()
    )

    admin_text = (
        f"🔔 <b>طلب تصدير جديد #{order_id}</b>\n\n"
        f"العميل: {escape(data['name'])}\n"
        f"Telegram ID: <code>{update.effective_user.id}</code>\n"
        f"Username: @{escape(update.effective_user.username or 'غير متوفر')}\n"
        f"الدولة: {escape(data['country'])}\n"
        f"الميناء: {escape(data['port'])}\n"
        f"الكمية: {data['quantity']}\n"
        f"التواصل: {escape(contact)}\n"
        f"الإجمالي: {total:,}$\n"
        f"المقدم: {advance:,}$\n"
        f"المتبقي: {balance:,}$"
    )

    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=admin_text,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(order_id)
        )
    except Exception:
        logger.exception("تعذر إرسال إشعار الطلب إلى المدير.")

    context.user_data.pop("order", None)

    return ConversationHandler.END


async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE):

    context.user_data.pop("order", None)

    await update.message.reply_text(
        "تم إلغاء إنشاء الطلب.",
        reply_markup=main_keyboard()
    )

    return ConversationHandler.END

# ============================================================
# 9. لوحة المدير
# ============================================================

def is_admin(update: Update):

    return bool(
        update.effective_user
        and update.effective_user.id == ADMIN_ID
    )


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not is_admin(update):
        await update.message.reply_text("⛔ هذا الأمر مخصص لإدارة المؤسسة.")
        return

    rows = get_recent_orders()

    if not rows:
        await update.message.reply_text("لا توجد طلبات مسجلة حتى الآن.")
        return

    await update.message.reply_text(
        f"📋 عدد الطلبات المعروضة: {len(rows)}"
    )

    for row in rows:

        text = (
            f"📦 <b>طلب #{row['id']}</b>\n"
            f"العميل: {escape(row['customer_name'])}\n"
            f"الدولة: {escape(row['country'])}\n"
            f"الميناء: {escape(row['port_name'])}\n"
            f"الكمية: {row['quantity']} رأس\n"
            f"الإجمالي: {row['total_price']:,}$\n"
            f"الحالة: <b>{escape(row['status'])}</b>\n"
            f"تاريخ التسجيل: {escape(row['created_at'][:19])}"
        )

        await update.message.reply_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(row["id"])
        )


async def admin_status_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    if not is_admin(update):
        await query.answer(
            "غير مصرح لك باستخدام هذه الوظيفة.",
            show_alert=True
        )
        return

    await query.answer()

    _, order_id_raw, status = query.data.split(":", 2)

    if status not in ["قيد المعالجة", "تم التأكيد", "مرفوض"]:
        await query.edit_message_text("حالة الطلب غير صالحة.")
        return

    order_id = int(order_id_raw)
    row = get_order(order_id)

    if not row:
        await query.edit_message_text("الطلب غير موجود.")
        return

    update_order_status(order_id, status)

    await query.edit_message_text(
        f"✅ تم تحديث حالة الطلب #{order_id} إلى: <b>{escape(status)}</b>",
        parse_mode=ParseMode.HTML
    )

    try:
        await context.bot.send_message(
            chat_id=row["telegram_id"],
            text=f"📢 تحديث على طلبك رقم #{order_id}:\nالحالة الجديدة: {status}"
        )
    except Exception:
        logger.exception("تعذر إرسال تحديث الحالة للعميل.")

# ============================================================
# 10. الرسائل غير المعروفة
# ============================================================

async def unknown_text(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_text(
        "لا أفهم هذا الطلب. استخدم القائمة الرئيسية بالضغط على /start."
    )


async def post_init(application: Application):

    logger.info("تم تجهيز بوت مؤسسة أبو نواف للمواشي.")

# ============================================================
# 11. تشغيل البوت
# ============================================================

def main():

    validate_configuration()

    init_db()

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    order_conversation = ConversationHandler(

        entry_points=[
            CallbackQueryHandler(order_start, pattern="^new_order$")
        ],

        states={

            NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, order_name)
            ],

            COUNTRY: [
                CallbackQueryHandler(order_country, pattern=r"^country:")
            ],

            PORT_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, order_port)
            ],

            QUANTITY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, order_quantity)
            ],

            CONTACT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, order_contact)
            ],
        },

        fallbacks=[
            CommandHandler("cancel", cancel_order)
        ],

        allow_reentry=True,
        per_message=False
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_command))

    application.add_handler(order_conversation)

    application.add_handler(
        CallbackQueryHandler(
            admin_status_callback,
            pattern=r"^status:"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            menu_callback,
            pattern=r"^(home|product|payment|countries|contact)$"
        )
    )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            unknown_text
        )
    )

    webhook_url = f"{RENDER_EXTERNAL_URL}/{WEBHOOK_PATH}"

    logger.info("بدء تشغيل Webhook على المنفذ %s", PORT)
    logger.info("Webhook URL: %s", webhook_url)

    application.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=webhook_url,
        secret_token=WEBHOOK_SECRET_TOKEN,
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True
    )


# ============================================================
# 12. نقطة تشغيل الملف - يجب أن تكون آخر شيء
# ============================================================

if __name__ == "__main__":
    main()
