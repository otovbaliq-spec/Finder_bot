"""
Userbot akkauntga kirish (login) jarayoni.

Super admin faqat telefon raqam va Telegram yuborgan kodni kiritadi.
API ID / API HASH .env fayldan avtomatik olinadi (config.py).
Agar akkauntda 2 bosqichli parol (2FA) yoqilgan bo'lsa, oxirida parol ham so'raladi.
"""
import asyncio
import concurrent.futures
import logging
import threading
import time
from dataclasses import dataclass
from typing import Optional

from telethon import TelegramClient, errors
from telethon.sessions import StringSession

import config

logger = logging.getLogger(__name__)

CODE_TTL = 300  # kutish muddati (soniya)


class AsyncRunner:
    """
    Bitta doimiy asyncio loop (alohida oqimda). Telethon klienti bir loop'da
    yaratilib, shu loop'da ishlatilishi shart - eski kodning asosiy xatosi shu edi.
    """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="telethon-loop", daemon=True)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro, timeout=60):
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise


class LoginExpired(Exception):
    """Kod kutish muddati tugagan yoki jarayon boshlanmagan."""


@dataclass
class LoginResult:
    status: str                  # "ok" yoki "password"
    phone: str
    session: Optional[str] = None
    name: Optional[str] = None


class LoginManager:
    def __init__(self):
        self._pending = {}

    async def _drop(self, admin_id):
        pending = self._pending.pop(admin_id, None)
        if pending:
            try:
                await pending["client"].disconnect()
            except Exception:
                pass

    async def _get(self, admin_id):
        pending = self._pending.get(admin_id)
        if not pending or time.time() - pending["ts"] > CODE_TTL:
            await self._drop(admin_id)
            raise LoginExpired()
        return pending

    async def start(self, admin_id, phone):
        """Telefon raqamga Telegram orqali kod yuboradi."""
        await self._drop(admin_id)
        client = TelegramClient(StringSession(), config.API_ID, config.API_HASH)
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
        except BaseException:
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        self._pending[admin_id] = {
            "client": client,
            "phone": phone,
            "hash": sent.phone_code_hash,
            "ts": time.time(),
        }

    async def submit_code(self, admin_id, code):
        pending = await self._get(admin_id)
        try:
            await pending["client"].sign_in(
                phone=pending["phone"], code=code, phone_code_hash=pending["hash"]
            )
        except errors.SessionPasswordNeededError:
            return LoginResult("password", pending["phone"])
        except errors.PhoneCodeInvalidError:
            raise  # qayta urinib ko'rish mumkin, jarayon saqlanadi
        except BaseException:
            await self._drop(admin_id)
            raise
        return await self._finish(admin_id)

    async def submit_password(self, admin_id, password):
        pending = await self._get(admin_id)
        try:
            await pending["client"].sign_in(password=password)
        except errors.PasswordHashInvalidError:
            raise
        except BaseException:
            await self._drop(admin_id)
            raise
        return await self._finish(admin_id)

    async def _finish(self, admin_id):
        pending = self._pending[admin_id]
        client = pending["client"]
        try:
            me = await client.get_me()
            session = client.session.save()
        finally:
            await self._drop(admin_id)
        name = " ".join(filter(None, [me.first_name, me.last_name])) or me.username or pending["phone"]
        return LoginResult("ok", pending["phone"], session, name)

    async def cancel(self, admin_id):
        await self._drop(admin_id)

    def has_pending(self, admin_id) -> bool:
        return admin_id in self._pending


def is_retryable(error) -> bool:
    """Xato shunday bo'lsa, foydalanuvchi qayta kiritishi mumkin (jarayon saqlanadi)."""
    return isinstance(error, (errors.PhoneCodeInvalidError, errors.PasswordHashInvalidError))


def describe_error(error) -> str:
    """Xatoni foydalanuvchiga tushunarli o'zbekcha matnga aylantiradi."""
    if isinstance(error, errors.PhoneNumberInvalidError):
        return "Telefon raqam noto'g'ri. Misol: +998901234567"
    if isinstance(error, errors.PhoneNumberBannedError):
        return "Bu telefon raqam Telegram tomonidan bloklangan."
    if isinstance(error, errors.PhoneNumberFloodError):
        return "Bu raqamga juda ko'p kod so'raldi. Birozdan keyin urinib ko'ring."
    if isinstance(error, errors.FloodWaitError):
        minutes = max(1, int(getattr(error, "seconds", 60)) // 60)
        return f"Telegram cheklovi: taxminan {minutes} daqiqadan keyin urinib ko'ring."
    if isinstance(error, (errors.ApiIdInvalidError, errors.ApiIdPublishedFloodError)):
        return "API_ID / API_HASH noto'g'ri. .env faylidagi qiymatlarni tekshiring."
    if isinstance(error, errors.PhoneCodeInvalidError):
        return "Kod noto'g'ri. Qaytadan kiriting."
    if isinstance(error, (errors.PhoneCodeExpiredError, errors.PhoneCodeEmptyError)):
        return "Kod eskirgan. Jarayonni boshidan boshlang."
    if isinstance(error, errors.PasswordHashInvalidError):
        return "2 bosqichli parol noto'g'ri. Qaytadan kiriting."
    if isinstance(error, LoginExpired):
        return "Jarayon muddati tugagan. Qaytadan boshlang."
    if isinstance(error, (asyncio.TimeoutError, concurrent.futures.TimeoutError, TimeoutError)):
        return "Telegram javob bermadi (vaqt tugadi). Qaytadan urinib ko'ring."
    return f"Kutilmagan xatolik: {error}"
