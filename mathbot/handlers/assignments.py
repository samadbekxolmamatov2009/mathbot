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
from config import WEBAPP_URL, TEST_WEBAPP_URL, is_admin, is_boss

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

WEBAPP_BASE = WEBAPP_URL.rstrip("/")
TEST_WEBAPP_BASE = TEST_WEBAPP_URL.rstrip("/")


def _role_param(user_id: int) -> str:
    return "boss" if is_boss(user_id) else "admin"


# ---------- Admin: "Oddiy test" va "A+ test" yaratishni bitta tugmaga birlashtirish ----------
# Avval ikkita alohida tugma ("📝 Test yaratish" va "➕ A+ yaratish") bor edi -
# endi bitta "📥 Vazifa joylash" tugmasi bosilganda qaysi turdagi vazifa
# ekanligi so'raladi, keyin mos Mini App ochiladi.

@router.message(F.text.in_({"📥 Vazifa joylash", "📝 Test yaratish", "📝 Javoblarni yozish", "➕ A+ yaratish"}))
async def open_post_assignment_menu(message: Message):
    if not is_admin(message.from_user.id):
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📝 Oddiy test", callback_data="post_task:oddiy"),
                InlineKeyboardButton(text="➕ A+ test", callback_data="post_task:aplus"),
            ]
        ]
    )
    await message.answer("Qanday vazifa joylaysiz?", reply_markup=kb)


@router.callback_query(F.data == "post_task:oddiy")
async def post_task_oddiy(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📝 Javoblarni belgilash",
                    web_app=WebAppInfo(
                        url=f"{WEBAPP_BASE}/admin.html?role={_role_param(callback.from_user.id)}&t={int(time.time())}"
                    ),
                )
            ]
        ]
    )
    await callback.message.answer(
        "Quyidagi tugma orqali 30 ta savolning to'g'ri javoblarini belgilang.\n"
        "Tasdiqlagach, sizga test kodi beriladi.",
        reply_markup=kb,
    )


@router.callback_query(F.data == "post_task:aplus")
async def post_task_aplus(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ A+ savollarini kiritish",
                    web_app=WebAppInfo(
                        url=f"{WEBAPP_BASE}/aplus_admin.html?role={_role_param(callback.from_user.id)}&t={int(time.time())}"
                    ),
                )
            ]
        ]
    )
    await callback.message.answer(
        "Quyidagi tugma orqali A+ (yozma javobli) savollarning to'g'ri javoblarini kiriting.\n"
        "Tasdiqlagach, sizga test kodi beriladi.",
        reply_markup=kb,
    )


# ---------- O'quvchi: "Test yuborish" va "A+ ishlash"ni bitta tugmaga birlashtirish ----------
# Oddiy va A+ faol testlar BITTA ro'yxatda ko'rsatiladi (turi belgisi bilan),
# o'quvchi qaysi birini ishlashni shu yerdan tanlaydi.

@router.message(F.text.in_({"📤 Vazifani yuborish", "📝 Test yuborish", "➕ A+ ishlash"}))
async def start_assignment_flow(message: Message, state: FSMContext):
    user = await db.get_user(message.from_user.id)
    if not user or not user["is_registered"]:
        await message.answer("Iltimos, avval /start orqali ro'yxatdan o'ting.")
        return

    oddiy_tests = await db.get_active_tests_for_students(message.from_user.id)
    aplus_tests = await db.get_active_aplus_tests_for_students(message.from_user.id)
    if not oddiy_tests and not aplus_tests:
        await message.answer("Hozircha faol vazifa yo'q (yoki hammasini allaqachon topshirgansiz).")
        return

    rows = [
        [InlineKeyboardButton(text=t["name"] or t["code"], callback_data=f"pick_combined:oddiy:{t['code']}")]
        for t in oddiy_tests
    ] + [
        [InlineKeyboardButton(text=t["name"] or t["code"], callback_data=f"pick_combined:aplus:{t['code']}")]
        for t in aplus_tests
    ]
    await message.answer("📤 Vazifa uchun mavzuni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("pick_combined:"))
async def pick_combined_callback(callback: CallbackQuery, state: FSMContext):
    _, kind, code = callback.data.split(":", 2)

    if kind == "oddiy":
        test = await db.get_test_by_code(code)
        if not test or not test["is_active"]:
            await callback.answer("Bu test endi mavjud emas.", show_alert=True)
            return
        await callback.answer()
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="📝 Testni boshlash",
                web_app=WebAppInfo(url=f"{TEST_WEBAPP_BASE}/?code={code}&t={int(time.time())}"),
            )
        ]])
        await callback.message.answer("Quyidagi tugma orqali testni boshlang:", reply_markup=kb)
        return

    test = await db.get_aplus_test_by_code(code)
    if not test or not test["is_active"]:
        await callback.answer("Bu test endi mavjud emas.", show_alert=True)
        return
    await callback.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="➕ A+ ni boshlash",
            web_app=WebAppInfo(url=f"{TEST_WEBAPP_BASE}/aplus.html?code={code}&t={int(time.time())}"),
        )
    ]])
    await callback.message.answer("Quyidagi tugma orqali A+ ni boshlang:", reply_markup=kb)
