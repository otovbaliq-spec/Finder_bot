"""SQLite ma'lumotlar bazasi bilan ishlash (bot.py va userbot.py ikkalasi ishlatadi)."""
import sqlite3
from datetime import datetime

import config


def _now() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _query(sql, params=(), one=False):
    conn = get_db()
    try:
        cur = conn.execute(sql, params)
        return cur.fetchone() if one else cur.fetchall()
    finally:
        conn.close()


def _execute(sql, params=()):
    conn = get_db()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur
    finally:
        conn.close()


def init_db():
    conn = get_db()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        c = conn.cursor()

        c.execute("""CREATE TABLE IF NOT EXISTS admins (
            admin_id INTEGER PRIMARY KEY,
            username TEXT,
            added_date TEXT
        )""")

        c.execute("""CREATE TABLE IF NOT EXISTS keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            keyword TEXT,
            FOREIGN KEY (admin_id) REFERENCES admins(admin_id)
        )""")

        c.execute("""CREATE TABLE IF NOT EXISTS search_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            group_id INTEGER,
            group_link TEXT,
            group_name TEXT,
            FOREIGN KEY (admin_id) REFERENCES admins(admin_id)
        )""")

        c.execute("""CREATE TABLE IF NOT EXISTS private_groups (
            admin_id INTEGER PRIMARY KEY,
            group_id INTEGER,
            group_link TEXT,
            group_name TEXT,
            FOREIGN KEY (admin_id) REFERENCES admins(admin_id)
        )""")

        c.execute("""CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )""")

        c.execute("""CREATE TABLE IF NOT EXISTS userbot_apis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_id INTEGER,
            api_hash TEXT,
            phone_number TEXT,
            session_string TEXT,
            is_active INTEGER DEFAULT 1,
            added_date TEXT,
            last_check TEXT,
            display_name TEXT
        )""")

        # Eski bazalar uchun: display_name ustuni bo'lmasa qo'shamiz
        cols = [r["name"] for r in c.execute("PRAGMA table_info(userbot_apis)").fetchall()]
        if "display_name" not in cols:
            c.execute("ALTER TABLE userbot_apis ADD COLUMN display_name TEXT")

        c.execute("CREATE INDEX IF NOT EXISTS idx_keywords_admin ON keywords(admin_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_search_groups_gid ON search_groups(group_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_search_groups_admin ON search_groups(admin_id)")
        conn.commit()
    finally:
        conn.close()


# ----------------------------------------------------------------- yordamchi

def chat_id_variants(chat_id) -> set:
    """
    Telegram guruh ID si turli ko'rinishda bo'lishi mumkin: 1234567890, -1234567890, -1001234567890.
    Hammasini bir xil guruh deb hisoblash uchun uchala variantni qaytaradi.
    """
    digits = str(abs(int(chat_id)))
    if digits.startswith("100") and len(digits) >= 13:
        digits = digits[3:]
    bare = int(digits)
    return {bare, -bare, int("-100" + digits)}


# --------------------------------------------------------------------- adminlar

def is_admin(user_id, super_admin_id) -> bool:
    if user_id == super_admin_id:
        return True
    return _query("SELECT admin_id FROM admins WHERE admin_id = ?", (user_id,), one=True) is not None


def add_admin(admin_id, username) -> bool:
    try:
        _execute(
            "INSERT INTO admins (admin_id, username, added_date) VALUES (?, ?, ?)",
            (admin_id, username, _now()),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def get_all_admins():
    return [(r["admin_id"], r["username"]) for r in _query("SELECT admin_id, username FROM admins")]


def remove_admin(admin_id):
    conn = get_db()
    try:
        for table in ("keywords", "search_groups", "private_groups", "admins"):
            conn.execute(f"DELETE FROM {table} WHERE admin_id = ?", (admin_id,))
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------ kalit so'zlar

def add_keyword(admin_id, keyword) -> bool:
    keyword = keyword.strip()
    if not keyword:
        return False
    existing = {k.lower() for _, k in get_keywords(admin_id)}
    if keyword.lower() in existing:
        return False
    _execute("INSERT INTO keywords (admin_id, keyword) VALUES (?, ?)", (admin_id, keyword))
    return True


def get_keywords(admin_id):
    rows = _query("SELECT id, keyword FROM keywords WHERE admin_id = ? ORDER BY id", (admin_id,))
    return [(r["id"], r["keyword"]) for r in rows]


def remove_keyword(keyword_id, admin_id=None):
    if admin_id is None:
        _execute("DELETE FROM keywords WHERE id = ?", (keyword_id,))
    else:
        _execute("DELETE FROM keywords WHERE id = ? AND admin_id = ?", (keyword_id, admin_id))


# ------------------------------------------------------------- izlovchi guruhlar

def add_search_group(admin_id, super_admin_id, group_id=None, group_link=None,
                     group_name=None, bypass_limit=False):
    if not bypass_limit and admin_id != super_admin_id:
        count = _query(
            "SELECT COUNT(*) AS cnt FROM search_groups WHERE admin_id = ?", (admin_id,), one=True
        )["cnt"]
        if count >= 100:
            return False, "Limit to'lgan (100/100)"

    if group_id is not None:
        variants = tuple(chat_id_variants(group_id))
        marks = ",".join("?" * len(variants))
        dup = _query(
            f"SELECT id FROM search_groups WHERE admin_id = ? AND group_id IN ({marks})",
            (admin_id, *variants), one=True,
        )
        if dup:
            return False, "Bu guruh allaqachon qo'shilgan"
    elif group_link:
        dup = _query(
            "SELECT id FROM search_groups WHERE admin_id = ? AND group_link = ?",
            (admin_id, group_link), one=True,
        )
        if dup:
            return False, "Bu guruh allaqachon qo'shilgan"

    _execute(
        "INSERT INTO search_groups (admin_id, group_id, group_link, group_name) VALUES (?, ?, ?, ?)",
        (admin_id, group_id, group_link, group_name),
    )
    return True, "Izlovchi guruh qo'shildi"


def get_search_groups(admin_id):
    rows = _query(
        "SELECT id, group_id, group_link, group_name FROM search_groups WHERE admin_id = ? ORDER BY id",
        (admin_id,),
    )
    result = []
    for r in rows:
        name = r["group_name"] or r["group_link"] or str(r["group_id"])
        result.append((r["id"], name))
    return result


def remove_search_group(group_row_id, admin_id=None):
    if admin_id is None:
        _execute("DELETE FROM search_groups WHERE id = ?", (group_row_id,))
    else:
        _execute("DELETE FROM search_groups WHERE id = ? AND admin_id = ?", (group_row_id, admin_id))


def get_unresolved_search_groups():
    """Havola bilan qo'shilgan, lekin ID si hali aniqlanmagan guruhlar."""
    rows = _query(
        "SELECT id, group_link FROM search_groups "
        "WHERE group_id IS NULL AND group_link IS NOT NULL"
    )
    return [dict(r) for r in rows]


def set_search_group_resolved(group_row_id, group_id, group_name=None):
    _execute(
        "UPDATE search_groups SET group_id = ?, group_name = COALESCE(?, group_name) WHERE id = ?",
        (group_id, group_name, group_row_id),
    )


def get_monitored_group_ids() -> set:
    """Kuzatilayotgan barcha guruhlarning ID variantlari (userbot tez filtrlashi uchun)."""
    result = set()
    for r in _query("SELECT DISTINCT group_id FROM search_groups WHERE group_id IS NOT NULL"):
        result |= chat_id_variants(r["group_id"])
    return result


# -------------------------------------------------------------- shaxsiy guruhlar

def add_private_group(admin_id, group_id=None, group_link=None, group_name=None):
    conn = get_db()
    try:
        conn.execute("DELETE FROM private_groups WHERE admin_id = ?", (admin_id,))
        conn.execute(
            "INSERT INTO private_groups (admin_id, group_id, group_link, group_name) VALUES (?, ?, ?, ?)",
            (admin_id, group_id, group_link, group_name),
        )
        conn.commit()
    finally:
        conn.close()


def get_private_group_name(admin_id):
    row = _query("SELECT group_name FROM private_groups WHERE admin_id = ?", (admin_id,), one=True)
    return row["group_name"] if row else None


def get_private_group_id(admin_id):
    row = _query("SELECT group_id FROM private_groups WHERE admin_id = ?", (admin_id,), one=True)
    return row["group_id"] if row else None


def remove_private_group(admin_id):
    _execute("DELETE FROM private_groups WHERE admin_id = ?", (admin_id,))


# ------------------------------------------------------------- kalit so'z tekshirish

def check_keywords_in_message(group_id, message_text):
    variants = tuple(chat_id_variants(group_id))
    marks = ",".join("?" * len(variants))
    rows = _query(
        f"""SELECT DISTINCT k.keyword AS keyword, k.admin_id AS admin_id,
                   p.group_id AS private_group_id
            FROM keywords k
            JOIN search_groups s ON k.admin_id = s.admin_id
            LEFT JOIN private_groups p ON k.admin_id = p.admin_id
            WHERE s.group_id IN ({marks})""",
        variants,
    )
    message_lower = (message_text or "").lower()
    matches = []
    for row in rows:
        if row["keyword"] and row["keyword"].lower() in message_lower:
            matches.append({
                "keyword": row["keyword"],
                "admin_id": row["admin_id"],
                "private_group_id": row["private_group_id"],
            })
    return matches


# ------------------------------------------------------------------- sozlamalar

def get_setting(key, default=None):
    row = _query("SELECT value FROM settings WHERE key = ?", (key,), one=True)
    return row["value"] if row else default


def set_setting(key, value):
    _execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))


# ---------------------------------------------------------------------- userbotlar

def add_api(api_id, api_hash, phone_number, session_string=None, display_name=None):
    cur = _execute(
        """INSERT INTO userbot_apis
           (api_id, api_hash, phone_number, session_string, is_active, added_date, display_name)
           VALUES (?, ?, ?, ?, 1, ?, ?)""",
        (api_id, api_hash, phone_number, session_string, _now(), display_name),
    )
    return cur.lastrowid


def upsert_api(api_id, api_hash, phone_number, session_string, display_name=None):
    """Telefon raqam bo'yicha yangilaydi yoki yangi yozadi. (row_id, yangi_qo'shildimi) qaytaradi."""
    existing = get_api_by_phone(phone_number)
    if existing:
        _execute(
            """UPDATE userbot_apis
               SET api_id = ?, api_hash = ?, session_string = ?, is_active = 1,
                   display_name = COALESCE(?, display_name), last_check = ?
               WHERE id = ?""",
            (api_id, api_hash, session_string, display_name, _now(), existing["id"]),
        )
        return existing["id"], False
    return add_api(api_id, api_hash, phone_number, session_string, display_name), True


def update_api_session(row_id, session_string):
    _execute(
        "UPDATE userbot_apis SET session_string = ?, is_active = 1 WHERE id = ?",
        (session_string, row_id),
    )


def get_all_apis():
    return [dict(r) for r in _query("SELECT * FROM userbot_apis ORDER BY id DESC")]


def get_active_apis():
    return [dict(r) for r in _query(
        "SELECT * FROM userbot_apis WHERE is_active = 1 AND session_string IS NOT NULL"
    )]


def remove_api(row_id):
    _execute("DELETE FROM userbot_apis WHERE id = ?", (row_id,))


def update_api_status(row_id, is_active):
    _execute(
        "UPDATE userbot_apis SET is_active = ?, last_check = ? WHERE id = ?",
        (is_active, _now(), row_id),
    )


def set_api_display_name(row_id, display_name):
    _execute("UPDATE userbot_apis SET display_name = ? WHERE id = ?", (display_name, row_id))


def get_api_by_id(row_id):
    row = _query("SELECT * FROM userbot_apis WHERE id = ?", (row_id,), one=True)
    return dict(row) if row else None


def get_api_by_phone(phone_number):
    row = _query("SELECT * FROM userbot_apis WHERE phone_number = ?", (phone_number,), one=True)
    return dict(row) if row else None


# ---------------------------------------------------------------------- statistika

def get_stats() -> dict:
    def count(sql):
        return _query(sql, one=True)["cnt"]

    return {
        "admins": count("SELECT COUNT(*) AS cnt FROM admins"),
        "keywords": count("SELECT COUNT(*) AS cnt FROM keywords"),
        "search_groups": count("SELECT COUNT(*) AS cnt FROM search_groups"),
        "private_groups": count("SELECT COUNT(*) AS cnt FROM private_groups"),
        "active_apis": count("SELECT COUNT(*) AS cnt FROM userbot_apis WHERE is_active = 1"),
        "total_apis": count("SELECT COUNT(*) AS cnt FROM userbot_apis"),
    }
