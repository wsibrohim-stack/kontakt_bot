# -*- coding: utf-8 -*-
"""Kontakt bot — Telegram bot.

Vazifalari:
  • Foydalanuvchi yuborgan kontaktning lichkasini (username) topib beradi.
  • Lichkasi bo'lmasa — kontaktni saqlaydi va kulgili nom bilan qaytarib beradi.
  • «📊 Hisobot» — bugungi barcha kontaktlar ro'yxati (nomi, telefoni, vaqti).
  • Hisobot tagidagi tugmalar orqali Excel / Word / PDF fayl qilib beradi.
  • «🧠 Intellekt» — AI bilan suhbat rejimi.
  • «❓ Yordam» — katta yordam tugmasi.
  • Uyqu rejimi: SLEEP_START – SLEEP_END oralig'ida xabarlarga javob bermaydi.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from io import BytesIO

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    KeyboardButton,
    LinkPreviewOptions,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction, ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

import ai
import cloud
import config
import db
import names as funny_names
import reports

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram.ext.Application").setLevel(logging.INFO)
log = logging.getLogger("kontakt_bot")

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

COMMANDS = [
    BotCommand("start", "Bosh menyu"),
    BotCommand("hisobot", "Bugungi kontaktlar hisoboti"),
    BotCommand("ai", "Intellekt rejimini yoqish"),
    BotCommand("chiqish", "Intellekt rejimidan chiqish"),
    BotCommand("help", "Yordam"),
]

AI_SYSTEM_PROMPT = (
    "Siz — «Kontakt Bot»ning aqlli va do'stona yordamchisiz. "
    "Foydalanuvchi qaysi tilda yozsa, o'sha tilda (asosan o'zbek tilida) javob bering. "
    "Javoblaringiz aniq, qisqa va foydali bo'lsin. Keraksiz uzun kirish so'zlarisiz javob bering. "
    "Oddiy matn bilan yozing (HTML yoki Markdown ishlatmang)."
)

FUNNY_SYSTEM_PROMPT = (
    "Sen o'zbekcha kulgili va samimiy taxalluslar o'ylab topadigan ijodkorsan. "
    "Faqat bitta taxallusni yoz: qo'shtirnoqsiz, izohsiz, 2 so'zdan oshmasin."
)

AI_HISTORY: dict[int, list[dict]] = {}

_LAST_AI_ERROR_TEXT = (
    "⚠️ Kechirasiz, hozir sun'iy intellekt bilan bog'lanib bo'lmadi. "
    "Birozdan so'ng qayta urinib ko'ring."
)

_AI_DISABLED_TEXT = (
    "⚠️ <b>Intellekt hozircha sozlanmagan.</b>\n\n"
    "AI kaliti (AI_API_KEY) kiritilmagani uchun sun'iy intellekt bilan suhbat "
    "hozircha ishlamaydi."
)


# --------------------------------------------------------------------------
# Kichik yordamchilar
# --------------------------------------------------------------------------

def _short(exc: BaseException | str) -> str:
    return str(exc).replace("\n", " ")[:200]


def main_keyboard() -> ReplyKeyboardMarkup:
    """Asosiy menyu: Intellekt | Hisobot, pastda katta (to'liq kenglikdagi) Yordam."""
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🧠 Intellekt"), KeyboardButton("📊 Hisobot")],
            [KeyboardButton("❓ Yordam")],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Kontakt yuboring yoki tugmani tanlang",
    )


def report_keyboard(day: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📗 Excel", callback_data=f"exp:xlsx:{day}"),
                InlineKeyboardButton("📝 Word", callback_data=f"exp:docx:{day}"),
                InlineKeyboardButton("📄 PDF", callback_data=f"exp:pdf:{day}"),
            ],
            [InlineKeyboardButton("❓ Yordam", callback_data="help")],
        ]
    )


def ai_exit_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("⏹ Intellektdan chiqish", callback_data="ai:off")]]
    )


def _help_text() -> str:
    return reports.build_help(
        config.SLEEP_ENABLED, config.SLEEP_START, config.SLEEP_END,
        ai.enabled(), config.TZ_NAME,
    )


# --------------------------------------------------------------------------
# Telefon raqami va username aniqlash
# --------------------------------------------------------------------------

_PHONE_TEXT_RE = re.compile(r"^[+\(]?\d[\d\s\-\(\)]{6,22}$")


def is_phone_text(text: str | None) -> bool:
    """Matn faqat telefon raqamidan iboratmi?"""
    t = (text or "").strip()
    if not _PHONE_TEXT_RE.match(t):
        return False
    digits = re.sub(r"\D", "", t)
    return 7 <= len(digits) <= 15


def normalize_phone(raw: str | None) -> str:
    """Telefon raqamini yagona ko'rinishga keltiradi (masalan +998901234567)."""
    raw = (raw or "").strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    if len(digits) == 9:
        return "+998" + digits
    return "+" + digits if raw.startswith("+") else digits


async def resolve_username(bot, contact) -> str:
    """Kontaktning Telegram username'ini topishga harakat qiladi."""
    username = ""
    uid = getattr(contact, "user_id", None)
    if uid:
        try:
            chat = await bot.get_chat(uid)
            username = (getattr(chat, "username", None) or "").strip().lstrip("@")
        except Exception as exc:  # noqa: BLE001
            log.info("get_chat(%s) xatosi: %s", uid, _short(exc))

    vcard = getattr(contact, "vcard", None) or ""
    if not username and vcard:
        m = re.search(r"(?:t\.me/|telegram\.me/|telegram\.dog/)([A-Za-z0-9_]{4,32})", vcard)
        if not m:
            m = re.search(r"X-TELEGRAM-USERNAME[^:]*:@?([A-Za-z0-9_]{4,32})", vcard, flags=re.I)
        if m:
            username = m.group(1)
    return username


class PhoneTextFilter(filters.MessageFilter):
    """Faqat telefon raqamidan iborat matn xabarlarini o'tkazadi."""

    def filter(self, message) -> bool:  # noqa: A003
        return bool(message.text) and is_phone_text(message.text)


# --------------------------------------------------------------------------
# Bulutli zaxira (GitHub)
# --------------------------------------------------------------------------

class _Backup:
    def __init__(self) -> None:
        self._dirty = False
        self._task: asyncio.Task | None = None

    async def startup(self) -> None:
        if not cloud.enabled():
            return
        try:
            data = await cloud.pull()
        except Exception as exc:  # noqa: BLE001
            log.warning("Bulutdan zaxira yuklanmadi: %s", _short(exc))
            return
        if data:
            try:
                db.import_all(data)
                log.info("Bulut zaxirasi yuklandi: %d ta kontakt",
                         len(data.get("contacts") or []))
            except Exception as exc:  # noqa: BLE001
                log.warning("Bulut zaxirasini bazaga yozish xatosi: %s", _short(exc))
        else:
            log.info("Bulutda zaxira topilmadi — yangi baza yaratiladi")

    def request_sync(self) -> None:
        if not cloud.enabled():
            return
        self._dirty = True
        if self._task is None or self._task.done():
            try:
                self._task = asyncio.create_task(self._sync_loop())
            except RuntimeError:
                pass

    async def _sync_loop(self) -> None:
        for _ in range(8):
            await asyncio.sleep(1.0)
            if not self._dirty:
                return
            self._dirty = False
            try:
                await cloud.push(db.export_all())
                log.info("Bulutga zaxira saqlandi")
            except Exception as exc:  # noqa: BLE001
                log.warning("Bulutga saqlash xatosi: %s", _short(exc))
                self._dirty = True
                await asyncio.sleep(5.0)
                continue
            if not self._dirty:
                return


BACKUP = _Backup()


# --------------------------------------------------------------------------
# Uyqu rejimi
# --------------------------------------------------------------------------

def _parse_hhmm(value: str) -> tuple[int, int]:
    hour, minute = value.strip().split(":", 1)
    return int(hour), int(minute)


def is_sleep_time(now, start: str, end: str) -> bool:
    """`now` (datetime) `start` – `end` oralig'ida bo'lsa True.

    Kun chegarasidan o'tuvchi oraliq ham qo'llab-quvvatlanadi (masalan 19:30–08:30).
    """
    start_h, start_m = _parse_hhmm(start)
    end_h, end_m = _parse_hhmm(end)
    cur = (now.hour, now.minute)
    start_t = (start_h, start_m)
    end_t = (end_h, end_m)
    if start_t == end_t:
        return False
    if start_t < end_t:
        return start_t <= cur < end_t
    return cur >= start_t or cur < end_t


async def sleep_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """group=-1 dagi handler: uyqu vaqtida barcha update'larni to'xtatadi."""
    if not config.SLEEP_ENABLED:
        return
    if is_sleep_time(config.now_local(), config.SLEEP_START, config.SLEEP_END):
        log.info("Uyqu rejimi: update e'tiborsiz qoldirildi (update_id=%s)", update.update_id)
        raise ApplicationHandlerStop


# --------------------------------------------------------------------------
# Kontaktni qayta ishlash
# --------------------------------------------------------------------------

async def _make_funny_name(user_id: int, original_name: str, phone: str) -> str:
    used = db.get_funny_names(user_id)
    used_lower = {u.lower() for u in used}
    if ai.enabled():
        try:
            raw = await ai.ask(
                f"Kishining ismi: {original_name}. Telefon raqami: {phone}. "
                "Unga kulgili, xafa qilmaydigan o'zbekcha taxallus o'ylab top.",
                system=FUNNY_SYSTEM_PROMPT,
                max_tokens=40,
                temperature=0.95,
                timeout=30.0,
            )
            cleaned = funny_names.sanitize_ai_name(raw)
            if cleaned and cleaned.lower() not in used_lower:
                return cleaned
        except Exception as exc:  # noqa: BLE001
            log.info("AI taxallus xatosi (mahalliy generator ishlatiladi): %s", _short(exc))
    return funny_names.generate(used)


async def process_contact(update: Update, context: ContextTypes.DEFAULT_TYPE, *,
                          phone: str, original_name: str, username: str | None,
                          contact_user_id: int | None) -> None:
    user = update.effective_user
    message = update.effective_message
    if not phone:
        await message.reply_text(
            "⚠️ Telefon raqamini o'qib bo'lmadi. Iltimos, kontaktni qayta yuboring."
        )
        return

    now = config.now_local()
    day = now.strftime("%Y-%m-%d")
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")
    username = (username or "").strip().lstrip("@") or None
    original_name = (original_name or "").strip() or "Noma'lum"

    existing = db.get_contact_for_day(user.id, phone, day)
    if existing and not username and existing.get("username"):
        username = existing["username"]

    funny = None
    if not username:
        if existing and existing.get("funny_name") and not existing.get("username"):
            funny = existing["funny_name"]
        else:
            funny = await _make_funny_name(user.id, original_name, phone)

    db.save_contact(
        user.id, phone, original_name, username, funny,
        contact_user_id, day, created_at,
    )
    BACKUP.request_sync()

    e = html.escape
    head = "✅ <b>Kontakt qabul qilindi!</b>\n\n"
    if username:
        text = (
            head
            + f"👤 Ism: <b>{e(original_name)}</b>\n"
            + f"📞 Telefon: <code>{e(phone)}</code>\n"
            + f"🔗 Lichkasi: <b>@{e(username)}</b>\n\n"
            + "💾 Kontakt saqlandi."
        )
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("👤 Lichkasini ochish", url=f"https://t.me/{username}")]]
        )
        await message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=kb,
            link_preview_options=NO_PREVIEW,
        )
        return

    icon = funny_names.emoji_for(funny or "")
    text = (
        head
        + f"👤 Asl ismi: <b>{e(original_name)}</b>\n"
        + f"📞 Telefon: <code>{e(phone)}</code>\n"
        + "🔗 Lichkasi: <i>yo'q (username topilmadi)</i>\n\n"
        + "😄 Saqlab qo'ydim va kulgili nom berdim:\n"
        + f"{icon} <b>{e(funny or '')}</b>"
    )
    await message.reply_text(
        text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
    )
    try:
        await message.reply_contact(phone_number=phone, first_name=funny)
    except TelegramError as exc:
        log.warning("Kontakt kartasini yuborish xatosi: %s", _short(exc))


async def on_contact(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    contact = message.contact
    if contact is None:
        return
    phone = normalize_phone(contact.phone_number)
    first = (getattr(contact, "first_name", None) or "").strip()
    last = (getattr(contact, "last_name", None) or "").strip()
    original_name = " ".join(p for p in (first, last) if p).strip() or "Noma'lum"
    username = await resolve_username(context.bot, contact)
    await process_contact(
        update, context,
        phone=phone,
        original_name=original_name,
        username=username,
        contact_user_id=getattr(contact, "user_id", None),
    )


async def on_phone_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.effective_message.text or ""
    await process_contact(
        update, context,
        phone=normalize_phone(text),
        original_name="Noma'lum",
        username=None,
        contact_user_id=None,
    )


# --------------------------------------------------------------------------
# Buyruqlar va menyu tugmalari
# --------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    db.set_ai_mode(user.id, False)
    AI_HISTORY.pop(user.id, None)
    BACKUP.request_sync()

    e = html.escape
    display = e(user.first_name) if user.first_name else "do'stim"
    text = (
        f"👋 <b>Salom, {display}!</b>\n\n"
        "Men — kontakt yordamchisiman. Menga kontakt (yoki telefon raqam) yuboring:\n"
        "• 🔗 <b>Lichkasi</b> (username) bo'lsa — topib, ko'rsatib beraman;\n"
        "• 😄 Lichkasi bo'lmasa — saqlab qo'yaman va <b>kulgili nom</b> bilan qaytarib beraman.\n\n"
        "📊 <b>Hisobot</b> — bugungi barcha kontaktlar ro'yxati (nomi va vaqti bilan)\n"
        "🧠 <b>Intellekt</b> — sun'iy intellekt bilan suhbat\n"
        "❓ <b>Yordam</b> — batafsil qo'llanma"
    )
    await message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        link_preview_options=NO_PREVIEW,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        _help_text(), parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        link_preview_options=NO_PREVIEW,
    )


async def send_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    day = config.now_local().strftime("%Y-%m-%d")
    rows = db.get_contacts_for_day(user.id, day)
    if not rows:
        await message.reply_text(
            "📭 <b>Bugun hali kontakt saqlanmagan.</b>\n\n"
            "📇 Menga kontakt (yoki telefon raqam) yuboring — lichkasini topib beraman, "
            "lichkasi bo'lmasa kulgili nom bilan saqlab qo'yaman.",
            parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
            link_preview_options=NO_PREVIEW,
        )
        return

    chunks = reports.build_report(rows, day)
    kb = report_keyboard(day)
    for index, chunk in enumerate(chunks):
        await message.reply_text(
            chunk,
            parse_mode=ParseMode.HTML,
            reply_markup=kb if index == len(chunks) - 1 else None,
            link_preview_options=NO_PREVIEW,
        )


# --------------------------------------------------------------------------
# AI (Intellekt) rejimi
# --------------------------------------------------------------------------

async def _set_ai_mode(update: Update, context: ContextTypes.DEFAULT_TYPE,
                       enable: bool) -> None:
    user = update.effective_user
    message = update.effective_message
    if enable and not ai.enabled():
        db.set_ai_mode(user.id, False)
        BACKUP.request_sync()
        await message.reply_text(
            _AI_DISABLED_TEXT, parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        )
        return
    if enable:
        AI_HISTORY.pop(user.id, None)
        db.set_ai_mode(user.id, True)
        BACKUP.request_sync()
        await message.reply_text(
            "🧠 <b>Intellekt rejimi yoqildi!</b>\n\n"
            "Endi menga istalgan savolingizni yozing — sun'iy intellekt javob beradi.\n\n"
            "⏹ Chiqish uchun <b>🧠 Intellekt</b> tugmasini qayta bosing yoki "
            "<code>/chiqish</code> buyrug'ini yuboring.",
            parse_mode=ParseMode.HTML, reply_markup=ai_exit_keyboard(),
            link_preview_options=NO_PREVIEW,
        )
    else:
        AI_HISTORY.pop(user.id, None)
        db.set_ai_mode(user.id, False)
        BACKUP.request_sync()
        await message.reply_text(
            "🧠 Intellekt rejimi o'chirildi. Oddiy rejimga qaytdingiz.",
            reply_markup=main_keyboard(),
        )


async def handle_ai_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if db.get_ai_mode(user.id):
        await _set_ai_mode(update, context, False)
    else:
        await _set_ai_mode(update, context, True)


async def cmd_ai(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if db.get_ai_mode(user.id):
        await update.effective_message.reply_text(
            "🧠 Intellekt rejimi allaqachon yoqilgan. Savolingizni yozing!",
            reply_markup=ai_exit_keyboard(),
        )
    else:
        await _set_ai_mode(update, context, True)


async def cmd_ai_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not db.get_ai_mode(user.id):
        await update.effective_message.reply_text(
            "🧠 Intellekt rejimi hozir o'chiq. Yoqish uchun «🧠 Intellekt» tugmasini bosing.",
            reply_markup=main_keyboard(),
        )
        return
    await _set_ai_mode(update, context, False)


def split_text(text: str, limit: int = 3800) -> list[str]:
    """Uzun matnni Telegram chegarasiga sig'adigan bo'laklarga bo'ladi."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        parts.append(text)
    return parts


async def ai_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    question = (message.text or "").strip()
    if not question:
        return
    if not ai.enabled():
        db.set_ai_mode(user.id, False)
        BACKUP.request_sync()
        await message.reply_text(
            _AI_DISABLED_TEXT, parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        )
        return

    history = AI_HISTORY.get(user.id, [])
    try:
        await context.bot.send_chat_action(chat_id=message.chat_id, action=ChatAction.TYPING)
    except TelegramError:
        pass
    try:
        answer = await ai.ask(
            question, system=AI_SYSTEM_PROMPT, history=history[-12:],
            max_tokens=900, temperature=0.7,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("AI chat xatosi: %s", _short(exc))
        await message.reply_text(_LAST_AI_ERROR_TEXT, reply_markup=ai_exit_keyboard())
        return

    history = history + [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    AI_HISTORY[user.id] = history[-20:]

    parts = split_text(answer)
    for index, part in enumerate(parts):
        await message.reply_text(
            part,
            reply_markup=ai_exit_keyboard() if index == len(parts) - 1 else None,
            link_preview_options=NO_PREVIEW,
        )


# --------------------------------------------------------------------------
# Matnli so'rovlar: menyu, eksport so'zlari, AI, oddiy javob
# --------------------------------------------------------------------------

_EXPORT_DIRECT: dict[str, set[str]] = {
    "xlsx": {
        "excel", "exel", "xlsx", "excel fayl", "exel fayl", "excelda", "excelga",
        "exelga", "excel qilib ber", "excel shaklida", "excelga aylantir",
        "excelga aylantirib ber", "excel kerak", "excel fayl qilib ber",
        "excel qilib tashla", "excel qilib tashlab ber",
    },
    "docx": {
        "word", "vord", "docx", "word fayl", "vord fayl", "wordda", "wordga",
        "vordga", "word qilib ber", "word shaklida", "wordga aylantir",
        "wordga aylantirib ber", "word kerak", "word fayl qilib ber",
        "word qilib tashla", "word qilib tashlab ber",
    },
    "pdf": {
        "pdf", "pdf fayl", "pdfda", "pdfga", "pdf qilib ber", "pdf shaklida",
        "pdfga aylantir", "pdfga aylantirib ber", "pdf kerak",
        "pdf fayl qilib ber", "pdf qilib tashla", "pdf qilib tashlab ber",
    },
}

_PICK_EXACT = {
    "hujjat", "fayl", "hujjat shaklida", "fayl shaklida", "hujjat qilib ber",
    "fayl qilib ber", "hujjat kerak", "fayl kerak", "hujjatda", "faylda",
    "hujjatga", "faylga", "aylantir", "aylantirish", "konvert", "hujjat olish",
    "fayl olish", "hujjat yuklab olish", "fayl yuklab olish", "hujjat tashla",
    "fayl tashla", "hujjat tashlab ber", "fayl tashlab ber", "hujjat qilib tashla",
    "fayl qilib tashla", "hujjat qilib tashlab ber", "fayl qilib tashlab ber",
}


def _norm_text(text: str | None) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    return t.strip("!?.,;:")


def detect_export_request(text: str | None) -> str | None:
    """Matndan eksport so'rovini aniqlaydi: 'xlsx' | 'docx' | 'pdf' | 'pick' | None."""
    norm = _norm_text(text)
    if not norm:
        return None
    for fmt, keys in _EXPORT_DIRECT.items():
        if norm in keys:
            return fmt
    if norm in _PICK_EXACT:
        return "pick"
    words = norm.split()
    if len(words) <= 4 and any(w in ("hujjat", "fayl") for w in words):
        return "pick"
    return None


async def _send_export(context: ContextTypes.DEFAULT_TYPE, chat_id: int,
                       rows: list[dict], day: str, fmt: str,
                       reply_message=None) -> None:
    data, filename, _mime, label = await asyncio.to_thread(
        reports.build_export, rows, day, fmt
    )
    caption = (
        f"📊 <b>Kontaktlar hisoboti</b> — {html.escape(reports.date_label(day))}\n"
        f"👥 Jami: <b>{len(rows)} ta</b> • {label}"
    )
    if reply_message is not None:
        try:
            await reply_message.reply_document(
                document=InputFile(BytesIO(data), filename=filename),
                caption=caption, parse_mode=ParseMode.HTML,
            )
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("reply_document xatosi, qayta yuborilmoqda: %s", _short(exc))
    await context.bot.send_document(
        chat_id=chat_id,
        document=InputFile(BytesIO(data), filename=filename),
        caption=caption, parse_mode=ParseMode.HTML,
    )


async def send_today_export(update: Update, context: ContextTypes.DEFAULT_TYPE,
                            fmt: str) -> None:
    user = update.effective_user
    message = update.effective_message
    day = config.now_local().strftime("%Y-%m-%d")
    rows = db.get_contacts_for_day(user.id, day)
    if not rows:
        await message.reply_text(
            "📭 <b>Bugun hali kontakt saqlanmagan</b> — fayl yaratib bo'lmaydi.\n\n"
            "📇 Avval menga kontakt yuboring.",
            parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        )
        return
    try:
        await _send_export(context, message.chat_id, rows, day, fmt, reply_message=message)
    except Exception as exc:  # noqa: BLE001
        log.exception("Eksport xatosi: %s", exc)
        await message.reply_text(
            "⚠️ Fayl yaratishda xatolik yuz berdi. Iltimos, qayta urinib ko'ring."
        )


async def send_format_picker(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    day = config.now_local().strftime("%Y-%m-%d")
    rows = db.get_contacts_for_day(user.id, day)
    if not rows:
        await message.reply_text(
            "📭 <b>Bugun hali kontakt saqlanmagan</b> — fayl yaratib bo'lmaydi.\n\n"
            "📇 Avval menga kontakt yuboring.",
            parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        )
        return
    await message.reply_text(
        "📎 <b>Qaysi formatda yuklab olishni xohlaysiz?</b>\n\n"
        f"📅 {html.escape(reports.date_label(day))}\n"
        f"👥 Jami: <b>{len(rows)} ta kontakt</b>\n\n"
        "Quyidagi tugmalardan birini tanlang:",
        parse_mode=ParseMode.HTML, reply_markup=report_keyboard(day),
        link_preview_options=NO_PREVIEW,
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    raw = message.text or ""
    norm = _norm_text(raw)
    if not norm:
        return

    # 1) Menyu tugmalari (AI rejimida ham ustuvor)
    if norm.startswith("📊") or norm in ("hisobot", "report", "hisobot ber"):
        await send_report(update, context)
        return
    if norm.startswith("🧠") or norm in ("intellekt", "ai", "intellekt rejimi"):
        await handle_ai_toggle(update, context)
        return
    if norm.startswith("❓") or norm in ("yordam", "help", "yordam ber"):
        await cmd_help(update, context)
        return

    # 2) Fayl so'rash
    requested = detect_export_request(raw)
    if requested == "pick":
        await send_format_picker(update, context)
        return
    if requested in ("xlsx", "docx", "pdf"):
        await send_today_export(update, context, requested)
        return

    # 3) AI rejimi
    if db.get_ai_mode(user.id):
        await ai_chat(update, context)
        return

    # 4) Oddiy javob
    await message.reply_text(
        "📇 Menga kontakt (yoki telefon raqam) yuboring — lichkasini topib beraman, "
        "lichkasi bo'lmasa kulgili nom bilan saqlab qo'yaman.\n\n"
        "Yoki quyidagi tugmalardan foydalaning: 📊 Hisobot • 🧠 Intellekt • ❓ Yordam",
        reply_markup=main_keyboard(),
    )


async def on_unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "🤔 Noma'lum buyruq. Yordam uchun /help buyrug'ini yuboring yoki ❓ Yordam tugmasini bosing.",
        reply_markup=main_keyboard(),
    )


# --------------------------------------------------------------------------
# Callback tugmalari
# --------------------------------------------------------------------------

async def on_export_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    match = re.match(r"^exp:(xlsx|docx|pdf):(\d{4}-\d{2}-\d{2})$", query.data or "")
    if not match:
        await query.answer()
        return
    fmt, day = match.group(1), match.group(2)
    rows = db.get_contacts_for_day(query.from_user.id, day)
    if not rows:
        await query.answer("📭 Bu kunda kontakt topilmadi.", show_alert=True)
        return
    await query.answer("⏳ Fayl tayyorlanmoqda...")
    try:
        await _send_export(
            context, query.message.chat_id, rows, day, fmt, reply_message=query.message
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("Eksport xatosi: %s", exc)
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text="⚠️ Fayl yaratishda xatolik yuz berdi. Iltimos, qayta urinib ko'ring.",
        )


async def on_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        _help_text(), parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        link_preview_options=NO_PREVIEW,
    )


async def on_ai_off_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    AI_HISTORY.pop(user_id, None)
    db.set_ai_mode(user_id, False)
    BACKUP.request_sync()
    await query.answer("Intellekt rejimi o'chirildi")
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except TelegramError:
        pass
    await query.message.reply_text(
        "🧠 Intellekt rejimi o'chirildi. Oddiy rejimga qaytdingiz.",
        reply_markup=main_keyboard(),
    )


async def on_unknown_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer()


# --------------------------------------------------------------------------
# Ilovani yig'ish
# --------------------------------------------------------------------------

async def post_init(application: Application) -> None:
    db.init_db()
    await BACKUP.startup()
    try:
        await application.bot.set_my_commands(COMMANDS)
    except Exception as exc:  # noqa: BLE001
        log.warning("Buyruqlarni o'rnatib bo'lmadi: %s", _short(exc))
    try:
        me = await application.bot.get_me()
        log.info(
            "Bot tayyor: @%s | AI: %s | uyqu rejimi: %s (%s–%s) | zaxira: %s",
            me.username, "ulangan" if ai.enabled() else "yo'q",
            "yoqilgan" if config.SLEEP_ENABLED else "o'chirilgan",
            config.SLEEP_START, config.SLEEP_END,
            "GitHub" if cloud.enabled() else "yo'q",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("get_me xatosi: %s", _short(exc))


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Update bilan xatolik: %s", context.error, exc_info=context.error)


def build_application() -> Application:
    app = Application.builder().token(config.BOT_TOKEN).post_init(post_init).build()

    # Uyqu rejimi barcha handlerlardan oldin tekshiriladi
    app.add_handler(TypeHandler(Update, sleep_gate), group=-1)

    # Buyruqlar
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler(["help", "yordam"], cmd_help))
    app.add_handler(CommandHandler(["hisobot", "report"], send_report))
    app.add_handler(CommandHandler(["ai", "intellekt"], cmd_ai))
    app.add_handler(CommandHandler(["chiqish", "exit", "stop"], cmd_ai_off))

    # Xabarlar
    app.add_handler(MessageHandler(filters.CONTACT, on_contact))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & PhoneTextFilter(), on_phone_text)
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(filters.COMMAND, on_unknown_command))

    # Inline tugmalar
    app.add_handler(CallbackQueryHandler(
        on_export_callback, pattern=r"^exp:(xlsx|docx|pdf):\d{4}-\d{2}-\d{2}$"))
    app.add_handler(CallbackQueryHandler(on_ai_off_callback, pattern=r"^ai:off$"))
    app.add_handler(CallbackQueryHandler(on_help_callback, pattern=r"^help$"))
    app.add_handler(CallbackQueryHandler(on_unknown_callback))

    app.add_error_handler(on_error)
    return app


def start_health_server() -> None:
    """Render/Railway uchun: PORT berilgan bo'lsa, oddiy HTTP health-check server."""
    port = os.getenv("PORT")
    if not port:
        return
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = "Kontakt bot ishlayapti".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_HEAD(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()

        def log_message(self, *args):
            return

    try:
        server = ThreadingHTTPServer(("0.0.0.0", int(port)), Handler)
    except Exception as exc:  # noqa: BLE001
        log.warning("Health server ishga tushmadi: %s", exc)
        return
    threading.Thread(target=server.serve_forever, daemon=True, name="health-server").start()
    log.info("Health server: :%s", port)


def main() -> None:
    if not config.BOT_TOKEN:
        raise SystemExit("BOT_TOKEN kiritilmagan (.env yoki muhit o'zgaruvchilari).")
    db.init_db()
    start_health_server()
    app = build_application()
    log.info("Bot ishga tushmoqda (polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)


if __name__ == "__main__":
    main()
