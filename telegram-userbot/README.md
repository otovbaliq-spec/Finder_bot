# Telegram kalit so'z kuzatuvchi bot + userbot

Guruhlardagi xabarlarda kalit so'zlarni topib, shaxsiy guruhga xabarnoma yuboradi.

- `bot.py` — boshqaruv boti (super admin / adminlar paneli)
- `userbot.py` — Telethon userbot (guruhlarni kuzatadi, akkauntlarni avtomatik ulaydi)
- `database.py` — SQLite bazasi
- `telegram_auth.py` — telefon raqam + kod orqali akkauntga kirish
- `schedule.py` — userbot ish vaqti jadvali
- `config.py` — `.env` dan sozlamalarni o'qiydi

## O'rnatish

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # Windows: copy .env.example .env
```

`.env` faylini to'ldiring:

| Kalit | Qayerdan olinadi |
|---|---|
| `BOT_TOKEN` | @BotFather |
| `SUPER_ADMIN_ID` | @userinfobot |
| `API_ID`, `API_HASH` | https://my.telegram.org → API development tools (**bir marta**) |

## Ishga tushirish (ikkita alohida jarayon)

```bash
python bot.py
python userbot.py
```

## Userbot qo'shish (super admin)

1. Botda `/start` → **🤖 Userbotlar** → **➕ Userbot qo'shish**
2. Faqat **telefon raqam** yuboriladi (`+998901234567` yoki `901234567`)
3. Telegram yuborgan **kod** kiritiladi (xavfsizlik uchun `1-2-3-4-5` ko'rinishida)
4. Akkauntda 2FA bo'lsa, faqat shunda parol so'raladi

API ID / API HASH so'ralmaydi — `.env` dagi umumiy qiymatlar ishlatiladi.
Userbot jarayoni yangi akkauntni 20–30 soniyada **o'zi** ulaydi, qayta ishga tushirish shart emas.

## Guruhlar

- Izlovchi guruhni ID yoki havola (`https://t.me/...`, taklif havolasi) bilan qo'shish mumkin.
  Havola bo'lsa, userbot guruhga o'zi qo'shilib ID ni aniqlaydi.
- Shaxsiy guruh (xabarnoma boradigan joy): bot shu guruhga a'zo bo'lishi shart.
- Bot ham, userbot ham bir guruhda bo'lsa, xabarnoma ikki marta kelishi mumkin — kuzatiladigan
  guruhlarda faqat userbot akkaunti bo'lishi yetarli.

## Gitga yuklash

```bash
git init
git add .
git status                      # .env va *.db ro'yxatda BO'LMASLIGI kerak
git commit -m "Telegram userbot: birinchi versiya"
git branch -M main
git remote add origin https://github.com/<foydalanuvchi>/<repo>.git
git push -u origin main
```

## Xavfsizlik

- `.env` va `userbot.db` (ichida akkaunt sessiyalari bor) hech qachon gitga yuklanmasin — `.gitignore` buni oldini oladi.
- Token oshkor bo'lib qolsa, @BotFather → `/revoke` orqali darhol yangilang.

## Railway'ga joylash

1. Repo ildizida `bot.py`, `requirements.txt`, `run.py` turishi kerak (yoki Settings → Root Directory ni papkaga qo'ying).
2. Variables bo'limiga qo'lda kiriting: `BOT_TOKEN`, `SUPER_ADMIN_ID`, `API_ID`, `API_HASH`, `TIMEZONE`.
3. Volume qo'shing (mount path: `/data`) va `DB_PATH=/data/userbot.db` variable'ini qo'ying — aks holda har deployda baza (akkaunt sessiyalari) o'chib ketadi.
4. Start Command: `python run.py` (bot va userbot bitta servisda, bitta bazani ishlatadi).

> Python 3.12 kerak (`.python-version` faylida ko'rsatilgan): python-telegram-bot 13.x Python 3.13 da ishlamaydi.
> Railway'da kerak bo'lsa Variables ga `RAILPACK_PYTHON_VERSION=3.12` ham qo'shing.
