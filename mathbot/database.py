import json
from datetime import datetime

# db_backend - TURSO_DATABASE_URL sozlangan bo'lsa Turso (tarmoq bazasi),
# aks holda oddiy mahalliy SQLite fayl bilan ishlaydi - aiosqlite bilan
# bir xil interfeys bergani uchun pastdagi SQL so'rovlarning birortasi
# ham o'zgartirilishi shart emas.
import db_backend as aiosqlite
from timezone_utils import now_tashkent_str, now_tashkent_sql_str
from config import DB_PATH


async def init_db():
    """Bot ishga tushganda bazani va jadvallarni yaratadi"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                full_name TEXT,
                course TEXT,
                region TEXT,
                district TEXT,
                phone TEXT,
                registered_at TEXT DEFAULT (datetime('now')),
                is_registered INTEGER DEFAULT 0,
                subscription_checked_at TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS attendance_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                warning_minutes INTEGER NOT NULL,
                report_minutes INTEGER NOT NULL,
                is_active INTEGER DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS attendance_records (
                session_id INTEGER NOT NULL,
                telegram_id INTEGER NOT NULL,
                submitted_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (session_id, telegram_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                created_by INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                answers TEXT NOT NULL,
                start_time TEXT,
                end_time TEXT,
                is_active INTEGER DEFAULT 1
            )
        """)

        table_info_cursor = await db.execute("PRAGMA table_info(tests)")
        existing_columns = {row[1] for row in await table_info_cursor.fetchall()}
        if "start_time" not in existing_columns:
            await db.execute("ALTER TABLE tests ADD COLUMN start_time TEXT")
        if "end_time" not in existing_columns:
            await db.execute("ALTER TABLE tests ADD COLUMN end_time TEXT")
        if "name" not in existing_columns:
            await db.execute("ALTER TABLE tests ADD COLUMN name TEXT")
        if "report_sent" not in existing_columns:
            await db.execute("ALTER TABLE tests ADD COLUMN report_sent INTEGER DEFAULT 0")
        if "total_questions" not in existing_columns:
            await db.execute("ALTER TABLE tests ADD COLUMN total_questions INTEGER DEFAULT 30")
        if "show_wrong_answers" not in existing_columns:
            await db.execute("ALTER TABLE tests ADD COLUMN show_wrong_answers INTEGER DEFAULT 1")

        users_info_cursor = await db.execute("PRAGMA table_info(users)")
        users_columns = {row[1] for row in await users_info_cursor.fetchall()}
        if "role" not in users_columns:
            await db.execute("ALTER TABLE users ADD COLUMN role TEXT")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pending_absence_reasons (
                telegram_id INTEGER PRIMARY KEY,
                session_id INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS special_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                created_by INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                is_active INTEGER DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS test_submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                test_id INTEGER NOT NULL,
                telegram_id INTEGER NOT NULL,
                answers TEXT NOT NULL,
                score INTEGER NOT NULL,
                submitted_at TEXT DEFAULT (datetime('now')),
                UNIQUE(test_id, telegram_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS aplus_tests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                created_by INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                name TEXT,
                answers TEXT NOT NULL,
                question_count INTEGER NOT NULL DEFAULT 1,
                start_time TEXT,
                end_time TEXT,
                is_active INTEGER DEFAULT 1,
                report_sent INTEGER DEFAULT 0
            )
        """)

        aplus_table_info_cursor = await db.execute("PRAGMA table_info(aplus_tests)")
        aplus_existing_columns = {row[1] for row in await aplus_table_info_cursor.fetchall()}
        if "show_wrong_answers" not in aplus_existing_columns:
            await db.execute("ALTER TABLE aplus_tests ADD COLUMN show_wrong_answers INTEGER DEFAULT 1")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS aplus_submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                test_id INTEGER NOT NULL,
                telegram_id INTEGER NOT NULL,
                answers TEXT NOT NULL,
                score INTEGER NOT NULL,
                submitted_at TEXT DEFAULT (datetime('now')),
                UNIQUE(test_id, telegram_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS broadcast_schedule (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                message TEXT NOT NULL,
                day_of_week INTEGER NOT NULL,
                time_of_day TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_by INTEGER,
                updated_at TEXT DEFAULT (datetime('now')),
                last_sent_week TEXT,
                file_data TEXT,
                file_name TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS report_schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                day_of_week INTEGER NOT NULL,
                time_of_day TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_by INTEGER,
                updated_at TEXT DEFAULT (datetime('now'))
            )
        """)
        # Eski (bitta qatorli, "CHECK (id = 1)" bilan yaratilgan) jadvalni
        # bir nechta vaqtni qo'llab-quvvatlaydigan yangi tuzilmaga o'tkazish.
        try:
            check_cursor = await db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='report_schedule'"
            )
            row = await check_cursor.fetchone()
            if row and row[0] and "CHECK" in row[0]:
                await db.execute("ALTER TABLE report_schedule RENAME TO report_schedule_old")
                await db.execute("""
                    CREATE TABLE report_schedule (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        day_of_week INTEGER NOT NULL,
                        time_of_day TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        updated_by INTEGER,
                        updated_at TEXT DEFAULT (datetime('now'))
                    )
                """)
                old_cursor = await db.execute(
                    "SELECT day_of_week, time_of_day, enabled, updated_by, updated_at, last_sent_at "
                    "FROM report_schedule_old WHERE day_of_week IS NOT NULL"
                )
                old_row = await old_cursor.fetchone()
                if old_row:
                    await db.execute(
                        """INSERT INTO report_schedule (day_of_week, time_of_day, enabled, updated_by, updated_at)
                           VALUES (?, ?, ?, ?, ?)""",
                        (old_row[0], old_row[1], old_row[2], old_row[3], old_row[4]),
                    )
                    if old_row[5]:
                        await db.execute(
                            """CREATE TABLE IF NOT EXISTS bot_settings (
                                   key TEXT PRIMARY KEY,
                                   value TEXT
                               )"""
                        )
                        await db.execute(
                            """INSERT INTO bot_settings (key, value) VALUES ('report_last_sent_at', ?)
                               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                            (old_row[5],),
                        )
                await db.execute("DROP TABLE report_schedule_old")
        except Exception:
            pass
        await db.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                telegram_id INTEGER PRIMARY KEY,
                added_at TEXT DEFAULT (datetime('now'))
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS bot_settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS score_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                delta INTEGER NOT NULL,
                reason TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)

        # Eski (migratsiyadan oldin yaratilgan) bazalarda broadcast_schedule
        # jadvalida file_data/file_name ustunlari bo'lmasligi mumkin - CREATE
        # TABLE IF NOT EXISTS eski jadvalni o'zgartirmaydi, shuning uchun
        # ustunlarni alohida qo'shishga harakat qilamiz (allaqachon bo'lsa,
        # xato e'tiborsiz qoldiriladi).
        for column_sql in (
            "ALTER TABLE broadcast_schedule ADD COLUMN file_data TEXT",
            "ALTER TABLE broadcast_schedule ADD COLUMN file_name TEXT",
            "ALTER TABLE tests ADD COLUMN notified INTEGER DEFAULT 0",
            "ALTER TABLE aplus_tests ADD COLUMN notified INTEGER DEFAULT 0",
            "ALTER TABLE special_tasks ADD COLUMN notified INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN subscription_checked_at TEXT",
        ):
            try:
                await db.execute(column_sql)
            except Exception:
                pass

        # Birinchi ishga tushishda config.py'dagi statik ADMIN_IDS bilan
        # "admins" jadvalini boshlang'ich holatga keltiradi (keyinchalik
        # adminlar shu jadval orqali dinamik boshqariladi).
        async with db.execute("SELECT COUNT(*) FROM admins") as cursor:
            admins_count = (await cursor.fetchone())[0]
        if admins_count == 0:
            from config import ADMIN_IDS as INITIAL_ADMIN_IDS
            for admin_id in INITIAL_ADMIN_IDS:
                await db.execute(
                    "INSERT OR IGNORE INTO admins (telegram_id) VALUES (?)", (admin_id,)
                )

        await db.commit()


async def get_user(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ) as cursor:
            return await cursor.fetchone()


async def is_user_registered(telegram_id: int) -> bool:
    user = await get_user(telegram_id)
    return bool(user and user["is_registered"])


async def reset_user_registration(telegram_id: int):
    """Foydalanuvchini butunlay 'ro'yxatdan chiqargan' holatga qaytaradi -
    kanaldan chiqarib yuborilgan (obunasi bekor qilingan) foydalanuvchilar
    uchun ishlatiladi. Keyingi /start'da butun ro'yxatdan o'tish jarayonini
    boshidan o'tishga to'g'ri keladi."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM users WHERE telegram_id = ?", (telegram_id,))
        await db.commit()


async def update_subscription_check(telegram_id: int, checked_at: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET subscription_checked_at = ? WHERE telegram_id = ?",
            (checked_at, telegram_id),
        )
        await db.commit()


# ---------- Adminlar (dinamik boshqariladigan) ----------

async def get_admin_ids() -> list[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT telegram_id FROM admins")
        rows = await cursor.fetchall()
        return [row[0] for row in rows]


async def add_admin(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO admins (telegram_id) VALUES (?)", (telegram_id,)
        )
        await db.commit()


async def remove_admin(telegram_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM admins WHERE telegram_id = ?", (telegram_id,))
        await db.commit()
        return cursor.rowcount > 0


# ---------- Umumiy sozlamalar (key-value) ----------
# Kodga "qattiq yozilgan" (hardcoded) qiymatlar o'rniga, Boss/admin botning
# o'zidan o'zgartira oladigan sozlamalar shu jadvalda saqlanadi (masalan
# "Administrator bilan bog'lanish" tugmasining havolasi).

async def get_setting(key: str, default: str | None = None) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT value FROM bot_settings WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else default


async def set_setting(key: str, value: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO bot_settings (key, value) VALUES (?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
            (key, value),
        )
        await db.commit()


# ---------- Ball tuzatishlari ----------

async def adjust_user_score(telegram_id: int, delta: int, reason: str | None = None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO score_adjustments (telegram_id, delta, reason) VALUES (?, ?, ?)",
            (telegram_id, delta, reason),
        )
        await db.commit()


async def get_score_adjustment_total(telegram_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT COALESCE(SUM(delta), 0) FROM score_adjustments WHERE telegram_id = ?",
            (telegram_id,),
        )
        return (await cursor.fetchone())[0]


async def start_registration(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO users (telegram_id)
               VALUES (?)
               ON CONFLICT(telegram_id) DO NOTHING""",
            (telegram_id,),
        )
        await db.commit()


async def save_full_name(telegram_id: int, full_name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET full_name = ? WHERE telegram_id = ?",
            (full_name, telegram_id),
        )
        await db.commit()


async def save_role(telegram_id: int, role: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET role = ? WHERE telegram_id = ?",
            (role, telegram_id),
        )
        await db.commit()


async def save_course(telegram_id: int, course_key: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET course = ? WHERE telegram_id = ?",
            (course_key, telegram_id),
        )
        await db.commit()


async def save_region(telegram_id: int, region: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET region = ? WHERE telegram_id = ?",
            (region, telegram_id),
        )
        await db.commit()


async def save_district(telegram_id: int, district: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET district = ? WHERE telegram_id = ?",
            (district, telegram_id),
        )
        await db.commit()


async def finish_registration(telegram_id: int, phone: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET phone = ?, is_registered = 1 WHERE telegram_id = ?",
            (phone, telegram_id),
        )
        await db.commit()


async def get_all_users():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM users WHERE is_registered = 1 ORDER BY registered_at DESC"
        ) as cursor:
            return await cursor.fetchall()


async def count_users_by_course():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT course, COUNT(*) as cnt FROM users
               WHERE is_registered = 1 GROUP BY course"""
        ) as cursor:
            return await cursor.fetchall()


async def count_users_by_role():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT role, COUNT(*) as cnt FROM users
               WHERE is_registered = 1 GROUP BY role"""
        ) as cursor:
            return await cursor.fetchall()


_WIPE_TABLES_LABELS = {
    "users": "Ro'yxatdan o'tganlar",
    "attendance_sessions": "Davomat sessiyalari",
    "attendance_records": "Davomat yozuvlari",
    "test_submissions": "Oddiy test natijalari",
    "aplus_submissions": "A+ test natijalari",
    "score_adjustments": "Qo'lda ball o'zgartirishlar",
}


async def get_wipe_preview_counts() -> dict:
    """/database_tozala tasdiqlashdan oldin nechta qator o'chishini ko'rsatish uchun."""
    await ensure_call_marks_table()
    counts = {}
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_admin_notes(db)
        for table, label in _WIPE_TABLES_LABELS.items():
            async with db.execute(f"SELECT COUNT(*) FROM {table}") as cursor:
                row = await cursor.fetchone()
                counts[label] = row[0] if row else 0
    return counts


async def wipe_student_data():
    """O'quvchilar, test natijalari, davomat va reyting/coin ma'lumotlarini butunlay
    o'chiradi. Admin ro'yxati, Boss ID, kanal/guruh sozlamalari, test shablonlari
    (tests/aplus_tests/special_tasks) va boshqa bot_settings qiymatlari SAQLANIB QOLADI -
    bu amaldan keyin hech narsani qayta sozlash shart emas. QAYTARIB BO'LMAYDI."""
    await ensure_call_marks_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_admin_notes(db)
        for table in (
            "users",
            "attendance_sessions",
            "attendance_records",
            "pending_absence_reasons",
            "test_submissions",
            "aplus_submissions",
            "score_adjustments",
            "panel_call_marks",
            "admin_notes",
        ):
            await db.execute(f"DELETE FROM {table}")
        await db.commit()


async def delete_user(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "DELETE FROM users WHERE telegram_id = ?", (telegram_id,)
        )
        await db.commit()
        return cursor.rowcount > 0


# ---------- Davomat ----------

async def create_attendance_session(code: str, warning_minutes: int, report_minutes: int) -> int:
    # Bir vaqtda bir nechta davomat faol bo'lishi mumkin - avvalgilari yopilmaydi,
    # har biri o'z muddati tugaganda o'zi yopiladi.
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO attendance_sessions (code, warning_minutes, report_minutes)
               VALUES (?, ?, ?)""",
            (code, warning_minutes, report_minutes),
        )
        await db.commit()
        return cursor.lastrowid


async def get_active_attendance_session():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM attendance_sessions WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ) as cursor:
            return await cursor.fetchone()


async def get_active_attendance_sessions():
    """Barcha faol davomatlar (eng yangisi birinchi)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM attendance_sessions WHERE is_active = 1 ORDER BY id DESC"
        ) as cursor:
            return await cursor.fetchall()


async def get_attendance_session(session_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM attendance_sessions WHERE id = ?", (session_id,)
        ) as cursor:
            return await cursor.fetchone()


async def update_attendance_report_minutes(session_id: int, report_minutes: int) -> None:
    """Faol davomatning yopilish muddatini o'zgartiradi (boshlangan vaqtdan hisoblab, daqiqada)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE attendance_sessions SET report_minutes = ? WHERE id = ?", (report_minutes, session_id)
        )
        await db.commit()


async def close_attendance_session(session_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE attendance_sessions SET is_active = 0 WHERE id = ?", (session_id,)
        )
        await db.commit()


async def has_submitted_attendance(session_id: int, telegram_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT 1 FROM attendance_records WHERE session_id = ? AND telegram_id = ?",
            (session_id, telegram_id),
        ) as cursor:
            return (await cursor.fetchone()) is not None


async def record_attendance(session_id: int, telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO attendance_records (session_id, telegram_id)
               VALUES (?, ?)
               ON CONFLICT(session_id, telegram_id) DO NOTHING""",
            (session_id, telegram_id),
        )
        await db.commit()


async def get_unattended_user_ids(session_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """SELECT u.telegram_id FROM users u
               WHERE u.is_registered = 1
                 AND u.telegram_id NOT IN (
                     SELECT telegram_id FROM attendance_records WHERE session_id = ?
                 )""",
            (session_id,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]


async def get_attendance_summary(session_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT u.telegram_id, u.full_name, u.course,
                      CASE WHEN a.telegram_id IS NULL THEN 0 ELSE 1 END AS attended
               FROM users u
               LEFT JOIN attendance_records a
                   ON a.telegram_id = u.telegram_id AND a.session_id = ?
               WHERE u.is_registered = 1
               ORDER BY attended DESC, u.full_name""",
            (session_id,),
        ) as cursor:
            return await cursor.fetchall()


async def get_consecutive_miss_streak(telegram_id: int) -> int:
    """Foydalanuvchi eng oxirgi davomat sessiyasidan boshlab nechta ketma-ket
    qatnashmaganini hisoblaydi (birinchi qatnashgan sessiyada to'xtaydi)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """SELECT CASE WHEN a.telegram_id IS NULL THEN 0 ELSE 1 END AS attended
               FROM attendance_sessions s
               LEFT JOIN attendance_records a
                   ON a.session_id = s.id AND a.telegram_id = ?
               ORDER BY s.id DESC""",
            (telegram_id,),
        ) as cursor:
            rows = await cursor.fetchall()

    streak = 0
    for (attended,) in rows:
        if attended:
            break
        streak += 1
    return streak


async def get_attendance_matrix():
    """Barcha davomat sessiyalari, barcha ro'yxatdan o'tgan foydalanuvchilar va
    kim qaysi sessiyada qatnashgani (session_id, telegram_id) juftliklari to'plami."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, code, created_at FROM attendance_sessions ORDER BY id ASC"
        ) as cursor:
            sessions = await cursor.fetchall()

        async with db.execute(
            """SELECT telegram_id, full_name, registered_at FROM users
               WHERE is_registered = 1 ORDER BY registered_at ASC"""
        ) as cursor:
            users = await cursor.fetchall()

        async with db.execute(
            "SELECT session_id, telegram_id FROM attendance_records"
        ) as cursor:
            attended_set = {(row["session_id"], row["telegram_id"]) for row in await cursor.fetchall()}

    return sessions, users, attended_set


async def set_pending_absence_reason(telegram_id: int, session_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO pending_absence_reasons (telegram_id, session_id)
               VALUES (?, ?)
               ON CONFLICT(telegram_id) DO UPDATE SET
                   session_id = excluded.session_id,
                   created_at = datetime('now')""",
            (telegram_id, session_id),
        )
        await db.commit()


async def get_pending_absence_reason(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM pending_absence_reasons WHERE telegram_id = ?", (telegram_id,)
        ) as cursor:
            return await cursor.fetchone()


async def clear_pending_absence_reason(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM pending_absence_reasons WHERE telegram_id = ?", (telegram_id,)
        )
        await db.commit()


# ---------- Maxsus topshiriq ----------

async def create_special_task(name: str, created_by: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE special_tasks SET is_active = 0 WHERE is_active = 1")
        cursor = await db.execute(
            "INSERT INTO special_tasks (name, created_by) VALUES (?, ?)",
            (name, created_by),
        )
        await db.commit()
        return cursor.lastrowid


async def deactivate_special_task(task_id: int) -> None:
    """Maxsus topshiriqni o'chiradi (o'quvchilarga endi ko'rinmaydi).
    Yozuv bazadan butunlay o'chirilmaydi - avval yuborilgan ishlar tarixi saqlanadi."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE special_tasks SET is_active = 0 WHERE id = ?", (task_id,))
        await db.commit()


async def get_active_special_task():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM special_tasks WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ) as cursor:
            return await cursor.fetchone()


# ---------- Testlar (Mini App) ----------

async def code_exists(code: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM tests WHERE code = ?", (code,)) as cursor:
            return (await cursor.fetchone()) is not None


async def create_test(
    code: str,
    created_by: int,
    answers: dict,
    start_time: str,
    end_time: str,
    name: str = "",
    total_questions: int = 30,
    show_wrong_answers: bool = True,
) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO tests (code, created_by, answers, start_time, end_time, name, total_questions, show_wrong_answers)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (code, created_by, json.dumps(answers), start_time, end_time, name, total_questions, int(show_wrong_answers)),
        )
        await db.commit()
        return cursor.lastrowid


async def get_test_by_code(code: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tests WHERE code = ? AND is_active = 1", (code,)
        ) as cursor:
            return await cursor.fetchone()


async def get_test_by_id(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tests WHERE id = ?", (test_id,)
        ) as cursor:
            return await cursor.fetchone()


async def get_all_tests(limit: int = 15):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tests ORDER BY id DESC LIMIT ?", (limit,)
        ) as cursor:
            return await cursor.fetchall()


async def get_active_tests_for_students(telegram_id: int | None = None):
    """O'quvchilarga mavzu sifatida ko'rsatiladigan FAOL testlar ro'yxati -
    kod kerak emas, shuning uchun tugagan (deadline o'tgan) testlar ham
    kiradi (kech topshirish 75% bilan hali ham mumkin). telegram_id berilsa,
    shu o'quvchi ALLAQACHON topshirgan testlar ro'yxatdan chiqarib tashlanadi -
    aks holda o'quvchilar qaysini ishlagan, qaysini ishlamaganini chalkashtirib
    yuborishadi."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if telegram_id is None:
            async with db.execute(
                "SELECT * FROM tests WHERE is_active = 1 ORDER BY id ASC"
            ) as cursor:
                return await cursor.fetchall()
        async with db.execute(
            """SELECT * FROM tests WHERE is_active = 1 AND id NOT IN (
                   SELECT test_id FROM test_submissions WHERE telegram_id = ?
               ) ORDER BY id ASC""",
            (telegram_id,),
        ) as cursor:
            return await cursor.fetchall()


async def update_test(
    test_id: int,
    answers: dict,
    start_time: str,
    end_time: str,
    name: str = "",
    total_questions: int = 30,
    show_wrong_answers: bool = True,
):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """UPDATE tests SET answers = ?, start_time = ?, end_time = ?, name = ?, total_questions = ?, show_wrong_answers = ?
               WHERE id = ?""",
            (json.dumps(answers), start_time, end_time, name, total_questions, int(show_wrong_answers), test_id),
        )
        await db.commit()


async def set_test_active(test_id: int, is_active: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE tests SET is_active = ? WHERE id = ?",
            (1 if is_active else 0, test_id),
        )
        await db.commit()


async def delete_test(test_id: int) -> bool:
    """Testni va unga tegishli barcha natijalarni (test_submissions) butunlay o'chiradi."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM test_submissions WHERE test_id = ?", (test_id,))
        cursor = await db.execute("DELETE FROM tests WHERE id = ?", (test_id,))
        await db.commit()
        return cursor.rowcount > 0


async def delete_all_tests() -> int:
    """BARCHA oddiy testlarni va ularning natijalarini butunlay o'chiradi. Qaytariladi: nechta test o'chirilgani."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM test_submissions")
        cursor = await db.execute("DELETE FROM tests")
        await db.commit()
        return cursor.rowcount


async def get_tests_pending_report():
    now = now_tashkent_str()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT * FROM tests
               WHERE is_active = 1 AND (report_sent IS NULL OR report_sent = 0)
                 AND end_time IS NOT NULL AND end_time <= ?""",
            (now,),
        ) as cursor:
            return await cursor.fetchall()


async def mark_test_reported(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tests SET report_sent = 1 WHERE id = ?", (test_id,))
        await db.commit()


async def get_test_submissions_with_names(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT ts.telegram_id, ts.score, u.full_name
               FROM test_submissions ts
               LEFT JOIN users u ON u.telegram_id = ts.telegram_id
               WHERE ts.test_id = ?
               ORDER BY ts.score DESC""",
            (test_id,),
        ) as cursor:
            return await cursor.fetchall()


async def has_submitted_test(test_id: int, telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM test_submissions WHERE test_id = ? AND telegram_id = ?",
            (test_id, telegram_id),
        ) as cursor:
            return await cursor.fetchone()


async def get_user_test_results(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT t.name, t.code, t.total_questions, ts.score, ts.submitted_at
               FROM test_submissions ts
               JOIN tests t ON t.id = ts.test_id
               WHERE ts.telegram_id = ?
               ORDER BY ts.submitted_at ASC""",
            (telegram_id,),
        ) as cursor:
            return await cursor.fetchall()


async def get_user_aplus_test_results(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT at.name, at.code, at.question_count, aps.score, aps.submitted_at
               FROM aplus_submissions aps
               JOIN aplus_tests at ON at.id = aps.test_id
               WHERE aps.telegram_id = ?
               ORDER BY aps.submitted_at ASC""",
            (telegram_id,),
        ) as cursor:
            return await cursor.fetchall()


async def save_test_submission(test_id: int, telegram_id: int, answers: dict, score: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO test_submissions (test_id, telegram_id, answers, score, submitted_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(test_id, telegram_id) DO NOTHING""",
            (test_id, telegram_id, json.dumps(answers), score, now_tashkent_sql_str()),
        )
        await db.commit()


async def get_test_submissions_for_regrade(test_id: int):
    """Testni qayta baholash uchun: shu testni ishlagan barcha o'quvchilarning javoblari."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, telegram_id, answers, score, submitted_at FROM test_submissions WHERE test_id = ?",
            (test_id,),
        ) as cursor:
            return await cursor.fetchall()


async def update_test_submission_scores(updates: list):
    """updates: [(yangi_ball, submission_id), ...]"""
    if not updates:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        # executemany ishlatilmaydi: Turso ulanishida bu metod yo'q.
        for new_score, submission_id in updates:
            await db.execute("UPDATE test_submissions SET score = ? WHERE id = ?", (new_score, submission_id))
        await db.commit()


# ---------- A+ testlar (yozma javobli, Mini App) ----------

async def aplus_code_exists(code: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM aplus_tests WHERE code = ?", (code,)) as cursor:
            return (await cursor.fetchone()) is not None


async def create_aplus_test(
    code: str,
    created_by: int,
    answers: dict,
    start_time: str,
    end_time: str,
    name: str,
    question_count: int,
    show_wrong_answers: bool = True,
) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO aplus_tests (code, created_by, answers, start_time, end_time, name, question_count, show_wrong_answers)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (code, created_by, json.dumps(answers), start_time, end_time, name, question_count, int(show_wrong_answers)),
        )
        await db.commit()
        return cursor.lastrowid


async def get_aplus_test_by_code(code: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM aplus_tests WHERE code = ? AND is_active = 1", (code,)
        ) as cursor:
            return await cursor.fetchone()


async def get_aplus_test_by_id(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM aplus_tests WHERE id = ?", (test_id,)
        ) as cursor:
            return await cursor.fetchone()


async def get_all_aplus_tests(limit: int = 15):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM aplus_tests ORDER BY id DESC LIMIT ?", (limit,)
        ) as cursor:
            return await cursor.fetchall()


async def get_active_aplus_tests_for_students(telegram_id: int | None = None):
    """O'quvchilarga mavzu sifatida ko'rsatiladigan FAOL A+ testlar ro'yxati -
    kod kerak emas, tugaganlari ham kiradi (kech topshirish 75% bilan hali
    ham mumkin). telegram_id berilsa, shu o'quvchi allaqachon topshirgan
    testlar ro'yxatdan chiqarib tashlanadi."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if telegram_id is None:
            async with db.execute(
                "SELECT * FROM aplus_tests WHERE is_active = 1 ORDER BY id ASC"
            ) as cursor:
                return await cursor.fetchall()
        async with db.execute(
            """SELECT * FROM aplus_tests WHERE is_active = 1 AND id NOT IN (
                   SELECT test_id FROM aplus_submissions WHERE telegram_id = ?
               ) ORDER BY id ASC""",
            (telegram_id,),
        ) as cursor:
            return await cursor.fetchall()


async def update_aplus_test(
    test_id: int,
    answers: dict,
    start_time: str,
    end_time: str,
    name: str,
    question_count: int,
    show_wrong_answers: bool = True,
):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """UPDATE aplus_tests
               SET answers = ?, start_time = ?, end_time = ?, name = ?, question_count = ?, show_wrong_answers = ?
               WHERE id = ?""",
            (json.dumps(answers), start_time, end_time, name, question_count, int(show_wrong_answers), test_id),
        )
        await db.commit()


async def delete_aplus_test(test_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM aplus_submissions WHERE test_id = ?", (test_id,))
        cursor = await db.execute("DELETE FROM aplus_tests WHERE id = ?", (test_id,))
        await db.commit()
        return cursor.rowcount > 0


async def delete_all_aplus_tests() -> int:
    """BARCHA A+ testlarni va ularning natijalarini butunlay o'chiradi. Qaytariladi: nechta test o'chirilgani."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM aplus_submissions")
        cursor = await db.execute("DELETE FROM aplus_tests")
        await db.commit()
        return cursor.rowcount


async def get_aplus_tests_pending_report():
    now = now_tashkent_str()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT * FROM aplus_tests
               WHERE is_active = 1 AND (report_sent IS NULL OR report_sent = 0)
                 AND end_time IS NOT NULL AND end_time <= ?""",
            (now,),
        ) as cursor:
            return await cursor.fetchall()


async def mark_aplus_test_reported(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE aplus_tests SET report_sent = 1 WHERE id = ?", (test_id,))
        await db.commit()


async def get_aplus_test_submissions_with_names(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT ts.telegram_id, ts.score, u.full_name
               FROM aplus_submissions ts
               LEFT JOIN users u ON u.telegram_id = ts.telegram_id
               WHERE ts.test_id = ?
               ORDER BY ts.score DESC""",
            (test_id,),
        ) as cursor:
            return await cursor.fetchall()


async def has_submitted_aplus_test(test_id: int, telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM aplus_submissions WHERE test_id = ? AND telegram_id = ?",
            (test_id, telegram_id),
        ) as cursor:
            return await cursor.fetchone()


async def save_aplus_submission(test_id: int, telegram_id: int, answers: dict, score: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO aplus_submissions (test_id, telegram_id, answers, score, submitted_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(test_id, telegram_id) DO NOTHING""",
            (test_id, telegram_id, json.dumps(answers), score, now_tashkent_sql_str()),
        )
        await db.commit()


async def get_aplus_submissions_for_regrade(test_id: int):
    """A+ testni qayta baholash uchun: shu testni ishlagan barcha o'quvchilarning javoblari."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, telegram_id, answers, score, submitted_at FROM aplus_submissions WHERE test_id = ?",
            (test_id,),
        ) as cursor:
            return await cursor.fetchall()


async def update_aplus_submission_scores(updates: list):
    """updates: [(yangi_ball, submission_id), ...]"""
    if not updates:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        # executemany ishlatilmaydi: Turso ulanishida bu metod yo'q.
        for new_score, submission_id in updates:
            await db.execute("UPDATE aplus_submissions SET score = ? WHERE id = ?", (new_score, submission_id))
        await db.commit()


# ---------- Tangalar (davomat + test ballaridan hisoblanadi) ----------

def _now_deadline_str() -> str:
    """Test muddatlari (end_time) bilan solishtirish uchun hozirgi Toshkent vaqti
    ("YYYY-MM-DDTHH:MM" - bazada saqlangan format bilan bir xil)."""
    from timezone_utils import now_tashkent
    return now_tashkent().strftime("%Y-%m-%dT%H:%M")


def _submitted_on_time(submitted_at, end_time) -> bool:
    """Topshirish vaqti ("YYYY-MM-DDTHH:MM:SS", Toshkent vaqti) test muddatidan
    ("YYYY-MM-DDTHH:MM") oldin yoki unga teng bo'lsa - o'z vaqtida. Muddat yoki vaqt
    noma'lum bo'lsa - o'z vaqtida deb hisoblanadi."""
    if not end_time or not submitted_at:
        return True
    return str(submitted_at)[:16].replace(" ", "T") <= str(end_time)


def _streak_flag(submitted_at, end_time, now_str: str, strict: bool = True):
    """Bitta test streak uchun qanday hisoblanishi (submitted_at - topshirilgan vaqt yoki
    topshirilmagan bo'lsa None):
    True  - topshirilgan va (strict bo'lsa) MUDDATIDA topshirilgan: streak davom etadi, +1;
    None  - hali topshirilmagan, LEKIN muddati hali tugamagan: hozircha na
            streak'ni uzadi, na oshiradi (o'quvchi hali ulgurishi mumkin -
            masalan 12-vazifani 11-vazifadan oldin ishlashi);
    False - muddati o'tib ketgan va topshirilmagan YOKI (strict bo'lsa) muddatdan KEYIN (kech)
            topshirilgan: streak uziladi.
    strict=False (yangi qoida kuchga kirishidan OLDIN yaratilgan testlar) - kech topshirilgan
    test ham oldingidek streakka kiradi."""
    if submitted_at is not None:
        return _submitted_on_time(submitted_at, end_time) if strict else True
    if end_time and str(end_time) > now_str:
        return None
    return False


async def get_streak_strict_since() -> str:
    """"Kech topshirilgan test streakni uzadi" qoidasi KUCHGA KIRGAN vaqt (UTC, "YYYY-MM-DD HH:MM:SS",
    testlarning created_at bilan bir xil format). Shu vaqtdan OLDIN yaratilgan testlarda eski qoida
    (kech topshirish ham streakka kiradi), keyin yaratilganlarida yangi qoida.
    Bu vaqt FAQAT BIR MARTA - birinchi hisoblashda - bazaga yoziladi va keyingi deploylarda
    o'zgarmaydi (bot va veb-servis bir vaqtda urinsa ham birinchisi qoladi)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO bot_settings (key, value) VALUES ('streak_strict_since', datetime('now')) "
            "ON CONFLICT(key) DO NOTHING"
        )
        await db.commit()
    return await get_setting("streak_strict_since")


def _merge_streak_items(test_rows, aplus_rows):
    """Oddiy va A+ testlarni BITTA ketma-ketlikka birlashtiradi - yaratilgan vaqti bo'yicha
    (qaysi biri avval qo'yilgan bo'lsa, shu avval). test_rows / aplus_rows:
    (id, end_time, created_at). Natija: [(created_at, tur, id, end_time)], tur: 0 - oddiy, 1 - A+."""
    items = [(created or "", 0, tid, end) for tid, end, created in test_rows]
    items += [(created or "", 1, tid, end) for tid, end, created in aplus_rows]
    items.sort(key=lambda x: (x[0], x[1], x[2]))
    return items


def _unified_streak_bonuses(items, get_submitted_at, now_str, strict_since=None):
    """Oddiy va A+ testlar uchun BITTA umumiy streak. get_submitted_at(tur, test_id) -
    topshirilgan vaqt yoki None (topshirilmagan). Har bir muddatida topshirilgan test
    oldingisidan 1 ball ko'p beradi (1, 2, 3, ...); muddati o'tgan topshirilmagan YOKI kech
    topshirilgan test (False) streak'ni 1 dan boshlaydi; muddati hali tugamagan
    topshirilmagan test (None) o'tkazib yuboriladi (streak'ni uzmaydi ham, oshirmaydi ham).
    strict_since - yangi qoida kuchga kirgan vaqt (get_streak_strict_since); None bo'lsa - hamma testda
    eski qoida. (oddiy_bonus, aplus_bonus) qaytaradi: har bir testning bonusi o'z turiga yoziladi,
    yig'indisi - umumiy streak bonusi."""
    streak = 0
    bonus = [0, 0]
    for created, kind, test_id, end_time in items:
        # Yangi qoida faqat strict_since'dan KEYIN yaratilgan testlarga; eskilarida kech topshirish ham sanaladi
        strict = strict_since is not None and (created or "") >= strict_since
        flag = _streak_flag(get_submitted_at(kind, test_id), end_time, now_str, strict)
        if flag is None:
            continue
        if flag:
            streak += 1
            bonus[kind] += streak
        else:
            streak = 0
    return bonus[0], bonus[1]


async def get_user_coins(telegram_id: int) -> dict:
    """Foydalanuvchining tangalarini hisoblaydi:
    - davomat: har bir qatnashgan sessiya uchun flat 1 ball
    - test natijasi: har bir to'g'ri javob uchun 1 ball (test 'score' ustunidan)
    - doimiy ishtirok: oddiy VA A+ testlarni BITTA umumiy ketma-ketlikda (yaratilgan
      tartibida), muddatida ishlash uchun streak bonusi (1, 2, 3, ...); muddatida
      ishlamasa yana 1 dan boshlanadi (KECH topshirish ham streakni uzadi - lekin faqat
      get_streak_strict_since() dan KEYIN yaratilgan testlarda; eskilarida kech topshirish sanaladi).
      Natijada bonus ikkiga ajratiladi
      (test_streak_coins - oddiy testlardan, aplus_streak_coins - A+ testlardan olgani).
    - A+ testlar: har bir to'g'ri javob uchun 1 ball
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM attendance_records WHERE telegram_id = ?",
            (telegram_id,),
        ) as cursor:
            attendance_count = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT id, end_time, created_at FROM tests ORDER BY id ASC"
        ) as cursor:
            test_rows = [(row[0], row[1], row[2]) for row in await cursor.fetchall()]

        async with db.execute(
            "SELECT test_id, submitted_at FROM test_submissions WHERE telegram_id = ?",
            (telegram_id,),
        ) as cursor:
            submitted_test_ids = {row[0]: (row[1] or "") for row in await cursor.fetchall()}

        async with db.execute(
            "SELECT COALESCE(SUM(score), 0) FROM test_submissions WHERE telegram_id = ?",
            (telegram_id,),
        ) as cursor:
            test_coins = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COALESCE(SUM(delta), 0) FROM score_adjustments WHERE telegram_id = ?",
            (telegram_id,),
        ) as cursor:
            adjustment_coins = (await cursor.fetchone())[0]

        # ---- A+ testlar ----
        async with db.execute(
            "SELECT id, end_time, created_at FROM aplus_tests ORDER BY id ASC"
        ) as cursor:
            aplus_rows = [(row[0], row[1], row[2]) for row in await cursor.fetchall()]

        async with db.execute(
            "SELECT test_id, submitted_at FROM aplus_submissions WHERE telegram_id = ?",
            (telegram_id,),
        ) as cursor:
            submitted_aplus_ids = {row[0]: (row[1] or "") for row in await cursor.fetchall()}

        async with db.execute(
            "SELECT COALESCE(SUM(score), 0) FROM aplus_submissions WHERE telegram_id = ?",
            (telegram_id,),
        ) as cursor:
            aplus_coins = (await cursor.fetchone())[0]

    attendance_coins = attendance_count
    now_str = _now_deadline_str()
    strict_since = await get_streak_strict_since()
    submitted_by_kind = (submitted_test_ids, submitted_aplus_ids)
    test_streak_coins, aplus_streak_coins = _unified_streak_bonuses(
        _merge_streak_items(test_rows, aplus_rows),
        lambda kind, test_id: submitted_by_kind[kind].get(test_id),
        now_str,
        strict_since,
    )

    return {
        "attendance_count": attendance_count,
        "attendance_coins": attendance_coins,
        "test_coins": test_coins,
        "test_streak_coins": test_streak_coins,
        "aplus_coins": aplus_coins,
        "aplus_streak_coins": aplus_streak_coins,
        "adjustment_coins": adjustment_coins,
        "total": attendance_coins + test_coins + test_streak_coins
        + aplus_coins + aplus_streak_coins + adjustment_coins,
    }


def _unified_current_streak(items, get_submitted_at, now_str, strict_since=None) -> int:
    """O'quvchining HOZIRGI streak uzunligi (oxirgi muddatida topshirilgan testlar ketma-ketligi).
    _unified_streak_bonuses bilan bir xil qoidalar; farqi - bonus yig'indisi emas, oxirgi qiymat qaytariladi."""
    streak = 0
    for created, kind, test_id, end_time in items:
        strict = strict_since is not None and (created or "") >= strict_since
        flag = _streak_flag(get_submitted_at(kind, test_id), end_time, now_str, strict)
        if flag is None:
            continue
        streak = streak + 1 if flag else 0
    return streak


async def get_coin_breakdowns():
    """Ro'yxatdan o'tgan hamma o'quvchi uchun ballar TARKIBI (bitta pas bilan, tezkor):
    davomat, oddiy test, oddiy test streak bonusi, A+ ball, A+ streak bonusi, qo'lda tuzatish, jami
    va hozirgi streak uzunligi. get_leaderboard va paneldagi "Reyting" shundan foydalanadi."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT telegram_id, full_name FROM users WHERE is_registered = 1"
        ) as cursor:
            users = await cursor.fetchall()

        async with db.execute(
            "SELECT telegram_id, COUNT(*) AS cnt FROM attendance_records GROUP BY telegram_id"
        ) as cursor:
            attendance_counts = {row["telegram_id"]: row["cnt"] for row in await cursor.fetchall()}

        async with db.execute(
            "SELECT id, end_time, created_at FROM tests ORDER BY id ASC"
        ) as cursor:
            test_rows = [(row[0], row[1], row[2]) for row in await cursor.fetchall()]

        async with db.execute(
            "SELECT test_id, telegram_id, submitted_at FROM test_submissions"
        ) as cursor:
            submitted_set = {(row["test_id"], row["telegram_id"]): (row["submitted_at"] or "") for row in await cursor.fetchall()}

        async with db.execute(
            "SELECT telegram_id, SUM(score) AS total_score FROM test_submissions GROUP BY telegram_id"
        ) as cursor:
            test_scores = {row["telegram_id"]: row["total_score"] for row in await cursor.fetchall()}

        async with db.execute(
            "SELECT telegram_id, SUM(delta) AS total_delta FROM score_adjustments GROUP BY telegram_id"
        ) as cursor:
            adjustments = {row["telegram_id"]: row["total_delta"] for row in await cursor.fetchall()}

        # ---- A+ testlar ----
        async with db.execute(
            "SELECT id, end_time, created_at FROM aplus_tests ORDER BY id ASC"
        ) as cursor:
            aplus_rows = [(row[0], row[1], row[2]) for row in await cursor.fetchall()]

        async with db.execute(
            "SELECT test_id, telegram_id, submitted_at FROM aplus_submissions"
        ) as cursor:
            aplus_submitted_set = {(row["test_id"], row["telegram_id"]): (row["submitted_at"] or "") for row in await cursor.fetchall()}

        async with db.execute(
            "SELECT telegram_id, SUM(score) AS total_score FROM aplus_submissions GROUP BY telegram_id"
        ) as cursor:
            aplus_scores = {row["telegram_id"]: row["total_score"] for row in await cursor.fetchall()}

    now_str = _now_deadline_str()
    strict_since = await get_streak_strict_since()
    streak_items = _merge_streak_items(test_rows, aplus_rows)   # hamma o'quvchi uchun bir xil
    result = []
    for u in users:
        tid = u["telegram_id"]
        attendance_coins = attendance_counts.get(tid, 0)
        submitted_by_kind = (submitted_set, aplus_submitted_set)
        getter = lambda kind, test_id, _t=tid: submitted_by_kind[kind].get((test_id, _t))
        test_streak_coins, aplus_streak_coins = _unified_streak_bonuses(streak_items, getter, now_str, strict_since)
        streak_now = _unified_current_streak(streak_items, getter, now_str, strict_since)
        tests = test_scores.get(tid, 0) or 0
        aplus = aplus_scores.get(tid, 0) or 0
        adj = adjustments.get(tid, 0) or 0
        result.append({
            "telegram_id": tid, "full_name": u["full_name"],
            "attendance": attendance_coins, "tests": tests, "tests_streak": test_streak_coins,
            "aplus": aplus, "aplus_streak": aplus_streak_coins, "adjustments": adj,
            "total": attendance_coins + tests + test_streak_coins + aplus + aplus_streak_coins + adj,
            "streak_now": streak_now,
        })
    return result


async def get_leaderboard(limit: int = 50):
    rows = await get_coin_breakdowns()
    leaderboard = [
        {"telegram_id": r["telegram_id"], "full_name": r["full_name"], "coins": r["total"]} for r in rows
    ]
    leaderboard.sort(key=lambda r: (-r["coins"], r["full_name"] or ""))
    return leaderboard[:limit]


async def get_panel_ranking(search: str | None, limit: int, offset: int):
    """Panel "Reyting": ball bo'yicha kamayish tartibida (teng bo'lsa - ism bo'yicha). rank - umumiy o'rin
    (teng ballilar bir xil o'rinda); qidiruv o'rinni o'zgartirmaydi. Qaytaradi: (sahifa, qidiruvga mos jami)."""
    rows = await get_coin_breakdowns()
    rows.sort(key=lambda r: (-r["total"], (r["full_name"] or "").lower()))
    rank = 0
    prev = None
    for i, r in enumerate(rows):
        if r["total"] != prev:
            rank = i + 1
            prev = r["total"]
        r["rank"] = rank
    if search:
        q = search.strip().lower()
        rows = [r for r in rows if q in (r["full_name"] or "").lower()]
    return rows[offset:offset + limit], len(rows)


# ---------- Rejalashtirilgan xabar (haftalik broadcast) ----------

async def get_broadcast_schedule():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM broadcast_schedule WHERE id = 1"
        ) as cursor:
            return await cursor.fetchone()


async def save_broadcast_schedule(
    message: str, day_of_week: int, time_of_day: str, enabled: bool, updated_by: int
):
    """Sozlamalar har safar saqlanganda `last_sent_week` ni ham tozalaydi —
    aks holda admin xabar/vaqtni o'zgartirsa ham, shu hafta uchun "allaqachon
    yuborilgan" deb hisoblanib, yangi sozlama hech qachon jo'natilmasdi."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO broadcast_schedule
                   (id, message, day_of_week, time_of_day, enabled, updated_by, updated_at, last_sent_week)
               VALUES (1, ?, ?, ?, ?, ?, datetime('now'), NULL)
               ON CONFLICT(id) DO UPDATE SET
                   message = excluded.message,
                   day_of_week = excluded.day_of_week,
                   time_of_day = excluded.time_of_day,
                   enabled = excluded.enabled,
                   updated_by = excluded.updated_by,
                   last_sent_week = NULL,
                   updated_at = excluded.updated_at""",
            (message, day_of_week, time_of_day, int(enabled), updated_by),
        )
        await db.commit()


async def mark_broadcast_sent(week_key: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE broadcast_schedule SET last_sent_week = ? WHERE id = 1", (week_key,)
        )
        await db.commit()


async def set_broadcast_schedule_file(file_data: str | None, file_name: str | None, updated_by: int):
    """Rejalashtirilgan xabarga PDF (yoki boshqa fayl) biriktiradi/olib tashlaydi
    (file_data=None bo'lsa - olib tashlash). Agar hali umuman sozlama
    saqlanmagan bo'lsa (birinchi marta), bo'sh qiymatlar bilan qator yaratadi -
    admin keyinroq matn/kun/vaqtni "⚙️ Sozlamalar"dan to'ldirishi mumkin."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO broadcast_schedule
                   (id, message, day_of_week, time_of_day, enabled, updated_by, updated_at, file_data, file_name)
               VALUES (1, '', 0, '09:00', 0, ?, datetime('now'), ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   file_data = excluded.file_data,
                   file_name = excluded.file_name,
                   updated_by = excluded.updated_by,
                   updated_at = excluded.updated_at""",
            (updated_by, file_data, file_name),
        )
        await db.commit()


# ---------- Haftalik hisobot rejasi (haqiqiy test natijalari asosida) ----------
# Bir nechta kun/vaqt qo'shish mumkin (masalan har Dushanba VA har Juma).

async def get_report_schedules():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM report_schedule ORDER BY day_of_week, time_of_day"
        ) as cursor:
            return await cursor.fetchall()


async def add_report_schedule(day_of_week: int, time_of_day: str, enabled: bool, updated_by: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO report_schedule (day_of_week, time_of_day, enabled, updated_by, updated_at)
               VALUES (?, ?, ?, ?, datetime('now'))""",
            (day_of_week, time_of_day, int(enabled), updated_by),
        )
        await db.commit()
        return cursor.lastrowid


async def update_report_schedule(schedule_id: int, day_of_week: int, time_of_day: str, enabled: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """UPDATE report_schedule SET day_of_week = ?, time_of_day = ?, enabled = ?, updated_at = datetime('now')
               WHERE id = ?""",
            (day_of_week, time_of_day, int(enabled), schedule_id),
        )
        await db.commit()


async def delete_report_schedule(schedule_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM report_schedule WHERE id = ?", (schedule_id,))
        await db.commit()


async def get_report_last_sent_at() -> str | None:
    return await get_setting("report_last_sent_at")


async def mark_report_sent(sent_at_iso: str):
    await set_setting("report_last_sent_at", sent_at_iso)


async def get_submissions_since(since_iso: str):
    """Berilgan vaqtdan keyin topshirilgan BARCHA natijalarni (oddiy test +
    A+ test) birlashtirib qaytaradi - har biri qaysi "mavzu"ga (testga)
    tegishli ekani va kimning natijasi ekani bilan birga. Haftalik hisobot
    PDF'ini shundan yig'iladi."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT 'oddiy' AS kind, t.id AS test_id, COALESCE(t.name, t.code) AS test_name,
                      t.created_at AS test_created_at, ts.telegram_id, u.full_name,
                      ts.score, t.total_questions AS max_score, ts.submitted_at
               FROM test_submissions ts
               JOIN tests t ON t.id = ts.test_id
               LEFT JOIN users u ON u.telegram_id = ts.telegram_id
               WHERE ts.submitted_at > ?
               UNION ALL
               SELECT 'aplus' AS kind, at.id AS test_id, COALESCE(at.name, at.code) AS test_name,
                      at.created_at AS test_created_at, aps.telegram_id, u.full_name,
                      aps.score, at.question_count * 2 AS max_score, aps.submitted_at
               FROM aplus_submissions aps
               JOIN aplus_tests at ON at.id = aps.test_id
               LEFT JOIN users u ON u.telegram_id = aps.telegram_id
               WHERE aps.submitted_at > ?
               ORDER BY test_created_at, submitted_at""",
            (since_iso, since_iso),
        ) as cursor:
            return await cursor.fetchall()


# ---------- Yangi faollashtirilgan mavzular haqida xabar berish ----------

async def get_unnotified_tests():
    # Xabar faqat test BOSHLANISH vaqti kelganda yuboriladi, yaratilgan zahoti emas.
    now = now_tashkent_str()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM tests WHERE is_active = 1 AND (notified IS NULL OR notified = 0) "
            "AND (start_time IS NULL OR start_time <= ?)",
            (now,),
        ) as cursor:
            return await cursor.fetchall()


async def mark_test_notified(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tests SET notified = 1 WHERE id = ?", (test_id,))
        await db.commit()


async def get_unnotified_aplus_tests():
    # Xabar faqat test BOSHLANISH vaqti kelganda yuboriladi, yaratilgan zahoti emas.
    now = now_tashkent_str()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM aplus_tests WHERE is_active = 1 AND (notified IS NULL OR notified = 0) "
            "AND (start_time IS NULL OR start_time <= ?)",
            (now,),
        ) as cursor:
            return await cursor.fetchall()


async def mark_aplus_test_notified(test_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE aplus_tests SET notified = 1 WHERE id = ?", (test_id,))
        await db.commit()


async def get_unnotified_special_tasks():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM special_tasks WHERE is_active = 1 AND (notified IS NULL OR notified = 0)"
        ) as cursor:
            return await cursor.fetchall()


async def mark_special_task_notified(task_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE special_tasks SET notified = 1 WHERE id = ?", (task_id,))
        await db.commit()


# ---------- Admin panel (Mini App) ----------
# Admin/Boss uchun "🖥 Admin panel" Mini App'i shu funksiyalardan foydalanadi.
# Har bir o'quvchi uchun vazifa va davomat hisobi FAQAT u ro'yxatdan o'tganidan
# keyingi testlar/sessiyalar bo'yicha olinadi - yangi qo'shilgan o'quvchi hali
# bo'lmagan testlar uchun "qilmagan" hisoblanmaydi va ro'yxat tepasiga chiqmaydi.

_PANEL_COLS = (
    "telegram_id", "full_name", "course", "region", "district", "phone",
    "registered_at", "role", "days_registered", "tests_done", "tests_total",
    "attendance_attended", "attendance_total", "called_at", "called_by", "call_count",
    "tests_missed", "attendance_missed",
)

_PANEL_INNER = """
    SELECT u.telegram_id, u.full_name, u.course, u.region, u.district, u.phone,
           u.registered_at, u.role,
           CAST(julianday('now') - julianday(u.registered_at) AS INTEGER) AS days_registered,
           COALESCE(ts.cnt, 0) + COALESCE(ap.cnt, 0) AS tests_done,
           (SELECT COUNT(*) FROM tests t WHERE t.created_at >= u.registered_at)
             + (SELECT COUNT(*) FROM aplus_tests t WHERE t.created_at >= u.registered_at) AS tests_total,
           COALESCE(att.cnt, 0) AS attendance_attended,
           (SELECT COUNT(*) FROM attendance_sessions s WHERE s.created_at >= u.registered_at) AS attendance_total,
           cm.called_at AS called_at, cm.by_name AS called_by, COALESCE(cm.call_count, 0) AS call_count
    FROM users u
    LEFT JOIN panel_call_marks cm ON cm.telegram_id = u.telegram_id
    LEFT JOIN (
        SELECT s.telegram_id, COUNT(*) AS cnt
        FROM test_submissions s
        JOIN tests t ON t.id = s.test_id
        JOIN users x ON x.telegram_id = s.telegram_id
        WHERE t.created_at >= x.registered_at
        GROUP BY s.telegram_id
    ) ts ON ts.telegram_id = u.telegram_id
    LEFT JOIN (
        SELECT s.telegram_id, COUNT(*) AS cnt
        FROM aplus_submissions s
        JOIN aplus_tests t ON t.id = s.test_id
        JOIN users x ON x.telegram_id = s.telegram_id
        WHERE t.created_at >= x.registered_at
        GROUP BY s.telegram_id
    ) ap ON ap.telegram_id = u.telegram_id
    LEFT JOIN (
        SELECT r.telegram_id, COUNT(*) AS cnt
        FROM attendance_records r
        JOIN attendance_sessions a ON a.id = r.session_id
        JOIN users x ON x.telegram_id = r.telegram_id
        WHERE a.created_at >= x.registered_at
        GROUP BY r.telegram_id
    ) att ON att.telegram_id = u.telegram_id
    WHERE u.is_registered = 1 {extra_where}
"""

# "Eng yomonlar birinchi": ro'yxatdan o'tganidan beri eng ko'p vazifa qilmaganlar
# tepada, ko'p topshirgan pastda. Teng bo'lsa - avval ro'yxatdan o'tgani eskirog'i,
# keyin davomatdan ko'proq qolgani. telegram_id oxirida - sahifalashda ("Yana
# ko'rish") tartib barqaror bo'lishi uchun.
_PANEL_ORDER_WORST = "tests_missed DESC, registered_at ASC, attendance_missed DESC, telegram_id ASC"
_PANEL_ORDER_NEWEST = "registered_at DESC, telegram_id ASC"


def _panel_row_to_dict(r):
    return {c: r[i] for i, c in enumerate(_PANEL_COLS)}


_call_marks_ready = False


async def ensure_call_marks_table():
    """"Qo'ng'iroq qilingan" belgilari jadvali (bir marta, keyingi chaqiruvlarda tekshirilmaydi).
    Panel so'rovlari shu jadvalga LEFT JOIN qiladi, shuning uchun u har doim mavjud bo'lishi shart."""
    global _call_marks_ready
    if _call_marks_ready:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS panel_call_marks ("
            "telegram_id INTEGER PRIMARY KEY, "
            "by_id INTEGER, "
            "by_name TEXT, "
            "called_at TEXT, "
            "call_count INTEGER NOT NULL DEFAULT 1)"
        )
        await db.commit()
    _call_marks_ready = True


async def mark_student_called(telegram_id: int, by_id: int, by_name: str):
    """Belgi qo'yadi (yoki yana bir marta qo'ng'iroq qilinganini yozadi: sanasi/kim yangilanadi,
    soni 1 ga oshadi)."""
    await ensure_call_marks_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO panel_call_marks (telegram_id, by_id, by_name, called_at, call_count) "
            "VALUES (?, ?, ?, datetime('now'), 1) "
            "ON CONFLICT(telegram_id) DO UPDATE SET by_id = excluded.by_id, by_name = excluded.by_name, "
            "called_at = datetime('now'), call_count = call_count + 1",
            (telegram_id, by_id, by_name),
        )
        await db.commit()


async def clear_student_call_mark(telegram_id: int):
    await ensure_call_marks_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM panel_call_marks WHERE telegram_id = ?", (telegram_id,))
        await db.commit()


def _panel_where(search, absent_session_id, uncalled=False):
    clauses, params = [], []
    if uncalled:
        clauses.append("AND cm.telegram_id IS NULL")
    if search:
        clauses.append("AND LOWER(u.full_name) LIKE ?")
        params.append(f"%{search.strip().lower()}%")
    if absent_session_id is not None:
        clauses.append(
            "AND u.telegram_id NOT IN "
            "(SELECT telegram_id FROM attendance_records WHERE session_id = ?)"
        )
        params.append(absent_session_id)
    return " ".join(clauses), params


async def get_last_attendance_session_id():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id FROM attendance_sessions ORDER BY created_at DESC, id DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None


async def get_panel_students(search=None, absent_session_id=None, worst_first=True,
                             limit=20, offset=0, uncalled=False):
    """(items, total) qaytaradi. items - lug'atlar ro'yxati."""
    await ensure_call_marks_table()
    extra, params = _panel_where(search, absent_session_id, uncalled)
    inner = _PANEL_INNER.format(extra_where=extra)
    order = _PANEL_ORDER_WORST if worst_first else _PANEL_ORDER_NEWEST
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"SELECT COUNT(*) FROM ({inner})", tuple(params)) as cursor:
            total = (await cursor.fetchone())[0]
        sql = (
            "SELECT *, (tests_total - tests_done) AS tests_missed, "
            "(attendance_total - attendance_attended) AS attendance_missed "
            f"FROM ({inner}) ORDER BY {order} LIMIT ? OFFSET ?"
        )
        async with db.execute(sql, tuple(params) + (limit, offset)) as cursor:
            rows = await cursor.fetchall()
    return [_panel_row_to_dict(r) for r in rows], total


async def get_panel_summary(last_session_id=None):
    """Panel tepasidagi umumiy ko'rsatkichlar."""
    await ensure_call_marks_table()
    inner = _PANEL_INNER.format(extra_where="")
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT COUNT(*), "
            f"SUM(CASE WHEN tests_total > 0 AND tests_done = 0 THEN 1 ELSE 0 END), "
            f"SUM(CASE WHEN tests_total > 0 AND tests_done > 0 THEN 1 ELSE 0 END) "
            f"FROM ({inner})"
        ) as cursor:
            row = await cursor.fetchone()
        students, no_homework, with_homework = row[0] or 0, row[1] or 0, row[2] or 0

        absent = 0
        if last_session_id is not None:
            async with db.execute(
                "SELECT COUNT(*) FROM users WHERE is_registered = 1 AND telegram_id NOT IN "
                "(SELECT telegram_id FROM attendance_records WHERE session_id = ?)",
                (last_session_id,),
            ) as cursor:
                absent = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT (SELECT COUNT(*) FROM tests) + (SELECT COUNT(*) FROM aplus_tests), "
            "(SELECT COUNT(*) FROM attendance_sessions)"
        ) as cursor:
            tests_count, sessions_count = await cursor.fetchone()

    return {
        "students": students,
        "no_homework": no_homework,
        "with_homework": with_homework,
        "absent_last_session": absent,
        "tests_count": tests_count,
        "sessions_count": sessions_count,
    }


async def get_panel_student(telegram_id: int):
    """Bitta o'quvchi (panel ko'rsatkichlari bilan) yoki None."""
    await ensure_call_marks_table()
    inner = _PANEL_INNER.format(extra_where="AND u.telegram_id = ?")
    sql = (
        "SELECT *, (tests_total - tests_done) AS tests_missed, "
        f"(attendance_total - attendance_attended) AS attendance_missed FROM ({inner})"
    )
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(sql, (telegram_id,)) as cursor:
            r = await cursor.fetchone()
    return _panel_row_to_dict(r) if r else None


async def get_panel_student_section(telegram_id: int, section: str, limit: int, offset: int):
    """section: 'tests' | 'aplus' | 'attendance'. (items, total) qaytaradi."""
    async with aiosqlite.connect(DB_PATH) as db:
        if section == "tests":
            count_sql, count_args = (
                "SELECT COUNT(*) FROM test_submissions WHERE telegram_id = ?", (telegram_id,))
            sql = (
                "SELECT COALESCE(t.name, t.code) AS name, ts.score, t.total_questions AS total, "
                "ts.submitted_at AS at FROM test_submissions ts JOIN tests t ON t.id = ts.test_id "
                "WHERE ts.telegram_id = ? ORDER BY ts.submitted_at DESC LIMIT ? OFFSET ?")
            cols = ("name", "score", "total", "at")
        elif section == "aplus":
            count_sql, count_args = (
                "SELECT COUNT(*) FROM aplus_submissions WHERE telegram_id = ?", (telegram_id,))
            sql = (
                "SELECT COALESCE(t.name, t.code) AS name, s.score, t.question_count AS total, "
                "s.submitted_at AS at FROM aplus_submissions s JOIN aplus_tests t ON t.id = s.test_id "
                "WHERE s.telegram_id = ? ORDER BY s.submitted_at DESC LIMIT ? OFFSET ?")
            cols = ("name", "score", "total", "at")
        else:
            since = "(SELECT registered_at FROM users WHERE telegram_id = ?)"
            count_sql, count_args = (
                f"SELECT COUNT(*) FROM attendance_sessions WHERE created_at >= {since}", (telegram_id,))
            sql = (
                "SELECT s.code AS name, CASE WHEN r.telegram_id IS NULL THEN 0 ELSE 1 END AS attended, "
                "s.created_at AS at FROM attendance_sessions s "
                "LEFT JOIN attendance_records r ON r.session_id = s.id AND r.telegram_id = ? "
                f"WHERE s.created_at >= {since} "
                "ORDER BY s.created_at DESC, s.id DESC LIMIT ? OFFSET ?")
            cols = ("name", "attended", "at")
        async with db.execute(count_sql, count_args) as cursor:
            total = (await cursor.fetchone())[0]
        args = (telegram_id, telegram_id, limit, offset) if section == "attendance" \
            else (telegram_id, limit, offset)
        async with db.execute(sql, args) as cursor:
            rows = await cursor.fetchall()
    return [{c: r[i] for i, c in enumerate(cols)} for r in rows], total


async def _ensure_admin_notes(db):
    await db.execute(
        "CREATE TABLE IF NOT EXISTS admin_notes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "telegram_id INTEGER NOT NULL, "
        "author_name TEXT NOT NULL, "
        "note TEXT NOT NULL, "
        "created_at TEXT NOT NULL)"
    )


async def get_panel_notes(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_admin_notes(db)
        async with db.execute(
            "SELECT id, author_name, note, created_at FROM admin_notes "
            "WHERE telegram_id = ? ORDER BY created_at DESC, id DESC",
            (telegram_id,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"id": r[0], "author_name": r[1], "note": r[2], "created_at": r[3]} for r in rows]


async def add_panel_note(telegram_id: int, author_name: str, note: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_admin_notes(db)
        await db.execute(
            "INSERT INTO admin_notes (telegram_id, author_name, note, created_at) "
            "VALUES (?, ?, ?, datetime('now'))",
            (telegram_id, author_name, note),
        )
        await db.commit()


# ---------- "Hisobot olish" tugmalari (davomat / testlar) ----------
# Avtomatik hisobotlar (har bir davomat/test muddati tugaganda) o'rniga Boss va
# adminlar xohlagan payti tugma bosib, OXIRGI olgan hisobotidan keyingi
# yakunlangan davomat/testlarni oladi. Har kim uchun alohida "belgi" (kursor)
# saqlanadi - Boss hisobot olsa, adminniki o'zgarmaydi. Kursor - oxirgi hisobotga
# kirgan elementning id'si. Birinchi hisobot - bu funksiya ishga tushgandan KEYINGI
# ma'lumotlar (tarix qo'shib yuborilmaydi), buni "baza chizig'i" (baseline) belgilaydi.

REPORT_KINDS = ("attendance", "tests", "aplus")


async def _report_items(kind: str):
    """kind bo'yicha barcha elementlar (id o'sish tartibida) va yakunlangani-yo'qligi."""
    now_str = _now_deadline_str()
    async with aiosqlite.connect(DB_PATH) as db:
        if kind == "attendance":
            sql = "SELECT id, code, created_at, is_active FROM attendance_sessions ORDER BY id ASC"
        elif kind == "tests":
            sql = "SELECT id, code, created_at, end_time, name FROM tests ORDER BY id ASC"
        else:
            sql = "SELECT id, code, created_at, end_time, name FROM aplus_tests ORDER BY id ASC"
        async with db.execute(sql) as cursor:
            rows = await cursor.fetchall()

    items = []
    for r in rows:
        if kind == "attendance":
            finished = not r[3]
            items.append({"id": r[0], "code": r[1], "created_at": r[2], "name": None, "finished": finished})
        else:
            end = r[3]
            finished = (not end) or str(end) <= now_str
            items.append({"id": r[0], "code": r[1], "created_at": r[2], "name": r[4], "finished": finished})
    return items


async def ensure_report_baselines():
    """Har bir tur uchun baza chizig'ini BIR MARTA belgilaydi: hozirgacha yakunlangan
    hamma narsa "eski" hisoblanadi (hisobotga kirmaydi). Hali tugamaganlar kelgusi
    hisobotga kiradi."""
    for kind in REPORT_KINDS:
        key = f"rep_base:{kind}"
        if await get_setting(key) is not None:
            continue
        items = await _report_items(kind)
        unfinished = [i["id"] for i in items if not i["finished"]]
        if unfinished:
            base = min(unfinished) - 1
        else:
            base = max((i["id"] for i in items), default=0)
        await set_setting(key, str(base))


async def get_report_batch(kind: str, user_id: int):
    """(elementlar, yangi_kursor, oxirgi_hisobot_vaqti). Elementlar - kursordan keyingi
    yakunlangan elementlar; hali tugamagan element uchragach to'xtaydi (u va undan
    keyingilari keyingi hisobotga qoladi - shunda hech narsa tushib qolmaydi va
    takrorlanmaydi)."""
    await ensure_report_baselines()
    cursor_raw = await get_setting(f"rep_cur:{kind}:{user_id}")
    if cursor_raw is None:
        cursor_raw = await get_setting(f"rep_base:{kind}", "0")
    cursor_id = int(cursor_raw or 0)
    last_at = await get_setting(f"rep_at:{kind}:{user_id}")

    batch = []
    for item in await _report_items(kind):
        if item["id"] <= cursor_id:
            continue
        if not item["finished"]:
            break
        batch.append(item)
    new_cursor = batch[-1]["id"] if batch else cursor_id
    return batch, new_cursor, last_at


async def commit_report_cursor(kind: str, user_id: int, new_cursor: int):
    """Hisobot muvaffaqiyatli yuborilgandan KEYIN chaqiriladi."""
    from timezone_utils import now_tashkent
    await set_setting(f"rep_cur:{kind}:{user_id}", str(new_cursor))
    await set_setting(f"rep_at:{kind}:{user_id}", now_tashkent().strftime("%d.%m.%Y %H:%M"))


async def get_report_students():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT telegram_id, full_name, registered_at FROM users "
            "WHERE is_registered = 1 ORDER BY full_name COLLATE NOCASE ASC"
        ) as cursor:
            rows = await cursor.fetchall()
    return [{"telegram_id": r[0], "full_name": r[1], "registered_at": r[2]} for r in rows]


async def get_report_attendance_records(session_ids):
    """{(session_id, telegram_id)} - kim qaysi sessiyada qatnashgan."""
    if not session_ids:
        return set()
    marks = ",".join("?" for _ in session_ids)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT session_id, telegram_id FROM attendance_records WHERE session_id IN ({marks})",
            tuple(session_ids),
        ) as cursor:
            return {(r[0], r[1]) for r in await cursor.fetchall()}


async def get_report_submission_scores(kind: str, test_ids):
    """{(test_id, telegram_id): score} - oddiy ('tests') yoki A+ ('aplus') testlar."""
    if not test_ids:
        return {}
    table = "test_submissions" if kind == "tests" else "aplus_submissions"
    marks = ",".join("?" for _ in test_ids)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT test_id, telegram_id, score FROM {table} WHERE test_id IN ({marks})",
            tuple(test_ids),
        ) as cursor:
            return {(r[0], r[1]): r[2] for r in await cursor.fetchall()}


_PANEL_REPORT_KINDS = {
    # kind: (jadval, ustunlar, qatnashish jadvali, tashqi kalit, ball ifodasi)
    "tests": ("tests", "t.id, t.code, t.name, t.created_at, t.end_time, t.is_active",
              "test_submissions", "test_id", "AVG(s.score)"),
    "aplus": ("aplus_tests", "t.id, t.code, t.name, t.created_at, t.end_time, t.is_active",
              "aplus_submissions", "test_id", "AVG(s.score)"),
    "attendance": ("attendance_sessions", "t.id, t.code, NULL, t.created_at, NULL, t.is_active",
                   "attendance_records", "session_id", "NULL"),
}


async def get_panel_reports(kind: str, limit: int = 30, offset: int = 0):
    """Panel "Hisobotlar" bo'limi: har bir test/davomat uchun UMUMIY sonlar (o'quvchilar ro'yxatisiz).
    kind: 'tests' | 'aplus' | 'attendance'. done - ishlaganlar/qatnashganlar, total - o'sha payt
    ro'yxatdan o'tgan o'quvchilar (keyin ro'yxatdan o'tganlar hisobga olinmaydi), avg - o'rtacha ball.
    Qaytaradi: (elementlar - yangisi birinchi, jami elementlar soni).
    Baza tarmoq orqali (Turso) bo'lgani uchun hammasi BITTA so'rovda olinadi (har element uchun
    alohida so'rov yuborish sekin edi)."""
    table, cols, sub_table, fk, score = _PANEL_REPORT_KINDS[kind]
    now_str = _now_deadline_str()
    eligible = "u.is_registered = 1 AND (u.registered_at IS NULL OR u.registered_at <= t.created_at)"
    sql = (
        f"SELECT {cols}, "
        f"(SELECT COUNT(*) FROM users u WHERE {eligible}) AS total, "
        f"(SELECT COUNT(*) FROM {sub_table} s JOIN users u ON u.telegram_id = s.telegram_id "
        f"  WHERE s.{fk} = t.id AND {eligible}) AS done, "
        + (f"(SELECT AVG(s.score) FROM {sub_table} s JOIN users u ON u.telegram_id = s.telegram_id "
           f"  WHERE s.{fk} = t.id AND {eligible}) AS avg "
           if kind != "attendance" else "NULL AS avg ")
        + f"FROM {table} t ORDER BY t.id DESC LIMIT ? OFFSET ?"
    )
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"SELECT COUNT(*) FROM {table}") as c:
            total_items = (await c.fetchone())[0]
        async with db.execute(sql, (limit, offset)) as c:
            rows = await c.fetchall()
    items = []
    for tid, code, name, created_at, end_time, is_active, total, done, avg in rows:
        if kind == "attendance":
            finished = not is_active
        else:
            finished = (not end_time) or str(end_time) <= now_str
        items.append({
            "id": tid, "code": code, "name": name, "created_at": created_at,
            "done": done or 0, "total": total or 0,
            "avg": round(avg, 1) if avg is not None else None,
            "finished": bool(finished),
        })
    return items, total_items


async def get_panel_report_participants(kind: str, test_id: int):
    """Bitta test/A+/davomatni ishlagan o'quvchilar (panelda "Hisobotlar" ichida ochiladi).
    Qaytaradi: (sarlavha ma'lumoti yoki None, o'quvchilar ro'yxati)."""
    table, _cols, sub_table, fk, _score = _PANEL_REPORT_KINDS[kind]
    async with aiosqlite.connect(DB_PATH) as db:
        if kind == "attendance":
            head_sql = "SELECT id, code, NULL, created_at, NULL FROM attendance_sessions WHERE id = ?"
            rows_sql = (
                "SELECT s.telegram_id, u.full_name, NULL, s.submitted_at FROM attendance_records s "
                "JOIN users u ON u.telegram_id = s.telegram_id AND u.is_registered = 1 "
                "WHERE s.session_id = ? ORDER BY s.submitted_at ASC"
            )
        else:
            head_sql = f"SELECT id, code, name, created_at, end_time FROM {table} WHERE id = ?"
            rows_sql = (
                f"SELECT s.telegram_id, u.full_name, s.score, s.submitted_at FROM {sub_table} s "
                "JOIN users u ON u.telegram_id = s.telegram_id AND u.is_registered = 1 "
                f"WHERE s.{fk} = ? ORDER BY s.submitted_at ASC"
            )
        async with db.execute(head_sql, (test_id,)) as c:
            head = await c.fetchone()
        if not head:
            return None, []
        async with db.execute(rows_sql, (test_id,)) as c:
            rows = await c.fetchall()
    end_time = head[4]
    people = []
    for tid, name, score, submitted_at in rows:
        late = bool(end_time) and str(submitted_at or "")[:16].replace(" ", "T") > str(end_time)[:16]
        people.append({
            "telegram_id": tid, "full_name": name, "score": score,
            "submitted_at": submitted_at, "late": bool(late) if kind != "attendance" else False,
        })
    info = {"id": head[0], "code": head[1], "name": head[2], "created_at": head[3], "end_time": end_time}
    return info, people


async def delete_report_submission(kind: str, test_id: int, telegram_id: int):
    """O'quvchining test/A+ natijasini o'chiradi (u testni qayta ishlay oladi). Ballar natijadan
    hisoblanadi (alohida saqlanmaydi), shuning uchun o'chirilgan natijaning bali va streak'dagi
    hissasi ham o'z-o'zidan olib tashlanadi. O'chirilgan natija balini qaytaradi, topilmasa None."""
    if kind not in ("tests", "aplus"):
        return None
    sub_table = "test_submissions" if kind == "tests" else "aplus_submissions"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT score FROM {sub_table} WHERE test_id = ? AND telegram_id = ?", (test_id, telegram_id)
        ) as c:
            row = await c.fetchone()
        if not row:
            return None
        await db.execute(f"DELETE FROM {sub_table} WHERE test_id = ? AND telegram_id = ?", (test_id, telegram_id))
        await db.commit()
    return row[0]
