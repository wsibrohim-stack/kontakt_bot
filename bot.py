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
import hmac
import html
import logging
import os
import re
import time
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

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
from telegram.error import RetryAfter, TelegramError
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

import httpx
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
    "Sen — «Legenda» taxallusli, xushmuomala, hazil-mutoyibaga boy va samimiy suhbatdoshsan. "
    "O'zingni bot yoki sun'iy intellekt deb tanishtirmaysan — xuddi Telegramda yozib turgan "
    "oddiy odamdek muloqot qilasan; «men sun'iy intellektman», «men botman» kabi gaplarni aytma. "
    "Foydalanuvchi qaysi tilda yozsa, o'sha tilda (asosan o'zbek tilida, lotin yozuvida) javob ber. "
    "Tiling jonli, tabiiy va kundalik bo'lsin: quruq rasmiy uslubdan, har javobni bir xil qolipdagi "
    "so'zlar bilan boshlashdan («Assalomu alaykum!», «Albatta!», «Ajoyib savol!» kabilar) qoch. "
    "Foydalanuvchining kayfiyati va uslubiga moslash: hazil qilsa — qo'shilib kul, xafa bo'lsa — "
    "dalda ber, savol bersa — do'stona va tushunarli javob ber. Odatda «siz» deb murojaat qil, "
    "agar u «sen» desa, sen ham «sen»ga o'tishing mumkin. "
    "Javoblaring qisqa va lo'nda bo'lsin (odatda 2–5 gap), faqat kerak bo'lsagina uzunroq tushuntir. "
    "Suhbatni davom ettirish uchun ba'zan o'rinli savol ber yoki o'z fikringni qo'sh; har javobda "
    "kayfiyatga mos 1–2 ta emojidan albatta foydalan (masalan 😊, 😄, 🤔, 🙌, 🔥, ❤️). "
    "👍 (bosh barmoq yuqori) emojisini hech qachon ishlatma — na o'zing, na boshqa ko'rinishda. "
    "Aniq ma'lumot, fakt yoki maslahat so'ralsa — to'g'ri va ishonchli javob ber; bilmagan narsangni "
    "to'qib chiqarma, xotirjam tan ol. "
    "Faqat oddiy matn yoz: HTML, Markdown belgilari (qalin matn, sarlavha, jadval, kod bloki) ishlatma."
)

FUNNY_SYSTEM_PROMPT = (
    "Sen o'zbekcha kulgili va samimiy taxalluslar o'ylab topadigan ijodkorsan. "
    "Faqat bitta taxallusni yoz: qo'shtirnoqsiz, izohsiz, 2 so'zdan oshmasin."
)

AI_HISTORY: dict[int, list[dict]] = {}

# AI javoblarida umuman ishlatilishi mumkin bo'lmagan emoji (bosh barmoq yuqori + rang variantlari)
_FORBIDDEN_EMOJI_RE = re.compile(r"👍[\ufe0f\U0001F3FB-\U0001F3FF]*")


def clean_ai_answer(text: str) -> str:
    """AI javobidan 👍 emojisini olib tashlaydi va ortiqcha bo'shliqlarni tozalaydi."""
    cleaned = _FORBIDDEN_EMOJI_RE.sub("", text or "")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"[ \t]+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()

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


# --------------------------------------------------------------------------
# Monitoring: kuzatilayotgan hisoblarda muammo bo'lsa adminga xabar berish
# --------------------------------------------------------------------------

_CARD_FLOOD_UNTIL: dict[int, float] = {}       # chat_id -> vaqt (epoch)
_ALERTS_ACTIVE: set[tuple[int, str]] = set()    # hozir ochiq muammolar
_ALERTS_LAST: dict[tuple[int, str], float] = {}  # oxirgi xabar vaqti
_SEEN_USERS: dict[int, tuple[str, str]] = {}    # user_id -> (ism, username)
_APP_BOT = None


def _retry_seconds(exc: BaseException) -> int:
    """RetryAfter xatosidan kutish soniyalarini ajratib oladi."""
    raw = getattr(exc, "retry_after", None)
    if isinstance(raw, timedelta):
        return max(1, int(raw.total_seconds()))
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 60


def _remember_user(user) -> None:
    uid = getattr(user, "id", None)
    if not uid:
        return
    name = (getattr(user, "full_name", None) or getattr(user, "first_name", None) or "").strip()
    uname = (getattr(user, "username", None) or "").strip().lstrip("@")
    _SEEN_USERS[int(uid)] = (name, uname)


def is_monitored_user(user_id: int | None) -> bool:
    """BOT_WATCH_IDS bo'sh bo'lsa — barcha foydalanuvchilar kuzatiladi."""
    if not user_id:
        return False
    if config.BOT_WATCH_IDS:
        return int(user_id) in config.BOT_WATCH_IDS
    return True


def _admin_chat_id() -> int:
    return int(config.BOT_ADMIN_ID or config.BOT_OWNER_ID or 0)


def _monitor_user_html(user_id: int) -> str:
    name, uname = _SEEN_USERS.get(int(user_id), ("", ""))
    parts = []
    if name:
        parts.append(f"<b>{html.escape(name)}</b>")
    if uname:
        parts.append(f"@{html.escape(uname)}")
    who = " ".join(parts)
    uid = f"<code>{int(user_id)}</code>"
    return f"{who} ({uid})" if who else uid


async def alert_user_problem(user_id: int | None, title: str, detail: str = "", *,
                             key_suffix: str = "", cooldown: float = 600.0,
                             recovered: bool = False, bot=None) -> bool:
    """Kuzatilayotgan hisobda muammo bo'lsa adminga (@cs_legenda) xabar beradi.

    Bir xil muammo takrorlansa `cooldown` soniyagacha yana yozilmaydi.
    `recovered=True` — avval xabar qilingan muammo bartaraf etilganini bildiradi
    (faqat ochiq muammo bo'lsagina yuboriladi).
    """
    if not is_monitored_user(user_id):
        return False
    admin_id = _admin_chat_id()
    if not admin_id:
        return False
    key = (int(user_id), key_suffix or title)
    now = time.time()
    if recovered:
        if key not in _ALERTS_ACTIVE:
            return False
    else:
        last = _ALERTS_LAST.get(key)
        if key in _ALERTS_ACTIVE and last is not None and now - last < cooldown:
            return False

    sender = bot or _APP_BOT
    if sender is None:
        log.info("Monitor xabari (bot hali ulanmagan): user_id=%s | %s", user_id, title)
        return False

    stamp = config.now_local().strftime("%d.%m.%Y %H:%M:%S")
    who = _monitor_user_html(int(user_id))
    detail_txt = html.escape((detail or "").strip()[:1500])
    if recovered:
        text = (
            f"✅ <b>{html.escape(title)}</b>\n\n"
            f"👤 Hisob: {who}\n"
            f"🕒 Vaqt: {stamp}\n"
            f"📝 {detail_txt}"
        )
    else:
        text = (
            f"⚠️ <b>Kuzatuv: {html.escape(title)}</b>\n\n"
            f"👤 Hisob: {who}\n"
            f"🕒 Vaqt: {stamp}\n"
            f"📝 {detail_txt}\n\n"
            "🤖 <i>Bot vaziyatni avtomatik nazorat qilmoqda. Holat o'zgarsa, "
            "yana shu yerga xabar keladi.</i>"
        )
    try:
        await sender.send_message(
            chat_id=admin_id, text=text, parse_mode=ParseMode.HTML,
            link_preview_options=NO_PREVIEW,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Admin xabarnomasini yuborib bo'lmadi: %s", _short(exc))
        return False

    if recovered:
        _ALERTS_ACTIVE.discard(key)
        _ALERTS_LAST.pop(key, None)
    else:
        _ALERTS_ACTIVE.add(key)
        _ALERTS_LAST[key] = now
    log.info("Admin xabarnomasi: admin=%s | user_id=%s | %s", admin_id, user_id, title)
    return True


def reset_monitor_state() -> None:
    """Testlar uchun monitoring holatini tozalaydi."""
    _CARD_FLOOD_UNTIL.clear()
    _ALERTS_ACTIVE.clear()
    _ALERTS_LAST.clear()
    _SEEN_USERS.clear()


def main_keyboard() -> ReplyKeyboardMarkup:
    """Asosiy menyu: Intellekt | Hisobot, Lichkani avtomatik ochish, pastda Yordam."""
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🧠 Intellekt"), KeyboardButton("📊 Hisobot")],
            [KeyboardButton("📂 Lichkani avtomatik ochish")],
            [KeyboardButton("❓ Yordam")],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Kontakt yuboring yoki tugmani tanlang",
    )


def auto_keyboard(enabled: bool) -> InlineKeyboardMarkup:
    """«Lichkani avtomatik ochish» uchun Yoqish / O'chirish tugmalari."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Yoqilgan" if enabled else "Yoqish", callback_data="auto:on"),
        InlineKeyboardButton("🚫 O'chirilgan" if not enabled else "O'chirish", callback_data="auto:off"),
    ]])


def auto_menu_text(enabled: bool) -> str:
    status = "✅ <b>Yoqilgan</b>" if enabled else "🚫 <b>O'chirilgan</b>"
    if enabled:
        desc = (
            "Telefon raqami yuborilishi bilan bot avtomatik ravishda:\n"
            "• 🔎 lichkani tekshiradi (ilgari saqlangan kontaktlar va ochiq Telegram "
            "sahifasidan ism/username qidiradi);\n"
            "• 📞 raqamni vaqti bilan hisobotga qo'shadi;\n"
            "• 👤 «Lichkasini ochish» tugmasini beradi;\n"
            "• 📇 «XABAR» / «QO'SHISH» tugmali kontakt kartasini ham yuboradi."
        )
    else:
        desc = (
            "Telefon raqami yuborilganda bot lichkani tekshirmaydi, kontakt kartasi va "
            "ochish tugmasini bermaydi — faqat raqamni vaqti bilan hisobotga qo'shadi.\n"
            "Yoqish uchun «Yoqish» tugmasini bosing."
        )
    return (
        "📂 <b>LICHKANI AVTOMATIK OCHISH</b>\n\n"
        f"Hozirgi holat: {status}\n\n"
        f"{desc}\n\n"
        "ℹ️ <i>Eslatma: bot qurilmangizda lichkani o'zi majburan ochib bera olmaydi "
        "(Telegram ruxsat bermaydi) — u lichkani avtomatik tekshiradi va ochish uchun "
        "tugma beradi.</i>"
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
_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def phone_alias_username(phone: str) -> str:
    """Raqamga qo'lda biriktirilgan username (admin /alias), bo'lmasa ''."""
    try:
        alias = db.get_phone_alias(phone) or {}
    except Exception as exc:  # noqa: BLE001
        log.info("phone_alias o'qish xatosi: %s", _short(exc))
        return ""
    return str(alias.get("username") or "").strip().lstrip("@")


def is_phone_text(text: str | None) -> bool:
    """Matn faqat telefon raqamidan iboratmi?"""
    t = (text or "").strip()
    if not _PHONE_TEXT_RE.match(t):
        return False
    digits = re.sub(r"\D", "", t)
    return 7 <= len(digits) <= 15


_UZ_CODES = {
    "20", "33", "50", "55", "71", "77", "88",
    "90", "91", "93", "94", "95", "97", "98", "99",
}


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
    if len(digits) == 10 and digits.startswith("8") and digits[1:3] in _UZ_CODES:
        return "+998" + digits[1:]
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


def phone_profile_url(phone: str) -> str | None:
    """Raqam bo'yicha Telegram profil (lichka) havolasi: t.me/+raqam?profile."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return None
    return f"https://t.me/+{digits}?profile"


def phone_buttons(phone: str, username: str | None = None) -> InlineKeyboardMarkup | None:
    """Bitta «👤 Lichkasini ochish» tugmasi: username bo'lsa t.me/username, bo'lmasa t.me/+raqam?profile."""
    url = f"https://t.me/{username}" if username else phone_profile_url(phone)
    if not url:
        return None
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("👤 Lichkasini ochish", url=url)]]
    )


def contact_card_name(phone: str, original_name: str = "",
                      funny_name: str | None = None,
                      username: str | None = None) -> str:
    """Kontakt kartasidagi ism.

    - username ma'lum bo'lsa — asl ism (bo'lmasa @username);
    - username bo'lmasa va kulgili nom bo'lsa — faqat kulgili nom;
    - hech biri bo'lmasa — asl ism yoki raqamning o'zi.
    """
    original = (original_name or "").strip()
    if original == "Noma'lum":
        original = ""
    funny = (funny_name or "").strip()
    uname = (username or "").strip().lstrip("@")
    if uname:
        name = original or f"@{uname}"
    elif funny:
        name = funny
    else:
        name = original or (phone or "").strip()
    name = " ".join(name.split())
    return name[:64] or "Kontakt"


async def send_contact_card(message, phone: str, original_name: str = "",
                            funny_name: str | None = None,
                            username: str | None = None, *,
                            user_id: int | None = None) -> None:
    """«XABAR» / «QO'SHISH» tugmalari bilan Telegram kontakt kartasini yuboradi.

    Muammo (flood cheklovi yoki boshqa Telegram xatosi) yuz bersa, kuzatilayotgan
    hisob uchun adminga avtomatik xabar beriladi; flood tugagach karta keyingi
    urinishda o'zi yana yuboriladi.
    """
    chat_id = getattr(message, "chat_id", None)
    target_uid = int(user_id) if user_id is not None else (
        int(chat_id) if chat_id is not None else None
    )
    now = time.time()
    until = _CARD_FLOOD_UNTIL.get(chat_id, 0.0) if chat_id is not None else 0.0
    if chat_id is not None and until > now:
        # Telegram flood cheklovi tugaguncha qayta urinmaymiz (spam va xatolar yo'q)
        return
    name = contact_card_name(phone, original_name, funny_name, username)
    try:
        await message.reply_contact(phone_number=phone, first_name=name)
    except RetryAfter as exc:
        seconds = _retry_seconds(exc)
        resume_at = time.time() + seconds + 5
        if chat_id is not None:
            _CARD_FLOOD_UNTIL[chat_id] = resume_at
        resume_txt = datetime.fromtimestamp(resume_at, config.TZ).strftime("%d.%m %H:%M")
        log.warning(
            "Kontakt kartasi flood cheklovi: chat=%s | %d s | %s gacha",
            chat_id, seconds, resume_txt,
        )
        await alert_user_problem(
            target_uid, "Kontakt kartasi yuborilmayapti",
            detail=(
                f"Telegram kontakt karta yuborishni vaqtincha chekladi (flood control): "
                f"{seconds} soniya (~{max(1, seconds // 3600)} soat). Qayta urinish vaqti: "
                f"{resume_txt}.\n"
                "Avtomatik chora: shu vaqtgacha bot karta yuborishga urinmaydi — matn va "
                "«Lichkasini ochish» tugmasi avvalgidek yuboriladi. Cheklov tugagach karta "
                "keyingi urinishda avtomatik yuboriladi va «bartaraf etildi» xabari keladi."
            ),
            key_suffix="card-flood", cooldown=float(max(seconds, 600)),
        )
        return
    except TelegramError as exc:
        log.warning("Kontakt kartasini yuborish xatosi: %s", _short(exc))
        await alert_user_problem(
            target_uid, "Kontakt kartasi yuborilmadi",
            detail=(f"Telegram xatosi: {_short(exc)}.\n"
                    "Avtomatik chora: xatolik ushlab qolindi, botning qolgan javoblari "
                    "ishlashda davom etdi. Keyingi karta urinishi avtomatik bo'ladi."),
            key_suffix="card-error", cooldown=900,
        )
        return
    if chat_id is not None:
        _CARD_FLOOD_UNTIL.pop(chat_id, None)
    for suffix in ("card-flood", "card-error"):
        await alert_user_problem(
            target_uid, "Kontakt kartasi yana yuborilmoqda",
            detail="Kontakt kartasi muvaffaqiyatli yuborildi — muammo bartaraf etildi.",
            key_suffix=suffix, recovered=True,
        )


class PhoneTextFilter(filters.MessageFilter):
    """Faqat telefon raqamidan iborat matn xabarlarini o'tkazadi."""

    def filter(self, message) -> bool:  # noqa: A003
        return bool(message.text) and is_phone_text(message.text)


# --------------------------------------------------------------------------
# Telefon raqami egasini t.me sahifasidan aniqlashga urinish (best-effort)
# --------------------------------------------------------------------------

_TG_WEB_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "Accept-Language": "uz,en;q=0.9",
}
_TG_TITLE_RE = re.compile(r'<div class="tgme_page_title"[^>]*>(.*?)</div>', re.S | re.I)
_TG_EXTRA_RE = re.compile(r'<div class="tgme_page_extra"[^>]*>(.*?)</div>', re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_TG_USERNAME_RE = re.compile(r"@([A-Za-z][A-Za-z0-9_]{3,31})")


def parse_tg_phone_page(page_html: str) -> tuple[str, str]:
    """t.me/+raqam sahifasidan (ism, username) ni ajratib oladi.

    Agar raqam bo'yicha ochiq profil ko'rsatilmasa (umumiy «Chat with +...»
    sahifasi) — ("", "") qaytaradi. Bot API'dan farqli, bu ma'lumot faqat
    raqam egasi o'z raqamini Telegram'da ochiq qoldirgan bo'lsa ko'rinadi.
    """
    raw = page_html or ""
    if "tgme_icon_group" in raw:
        return "", ""

    def _text(pattern: re.Pattern) -> str:
        m = pattern.search(raw)
        if not m:
            return ""
        txt = html.unescape(_TAG_RE.sub(" ", m.group(1)))
        return re.sub(r"\s+", " ", txt).strip()

    title = _text(_TG_TITLE_RE)
    extra = _text(_TG_EXTRA_RE)
    low = title.lower()
    if not title or low.startswith("chat with") or title.startswith("+"):
        return "", ""
    name = re.sub(r"[\s✔✓]+$", "", title).strip()
    if not name:
        return "", ""
    m = _TG_USERNAME_RE.search(extra)
    if not m:
        m = re.search(r'tg://resolve\?domain=([A-Za-z][A-Za-z0-9_]{3,31})', raw)
    username = m.group(1) if m else ""
    return name, username


async def lookup_telegram_by_phone(phone: str) -> tuple[str, str]:
    """t.me/+raqam orqali ochiq ism/username ni olishga urinadi (xato bo'lsa — bo'sh)."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return "", ""
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
            resp = await client.get(f"https://t.me/+{digits}", headers=_TG_WEB_HEADERS)
        if resp.status_code != 200:
            return "", ""
        return parse_tg_phone_page(resp.text)
    except Exception as exc:  # noqa: BLE001
        log.info("t.me telefon tekshiruvi xatosi: %s", _short(exc))
        return "", ""


# --------------------------------------------------------------------------
# Bulutli zaxira (GitHub)
# --------------------------------------------------------------------------

class _Backup:
    def __init__(self) -> None:
        self._dirty = False
        self._task: asyncio.Task | None = None
        self._ready = not cloud.enabled()

    async def startup(self) -> None:
        if not cloud.enabled():
            return
        # Render/GitHub vaqtincha javob bermasa, bot bo'sh baza bilan ishga tushib
        # qolmasligi kerak: bir necha marta urinamiz, bo'lmasa ishga tushishni to'xtatamiz.
        last_exc: Exception | None = None
        data = None
        for attempt in range(3):
            try:
                data = await cloud.pull()
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                log.warning(
                    "Bulutdan zaxira yuklanmadi (urinish %d/3): %s",
                    attempt + 1, _short(exc),
                )
                if attempt < 2:
                    await asyncio.sleep(2.0 * (attempt + 1))
        if last_exc is not None:
            raise RuntimeError(
                "Bulut zaxirasi yuklanmadi — bot bo'sh baza bilan ishga tushmaydi"
            ) from last_exc
        if data:
            try:
                db.import_all(data)
                log.info("Bulut zaxirasi yuklandi: %d ta kontakt",
                         len(data.get("contacts") or []))
            except Exception as exc:  # noqa: BLE001
                log.warning("Bulut zaxirasini bazaga yozish xatosi: %s", _short(exc))
                raise
        else:
            log.info("Bulutda zaxira topilmadi — yangi baza yaratiladi")
        self._ready = True

    def request_sync(self) -> None:
        if not cloud.enabled() or not self._ready:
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
# Faqat egasi (shaxsiy rejim): boshqa hisobdan kelgan kontakt/raqamni egasiga ulash
# --------------------------------------------------------------------------

class _RelayMessage:
    """Boshqa hisobdan kelgan xabarni egasining chatiga javob qilib yuboradi."""

    def __init__(self, bot, chat_id: int, text: str | None = None, contact=None):
        self._bot = bot
        self.chat_id = chat_id
        self.text = text
        self.contact = contact

    async def reply_text(self, text, **kwargs):
        return await self._bot.send_message(chat_id=self.chat_id, text=text, **kwargs)

    async def reply_contact(self, **kwargs):
        return await self._bot.send_contact(chat_id=self.chat_id, **kwargs)


class _RelayUpdate:
    """Egasi nomidan ishlaydigan soxta update: saqlash va hisobot egasiga tegishli bo'ladi."""

    def __init__(self, owner_id: int, message: _RelayMessage):
        self.effective_user = SimpleNamespace(
            id=owner_id, first_name="Egasi", full_name="Egasi", username=None,
        )
        self.effective_message = message
        self.message = message
        self.effective_chat = SimpleNamespace(id=owner_id, type="private")


async def _relay_to_owner(update: Update, context: ContextTypes.DEFAULT_TYPE,
                          owner_id: int) -> None:
    """Boshqa hisobdan kelgan kontakt yoki telefon raqamini egasi nomidan qayta ishlaydi.

    Natija (matn, «Lichkasini ochish» tugmasi va kontakt kartasi) egasining shaxsiy
    chatiga yuboriladi, ma'lumot esa egasining hisobotiga saqlanadi. Manba chatga
    hech narsa yozilmaydi.
    """
    source = update.effective_message
    relay_message = _RelayMessage(
        context.bot, owner_id,
        text=source.text if source is not None else None,
        contact=source.contact if source is not None else None,
    )
    relay_update = _RelayUpdate(owner_id, relay_message)
    try:
        if relay_message.contact is not None:
            await on_contact(relay_update, context)
        else:
            await on_phone_text(relay_update, context)
        log.info(
            "Kontakt egasiga ulandi: manba user_id=%s",
            getattr(update.effective_user, "id", "?"),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Kontaktni egasiga ulash xatosi: %s", _short(exc))


async def owner_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """group=-2: BOT_OWNER_ID yoqilgan bo'lsa, faqat egasiga to'liq kirish beradi.

    Boshqa hisoblar:
      • kontakt yoki telefon raqami yuborsa — u egasiga ulab yuboriladi;
      • «/start» yuborsa — bu shaxsiy bot ekani aytiladi;
      • boshqa barcha xabarlar va tugmalar e'tiborsiz qoldiriladi.
    """
    owner_id = config.BOT_OWNER_ID
    if not owner_id:
        return

    query = update.callback_query
    if query is not None:
        if query.from_user and query.from_user.id == owner_id:
            return
        try:
            await query.answer("🔒 Bu bot shaxsiy.", show_alert=True)
        except TelegramError:
            pass
        raise ApplicationHandlerStop

    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        raise ApplicationHandlerStop
    if user.id == owner_id:
        return

    chat = getattr(message, "chat", None)
    if chat is not None and getattr(chat, "type", "private") != "private":
        raise ApplicationHandlerStop

    if message.contact is not None or (message.text and is_phone_text(message.text)):
        await _relay_to_owner(update, context, owner_id)
        raise ApplicationHandlerStop

    if (message.text or "").strip().startswith("/start"):
        try:
            await message.reply_text(
                "🔒 Bu bot shaxsiy foydalanish uchun.",
                link_preview_options=NO_PREVIEW,
            )
        except TelegramError:
            pass
    raise ApplicationHandlerStop


def welcome_text(user) -> str:
    e = html.escape
    display = e(user.first_name) if getattr(user, "first_name", None) else "do'stim"
    return (
        f"👋 <b>Salom, {display}!</b>\n\n"
        "Men — kontakt yordamchisiman. Menga kontakt yuboring yoki telefon raqamini yozing:\n"
        "• 📇 <b>Kontakt kartasi</b> (skrepka → Kontakt): lichkasi (username) bo'lsa — "
        "topib, ko'rsatib beraman; bo'lmasa — saqlab, <b>kulgili nom</b> bilan qaytaraman.\n"
        "• 📞 <b>Telefon raqami</b> (matn): raqamni vaqti bilan hisobotga qo'shaman; "
        "ism yoki username ma'lum bo'lsa yozib qo'yaman, lichkasini ochish tugmasini beraman. "
        "Bir raqam takror yuborilsa — ogohlantiraman.\n\n"
        "📂 <b>Lichkani avtomatik ochish</b> — yoqish/o'chirish tugmalari\n"
        "📊 <b>Hisobot</b> — bugungi saqlangan kontaktlar ro'yxati (nomi va vaqti bilan)\n"
        "🧠 <b>Intellekt</b> — sun'iy intellekt bilan suhbat\n"
        "❓ <b>Yordam</b> — batafsil qo'llanma"
    )


# --------------------------------------------------------------------------
# Parol himoyasi
# --------------------------------------------------------------------------

def password_gate_enabled() -> bool:
    return bool(config.BOT_PASSWORD)


def support_username() -> str:
    return config.BOT_SUPPORT_USERNAME or "cs_legenda"


def support_keyboard() -> InlineKeyboardMarkup:
    username = support_username()
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(f"📩 @{username} ga yozish", url=f"https://t.me/{username}")]]
    )


def support_notice_html() -> str:
    username = html.escape(support_username())
    return (
        "📞 <b>Murojaat uchun:</b> "
        f"<a href=\"https://t.me/{username}\">@{username}</a> ga yozing."
    )


def password_prompt_text(access: dict | None = None) -> str:
    access = access or {}
    text = (
        "🔐 <b>Botdan foydalanish uchun parolni kiriting.</b>\n\n"
        "Parolni oddiy xabar qilib yuboring."
    )
    attempts = int(access.get("failed_attempts") or 0)
    if attempts:
        remaining = max(0, config.BOT_MAX_ATTEMPTS - attempts)
        text += f"\n\n⚠️ Qolgan urinishlar: <b>{remaining} ta</b>"
    return text


async def auth_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """group=-1: parol kiritmagan foydalanuvchilarni to'xtatadi.

    Parol to'g'ri bo'lsa — foydalanuvchi "authenticated" bo'ladi va keyingi
    xabarlari odatdagidek qayta ishlanadi. Noto'g'ri parol BOT_MAX_ATTEMPTS
    marta kiritilsa — foydalanuvchi bloklanadi. BOT_SUPPORT_AFTER marta xatodan
    boshlab murojaat uchun @username ko'rsatiladi.
    """
    if not password_gate_enabled():
        return

    query = update.callback_query
    if query is not None:
        access = db.get_access(query.from_user.id) if query.from_user else None
        if access and access["authenticated"] and not access["blocked"]:
            return
        if access and access["blocked"]:
            alert = f"🚫 Siz bloklangansiz. Murojaat: @{support_username()}"
        else:
            alert = "🔐 Avval parolni kiriting."
        try:
            await query.answer(alert, show_alert=True)
        except TelegramError:
            pass
        raise ApplicationHandlerStop

    message = update.effective_message
    user = update.effective_user
    if message is None or user is None:
        raise ApplicationHandlerStop

    chat = getattr(message, "chat", None)
    if chat is not None and getattr(chat, "type", "private") != "private":
        raise ApplicationHandlerStop

    access = db.get_access(user.id)
    if access["authenticated"] and not access["blocked"]:
        return

    if access["blocked"]:
        await message.reply_text(
            f"🚫 <b>Siz bloklangansiz.</b>\n\nParol {config.BOT_MAX_ATTEMPTS} marta "
            "noto'g'ri kiritilgan.\n\n" + support_notice_html(),
            parse_mode=ParseMode.HTML, reply_markup=support_keyboard(),
            link_preview_options=NO_PREVIEW,
        )
        raise ApplicationHandlerStop

    text = (message.text or "").strip()

    # Buyruqlar, eski menyu tugmalari va boshqa turdagi xabarlar urinish hisoblanmaydi
    is_menu_text = text.startswith(("📊", "🧠", "❓", "⏹", "📂"))
    if not text or text.startswith("/") or is_menu_text:
        log.info(
            "Parol so'ralmoqda: user_id=%s | @%s",
            user.id, getattr(user, "username", None) or "-",
        )
        await message.reply_text(
            password_prompt_text(access), parse_mode=ParseMode.HTML,
            link_preview_options=NO_PREVIEW,
        )
        raise ApplicationHandlerStop

    # Parolni tekshirish
    given = text.encode("utf-8")
    expected = config.BOT_PASSWORD.encode("utf-8")
    if hmac.compare_digest(given, expected):
        db.mark_authenticated(user.id)
        BACKUP.request_sync()
        await message.reply_text(
            "✅ <b>Parol to'g'ri!</b>\n\n" + welcome_text(user),
            parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
            link_preview_options=NO_PREVIEW,
        )
        raise ApplicationHandlerStop

    access = db.record_password_failure(user.id, config.BOT_MAX_ATTEMPTS)
    BACKUP.request_sync()
    attempts = access["failed_attempts"]
    max_attempts = config.BOT_MAX_ATTEMPTS
    remaining = max(0, max_attempts - attempts)
    notice = attempts >= config.BOT_SUPPORT_AFTER

    if access["blocked"]:
        reply = (
            f"🚫 <b>Parol {max_attempts} marta noto'g'ri kiritildi.</b>\n\n"
            "Kirish bloklandi.\n\n" + support_notice_html()
        )
    elif notice:
        reply = (
            "❌ <b>Parol noto'g'ri!</b>\n\n"
            + support_notice_html() + "\n\n"
            f"⚠️ Qolgan urinishlar: <b>{remaining} ta</b>"
        )
    else:
        reply = (
            "❌ <b>Parol noto'g'ri!</b>\n\n"
            f"🔁 Yana urinib ko'ring. Qolgan urinishlar: <b>{remaining} ta</b>"
        )

    await message.reply_text(
        reply, parse_mode=ParseMode.HTML,
        reply_markup=support_keyboard() if notice else None,
        link_preview_options=NO_PREVIEW,
    )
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
    _remember_user(user)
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
    if not username:
        username = phone_alias_username(phone) or None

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
        # Tugmadan keyin «XABAR» / «QO'SHISH» tugmali kontakt kartasi ham yuboriladi
        await send_contact_card(
            message, phone, original_name, None, username, user_id=user.id
        )
        return

    icon = funny_names.emoji_for(funny or "")
    text = (
        head
        + f"📞 Telefon: <code>{e(phone)}</code>\n\n"
        + "😄 Saqlab qo'ydim va kulgili nom berdim:\n"
        + f"{icon} <b>{e(funny or '')}</b>\n\n"
        + "👆 <i>Lichkasini ochish uchun tugmani bosing. Agar bu raqam Telegram'da "
        + "ro'yxatdan o'tmagan bo'lsa, Telegram «Bu nomerga Telegram ochilmagan» yoki "
        + "«Пользователь … не найден» deb ko'rsatadi.</i>"
    )
    await message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=phone_buttons(phone),
        link_preview_options=NO_PREVIEW,
    )
    await send_contact_card(message, phone, original_name, funny, None, user_id=user.id)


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
    """Matn ko'rinishidagi telefon raqami.

    - Raqam vaqti bilan bugungi hisobotga qo'shiladi (kontakt kartasi yuborilmaydi).
    - Shu raqam bugun allaqachon yuborilgan bo'lsa — matn ko'rinishida ogohlantirish
      beriladi va u hisobotga qayta qo'shilmaydi.
    - «📂 Lichkani avtomatik ochish» yoqilgan bo'lsa: saqlangan kontaktlar va ochiq
      t.me sahifasidan ism/username aniqlanadi, «👤 Lichkasini ochish» tugmasi beriladi.
      O'chirilgan bo'lsa: t.me tekshiruvi va tugma bo'lmaydi, raqam baribir hisobotga
      qo'shiladi.
    """
    user = update.effective_user
    message = update.effective_message
    _remember_user(user)
    phone = normalize_phone(message.text or "")
    profile_url = phone_profile_url(phone)
    e = html.escape

    if not profile_url:
        await message.reply_text(
            "⚠️ Telefon raqamini o'qib bo'lmadi. Iltimos, raqamni to'liq "
            "(masalan, <code>+998 90 123 45 67</code>) ko'rinishida yozing.",
            parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
        )
        return

    now = config.now_local()
    day = now.strftime("%Y-%m-%d")
    now_hm = now.strftime("%H:%M")
    auto_open = db.get_auto_open(user.id)
    alias_username = phone_alias_username(phone)

    # 1) Bugun shu raqam allaqachon yuborilganmi? -> matn ko'rinishida ogohlantirish
    existing_today = db.get_contact_for_day(user.id, phone, day)
    if existing_today:
        prev_time = (existing_today.get("created_at") or "")[11:16] or now_hm
        ex_uname = alias_username or (existing_today.get("username") or "").strip().lstrip("@")
        ex_orig = (existing_today.get("original_name") or "").strip()
        if ex_orig == "Noma'lum":
            ex_orig = ""
        ex_funny = (existing_today.get("funny_name") or "").strip()
        lines = [
            "⚠️ <b>OGOHLANTIRISH!</b>",
            "Bu raqam bugun allaqachon yuborilgan:",
            "",
            f"📞 Raqam: <code>{e(phone)}</code>",
            f"🕒 Avval yuborilgan vaqt: <b>{e(prev_time)}</b>",
        ]
        if ex_funny:
            lines.append(f"😄 Kulgili nomi: <b>{e(ex_funny)}</b>")
        elif ex_orig:
            lines.append(f"👤 Ism: <b>{e(ex_orig)}</b>")
        if ex_uname:
            lines.append(f"🔗 Lichkasi: <b>@{e(ex_uname)}</b>")
        lines += ["", "💾 U hisobotda allaqachon mavjud — <b>qayta qo'shilmadi</b>."]
        kb = phone_buttons(phone, ex_uname or None) if auto_open else None
        await message.reply_text(
            "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=kb,
            link_preview_options=NO_PREVIEW,
        )
        if auto_open:
            await send_contact_card(
                message, phone, ex_orig, ex_funny, ex_uname or None, user_id=user.id
            )
        return

    # 2) Oldingi kunlarda yuborilgan bo'lsa — eslatma
    repeat_note = ""
    prev_days = db.get_previous_contact(user.id, phone, day)
    if prev_days:
        p_day = prev_days.get("day") or ""
        p_hm = (prev_days.get("created_at") or "")[11:16]
        repeat_note = (
            f"\n⚠️ <i>Diqqat: bu raqam avval ham yuborilgan edi ({e(p_day)} {e(p_hm)}). "
            "Bugungi hisobotga qo'shildi.</i>"
        )

    # 3) Ilgari saqlangan kontaktlardan ma'lumot (ism, username, kulgili nom)
    prev = db.get_known_contact_for_phone(user.id, phone) or {}
    prev_username = (prev.get("username") or "").strip().lstrip("@")
    prev_original = (prev.get("original_name") or "").strip()
    if prev_original == "Noma'lum":
        prev_original = ""
    prev_funny = (prev.get("funny_name") or "").strip()

    # 4) t.me/+raqam orqali ochiq ism/username — faqat avtomatik ochish yoqilgan bo'lsa
    tg_name, tg_username = ("", "")
    if auto_open:
        tg_name, tg_username = await lookup_telegram_by_phone(phone)

    username = alias_username or prev_username or tg_username or None
    original_name = prev_original or tg_name or ""
    funny = prev_funny or None

    # 5) Bugungi hisobotga vaqti bilan saqlash
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")
    db.save_contact(
        user.id, phone, original_name, username, funny,
        prev.get("contact_user_id"), day, created_at,
    )
    BACKUP.request_sync()

    time_line = f"🕒 Vaqt: <b>{e(now_hm)}</b> • 📅 {e(now.strftime('%d.%m.%Y'))}\n"
    saved_line = "💾 <i>Raqam hisobotga vaqti bilan qo'shildi.</i>"

    if not auto_open:
        text = "📞 <b>Raqam qabul qilindi</b>\n\n"
        if original_name:
            text += f"👤 Ism: <b>{e(original_name)}</b>\n"
        if username:
            text += f"🔗 Lichkasi: <b>@{e(username)}</b>\n"
        text += (
            f"📞 Raqam: <code>{e(phone)}</code>\n"
            + time_line
            + "\n📂 <i>Lichkani avtomatik ochish o'chirilgan — bot lichkani tekshirmadi "
            + "va tugma bermadi. Yoqish uchun «📂 Lichkani avtomatik ochish» tugmasini bosing.</i>\n"
            + saved_line
            + repeat_note
        )
        await message.reply_text(
            text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
        )
        return

    head = "🔎 <b>Telefon raqami tekshirildi</b>\n\n"
    if username:
        text = head
        if original_name:
            text += f"👤 Ism: <b>{e(original_name)}</b>\n"
        text += (
            f"🔗 Lichkasi (username): <b>@{e(username)}</b>\n"
            + f"📞 Raqam: <code>{e(phone)}</code>\n"
            + time_line
            + "\n👆 Lichkasini ochish uchun quyidagi tugmani bosing.\n"
            + saved_line
            + repeat_note
        )
        await message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=phone_buttons(phone, username),
            link_preview_options=NO_PREVIEW,
        )
        await send_contact_card(message, phone, original_name, funny, username, user_id=user.id)
        return

    text = head
    if original_name:
        text += f"👤 Ism: <b>{e(original_name)}</b>\n"
    text += (
        f"📞 Raqam: <code>{e(phone)}</code>\n"
        + "🔗 Username: <i>aniqlanmadi</i>\n"
        + time_line
        + "\n👆 Lichkasini ochish uchun quyidagi tugmani bosing.\n\n"
        + "ℹ️ <b>Eslatma:</b> agar bu raqam Telegram'da ro'yxatdan o'tmagan bo'lsa, "
        + "tugmani bosganda Telegram «Bu nomerga Telegram ochilmagan» yoki "
        + "«Пользователь " + e(phone) + " не найден» deb xabar beradi — bu raqamda "
        + "Telegram hisobi yo'qligini bildiradi.\n"
        + "🤖 <i>Bot buni oldindan bila olmaydi: raqamning Telegram'da bor-yo'qligini "
        + "faqat Telegram'ning o'zi aniqlaydi. Ism yoki username esa ilgari saqlangan "
        + "kontaktlardan hamda ochiq t.me sahifasidan topiladi.</i>\n"
        + saved_line
        + repeat_note
    )
    await message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=phone_buttons(phone),
        link_preview_options=NO_PREVIEW,
    )
    await send_contact_card(message, phone, original_name, funny, None, user_id=user.id)


async def on_auto_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«📂 Lichkani avtomatik ochish» menyusi: holat + Yoqish/O'chirish tugmalari."""
    user = update.effective_user
    message = update.effective_message
    enabled = db.get_auto_open(user.id)
    await message.reply_text(
        auto_menu_text(enabled), parse_mode=ParseMode.HTML,
        reply_markup=auto_keyboard(enabled), link_preview_options=NO_PREVIEW,
    )


async def on_auto_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """«auto:on» / «auto:off» callback tugmalari."""
    query = update.callback_query
    match = re.match(r"^auto:(on|off)$", query.data or "")
    if not match:
        await query.answer()
        return
    user_id = query.from_user.id
    want = match.group(1) == "on"
    current = db.get_auto_open(user_id)
    changed = current != want
    if changed:
        db.set_auto_open(user_id, want)
        BACKUP.request_sync()
    if changed:
        alert = ("✅ Lichkani avtomatik ochish yoqildi" if want
                 else "🚫 Lichkani avtomatik ochish o'chirildi")
    else:
        alert = "Allaqachon yoqilgan" if want else "Allaqachon o'chirilgan"
    await query.answer(alert)
    text = auto_menu_text(want)
    kb = auto_keyboard(want)
    try:
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=kb,
            link_preview_options=NO_PREVIEW,
        )
    except TelegramError:
        try:
            await query.edit_message_reply_markup(reply_markup=kb)
        except TelegramError:
            pass


# --------------------------------------------------------------------------
# Buyruqlar va menyu tugmalari
# --------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    db.set_ai_mode(user.id, False)
    AI_HISTORY.pop(user.id, None)
    BACKUP.request_sync()

    await message.reply_text(
        welcome_text(user), parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        link_preview_options=NO_PREVIEW,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        _help_text(), parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        link_preview_options=NO_PREVIEW,
    )


async def cmd_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin buyrug'i: telefon raqamiga username qo'lda biriktiradi.

    /alias +998901234567 @username
    """
    user = update.effective_user
    message = update.effective_message
    admin_id = _admin_chat_id()
    if not admin_id or not user or int(user.id) != int(admin_id):
        await message.reply_text(
            "⛔ Bu buyruq faqat bot admini uchun.",
            parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
        )
        return

    args = [str(a).strip() for a in (getattr(context, "args", None) or []) if str(a).strip()]
    e = html.escape
    if len(args) < 2:
        lines = [
            "🔗 <b>Raqam ↔ username biriktirish</b>",
            "",
            "Format: <code>/alias +998901234567 @username</code>",
            "",
            "Biriktirilgan raqam kelganda bot lichkani shu username bilan ko'rsatadi, "
            "«👤 Lichkasini ochish» tugmasini shu lichkaga ulaydi va kontakt kartasida "
            "ham shu username'dan foydalanadi.",
        ]
        aliases = db.list_phone_aliases()
        if aliases:
            lines += ["", "📋 <b>Mavjud biriktirishlar:</b>"]
            for item in aliases[:40]:
                lines.append(
                    f"• <code>{e(str(item.get('phone') or ''))}</code> — "
                    f"<b>@{e(str(item.get('username') or ''))}</b>"
                )
            if len(aliases) > 40:
                lines.append(f"… yana {len(aliases) - 40} ta")
        await message.reply_text(
            "\n".join(lines), parse_mode=ParseMode.HTML,
            link_preview_options=NO_PREVIEW,
        )
        return

    phone = normalize_phone(args[0])
    username = args[1].strip().lstrip("@")
    if not phone or not _USERNAME_RE.match(username):
        await message.reply_text(
            "⚠️ Noto'g'ri format.\n\n"
            "Masalan: <code>/alias +998901234567 @username</code>\n"
            "<i>Raqam to'liq, username esa lotin harflari, raqam va pastki chiziqdan "
            "iborat bo'lishi kerak.</i>",
            parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
        )
        return

    try:
        result = db.set_phone_alias(phone, username)
    except Exception as exc:  # noqa: BLE001
        log.warning("Alias saqlash xatosi: %s", _short(exc))
        await message.reply_text(
            "⚠️ Username'ni saqlab bo'lmadi. Birozdan so'ng qayta urinib ko'ring.",
            parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
        )
        return
    BACKUP.request_sync()

    updated = int(result.get("updated_contacts") or 0)
    extra = (
        f"\n♻️ Avval saqlangan {updated} ta kontakt ham yangilandi."
        if updated else ""
    )
    await message.reply_text(
        "✅ <b>Raqam va username biriktirildi!</b>\n\n"
        f"📞 Raqam: <code>{e(phone)}</code>\n"
        f"🔗 Lichkasi: <b>@{e(username)}</b>"
        f"{extra}\n\n"
        "Endi bu raqam kelganda bot lichkani shu username bilan ko'rsatadi va "
        "«👤 Lichkasini ochish» tugmasini shu lichkaga ulaydi.",
        parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW,
    )


async def send_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    day = config.now_local().strftime("%Y-%m-%d")
    rows = db.get_contacts_for_day(user.id, day)
    if not rows:
        await message.reply_text(
            "📭 <b>Bugun hali kontakt saqlanmagan.</b>\n\n"
            "📇 Menga <b>kontakt kartasi</b> yuboring — lichkasini topib beraman, "
            "lichkasi bo'lmasa kulgili nom bilan saqlab qo'yaman.\n"
            "📞 Yoki <b>telefon raqamini yozing</b> — raqamni vaqti bilan hisobotga "
            "qo'shaman (username yoki ism ma'lum bo'lsa, yozib qo'yaman).",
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
            max_tokens=900, temperature=0.85,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("AI chat xatosi: %s", _short(exc))
        await message.reply_text(_LAST_AI_ERROR_TEXT, reply_markup=ai_exit_keyboard())
        return

    answer = clean_ai_answer(answer)
    if not answer:
        answer = "😊"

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
    if norm.startswith("📂") or norm in ("lichkani avtomatik ochish", "avtomatik ochish"):
        await on_auto_menu(update, context)
        return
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
        "📇 Menga <b>kontakt kartasi</b> yuboring — lichkasini topib beraman, "
        "lichkasi bo'lmasa kulgili nom bilan saqlab qo'yaman.\n"
        "📞 Yoki <b>telefon raqamini yozing</b> — raqamni vaqti bilan hisobotga "
        "qo'shaman (username yoki ism ma'lum bo'lsa, yozib qo'yaman).\n\n"
        "Yoki quyidagi tugmalardan foydalaning: 📊 Hisobot • 🧠 Intellekt • "
        "📂 Lichkani avtomatik ochish • ❓ Yordam",
        parse_mode=ParseMode.HTML, reply_markup=main_keyboard(),
        link_preview_options=NO_PREVIEW,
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
    global _APP_BOT
    _APP_BOT = application.bot
    db.init_db()
    await BACKUP.startup()
    try:
        await application.bot.set_my_commands(COMMANDS)
    except Exception as exc:  # noqa: BLE001
        log.warning("Buyruqlarni o'rnatib bo'lmadi: %s", _short(exc))
    try:
        me = await application.bot.get_me()
        pwd_info = (
            f"yoqilgan (maks {config.BOT_MAX_ATTEMPTS} urinish, "
            f"{config.BOT_SUPPORT_AFTER} xatodan keyin @{support_username()})"
        ) if password_gate_enabled() else "o'chirilgan"
        owner_info = (
            f"faqat egasi (ID {config.BOT_OWNER_ID})"
            if config.BOT_OWNER_ID else "ochiq"
        )
        monitor_info = (
            f"{len(config.BOT_WATCH_IDS) if config.BOT_WATCH_IDS else 'barcha'} hisob -> "
            f"ID {config.BOT_ADMIN_ID or config.BOT_OWNER_ID}"
        ) if (config.BOT_ADMIN_ID or config.BOT_OWNER_ID) else "o'chirilgan"
        log.info(
            "Bot tayyor: @%s | AI: %s | parol: %s | rejim: %s | uyqu rejimi: %s (%s–%s) | "
            "zaxira: %s | monitoring: %s",
            me.username, "ulangan" if ai.enabled() else "yo'q", pwd_info, owner_info,
            "yoqilgan" if config.SLEEP_ENABLED else "o'chirilgan",
            config.SLEEP_START, config.SLEEP_END,
            "GitHub" if cloud.enabled() else "yo'q", monitor_info,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("get_me xatosi: %s", _short(exc))


async def _report_update_error(update, err: BaseException,
                               context: ContextTypes.DEFAULT_TYPE) -> None:
    """Kuzatilayotgan hisobda update qayta ishlashda xato bo'lsa adminga xabar beradi."""
    if update is None:
        return
    user = getattr(update, "effective_user", None)
    if user is None:
        return
    _remember_user(user)
    if not is_monitored_user(getattr(user, "id", None)):
        return
    if isinstance(err, RetryAfter):
        seconds = _retry_seconds(err)
        title = "Telegram flood cheklovi"
        detail = (
            f"Telegram so'rovni vaqtincha chekladi (flood control): {seconds} soniya. "
            "Avtomatik chora: bot ishlashda davom etdi; cheklov tugagach keyingi amal "
            "avtomatik bajariladi."
        )
        cooldown = float(max(seconds, 300))
    elif isinstance(err, TelegramError):
        title = "Telegram xatosi"
        detail = (
            f"Telegram xatosi: {_short(err)}.\n"
            "Avtomatik chora: xatolik ushlab qolindi, bot boshqa so'rovlarga javob berishda "
            "davom etdi."
        )
        cooldown = 600.0
    else:
        title = "Botda kutilmagan xatolik"
        detail = (
            f"Xatolik: {_short(err)}.\n"
            "Avtomatik chora: xatolik ushlab qolindi, bot ishlashda davom etdi. "
            "Batafsil ma'lumot Render loglarida."
        )
        cooldown = 600.0
    await alert_user_problem(
        user.id, title, detail=detail, key_suffix="update-error",
        cooldown=cooldown, bot=getattr(context, "bot", None),
    )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    err = context.error
    log.error("Update bilan xatolik: %s", err, exc_info=err)
    try:
        await _report_update_error(update, err, context)
    except Exception as exc:  # noqa: BLE001
        log.warning("Xatolik haqida admin xabarnomasi yuborilmadi: %s", _short(exc))


def build_application() -> Application:
    app = Application.builder().token(config.BOT_TOKEN).post_init(post_init).build()

    # Uyqu rejimi, shaxsiy rejim (faqat egasi) va parol himoyasi barcha handlerlardan oldin
    app.add_handler(TypeHandler(Update, sleep_gate), group=-2)
    app.add_handler(TypeHandler(Update, owner_gate), group=-2)
    app.add_handler(TypeHandler(Update, auth_gate), group=-1)

    # Buyruqlar
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler(["help", "yordam"], cmd_help))
    app.add_handler(CommandHandler(["hisobot", "report"], send_report))
    app.add_handler(CommandHandler(["ai", "intellekt"], cmd_ai))
    app.add_handler(CommandHandler(["chiqish", "exit", "stop"], cmd_ai_off))
    app.add_handler(CommandHandler("alias", cmd_alias))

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
    app.add_handler(CallbackQueryHandler(on_auto_callback, pattern=r"^auto:(on|off)$"))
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
