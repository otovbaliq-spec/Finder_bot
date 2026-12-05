"""
Userbot (Telethon): guruhlardagi xabarlarni kuzatadi va kalit so'z topilsa
shaxsiy guruhga bot orqali xabar yuboradi.

Bazadagi userbot akkauntlar har ~20 soniyada tekshiriladi: yangi qo'shilgani avtomatik ulanadi,
o'chirilgani avtomatik to'xtatiladi - qayta ishga tushirish shart emas.
"""
import asyncio
import logging
import re
import time
from collections import OrderedDict
from datetime import datetime

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, RetryAfter, TelegramError
from telethon import TelegramClient, errors, events, functions, utils
from telethon.sessions import StringSession
from telethon.tl import types

import config
import database as db
from schedule import schedule_allows

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
    handlers=[logging.StreamHandler(), logging.FileHandler("userbot.log", encoding="utf-8")],
)
logging.getLogger("httpx").setLevel(logging.WARNING)  # URL ichida bot tokeni bor - logga yozilmasin
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

POLL_INTERVAL = 20        # bazani tekshirish oralig'i (soniya)
RESOLVE_INTERVAL = 30     # havolalarni ID ga aylantirish oralig'i
HEALTH_INTERVAL = 300     # akkaunt sessiyasini tekshirish oralig'i
RESOLVE_RETRY_AFTER = 120 # xato bo'lgan havolani qayta urinish oralig'i
SEEN_LIMIT = 5000

FATAL_AUTH_ERRORS = (
    errors.AuthKeyUnregisteredError,
    errors.AuthKeyDuplicatedError,
    errors.SessionRevokedError,
    errors.SessionExpiredError,
    errors.UserDeactivatedError,
    errors.UserDeactivatedBanError,
)

JOIN_ERRORS = {
    "InviteHashExpiredError": "taklif havolasi eskirgan",
    "InviteHashInvalidError": "taklif havolasi noto'g'ri",
    "InviteRequestSentError": "qo'shilish so'rovi yuborildi, guruh admini tasdiqlashi kerak",
    "ChannelsTooMuchError": "akkaunt juda ko'p guruh/kanalga a'zo (limit to'lgan)",
    "UserBannedInChannelError": "akkaunt bu guruhdan bloklangan",
    "ChannelPrivateError": "guruh yopiq yoki akkaunt kira olmaydi",
    "ChannelInvalidError": "guruh topilmadi",
    "UsernameNotOccupiedError": "bunday username mavjud emas",
    "UsernameInvalidError": "username noto'g'ri",
    "InviteRequestSentError ": "so'rov yuborildi",
}

INVITE_RE = re.compile(r"(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)([A-Za-z0-9_-]+)", re.I)
USERNAME_RE = re.compile(
    r"(?:t\.me|telegram\.me|telegram\.dog)/([A-Za-z][A-Za-z0-9_]{3,})(?:/\d+)?/?(?:\?.*)?$", re.I
)

bot = Bot(token=config.BOT_TOKEN)
monitored_ids = set()
seen_messages = OrderedDict()  # bir xil xabar bir nechta akkauntdan kelsa, bir marta ishlov berish


# ================================================================== xabar yuborish

async def send_notification(private_group_id, group_name, display_name, user_id,
                            keyword, msg_text, profile_url, msg_url):
    if len(msg_text) > 500:
        msg_text = msg_text[:500] + "..."

    text = (
        "🔍 Kalit so'z topildi! (Userbot)\n\n"
        f"📢 Guruh: {group_name}\n"
        f"👤 User: {display_name}\n"
        f"🆔 ID: {user_id}\n"
        f"🔑 Kalit so'z: {keyword}\n\n"
        f"💬 Xabar:\n{msg_text}"
    )

    buttons = []
    if profile_url:
        buttons.append([InlineKeyboardButton("👤 Profil", url=profile_url)])
    if msg_url:
        buttons.append([InlineKeyboardButton("🔗 Xabarga o'tish", url=msg_url)])
    markup = InlineKeyboardMarkup(buttons) if buttons else None

    for _ in range(3):
        try:
            await bot.send_message(chat_id=private_group_id, text=text, reply_markup=markup)
            logger.info("✅ Xabar yuborildi: %s, kalit: %s", group_name, keyword)
            return True
        except RetryAfter as e:
            delay = e.retry_after
            delay = delay.total_seconds() if hasattr(delay, "total_seconds") else delay
            await asyncio.sleep(float(delay) + 1)
        except BadRequest as e:
            low = str(e).lower()
            if markup and ("button" in low or "privacy" in low):
                markup = None  # tugma sabab bo'lsa, tugmasiz yuboramiz
                continue
            logger.error("❌ Telegram xato (chat %s): %s", private_group_id, e)
            return False
        except TelegramError as e:
            logger.error("❌ Telegram xato (chat %s): %s", private_group_id, e)
            return False
    return False


async def notify_super_admin(text):
    try:
        await bot.send_message(chat_id=config.SUPER_ADMIN_ID, text=text)
    except Exception as e:
        logger.warning("Super adminga xabar yuborib bo'lmadi: %s", e)


# ================================================================== xabarni qayta ishlash

def build_message_url(chat, chat_id, message_id):
    username = getattr(chat, "username", None)
    if username:
        return f"https://t.me/{username}/{message_id}"
    if chat_id <= -1000000000000:
        return f"https://t.me/c/{str(-chat_id)[3:]}/{message_id}"
    return None


async def on_message(event):
    try:
        chat_id = event.chat_id
        if chat_id not in monitored_ids:
            return

        msg_text = event.raw_text
        if not msg_text:
            return

        key = (chat_id, event.id)
        if key in seen_messages:
            return
        seen_messages[key] = time.time()
        while len(seen_messages) > SEEN_LIMIT:
            seen_messages.popitem(last=False)

        matches = db.check_keywords_in_message(chat_id, msg_text)
        if not matches:
            return

        chat = await event.get_chat()
        group_name = getattr(chat, "title", None) or "Unknown"

        sender = await event.get_sender()
        user_id = getattr(sender, "id", 0) or 0
        sender_username = getattr(sender, "username", None)
        display_name = (
            sender_username
            or getattr(sender, "first_name", None)
            or getattr(sender, "title", None)
            or "Anonim"
        )
        if sender_username:
            profile_url = f"https://t.me/{sender_username}"
        elif user_id:
            profile_url = f"tg://user?id={user_id}"
        else:
            profile_url = None
        msg_url = build_message_url(chat, chat_id, event.id)

        logger.info("🔍 %s: %d ta kalit so'z topildi (%s)", group_name, len(matches), display_name)

        for match in matches:
            if match["private_group_id"]:
                await send_notification(
                    match["private_group_id"], group_name, display_name, user_id,
                    match["keyword"], msg_text, profile_url, msg_url,
                )
    except Exception:
        logger.exception("❌ Handler xato")


# ================================================================== havolani ID ga aylantirish

async def resolve_group_link(client, link):
    """t.me havolasidan guruh ID va nomini aniqlaydi (kerak bo'lsa guruhga qo'shiladi)."""
    link = link.strip()

    m = INVITE_RE.search(link)
    if m:
        invite_hash = m.group(1)
        info = await client(functions.messages.CheckChatInviteRequest(invite_hash))
        if isinstance(info, types.ChatInviteAlready):
            chat = info.chat
        else:
            updates = await client(functions.messages.ImportChatInviteRequest(invite_hash))
            chat = updates.chats[0]
        return utils.get_peer_id(chat), getattr(chat, "title", None)

    m = USERNAME_RE.search(link)
    if m:
        entity = await client.get_entity(m.group(1))
        if isinstance(entity, types.Channel):
            try:
                await client(functions.channels.JoinChannelRequest(entity))
            except errors.UserAlreadyParticipantError:
                pass
        return utils.get_peer_id(entity), getattr(entity, "title", None)

    raise ValueError("Havola formati noto'g'ri")


# ================================================================== akkauntlar puli

class ClientPool:
    def __init__(self):
        self.clients = {}       # db row id -> {"client", "session", "phone", "handler"}
        self._resolve_tries = {}  # guruh row id -> oxirgi urinish vaqti
        self._notified = set()    # xato haqida allaqachon xabar berilgan guruhlar

    async def start_client(self, row):
        row_id, phone = row["id"], row["phone_number"]
        client = TelegramClient(
            StringSession(row["session_string"]),
            int(row["api_id"]),
            row["api_hash"],
            connection_retries=-1,
            retry_delay=5,
            auto_reconnect=True,
        )
        try:
            await asyncio.wait_for(client.connect(), timeout=60)
            if not await client.is_user_authorized():
                logger.error("❌ Session yaroqsiz: %s", phone)
                db.update_api_status(row_id, 0)
                await client.disconnect()
                await notify_super_admin(
                    f"⚠️ Userbot sessiyasi yaroqsiz: {phone}\nBotdan qayta qo'shing (Userbotlar → Userbot qo'shish)."
                )
                return
            me = await client.get_me()
            name = " ".join(filter(None, [me.first_name, me.last_name])) or me.username or phone
            client.add_event_handler(on_message, events.NewMessage(incoming=True))
            self.clients[row_id] = {"client": client, "session": row["session_string"], "phone": phone}
            db.update_api_status(row_id, 1)
            db.set_api_display_name(row_id, name)
            logger.info("✅ Ulandi: %s (%s)", phone, name)
        except FATAL_AUTH_ERRORS as e:
            logger.error("❌ Akkaunt yaroqsiz (%s): %r", phone, e)
            db.update_api_status(row_id, 0)
            await self._safe_disconnect(client)
            await notify_super_admin(f"⚠️ Userbot ishlamayapti: {phone}\nSabab: {type(e).__name__}\nQayta qo'shing.")
        except Exception as e:
            # Tarmoq xatosi bo'lishi mumkin: faolsizlantirmaymiz, keyingi aylanishda qayta uriniladi
            logger.error("❌ Ulanishda xato (%s): %r", phone, e)
            await self._safe_disconnect(client)

    @staticmethod
    async def _safe_disconnect(client):
        try:
            await client.disconnect()
        except Exception:
            pass

    async def stop_client(self, row_id):
        info = self.clients.pop(row_id, None)
        if not info:
            return
        try:
            info["client"].remove_event_handler(on_message)
        except Exception:
            pass
        await self._safe_disconnect(info["client"])
        logger.info("⛔ To'xtatildi: %s", info["phone"])

    async def stop_all(self):
        for row_id in list(self.clients):
            await self.stop_client(row_id)

    async def sync(self, rows):
        """Bazadagi faol akkauntlar bilan ishlayotgan klientlarni moslashtiradi."""
        wanted = {r["id"]: r for r in rows if r.get("session_string")}
        for row_id in list(self.clients):
            row = wanted.get(row_id)
            if row is None or row["session_string"] != self.clients[row_id]["session"]:
                await self.stop_client(row_id)
        for row_id, row in wanted.items():
            if row_id not in self.clients:
                await self.start_client(row)

    async def health_check(self):
        for row_id in list(self.clients):
            info = self.clients[row_id]
            client = info["client"]
            try:
                if not client.is_connected():
                    await asyncio.wait_for(client.connect(), timeout=60)
                await asyncio.wait_for(client.get_me(), timeout=30)
            except FATAL_AUTH_ERRORS as e:
                logger.error("❌ Sessiya bekor qilingan (%s): %r", info["phone"], e)
                db.update_api_status(row_id, 0)
                await self.stop_client(row_id)
                await notify_super_admin(
                    f"⚠️ Userbot sessiyasi bekor qilindi: {info['phone']}\nQayta qo'shing."
                )
            except Exception as e:
                logger.warning("⚠️ Tekshiruv xatosi (%s): %r", info["phone"], e)

    async def resolve_links(self):
        """Havola bilan qo'shilgan izlovchi guruhlarning ID sini aniqlaydi."""
        if not self.clients:
            return
        pending = db.get_unresolved_search_groups()
        if not pending:
            return
        client = next(iter(self.clients.values()))["client"]
        now = time.time()
        for item in pending:
            if now - self._resolve_tries.get(item["id"], 0) < RESOLVE_RETRY_AFTER:
                continue
            self._resolve_tries[item["id"]] = now
            try:
                group_id, title = await resolve_group_link(client, item["group_link"])
                db.set_search_group_resolved(item["id"], group_id, title)
                logger.info("🔗 Havola aniqlandi: %s -> %s", item["group_link"], group_id)
                await notify_super_admin(f"✅ Userbot guruhga qo'shildi: {title or item['group_link']}")
            except errors.FloodWaitError as e:
                logger.warning("⏳ FloodWait %ss, havolalar keyinroq qayta uriniladi", e.seconds)
                break
            except Exception as e:
                reason = JOIN_ERRORS.get(type(e).__name__) or str(e) or type(e).__name__
                logger.warning("⚠️ Guruhga qo'shilib bo'lmadi (%s): %r", item["group_link"], e)
                if item["id"] not in self._notified:
                    self._notified.add(item["id"])
                    await notify_super_admin(
                        f"⚠️ Userbot guruhga qo'shila olmadi:\n{item['group_link']}\n\nSabab: {reason}"
                    )
            await asyncio.sleep(3)


# ================================================================== asosiy sikl

def schedule_allows_now():
    now = datetime.now(config.TZ)
    return schedule_allows(
        db.get_setting("userbot_schedule_enabled", "true"),
        db.get_setting("userbot_stop_time", "00:00"),
        db.get_setting("userbot_start_time", "02:00"),
        now,
    )


async def main():
    global monitored_ids

    logger.info("=" * 60)
    logger.info("🤖 USERBOT ISHGA TUSHMOQDA")
    logger.info("=" * 60)
    db.init_db()
    await bot.initialize()

    pool = ClientPool()
    last_resolve = 0.0
    last_health = 0.0

    try:
        while True:
            try:
                if schedule_allows_now():
                    db.set_setting("userbot_state", "active")
                    await pool.sync(db.get_active_apis())
                    monitored_ids = db.get_monitored_group_ids()

                    now = time.time()
                    if now - last_resolve >= RESOLVE_INTERVAL:
                        last_resolve = now
                        await pool.resolve_links()
                        monitored_ids = db.get_monitored_group_ids()
                    if now - last_health >= HEALTH_INTERVAL:
                        last_health = now
                        await pool.health_check()
                else:
                    if pool.clients:
                        logger.info("🌙 Jadval bo'yicha to'xtatilmoqda...")
                        await pool.stop_all()
                    db.set_setting("userbot_state", "paused")

                db.set_setting("userbot_heartbeat", int(time.time()))
                db.set_setting("userbot_connected", len(pool.clients))
            except Exception:
                logger.exception("❌ Asosiy siklda xato")
            await asyncio.sleep(POLL_INTERVAL)
    finally:
        await pool.stop_all()
        try:
            await bot.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("⛔ Userbot to'xtatildi (Ctrl+C)")
