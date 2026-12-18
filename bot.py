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

raw_admin_id = os.getenv("ADMIN_ID", "7490736362").strip()
try:
    ADMIN_ID = int(raw_admin_id)
except ValueError:
    ADMIN_ID = 7490736362

raw_port = os.getenv("PORT", "10000").strip()
try:
    PORT = int(raw_port)
except ValueError:
    PORT = 10000

RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "abu-nawaf-webhook").strip().strip("/")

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
DB_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "orders.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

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

    allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
    if not all(c in allowed for c in WEBHOOK_SECRET_TOKEN):
        raise RuntimeError("WEBHOOK_SECRET_TOKEN يحتوي أحرفاً غير مسموحة.")
    if not RENDER_EXTERNAL_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL غير موجود.")
    if not WEBHOOK_PATH:
        raise RuntimeError("WEBHOOK_PATH فارغ.")
    if not (1 <= PORT <= 65535):
        raise RuntimeError("PORT غير صالح.")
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
                payment_status TEXT NOT NULL DEFAULT 'بانتظار الدفع',
                receipt_file_id TEXT,
                created_at TEXT NOT NULL
            )
        """)
        cols = {
            row["name"] for row in con.execute("PRAGMA table_info(orders)").fetchall()
        }
        if "payment_status" not in cols:
            con.execute(
                "ALTER TABLE orders ADD COLUMN payment_status TEXT NOT NULL DEFAULT 'بانتظار الدفع'"
            )
        if "receipt_file_id" not in cols:
            con.execute("ALTER TABLE orders ADD COLUMN receipt_file_id TEXT")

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
    logger.info("قاعدة البيانات جاهزة عند المسار: %s", DB_PATH)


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
            user.id, user.username, user.first_name, user.last_name,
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
                telegram_id, username, customer_name, country, port_name,
                quantity, contact, unit_price, total_price, advance_amount,
                balance_amount, status, payment_status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'جديد', 'بانتظار الدفع', ?)
        """, (
            user.id, user.username, data["name"], data["country"],
            data["port"], quantity, data["contact"], PRICE_PER_HEAD,
            total, advance, balance, datetime.now(timezone.utc).isoformat()
        ))
        con.commit()
        return cursor.lastrowid, total, advance, balance


def get_recent_orders(limit=20):
    with db_connect() as con:
        return con.execute(
            "SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def get_latest_order_by_customer(telegram_id):
    with db_connect() as con:
        return con.execute(
            "SELECT * FROM orders WHERE telegram_id=? ORDER BY id DESC LIMIT 1",
            (telegram_id,)
        ).fetchone()


def get_order(order_id):
    with db_connect() as con:
        return con.execute(
            "SELECT * FROM orders WHERE id=?", (order_id,)
        ).fetchone()


def update_order_status(order_id, status):
    with db_connect() as con:
        con.execute(
            "UPDATE orders SET status=? WHERE id=?", (status, order_id)
        )
        con.commit()


def update_order_receipt(order_id, file_id):
    with db_connect() as con:
        con.execute(
            "UPDATE orders SET receipt_file_id=?, payment_status='بانتظار المراجعة' WHERE id=?",
            (file_id, order_id)
        )
        con.commit()


def update_payment_status(order_id, payment_status):
    with db_connect() as con:
        con.execute(
            "UPDATE orders SET payment_status=? WHERE id=?",
            (payment_status, order_id)
        )
        con.commit()

# ============================================================
# 6. الأزرار والرسائل
# ============================================================

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🐄 عرض الأبقار والأسعار", callback_data="product")],
        [InlineKeyboardButton("📝 طلب تصدير / عرض سعر", callback_data="new_order")],
        [InlineKeyboardButton("💳 شروط الدفع (20% مقدماً)", callback_data="payment")],
        [InlineKeyboardButton("🧾 إرسال إيصال التحويل", callback_data="send_receipt_info")],
        [InlineKeyboardButton("🌍 الدول التي نخدمها", callback_data="countries")],
        [InlineKeyboardButton("☎️ التواصل مع المؤسسة", callback_data="contact")],
    ])


def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]
    ])


def order_payment_keyboard(order_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🧾 إرسال إيصال الدفعة (20%)", callback_data=f"receipt:{order_id}")],
        [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")],
    ])


def admin_keyboard(order_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ قيد المعالجة", callback_data=f"status:{order_id}:قيد المعالجة"),
            InlineKeyboardButton("📦 تم التأكيد", callback_data=f"status:{order_id}:تم التأكيد"),
        ],
        [
            InlineKeyboardButton("❌ مرفوض", callback_data=f"status:{order_id}:مرفوض"),
            InlineKeyboardButton("✉️ مراسلة العميل", callback_data=f"msg_user:{order_id}"),
        ],
        [InlineKeyboardButton("💳 إرسال المحفظة للعميل", callback_data=f"send_wallet:{order_id}")],
    ])


def admin_receipt_keyboard(order_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💳 اعتماد الدفعة", callback_data=f"pay:{order_id}:مؤكد"),
            InlineKeyboardButton("⚠️ رفض الإيصال", callback_data=f"pay:{order_id}:مرفوض"),
        ],
        [
            InlineKeyboardButton("📦 تأكيد الطلب", callback_data=f"status:{order_id}:تم التأكيد"),
            InlineKeyboardButton("✉️ مراسلة العميل", callback_data=f"msg_user:{order_id}"),
        ],
    ])


def format_wallet_message(order_id=None, total=None, advance_amount=None, balance_amount=None):
    header = (
        f"💰 <b>حوّل 20% لإكمال طلبك #{order_id}</b>\n"
        if order_id is not None
        else "💰 <b>حوّل 20% لإكمال طلبك</b>\n"
    )
    details = ""
    if total is not None:
        details += f"• الإجمالي: <b>{total:,}$</b>\n"
    if advance_amount is not None:
        details += f"• المطلوب تحويله الآن (20%): <b>{advance_amount:,}$</b>\n"
    else:
        details += f"• المطلوب تحويله الآن (20%): <b>{ADVANCE_PER_HEAD:,}$ للرأس</b>\n"
    if balance_amount is not None:
        details += f"• المتبقي بعد الوصول (80%): <b>{balance_amount:,}$</b>\n"

    return (
        f"{header}"
        f"{details}\n"
        f"طريقة الدفع: <b>{PAYMENT_METHOD}</b>\n"
        "الشبكة: <b>TRC20</b>\n"
        f"Binance ID: <code>{BINANCE_ID}</code>\n"
        f"عنوان المحفظة (TRC20):\n<code>{USDT_WALLET}</code>\n\n"
        "بعد التحويل، أرسل صورة الإيصال أو ملف PDF هنا مباشرة."
    )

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
            text, parse_mode=ParseMode.HTML, reply_markup=back_keyboard()
        )
    elif data == "payment":
        text = (
            "💳 <b>شروط الدفع المعتمدة</b>\n\n"
            f"• إجمالي سعر الرأس: {PRICE_PER_HEAD:,}$\n"
            f"• الدفعة المقدمة 20%: {ADVANCE_PER_HEAD:,}$ للرأس.\n"
            f"• المتبقي 80%: {BALANCE_PER_HEAD:,}$ للرأس، بعد وصول الأبقار إلى ميناء بلد العميل.\n\n"
            f"طريقة الدفع: <b>{PAYMENT_METHOD}</b>\n"
            f"Binance ID: <code>{BINANCE_ID}</code>\n"
            f"عنوان المحفظة:\n<code>{USDT_WALLET}</code>\n\n"
            "يرجى عدم إرسال الدفعة قبل اعتماد الطلب وإصدار تأكيد رسمي."
        )
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=back_keyboard()
        )
    elif data == "send_receipt_info":
        last_order = get_latest_order_by_customer(update.effective_user.id)
        if last_order:
            context.user_data["pending_receipt_order_id"] = last_order["id"]
            await query.edit_message_text(
                format_wallet_message(
                    order_id=last_order["id"],
                    total=last_order["total_price"],
                    advance_amount=last_order["advance_amount"],
                    balance_amount=last_order["balance_amount"],
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=back_keyboard()
            )
        else:
            await query.edit_message_text(
                "لا يوجد طلب مسجل باسمك بعد. أنشئ طلباً أولاً من «طلب تصدير / عرض سعر».\n\n"
                + format_wallet_message(),
                parse_mode=ParseMode.HTML,
                reply_markup=back_keyboard()
            )
    elif data == "countries":
        text = "🌍 <b>وجهات التصدير</b>\n\n" + "\n".join(
            f"• {escape(c)}" for c in COUNTRIES
        )
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=back_keyboard()
        )
    elif data == "contact":
        await query.edit_message_text(
            "☎️ <b>التواصل مع مؤسسة أبو نواف للمواشي</b>\n\n"
            "للاستفسار أو متابعة الطلب، أرسل طلبك من زر "
            "«طلب تصدير / عرض سعر» وسيتم إشعار إدارة المؤسسة.",
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )


async def receipt_button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, order_id_raw = query.data.split(":", 1)
    try:
        order_id = int(order_id_raw)
    except ValueError:
        await query.message.reply_text("رقم الطلب غير صالح.")
        return

    row = get_order(order_id)
    context.user_data["pending_receipt_order_id"] = order_id
    if not row:
        await query.message.reply_text(
            format_wallet_message(order_id=order_id),
            parse_mode=ParseMode.HTML,
        )
        return

    await query.message.reply_text(
        format_wallet_message(
            order_id=order_id,
            total=row["total_price"],
            advance_amount=row["advance_amount"],
            balance_amount=row["balance_amount"],
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=back_keyboard()
    )


async def handle_receipt_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    save_customer(update.effective_user)
    msg = update.message
    file_id = None
    media_type = None

    if msg.photo:
        file_id = msg.photo[-1].file_id
        media_type = "photo"
    elif msg.document:
        file_id = msg.document.file_id
        media_type = "document"

    if not file_id:
        return

    order_id = context.user_data.get("pending_receipt_order_id")
    row = get_order(order_id) if order_id else get_latest_order_by_customer(update.effective_user.id)

    if row:
        update_order_receipt(row["id"], file_id)
        context.user_data.pop("pending_receipt_order_id", None)
        oid = row["id"]
        cust_name = row["customer_name"]
        cust_id = row["telegram_id"]
        qty = row["quantity"]
        total = row["total_price"]
        advance = row["advance_amount"]
        contact = row["contact"]
    else:
        oid = order_id or 0
        cust_name = update.effective_user.full_name or "عميل"
        cust_id = update.effective_user.id
        qty = "غير محدد"
        total = "غير محدد"
        advance = "غير محدد"
        contact = "غير متوفر"

    await msg.reply_text(
        f"✅ <b>تم استلام إيصال التحويل للطلب #{oid}</b>\n"
        "تم إرساله مباشرة إلى إدارة المؤسسة للمراجعة.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard()
    )

    caption = (
        f"🧾 <b>إيصال تحويل جديد — الطلب #{oid}</b>\n\n"
        f"العميل: {escape(cust_name)}\n"
        f"Telegram ID: <code>{cust_id}</code>\n"
        f"التواصل: <code>{escape(str(contact))}</code>\n"
        f"الكمية: {qty}\n"
        f"الإجمالي: {total}$\n"
        f"المقدم المطلوب (20%): {advance}$"
    )

    try:
        if media_type == "photo":
            await context.bot.send_photo(
                chat_id=ADMIN_ID,
                photo=file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=admin_receipt_keyboard(oid) if oid else None
            )
        else:
            await context.bot.send_document(
                chat_id=ADMIN_ID,
                document=file_id,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=admin_receipt_keyboard(oid) if oid else None
            )
    except Exception:
        logger.exception("تعذر إرسال إيصال التحويل إلى المدير.")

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
    await query.message.reply_text("🐄 كم عدد الأبقار المطلوبة؟")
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
        update.effective_user, data
    )
    context.user_data["pending_receipt_order_id"] = order_id

    summary_and_wallet = (
        f"✅ <b>تم تسجيل طلبك بنجاح</b>\n\n"
        f"رقم الطلب: <code>#{order_id}</code>\n"
        f"الاسم: {escape(data['name'])}\n"
        f"الدولة: {escape(data['country'])}\n"
        f"ميناء الوصول: {escape(data['port'])}\n"
        f"الكمية: {data['quantity']} رأس\n"
        f"التواصل: <code>{escape(contact)}</code>\n\n"
        + format_wallet_message(
            order_id=order_id,
            total=total,
            advance_amount=advance,
            balance_amount=balance,
        )
    )
    await update.message.reply_text(
        summary_and_wallet,
        parse_mode=ParseMode.HTML,
        reply_markup=order_payment_keyboard(order_id),
    )

    admin_text = (
        f"🔔 <b>طلب تصدير جديد #{order_id}</b>\n\n"
        f"العميل: {escape(data['name'])}\n"
        f"Telegram ID: <code>{update.effective_user.id}</code>\n"
        f"Username: @{escape(update.effective_user.username or 'غير متوفر')}\n"
        f"الدولة: {escape(data['country'])}\n"
        f"الميناء: {escape(data['port'])}\n"
        f"الكمية: {data['quantity']}\n"
        f"التواصل: <code>{escape(contact)}</code>\n"
        f"الإجمالي: {total:,}$\n"
        f"المقدم (20%): {advance:,}$\n"
        f"المتبقي (80%): {balance:,}$"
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
        "تم إلغاء إنشاء الطلب.", reply_markup=main_keyboard()
    )
    return ConversationHandler.END

# ============================================================
# 9. لوحة المدير والتواصل مع الزبون
# ============================================================

def is_admin(update: Update):
    return bool(
        update.effective_user and update.effective_user.id == ADMIN_ID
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
        f"📋 <b>لوحة إدارة الطلبات</b> — عدد الطلبات: {len(rows)}",
        parse_mode=ParseMode.HTML
    )

    for row in rows:
        text = (
            f"📦 <b>طلب #{row['id']}</b>\n"
            f"العميل: {escape(row['customer_name'])}\n"
            f"Telegram ID: <code>{row['telegram_id']}</code>\n"
            f"التواصل: <code>{escape(row['contact'])}</code>\n"
            f"الدولة: {escape(row['country'])}\n"
            f"الميناء: {escape(row['port_name'])}\n"
            f"الكمية: {row['quantity']} رأس\n"
            f"الإجمالي: {row['total_price']:,}$\n"
            f"المقدم (20%): {row['advance_amount']:,}$\n"
            f"حالة الدفع: <b>{escape(row['payment_status'])}</b>\n"
            f"الحالة: <b>{escape(row['status'])}</b>\n"
            f"تاريخ التسجيل: {escape(row['created_at'][:19])}"
        )
        await update.message.reply_text(
            text, parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(row["id"])
        )


async def admin_message_user_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك.", show_alert=True)
        return

    await query.answer()
    _, order_id_raw = query.data.split(":", 1)
    try:
        order_id = int(order_id_raw)
    except ValueError:
        await query.message.reply_text("رقم الطلب غير صالح.")
        return

    row = get_order(order_id)
    if not row:
        await query.message.reply_text(f"الطلب #{order_id} غير موجود في قاعدة البيانات الحالية.")
        return

    context.user_data["admin_reply_order_id"] = order_id
    await query.message.reply_text(
        f"✉️ اكتب الرسالة التي تريد إرسالها للعميل <b>{escape(row['customer_name'])}</b> "
        f"(الطلب #{order_id}):\nأو أرسل /cancel للإلغاء.",
        parse_mode=ParseMode.HTML
    )


async def admin_send_wallet_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك.", show_alert=True)
        return

    await query.answer()
    _, order_id_raw = query.data.split(":", 1)
    try:
        order_id = int(order_id_raw)
    except ValueError:
        await query.message.reply_text("رقم الطلب غير صالح.")
        return

    row = get_order(order_id)
    if not row:
        await query.message.reply_text(f"الطلب #{order_id} غير موجود في قاعدة البيانات الحالية.")
        return

    try:
        await context.bot.send_message(
            chat_id=row["telegram_id"],
            text=format_wallet_message(
                order_id=order_id,
                total=row["total_price"],
                advance_amount=row["advance_amount"],
                balance_amount=row["balance_amount"],
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=order_payment_keyboard(order_id),
        )
        await query.message.reply_text(
            f"✅ تم إرسال بيانات المحفظة للعميل صاحب الطلب #{order_id}."
        )
    except Exception:
        logger.exception("تعذر إرسال بيانات المحفظة للعميل.")
        await query.message.reply_text("تعذر إرسال بيانات المحفظة للعميل.")


async def admin_status_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك باستخدام هذه الوظيفة.", show_alert=True)
        return

    await query.answer()
    parts = query.data.split(":", 2)
    if len(parts) != 3:
        await query.message.reply_text("بيانات التحديث غير صالحة.")
        return

    _, order_id_raw, status = parts
    if status not in ["قيد المعالجة", "تم التأكيد", "مرفوض"]:
        await query.message.reply_text("حالة الطلب غير صالحة.")
        return

    try:
        order_id = int(order_id_raw)
    except ValueError:
        await query.message.reply_text("رقم الطلب غير صالح.")
        return

    row = get_order(order_id)
    if not row:
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text(
            f"⚠️ الطلب #{order_id} غير موجود في قاعدة البيانات الحالية. استخدم /admin لعرض الطلبات الحالية."
        )
        return

    update_order_status(order_id, status)
    await query.message.reply_text(
        f"✅ تم تحديث حالة الطلب #{order_id} إلى: <b>{escape(status)}</b>",
        parse_mode=ParseMode.HTML
    )

    try:
        extra_wallet = ""
        if status == "تم التأكيد":
            extra_wallet = "\n\n" + format_wallet_message(
                order_id=order_id,
                total=row["total_price"],
                advance_amount=row["advance_amount"],
                balance_amount=row["balance_amount"],
            )
        await context.bot.send_message(
            chat_id=row["telegram_id"],
            text=f"📢 تحديث على طلبك رقم #{order_id}:\nالحالة الجديدة: {status}{extra_wallet}",
            parse_mode=ParseMode.HTML if extra_wallet else None,
            reply_markup=order_payment_keyboard(order_id) if status == "تم التأكيد" else None,
        )
    except Exception:
        logger.exception("تعذر إرسال تحديث الحالة للعميل.")


async def admin_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك باستخدام هذه الوظيفة.", show_alert=True)
        return

    await query.answer()
    parts = query.data.split(":", 2)
    if len(parts) != 3:
        await query.message.reply_text("بيانات الدفع غير صالحة.")
        return

    _, order_id_raw, pay_status = parts
    if pay_status not in ["مؤكد", "مرفوض"]:
        await query.message.reply_text("حالة الدفع غير صالحة.")
        return

    try:
        order_id = int(order_id_raw)
    except ValueError:
        await query.message.reply_text("رقم الطلب غير صالح.")
        return

    row = get_order(order_id)
    if not row:
        await query.message.reply_text(f"⚠️ الطلب #{order_id} غير موجود في قاعدة البيانات الحالية.")
        return

    update_payment_status(order_id, pay_status)
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass
    await query.message.reply_text(
        f"💳 تم تحديث حالة الدفع للطلب #{order_id} إلى: <b>{escape(pay_status)}</b>",
        parse_mode=ParseMode.HTML
    )

    try:
        await context.bot.send_message(
            chat_id=row["telegram_id"],
            text=f"💳 تحديث على دفعة الطلب #{order_id}: {pay_status}"
        )
    except Exception:
        logger.exception("تعذر إرسال تحديث الدفع للعميل.")

# ============================================================
# 10. توجيه الرسائل
# ============================================================

async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update) and context.user_data.get("admin_reply_order_id"):
        order_id = context.user_data.pop("admin_reply_order_id")
        row = get_order(order_id)
        if not row:
            await update.message.reply_text("الطلب غير موجود.")
            return

        message_text = update.message.text.strip()
        try:
            await context.bot.send_message(
                chat_id=row["telegram_id"],
                text=(
                    f"✉️ <b>رسالة من إدارة مؤسسة أبو نواف للمواشي (الطلب #{order_id}):</b>\n\n"
                    f"{escape(message_text)}"
                ),
                parse_mode=ParseMode.HTML,
            )
            await update.message.reply_text(
                f"✅ تم إرسال رسالتك إلى العميل صاحب الطلب #{order_id}."
            )
        except Exception:
            logger.exception("تعذر إرسال رسالة المدير للعميل.")
            await update.message.reply_text("تعذر إرسال الرسالة للعميل.")
        return

    await unknown_text(update, context)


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
        entry_points=[CallbackQueryHandler(order_start, pattern="^new_order$")],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_name)],
            COUNTRY: [CallbackQueryHandler(order_country, pattern=r"^country:")],
            PORT_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_port)],
            QUANTITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_quantity)],
            CONTACT: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_contact)],
        },
        fallbacks=[CommandHandler("cancel", cancel_order)],
        allow_reentry=True,
        per_message=False
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(order_conversation)

    application.add_handler(CallbackQueryHandler(admin_status_callback, pattern=r"^status:"))
    application.add_handler(CallbackQueryHandler(admin_payment_callback, pattern=r"^pay:"))
    application.add_handler(CallbackQueryHandler(receipt_button_callback, pattern=r"^receipt:"))
    application.add_handler(CallbackQueryHandler(admin_message_user_callback, pattern=r"^msg_user:"))
    application.add_handler(CallbackQueryHandler(admin_send_wallet_callback, pattern=r"^send_wallet:"))
    application.add_handler(
        CallbackQueryHandler(
            menu_callback,
            pattern=r"^(home|product|payment|send_receipt_info|countries|contact)$"
        )
    )
    application.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.ALL, handle_receipt_upload)
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_router)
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


if __name__ == "__main__":
    main()
