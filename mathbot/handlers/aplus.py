import time

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
)

import database as db
from timezone_utils import now_tashkent_str
from config import WEBAPP_URL, TEST_WEBAPP_URL, is_admin, is_boss
from states import APlusCode
from keyboards import NAV_BUTTON_TEXTS

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

WEBAPP_BASE = WEBAPP_URL.rstrip("/")
TEST_WEBAPP_BASE = TEST_WEBAPP_URL.rstrip("/")


def _role_param(user_id: int) -> str:
    """Admin Mini App'ining dizayni Boss va oddiy admin uchun har xil bo'lishi
    uchun - Boss doimiy (qorong'i) dizaynni ko'radi, oddiy admin esa doim
    OCH (yorug') fonda ko'radi, Telegram'ning o'z mavzusidan qat'iy nazar."""
    return "boss" if is_boss(user_id) else "admin"


def _aplus_status_label(test) -> str:
    if not test["is_active"]:
        return "🗑 Bekor qilingan"
    now = now_tashkent_str()
    if now < test["start_time"]:
        return "⏳ Kutilmoqda"
    if now > test["end_time"]:
        return "🔒 Tugagan"
    return "🟢 Faol"


async def _build_aplus_list(user_id: int):
    tests = await db.get_all_aplus_tests(limit=15)
    if not tests:
        return "Hozircha birorta A+ test yaratilmagan.", None

    role = _role_param(user_id)
    lines = ["🗂 <b>A+ testlar ro'yxati</b> (oxirgi 15 tasi):"]
    kb_rows = []
    for t in tests:
        title = t["name"] or "(nomsiz)"
        lines.append(
            f"\n📌 <b>{title}</b>\n"
            f"🔑 <code>{t['code']}</code> — {_aplus_status_label(t)}\n"
            f"   {t['start_time']} → {t['end_time']}"
        )
        kb_rows.append(
            [
                InlineKeyboardButton(
                    text=f"✏️ {t['code']}",
                    web_app=WebAppInfo(
                        url=f"{WEBAPP_BASE}/aplus_admin.html?edit={t['id']}&role={role}&t={int(time.time())}"
                    ),
                ),
                InlineKeyboardButton(
                    text="🗑 Bekor qilish",
                    callback_data=f"aplus_delete_ask:{t['id']}",
                ),
            ]
        )
    kb_rows.append(
        [InlineKeyboardButton(text="🗑🗑 Barcha A+ testni o'chirish", callback_data="aplus_delete_all_ask")]
    )
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb_rows)


@router.message(F.text == "🗂 Mening A+ testlarim")
async def list_aplus_tests(message: Message):
    if not is_admin(message.from_user.id):
        return

    text, kb = await _build_aplus_list(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("aplus_delete_ask:"))
async def ask_delete_aplus(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Sizda ruxsat yo'q.", show_alert=True)
        return

    test_id = int(callback.data.split(":", 1)[1])
    test = await db.get_aplus_test_by_id(test_id)
    if not test:
        await callback.answer("Test topilmadi.", show_alert=True)
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Ha, o'chirish", callback_data=f"aplus_delete:{test_id}"),
                InlineKeyboardButton(text="❌ Yo'q", callback_data="aplus_delete_no"),
            ]
        ]
    )
    name = test["name"] or test["code"]
    await callback.message.edit_text(
        f"⚠️ <b>{name}</b> (<code>{test['code']}</code>) A+ testini butunlay o'chirmoqchimisiz?\n"
        "Bu amalni orqaga qaytarib bo'lmaydi — o'quvchilarning shu testdagi natijalari ham o'chib ketadi.",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("aplus_delete:"))
async def delete_aplus_confirmed(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Sizda ruxsat yo'q.", show_alert=True)
        return

    test_id = int(callback.data.split(":", 1)[1])
    await db.delete_aplus_test(test_id)
    await callback.answer("🗑 Test o'chirildi.")

    text, kb = await _build_aplus_list(callback.from_user.id)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "aplus_delete_no")
async def delete_aplus_cancelled(callback: CallbackQuery):
    await callback.answer("Bekor qilindi.")

    text, kb = await _build_aplus_list(callback.from_user.id)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "aplus_delete_all_ask")
async def ask_delete_all_aplus(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Sizda ruxsat yo'q.", show_alert=True)
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Ha, BARCHASINI o'chirish", callback_data="aplus_delete_all_confirm"),
                InlineKeyboardButton(text="❌ Yo'q", callback_data="aplus_delete_all_no"),
            ]
        ]
    )
    await callback.message.edit_text(
        "⚠️ <b>DIQQAT!</b> Barcha A+ testlarni va ularning barcha natijalarini "
        "butunlay o'chirmoqchimisiz?\nBu amalni orqaga qaytarib bo'lmaydi.",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data == "aplus_delete_all_confirm")
async def delete_all_aplus_confirmed(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Sizda ruxsat yo'q.", show_alert=True)
        return

    count = await db.delete_all_aplus_tests()
    await callback.answer(f"🗑 {count} ta A+ test o'chirildi.", show_alert=True)

    text, kb = await _build_aplus_list(callback.from_user.id)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "aplus_delete_all_no")
async def delete_all_aplus_cancelled(callback: CallbackQuery):
    await callback.answer("Bekor qilindi.")

    text, kb = await _build_aplus_list(callback.from_user.id)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


# ---------- O'quvchi: mavzular ro'yxatidan tanlab, Mini App'ni ochish ----------
# Bu endi handlers/assignments.py dagi "📤 Vazifani yuborish" (start_assignment_flow /
# pick_combined_callback) orqali ishlaydi - oddiy va A+ testlar BITTA ro'yxatda.
