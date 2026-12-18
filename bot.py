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
# 1. إعدادات التشغيل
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
SHIPPING_DAYS = 10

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

NAME, PORT_NAME, CONTACT, QUANTITY = range(4)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("abu_nawaf_bot")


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
# 3. قاعدة البيانات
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
                country TEXT NOT NULL DEFAULT 'غير محدد',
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
        con.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                order_id INTEGER,
                sender TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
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
                balance_amount, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'جديد', ?)
        """, (
            user.id, user.username, data["name"], data.get("country", "غير محدد"),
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


def get_order(order_id):
    with db_connect() as con:
        return con.execute(
            "SELECT * FROM orders WHERE id=?", (order_id,)
        ).fetchone()


def get_latest_order_id_for_user(telegram_id):
    with db_connect() as con:
        row = con.execute(
            "SELECT id FROM orders WHERE telegram_id=? ORDER BY id DESC LIMIT 1",
            (telegram_id,)
        ).fetchone()
        return row["id"] if row else None


def update_order_status(order_id, status):
    with db_connect() as con:
        con.execute(
            "UPDATE orders SET status=? WHERE id=?", (status, order_id)
        )
        con.commit()


def save_message(telegram_id, order_id, sender, body):
    with db_connect() as con:
        con.execute("""
            INSERT INTO messages (telegram_id, order_id, sender, body, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            telegram_id, order_id, sender, body,
            datetime.now(timezone.utc).isoformat()
        ))
        con.commit()


def get_conversation_history(telegram_id, limit=15):
    with db_connect() as con:
        rows = con.execute("""
            SELECT sender, body, created_at
            FROM messages
            WHERE telegram_id=?
            ORDER BY id DESC
            LIMIT ?
        """, (telegram_id, limit)).fetchall()
        return list(reversed(rows))


# ============================================================
# 4. الأزرار والرسائل
# ============================================================

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🐄 عرض الأبقار والأسعار", callback_data="product")],
        [InlineKeyboardButton("📝 طلب تصدير / عرض سعر", callback_data="new_order")],
        [InlineKeyboardButton("💳 شروط الدفع", callback_data="payment")],
        [InlineKeyboardButton("🌍 الدول التي نخدمها", callback_data="countries")],
        [InlineKeyboardButton("☎️ التواصل مع المؤسسة", callback_data="contact")],
    ])


def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]
    ])


def admin_keyboard(order_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ قيد المعالجة", callback_data=f"status:{order_id}:قيد المعالجة"),
            InlineKeyboardButton("📦 تم التأكيد", callback_data=f"status:{order_id}:تم التأكيد"),
        ],
        [
            InlineKeyboardButton("❌ مرفوض", callback_data=f"status:{order_id}:مرفوض"),
            InlineKeyboardButton("✉️ رد عبر البوت", callback_data=f"reply_user:{order_id}"),
        ],
        [
            InlineKeyboardButton("📜 سجل المحادثة", callback_data=f"chat_history:{order_id}"),
        ],
    ])


def format_wallet_message(order_id, total, advance_amount, balance_amount):
    return (
        f"💰 <b>حوّل 20% لإكمال طلبك #{order_id}</b>\n\n"
        f"• الإجمالي: <b>{total:,}$</b>\n"
        f"• المطلوب تحويله الآن (20%): <b>{advance_amount:,}$</b>\n"
        f"• المتبقي بعد الوصول (80%): <b>{balance_amount:,}$</b>\n"
        f"• مدة الشحن التقديرية: <b>{SHIPPING_DAYS} أيام</b>\n\n"
        f"طريقة الدفع: <b>{PAYMENT_METHOD}</b>\n"
        "الشبكة: <b>TRC20</b>\n"
        f"Binance ID: <code>{BINANCE_ID}</code>\n"
        f"عنوان المحفظة (TRC20):\n<code>{USDT_WALLET}</code>"
    )


# ============================================================
# 5. القائمة الرئيسية
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    save_customer(update.effective_user)
    context.user_data.clear()
    await update.effective_message.reply_text(
        "🐄 <b>مرحباً بك في مؤسسة أبو نواف للمواشي</b>\n\n"
        "متخصصون في تصدير الأبقار من أوروبا إلى الدول العربية.\n"
        f"مدة الشحن التقديرية: <b>{SHIPPING_DAYS} أيام</b>.\n\n"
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
            f"• إنتاج الحليب: {PRODUCT_MILK}\n"
            f"• مدة الشحن التقديرية: <b>{SHIPPING_DAYS} أيام</b>\n\n"
            f"💰 <b>السعر للرأس: {PRICE_PER_HEAD:,} دولار</b>\n"
            "السعر يشمل الشحن والتخليص وفق العرض المعتمد.\n\n"
            "🐮 عجول التسمين: غير متوفرة حالياً."
        )
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=back_keyboard())
    elif data == "payment":
        text = (
            "💳 <b>شروط الدفع المعتمدة</b>\n\n"
            f"• إجمالي سعر الرأس: {PRICE_PER_HEAD:,}$\n"
            f"• الدفعة المقدمة 20%: {ADVANCE_PER_HEAD:,}$ للرأس.\n"
            f"• المتبقي 80%: {BALANCE_PER_HEAD:,}$ للرأس، بعد وصول الأبقار إلى ميناء الاستلام.\n"
            f"• مدة الشحن التقديرية: <b>{SHIPPING_DAYS} أيام</b>\n\n"
            f"طريقة الدفع: <b>{PAYMENT_METHOD}</b>\n"
            f"Binance ID: <code>{BINANCE_ID}</code>\n"
            f"عنوان المحفظة:\n<code>{USDT_WALLET}</code>\n\n"
            "يرجى إتمام الحجز عبر «طلب تصدير / عرض سعر» ثم متابعة حالة الطلب."
        )
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=back_keyboard())
    elif data == "countries":
        text = "🌍 <b>وجهات التصدير</b>\n\n" + "\n".join(f"• {escape(c)}" for c in COUNTRIES)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=back_keyboard())
    elif data == "contact":
        context.user_data["awaiting_support_message"] = True
        await query.edit_message_text(
            "☎️ <b>التواصل مع مؤسسة أبو نواف للمواشي</b>\n\n"
            "اكتب رسالتك الآن وسيتم إيصالها إلى الإدارة والرد عليك من البوت مباشرة.",
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )


# ============================================================
# 6. طلب تصدير / عرض سعر (الاسم -> الميناء -> الهاتف -> الكمية)
# ============================================================

async def order_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["order"] = {}
    context.user_data.pop("awaiting_support_message", None)
    await query.edit_message_text(
        "📝 <b>طلب تصدير / عرض سعر</b>\n\n1️⃣ اكتب الاسم الكامل:",
        parse_mode=ParseMode.HTML
    )
    return NAME


async def order_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if len(name) < 2 or len(name) > 100:
        await update.message.reply_text("يرجى إدخال الاسم الكامل بشكل صحيح.")
        return NAME
    context.user_data["order"]["name"] = name
    await update.message.reply_text("2️⃣ اكتب ميناء الاستلام:")
    return PORT_NAME


async def order_port(update: Update, context: ContextTypes.DEFAULT_TYPE):
    port = update.message.text.strip()
    if len(port) < 2 or len(port) > 120:
        await update.message.reply_text("يرجى كتابة ميناء الاستلام بشكل صحيح.")
        return PORT_NAME
    context.user_data["order"]["port"] = port
    await update.message.reply_text("3️⃣ أرسل رقم الهاتف مع مفتاح الدولة:")
    return CONTACT


async def order_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.text.strip()
    if len(contact) < 5 or len(contact) > 100:
        await update.message.reply_text("يرجى إدخال رقم هاتف صحيح.")
        return CONTACT
    context.user_data["order"]["contact"] = contact
    await update.message.reply_text("4️⃣ كم عدد الأبقار المطلوبة؟")
    return QUANTITY


async def order_quantity(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 10000):
        await update.message.reply_text("أدخل عدداً صحيحاً بين 1 و10000.")
        return QUANTITY

    data = context.user_data["order"]
    data["quantity"] = int(raw)
    data["country"] = "غير محدد"

    order_id, total, advance, balance = create_order(update.effective_user, data)

    client_msg = (
        f"✅ <b>تم تسجيل طلبك #{order_id}</b>\n"
        f"• الاسم: {escape(data['name'])}\n"
        f"• ميناء الاستلام: {escape(data['port'])}\n"
        f"• الهاتف: <code>{escape(data['contact'])}</code>\n"
        f"• الكمية: {data['quantity']} رأس\n"
        f"• مدة الشحن التقديرية: <b>{SHIPPING_DAYS} أيام</b>\n\n"
        + format_wallet_message(order_id, total, advance, balance)
    )
    await update.message.reply_text(
        client_msg,
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard()
    )

    admin_msg = (
        f"🔔 <b>إشعار طلب جديد #{order_id} — الحالة: جديد</b>\n\n"
        f"• الاسم: {escape(data['name'])}\n"
        f"• ميناء الاستلام: {escape(data['port'])}\n"
        f"• الهاتف: <code>{escape(data['contact'])}</code>\n"
        f"• الكمية: {data['quantity']} رأس\n"
        f"• مدة الشحن: {SHIPPING_DAYS} أيام\n"
        f"• الإجمالي: {total:,}$\n"
        f"• المطلوب (20%): {advance:,}$\n"
        f"• المتبقي (80%): {balance:,}$"
    )
    try:
        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=admin_msg,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_keyboard(order_id)
        )
    except Exception:
        logger.exception("تعذر إرسال إشعار الطلب إلى المدير.")

    context.user_data.pop("order", None)
    return ConversationHandler.END


async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("order", None)
    context.user_data.pop("admin_reply_order_id", None)
    await update.message.reply_text("تم الإلغاء.", reply_markup=main_keyboard())
    return ConversationHandler.END


# ============================================================
# 7. لوحة المدير + سجل المحادثة + الرد باسم البوت
# ============================================================

def is_admin(update: Update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_ID)


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("⛔ هذا الأمر مخصص لإدارة المؤسسة.")
        return

    rows = get_recent_orders()
    if not rows:
        await update.message.reply_text("لا توجد طلبات مسجلة حتى الآن.")
        return

    for row in rows:
        text = (
            f"📦 <b>طلب #{row['id']}</b> — الحالة: <b>{escape(row['status'])}</b>\n"
            f"• الاسم: {escape(row['customer_name'])}\n"
            f"• الميناء: {escape(row['port_name'])}\n"
            f"• الهاتف: <code>{escape(row['contact'])}</code>\n"
            f"• الكمية: {row['quantity']} رأس\n"
            f"• الإجمالي: {row['total_price']:,}$ (20%: {row['advance_amount']:,}$)"
        )
        await update.message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=admin_keyboard(row["id"])
        )


async def admin_reply_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك.", show_alert=True)
        return

    await query.answer()
    _, order_id_raw = query.data.split(":", 1)
    order_id = int(order_id_raw)
    row = get_order(order_id)
    if not row:
        await query.message.reply_text(f"⚠️ الطلب #{order_id} غير موجود.")
        return

    context.user_data["admin_reply_order_id"] = order_id
    await query.message.reply_text(
        f"✉️ اكتب ردك الآن ليُرسل <b>من البوت</b> إلى العميل <b>{escape(row['customer_name'])}</b> "
        f"(الطلب #{order_id}). أرسل /cancel للإلغاء.",
        parse_mode=ParseMode.HTML
    )


async def admin_chat_history_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك.", show_alert=True)
        return

    await query.answer()
    _, order_id_raw = query.data.split(":", 1)
    order_id = int(order_id_raw)
    row = get_order(order_id)
    if not row:
        await query.message.reply_text(f"⚠️ الطلب #{order_id} غير موجود.")
        return

    history = get_conversation_history(row["telegram_id"], limit=15)
    if not history:
        await query.message.reply_text(
            f"📜 لا توجد رسائل مسجلة بعد في محادثة العميل (الطلب #{order_id})."
        )
        return

    lines = [f"📜 <b>سجل المحادثة — الطلب #{order_id} ({escape(row['customer_name'])})</b>\n"]
    for item in history:
        role = "العميل" if item["sender"] == "client" else "البوت/الإدارة"
        ts = escape(item["created_at"][:16].replace("T", " "))
        lines.append(f"• <b>{role}</b> [{ts}]: {escape(item['body'])}")

    await query.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def admin_status_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(update):
        await query.answer("غير مصرح لك.", show_alert=True)
        return

    await query.answer()
    _, order_id_raw, status = query.data.split(":", 2)
    if status not in ["قيد المعالجة", "تم التأكيد", "مرفوض"]:
        await query.message.reply_text("حالة الطلب غير صالحة.")
        return

    order_id = int(order_id_raw)
    row = get_order(order_id)
    if not row:
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text(f"⚠️ الطلب #{order_id} غير موجود في قاعدة البيانات الحالية.")
        return

    update_order_status(order_id, status)
    await query.message.reply_text(
        f"✅ تم تحديث حالة الطلب #{order_id} إلى: <b>{escape(status)}</b>",
        parse_mode=ParseMode.HTML
    )

    status_msg = f"📢 إشعار بحالة الطلب #{order_id}: <b>{escape(status)}</b>"
    save_message(row["telegram_id"], order_id, "bot", f"تحديث الحالة: {status}")
    try:
        await context.bot.send_message(
            chat_id=row["telegram_id"],
            text=status_msg,
            parse_mode=ParseMode.HTML
        )
    except Exception:
        logger.exception("تعذر إرسال تحديث الحالة للعميل.")


async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_customer(user)
    text_body = update.message.text.strip()

    # رد المدير عبر البوت
    if is_admin(update) and context.user_data.get("admin_reply_order_id"):
        order_id = context.user_data.pop("admin_reply_order_id")
        row = get_order(order_id)
        if not row:
            await update.message.reply_text("الطلب غير موجود.")
            return

        save_message(row["telegram_id"], order_id, "bot", text_body)
        try:
            await context.bot.send_message(
                chat_id=row["telegram_id"],
                text=(
                    f"💬 <b>رسالة من إدارة مؤسسة أبو نواف للمواشي (الطلب #{order_id}):</b>\n\n"
                    f"{escape(text_body)}"
                ),
                parse_mode=ParseMode.HTML
            )
            await update.message.reply_text(
                f"✅ تم إرسال ردك من البوت إلى العميل صاحب الطلب #{order_id}."
            )
        except Exception:
            logger.exception("تعذر إرسال رد المدير عبر البوت.")
            await update.message.reply_text("تعذر إرسال الرسالة للعميل.")
        return

    # رسالة من العميل تُحفظ وتُحوّل إلى المدير
    if not is_admin(update):
        latest_order_id = get_latest_order_id_for_user(user.id)
        save_message(user.id, latest_order_id, "client", text_body)
        context.user_data.pop("awaiting_support_message", None)

        order_ref = f"#{latest_order_id}" if latest_order_id else "بدون طلب"
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    f"💬 <b>رسالة جديدة من عميل ({order_ref})</b>\n"
                    f"• الاسم: {escape(user.full_name or 'عميل')}\n"
                    f"• الرسالة: {escape(text_body)}"
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=admin_keyboard(latest_order_id) if latest_order_id else None
            )
        except Exception:
            logger.exception("تعذر تحويل رسالة العميل إلى المدير.")

        await update.message.reply_text(
            "✅ تم استلام رسالتك وسيتم الرد عليك من البوت مباشرة.",
            reply_markup=main_keyboard()
        )
        return

    await update.message.reply_text("استخدم /admin لعرض الطلبات أو /start للقائمة الرئيسية.")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.exception("حدث خطأ غير متوقع أثناء معالجة التحديث.", exc_info=context.error)


async def post_init(application: Application):
    logger.info("تم تجهيز بوت مؤسسة أبو نواف للمواشي.")


# ============================================================
# 8. تشغيل البوت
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
    application.add_error_handler(error_handler)

    order_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(order_start, pattern="^new_order$")],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_name)],
            PORT_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_port)],
            CONTACT: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_contact)],
            QUANTITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_quantity)],
        },
        fallbacks=[CommandHandler("cancel", cancel_order)],
        allow_reentry=True,
        per_message=False
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(order_conversation)
    application.add_handler(CallbackQueryHandler(admin_status_callback, pattern=r"^status:"))
    application.add_handler(CallbackQueryHandler(admin_reply_callback, pattern=r"^reply_user:"))
    application.add_handler(CallbackQueryHandler(admin_chat_history_callback, pattern=r"^chat_history:"))
    application.add_handler(
        CallbackQueryHandler(menu_callback, pattern=r"^(home|product|payment|countries|contact)$")
    )
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_router))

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
