"""Test Mini App (WebApp) uchun aiohttp server.

Bitta aiohttp ilova ham statik fayllarni (HTML/CSS/JS), ham API'ni xizmat qiladi
(shu sabab CORS sozlash shart emas - hammasi bitta origin'dan).
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import random
import re
import time
from datetime import datetime
from urllib.parse import parse_qsl

import aiohttp
from aiohttp import web

import config
import database as db
from answer_check import answers_equivalent
from config import ALLOWED_ORIGINS, BOT_TOKEN, can_message_student, can_remove_student, can_reset_submission, can_use_panel, is_admin, is_boss
from quiz_structure import all_questions, options_for, DEFAULT_TOTAL_QUESTIONS
from timezone_utils import now_tashkent

ADMIN_SYNC_INTERVAL_SECONDS = 60

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_INIT_DATA_AGE = 24 * 60 * 60  # 24 soat

log = logging.getLogger("webapp")


def verify_init_data(init_data: str):
    """Telegram WebApp initData imzosini tekshiradi.

    To'g'ri bo'lsa foydalanuvchi ma'lumotini (dict) qaytaradi, aks holda None.
    """
    if not init_data:
        log.warning("initData BO'SH keldi (Telegram tomonidan yuborilmadi)")
        return None

    try:
        pairs = dict(parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        log.warning("initData formatini o'qib bo'lmadi: %r", init_data[:200])
        return None

    received_hash = pairs.pop("hash", None)
    if not received_hash:
        log.warning("initData ichida 'hash' maydoni yo'q: %r", pairs)
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    computed_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        log.warning(
            "HASH MOS EMAS!\n  data_check_string=%r\n  received_hash=%s\n  computed_hash=%s\n  BOT_TOKEN(oxiri)=...%s",
            data_check_string,
            received_hash,
            computed_hash,
            BOT_TOKEN[-6:],
        )
        return None

    auth_date = pairs.get("auth_date")
    if not auth_date or time.time() - int(auth_date) > MAX_INIT_DATA_AGE:
        log.warning("auth_date eskirgan yoki yo'q: %r", auth_date)
        return None

    user_raw = pairs.get("user")
    if not user_raw:
        return None

    try:
        return json.loads(user_raw)
    except ValueError:
        return None


def _generate_code() -> str:
    return f"{random.randint(0, 999999):06d}"


def _now_str() -> str:
    """datetime-local input formatiga mos joriy vaqt (YYYY-MM-DDTHH:MM) -
    O'ZBEKISTON (Toshkent) vaqti bo'yicha, server qayerda joylashganidan
    qat'iy nazar (qarang: timezone_utils.py)."""
    return now_tashkent().strftime("%Y-%m-%dT%H:%M")


def _build_details(correct_answers: dict, user_answers: dict, total_questions: int):
    details = []
    for q in range(1, total_questions + 1):
        key = str(q)
        details.append(
            {
                "question": q,
                "your_answer": user_answers.get(key),
                "correct_answer": correct_answers.get(key),
                "is_correct": user_answers.get(key) == correct_answers.get(key),
            }
        )
    return details


async def create_test_handler(request: web.Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)

    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    name = (body.get("name") or "").strip()
    if not name:
        return web.json_response({"error": "missing_name"}, status=400)

    total_questions = body.get("total_questions", DEFAULT_TOTAL_QUESTIONS)
    if not isinstance(total_questions, int) or total_questions < 1:
        return web.json_response({"error": "invalid_total_questions"}, status=400)

    answers = body.get("answers", {})
    if not isinstance(answers, dict):
        return web.json_response({"error": "invalid_answers"}, status=400)

    for q in range(1, total_questions + 1):
        key = str(q)
        if answers.get(key) not in options_for(q):
            return web.json_response(
                {"error": "incomplete_or_invalid", "question": q}, status=400
            )

    start_time = body.get("start_time")
    end_time = body.get("end_time")
    if not start_time or not end_time:
        return web.json_response({"error": "missing_time"}, status=400)
    if end_time <= start_time:
        return web.json_response({"error": "invalid_time_range"}, status=400)

    show_wrong_answers = bool(body.get("show_wrong_answers", True))

    code = _generate_code()
    while await db.code_exists(code):
        code = _generate_code()

    await db.create_test(
        code, user["id"], answers, start_time, end_time, name, total_questions, show_wrong_answers
    )

    saved = await db.get_test_by_code(code)
    if not saved:
        log.error("Test yaratildi deb hisoblandi, lekin bazada topilmadi! code=%s", code)
        return web.json_response({"error": "save_failed"}, status=500)

    return web.json_response({"code": code})


async def get_test_edit_data_handler(request: web.Request):
    try:
        test_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "not_found"}, status=404)

    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    test = await db.get_test_by_id(test_id)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)

    return web.json_response(
        {
            "code": test["code"],
            "name": test["name"] or "",
            "answers": json.loads(test["answers"]),
            "start_time": test["start_time"],
            "end_time": test["end_time"],
            "total_questions": test["total_questions"] or DEFAULT_TOTAL_QUESTIONS,
            "show_wrong_answers": _show_wrong_answers(test),
        }
    )


async def update_test_handler(request: web.Request):
    try:
        test_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "not_found"}, status=404)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    test = await db.get_test_by_id(test_id)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)

    name = (body.get("name") or "").strip()
    if not name:
        return web.json_response({"error": "missing_name"}, status=400)

    total_questions = body.get("total_questions", DEFAULT_TOTAL_QUESTIONS)
    if not isinstance(total_questions, int) or total_questions < 1:
        return web.json_response({"error": "invalid_total_questions"}, status=400)

    answers = body.get("answers", {})
    if not isinstance(answers, dict):
        return web.json_response({"error": "invalid_answers"}, status=400)

    for q in range(1, total_questions + 1):
        key = str(q)
        if answers.get(key) not in options_for(q):
            return web.json_response(
                {"error": "incomplete_or_invalid", "question": q}, status=400
            )

    start_time = body.get("start_time")
    end_time = body.get("end_time")
    if not start_time or not end_time:
        return web.json_response({"error": "missing_time"}, status=400)
    if end_time <= start_time:
        return web.json_response({"error": "invalid_time_range"}, status=400)

    show_wrong_answers = bool(body.get("show_wrong_answers", True))

    await db.update_test(test_id, answers, start_time, end_time, name, total_questions, show_wrong_answers)

    saved = await db.get_test_by_id(test_id)
    if not saved or json.loads(saved["answers"]) != answers:
        log.error("Test yangilandi deb hisoblandi, lekin baza mos kelmadi! id=%s", test_id)
        return web.json_response({"error": "save_failed"}, status=500)

    # Qayta baholashda xato bo'lsa ham, testning o'zi saqlangan - admin xato ko'rmasin.
    try:
        regrade = await regrade_test(test_id)
    except Exception:
        log.exception("Qayta baholashda xato (test %s)", test_id)
        regrade = None
    return web.json_response({"code": test["code"], "regrade": regrade})


def _show_wrong_answers(test) -> bool:
    value = test["show_wrong_answers"]
    return True if value is None else bool(value)


async def test_status_handler(request: web.Request):
    code = request.match_info["code"]
    test = await db.get_test_by_code(code)
    if not test:
        return web.json_response({"exists": False})

    total_questions = test["total_questions"] or DEFAULT_TOTAL_QUESTIONS

    user = verify_init_data(request.query.get("init_data", ""))
    already_submitted = None
    if user:
        sub = await db.has_submitted_test(test["id"], user["id"])
        if sub:
            correct_answers = json.loads(test["answers"])
            user_answers = json.loads(sub["answers"])
            already_submitted = {
                "score": sub["score"],
                "total": total_questions,
                "details": _build_details(correct_answers, user_answers, total_questions)
                if _show_wrong_answers(test)
                else None,
            }

    now = _now_str()
    if now < test["start_time"]:
        window_status = "not_started"
    elif now > test["end_time"]:
        window_status = "ended"
    else:
        window_status = "active"

    response = {
        "exists": True,
        "name": test["name"] or "",
        "window_status": window_status,
        "start_time": test["start_time"],
        "end_time": test["end_time"],
        "already_submitted": already_submitted,
    }
    if window_status in ("active", "ended") and not already_submitted:
        response["questions"] = all_questions(total_questions)

    return web.json_response(response)


LATE_SUBMISSION_SCORE_RATIO = 0.75


def _test_raw_score(correct_answers: dict, user_answers: dict, total_questions: int) -> int:
    return sum(
        1
        for q in range(1, total_questions + 1)
        if user_answers.get(str(q)) == correct_answers.get(str(q))
    )


def _aplus_raw_score(correct_answers: dict, user_answers: dict, question_count: int) -> int:
    return sum(
        1
        for key in _aplus_field_keys(question_count)
        if answers_equivalent(correct_answers.get(key), user_answers.get(key))
    )


def _was_late(submitted_at, end_time) -> bool:
    """Topshirilgan vaqt (\"YYYY-MM-DD HH:MM:SS\") tugash vaqtidan (\"YYYY-MM-DDTHH:MM\") keyinmi."""
    if not submitted_at or not end_time:
        return False
    return str(submitted_at)[:16].replace(" ", "T") > end_time


async def regrade_test(test_id: int) -> dict:
    """Admin test javoblarini o'zgartirganda: shu testni ishlagan HAR BIR o'quvchining
    balini yangi javoblar kaliti bo'yicha qayta hisoblaydi. Kech topshirganlar uchun
    75% qoidasi saqlanadi. Tangalar va reyting ballardan hisoblangani uchun ular ham
    avtomatik yangilanadi; "qaysi misol to'g'ri/xato" esa doim joriy kalitdan chiqadi."""
    test = await db.get_test_by_id(test_id)
    if not test:
        return {"total": 0, "changed": 0}
    correct = json.loads(test["answers"])
    total_questions = test["total_questions"] or DEFAULT_TOTAL_QUESTIONS
    subs = await db.get_test_submissions_for_regrade(test_id)
    updates = []
    for sub in subs:
        raw = _test_raw_score(correct, json.loads(sub["answers"]), total_questions)
        new_score = round(raw * LATE_SUBMISSION_SCORE_RATIO) if _was_late(sub["submitted_at"], test["end_time"]) else raw
        if new_score != sub["score"]:
            updates.append((new_score, sub["id"]))
    await db.update_test_submission_scores(updates)
    log.info("Test %s qayta baholandi: %s ta natija, %s tasi o'zgardi", test_id, len(subs), len(updates))
    return {"total": len(subs), "changed": len(updates)}


async def regrade_aplus_test(test_id: int) -> dict:
    """A+ test uchun xuddi shunday qayta baholash."""
    test = await db.get_aplus_test_by_id(test_id)
    if not test:
        return {"total": 0, "changed": 0}
    correct = json.loads(test["answers"])
    question_count = test["question_count"]
    subs = await db.get_aplus_submissions_for_regrade(test_id)
    updates = []
    for sub in subs:
        raw = _aplus_raw_score(correct, json.loads(sub["answers"]), question_count)
        new_score = round(raw * LATE_SUBMISSION_SCORE_RATIO) if _was_late(sub["submitted_at"], test["end_time"]) else raw
        if new_score != sub["score"]:
            updates.append((new_score, sub["id"]))
    await db.update_aplus_submission_scores(updates)
    log.info("A+ test %s qayta baholandi: %s ta natija, %s tasi o'zgardi", test_id, len(subs), len(updates))
    return {"total": len(subs), "changed": len(updates)}


async def submit_test_handler(request: web.Request):
    code = request.match_info["code"]
    test = await db.get_test_by_code(code)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)

    total_questions = test["total_questions"] or DEFAULT_TOTAL_QUESTIONS
    correct_answers = json.loads(test["answers"])

    existing = await db.has_submitted_test(test["id"], user["id"])
    if existing:
        user_answers = json.loads(existing["answers"])
        return web.json_response(
            {
                "score": existing["score"],
                "total": total_questions,
                "details": _build_details(correct_answers, user_answers, total_questions)
                if _show_wrong_answers(test)
                else None,
                "already_submitted": True,
            }
        )

    now = _now_str()
    if now < test["start_time"]:
        return web.json_response({"error": "not_started"}, status=403)

    # Test vaqti tugagan bo'lsa ham topshirish MUMKIN - lekin kech
    # topshirgani uchun ball 75% ga qisqartiriladi (talab shunday).
    is_late = now > test["end_time"]

    submitted_answers = body.get("answers", {})
    if not isinstance(submitted_answers, dict):
        submitted_answers = {}

    raw_score = _test_raw_score(correct_answers, submitted_answers, total_questions)
    score = round(raw_score * LATE_SUBMISSION_SCORE_RATIO) if is_late else raw_score

    await db.save_test_submission(test["id"], user["id"], submitted_answers, score)

    return web.json_response(
        {
            "score": score,
            "total": total_questions,
            "details": _build_details(correct_answers, submitted_answers, total_questions)
            if _show_wrong_answers(test)
            else None,
            "already_submitted": False,
            "late": is_late,
        }
    )


async def rating_handler(request: web.Request):
    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)

    leaderboard = await db.get_leaderboard(limit=50)
    return web.json_response(
        {
            "leaderboard": [
                {
                    "rank": i + 1,
                    "telegram_id": row["telegram_id"],
                    "full_name": row["full_name"] or "Noma'lum",
                    "coins": row["coins"],
                }
                for i, row in enumerate(leaderboard)
            ]
        }
    )


async def my_results_handler(request: web.Request):
    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)

    rows = await db.get_user_test_results(user["id"])
    aplus_rows = await db.get_user_aplus_test_results(user["id"])
    coins = await db.get_user_coins(user["id"])
    return web.json_response(
        {
            "results": [
                {
                    "name": row["name"] or row["code"],
                    "code": row["code"],
                    "score": row["score"],
                    "total_questions": row["total_questions"] or DEFAULT_TOTAL_QUESTIONS,
                    "submitted_at": row["submitted_at"],
                }
                for row in rows
            ],
            "aplus_results": [
                {
                    "name": row["name"] or row["code"],
                    "code": row["code"],
                    "score": row["score"],
                    "total_questions": (row["question_count"] or 1) * 2,
                    "submitted_at": row["submitted_at"],
                }
                for row in aplus_rows
            ],
            "coins": {
                "attendance_count": coins["attendance_count"],
                "attendance_coins": coins["attendance_coins"],
                "test_coins": coins["test_coins"],
                "test_streak_coins": coins["test_streak_coins"],
                "aplus_coins": coins["aplus_coins"],
                "aplus_streak_coins": coins["aplus_streak_coins"],
                "total": coins["total"],
            },
        }
    )


async def get_broadcast_schedule_handler(request: web.Request):
    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    schedule = await db.get_broadcast_schedule()
    if not schedule:
        return web.json_response({"schedule": None})

    return web.json_response(
        {
            "schedule": {
                "message": schedule["message"],
                "day_of_week": schedule["day_of_week"],
                "time_of_day": schedule["time_of_day"],
                "enabled": bool(schedule["enabled"]),
                "file_name": schedule["file_name"],
            }
        }
    )


async def save_broadcast_schedule_handler(request: web.Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    message = (body.get("message") or "").strip()
    day_of_week = body.get("day_of_week")
    time_of_day = body.get("time_of_day") or ""
    enabled = bool(body.get("enabled", True))

    if not isinstance(day_of_week, int) or not (0 <= day_of_week <= 6):
        return web.json_response({"error": "invalid_day"}, status=400)
    if not re.fullmatch(r"[0-2]\d:[0-5]\d", time_of_day):
        return web.json_response({"error": "invalid_time"}, status=400)

    existing = await db.get_broadcast_schedule()
    has_file = bool(existing and existing["file_data"])
    if not message and not has_file:
        return web.json_response({"error": "missing_message"}, status=400)

    await db.save_broadcast_schedule(message, day_of_week, time_of_day, enabled, user["id"])

    return web.json_response({"ok": True})


async def get_report_schedule_handler(request: web.Request):
    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    schedules = await db.get_report_schedules()
    return web.json_response(
        {
            "schedules": [
                {
                    "id": s["id"],
                    "day_of_week": s["day_of_week"],
                    "time_of_day": s["time_of_day"],
                    "enabled": bool(s["enabled"]),
                }
                for s in schedules
            ]
        }
    )


def _validate_schedule_body(body):
    day_of_week = body.get("day_of_week")
    time_of_day = body.get("time_of_day") or ""
    if not isinstance(day_of_week, int) or not (0 <= day_of_week <= 6):
        return None, None, web.json_response({"error": "invalid_day"}, status=400)
    if not re.fullmatch(r"[0-2]\d:[0-5]\d", time_of_day):
        return None, None, web.json_response({"error": "invalid_time"}, status=400)
    return day_of_week, time_of_day, None


async def save_report_schedule_handler(request: web.Request):
    """Yangi hisobot vaqti QO'SHADI (mavjudlarga ustiga qo'shiladi, ularni
    almashtirmaydi - masalan bir nechta kun/vaqt bo'lishi mumkin)."""
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    day_of_week, time_of_day, error = _validate_schedule_body(body)
    if error:
        return error

    enabled = bool(body.get("enabled", True))
    schedule_id = await db.add_report_schedule(day_of_week, time_of_day, enabled, user["id"])

    return web.json_response({"ok": True, "id": schedule_id})


async def update_report_schedule_handler(request: web.Request):
    try:
        schedule_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "bad_request"}, status=400)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    day_of_week, time_of_day, error = _validate_schedule_body(body)
    if error:
        return error

    enabled = bool(body.get("enabled", True))
    await db.update_report_schedule(schedule_id, day_of_week, time_of_day, enabled)

    return web.json_response({"ok": True})


async def delete_report_schedule_handler(request: web.Request):
    try:
        schedule_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "bad_request"}, status=400)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        body = {}

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    await db.delete_report_schedule(schedule_id)

    return web.json_response({"ok": True})


MAX_BROADCAST_FILE_SIZE = 15 * 1024 * 1024  # 15 MB - Telegram bot API hujjat chegarasidan xavfsiz past


async def upload_broadcast_file_handler(request: web.Request):
    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    reader = await request.multipart()
    field = await reader.next()
    if field is None or field.name != "file":
        return web.json_response({"error": "missing_file"}, status=400)

    file_name = field.filename or "fayl.pdf"
    chunks = []
    total = 0
    while True:
        chunk = await field.read_chunk()
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_BROADCAST_FILE_SIZE:
            return web.json_response({"error": "file_too_large"}, status=400)
        chunks.append(chunk)

    file_bytes = b"".join(chunks)
    if not file_bytes:
        return web.json_response({"error": "empty_file"}, status=400)

    file_data_b64 = base64.b64encode(file_bytes).decode("ascii")
    await db.set_broadcast_schedule_file(file_data_b64, file_name, user["id"])

    return web.json_response({"ok": True, "file_name": file_name})


async def remove_broadcast_file_handler(request: web.Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    await db.set_broadcast_schedule_file(None, None, user["id"])
    return web.json_response({"ok": True})


# ---------- A+ testlar (yozma javobli) ----------

def _aplus_field_keys(question_count: int):
    keys = []
    for n in range(1, question_count + 1):
        keys.append(f"{n}a")
        keys.append(f"{n}b")
    return keys


def _aplus_build_details(correct_answers: dict, user_answers: dict, question_count: int):
    details = []
    for key in _aplus_field_keys(question_count):
        your = user_answers.get(key)
        correct = correct_answers.get(key)
        details.append(
            {
                "key": key,
                "your_answer": your,
                "correct_answer": correct,
                "is_correct": answers_equivalent(correct, your) if your is not None else False,
            }
        )
    return details


async def aplus_create_test_handler(request: web.Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    name = (body.get("name") or "").strip()
    if not name:
        return web.json_response({"error": "missing_name"}, status=400)

    question_count = body.get("question_count")
    if not isinstance(question_count, int) or question_count < 1:
        return web.json_response({"error": "invalid_question_count"}, status=400)

    answers = body.get("answers", {})
    if not isinstance(answers, dict):
        return web.json_response({"error": "invalid_answers"}, status=400)

    for key in _aplus_field_keys(question_count):
        if not isinstance(answers.get(key), str) or not answers.get(key, "").strip():
            return web.json_response({"error": "incomplete_answers", "field": key}, status=400)

    start_time = body.get("start_time")
    end_time = body.get("end_time")
    if not start_time or not end_time:
        return web.json_response({"error": "missing_time"}, status=400)
    if end_time <= start_time:
        return web.json_response({"error": "invalid_time_range"}, status=400)

    code = _generate_code()
    while await db.aplus_code_exists(code):
        code = _generate_code()

    show_wrong_answers = bool(body.get("show_wrong_answers", True))

    await db.create_aplus_test(
        code, user["id"], answers, start_time, end_time, name, question_count, show_wrong_answers
    )

    saved = await db.get_aplus_test_by_code(code)
    if not saved:
        log.error("A+ test yaratildi deb hisoblandi, lekin bazada topilmadi! code=%s", code)
        return web.json_response({"error": "save_failed"}, status=500)

    return web.json_response({"code": code})


async def aplus_get_edit_data_handler(request: web.Request):
    try:
        test_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "not_found"}, status=404)

    user = verify_init_data(request.query.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    test = await db.get_aplus_test_by_id(test_id)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)

    return web.json_response(
        {
            "code": test["code"],
            "name": test["name"] or "",
            "answers": json.loads(test["answers"]),
            "question_count": test["question_count"],
            "start_time": test["start_time"],
            "end_time": test["end_time"],
            "show_wrong_answers": _show_wrong_answers(test),
        }
    )


async def aplus_update_test_handler(request: web.Request):
    try:
        test_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "not_found"}, status=404)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)

    test = await db.get_aplus_test_by_id(test_id)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)

    name = (body.get("name") or "").strip()
    if not name:
        return web.json_response({"error": "missing_name"}, status=400)

    question_count = body.get("question_count")
    if not isinstance(question_count, int) or question_count < 1:
        return web.json_response({"error": "invalid_question_count"}, status=400)

    answers = body.get("answers", {})
    if not isinstance(answers, dict):
        return web.json_response({"error": "invalid_answers"}, status=400)

    for key in _aplus_field_keys(question_count):
        if not isinstance(answers.get(key), str) or not answers.get(key, "").strip():
            return web.json_response({"error": "incomplete_answers", "field": key}, status=400)

    start_time = body.get("start_time")
    end_time = body.get("end_time")
    if not start_time or not end_time:
        return web.json_response({"error": "missing_time"}, status=400)
    if end_time <= start_time:
        return web.json_response({"error": "invalid_time_range"}, status=400)

    await db.update_aplus_test(
        test_id, answers, start_time, end_time, name, question_count,
        bool(body.get("show_wrong_answers", True)),
    )

    # Qayta baholashda xato bo'lsa ham, testning o'zi saqlangan - admin xato ko'rmasin.
    try:
        regrade = await regrade_aplus_test(test_id)
    except Exception:
        log.exception("Qayta baholashda xato (test %s)", test_id)
        regrade = None
    return web.json_response({"code": test["code"], "regrade": regrade})


async def aplus_check_answer_handler(request: web.Request):
    """Klaviatura sinovi sahifasi uchun: ikkita javob (to'g'ri va o'quvchi) bir xil hisoblanadimi.
    Faqat adminlar (Telegram initData sarlavhada)."""
    user = verify_init_data(request.headers.get("X-Init-Data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)
    if not is_admin(user["id"]):
        return web.json_response({"error": "not_admin"}, status=403)
    try:
        body = await request.json()
        correct = str(body.get("correct", ""))[:200]
        submitted = str(body.get("submitted", ""))[:200]
    except (ValueError, json.JSONDecodeError):
        return web.json_response({"error": "bad_request"}, status=400)
    return web.json_response({"equivalent": answers_equivalent(correct, submitted)})


async def aplus_test_status_handler(request: web.Request):
    code = request.match_info["code"]
    test = await db.get_aplus_test_by_code(code)
    if not test:
        return web.json_response({"exists": False})

    question_count = test["question_count"]

    user = verify_init_data(request.query.get("init_data", ""))
    already_submitted = None
    if user:
        sub = await db.has_submitted_aplus_test(test["id"], user["id"])
        if sub:
            correct_answers = json.loads(test["answers"])
            user_answers = json.loads(sub["answers"])
            already_submitted = {
                "score": sub["score"],
                "total": question_count * 2,
                "details": _aplus_build_details(correct_answers, user_answers, question_count)
                if _show_wrong_answers(test)
                else None,
            }

    now = _now_str()
    if now < test["start_time"]:
        window_status = "not_started"
    elif now > test["end_time"]:
        window_status = "ended"
    else:
        window_status = "active"

    response = {
        "exists": True,
        "name": test["name"] or "",
        "window_status": window_status,
        "start_time": test["start_time"],
        "end_time": test["end_time"],
        "already_submitted": already_submitted,
    }
    if window_status in ("active", "ended") and not already_submitted:
        response["question_count"] = question_count
        response["fields"] = _aplus_field_keys(question_count)

    return web.json_response(response)


async def aplus_submit_handler(request: web.Request):
    code = request.match_info["code"]
    test = await db.get_aplus_test_by_code(code)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "bad_request"}, status=400)

    user = verify_init_data(body.get("init_data", ""))
    if not user:
        return web.json_response({"error": "invalid_init_data"}, status=401)

    question_count = test["question_count"]
    correct_answers = json.loads(test["answers"])

    existing = await db.has_submitted_aplus_test(test["id"], user["id"])
    if existing:
        user_answers = json.loads(existing["answers"])
        return web.json_response(
            {
                "score": existing["score"],
                "total": question_count * 2,
                "details": _aplus_build_details(correct_answers, user_answers, question_count)
                if _show_wrong_answers(test)
                else None,
                "already_submitted": True,
            }
        )

    now = _now_str()
    if now < test["start_time"]:
        return web.json_response({"error": "not_started"}, status=403)

    # Test vaqti tugagan bo'lsa ham topshirish MUMKIN - lekin kech
    # topshirgani uchun ball 75% ga qisqartiriladi.
    is_late = now > test["end_time"]

    submitted_answers = body.get("answers", {})
    if not isinstance(submitted_answers, dict):
        submitted_answers = {}

    raw_score = _aplus_raw_score(correct_answers, submitted_answers, question_count)
    score = round(raw_score * LATE_SUBMISSION_SCORE_RATIO) if is_late else raw_score

    await db.save_aplus_submission(test["id"], user["id"], submitted_answers, score)

    return web.json_response(
        {
            "score": score,
            "total": question_count * 2,
            "details": _aplus_build_details(correct_answers, submitted_answers, question_count)
            if _show_wrong_answers(test)
            else None,
            "already_submitted": False,
            "late": is_late,
        }
    )


async def debug_log_handler(request: web.Request):
    try:
        info = await request.json()
    except json.JSONDecodeError:
        info = {}
    log.warning("CLIENT DEBUG: %s", json.dumps(info, ensure_ascii=False))
    return web.json_response({"ok": True})


@web.middleware
async def no_cache_middleware(request: web.Request, handler):
    response = await handler(request)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response


@web.middleware
async def cors_middleware(request: web.Request, handler):
    """Netlify'da joylashgan test mini-app (boshqa origin) /api/* ga so'rov yubora olishi uchun."""
    origin = request.headers.get("Origin")

    if request.method == "OPTIONS":
        response = web.Response(status=204)
    else:
        response = await handler(request)

    if origin and origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Vary"] = "Origin"

    return response


async def _refresh_admin_ids_loop():
    """mathbot-1 (Mini App backend) va bot (worker) ALOHIDA jarayonlar bo'lgani
    uchun, Boss botda yangi admin qo'shsa/olib tashlasa, bu o'zgarish worker
    xotirasida darhol ko'rinadi-yu, lekin shu (web) jarayon buni umuman
    bilmaydi - natijada yangi admin Mini App funksiyalaridan (A+ yaratish,
    sozlamalar va h.k.) foydalana olmay qoladi. Shu funksiya har
    ADMIN_SYNC_INTERVAL_SECONDS'da adminlar ro'yxatini bazadan qayta o'qib,
    config.ADMIN_IDS'ni yangilab turadi."""
    while True:
        try:
            config.ADMIN_IDS[:] = await db.get_admin_ids()
        except Exception:
            log.exception("Adminlar ro'yxatini yangilashda xatolik")
        await asyncio.sleep(ADMIN_SYNC_INTERVAL_SECONDS)


async def _on_startup(app: web.Application):
    try:
        config.ADMIN_IDS[:] = await db.get_admin_ids()
    except Exception:
        log.exception("Adminlar ro'yxatini boshlang'ich yuklashda xatolik")
    app["admin_sync_task"] = asyncio.create_task(_refresh_admin_ids_loop())


async def _on_cleanup(app: web.Application):
    task = app.get("admin_sync_task")
    if task:
        task.cancel()


# ---------- Admin panel (Mini App) ----------

def _panel_user(request: web.Request):
    """Panel API'lariga faqat ruxsati borlar kira oladi (hozircha faqat Boss;
    adminlarga ochish: PANEL_FOR_ADMINS=1). initData sarlavhada keladi.
    (user, None) yoki (None, xato javobi) qaytaradi."""
    user = verify_init_data(request.headers.get("X-Init-Data", ""))
    if not user:
        return None, web.json_response({"error": "invalid_init_data"}, status=401)
    if not can_use_panel(user["id"]):
        return None, web.json_response({"error": "not_admin"}, status=403)
    return user, None


def _course_label(item: dict) -> dict:
    course = item.get("course")
    if course in config.COURSES:
        item["course"] = config.COURSES[course]["name"]
    return item


def _int_param(request: web.Request, name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(request.query.get(name, default))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


async def panel_summary_handler(request: web.Request):
    _, err = _panel_user(request)
    if err:
        return err
    last_session_id = await db.get_last_attendance_session_id()
    return web.json_response(await db.get_panel_summary(last_session_id))


async def panel_reports_handler(request: web.Request):
    """Hisobotlar: testlar / A+ / davomatlar bo'yicha umumiy sonlar (kim ishlagani ko'rsatilmaydi)."""
    _, err = _panel_user(request)
    if err:
        return err
    kind = request.query.get("kind", "tests")
    if kind not in ("tests", "aplus", "attendance"):
        return web.json_response({"error": "bad_request"}, status=400)
    items, total = await db.get_panel_reports(
        kind,
        limit=_int_param(request, "limit", 30, 1, 100),
        offset=_int_param(request, "offset", 0, 0, 1_000_000),
    )
    return web.json_response({"items": items, "total": total})


async def panel_aplus_answers_handler(request: web.Request):
    """Bitta o'quvchining A+ testdagi savol-savol natijasi (📊 Hisobotlar ichida, "Javoblarni
    ko'rish" kengaytirilganda so'raladi - hammasi oldindan yuklanmaydi)."""
    _, err = _panel_user(request)
    if err:
        return err
    try:
        test_id = int(request.match_info["id"])
        telegram_id = int(request.match_info["uid"])
    except ValueError:
        return web.json_response({"error": "bad_request"}, status=400)
    test = await db.get_aplus_test_by_id(test_id)
    if not test:
        return web.json_response({"error": "not_found"}, status=404)
    sub = await db.has_submitted_aplus_test(test_id, telegram_id)
    if not sub:
        return web.json_response({"error": "not_found"}, status=404)
    correct = json.loads(test["answers"])
    user_answers = json.loads(sub["answers"])
    details = _aplus_build_details(correct, user_answers, test["question_count"])
    return web.json_response({"details": details})


async def panel_report_participants_handler(request: web.Request):
    """Hisobotlar ichida: shu test/A+/davomatni ishlagan o'quvchilar ro'yxati."""
    user, err = _panel_user(request)
    if err:
        return err
    kind = request.match_info["kind"]
    if kind not in ("tests", "aplus", "attendance"):
        return web.json_response({"error": "bad_request"}, status=400)
    try:
        test_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "bad_request"}, status=400)
    info, people = await db.get_panel_report_participants(kind, test_id)
    if info is None:
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response({
        "item": info, "participants": people,
        "can_reset": kind in ("tests", "aplus") and can_reset_submission(user["id"]),
    })


async def panel_report_reset_handler(request: web.Request):
    """O'quvchining test/A+ natijasini o'chiradi: u testni qayta ishlay oladi (adashib boshqa
    topshiriq o'rniga yuborganlarni tuzatish uchun). Faqat Boss (PANEL_RESET_FOR_ADMINS=1 bilan adminlar ham)."""
    user, err = _panel_user(request)
    if err:
        return err
    if not can_reset_submission(user["id"]):
        return web.json_response({"error": "not_allowed"}, status=403)
    kind = request.match_info["kind"]
    if kind not in ("tests", "aplus"):
        return web.json_response({"error": "bad_request"}, status=400)
    try:
        test_id = int(request.match_info["id"])
        telegram_id = int(request.match_info["uid"])
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if body.get("confirm") is not True:
        return web.json_response({"error": "confirm_required"}, status=400)

    info, _people = await db.get_panel_report_participants(kind, test_id)
    if info is None:
        return web.json_response({"error": "not_found"}, status=404)
    student = await db.get_panel_student(telegram_id)
    old_score = await db.delete_report_submission(kind, test_id, telegram_id)
    if old_score is None:
        return web.json_response({"error": "not_found"}, status=404)

    actor = _actor_name(user)
    label = ("A+ " if kind == "aplus" else "") + str(info.get("name") or info.get("code"))
    await db.add_panel_note(
        telegram_id, actor,
        f"♻️ «{label}» natijasi o'chirildi ({old_score} ball) - testni qayta ishlashi mumkin",
    )
    log.warning("Test natijasi o'chirildi: %s | o'quvchi %s | kim: %s (%s) | ball: %s",
                label, telegram_id, actor, user["id"], old_score)
    text = (f"♻️ Test natijasi o'chirildi: {label}\nO'quvchi: {(student or {}).get('full_name') or telegram_id} "
            f"(ID {telegram_id}), ball: {old_score}\nKim tomonidan: {actor}")
    for boss_id in config.BOSS_IDS:
        if boss_id == user["id"]:
            continue
        try:
            await _telegram_api("sendMessage", {"chat_id": boss_id, "text": text})
        except (aiohttp.ClientError, asyncio.TimeoutError):
            pass
    return web.json_response({"deleted": True, "old_score": old_score})


async def panel_ranking_handler(request: web.Request):
    """Reyting: o'quvchilar ball bo'yicha kamayish tartibida, ballar tarkibi (A+, oddiy test, davomat, streak) bilan."""
    _, err = _panel_user(request)
    if err:
        return err
    items, total = await db.get_panel_ranking(
        search=(request.query.get("search") or "").strip() or None,
        limit=_int_param(request, "limit", 50, 1, 100),
        offset=_int_param(request, "offset", 0, 0, 1_000_000),
    )
    return web.json_response({"items": items, "total": total})


async def panel_students_handler(request: web.Request):
    _, err = _panel_user(request)
    if err:
        return err

    absent_session_id = None
    if request.query.get("absent_last") == "1":
        absent_session_id = await db.get_last_attendance_session_id()
        if absent_session_id is None:
            # Hali birorta ham davomat sessiyasi bo'lmagan
            return web.json_response({"items": [], "total": 0, "no_session": True})

    items, total = await db.get_panel_students(
        search=(request.query.get("search") or "").strip() or None,
        absent_session_id=absent_session_id,
        worst_first=request.query.get("sort", "worst") != "newest",
        limit=_int_param(request, "limit", 20, 1, 50),
        offset=_int_param(request, "offset", 0, 0, 1_000_000),
        uncalled=request.query.get("uncalled") == "1",
    )
    return web.json_response({"items": [_course_label(i) for i in items], "total": total})


async def panel_student_handler(request: web.Request):
    user, err = _panel_user(request)
    if err:
        return err
    try:
        telegram_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "bad_request"}, status=400)

    student = await db.get_panel_student(telegram_id)
    if not student:
        return web.json_response({"error": "not_found"}, status=404)

    result = {
        "student": _course_label(student),
        "notes": await db.get_panel_notes(telegram_id),
        # O'quvchiga botdan xabar yuborish faqat Boss'ga ruxsat (adminlar ko'radi va izoh yozadi xolos)
        "can_message": can_message_student(user["id"]),
        "can_remove": can_remove_student(user["id"]),
    }
    for section in ("tests", "aplus", "attendance"):
        items, total = await db.get_panel_student_section(telegram_id, section, 6, 0)
        result[section] = {"items": items, "total": total}
    return web.json_response(result)


async def panel_student_section_handler(request: web.Request):
    _, err = _panel_user(request)
    if err:
        return err
    section = request.match_info["section"]
    if section not in ("tests", "aplus", "attendance"):
        return web.json_response({"error": "not_found"}, status=404)
    try:
        telegram_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "bad_request"}, status=400)

    items, total = await db.get_panel_student_section(
        telegram_id,
        section,
        _int_param(request, "limit", 10, 1, 50),
        _int_param(request, "offset", 0, 0, 1_000_000),
    )
    return web.json_response({"items": items, "total": total})


async def panel_add_note_handler(request: web.Request):
    user, err = _panel_user(request)
    if err:
        return err
    try:
        telegram_id = int(request.match_info["id"])
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return web.json_response({"error": "bad_request"}, status=400)

    note = str(body.get("note", "")).strip()
    if not note:
        return web.json_response({"error": "empty_note"}, status=400)
    if len(note) > 1000:
        return web.json_response({"error": "note_too_long"}, status=400)
    if not await db.get_panel_student(telegram_id):
        return web.json_response({"error": "not_found"}, status=404)

    author = " ".join(
        p for p in (user.get("first_name"), user.get("last_name")) if p
    ) or user.get("username") or f"ID {user['id']}"
    await db.add_panel_note(telegram_id, author, note)
    return web.json_response({"notes": await db.get_panel_notes(telegram_id)})


def _actor_name(user: dict) -> str:
    return " ".join(
        p for p in (user.get("first_name"), user.get("last_name")) if p
    ) or user.get("username") or f"ID {user['id']}"


async def _telegram_api(method: str, payload: dict) -> dict:
    """Telegram Bot API'ga to'g'ridan-to'g'ri so'rov (veb-servisda bot obyekti yo'q)."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        async with session.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=payload
        ) as resp:
            return await resp.json(content_type=None)


async def panel_call_mark_handler(request: web.Request):
    """"Qo'ng'iroq qilingan" belgisini qo'yadi / yana bir marta yozadi (called=true) yoki
    olib tashlaydi (called=false). Boss ham, admin ham qo'ya oladi."""
    user, err = _panel_user(request)
    if err:
        return err
    try:
        telegram_id = int(request.match_info["id"])
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not await db.get_panel_student(telegram_id):
        return web.json_response({"error": "not_found"}, status=404)

    if body.get("called") is False:
        await db.clear_student_call_mark(telegram_id)
    else:
        await db.mark_student_called(telegram_id, user["id"], _actor_name(user))

    s = await db.get_panel_student(telegram_id)
    mark = None
    if s and s.get("called_at"):
        mark = {"by": s["called_by"], "at": s["called_at"], "count": s["call_count"]}
    return web.json_response({"call_mark": mark})


_GROUP_ERRORS = (
    ("not enough rights", "no_rights"),
    ("chat_admin_required", "no_rights"),
    ("need to be an administrator", "no_rights"),
    ("administrator of the chat", "target_admin"),
    ("can't remove chat owner", "target_admin"),
    ("chat not found", "chat_not_found"),
)


_IN_GROUP_STATUSES = ("creator", "administrator", "member", "restricted")


async def _is_in_group(chat_id, telegram_id) -> bool | None:
    """Guruhda bormi: True/False; Telegram javob bermasa None. 'restricted' faqat is_member bo'lsa."""
    try:
        res = await _telegram_api("getChatMember", {"chat_id": chat_id, "user_id": telegram_id})
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None
    if not res.get("ok"):
        desc = str(res.get("description", "")).lower()
        if "user not found" in desc or "participant_id_invalid" in desc:
            return False
        return None
    m = res.get("result", {})
    status = m.get("status")
    if status == "restricted":
        return bool(m.get("is_member", True))
    return status in _IN_GROUP_STATUSES


async def group_status_handler(request: web.Request):
    """O'quvchilar guruhda bormi-yo'qmi (faqat shu; telefon va boshqa ma'lumot yo'q).
    `Authorization: Bearer <USERS_API_KEY>` kerak; USERS_API_KEY env o'rnatilmasa endpoint o'chiq.
    ?telegram_id=123 - bitta odam; usiz - ro'yxatdan o'tgan hamma o'quvchi.
    ?course=turbo - kursga filtr (guruh ham shu kursniki olinadi)."""
    key = os.getenv("USERS_API_KEY", "").strip()
    if not key:
        return web.json_response({"error": "disabled"}, status=404)
    auth = request.headers.get("Authorization", "")
    given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(given.encode(), key.encode()):
        return web.json_response({"error": "unauthorized"}, status=401)

    users = await db.get_all_users()
    one = request.query.get("telegram_id")
    if one:
        try:
            one = int(one)
        except ValueError:
            return web.json_response({"error": "bad_request"}, status=400)
        users = [u for u in users if u["telegram_id"] == one]
    course = request.query.get("course")
    if course:
        users = [u for u in users if u["course"] == course]

    sem = asyncio.Semaphore(10)
    chats: dict = {}

    async def chat_of(course_key):
        if course_key not in chats:
            chats[course_key] = await db.get_setting(f"subscription_channel_{course_key}") or \
                config.COURSES.get(course_key, {}).get("channel")
        return chats[course_key]

    async def check(u):
        chat = await chat_of(u["course"])
        if not chat:
            return {"telegram_id": u["telegram_id"], "full_name": u["full_name"], "in_group": None}
        async with sem:
            ok = await _is_in_group(chat, u["telegram_id"])
        return {"telegram_id": u["telegram_id"], "full_name": u["full_name"], "in_group": ok}

    result = await asyncio.gather(*[check(u) for u in users])
    return web.json_response({
        "count": len(result),
        "in_group": sum(1 for r in result if r["in_group"] is True),
        "not_in_group": sum(1 for r in result if r["in_group"] is False),
        "unknown": sum(1 for r in result if r["in_group"] is None),
        "users": result,
    })


async def _kick_from_chat(chat_id, telegram_id) -> str | None:
    """Chatdan chiqaradi (ban + darrov unban: abadiy bloklanmaydi). Xato kodini yoki None qaytaradi."""
    try:
        ban = await _telegram_api("banChatMember", {
            "chat_id": chat_id, "user_id": telegram_id, "revoke_messages": False,
        })
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return "telegram_unreachable"
    if not ban.get("ok"):
        desc = str(ban.get("description", "")).lower()
        log.warning("Chatdan chiqarilmadi (%s -> %s): %s", telegram_id, chat_id, ban)
        return next((c for k, c in _GROUP_ERRORS if k in desc), "group_failed")
    try:
        await _telegram_api("unbanChatMember", {
            "chat_id": chat_id, "user_id": telegram_id, "only_if_banned": True,
        })
    except (aiohttp.ClientError, asyncio.TimeoutError):
        log.warning("unbanChatMember xato (%s -> %s) - bloklangan holda qoldi", telegram_id, chat_id)
    return None


async def panel_remove_student_handler(request: web.Request):
    """O'quvchini guruhdan (kursning obuna tekshiriladigan chatidan) va botdan o'chiradi.
    Qaytarib bo'lmaydi. Hozircha faqat Boss (PANEL_REMOVE_FOR_ADMINS=1 bilan adminlarga ham).
    Tartib: avval guruhdan chiqariladi; u muvaffaqiyatsiz bo'lsa HECH NARSA o'chmaydi
    (skip_group=true bilan faqat botdan o'chirish mumkin)."""
    user, err = _panel_user(request)
    if err:
        return err
    if not can_remove_student(user["id"]):
        return web.json_response({"error": "not_allowed"}, status=403)
    try:
        telegram_id = int(request.match_info["id"])
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if body.get("confirm") is not True:
        return web.json_response({"error": "confirm_required"}, status=400)

    student = await db.get_panel_student(telegram_id)
    if not student:
        return web.json_response({"error": "not_found"}, status=404)
    if is_admin(telegram_id) or is_boss(telegram_id):
        return web.json_response({"error": "protected"}, status=403)

    reason = str(body.get("reason", "")).strip()[:200]
    actor = _actor_name(user)
    course_key = student.get("course")
    channel = await db.get_setting(f"subscription_channel_{course_key}") or \
        config.COURSES.get(course_key, {}).get("channel")

    removal_channel = await db.get_setting("removal_channel_id") or config.REMOVAL_CHANNEL_ID or None
    if removal_channel and str(removal_channel) == str(channel):
        removal_channel = None

    skip = body.get("skip_group") is True
    group = "skipped" if skip else "no_channel"
    extra = "skipped" if skip else "no_channel"
    if not skip:
        if channel:
            code = await _kick_from_chat(channel, telegram_id)
            if code:
                return web.json_response({"error": code}, status=502 if code == "telegram_unreachable" else 409)
            group = "removed"
        if removal_channel:
            code = await _kick_from_chat(removal_channel, telegram_id)
            if code:
                # Bu qo'shimcha/ixtiyoriy kanal - noto'g'ri sozlangan bo'lsa ham asosiy
                # guruhdan o'chirishni (va botdan o'chirishni) to'xtatib qo'ymaymiz.
                log.warning("Yopiq kanaldan chiqarilmadi (%s -> %s): %s - asosiy o'chirish davom etadi",
                            telegram_id, removal_channel, code)
                extra = "failed:" + code
            else:
                extra = "removed"

    await db.add_panel_note(
        telegram_id, actor,
        f"🗑 Botdan{' va guruhdan' if group == 'removed' else ''}{' va yopiq kanaldan' if extra == 'removed' else ''} o'chirildi"
        + (f". Sabab: {reason}" if reason else ""),
    )
    await db.delete_user(telegram_id)
    await db.clear_student_call_mark(telegram_id)
    log.warning("O'quvchi o'chirildi: %s (%s) | kim: %s (%s) | guruh: %s | kanal: %s | sabab: %s",
                student.get("full_name"), telegram_id, actor, user["id"], group, extra, reason)

    # Boshqa Boss'larga xabar (kim, kimni, nega) - javobgarlik uchun
    text = (f"🗑 O'quvchi o'chirildi: {student.get('full_name') or 'Ismsiz'} (ID {telegram_id})\n"
            f"Kim tomonidan: {actor}\nGuruh: {'chiqarildi' if group == 'removed' else group}"
            f"\nYopiq kanal: {'chiqarildi' if extra == 'removed' else extra}"
            + (f"\nSabab: {reason}" if reason else ""))
    for boss_id in config.BOSS_IDS:
        if boss_id == user["id"]:
            continue
        try:
            await _telegram_api("sendMessage", {"chat_id": boss_id, "text": text})
        except (aiohttp.ClientError, asyncio.TimeoutError):
            pass

    return web.json_response({"removed_from_bot": True, "group": group, "channel": extra})


PANEL_MESSAGE_MAX = 3500
_panel_message_log: dict[int, list[float]] = {}


def _panel_message_rate_ok(admin_id: int, limit: int = 30, window: float = 60.0) -> bool:
    """Bitta adminga daqiqasiga 30 tagacha xabar (tasodifan ko'p bosib yuborishdan himoya)."""
    now = time.monotonic()
    recent = [t for t in _panel_message_log.get(admin_id, []) if now - t < window]
    if len(recent) >= limit:
        _panel_message_log[admin_id] = recent
        return False
    recent.append(now)
    _panel_message_log[admin_id] = recent
    return True


async def panel_send_message_handler(request: web.Request):
    """Bitta o'quvchiga bot nomidan xabar yuboradi (faqat ID bo'yicha - hammaga emas)."""
    user, err = _panel_user(request)
    if err:
        return err
    if not can_message_student(user["id"]):
        return web.json_response({"error": "boss_only"}, status=403)
    try:
        telegram_id = int(request.match_info["id"])
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return web.json_response({"error": "bad_request"}, status=400)

    text = str(body.get("text", "")).strip()
    if not text:
        return web.json_response({"error": "empty_message"}, status=400)
    if len(text) > PANEL_MESSAGE_MAX:
        return web.json_response({"error": "message_too_long"}, status=400)
    if not await db.get_panel_student(telegram_id):
        return web.json_response({"error": "not_found"}, status=404)
    if not _panel_message_rate_ok(user["id"]):
        return web.json_response({"error": "too_many"}, status=429)

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                json={"chat_id": telegram_id, "text": f"📩 Admindan xabar:\n\n{text}"},
            ) as resp:
                result = await resp.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return web.json_response({"error": "telegram_unreachable"}, status=502)

    if not result.get("ok"):
        description = str(result.get("description", "")).lower()
        if "blocked" in description or "deactivated" in description:
            return web.json_response({"error": "blocked"}, status=409)
        if "chat not found" in description:
            return web.json_response({"error": "chat_not_found"}, status=409)
        log.warning("Panel xabari yuborilmadi (%s): %s", telegram_id, result)
        return web.json_response({"error": "send_failed"}, status=502)

    author = " ".join(
        p for p in (user.get("first_name"), user.get("last_name")) if p
    ) or user.get("username") or f"ID {user['id']}"
    await db.add_panel_note(telegram_id, author, f"💬 Botdan xabar yuborildi:\n{text}")
    return web.json_response({"notes": await db.get_panel_notes(telegram_id)})


def create_app() -> web.Application:
    app = web.Application(middlewares=[cors_middleware, no_cache_middleware])
    app.on_startup.append(_on_startup)
    app.on_cleanup.append(_on_cleanup)
    app.router.add_post("/api/debug_log", debug_log_handler)
    app.router.add_post("/api/create_test", create_test_handler)
    app.router.add_get("/api/test_by_id/{id}", get_test_edit_data_handler)
    app.router.add_post("/api/test_by_id/{id}/update", update_test_handler)
    app.router.add_get("/api/test/{code}/status", test_status_handler)
    app.router.add_post("/api/test/{code}/submit", submit_test_handler)
    app.router.add_get("/api/rating", rating_handler)
    app.router.add_get("/api/my_results", my_results_handler)
    app.router.add_get("/api/broadcast_schedule", get_broadcast_schedule_handler)
    app.router.add_post("/api/broadcast_schedule", save_broadcast_schedule_handler)
    app.router.add_post("/api/broadcast_schedule/file", upload_broadcast_file_handler)
    app.router.add_post("/api/broadcast_schedule/file/remove", remove_broadcast_file_handler)
    app.router.add_get("/api/report_schedule", get_report_schedule_handler)
    app.router.add_post("/api/report_schedule", save_report_schedule_handler)
    app.router.add_post("/api/report_schedule/{id}/update", update_report_schedule_handler)
    app.router.add_post("/api/report_schedule/{id}/delete", delete_report_schedule_handler)
    app.router.add_post("/api/aplus/create_test", aplus_create_test_handler)
    app.router.add_get("/api/aplus/test_by_id/{id}", aplus_get_edit_data_handler)
    app.router.add_post("/api/aplus/test_by_id/{id}/update", aplus_update_test_handler)
    app.router.add_post("/api/aplus/check_answer", aplus_check_answer_handler)
    app.router.add_get("/api/aplus/test/{code}/status", aplus_test_status_handler)
    app.router.add_post("/api/aplus/test/{code}/submit", aplus_submit_handler)
    app.router.add_get("/api/group_status", group_status_handler)
    app.router.add_get("/api/panel/summary", panel_summary_handler)
    app.router.add_get("/api/panel/ranking", panel_ranking_handler)
    app.router.add_get("/api/panel/reports", panel_reports_handler)
    app.router.add_get("/api/panel/report/{kind}/{id}", panel_report_participants_handler)
    app.router.add_post("/api/panel/report/{kind}/{id}/reset/{uid}", panel_report_reset_handler)
    app.router.add_get("/api/panel/report/aplus/{id}/answers/{uid}", panel_aplus_answers_handler)
    app.router.add_get("/api/panel/students", panel_students_handler)
    app.router.add_get("/api/panel/student/{id}", panel_student_handler)
    app.router.add_get("/api/panel/student/{id}/{section}", panel_student_section_handler)
    app.router.add_post("/api/panel/student/{id}/notes", panel_add_note_handler)
    app.router.add_post("/api/panel/student/{id}/message", panel_send_message_handler)
    app.router.add_post("/api/panel/student/{id}/call-mark", panel_call_mark_handler)
    app.router.add_post("/api/panel/student/{id}/remove", panel_remove_student_handler)
    app.router.add_static("/", STATIC_DIR, show_index=False)
    return app
