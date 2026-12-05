"""Boshqaruv boti (python-telegram-bot 13.x)."""
import asyncio
import html
import logging
import re
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest, Conflict
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import config
import database as db
from telegram_auth import LoginManager, describe_error, is_retryable

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # URL ichida bot tokeni bor - logga yozilmasin
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

SUPER_ADMIN_ID = config.SUPER_ADMIN_ID

login = LoginManager()

SUPER_ONLY_DATA = {
    "add_admin", "list_admins", "remove_admin", "enter_admin_room",
    "userbot_api_menu", "add_api", "list_apis", "remove_api", "check_api",
    "userbot_settings", "userbot_disable_schedule", "check_userbot",
}
SUPER_ONLY_PREFIXES = ("rmadm_", "viewadm_", "rmapi_")

TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})[:\-\s](\d{1,2}):(\d{2})$")
PUBLIC_LINK_RE = re.compile(r"^https?://(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,})/?$", re.I)


# ============================================================ yordamchi funksiyalar

def btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def back_button(target="back_to_main"):
    return InlineKeyboardMarkup([[btn("⬅️ Ortga", target)]])


def room_back(context):
    """Admin xonasida bo'lsa - xonaga, aks holda bosh menyuga qaytaradi."""
    return back_button("back_to_room" if context.user_data.get("viewing_admin") else "back_to_main")


def super_admin_keyboard():
    return InlineKeyboardMarkup([
        [btn("➕ Admin qo'shish", "add_admin")],
        [btn("📋 Adminlar", "list_admins")],
        [btn("🗑 Admin o'chirish", "remove_admin")],
        [btn("🚪 Admin xonasi", "enter_admin_room")],
        [btn("🤖 Userbotlar", "userbot_api_menu")],
        [btn("🔧 Sozlamalar", "userbot_settings")],
        [btn("📊 Status", "check_userbot")],
    ])


def userbot_api_keyboard():
    return InlineKeyboardMarkup([
        [btn("➕ Userbot qo'shish", "add_api")],
        [btn("📋 Userbotlar ro'yxati", "list_apis")],
        [btn("🗑 Userbot o'chirish", "remove_api")],
        [btn("🔍 Tekshirish", "check_api")],
        [btn("⬅️ Ortga", "back_to_main")],
    ])


def admin_keyboard():
    return InlineKeyboardMarkup([
        [btn("➕ Kalit so'z", "add_keyword"), btn("📋 Ko'rish", "view_keywords")],
        [btn("🗑 O'chirish", "delete_keyword")],
        [btn("➕ Shaxsiy guruh", "add_private_group")],
        [btn("👁 Ko'rish", "view_private_group"), btn("🗑 O'chirish", "delete_private_group")],
        [btn("➕ Izlovchi guruh", "add_search_group")],
        [btn("📋 Ko'rish", "view_search_groups"), btn("🗑 O'chirish", "delete_search_group")],
    ])


async def edit(query, text, markup=None, parse_mode=None):
    """Xabarni tahrirlaydi ("message is not modified" xatosini e'tiborsiz qoldiradi)."""
    try:
        await query.edit_message_text(text[:4000], reply_markup=markup, parse_mode=parse_mode)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            raise


def normalize_phone(text):
    """'+998 90 123-45-67', '998901234567' yoki '901234567' -> '+998901234567'."""
    digits = re.sub(r"\D", "", text or "")
    if len(digits) == 9:  # mahalliy O'zbekiston raqami
        digits = "998" + digits
    if not 10 <= len(digits) <= 15:
        return None
    return "+" + digits


def normalize_link(text):
    text = text.strip()
    if text.startswith("@"):
        return "https://t.me/" + text[1:]
    if text.lower().startswith(("t.me/", "telegram.me/")):
        return "https://" + text
    return text


def is_link(text):
    return text.lower().startswith(("http://", "https://", "@", "t.me/", "telegram.me/"))


async def safe_delete(message):
    try:
        await message.delete()
    except Exception:
        pass


async def clear_login_state(context, user_id):
    context.user_data.pop("waiting", None)
    context.user_data.pop("login_phone", None)
    if login.has_pending(user_id):
        try:
            await asyncio.wait_for(login.cancel(user_id), 10)
        except Exception:
            pass


def userbot_process_status():
    heartbeat = db.get_setting("userbot_heartbeat")
    try:
        age = time.time() - int(heartbeat)
    except (TypeError, ValueError):
        return "🔴 Userbot jarayoni hali ishga tushmagan (python userbot.py)"
    if age > 90:
        return "🔴 Userbot jarayoni ishlamayapti (python userbot.py ni tekshiring)"
    if db.get_setting("userbot_state") == "paused":
        return "⏸ Jadval bo'yicha vaqtincha to'xtatilgan"
    return f"🟢 Userbot jarayoni ishlayapti (ulangan akkauntlar: {db.get_setting('userbot_connected', '0')})"


# ================================================================ /start, /id

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    username = user.username or user.first_name or "foydalanuvchi"

    if user_id == SUPER_ADMIN_ID:
        await clear_login_state(context, user_id)
        context.user_data.pop("viewing_admin", None)
        context.user_data.pop("is_super_admin_viewing", None)
        await update.message.reply_text("🔐 Super Admin paneliga xush kelibsiz!", reply_markup=super_admin_keyboard())
    elif db.is_admin(user_id, SUPER_ADMIN_ID):
        context.user_data.pop("waiting", None)
        await update.message.reply_text(f"👋 Assalomu alaykum, {username}!", reply_markup=admin_keyboard())
    else:
        welcome_text = (
            f"👋 Assalomu alaykum, {html.escape(username)}!\n\n"
            "🤖 <b>Bot haqida:</b>\n"
            "Bu bot Telegram guruhlarida kalit so'zlarni kuzatib borish va xabarnomalar yuborish uchun mo'ljallangan.\n\n"
            "📋 <b>Imkoniyatlar:</b>\n"
            "• Telegram guruhlarida kalit so'zlarni izlash\n"
            "• Topilgan xabarlarni shaxsiy guruhingizga yo'naltirish\n"
            "• Ko'plab guruhlarni bir vaqtning o'zida kuzatish\n"
            "• Real vaqt rejimida xabarnomalar olish\n\n"
            "⚠️ <b>E'tibor:</b>\n"
            "Bu bot faqat adminlar uchun mo'ljallangan. Agar siz botdan foydalanmoqchi bo'lsangiz, "
            "iltimos admin bilan bog'laning.\n\n"
            "📞 Savol-javoblar uchun adminimizga murojaat qiling:"
        )
        contact_url = (
            f"https://t.me/{config.CONTACT_USERNAME}"
            if config.CONTACT_USERNAME else f"tg://user?id={SUPER_ADMIN_ID}"
        )
        keyboard = [[InlineKeyboardButton("👤 Admin bilan bog'lanish", url=contact_url)]]
        await update.message.reply_text(welcome_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")


async def get_chat_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"📊 ID: {update.effective_chat.id}")


# ================================================================ tugmalar

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    data = query.data

    if not db.is_admin(user_id, SUPER_ADMIN_ID):
        await query.answer("⛔ Ruxsat yo'q", show_alert=True)
        return
    is_super = user_id == SUPER_ADMIN_ID
    if (data in SUPER_ONLY_DATA or data.startswith(SUPER_ONLY_PREFIXES)) and not is_super:
        await query.answer("⛔ Faqat super admin uchun", show_alert=True)
        return
    await query.answer()

    # Qaysi adminning ma'lumotlari bilan ishlayapmiz (super admin "admin xonasida" bo'lsa - o'sha admin)
    aid = context.user_data.get("viewing_admin", user_id)
    api_back = back_button("userbot_api_menu")

    # ----------------------------------------------------- adminlar boshqaruvi
    if data == "add_admin":
        context.user_data["waiting"] = "admin_id"
        await edit(query, "📝 Admin ID yuboring:", back_button())

    elif data == "list_admins":
        admins = db.get_all_admins()
        if admins:
            lines = [f"{i}. {name} — {admin_id}" for i, (admin_id, name) in enumerate(admins, 1)]
            await edit(query, f"📋 Adminlar ro'yxati ({len(admins)}):\n\n" + "\n".join(lines), back_button())
        else:
            await edit(query, "ℹ️ Adminlar yo'q", back_button())

    elif data == "remove_admin":
        admins = db.get_all_admins()
        if admins:
            kb = [[btn(f"🗑 {name}", f"rmadm_{admin_id}")] for admin_id, name in admins]
            kb.append([btn("⬅️ Ortga", "back_to_main")])
            await edit(query, "🗑 O'chirish uchun tanlang:", InlineKeyboardMarkup(kb))
        else:
            await edit(query, "ℹ️ Adminlar yo'q", back_button())

    elif data.startswith("rmadm_"):
        db.remove_admin(int(data.split("_", 1)[1]))
        await edit(query, "✅ Admin o'chirildi!", back_button())

    elif data == "enter_admin_room":
        admins = db.get_all_admins()
        if admins:
            kb = [[btn(f"🚪 {name}", f"viewadm_{admin_id}")] for admin_id, name in admins]
            kb.append([btn("⬅️ Ortga", "back_to_main")])
            await edit(query, "🚪 Admin tanlang:", InlineKeyboardMarkup(kb))
        else:
            await edit(query, "ℹ️ Adminlar yo'q", back_button())

    elif data.startswith("viewadm_"):
        admin_id = int(data.split("_", 1)[1])
        context.user_data["viewing_admin"] = admin_id
        context.user_data["is_super_admin_viewing"] = True
        await edit(query, f"🏠 Admin xonasi ({admin_id}):", admin_keyboard())

    elif data == "back_to_room":
        admin_id = context.user_data.get("viewing_admin")
        context.user_data.pop("waiting", None)
        if admin_id:
            await edit(query, f"🏠 Admin xonasi ({admin_id}):", admin_keyboard())
        else:
            await edit(query, "🔐 Super Admin paneli:", super_admin_keyboard())

    # --------------------------------------------------------- userbotlar
    elif data == "userbot_api_menu":
        await clear_login_state(context, user_id)
        await edit(query, "🤖 Userbotlar boshqaruvi:", userbot_api_keyboard())

    elif data == "add_api":
        await clear_login_state(context, user_id)
        context.user_data["waiting"] = "api_phone"
        await edit(
            query,
            "📱 Userbot uchun telefon raqamni yuboring:\n\n"
            "Format: +998901234567\n\n"
            "Boshqa hech narsa kerak emas — API ID va Hash avtomatik ishlatiladi. "
            "Raqamga Telegram kod yuboradi, uni keyingi qadamda kiritasiz.",
            api_back,
        )

    elif data == "list_apis":
        apis = db.get_all_apis()
        if apis:
            text = "📋 Userbotlar ro'yxati:\n\n"
            for i, api in enumerate(apis, 1):
                state = "✅" if api["is_active"] else "❌"
                text += f"{i}. {state} {api['phone_number']}\n"
                if api.get("display_name"):
                    text += f"   👤 {api['display_name']}\n"
                text += "   " + ("✅ Session mavjud" if api["session_string"] else "❌ Session yo'q") + "\n"
                if api.get("last_check"):
                    text += f"   🕒 Oxirgi tekshiruv: {api['last_check']}\n"
                text += "\n"
            await edit(query, text, api_back)
        else:
            await edit(query, "ℹ️ Userbot yo'q", api_back)

    elif data == "remove_api":
        apis = db.get_all_apis()
        if apis:
            kb = [[btn(f"🗑 {a['phone_number']}", f"rmapi_{a['id']}")] for a in apis]
            kb.append([btn("⬅️ Ortga", "userbot_api_menu")])
            await edit(query, "🗑 O'chirish uchun tanlang:", InlineKeyboardMarkup(kb))
        else:
            await edit(query, "ℹ️ Userbot yo'q", api_back)

    elif data.startswith("rmapi_"):
        db.remove_api(int(data.split("_", 1)[1]))
        await edit(query, "✅ Userbot o'chirildi! (userbot jarayoni uni avtomatik to'xtatadi)", api_back)

    elif data == "check_api":
        apis = db.get_all_apis()
        if apis:
            text = "🔍 Userbotlar holati:\n\n" + userbot_process_status() + "\n\n"
            for api in apis:
                text += f"📱 {api['phone_number']}:\n"
                if api["is_active"] and api["session_string"]:
                    text += "   ✅ Faol\n"
                elif api["session_string"]:
                    text += "   ⚠️ Session bor, lekin faol emas (qayta qo'shing)\n"
                else:
                    text += "   ❌ Session yo'q\n"
                text += "\n"
            kb = InlineKeyboardMarkup([[btn("🔄 Yangilash", "check_api")], [btn("⬅️ Ortga", "userbot_api_menu")]])
            await edit(query, text, kb)
        else:
            await edit(query, "ℹ️ Userbot yo'q", api_back)

    # --------------------------------------------------------- sozlamalar
    elif data == "userbot_settings":
        stop = db.get_setting("userbot_stop_time", "00:00")
        start_time = db.get_setting("userbot_start_time", "02:00")
        enabled = db.get_setting("userbot_schedule_enabled", "true")
        state = "✅ Yoqilgan" if enabled == "true" else "❌ O'chirilgan"
        text = f"⚙️ Userbot sozlamalari:\n\n⏰ Vaqt rejimi: {state} ({config.TIMEZONE})\n"
        if enabled == "true":
            text += f"🌙 To'xtatish vaqti: {stop}\n🌅 Ishga tushirish vaqti: {start_time}\n\n"
        text += "📝 Yangi vaqtlarni kiriting:\nFormat: <code>00:00:02:00</code>\n\nYoki o'chirish uchun: <code>off</code>"
        kb = InlineKeyboardMarkup([
            [btn("❌ Vaqt rejimini o'chirish", "userbot_disable_schedule")],
            [btn("⬅️ Ortga", "back_to_main")],
        ])
        await edit(query, text, kb, parse_mode="HTML")
        context.user_data["waiting"] = "userbot_time"

    elif data == "userbot_disable_schedule":
        db.set_setting("userbot_schedule_enabled", "false")
        context.user_data.pop("waiting", None)
        await edit(query, "✅ Vaqt rejimi o'chirildi! Userbot 24/7 ishlaydi.", back_button())

    elif data == "check_userbot":
        try:
            s = db.get_stats()
            text = (
                "🤖 Bot statistikasi:\n\n"
                f"👥 Adminlar: {s['admins']}\n"
                f"🔑 Kalit so'zlar: {s['keywords']}\n"
                f"🔍 Izlovchi guruhlar: {s['search_groups']}\n"
                f"📢 Shaxsiy guruhlar: {s['private_groups']}\n"
                f"🤖 Faol userbot: {s['active_apis']}/{s['total_apis']}\n\n"
                f"{userbot_process_status()}"
            )
            kb = InlineKeyboardMarkup([[btn("🔄 Yangilash", "check_userbot")], [btn("⬅️ Ortga", "back_to_main")]])
            await edit(query, text, kb)
        except Exception as e:
            logger.exception("Statistika xatosi")
            await edit(query, f"❌ Xatolik: {e}", back_button())

    # ----------------------------------------------------- kalit so'zlar
    elif data == "add_keyword":
        context.user_data["waiting"] = "keyword"
        await edit(query, "📝 Kalit so'z yuboring:", room_back(context))

    elif data == "view_keywords":
        kws = db.get_keywords(aid)
        if kws:
            text = "📋 Kalit so'zlar ro'yxati:\n\n" + "\n".join(f"{i}. {k}" for i, (_, k) in enumerate(kws, 1))
            await edit(query, text + f"\n\n💾 Jami: {len(kws)}", room_back(context))
        else:
            await edit(query, "ℹ️ Kalit so'zlar yo'q", room_back(context))

    elif data == "delete_keyword":
        kws = db.get_keywords(aid)
        if kws:
            kb = [[btn(f"🗑 {k}", f"delkw_{i}")] for i, k in kws]
            kb.append([btn("⬅️ Ortga", "back_to_room" if context.user_data.get("viewing_admin") else "back_to_main")])
            await edit(query, "🗑 O'chirish uchun tanlang:", InlineKeyboardMarkup(kb))
        else:
            await edit(query, "ℹ️ Kalit so'zlar yo'q", room_back(context))

    elif data.startswith("delkw_"):
        db.remove_keyword(int(data.split("_", 1)[1]), admin_id=aid)
        await edit(query, "✅ Kalit so'z o'chirildi!", room_back(context))

    # --------------------------------------------------- shaxsiy guruh
    elif data == "add_private_group":
        context.user_data["waiting"] = "private_group"
        await edit(
            query,
            "📝 Shaxsiy guruh ID sini yuboring (masalan -1001234567890).\n"
            "Ochiq guruh bo'lsa t.me/username havolasi ham bo'ladi.\n\n"
            "⚠️ Bot shu guruhga qo'shilgan bo'lishi shart (ID ni bilish uchun guruhda /id yuboring).",
            room_back(context),
        )

    elif data == "view_private_group":
        name = db.get_private_group_name(aid)
        await edit(query, f"📢 Shaxsiy guruh: {name}" if name else "📢 Shaxsiy guruh yo'q", room_back(context))

    elif data == "delete_private_group":
        name = db.get_private_group_name(aid)
        if name:
            kb = [
                [btn(f"🗑 {name}", f"delpr_{aid}")],
                [btn("⬅️ Ortga", "back_to_room" if context.user_data.get("viewing_admin") else "back_to_main")],
            ]
            await edit(query, "🗑 O'chirish:", InlineKeyboardMarkup(kb))
        else:
            await edit(query, "ℹ️ Shaxsiy guruh yo'q", room_back(context))

    elif data.startswith("delpr_"):
        target = int(data.split("_", 1)[1])
        if target == aid:  # faqat o'zining (yoki ko'rilayotgan adminning) guruhi
            db.remove_private_group(target)
            await edit(query, "✅ Shaxsiy guruh o'chirildi!", room_back(context))

    # --------------------------------------------------- izlovchi guruhlar
    elif data == "add_search_group":
        groups = db.get_search_groups(aid)
        context.user_data["waiting"] = "search_group"
        limit = f"{len(groups)}" if context.user_data.get("is_super_admin_viewing") or is_super else f"{len(groups)}/100"
        await edit(
            query,
            "📝 Izlovchi guruh ID yoki havolasini yuboring:\n\n"
            "• ID: -1001234567890\n"
            "• Havola: https://t.me/guruh_nomi yoki taklif havolasi\n"
            "  (havola bo'lsa userbot guruhga o'zi qo'shilib, ID ni aniqlaydi)\n\n"
            f"📊 Hozirgi: {limit}",
            room_back(context),
        )

    elif data == "view_search_groups":
        groups = db.get_search_groups(aid)
        if groups:
            text = "📋 Izlovchi guruhlar:\n\n" + "\n".join(f"{i}. {name}" for i, (_, name) in enumerate(groups, 1))
            limit = f"{len(groups)}" if context.user_data.get("is_super_admin_viewing") or is_super else f"{len(groups)}/100"
            await edit(query, text + f"\n\n💾 Jami: {limit}", room_back(context))
        else:
            await edit(query, "ℹ️ Izlovchi guruhlar yo'q", room_back(context))

    elif data == "delete_search_group":
        groups = db.get_search_groups(aid)
        if groups:
            kb = [[btn(f"🗑 {name[:40]}", f"delgrp_{gid}")] for gid, name in groups[:90]]
            kb.append([btn("⬅️ Ortga", "back_to_room" if context.user_data.get("viewing_admin") else "back_to_main")])
            await edit(query, "🗑 O'chirish uchun tanlang:", InlineKeyboardMarkup(kb))
        else:
            await edit(query, "ℹ️ Izlovchi guruhlar yo'q", room_back(context))

    elif data.startswith("delgrp_"):
        db.remove_search_group(int(data.split("_", 1)[1]), admin_id=aid)
        await edit(query, "✅ Izlovchi guruh o'chirildi!", room_back(context))

    # ------------------------------------------------------------- bosh menyu
    elif data == "back_to_main":
        context.user_data.pop("waiting", None)
        if is_super:
            await clear_login_state(context, user_id)
            context.user_data.pop("viewing_admin", None)
            context.user_data.pop("is_super_admin_viewing", None)
            await edit(query, "🔐 Super Admin paneli:", super_admin_keyboard())
        else:
            await edit(query, "🏠 Admin paneli:", admin_keyboard())


# ============================================================ matnli xabarlar

async def finish_login(update, context, user_id, result):
    """Muvaffaqiyatli kirishdan keyin sessionni bazaga yozadi."""
    row_id, created = db.upsert_api(config.API_ID, config.API_HASH, result.phone, result.session, result.name)
    context.user_data.pop("waiting", None)
    context.user_data.pop("login_phone", None)
    action = "qo'shildi" if created else "yangilandi"
    await update.message.reply_text(
        f"✅ Userbot muvaffaqiyatli {action}!\n\n"
        f"📱 {result.phone}\n"
        f"👤 {result.name}\n\n"
        "🔄 Userbot jarayoni uni 20-30 soniya ichida avtomatik ulaydi, qayta ishga tushirish shart emas.",
        reply_markup=back_button("userbot_api_menu"),
    )


async def handle_login_steps(update, context, user_id, waiting, text):
    """Userbot qo'shish: telefon -> kod -> (ixtiyoriy) 2FA parol."""
    api_back = back_button("userbot_api_menu")

    if waiting == "api_phone":
        phone = normalize_phone(text)
        if not phone:
            await update.message.reply_text(
                "❌ Telefon raqam noto'g'ri.\n\nMisol: +998901234567", reply_markup=api_back
            )
            return
        await update.message.reply_text(f"⏳ {phone} raqamiga Telegram kod yuboryapti...")
        try:
            await asyncio.wait_for(login.start(user_id, phone), 45)
        except Exception as e:
            logger.warning("Kod yuborishda xato: %r", e)
            context.user_data.pop("waiting", None)
            await update.message.reply_text(f"❌ {describe_error(e)}", reply_markup=api_back)
            return
        context.user_data["waiting"] = "telegram_code"
        context.user_data["login_phone"] = phone
        await update.message.reply_text(
            f"✅ Kod yuborildi: {phone}\n\n"
            "📩 Telegramga kelgan kodni yuboring.\n\n"
            "⚠️ MUHIM: Telegram kodni oddiy yozsangiz, uni bekor qilib qo'yishi mumkin. "
            "Shuning uchun raqamlar orasiga chiziq qo'yib yozing, masalan: 1-2-3-4-5",
            reply_markup=api_back,
        )

    elif waiting == "telegram_code":
        code = re.sub(r"\D", "", text)
        await safe_delete(update.message)  # kod chatda qolmasin
        if len(code) not in (5, 6):
            await update.message.reply_text("❌ Kod 5 yoki 6 raqamdan iborat bo'lishi kerak!", reply_markup=api_back)
            return
        await update.message.reply_text("⏳ Kod tekshirilmoqda...")
        try:
            result = await asyncio.wait_for(login.submit_code(user_id, code), 45)
        except Exception as e:
            logger.warning("Kod tekshirishda xato: %r", e)
            if not is_retryable(e):
                await clear_login_state(context, user_id)
            await update.message.reply_text(f"❌ {describe_error(e)}", reply_markup=api_back)
            return
        if result.status == "password":
            context.user_data["waiting"] = "telegram_password"
            await update.message.reply_text(
                "🔐 Bu akkauntda 2 bosqichli parol (2FA) yoqilgan.\n\nParolni yuboring:",
                reply_markup=api_back,
            )
        else:
            await finish_login(update, context, user_id, result)

    elif waiting == "telegram_password":
        password = text
        await safe_delete(update.message)  # parol chatda qolmasin
        await update.message.reply_text("⏳ Parol tekshirilmoqda...")
        try:
            result = await asyncio.wait_for(login.submit_password(user_id, password), 45)
        except Exception as e:
            logger.warning("Parol tekshirishda xato: %r", e)
            if not is_retryable(e):
                await clear_login_state(context, user_id)
            await update.message.reply_text(f"❌ {describe_error(e)}", reply_markup=api_back)
            return
        await finish_login(update, context, user_id, result)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    user_id = update.effective_user.id
    text = update.message.text.strip()

    if not db.is_admin(user_id, SUPER_ADMIN_ID):
        return

    waiting = context.user_data.get("waiting")
    if not waiting:
        return
    is_super = user_id == SUPER_ADMIN_ID
    aid = context.user_data.get("viewing_admin", user_id)
    unlimited = bool(context.user_data.get("is_super_admin_viewing")) or is_super

    # ----------------------------------------------------------------- super admin
    if waiting in ("api_phone", "telegram_code", "telegram_password"):
        if is_super:
            await handle_login_steps(update, context, user_id, waiting, text)
        return

    if waiting == "admin_id" and is_super:
        try:
            new_id = int(text)
        except ValueError:
            await update.message.reply_text("❌ Noto'g'ri ID format!", reply_markup=back_button())
            return
        try:
            chat = await context.bot.get_chat(new_id)
            name = chat.username or chat.first_name or f"User_{new_id}"
        except Exception:
            name = f"User_{new_id}"
        if db.add_admin(new_id, name):
            await update.message.reply_text(f"✅ Admin qo'shildi!\n\n👤 {name}\n🆔 {new_id}", reply_markup=back_button())
        else:
            await update.message.reply_text("ℹ️ Bu admin allaqachon mavjud!", reply_markup=back_button())
        context.user_data.pop("waiting", None)

    elif waiting == "userbot_time" and is_super:
        if text.lower() == "off":
            db.set_setting("userbot_schedule_enabled", "false")
            await update.message.reply_text("✅ Vaqt rejimi o'chirildi! Userbot 24/7 ishlaydi.", reply_markup=back_button())
            context.user_data.pop("waiting", None)
            return
        m = TIME_RE.match(text)
        if not m:
            await update.message.reply_text("❌ Noto'g'ri format! To'g'ri format: 00:00:02:00", reply_markup=back_button())
            return
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
            await update.message.reply_text("❌ Soat 0-23, daqiqa 0-59 oralig'ida bo'lishi kerak!", reply_markup=back_button())
            return
        stop, start_time = f"{h1:02d}:{m1:02d}", f"{h2:02d}:{m2:02d}"
        db.set_setting("userbot_stop_time", stop)
        db.set_setting("userbot_start_time", start_time)
        db.set_setting("userbot_schedule_enabled", "true")
        await update.message.reply_text(
            f"✅ Vaqt sozlamalari o'rnatildi!\n\n🌙 To'xtatish: {stop}\n🌅 Ishga tushirish: {start_time}",
            reply_markup=back_button(),
        )
        context.user_data.pop("waiting", None)

    # -------------------------------------------------------------- admin xonasi
    elif waiting == "keyword":
        if len(text) > 100:
            await update.message.reply_text("❌ Kalit so'z 100 belgidan oshmasligi kerak!", reply_markup=room_back(context))
            return
        if db.add_keyword(aid, text):
            await update.message.reply_text(f"✅ Kalit so'z qo'shildi: {text}", reply_markup=room_back(context))
        else:
            await update.message.reply_text("ℹ️ Bu kalit so'z allaqachon mavjud!", reply_markup=room_back(context))
        context.user_data.pop("waiting", None)

    elif waiting == "private_group":
        group_id, name = None, None
        if is_link(text):
            m = PUBLIC_LINK_RE.match(normalize_link(text))
            if not m:
                await update.message.reply_text(
                    "❌ Yopiq guruh havolasidan ID ni aniqlab bo'lmaydi.\n"
                    "Guruh ID sini yuboring (botni guruhga qo'shib, /id yuboring).",
                    reply_markup=room_back(context),
                )
                return
            try:
                chat = await context.bot.get_chat("@" + m.group(1))
                group_id, name = chat.id, chat.title or m.group(1)
            except Exception:
                await update.message.reply_text(
                    "❌ Guruh topilmadi yoki bot unga qo'shilmagan. Botni guruhga qo'shing va ID yuboring.",
                    reply_markup=room_back(context),
                )
                return
        else:
            try:
                group_id = int(text)
            except ValueError:
                await update.message.reply_text("❌ Noto'g'ri ID format!", reply_markup=room_back(context))
                return
            try:
                chat = await context.bot.get_chat(group_id)
                name = chat.title or f"Guruh {group_id}"
            except Exception:
                name = f"Guruh {group_id}"
        db.add_private_group(aid, group_id=group_id, group_name=name)
        await update.message.reply_text(f"✅ Shaxsiy guruh qo'shildi: {name}", reply_markup=room_back(context))
        context.user_data.pop("waiting", None)

    elif waiting == "search_group":
        if is_link(text):
            link = normalize_link(text)
            ok, msg = db.add_search_group(
                aid, SUPER_ADMIN_ID, group_link=link, group_name=link, bypass_limit=unlimited
            )
            if ok:
                msg += " (userbot guruhga qo'shilib, ID ni 1-2 daqiqada aniqlaydi)"
            await update.message.reply_text(f"{'✅' if ok else '❌'} {msg}", reply_markup=room_back(context))
        else:
            try:
                group_id = int(text)
            except ValueError:
                await update.message.reply_text("❌ Noto'g'ri ID format!", reply_markup=room_back(context))
                return
            try:
                chat = await context.bot.get_chat(group_id)
                name = chat.title or f"Guruh {group_id}"
            except Exception:
                name = f"Guruh {group_id}"
            ok, msg = db.add_search_group(
                aid, SUPER_ADMIN_ID, group_id=group_id, group_name=name, bypass_limit=unlimited
            )
            await update.message.reply_text(f"{'✅' if ok else '❌'} {msg}: {name}", reply_markup=room_back(context))
        context.user_data.pop("waiting", None)


# ================================================== guruhdagi xabarlar (bot a'zo bo'lsa)

async def check_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    msg = update.message.text
    group_id = update.message.chat.id
    sender = update.message.from_user
    if not sender:
        return
    user_id = sender.id
    username = sender.username or sender.first_name or "Unknown"
    group_name = update.message.chat.title or "Unknown"

    for m in db.check_keywords_in_message(group_id, msg):
        if not m["private_group_id"]:
            continue
        profile_url = f"https://t.me/{sender.username}" if sender.username else f"tg://user?id={user_id}"
        text = (
            "🔍 Kalit so'z topildi! (Bot)\n\n"
            f"📢 Guruh: {group_name}\n"
            f"👤 User: {username}\n"
            f"🆔 ID: {user_id}\n"
            f"🔑 Kalit so'z: {m['keyword']}\n\n"
            f"💬 Xabar:\n{msg[:500]}"
        )
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("👤 Profil", url=profile_url)]])
        try:
            await context.bot.send_message(chat_id=m["private_group_id"], text=text, reply_markup=markup)
        except BadRequest as e:
            if "button" in str(e).lower() or "privacy" in str(e).lower():
                try:  # tugmasiz qayta yuboramiz
                    await context.bot.send_message(chat_id=m["private_group_id"], text=text)
                except Exception as e2:
                    logger.error("Xabar yuborishda xato: %s", e2)
            else:
                logger.error("Xabar yuborishda xato: %s", e)
        except Exception as e:
            logger.error("Xabar yuborishda xato: %s", e)


async def error_handler(update, context: ContextTypes.DEFAULT_TYPE):
    if isinstance(context.error, Conflict):
        logger.warning("⚠️ Conflict: shu token bilan boshqa bot nusxasi ishlayapti (deploy vaqtida vaqtincha normal).")
        return
    logger.error("Kutilmagan xato: %s", context.error, exc_info=context.error)


# ======================================================================= main

def main():
    db.init_db()

    # Birinchi ishga tushirishdagi standart sozlamalar
    for key, value in (
        ("userbot_stop_time", "00:00"),
        ("userbot_start_time", "02:00"),
        ("userbot_schedule_enabled", "true"),
    ):
        if db.get_setting(key) is None:
            db.set_setting(key, value)

    app = Application.builder().token(config.BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", get_chat_id))
    app.add_handler(CallbackQueryHandler(button_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, handle_text))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.GROUPS, check_group_message))
    app.add_error_handler(error_handler)

    logger.info("🚀 Bot ishga tushmoqda...")
    app.run_polling(drop_pending_updates=True)
    logger.info("⛔ Bot to'xtatildi")


if __name__ == "__main__":
    main()
