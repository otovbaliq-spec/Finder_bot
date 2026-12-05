"""Loyiha sozlamalari. Barcha maxfiy ma'lumotlar .env faylidan o'qiladi."""
import os
import sys
from datetime import timedelta, timezone

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        sys.exit(
            f"❌ .env faylida {name} ko'rsatilmagan.\n"
            f"   .env.example faylidan .env nusxa oling va to'ldiring."
        )
    return value


def _required_int(name: str) -> int:
    value = _required(name)
    try:
        return int(value)
    except ValueError:
        sys.exit(f"❌ .env faylidagi {name} butun son bo'lishi kerak.")


# Bot (BotFather bergan token) va super admin Telegram ID
BOT_TOKEN = _required("BOT_TOKEN")
SUPER_ADMIN_ID = _required_int("SUPER_ADMIN_ID")

# BITTA umumiy API ID / API HASH (https://my.telegram.org dan bir marta olinadi).
# Barcha userbot akkauntlar shu ilova ma'lumotlari bilan ishlaydi,
# shuning uchun super admin faqat telefon raqam va kodni kiritadi.
API_ID = _required_int("API_ID")
API_HASH = _required("API_HASH")

DB_PATH = os.getenv("DB_PATH", "userbot.db").strip() or "userbot.db"
TIMEZONE = os.getenv("TIMEZONE", "Asia/Tashkent").strip() or "Asia/Tashkent"

# Ixtiyoriy: oddiy foydalanuvchilar "Admin bilan bog'lanish" tugmasi uchun username
CONTACT_USERNAME = os.getenv("CONTACT_USERNAME", "").strip().lstrip("@")

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo(TIMEZONE)
except Exception:  # tzdata o'rnatilmagan bo'lsa (Windows) - Toshkent vaqti (UTC+5)
    TZ = timezone(timedelta(hours=5))
