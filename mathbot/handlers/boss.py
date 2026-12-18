from aiogram import Router, F
from aiogram.filters import or_f
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, ChatMemberUpdated

import database as db
from config import ADMIN_IDS, BOSS_IDS, DEFAULT_ADMIN_CONTACT_URL, REPORT_CHANNEL, is_boss
from states import Boss
from keyboards import NAV_BUTTON_TEXTS

router = Router()
# Shaxsiy chat + guruh ichida yoziladigan buyruqlar: /hisobot_shu_yerga, /obuna_shu_yerga
router.message.filter(or_f(F.chat.type == "private", Command("hisobot_shu_yerga", "obuna_shu_yerga")))
router.callback_query.filter(F.message.chat.type == "private")

# Bu buyruq/tugmalar hech qayerda ADMIN_MENU_TEXTS/Bot Menu orqali boshqa
# hech kimga ko'rinmaydi - faqat BOSS_IDS'ning shaxsiy chatiga o'rnatiladi
# (handlers/admin.py: set_boss_menu, keyboards.py: boss_menu_keyboard).
# Boss bo'lmagan foydalanuvchi shu buyruqlarni yozsa ham bot butunlay jim
# qoladi - hech qanday "ruxsat yo'q" javobi yo'q, aks holda mavjudligi bilinib qoladi.


@router.message(
    StateFilter(
        Boss.waiting_add_admin_id,
        Boss.waiting_score_id,
        Boss.waiting_score_delta,
        Boss.waiting_score_reason,
        Boss.waiting_admin_contact_url,
        Boss.waiting_report_channel,
    ),
    Command("cancel"),
)
async def boss_cancel(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return
    await state.clear()
    await message.answer("Bekor qilindi.")


async def notify_boss(bot, text: str, exclude: int | None = None):
    for boss_id in BOSS_IDS:
        if boss_id == exclude:
            continue
        try:
            await bot.send_message(boss_id, text, parse_mode="HTML")
        except Exception:
            pass


async def _do_add_admin(bot, target_id: int, actor_id: int):
    await db.add_admin(target_id)
    ADMIN_IDS.append(target_id)

    from handlers.admin import set_admin_menu_for
    await set_admin_menu_for(bot, target_id)

    await notify_boss(
        bot,
        f"👮 Yangi admin qo'shildi: <code>{target_id}</code>\n(qo'shdi: <code>{actor_id}</code>)",
        exclude=actor_id,
    )


async def _do_remove_admin(bot, target_id: int, actor_id: int) -> bool:
    removed = await db.remove_admin(target_id)
    if target_id in ADMIN_IDS:
        ADMIN_IDS.remove(target_id)

    if removed:
        from handlers.admin import clear_admin_menu_for
        await clear_admin_menu_for(bot, target_id)
        await notify_boss(
            bot,
            f"👮 Admin olib tashlandi: <code>{target_id}</code>\n(olib tashladi: <code>{actor_id}</code>)",
            exclude=actor_id,
        )
    return removed


# ---------- Admin qo'shish ----------

@router.message(F.text == "➕ Admin qo'shish")
async def boss_add_button(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return
    await state.set_state(Boss.waiting_add_admin_id)
    await message.answer(
        "Yangi admin qilib tayinlamoqchi bo'lgan foydalanuvchining Telegram ID sini yuboring "
        "(bekor qilish uchun /cancel):"
    )


@router.message(Boss.waiting_add_admin_id, F.text, ~F.text.in_(NAV_BUTTON_TEXTS))
async def boss_add_button_id(message: Message, state: FSMContext, bot):
    if not is_boss(message.from_user.id):
        return

    text = message.text.strip()
    if not text.isdigit():
        await message.answer("ID faqat raqamlardan iborat bo'lishi kerak. Qayta kiriting:")
        return

    target_id = int(text)
    await state.clear()

    if target_id in BOSS_IDS:
        await message.answer("Bu ID allaqachon eng yuqori darajaga ega.")
        return
    if target_id in ADMIN_IDS:
        await message.answer("Bu foydalanuvchi allaqachon admin.")
        return

    await _do_add_admin(bot, target_id, message.from_user.id)
    await message.answer(f"✅ <code>{target_id}</code> admin qilib qo'shildi.", parse_mode="HTML")


@router.message(Command("boss_add"))
async def boss_add_command(message: Message, command: CommandObject, bot):
    if not is_boss(message.from_user.id):
        return

    args = (command.args or "").strip()
    if not args.isdigit():
        await message.answer("Foydalanish: <code>/boss_add 123456789</code>", parse_mode="HTML")
        return

    target_id = int(args)
    if target_id in BOSS_IDS:
        await message.answer("Bu ID allaqachon eng yuqori darajaga ega.")
        return
    if target_id in ADMIN_IDS:
        await message.answer("Bu foydalanuvchi allaqachon admin.")
        return

    await _do_add_admin(bot, target_id, message.from_user.id)
    await message.answer(f"✅ <code>{target_id}</code> admin qilib qo'shildi.", parse_mode="HTML")


# ---------- Adminni olib tashlash ----------

@router.message(F.text == "➖ Adminni olib tashlash")
async def boss_remove_button(message: Message, bot):
    if not is_boss(message.from_user.id):
        return

    if not ADMIN_IDS:
        await message.answer("Hozircha hech qanday admin yo'q.")
        return

    buttons = []
    for admin_id in ADMIN_IDS:
        try:
            chat = await bot.get_chat(admin_id)
            label = chat.full_name or str(admin_id)
        except Exception:
            label = str(admin_id)
        buttons.append([InlineKeyboardButton(text=f"❌ {label} ({admin_id})", callback_data=f"boss_rm:{admin_id}")])

    await message.answer(
        "Qaysi adminni olib tashlamoqchisiz?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.callback_query(F.data.startswith("boss_rm:"))
async def boss_remove_confirm(callback: CallbackQuery, bot):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return

    target_id = int(callback.data.split(":", 1)[1])
    removed = await _do_remove_admin(bot, target_id, callback.from_user.id)

    if removed:
        await callback.message.edit_text(f"🗑 <code>{target_id}</code> adminlikdan olindi.", parse_mode="HTML")
    else:
        await callback.message.edit_text("Bu ID admin emas edi.")
    await callback.answer()


@router.message(Command("boss_remove"))
async def boss_remove_command(message: Message, command: CommandObject, bot):
    if not is_boss(message.from_user.id):
        return

    args = (command.args or "").strip()
    if not args.isdigit():
        await message.answer("Foydalanish: <code>/boss_remove 123456789</code>", parse_mode="HTML")
        return

    target_id = int(args)
    removed = await _do_remove_admin(bot, target_id, message.from_user.id)

    if removed:
        await message.answer(f"🗑 <code>{target_id}</code> adminlikdan olindi.", parse_mode="HTML")
    else:
        await message.answer("Bu ID admin emas edi.")


# ---------- O'quvchi ballini o'zgartirish ----------

@router.message(F.text == "⚖️ Ball o'zgartirish")
async def boss_score_button(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return
    await state.set_state(Boss.waiting_score_id)
    await message.answer("Ballini o'zgartirmoqchi bo'lgan o'quvchining Telegram ID sini yuboring:")


@router.message(Boss.waiting_score_id, F.text, ~F.text.in_(NAV_BUTTON_TEXTS))
async def boss_score_id(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return

    text = message.text.strip()
    if not text.isdigit():
        await message.answer("ID faqat raqamlardan iborat bo'lishi kerak. Qayta kiriting:")
        return

    target_id = int(text)
    user = await db.get_user(target_id)
    if not user:
        await message.answer("Bunday ID li foydalanuvchi topilmadi. Qayta kiriting yoki /cancel bosing.")
        return

    coins = await db.get_user_coins(target_id)
    await state.update_data(target_id=target_id)
    await state.set_state(Boss.waiting_score_delta)
    await message.answer(
        f"👤 <b>{user['full_name'] or target_id}</b> — joriy jami ball: <b>{coins['total']}</b>\n\n"
        "Necha ball qo'shish yoki ayirish kerak? (masalan: <code>50</code> yoki <code>-30</code>)",
        parse_mode="HTML",
    )


@router.message(Boss.waiting_score_delta, F.text, ~F.text.in_(NAV_BUTTON_TEXTS))
async def boss_score_delta(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return

    try:
        delta = int(message.text.strip())
    except ValueError:
        await message.answer("Butun son kiriting, masalan 50 yoki -30.")
        return

    await state.update_data(delta=delta)
    await state.set_state(Boss.waiting_score_reason)
    await message.answer("Sababini yozing (yoki o'tkazib yuborish uchun /skip bosing):")


@router.message(Boss.waiting_score_reason, Command("skip"))
async def boss_score_skip_reason(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return
    await _finish_score_adjustment(message, state, reason=None)


@router.message(Boss.waiting_score_reason, F.text, ~F.text.in_(NAV_BUTTON_TEXTS))
async def boss_score_reason(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return
    await _finish_score_adjustment(message, state, reason=message.text.strip())


async def _finish_score_adjustment(message: Message, state: FSMContext, reason: str | None):
    data = await state.get_data()
    target_id = data["target_id"]
    delta = data["delta"]
    await state.clear()

    await db.adjust_user_score(target_id, delta, reason)
    coins = await db.get_user_coins(target_id)
    user = await db.get_user(target_id)

    sign = "+" if delta >= 0 else ""
    await message.answer(
        f"✅ <b>{user['full_name'] or target_id}</b> uchun ball {sign}{delta} o'zgartirildi.\n"
        f"Joriy jami ball: <b>{coins['total']}</b>",
        parse_mode="HTML",
    )


# ---------- "Adminga xabar" tugmasidagi havolani o'zgartirish ----------

@router.message(F.text == "🔗 Admin havolasini o'zgartirish")
async def boss_admin_contact_button(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return

    current = await db.get_setting("admin_contact_url", DEFAULT_ADMIN_CONTACT_URL)
    await state.set_state(Boss.waiting_admin_contact_url)
    await message.answer(
        f"Hozirgi havola: {current}\n\n"
        "O'quvchilarga \"📩 Adminga xabar\" tugmasi bosilganda ko'rinadigan "
        "yangi havolani yuboring (masalan: <code>https://t.me/username</code>).\n"
        "Bekor qilish uchun /cancel bosing.",
        parse_mode="HTML",
    )


@router.message(Boss.waiting_admin_contact_url, F.text, ~F.text.in_(NAV_BUTTON_TEXTS))
async def boss_admin_contact_save(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return

    url = message.text.strip()
    if not (url.startswith("https://t.me/") or url.startswith("https://") or url.startswith("http://")):
        await message.answer(
            "Havola https:// bilan boshlanishi kerak (masalan https://t.me/username). Qayta kiriting:"
        )
        return

    await state.clear()
    await db.set_setting("admin_contact_url", url)
    await message.answer(f"✅ Admin havolasi yangilandi:\n{url}")


# ---------- Xabar/hisobot yuboriladigan kanalni o'zgartirish ----------

@router.message(F.text == "📡 Kanalni o'zgartirish")
async def boss_report_channel_button(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return

    current = await db.get_setting("report_channel_id", REPORT_CHANNEL)
    await state.set_state(Boss.waiting_report_channel)
    await message.answer(
        f"Hozirgi kanal: <code>{current}</code>\n\n"
        "Haftalik hisobot va \"⚙️ Sozlamalar\"da belgilangan xabarlar endi qaysi "
        "kanalga yuborilishi kerak? Kanal username'ini (masalan "
        "<code>@turbomathka</code>) yoki kanal ID'sini yuboring.\n"
        "Bot o'sha kanalda admin bo'lishi shart. Bekor qilish uchun /cancel.",
        parse_mode="HTML",
    )


@router.message(Boss.waiting_report_channel, F.text, ~F.text.in_(NAV_BUTTON_TEXTS))
async def boss_report_channel_save(message: Message, state: FSMContext):
    if not is_boss(message.from_user.id):
        return

    value = message.text.strip()
    if "t.me/+" in value or "t.me/joinchat" in value or value.startswith("@+"):
        await message.answer(
            "Taklif havolasi (t.me/+...) orqali bot kanalni topa olmaydi.\n\n"
            "Buning o'rniga: botni o'sha guruhga <b>admin</b> qilib qo'shing va shu yerda "
            "<code>/guruhlar</code> buyrug'ini yuboring - bot ko'rgan guruhlar ro'yxatidan "
            "keraklisini tanlaysiz.",
            parse_mode="HTML",
        )
        return
    if not (value.startswith("@") or value.startswith("-") or value.lstrip("-").isdigit()):
        await message.answer(
            "Kanal username'i @ bilan boshlanishi yoki kanal ID (masalan -1001234567890) "
            "bo'lishi kerak. Qayta kiriting:"
        )
        return

    await state.clear()
    await db.set_setting("report_channel_id", value)
    await message.answer(f"✅ Kanal yangilandi:\n<code>{value}</code>", parse_mode="HTML")


# ---------- Hisobot kanalini guruhning O'ZIDAN belgilash ----------
# Yopiq guruh/kanalning (t.me/+... havolali) @username'i bo'lmaydi. Boss o'sha
# guruhning ichida /hisobot_shu_yerga deb yozadi - bot chat ID'sini o'zi saqlaydi.

async def _save_report_chat(message: Message):
    chat_id = str(message.chat.id)
    await db.set_setting("report_channel_id", chat_id)
    try:
        await message.answer(
            "✅ Haftalik hisobot va rejalashtirilgan xabarlar endi <b>shu guruhga</b> yuboriladi.\n"
            f"Guruh ID: <code>{chat_id}</code>",
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.message(Command("hisobot_shu_yerga"), F.chat.type.in_({"group", "supergroup"}))
async def boss_report_here_group(message: Message):
    if not message.from_user or not is_boss(message.from_user.id):
        return
    await _save_report_chat(message)


@router.channel_post(Command("hisobot_shu_yerga"))
async def boss_report_here_channel(message: Message):
    # Kanalga faqat uning adminlari post yoza oladi.
    await _save_report_chat(message)


# ---------- Obuna tekshiriladigan kanalni tanlash: kurs bo'yicha ----------
# Diqqat: endi bir nechta kurs bor (COURSES), shuning uchun har bir guruh/kanal
# FAQAT bitta kursga bog'lanishi kerak - avvalgidek hammasiga baravar emas.

def _course_number_lines() -> list[str]:
    from config import COURSES
    return [f"{i}. {data['name']}" for i, (key, data) in enumerate(COURSES.items(), start=1)]


def _course_by_number(n: int):
    from config import COURSES
    items = list(COURSES.items())
    if 1 <= n <= len(items):
        return items[n - 1]
    return None


@router.message(Command("obuna_kanal"), F.chat.type == "private")
async def boss_subscription_channel_by_id(message: Message, command: CommandObject):
    """Kanalga o'zi post qila olmaydigan Boss uchun: kanal ID'sini shaxsiy chatda
    yuborib, FAQAT shu KURSning obuna tekshiruvini shu kanalga bog'lash (hisobot/
    hazil kanaliga tegmaydi). Masalan: /obuna_kanal 1 -1001234567890
    (1 - qaysi kurs ekani, ro'yxat pastda)."""
    if not is_boss(message.from_user.id):
        return
    from config import COURSES
    args = (command.args or "").strip().split()

    usage_lines = ["Kurslar ro'yxati:"] + _course_number_lines()
    for i, (key, data) in enumerate(COURSES.items(), start=1):
        cur = await db.get_setting(f"subscription_channel_{key}") or data.get("channel")
        usage_lines.append(f"   Hozirgi obuna kanali: <code>{cur or 'sozlanmagan'}</code>")
    usage_lines.append(
        "\nFormat: <code>/obuna_kanal &lt;kurs raqami&gt; &lt;kanal ID&gt;</code>\n"
        "Masalan: <code>/obuna_kanal 1 -1001234567890</code>\n"
        "(ID ni /guruhlar orqali yoki kanaldagi istalgan postni botga forward qilib ko'rishingiz mumkin)"
    )

    if len(args) != 2 or not args[0].isdigit() or not args[1].lstrip("-").isdigit():
        await message.answer("\n".join(usage_lines), parse_mode="HTML")
        return

    course = _course_by_number(int(args[0]))
    if not course:
        await message.answer("Bunday kurs raqami yo'q.\n\n" + "\n".join(usage_lines), parse_mode="HTML")
        return
    course_key, course_data = course
    chat_id = int(args[1])
    try:
        chat = await message.bot.get_chat(chat_id)
        await message.bot.get_chat_member(chat_id, message.bot.id)
    except Exception as e:
        await message.answer(
            f"❌ Bot bu kanalga kira olmayapti: {e}\nBotni kanalga admin qilib qo'shing va ID ni tekshiring."
        )
        return
    if await _is_removal_channel(str(chat_id)):
        await message.answer("Bu — yopiq (o'chirish) kanali, obuna uchun ishlatib bo'lmaydi.")
        return
    await db.set_setting(f"subscription_channel_{course_key}", str(chat_id))
    await message.answer(
        f"✅ Endi <b>{course_data['name']}</b> kursiga faqat <b>{chat.title or chat_id}</b> a'zolari "
        f"ro'yxatdan o'ta oladi.\nKanal ID: <code>{chat_id}</code>\n\n"
        "Hisobot/hazil kanaliga va boshqa kurslarga tegilmadi.",
        parse_mode="HTML",
    )


@router.message(Command("obuna_shu_yerga"), F.chat.type.in_({"group", "supergroup"}))
async def boss_subscription_here_group(message: Message):
    if not message.from_user or not is_boss(message.from_user.id):
        return
    await _set_subscription_chat_silent(message.bot, message.chat, message.from_user.id)


@router.channel_post(Command("obuna_shu_yerga"))
async def boss_subscription_here_channel(message: Message):
    await _set_subscription_chat_silent(message.bot, message.chat, message.from_user.id)


# ---------- Obuna guruhini GURUHGA HECH NARSA YOZMASDAN belgilash ----------
# Yopiq guruhning taklif havolasidan (t.me/+...) bot guruhni topa olmaydi -
# unga guruhning raqamli ID'si kerak. ID'ni guruhga hech narsa yozmasdan
# olishning ikki yo'li bor:
#   1) Boss botni guruhga admin qilib qo'shadi (yoki allaqachon admin bo'lsa,
#      uning huquqlaridan birini o'zgartirib saqlaydi). Telegram botga shu
#      haqida xabar beradi va bot guruh ID'sini o'zi saqlaydi.
#   2) Kanal bo'lsa: Boss kanaldagi istalgan postni botga forward qiladi.
# Ikkala holatda ham guruhga/kanalga hech qanday xabar yuborilmaydi -
# tasdiq faqat Boss'ning shaxsiy chatiga keladi.

async def _is_removal_channel(chat_id) -> bool:
    """Faqat o'quvchi chiqarish uchun ulangan yopiq kanal obuna/hisobot chati bo'lib qolmasligi uchun."""
    from config import REMOVAL_CHANNEL_ID
    rm = await db.get_setting("removal_channel_id") or REMOVAL_CHANNEL_ID
    return bool(rm) and str(rm) == str(chat_id)


def _course_pick_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    from config import COURSES
    rows = [
        [InlineKeyboardButton(text=data["name"], callback_data=f"subchat_pick:{chat_id}:{key}")]
        for key, data in COURSES.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _set_subscription_chat_silent(bot, chat, boss_id: int):
    from config import COURSES
    chat_id = str(chat.id)
    if await _is_removal_channel(chat_id):
        return

    if len(COURSES) == 1:
        # Bitta kurs bor paytdagi eski, to'g'ridan-to'g'ri xulq-atvor.
        course_key, course_data = next(iter(COURSES.items()))
        await db.set_setting(f"subscription_channel_{course_key}", chat_id)
        await db.set_setting("report_channel_id", chat_id)
        try:
            member = await bot.get_chat_member(chat.id, boss_id)
            check = f"✅ Tekshiruv ishlayapti (sizning holatingiz: {member.status})."
        except Exception as e:
            check = f"⚠️ Bot a'zolarni tekshira olmayapti: {e}\nBotni shu guruhda admin qiling."
        try:
            await bot.send_message(
                boss_id,
                f"🔒 <b>{course_data['name']}</b> kursiga endi faqat <b>{chat.title or chat_id}</b> a'zolari "
                f"ro'yxatdan o'ta oladi.\n📊 Haftalik hisobot ham shu guruhga yuboriladi.\n"
                f"Guruh ID: <code>{chat_id}</code>\n\n{check}",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    # Bir nechta kurs bor - avtomatik hammasiga bog'lab bo'lmaydi, Boss'dan
    # shu guruh/kanal AYNAN qaysi kursga tegishli ekanini so'raymiz.
    try:
        await bot.send_message(
            boss_id,
            f"🔒 <b>{chat.title or chat_id}</b> (ID: <code>{chat_id}</code>) qaysi kursning obuna "
            "tekshiriladigan guruhi/kanali bo'lsin? (hisobot/hazil kanaliga tegilmaydi)",
            parse_mode="HTML",
            reply_markup=_course_pick_keyboard(chat.id),
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("subchat_pick:"))
async def boss_subchat_pick(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    from config import COURSES
    _, chat_id_str, course_key = callback.data.split(":", 2)
    if course_key not in COURSES:
        await callback.answer("Noma'lum kurs", show_alert=True)
        return
    if await _is_removal_channel(chat_id_str):
        await callback.answer("Bu yopiq (o'chirish) kanali, obuna uchun ishlatib bo'lmaydi.", show_alert=True)
        return
    await db.set_setting(f"subscription_channel_{course_key}", chat_id_str)
    await callback.answer("Saqlandi")
    try:
        chat = await callback.bot.get_chat(int(chat_id_str))
        title = chat.title or chat_id_str
    except Exception:
        title = chat_id_str
    await callback.message.answer(
        f"✅ <b>{COURSES[course_key]['name']}</b> kursiga endi faqat <b>{title}</b> a'zolari "
        f"ro'yxatdan o'ta oladi.\nChat ID: <code>{chat_id_str}</code>",
        parse_mode="HTML",
    )


@router.my_chat_member()
async def boss_bot_added_to_chat(event: ChatMemberUpdated):
    if event.chat.type not in ("group", "supergroup", "channel"):
        return
    if event.new_chat_member.status not in ("administrator", "member"):
        return
    if not event.from_user or not is_boss(event.from_user.id):
        return
    await _set_subscription_chat_silent(event.bot, event.chat, event.from_user.id)


@router.message(StateFilter(None), F.forward_origin.type == "channel")
async def boss_forward_from_channel(message: Message):
    if not is_boss(message.from_user.id):
        return
    await _set_subscription_chat_silent(message.bot, message.forward_origin.chat, message.from_user.id)


# ---------- Haftalik hisobotni tekshirish: /hisobot_test ----------
# Boss shaxsiy chatda /hisobot_test yozadi - bot hisobot qayerga ketishini,
# jadval (kun/vaqt) bor-yo'qligini ko'rsatadi va hisobotni HOZIROQ yuborib ko'radi.
# Xato bo'lsa, xato matnini Boss'ga yozadi.

@router.message(Command("hisobot_test"), F.chat.type == "private")
async def boss_report_test(message: Message):
    if not is_boss(message.from_user.id):
        return
    import os
    import tempfile
    from datetime import datetime, timedelta
    from aiogram.types import FSInputFile
    from pdf_report import generate_period_report
    from timezone_utils import now_tashkent

    WEEKDAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]
    channel = await db.get_setting("report_channel_id", REPORT_CHANNEL)
    schedules = await db.get_report_schedules()
    active = [s for s in schedules if s["enabled"]]
    sched_text = "\n".join(
        f"• {WEEKDAYS[s['day_of_week']]} {s['time_of_day']}" for s in active
    ) or "❌ Yoqilgan jadval YO'Q - hisobot hech qachon avtomatik yuborilmaydi! (⚙️ Sozlamalar orqali kun/vaqt qo'shing)"
    last_sent = await db.get_report_last_sent_at() or "hali yuborilmagan"

    lines = [
        "📊 <b>Haftalik hisobot holati</b>",
        f"Kanal/guruh: <code>{channel}</code>",
        f"Oxirgi yuborilgan: {last_sent}",
        f"Botdagi Toshkent vaqti: {now_tashkent().strftime('%Y-%m-%d %H:%M')} ({WEEKDAYS[now_tashkent().weekday()]})",
        f"Jadval:\n{sched_text}",
        "",
    ]
    try:
        now = now_tashkent()
        since_dt = now - timedelta(days=7)
        rows = await db.get_submissions_since(since_dt.strftime("%Y-%m-%dT%H:%M:%S"))
        path = os.path.join(tempfile.gettempdir(), "hisobot_test.pdf")
        generate_period_report(path, rows, since_dt, now)
        await message.bot.send_document(channel, FSInputFile(path), caption="🧪 Sinov hisoboti (oxirgi 7 kun)")
        lines.append("✅ Sinov hisoboti kanalga muvaffaqiyatli yuborildi.")
    except Exception as e:
        import html as _h
        lines.append(f"❌ Kanalga yuborib bo'lmadi:\n<code>{_h.escape(str(e))}</code>")
        lines.append("\nKo'pincha sabab: bot o'sha guruh/kanalda admin emas yoki kanal noto'g'ri.")
    await message.answer("\n".join(lines), parse_mode="HTML")


# ---------- Bot ko'rgan guruhlar ro'yxati: /guruhlar ----------
# Bot admin bo'lgan guruhdagi HAR QANDAY xabarni ko'radi. Shu xabarlardan
# guruh ID'si va nomi jimgina eslab qolinadi (guruhga hech narsa yozilmaydi).
# Boss shaxsiy chatda /guruhlar yozadi va ro'yxatdan keraklisini bosadi -
# obuna tekshiruvi ham, haftalik hisobot ham shu guruhga o'tadi.

import json as _json
from joke_schedule import add_extra_date, add_joke, clear_all_jokes, clear_skips, get_all_jokes, next_joke_time, parse_date, restore_base_jokes, skip_date


async def _remember_chat(chat):
    if chat.type not in ("group", "supergroup", "channel"):
        return
    try:
        seen = _json.loads(await db.get_setting("seen_chats") or "{}")
    except ValueError:
        seen = {}
    key = str(chat.id)
    title = chat.title or key
    if seen.get(key) == title:
        return
    seen[key] = title
    await db.set_setting("seen_chats", _json.dumps(seen, ensure_ascii=False))


@router.message.outer_middleware()
async def _seen_chats_middleware(handler, event, data):
    try:
        await _remember_chat(event.chat)
    except Exception:
        pass
    return await handler(event, data)


@router.channel_post.outer_middleware()
async def _seen_channels_middleware(handler, event, data):
    try:
        await _remember_chat(event.chat)
    except Exception:
        pass
    return await handler(event, data)


@router.message(Command("guruhlar"), F.chat.type == "private")
async def boss_seen_chats(message: Message):
    if not is_boss(message.from_user.id):
        return
    try:
        seen = _json.loads(await db.get_setting("seen_chats") or "{}")
    except ValueError:
        seen = {}
    current = await db.get_setting("report_channel_id", REPORT_CHANNEL)
    if not seen:
        await message.answer(
            "Bot hali hech qanday guruhda xabar ko'rmagan.\n\n"
            "Botni guruhga <b>admin</b> qiling va guruhda kimdir biror narsa yozishini "
            "kuting (bir necha daqiqa), so'ng /guruhlar ni qayta yuboring.",
            parse_mode="HTML",
        )
        return
    rows = [
        [InlineKeyboardButton(text=("✅ " if cid == str(current) else "") + title[:50], callback_data=f"setchat:{cid}")]
        for cid, title in seen.items()
    ]
    await message.answer(
        "Bot ko'rgan guruhlar. Turbo kursi uchun keraklisini bosing - "
        "<b>obuna tekshiruvi</b> va <b>haftalik hisobot</b> shu guruhga o'tadi:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("setchat:"))
async def boss_set_chat(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    chat_id = int(callback.data.split(":", 1)[1])
    try:
        chat = await callback.bot.get_chat(chat_id)
    except Exception as e:
        await callback.answer(f"Bot bu guruhga kira olmayapti: {e}", show_alert=True)
        return
    await callback.answer("Saqlandi")
    await _set_subscription_chat_silent(callback.bot, chat, callback.from_user.id)


# ---------- Faqat o'quvchi chiqarish uchun yopiq kanal: /ochirish_kanal ----------
# Hisobot/hazillar bu kanalga BORMAYDI; panelda "o'chirish" bosilganda o'quvchi
# guruhdan va shu kanaldan ham chiqariladi. Bot kanalda admin ("Ban users") bo'lishi shart.

@router.message(Command("ochirish_kanal"), F.chat.type == "private")
async def boss_removal_channel(message: Message, command: CommandObject):
    if not is_boss(message.from_user.id):
        return
    arg = (command.args or "").strip()
    current = await db.get_setting("removal_channel_id")
    if arg.lower() in ("yoq", "yo'q", "off", "0"):
        await db.set_setting("removal_channel_id", "")
        await message.answer("Yopiq kanal o'chirildi: endi o'quvchilar faqat guruhdan chiqariladi.")
        return
    if arg.lstrip("-").isdigit():
        chat_id = int(arg)
        try:
            chat = await message.bot.get_chat(chat_id)
            me = await message.bot.get_chat_member(chat_id, message.bot.id)
        except Exception as e:
            await message.answer(f"❌ Bot bu kanalga kira olmayapti: {e}\nBotni kanalga admin qiling va ID ni tekshiring.")
            return
        await db.set_setting("removal_channel_id", str(chat_id))
        warn = "" if getattr(me, "can_restrict_members", False) else \
            "\n⚠️ Bot admin, lekin «Ban users» (a'zolarni cheklash) huquqi yo'q — yoqing."
        await message.answer(f"✅ Yopiq kanal saqlandi: {chat.title or chat_id} (<code>{chat_id}</code>){warn}", parse_mode="HTML")
        return
    try:
        seen = _json.loads(await db.get_setting("seen_chats") or "{}")
    except ValueError:
        seen = {}
    text = (
        "Yopiq kanal ID sini yozing: <code>/ochirish_kanal -1001234567890</code>\n"
        "O'chirish: <code>/ochirish_kanal yoq</code>\n"
        f"Hozirgi: <code>{current or 'sozlanmagan'}</code>"
    )
    rows = [[InlineKeyboardButton(text=("✅ " if cid == str(current) else "") + t[:50], callback_data=f"setrm:{cid}")]
            for cid, t in seen.items()]
    if rows:
        text += "\n\nYoki bot ko'rgan chatlardan tanlang:"
    await message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)


@router.callback_query(F.data.startswith("setrm:"))
async def boss_set_removal_channel(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    chat_id = int(callback.data.split(":", 1)[1])
    try:
        chat = await callback.bot.get_chat(chat_id)
    except Exception as e:
        await callback.answer(f"Bot bu chatga kira olmayapti: {e}", show_alert=True)
        return
    await db.set_setting("removal_channel_id", str(chat_id))
    await callback.answer("Saqlandi")
    await callback.message.answer(f"✅ Yopiq kanal: {chat.title or chat_id} (<code>{chat_id}</code>)", parse_mode="HTML")


# ---------- Hazillar: /hazil va /hazil_yubor ----------

@router.message(Command("hazil"), F.chat.type == "private")
async def boss_show_joke(message: Message):
    if not is_boss(message.from_user.id):
        return
    jokes = await get_all_jokes()
    if not jokes:
        await message.answer(
            "Hozircha hech qanday hazil yo'q (tozalangan).\n"
            "Yangi hazil qo'shish: /hazil_add (matn)\n"
            "Eskilarini qaytarish: /hazil_tozala qaytar"
        )
        return
    from timezone_utils import now_tashkent
    WEEKDAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]
    now = now_tashkent()
    index = int(await db.get_setting("joke_index", "0") or 0) % len(jokes)
    sent_today = await db.get_setting("joke_last_sent_date") == now.strftime("%Y-%m-%d")
    nxt = await next_joke_time(now, sent_today)
    when = f"{nxt.strftime('%d.%m.%Y')} ({WEEKDAYS[nxt.weekday()]}) soat {nxt.strftime('%H:%M')}" if nxt else "-"
    sticker = await db.get_setting("joke_sticker_id")
    paused = await db.get_setting("jokes_paused") == "1"
    await message.answer(
        f"😄 <b>Navbatdagi hazil: {index + 1}-chi (jami {len(jokes)} ta)</b>\n"
        f"📅 Yuboriladi: {when}\n"
        f"🎨 Stiker: {'bor' if sticker else 'yo‘q (botga stiker yuboring)'}\n"
        f"{'🚫 Hozir hazil yuborish TO‘XTATILGAN (/hazil_continue bilan yoqiladi)' if paused else ''}\n\n"
        f"{jokes[index]}\n\n"
        "Hozir guruhga yuborish: /hazil_yubor\nKeyingi hazilni almashtirish: /hazil_change\n"
        "Yangi hazil qo'shish: /hazil_add (matn)\n"
        "To'xtatish: /hazil_stop | Yoqish: /hazil_continue\n"
        "Barchasini tozalash: /hazil_tozala",
        parse_mode="HTML",
    )
    if sticker:
        try:
            await message.answer_sticker(sticker)
        except Exception:
            pass


_WEEKDAYS_UZ = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]


def _fmt_joke_day(dt) -> str:
    return f"{dt.strftime('%d.%m.%Y')} ({_WEEKDAYS_UZ[dt.weekday()]}) soat {dt.strftime('%H:%M')}"


@router.message(Command("hazil_cancel"), F.chat.type == "private")
async def boss_cancel_joke(message: Message, command: CommandObject):
    """Hazil yuborishni bir martalik bekor qilish. Navbat O'ZGARMAYDI - o'sha hazil keyingi safar boradi.
    /hazil_cancel - eng yaqin yuboriladigan kunni o'tkazib yuboradi;
    /hazil_cancel 21.10 - shu sanani; /hazil_cancel qaytar - hamma bekorlarni olib tashlaydi."""
    if not is_boss(message.from_user.id):
        return
    from timezone_utils import now_tashkent
    now = now_tashkent()
    today = now.strftime("%Y-%m-%d")
    arg = (command.args or "").strip()
    sent_today = await db.get_setting("joke_last_sent_date") == today

    if arg.lower() in ("qaytar", "bekor", "off"):
        await clear_skips()
        nxt = await next_joke_time(now, sent_today)
        await message.answer("✅ Hamma bekorlar olib tashlandi.\n"
                             f"📅 Keyingi hazil: {_fmt_joke_day(nxt) if nxt else '-'}")
        return

    if arg:
        date_str = parse_date(arg, now)
        if not date_str:
            await message.answer("Sanani shunday yozing: /hazil_cancel 21.10  (kun.oy)")
            return
        if date_str < today:
            await message.answer("Bu sana o'tib ketgan.")
            return
        target = date_str
    else:
        nxt = await next_joke_time(now, sent_today)
        if not nxt:
            await message.answer("Yaqin kunlarda yuboriladigan hazil topilmadi.")
            return
        target = nxt.strftime("%Y-%m-%d")

    await skip_date(target, today)
    nxt = await next_joke_time(now, sent_today)
    jokes = await get_all_jokes()
    queue_line = f" ({int(await db.get_setting('joke_index', '0') or 0) % len(jokes) + 1}-hazil — navbat joyida turibdi)" if jokes else ""
    await message.answer(
        f"🚫 {target[8:10]}.{target[5:7]}.{target[:4]} kuni hazil <b>yuborilmaydi</b>.\n"
        f"📅 Keyingi hazil: <b>{_fmt_joke_day(nxt) if nxt else '-'}</b>{queue_line}.\n\n"
        "Qaytarish: /hazil_cancel qaytar\nBoshqa kunga qo'yish: /hazil_kun 22.10",
        parse_mode="HTML",
    )


@router.message(Command("hazil_kun"), F.chat.type == "private")
async def boss_extra_joke_day(message: Message, command: CommandObject):
    """Hazilni odatdagi (chorshanba/shanba) kundan tashqari BOSHQA kunda ham yuborish: /hazil_kun 22.10
    (soat odatdagidek 14:00). Odatda /hazil_cancel bilan birga ishlatiladi: bekor qilib, boshqa kunga ko'chirish."""
    if not is_boss(message.from_user.id):
        return
    from timezone_utils import now_tashkent
    now = now_tashkent()
    today = now.strftime("%Y-%m-%d")
    date_str = parse_date((command.args or ""), now)
    if not date_str:
        await message.answer("Sanani shunday yozing: /hazil_kun 22.10  (kun.oy). Hazil shu kuni 14:00 da yuboriladi.")
        return
    if date_str < today:
        await message.answer("Bu sana o'tib ketgan.")
        return
    await add_extra_date(date_str, today)
    sent_today = await db.get_setting("joke_last_sent_date") == today
    nxt = await next_joke_time(now, sent_today)
    await message.answer(
        f"✅ {date_str[8:10]}.{date_str[5:7]}.{date_str[:4]} kuni ham hazil yuboriladi.\n"
        f"📅 Eng yaqin hazil: <b>{_fmt_joke_day(nxt) if nxt else '-'}</b>",
        parse_mode="HTML",
    )


@router.message(Command("hazil_change"), F.chat.type == "private")
async def boss_change_joke(message: Message, command: CommandObject):
    """Navbatdagi (keyingi yuboriladigan) hazilni tanlash. Yuborilgach navbat tanlanganning
    keyingisiga o'tadi. /hazil_change - ro'yxat (tugmalar), /hazil_change 4 - to'g'ridan-to'g'ri."""
    if not is_boss(message.from_user.id):
        return
    jokes = await get_all_jokes()
    if not jokes:
        await message.answer("Hozircha hech qanday hazil yo'q. Avval /hazil_add bilan qo'shing.")
        return
    arg = (command.args or "").strip()
    if arg:
        if not arg.isdigit() or not 1 <= int(arg) <= len(jokes):
            await message.answer(f"Hazil raqami 1 dan {len(jokes)} gacha bo'lishi kerak. Masalan: /hazil_change 4")
            return
        await _set_next_joke(message, int(arg) - 1)
        return
    current = int(await db.get_setting("joke_index", "0") or 0) % len(jokes)
    rows = [
        [InlineKeyboardButton(
            text=("✅ " if i == current else "") + f"{i + 1}. " + j.replace("\n", " ")[:45],
            callback_data=f"jokeset:{i}")]
        for i, j in enumerate(jokes)
    ]
    await message.answer(
        "Keyingi safar qaysi hazil yuborilsin? Tanlang (✅ - hozirgi navbat):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


async def _set_next_joke(message: Message, index: int):
    jokes = await get_all_jokes()
    if not jokes:
        await message.answer("Hozircha hech qanday hazil yo'q. Avval /hazil_add bilan qo'shing.")
        return
    await db.set_setting("joke_index", str(index))
    await message.answer(
        f"✅ Keyingi hazil: <b>{index + 1}-chi</b>. Vaqti kelganda shu yuboriladi "
        f"(keyin navbat {(index + 1) % len(jokes) + 1}-chiga o'tadi).\n\n{jokes[index]}\n\n"
        "Qanday yuborilishini ko'rish: /hazil",
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("jokeset:"))
async def boss_change_joke_pick(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    jokes = await get_all_jokes()
    if not jokes:
        await callback.answer("Hozircha hech qanday hazil yo'q.", show_alert=True)
        return
    index = int(callback.data.split(":", 1)[1]) % len(jokes)
    await callback.answer("Saqlandi")
    await _set_next_joke(callback.message, index)


@router.message(Command("hazil_stop"), F.chat.type == "private")
async def boss_stop_jokes(message: Message):
    if not is_boss(message.from_user.id):
        return
    await db.set_setting("jokes_paused", "1")
    await message.answer(
        "🚫 Hazil yuborish to'xtatildi. Avtomatik jadval ham, /hazil_yubor ham ishlamaydi.\n"
        "Qayta yoqish: /hazil_continue"
    )


@router.message(Command("hazil_continue"), F.chat.type == "private")
async def boss_continue_jokes(message: Message):
    if not is_boss(message.from_user.id):
        return
    await db.set_setting("jokes_paused", "0")
    await message.answer("✅ Hazil yuborish qayta yoqildi. Jadval va /hazil_yubor odatdagidek ishlaydi.")


@router.message(Command("hazil_yubor"), F.chat.type == "private")
async def boss_send_joke_now(message: Message):
    if not is_boss(message.from_user.id):
        return
    if await db.get_setting("jokes_paused") == "1":
        await message.answer("🚫 Hazil yuborish hozir to'xtatilgan. Yoqish: /hazil_continue")
        return
    jokes = await get_all_jokes()
    if not jokes:
        await message.answer("Hozircha hech qanday hazil yo'q. Avval /hazil_add bilan qo'shing.")
        return
    index = int(await db.get_setting("joke_index", "0") or 0) % len(jokes)
    channel = await db.get_setting("report_channel_id", REPORT_CHANNEL)
    try:
        await message.bot.send_message(channel, jokes[index])
        sticker = await db.get_setting("joke_sticker_id")
        if sticker:
            await message.bot.send_sticker(channel, sticker)
    except Exception as e:
        import html as _h
        await message.answer(
            f"❌ Guruhga yuborib bo'lmadi:\n<code>{_h.escape(str(e))}</code>\n\n"
            "Hisobot kanali to'g'ri sozlanganini /hisobot_test bilan tekshiring.",
            parse_mode="HTML",
        )
        return
    await db.set_setting("joke_index", str((index + 1) % len(jokes)))
    await message.answer(
        f"✅ {index + 1}-hazil guruhga yuborildi. Navbat keyingi hazilga o'tdi "
        f"(keyingisi: {(index + 1) % len(jokes) + 1}-chi)."
    )


@router.message(Command("hazil_tozala"), F.chat.type == "private")
async def boss_clear_jokes(message: Message, command: CommandObject):
    """Barcha hazillarni tozalaydi (kodda yozilganlari ham, /hazil_add bilan qo'shilganlari ham).
    /hazil_tozala qaytar - kodda yozilgan eski hazillarni qaytaradi (qo'shilganlar qaytmaydi)."""
    if not is_boss(message.from_user.id):
        return
    arg = (command.args or "").strip().lower()
    if arg in ("qaytar", "bekor", "off"):
        await restore_base_jokes()
        await message.answer("✅ Eski (kodda yozilgan) hazillar qaytarildi.")
        return
    await message.answer(
        "⚠️ Barcha hazillar (eskilari ham, qo'shganlaringiz ham) o'chiriladi.\n"
        "Rostdan ham tozalaymizmi?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Ha, tozala", callback_data="jokes_clear:confirm"),
            InlineKeyboardButton(text="❌ Bekor qilish", callback_data="jokes_clear:cancel"),
        ]]),
    )


@router.callback_query(F.data == "jokes_clear:cancel")
async def boss_clear_jokes_cancel(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer("Bekor qilindi")
    await callback.message.edit_text("❌ Bekor qilindi. Hazillar tegilmadi.")


@router.callback_query(F.data == "jokes_clear:confirm")
async def boss_clear_jokes_confirm(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    await clear_all_jokes()
    await callback.answer("Tozalandi")
    await callback.message.edit_text(
        "✅ Barcha hazillar tozalandi.\n"
        "Yangi hazil qo'shish: /hazil_add (matn)\n"
        "Eskilarini qaytarish: /hazil_tozala qaytar"
    )


@router.message(Command("hazil_add"), F.chat.type == "private")
async def boss_add_joke(message: Message, command: CommandObject):
    """Yangi hazil qo'shish: /hazil_add (matn). Qo'shilgan hazil ro'yxat oxiriga tushadi,
    navbatga esa /hazil_change yoki /hazil_kun orqali o'zingiz qo'yasiz."""
    if not is_boss(message.from_user.id):
        return
    text = (command.args or "").strip()
    if not text:
        await message.answer(
            "Yangi hazil matnini yozing: /hazil_add (matn)\n"
            "Masalan: /hazil_add Vazifani qilmagan ekansiz, men xafa bo'ldim 😢"
        )
        return
    await add_joke(text)
    jokes = await get_all_jokes()
    await message.answer(
        f"✅ Qo'shildi! Endi jami {len(jokes)} ta hazil bor ({len(jokes)}-chi bo'lib qo'shildi).\n\n"
        f"{text}\n\n"
        "Ro'yxatni va navbatni ko'rish: /hazil_change",
    )


# ---------- Hazil stikeri ----------
# Boss botga shaxsiy chatda istalgan stikerni yuborsa - u chorshanba/shanba
# 14:00 dagi hazildan keyin guruhga tashlanadigan stiker bo'lib saqlanadi.
# /stikersiz - stikerni olib tashlash.

@router.message(StateFilter(None), F.sticker)
async def boss_set_joke_sticker(message: Message):
    if not is_boss(message.from_user.id):
        return
    await db.set_setting("joke_sticker_id", message.sticker.file_id)
    await message.answer(
        "✅ Shu stiker saqlandi - endi chorshanba va shanba 14:00 dagi hazildan keyin "
        "guruhga yuboriladi.\nOlib tashlash uchun: /stikersiz"
    )


@router.message(Command("stikersiz"))
async def boss_remove_joke_sticker(message: Message):
    if not is_boss(message.from_user.id):
        return
    await db.set_setting("joke_sticker_id", "")
    await message.answer("🗑 Hazil stikeri olib tashlandi - endi faqat matn yuboriladi.")


@router.message(Command("boss_score"))
async def boss_score_command(message: Message, command: CommandObject):
    if not is_boss(message.from_user.id):
        return

    parts = (command.args or "").split(maxsplit=2)
    if len(parts) < 2 or not parts[0].isdigit():
        await message.answer(
            "Foydalanish: <code>/boss_score 123456789 50</code> (kamaytirish uchun: "
            "<code>/boss_score 123456789 -30 sabab</code>)",
            parse_mode="HTML",
        )
        return

    target_id = int(parts[0])
    try:
        delta = int(parts[1])
    except ValueError:
        await message.answer("Ball miqdori butun son bo'lishi kerak, masalan 50 yoki -30.")
        return

    reason = parts[2] if len(parts) > 2 else None

    user = await db.get_user(target_id)
    if not user:
        await message.answer("Bunday ID li foydalanuvchi topilmadi.")
        return

    await db.adjust_user_score(target_id, delta, reason)
    coins = await db.get_user_coins(target_id)

    sign = "+" if delta >= 0 else ""
    await message.answer(
        f"✅ <b>{user['full_name'] or target_id}</b> uchun ball {sign}{delta} o'zgartirildi.\n"
        f"Joriy jami ball: <b>{coins['total']}</b>",
        parse_mode="HTML",
    )


# ---------- Databaseni tozalash: /database_tozala ----------
# Butunlay QAYTARIB BO'LMAYDI. O'quvchilar, test natijalari, davomat va
# reyting/coin ma'lumotlarini o'chiradi. Admin ro'yxati, Boss ID, kanal/guruh
# sozlamalari, test shablonlari (tests/aplus_tests/special_tasks) va boshqa
# bot_settings qiymatlari SAQLANIB QOLADI - tasdiqlash tugmasi orqali ikki
# bosqichda ishlaydi, tasodifiy bosilib ketmasligi uchun.

@router.message(Command("database_tozala"), F.chat.type == "private")
async def boss_wipe_db_prompt(message: Message):
    if not is_boss(message.from_user.id):
        return
    counts = await db.get_wipe_preview_counts()
    lines = "\n".join(f"• {name}: {cnt}" for name, cnt in counts.items())
    await message.answer(
        "⚠️ <b>DIQQAT!</b> Bu amal QAYTARIB BO'LMAYDI.\n\n"
        "O'chiriladigan ma'lumotlar:\n"
        f"{lines}\n\n"
        "✅ SAQLANIB QOLADI: admin ro'yxati, Boss ID, kanal/guruh sozlamalari, "
        "test shablonlari (tests/aplus/maxsus topshiriqlar), hazillar.\n\n"
        "Rostdan ham hammasini o'chirishni xohlaysizmi?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Ha, albatta tozala", callback_data="wipe_db:confirm"),
            InlineKeyboardButton(text="❌ Bekor qilish", callback_data="wipe_db:cancel"),
        ]]),
    )


@router.callback_query(F.data == "wipe_db:cancel")
async def boss_wipe_db_cancel(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer("Bekor qilindi")
    await callback.message.edit_text("❌ Bekor qilindi. Hech narsa o'chirilmadi.")


@router.callback_query(F.data == "wipe_db:confirm")
async def boss_wipe_db_confirm(callback: CallbackQuery):
    if not is_boss(callback.from_user.id):
        await callback.answer()
        return
    await db.wipe_student_data()
    await callback.answer("Tozalandi")
    await callback.message.edit_text(
        "✅ O'quvchilar, test natijalari, davomat va reyting/coin ma'lumotlari butunlay o'chirildi.\n"
        "Admin, Boss va kanal/guruh sozlamalari o'zgarishsiz qoldi."
    )
