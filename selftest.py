# -*- coding: utf-8 -*-
"""Kontakt bot uchun avtomatik testlar (tashqi tarmoqsiz ishlaydi).

Ishga tushirish:
    python selftest.py
"""
from __future__ import annotations

import asyncio
import inspect
import io
import logging
import os
import sys
import tempfile
from contextlib import contextmanager, redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import config

# Testlar paytida tashqi xizmatlar (GitHub zaxira, uyqu rejimi) o'chirilgan
config.SLEEP_ENABLED = False
config.SLEEP_START = "19:30"
config.SLEEP_END = "08:30"
config.GITHUB_BACKUP_TOKEN = ""
config.GITHUB_BACKUP_REPO = ""
# Monitoring testlarda alohida yoqiladi (tashqi xabar ketmasligi uchun)
config.BOT_ADMIN_ID = 0
config.BOT_WATCH_IDS = set()
config.DATA_DIR = Path(tempfile.mkdtemp(prefix="kontakt_bot_test_"))
config.DB_PATH = config.DATA_DIR / "contacts.db"

import ai  # noqa: E402
import db  # noqa: E402
import names  # noqa: E402
import reports  # noqa: E402
import bot  # noqa: E402
import desktop  # noqa: E402
import renderctl  # noqa: E402
from docx import Document  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from telegram.error import RetryAfter  # noqa: E402
from telegram.ext import ApplicationHandlerStop  # noqa: E402

logging.getLogger("kontakt_bot").setLevel(logging.WARNING)

PASSED: list[str] = []


# --------------------------------------------------------------------------
# Yordamchilar
# --------------------------------------------------------------------------

@contextmanager
def patch(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


def fresh_db() -> None:
    db.init_db()
    with db._connect() as con:
        con.execute("DELETE FROM contacts")
        con.execute("DELETE FROM settings")
        con.execute("DELETE FROM access")
        con.execute("DELETE FROM phone_aliases")


def make_rows(n: int, day: str = "2026-12-25") -> list[dict]:
    rows = []
    for i in range(1, n + 1):
        rows.append({
            "id": i,
            "user_id": 42,
            "phone": f"+9989000{i:05d}",
            "original_name": f"Asl Ism {i}",
            "username": f"user_{i}",
            "funny_name": None,
            "contact_user_id": 1000 + i,
            "day": day,
            "created_at": f"{day} {8 + (i % 10):02d}:{(i * 7) % 60:02d}:00",
        })
    return rows


class FakeUser:
    def __init__(self, uid: int = 42, first_name: str = "Test"):
        self.id = uid
        self.first_name = first_name
        self.full_name = first_name
        self.username = "tester"


class FakeMessage:
    def __init__(self, text: str | None = None, contact=None,
                 chat_id: int = 500, message_id: int = 1):
        self.text = text
        self.contact = contact
        self.chat_id = chat_id
        self.message_id = message_id
        self.replies: list[tuple[str, dict]] = []
        self.contacts_sent: list[dict] = []
        self.documents_sent: list[dict] = []
        self.markup_edits: list = []
        self.contact_error: Exception | None = None

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))
        return self

    async def reply_contact(self, **kwargs):
        if self.contact_error is not None:
            raise self.contact_error
        self.contacts_sent.append(kwargs)
        return self

    async def reply_document(self, document=None, **kwargs):
        raw = getattr(document, "input_file_content", b"")
        self.documents_sent.append({
            "data": raw,
            "filename": getattr(document, "filename", None),
            **kwargs,
        })
        return self


class FakeBot:
    def __init__(self):
        self.chats = {111: SimpleNamespace(username="ali_uz")}
        self.sent_messages: list[dict] = []
        self.sent_documents: list[dict] = []
        self.sent_contacts: list[dict] = []

    async def get_chat(self, uid):
        if uid in self.chats:
            return self.chats[uid]
        raise RuntimeError("chat not found")

    async def send_chat_action(self, **kwargs):
        return True

    async def send_message(self, **kwargs):
        self.sent_messages.append(kwargs)
        return SimpleNamespace(message_id=900, chat_id=kwargs.get("chat_id"))

    async def send_contact(self, **kwargs):
        self.sent_contacts.append(kwargs)
        return SimpleNamespace(message_id=902, chat_id=kwargs.get("chat_id"))

    async def send_document(self, **kwargs):
        doc = kwargs.get("document")
        self.sent_documents.append({
            "data": getattr(doc, "input_file_content", b""),
            "filename": getattr(doc, "filename", None),
            **{k: v for k, v in kwargs.items() if k != "document"},
        })
        return SimpleNamespace(message_id=901)


class FakeContext:
    def __init__(self, bot_obj=None):
        self.bot = bot_obj or FakeBot()


class FakeUpdate:
    def __init__(self, message=None, user=None, callback_query=None, update_id: int = 1):
        self.effective_message = message
        self.message = message
        self.effective_user = user or FakeUser()
        self.effective_chat = SimpleNamespace(id=getattr(message, "chat_id", 500))
        self.callback_query = callback_query
        self.update_id = update_id


class FakeCallbackQuery:
    def __init__(self, data: str, message: FakeMessage, user=None):
        self.data = data
        self.message = message
        self.from_user = user or FakeUser()
        self.answers: list[tuple] = []
        self.markup_edits: list = []
        self.edited_texts: list[tuple] = []

    async def answer(self, text=None, show_alert: bool = False):
        self.answers.append((text, show_alert))

    async def edit_message_reply_markup(self, reply_markup=None):
        self.markup_edits.append(reply_markup)

    async def edit_message_text(self, text=None, **kwargs):
        self.edited_texts.append((text, kwargs))
        return self.message


# --------------------------------------------------------------------------
# Testlar
# --------------------------------------------------------------------------

def test_time_logic():
    tz = config.TZ
    f = lambda h, m, d=25: datetime(2026, 12, d, h, m, tzinfo=tz)  # noqa: E731
    assert bot.is_sleep_time(f(19, 29), "19:30", "08:30") is False
    assert bot.is_sleep_time(f(19, 30), "19:30", "08:30") is True
    assert bot.is_sleep_time(f(23, 59), "19:30", "08:30") is True
    assert bot.is_sleep_time(f(0, 0, 26), "19:30", "08:30") is True
    assert bot.is_sleep_time(f(8, 29, 26), "19:30", "08:30") is True
    assert bot.is_sleep_time(f(8, 30, 26), "19:30", "08:30") is False
    assert bot.is_sleep_time(f(12, 0), "19:30", "08:30") is False
    # Oddiy (kun ichidagi) oraliq
    assert bot.is_sleep_time(f(8, 59), "09:00", "17:00") is False
    assert bot.is_sleep_time(f(9, 0), "09:00", "17:00") is True
    assert bot.is_sleep_time(f(16, 59), "09:00", "17:00") is True
    assert bot.is_sleep_time(f(17, 0), "09:00", "17:00") is False
    assert bot.is_sleep_time(f(12, 0), "10:00", "10:00") is False


async def test_sleep_gate():
    async def gate(dt, enabled=True):
        with patch(config, "SLEEP_ENABLED", enabled), \
             patch(config, "now_local", lambda: dt):
            upd = FakeUpdate(message=FakeMessage(text="salom"))
            try:
                await bot.sleep_gate(upd, FakeContext())
                return False
            except ApplicationHandlerStop:
                return True

    tz = config.TZ
    assert await gate(datetime(2026, 12, 25, 19, 30, tzinfo=tz)) is True
    assert await gate(datetime(2026, 12, 26, 8, 29, tzinfo=tz)) is True
    assert await gate(datetime(2026, 12, 26, 8, 30, tzinfo=tz)) is False
    assert await gate(datetime(2026, 12, 25, 20, 0, tzinfo=tz), enabled=False) is False


def test_phone_helpers():
    assert bot.normalize_phone("+998 90 123 45 67") == "+998901234567"
    assert bot.normalize_phone("998901234567") == "+998901234567"
    assert bot.normalize_phone("901234567") == "+998901234567"
    assert bot.normalize_phone("00 998 90 123 45 67") == "+998901234567"
    assert bot.normalize_phone("8 90 123 45 67") == "+998901234567"
    assert bot.normalize_phone("8 (93) 311-95-14") == "+998933119514"
    assert bot.normalize_phone("") == ""
    assert bot.normalize_phone("abc") == ""

    assert bot.is_phone_text("+998 90 123 45 67") is True
    assert bot.is_phone_text("90-123-45-67") is True
    assert bot.is_phone_text("(90) 123 45 67") is True
    assert bot.is_phone_text("Salom 1234567") is False
    assert bot.is_phone_text("12345") is False
    assert bot.is_phone_text("call me +998901234567") is False
    assert bot.is_phone_text("") is False

    assert bot.phone_profile_url("+998901234567") == "https://t.me/+998901234567?profile"
    assert bot.phone_profile_url("12345") is None
    kb = bot.phone_buttons("+998901234567")
    assert len(kb.inline_keyboard) == 1 and len(kb.inline_keyboard[0]) == 1
    assert kb.inline_keyboard[0][0].text == "👤 Lichkasini ochish"
    assert kb.inline_keyboard[0][0].url == "https://t.me/+998901234567?profile"
    kb2 = bot.phone_buttons("+998901234567", "ali_uz")
    assert kb2.inline_keyboard[0][0].url == "https://t.me/ali_uz"
    assert kb2.inline_keyboard[0][0].text == "👤 Lichkasini ochish"

    # Kontakt kartasidagi ism qoidasi
    assert bot.contact_card_name("+998901234567", "Ali Valiyev", None, "ali_uz") == "Ali Valiyev"
    assert bot.contact_card_name("+998901234567", "Noma'lum", "Tarvuzquloq", None) == "Tarvuzquloq"
    assert bot.contact_card_name("+998901234567", "Vali Karimov", "Tarvuzquloq", None) == "Tarvuzquloq"
    assert bot.contact_card_name("+998901234567", "", None, "ali_uz") == "@ali_uz"
    assert bot.contact_card_name("+998901234567") == "+998901234567"
    assert bot.contact_card_name("+998901234567", "  Oqila   Karimova ", None, "ali_uz") == "Oqila Karimova"


def test_funny_names():
    used: set[str] = set()
    for _ in range(150):
        name = names.generate(used)
        assert name and name not in used and len(name) <= 40
        used.add(name)
    assert names.sanitize_ai_name('"Tarvuzjon"') == "Tarvuzjon"
    assert names.sanitize_ai_name("Taxallus: Qovunboy") == "Qovunboy"
    assert names.sanitize_ai_name("  \n  Mushukbek  \n ikkinchi qator") == "Mushukbek"
    assert names.sanitize_ai_name("") is None
    assert names.sanitize_ai_name("😀😀") is None
    assert names.sanitize_ai_name("a" * 100) is None
    assert names.sanitize_ai_name("a" * 40) == "a" * 32
    assert names.emoji_for("Tarvuzquloq") == "🍉"
    assert names.emoji_for("Noma'lum") == "😄"


def test_detect_export_request():
    assert bot.detect_export_request("Excel") == "xlsx"
    assert bot.detect_export_request("excel qilib ber!") == "xlsx"
    assert bot.detect_export_request("Word") == "docx"
    assert bot.detect_export_request("vord fayl") == "docx"
    assert bot.detect_export_request("PDF") == "pdf"
    assert bot.detect_export_request("pdf qilib tashlab ber") == "pdf"
    assert bot.detect_export_request("hujjat") == "pick"
    assert bot.detect_export_request("menga hujjat kerak") == "pick"
    assert bot.detect_export_request("fayl qilib ber") == "pick"
    assert bot.detect_export_request("Excel nima?") is None
    assert bot.detect_export_request("salom") is None
    assert bot.detect_export_request("") is None


def test_split_text():
    text = "\n".join(f"{i}-qator: " + "x" * 80 for i in range(200))
    parts = bot.split_text(text, 1000)
    assert len(parts) >= 10
    assert all(len(p) <= 1000 for p in parts)
    joined = "".join(parts).replace(" ", "").replace("\n", "")
    assert joined == text.replace(" ", "").replace("\n", "")
    assert bot.split_text("qisqa") == ["qisqa"]
    assert bot.split_text("   ") == []


async def test_contact_with_username():
    fresh_db()
    contact = SimpleNamespace(
        phone_number="+998 90 111 22 33", first_name="Ali", last_name="Valiyev",
        user_id=111, vcard=None,
    )
    msg = FakeMessage(contact=contact)
    ctx = FakeContext()
    await bot.on_contact(FakeUpdate(message=msg), ctx)

    assert len(msg.replies) == 1
    text, kwargs = msg.replies[0]
    assert "@ali_uz" in text and "+998901112233" in text and "saqlandi" in text
    assert "Lichkasi" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].url == "https://t.me/ali_uz"
    # Tugmadan keyin kontakt kartasi ham yuboriladi (asl ism bilan, «XABAR» / «QO'SHISH»)
    assert len(msg.contacts_sent) == 1
    assert msg.contacts_sent[0] == {
        "phone_number": "+998901112233", "first_name": "Ali Valiyev",
    }

    day = config.now_local().strftime("%Y-%m-%d")
    rows = db.get_contacts_for_day(42, day)
    assert len(rows) == 1
    row = rows[0]
    assert row["username"] == "ali_uz"
    assert row["funny_name"] is None
    assert row["phone"] == "+998901112233"
    assert row["original_name"] == "Ali Valiyev"


async def test_contact_without_username():
    fresh_db()
    contact = SimpleNamespace(
        phone_number="+998 90 222 33 44", first_name="Vali", last_name="Karimov",
        user_id=222, vcard=None,
    )
    msg = FakeMessage(contact=contact)
    ctx = FakeContext()
    await bot.on_contact(FakeUpdate(message=msg, user=FakeUser(uid=43)), ctx)

    assert len(msg.replies) == 1
    text, kwargs = msg.replies[0]
    assert "kulgili nom" in text and "username topilmadi" not in text
    assert "Vali Karimov" not in text and "Asl ismi" not in text
    assert "Telegram ochilmagan" in text and "не найден" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert len(buttons) == 1 and len(buttons[0]) == 1
    assert buttons[0][0].text == "👤 Lichkasini ochish"
    assert buttons[0][0].url == "https://t.me/+998902223344?profile"
    assert len(msg.contacts_sent) == 1
    card = msg.contacts_sent[0]
    assert card["phone_number"] == "+998902223344"
    assert "last_name" not in card

    day = config.now_local().strftime("%Y-%m-%d")
    rows = db.get_contacts_for_day(43, day)
    assert len(rows) == 1
    row = rows[0]
    assert row["username"] is None
    assert row["funny_name"] and row["funny_name"] == card["first_name"]
    assert row["original_name"] == "Vali Karimov"
    assert row["funny_name"] in text

    # Xuddi shu kontaktni qayta yuborish - nom o'zgarmaydi, dublikat yaratilmaydi
    msg2 = FakeMessage(contact=contact)
    await bot.on_contact(FakeUpdate(message=msg2, user=FakeUser(uid=43)), FakeContext())
    rows2 = db.get_contacts_for_day(43, day)
    assert len(rows2) == 1
    assert rows2[0]["funny_name"] == row["funny_name"]
    assert msg2.contacts_sent[0]["first_name"] == row["funny_name"]


async def test_phone_text_lookup():
    fresh_db()
    ctx = FakeContext()
    fixed = datetime(2026, 12, 25, 14, 5, 0, tzinfo=config.TZ)
    day = "2026-12-25"
    lookups: dict[str, tuple[str, str]] = {}

    async def fake_lookup(phone):
        return lookups.get(phone, ("", ""))

    # 0) t.me/+raqam sahifasini o'qish: umumiy sahifa va profil sahifasi
    generic_html = (
        '<div class="tgme_page"><i class="tgme_icon_group"></i>'
        '<div class="tgme_page_title">Chat with <strong>+998 90 123 45 67</strong></div>'
        '<div class="tgme_page_action"><a class="tgme_action_button_new" '
        'href="tg://resolve?phone=998901234567">Open Chat</a></div></div>'
    )
    assert bot.parse_tg_phone_page(generic_html) == ("", "")
    user_html = (
        '<div class="tgme_page"><div class="tgme_page_title">'
        '<span dir="auto">Ali Valiyev</span></div>'
        '<div class="tgme_page_extra">@ali_tg</div>'
        '<div class="tgme_page_action"><a class="tgme_action_button_new" '
        'href="tg://resolve?domain=ali_tg">View in Telegram</a></div></div>'
    )
    assert bot.parse_tg_phone_page(user_html) == ("Ali Valiyev", "ali_tg")
    name_only_html = '<div class="tgme_page"><div class="tgme_page_title">Vali Karimov ✔</div></div>'
    assert bot.parse_tg_phone_page(name_only_html) == ("Vali Karimov", "")
    assert bot.parse_tg_phone_page("") == ("", "")

    with patch(config, "now_local", lambda: fixed), \
         patch(bot, "lookup_telegram_by_phone", fake_lookup):
        # 1) Notanish raqam: hisobotga VAQTI BILAN SAQLANADI, tugma bitta va
        #    tugmadan keyin kontakt kartasi ham yuboriladi
        msg = FakeMessage(text="+998 90 555 44 33")
        await bot.on_phone_text(FakeUpdate(message=msg, user=FakeUser(uid=45)), ctx)
        assert msg.contacts_sent == [{
            "phone_number": "+998905554433", "first_name": "+998905554433",
        }]
        rows = db.get_contacts_for_day(45, day)
        assert len(rows) == 1
        row = rows[0]
        assert row["phone"] == "+998905554433"
        assert row["username"] is None
        assert row["funny_name"] is None
        assert row["original_name"] == ""
        assert row["created_at"] == "2026-12-25 14:05:00"
        text, kwargs = msg.replies[0]
        assert "+998905554433" in text
        assert "hisobotga" in text and "14:05" in text
        assert "qo'shilmadi" not in text
        assert "Telegram ochilmagan" in text and "ro'yxatdan o'tmagan" in text
        assert "не найден" in text and "+998905554433" in text
        buttons = kwargs["reply_markup"].inline_keyboard
        urls = [b.url for row_ in buttons for b in row_]
        assert urls == ["https://t.me/+998905554433?profile"]
        assert all(b.text == "👤 Lichkasini ochish" for row_ in buttons for b in row_)
        assert kwargs.get("parse_mode") == "HTML"
        # Chat hisobotida raqam sarlavha bo'lib, vaqti bilan chiqadi (Noma'lum emas)
        rep = "\n".join(reports.build_report(rows, day))
        assert "+998905554433" in rep and "14:05" in rep
        assert "Noma'lum" not in rep and "Asl ismi" not in rep
        # Faylda Nomi ustunida raqam turadi
        assert reports.export_name(row) == "+998905554433"

        # 2) Ilgari kontakt kartasi orqali ma'lum bo'lgan raqam qayta yozilsa —
        #    Telegram ismi va username qo'shiladi, hisobotga saqlanadi
        db.save_contact(
            45, "+998907654321", "Oqila Karimova", "ali_uz", None,
            111, "2026-12-24", "2026-12-24 10:00:00",
        )
        msg2 = FakeMessage(text="+998 90 765 43 21")
        await bot.on_phone_text(FakeUpdate(message=msg2, user=FakeUser(uid=45)), ctx)
        rows2 = db.get_contacts_for_day(45, day)
        assert len(rows2) == 2
        row2 = [r for r in rows2 if r["phone"] == "+998907654321"][0]
        assert row2["original_name"] == "Oqila Karimova"
        assert row2["username"] == "ali_uz"
        assert row2["funny_name"] is None
        assert row2["created_at"] == "2026-12-25 14:05:00"
        text2, kwargs2 = msg2.replies[0]
        assert "Oqila Karimova" in text2 and "@ali_uz" in text2 and "+998907654321" in text2
        assert "hisobotga" in text2
        assert text2.index("Oqila Karimova") < text2.index("+998907654321")
        urls2 = [b.url for row_ in kwargs2["reply_markup"].inline_keyboard for b in row_]
        assert urls2 == ["https://t.me/ali_uz"]
        assert msg2.contacts_sent == [{
            "phone_number": "+998907654321", "first_name": "Oqila Karimova",
        }]
        rep2 = "\n".join(reports.build_report(rows2, day))
        assert "Oqila Karimova" in rep2 and "@ali_uz" in rep2 and "14:05" in rep2
        assert reports.export_name(row2) == "Oqila Karimova"

        # 3) Boshqa foydalanuvchining kontaktlari ko'rinmaydi, raqam esa saqlanadi
        msg3 = FakeMessage(text="+998 90 765 43 21")
        await bot.on_phone_text(FakeUpdate(message=msg3, user=FakeUser(uid=46)), ctx)
        text3, _ = msg3.replies[0]
        assert "@ali_uz" not in text3 and "aniqlanmadi" in text3
        assert msg3.contacts_sent == [{
            "phone_number": "+998907654321", "first_name": "+998907654321",
        }]
        rows3 = db.get_contacts_for_day(46, day)
        assert len(rows3) == 1 and rows3[0]["username"] is None
        rep3 = "\n".join(reports.build_report(rows3, day))
        assert "+998907654321" in rep3 and "ali_uz" not in rep3

        # 4) t.me sahifasidan topilgan ism/username ham yoziladi
        lookups["+998901112233"] = ("Ali Valiyev", "ali_tg")
        msg5 = FakeMessage(text="+998 90 111 22 33")
        await bot.on_phone_text(FakeUpdate(message=msg5, user=FakeUser(uid=47)), ctx)
        row5 = db.get_contacts_for_day(47, day)[0]
        assert row5["original_name"] == "Ali Valiyev"
        assert row5["username"] == "ali_tg"
        assert row5["funny_name"] is None
        text5, kwargs5 = msg5.replies[0]
        assert "Ali Valiyev" in text5 and "@ali_tg" in text5
        assert text5.index("Ali Valiyev") < text5.index("+998901112233")
        urls5 = [b.url for row_ in kwargs5["reply_markup"].inline_keyboard for b in row_]
        assert urls5 == ["https://t.me/ali_tg"]
        assert msg5.contacts_sent == [{
            "phone_number": "+998901112233", "first_name": "Ali Valiyev",
        }]
        rep5 = "\n".join(reports.build_report([row5], day))
        assert "Ali Valiyev" in rep5 and "@ali_tg" in rep5 and "14:05" in rep5
        assert reports.export_name(row5) == "Ali Valiyev"

        # 5) Xuddi shu raqam 2-marta yuborilsa — matn ko'rinishida ogohlantirish,
        #    hisobotga qayta qo'shilmaydi, avvalgi vaqt saqlanadi
        fixed_later = datetime(2026, 12, 25, 15, 30, 0, tzinfo=config.TZ)
        with patch(config, "now_local", lambda: fixed_later):
            msg6 = FakeMessage(text="+998 90 111 22 33")
            await bot.on_phone_text(FakeUpdate(message=msg6, user=FakeUser(uid=47)), ctx)
        rows6 = db.get_contacts_for_day(47, day)
        assert len(rows6) == 1 and rows6[0]["created_at"] == "2026-12-25 14:05:00"
        text6, kwargs6 = msg6.replies[0]
        assert "OGOHLANTIRISH" in text6 and "allaqachon yuborilgan" in text6
        assert "+998901112233" in text6 and "14:05" in text6
        assert "qayta qo'shilmadi" in text6 and "15:30" not in text6
        assert "Ali Valiyev" in text6 and "@ali_tg" in text6
        urls6 = [b.url for row_ in kwargs6["reply_markup"].inline_keyboard for b in row_]
        assert urls6 == ["https://t.me/ali_tg"]
        assert msg6.contacts_sent == [{
            "phone_number": "+998901112233", "first_name": "Ali Valiyev",
        }]

        # 5b) Avval kontakt kartasi (kulgili nom bilan), keyin shu raqam matn sifatida:
        #     kulgili nom va contact_user_id saqlanadi, t.me'dan topilgan username qo'shiladi,
        #     oldingi kunda yuborilgani haqida matn eslatma beriladi
        db.save_contact(
            48, "+998909998877", "Vali Karimov", None, "Tarvuzquloq", 555,
            "2026-12-24", "2026-12-24 11:00:00",
        )
        lookups["+998909998877"] = ("Vali Karimov", "vali_tg")
        msg7 = FakeMessage(text="+998 90 999 88 77")
        await bot.on_phone_text(FakeUpdate(message=msg7, user=FakeUser(uid=48)), ctx)
        row7 = db.get_contact_for_day(48, "+998909998877", day)
        assert row7["funny_name"] == "Tarvuzquloq"
        assert row7["username"] == "vali_tg"
        assert row7["original_name"] == "Vali Karimov"
        assert row7["contact_user_id"] == 555
        text7, kwargs7 = msg7.replies[0]
        assert "Vali Karimov" in text7 and "@vali_tg" in text7
        assert "Tarvuzquloq" not in text7
        assert "avval ham yuborilgan" in text7 and "2026-12-24 11:00" in text7
        urls7 = [b.url for row_ in kwargs7["reply_markup"].inline_keyboard for b in row_]
        assert urls7 == ["https://t.me/vali_tg"]
        assert msg7.contacts_sent == [{
            "phone_number": "+998909998877", "first_name": "Vali Karimov",
        }]
        rep7 = "\n".join(reports.build_report([row7], day))
        assert "Tarvuzquloq" in rep7 and "Vali Karimov" not in rep7
        assert "@vali_tg" in rep7 and "Lichkasi: yo'q" not in rep7
        assert reports.export_name(row7) == "Vali Karimov (Tarvuzquloq)"

        # 6) To'liq bo'lmagan raqam — saqlanmaydi
        msg4 = FakeMessage(text="1234567")
        await bot.on_phone_text(FakeUpdate(message=msg4, user=FakeUser(uid=45)), ctx)
        assert "o'qib bo'lmadi" in msg4.replies[0][0]
        assert msg4.contacts_sent == []
        assert len(db.get_contacts_for_day(45, day)) == 2


async def test_phone_alias():
    fresh_db()
    admin_id = 6287868434
    phone = "+998873920179"
    username = "ss04021991ss"
    fixed = datetime(2026, 12, 25, 16, 20, 0, tzinfo=config.TZ)
    day = "2026-12-25"
    ctx = FakeContext()

    async def no_lookup(_phone):
        return ("", "")

    # 1) Admin bo'lmagan foydalanuvchi /alias qila olmaydi
    with patch(config, "BOT_ADMIN_ID", admin_id), patch(config, "BOT_OWNER_ID", 0):
        ctx.args = [phone, username]
        m_non = FakeMessage(text=f"/alias {phone} @{username}")
        await bot.cmd_alias(FakeUpdate(message=m_non, user=FakeUser(uid=45)), ctx)
        assert "faqat bot admini" in m_non.replies[0][0]
        assert db.get_phone_alias(phone) is None

        # 2) Admin noto'g'ri username bilan yuborsa — saqlanmaydi
        ctx.args = [phone, "@not valid!"]
        m_bad = FakeMessage(text="/alias")
        await bot.cmd_alias(FakeUpdate(message=m_bad, user=FakeUser(uid=admin_id)), ctx)
        assert "Noto'g'ri format" in m_bad.replies[0][0]
        assert db.get_phone_alias(phone) is None

        # Eski username'siz kontakt (masalan, 3-hisobda saqlangan raqam)
        db.save_contact(77, phone, "", None, None, None, day, f"{day} 16:05:31")

        # 3) Admin /alias bilan biriktiradi — mavjud kontakt ham yangilanadi
        ctx.args = ["+998 87 392 01 79", f"@{username}"]
        m_ok = FakeMessage(text="/alias")
        await bot.cmd_alias(FakeUpdate(message=m_ok, user=FakeUser(uid=admin_id)), ctx)
        ok_text = m_ok.replies[0][0]
        assert "biriktirildi" in ok_text and phone in ok_text and f"@{username}" in ok_text
        assert "1 ta kontakt" in ok_text
        assert db.get_phone_alias(phone)["username"] == username
        assert db.get_contact_for_day(77, phone, day)["username"] == username

        # 4) Xuddi shu raqam bugun qayta yozilsa: ogohlantirish, username, to'g'ri
        #    tugma va kontakt kartasi @username bilan
        with patch(config, "now_local", lambda: fixed), \
             patch(bot, "lookup_telegram_by_phone", no_lookup), \
             patch(ai, "enabled", lambda: False):
            msg = FakeMessage(text="+998 87 392 01 79", chat_id=78)
            await bot.on_phone_text(FakeUpdate(message=msg, user=FakeUser(uid=77)), ctx)
        assert len(msg.replies) == 1
        text, kwargs = msg.replies[0]
        assert "OGOHLANTIRISH" in text and f"@{username}" in text and "16:05" in text
        assert kwargs["reply_markup"].inline_keyboard[0][0].url == f"https://t.me/{username}"
        assert msg.contacts_sent == [{"phone_number": phone, "first_name": f"@{username}"}]
        rows = db.get_contacts_for_day(77, day)
        assert len(rows) == 1 and rows[0]["username"] == username

        # 5) Boshqa hisob raqamni yangi matn sifatida yuborsa ham alias ishlaydi
        with patch(config, "now_local", lambda: fixed), \
             patch(bot, "lookup_telegram_by_phone", no_lookup), \
             patch(ai, "enabled", lambda: False):
            msg2 = FakeMessage(text=phone, chat_id=79)
            await bot.on_phone_text(FakeUpdate(message=msg2, user=FakeUser(uid=79)), ctx)
        text2, kwargs2 = msg2.replies[0]
        assert f"@{username}" in text2 and "aniqlanmadi" not in text2
        assert kwargs2["reply_markup"].inline_keyboard[0][0].url == f"https://t.me/{username}"
        assert msg2.contacts_sent == [{"phone_number": phone, "first_name": f"@{username}"}]
        assert db.get_contact_for_day(79, phone, day)["username"] == username

        # 6) Kontakt kartasi orqali username'siz kelsa ham alias qo'llanadi
        contact = SimpleNamespace(
            phone_number="+998 87 392 01 79", first_name="", last_name="",
            user_id=None, vcard=None,
        )
        msg3 = FakeMessage(contact=contact, chat_id=80)
        with patch(config, "now_local", lambda: fixed), patch(ai, "enabled", lambda: False):
            await bot.on_contact(FakeUpdate(message=msg3, user=FakeUser(uid=80)), ctx)
        text3, kwargs3 = msg3.replies[0]
        assert f"@{username}" in text3 and "kulgili nom" not in text3
        assert kwargs3["reply_markup"].inline_keyboard[0][0].url == f"https://t.me/{username}"
        assert msg3.contacts_sent == [{"phone_number": phone, "first_name": f"@{username}"}]
        assert db.get_contact_for_day(80, phone, day)["username"] == username

        # 7) Alias bulutli zaxira eksport/importida saqlanadi
        data = db.export_all()
        assert data["version"] == 3
        assert data["phone_aliases"] == [{
            "phone": phone, "username": username,
            "updated_at": data["phone_aliases"][0]["updated_at"],
        }]
        fresh_db()
        assert db.get_phone_alias(phone) is None
        db.import_all(data)
        assert db.get_phone_alias(phone)["username"] == username
        assert db.get_contact_for_day(77, phone, day)["username"] == username

        # 8) /alias ro'yxati mavjud biriktirishni ko'rsatadi
        ctx.args = []
        m_list = FakeMessage(text="/alias")
        await bot.cmd_alias(FakeUpdate(message=m_list, user=FakeUser(uid=admin_id)), ctx)
        list_text = m_list.replies[0][0]
        assert phone in list_text and f"@{username}" in list_text


async def test_resolve_username_vcard():
    bot_obj = FakeBot()

    class Contact:
        user_id = 333
        vcard = "BEGIN:VCARD\nVERSION:3.0\nFN:Test\nX-TELEGRAM-USERNAME:@vcard_user\nEND:VCARD"

    assert await bot.resolve_username(bot_obj, Contact()) == "vcard_user"

    class Contact2:
        user_id = 999
        vcard = "BEGIN:VCARD\nFN:Test\nURL:https://t.me/link_user\nEND:VCARD"

    assert await bot.resolve_username(bot_obj, Contact2()) == "link_user"

    class Contact3:
        user_id = 999
        vcard = "BEGIN:VCARD\nFN:Test\nEND:VCARD"

    assert await bot.resolve_username(bot_obj, Contact3()) == ""


async def test_report_and_callbacks():
    fresh_db()

    # 0) Faylda ism formati: Telegram ismi (kulgili nom) yoki username
    assert reports.export_name({
        "original_name": "Vali Karimov", "funny_name": "Tarvuzquloq", "username": None,
    }) == "Vali Karimov (Tarvuzquloq)"
    assert reports.export_name({
        "original_name": "Ali Valiyev", "funny_name": None, "username": "ali_uz",
    }) == "Ali Valiyev"
    assert reports.export_name({
        "original_name": "Noma'lum", "funny_name": "Tarvuzquloq", "username": None,
    }) == "Tarvuzquloq"
    assert reports.export_name({
        "original_name": "", "funny_name": None, "username": "ali_uz",
    }) == "@ali_uz"
    assert reports.export_name({
        "original_name": "", "funny_name": None, "username": None,
        "phone": "+998901112233",
    }) == "+998901112233"
    assert reports.export_name({
        "original_name": "Noma'lum", "funny_name": None, "username": "ali_tg",
        "phone": "+998901112233",
    }) == "@ali_tg"

    # Bir xil kunda ikki kontakt: biri kulgili nomli, biri username'li
    db.save_contact(
        42, "+998901234567", 'Ali <Valiyev> & "Co"', None, "Tarvuzquloq",
        None, "2026-12-25", "2026-12-25 09:05:00",
    )
    db.save_contact(
        42, "+998907654321", 'Oqila <Karimova> & "Co"', "ali_uz", None,
        111, "2026-12-25", "2026-12-25 14:25:00",
    )
    fixed = datetime(2026, 12, 25, 15, 0, 0, tzinfo=config.TZ)
    ctx = FakeContext()

    with patch(config, "now_local", lambda: fixed):
        # 1) Hisobot tugmasi
        msg = FakeMessage(text="📊 Hisobot")
        upd = FakeUpdate(message=msg, user=FakeUser(uid=42))
        await bot.on_text(upd, ctx)
        assert len(msg.replies) == 1
        text, kwargs = msg.replies[0]
        assert kwargs.get("parse_mode") == "HTML"
        assert "BUGUNGI KONTAKTLAR HISOBOTI" in text
        assert "25-dekabr 2026, Juma" in text
        assert "Jami: <b>2 ta kontakt</b>" in text
        # Chat hisobotida kulgili nomli kontakt FAQAT kulgili nomi bilan (asl ismsiz)
        assert "Tarvuzquloq" in text and "09:05" in text
        assert "Vali" not in text and "Asl ismi" not in text
        assert "Oqila &lt;Karimova&gt; &amp; &quot;Co&quot;" in text
        assert "14:25" in text and "@ali_uz" in text
        assert "<Karimova>" not in text
        assert "Fayl ko'rinishida" in text
        kb = kwargs["reply_markup"].inline_keyboard
        assert kb[0][0].callback_data == "exp:xlsx:2026-12-25"
        assert kb[0][1].callback_data == "exp:docx:2026-12-25"
        assert kb[0][2].callback_data == "exp:pdf:2026-12-25"
        assert kb[1][0].callback_data == "help"

        # 2) Fayl eksport tugmalari
        for fmt in ("xlsx", "docx", "pdf"):
            cb_msg = FakeMessage(chat_id=500, message_id=77)
            q = FakeCallbackQuery(f"exp:{fmt}:2026-12-25", cb_msg, FakeUser(uid=42))
            cb_upd = FakeUpdate(message=cb_msg, user=FakeUser(uid=42), callback_query=q)
            await bot.on_export_callback(cb_upd, ctx)
            assert q.answers[0][0] == "⏳ Fayl tayyorlanmoqda...", q.answers
            assert len(cb_msg.documents_sent) == 1
            doc = cb_msg.documents_sent[0]
            assert doc["filename"] == f"kontaktlar_2026-12-25.{fmt}"
            assert "Jami: <b>2 ta</b>" in doc["caption"]
            data = doc["data"]
            if fmt == "xlsx":
                wb = load_workbook(io.BytesIO(data))
                ws = wb.active
                flat = " | ".join(
                    str(c.value) for row in ws.iter_rows() for c in row if c.value is not None
                )
                # Faylda: Telegram ismi (qavs ichida kulgili nom) yoki username
                assert 'Ali <Valiyev> & "Co" (Tarvuzquloq)' in flat
                assert 'Oqila <Karimova> & "Co"' in flat
                assert "@ali_uz" in flat and "09:05" in flat and "14:25" in flat
                assert "Asl ismi" not in flat
                assert ws.max_row == 6  # 4 sarlavha qatori + 2 kontakt
                assert ws.max_column == 5
            elif fmt == "docx":
                d = Document(io.BytesIO(data))
                table = d.tables[0]
                assert len(table.rows) == 3
                cells = " | ".join(c.text for row in table.rows for c in row.cells)
                assert 'Ali <Valiyev> & "Co" (Tarvuzquloq)' in cells
                assert 'Oqila <Karimova> & "Co"' in cells
                assert "@ali_uz" in cells and "09:05" in cells
                assert "Asl ismi" not in cells
            else:
                assert data.startswith(b"%PDF")
                assert data.rstrip().endswith(b"%%EOF")
                assert len(data) > 3000

        # 3) Kontakt yo'q kunda eksport
        cb_msg = FakeMessage(chat_id=500, message_id=78)
        q = FakeCallbackQuery("exp:xlsx:2026-12-24", cb_msg, FakeUser(uid=42))
        await bot.on_export_callback(
            FakeUpdate(message=cb_msg, user=FakeUser(uid=42), callback_query=q), ctx
        )
        assert q.answers == [("📭 Bu kunda kontakt topilmadi.", True)]
        assert cb_msg.documents_sent == []

        # 4) Hisobot xabaridagi «Yordam» tugmasi
        cb_msg = FakeMessage(chat_id=500, message_id=79)
        q = FakeCallbackQuery("help", cb_msg, FakeUser(uid=42))
        with patch(config, "SLEEP_ENABLED", True), \
             patch(ai, "enabled", lambda: False):
            await bot.on_help_callback(
                FakeUpdate(message=cb_msg, user=FakeUser(uid=42), callback_query=q), ctx
            )
        assert q.answers == [(None, False)]
        help_text, help_kw = cb_msg.replies[0]
        assert "YORDAM" in help_text and "19:30 – 08:30" in help_text
        assert "sozlanmagan" in help_text
        assert help_kw.get("parse_mode") == "HTML"

        # 5) Matn orqali fayl so'rash
        msg_x = FakeMessage(text="excel")
        await bot.on_text(FakeUpdate(message=msg_x, user=FakeUser(uid=42)), ctx)
        assert len(msg_x.documents_sent) == 1
        assert msg_x.documents_sent[0]["filename"] == "kontaktlar_2026-12-25.xlsx"

        msg_p = FakeMessage(text="pdf qilib ber")
        await bot.on_text(FakeUpdate(message=msg_p, user=FakeUser(uid=42)), ctx)
        assert len(msg_p.documents_sent) == 1
        assert msg_p.documents_sent[0]["filename"] == "kontaktlar_2026-12-25.pdf"

        msg_h = FakeMessage(text="menga hujjat kerak")
        await bot.on_text(FakeUpdate(message=msg_h, user=FakeUser(uid=42)), ctx)
        assert msg_h.documents_sent == []
        picker_text, picker_kw = msg_h.replies[0]
        assert "Qaysi formatda" in picker_text
        picker_kb = picker_kw["reply_markup"].inline_keyboard
        assert [b.callback_data for b in picker_kb[0]] == [
            "exp:xlsx:2026-12-25", "exp:docx:2026-12-25", "exp:pdf:2026-12-25",
        ]

        # 6) Kontakt yo'q paytda hisobot va eksport so'rovi
        msg_empty = FakeMessage(text="📊 Hisobot")
        await bot.on_text(FakeUpdate(message=msg_empty, user=FakeUser(uid=99)), ctx)
        assert "Bugun hali kontakt saqlanmagan" in msg_empty.replies[0][0]

        msg_empty2 = FakeMessage(text="pdf")
        await bot.on_text(FakeUpdate(message=msg_empty2, user=FakeUser(uid=99)), ctx)
        assert msg_empty2.documents_sent == []
        assert "fayl yaratib bo'lmaydi" in msg_empty2.replies[0][0]


def test_report_chunking_and_exports():
    rows = make_rows(130)
    chunks = reports.build_report(rows, "2026-12-25")
    assert len(chunks) >= 2
    assert all(len(c) <= 4096 for c in chunks)
    assert all(c.startswith("📊") for c in chunks)
    joined = "\n".join(chunks)
    for i in range(1, 131):
        assert f"@{'user_' + str(i)}" in joined
        assert f"+9989000{i:05d}" in joined
    assert "Fayl ko'rinishida" in chunks[-1]
    assert "(davomi)" in chunks[1]

    # Har bir formatda 60 qatorli fayl (PDF ko'p sahifali bo'ladi)
    big = make_rows(60)
    for fmt in ("xlsx", "docx", "pdf"):
        data, filename, mime, label = reports.build_export(big, "2026-12-25", fmt)
        assert filename == f"kontaktlar_2026-12-25.{fmt}"
        assert len(data) > 2000 and mime
        if fmt == "xlsx":
            ws = load_workbook(io.BytesIO(data)).active
            assert ws.max_row == 4 + 60
            assert ws.max_column == 5
            assert ws.cell(row=5, column=2).value == "Asl Ism 1"
            assert ws.cell(row=5, column=3).value == "+998900000001"
            assert ws.cell(row=5, column=4).value == "@user_1"
            assert ws.cell(row=5, column=5).value == "09:07"
        elif fmt == "docx":
            d = Document(io.BytesIO(data))
            assert len(d.tables[0].rows) == 61
        else:
            assert data.startswith(b"%PDF") and data.rstrip().endswith(b"%%EOF")

    # Bo'sh ro'yxat ham xato bermasligi kerak
    for fmt in ("xlsx", "docx", "pdf"):
        data, _, _, _ = reports.build_export([], "2026-12-25", fmt)
        assert len(data) > 500
    try:
        reports.build_export([], "2026-12-25", "exe")
        raise AssertionError("Noto'g'ri format ValueError bermadi")
    except ValueError:
        pass


async def test_ai_mode():
    fresh_db()
    ctx = FakeContext()
    uid = 44
    calls: list[dict] = []

    async def fake_ask(question, system=None, history=None, max_tokens=None,
                       temperature=None, timeout=None):
        calls.append({
            "question": question, "system": system,
            "history": list(history or []), "max_tokens": max_tokens,
        })
        return f"Javob: {question} 👍"

    # 1) AI o'chirilgan bo'lsa
    with patch(ai, "enabled", lambda: False):
        msg = FakeMessage(text="🧠 Intellekt")
        await bot.on_text(FakeUpdate(message=msg, user=FakeUser(uid=uid)), ctx)
        assert "sozlanmagan" in msg.replies[-1][0]
        assert db.get_ai_mode(uid) is False

    # 2) Yoqish
    with patch(ai, "enabled", lambda: True), patch(ai, "ask", fake_ask):
        msg = FakeMessage(text="🧠 Intellekt")
        await bot.on_text(FakeUpdate(message=msg, user=FakeUser(uid=uid)), ctx)
        text, kwargs = msg.replies[-1]
        assert "Intellekt rejimi yoqildi" in text
        assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "ai:off"
        assert db.get_ai_mode(uid) is True

        # 3) Savol-javob
        q1 = FakeMessage(text="Salom, sen kimsan?")
        await bot.on_text(FakeUpdate(message=q1, user=FakeUser(uid=uid)), ctx)
        assert len(calls) == 1
        assert calls[0]["question"] == "Salom, sen kimsan?"
        assert "Legenda" in calls[0]["system"]
        assert "sun'iy intellekt" in calls[0]["system"]
        assert "oddiy odamdek" in calls[0]["system"]
        assert "emojidan albatta foydalan" in calls[0]["system"]
        assert "👍" in calls[0]["system"] and "hech qachon ishlatma" in calls[0]["system"]
        # AI javobidagi 👍 olib tashlanadi, boshqa emojilar qoladi
        assert q1.replies[-1][0] == "Javob: Salom, sen kimsan?"
        assert "👍" not in q1.replies[-1][0]
        assert q1.replies[-1][1]["reply_markup"].inline_keyboard[0][0].callback_data == "ai:off"
        assert bot.clean_ai_answer("Zo'r ish 👍🏻! Davom eting 👍") == "Zo'r ish! Davom eting"
        assert bot.clean_ai_answer("👍") == ""
        assert bot.clean_ai_answer("Salom 😊 👍🏿") == "Salom 😊"

        # 4) Tarix uzatilishi (tarixga ham tozalangan javob yoziladi)
        q2 = FakeMessage(text="Yana bir savol")
        await bot.on_text(FakeUpdate(message=q2, user=FakeUser(uid=uid)), ctx)
        assert len(calls) == 2
        hist = calls[1]["history"]
        assert [m["role"] for m in hist] == ["user", "assistant"]
        assert hist[0]["content"] == "Salom, sen kimsan?"
        assert hist[1]["content"] == "Javob: Salom, sen kimsan?"

    # 5) AI xatosi
    async def failing_ask(*args, **kwargs):
        raise RuntimeError("HTTP 503")

    with patch(ai, "enabled", lambda: True), patch(ai, "ask", failing_ask):
        q3 = FakeMessage(text="Xato bo'ladimi?")
        await bot.on_text(FakeUpdate(message=q3, user=FakeUser(uid=uid)), ctx)
        assert "bog'lanib bo'lmadi" in q3.replies[-1][0]

    # 6) Tugma bilan o'chirish
    with patch(ai, "enabled", lambda: True):
        msg = FakeMessage(text="🧠 Intellekt")
        await bot.on_text(FakeUpdate(message=msg, user=FakeUser(uid=uid)), ctx)
        assert "Intellekt rejimi o'chirildi" in msg.replies[-1][0]
        assert db.get_ai_mode(uid) is False

    # 7) Inline «chiqish» tugmasi
    db.set_ai_mode(uid, True)
    bot.AI_HISTORY[uid] = [{"role": "user", "content": "x"}]
    cb_msg = FakeMessage()
    q = FakeCallbackQuery("ai:off", cb_msg, FakeUser(uid=uid))
    await bot.on_ai_off_callback(
        FakeUpdate(message=cb_msg, user=FakeUser(uid=uid), callback_query=q), ctx
    )
    assert db.get_ai_mode(uid) is False
    assert uid not in bot.AI_HISTORY
    assert q.answers[-1][0] == "Intellekt rejimi o'chirildi"
    assert q.markup_edits == [None]
    assert "o'chirildi" in cb_msg.replies[-1][0]

    # 8) AI taxallus o'ylab topishi va AI xatosida mahalliy generator
    fresh_db()
    async def funny_ask(question, system=None, **kwargs):
        if system and "taxallus" in system:
            return '"Tarvuzjon"'
        return "ok"

    contact = SimpleNamespace(
        phone_number="+998901112233", first_name="Ali", last_name="Valiyev",
        user_id=222, vcard=None,
    )
    with patch(ai, "enabled", lambda: True), patch(ai, "ask", funny_ask):
        msg = FakeMessage(contact=contact)
        await bot.on_contact(FakeUpdate(message=msg, user=FakeUser(uid=46)), ctx)
        day = config.now_local().strftime("%Y-%m-%d")
        row = db.get_contacts_for_day(46, day)[0]
        assert row["funny_name"] == "Tarvuzjon"
        assert msg.contacts_sent[0]["first_name"] == "Tarvuzjon"

    contact2 = SimpleNamespace(
        phone_number="+998905556677", first_name="Vali", last_name="Karimov",
        user_id=222, vcard=None,
    )
    with patch(ai, "enabled", lambda: False):
        msg = FakeMessage(contact=contact2)
        await bot.on_contact(FakeUpdate(message=msg, user=FakeUser(uid=46)), ctx)
        rows = db.get_contacts_for_day(46, day)
        assert len(rows) == 2
        assert rows[1]["funny_name"] and rows[1]["funny_name"] != "Tarvuzjon"


async def test_password_gate():
    fresh_db()
    ctx = FakeContext()
    uid = 77

    async def gate(msg, user_id=None, q=None):
        user = FakeUser(uid=user_id or uid)
        upd = FakeUpdate(message=msg, user=user, callback_query=q)
        try:
            await bot.auth_gate(upd, ctx)
            return False
        except ApplicationHandlerStop:
            return True

    with patch(config, "BOT_PASSWORD", "test_parol_917"), \
         patch(config, "BOT_MAX_ATTEMPTS", 10), \
         patch(config, "BOT_SUPPORT_AFTER", 3), \
         patch(config, "BOT_SUPPORT_USERNAME", "cs_legenda"):

        # 1) /start — parol so'raladi, urinish hisoblanmaydi
        m = FakeMessage(text="/start")
        assert await gate(m) is True
        assert "parolni kiriting" in m.replies[-1][0]
        assert db.get_access(uid)["failed_attempts"] == 0

        # 2) 1- va 2-noto'g'ri urinishlarda @cs_legenda hali ko'rinmaydi
        m1 = FakeMessage(text="notogri1")
        assert await gate(m1) is True
        t1 = m1.replies[-1][0]
        assert "Parol noto'g'ri" in t1 and "9 ta" in t1 and "@cs_legenda" not in t1
        assert db.get_access(uid)["failed_attempts"] == 1

        m2 = FakeMessage(text="TEST_PAROL_917")  # katta-kichik harf farq qiladi
        assert await gate(m2) is True
        t2 = m2.replies[-1][0]
        assert "noto'g'ri" in t2 and "8 ta" in t2 and "@cs_legenda" not in t2

        # 3) 3-noto'g'ri urinishdan boshlab @cs_legenda ko'rsatiladi
        m3 = FakeMessage(text="yana-xato")
        assert await gate(m3) is True
        t3, kw3 = m3.replies[-1]
        assert "noto'g'ri" in t3 and "7 ta" in t3
        assert "@cs_legenda" in t3 and "Murojaat" in t3
        assert kw3["reply_markup"].inline_keyboard[0][0].url == "https://t.me/cs_legenda"

        # 4) 4–9-urinishlar: xabar davom etadi, hali bloklanmagan
        for n in range(4, 10):
            mw = FakeMessage(text=f"xato-{n}")
            assert await gate(mw) is True
            tw = mw.replies[-1][0]
            assert "noto'g'ri" in tw and f"{10 - n} ta" in tw and "@cs_legenda" in tw
            assert db.get_access(uid)["blocked"] is False

        # 5) 10-noto'g'ri urinish — bloklanadi
        m10 = FakeMessage(text="xato-10")
        assert await gate(m10) is True
        t10, kw10 = m10.replies[-1]
        assert "bloklandi" in t10 and "10 marta" in t10 and "@cs_legenda" in t10
        acc = db.get_access(uid)
        assert acc == {"authenticated": False, "failed_attempts": 10, "blocked": True}
        assert kw10["reply_markup"].inline_keyboard[0][0].url == "https://t.me/cs_legenda"

        # 6) Bloklangan foydalanuvchi to'g'ri parol yozsa ham kira olmaydi
        mb = FakeMessage(text="test_parol_917")
        assert await gate(mb) is True
        assert "bloklangansiz" in mb.replies[-1][0] and "@cs_legenda" in mb.replies[-1][0]
        assert db.get_access(uid)["authenticated"] is False

        # 7) Eski menyu tugmasi urinish sifatida hisoblanmaydi
        m_menu = FakeMessage(text="📊 Hisobot")
        assert await gate(m_menu, user_id=78) is True
        assert "parolni kiriting" in m_menu.replies[-1][0]
        assert db.get_access(78)["failed_attempts"] == 0

        # 8) Parol kiritilmaguncha inline tugmalar ham ishlamaydi
        q = FakeCallbackQuery("help", FakeMessage(), FakeUser(uid=78))
        assert await gate(FakeMessage(), user_id=78, q=q) is True
        assert q.answers == [("🔐 Avval parolni kiriting.", True)]

        # 9) To'g'ri parol (chekkadagi bo'shliqlar bilan) — kirish ochiladi
        m_ok = FakeMessage(text="  test_parol_917  ")
        assert await gate(m_ok, user_id=78) is True
        t_ok, kw_ok = m_ok.replies[-1]
        assert "Parol to'g'ri" in t_ok and "Salom" in t_ok
        assert kw_ok["reply_markup"].keyboard[0][0].text == "🧠 Intellekt"
        assert db.get_access(78) == {
            "authenticated": True, "failed_attempts": 0, "blocked": False,
        }

        # 10) Autentifikatsiyadan keyin xabarlar va tugmalar o'tkazib yuboriladi
        m_after = FakeMessage(text="📊 Hisobot")
        assert await gate(m_after, user_id=78) is False
        assert m_after.replies == []
        q2 = FakeCallbackQuery("help", FakeMessage(), FakeUser(uid=78))
        assert await gate(FakeMessage(), user_id=78, q=q2) is False
        assert q2.answers == []

        # 11) Holat bulutli zaxira eksport/importida saqlanadi
        data = db.export_all()
        assert data["version"] == 3
        by_uid = {a["user_id"]: a for a in data["access"]}
        assert by_uid[78]["authenticated"] == 1 and by_uid[77]["blocked"] == 1
        fresh_db()
        db.import_all(data)
        assert db.get_access(78)["authenticated"] is True
        assert db.get_access(77)["blocked"] is True

    # 12) BOT_PASSWORD bo'sh bo'lsa parol talab qilinmaydi
    with patch(config, "BOT_PASSWORD", ""):
        m_free = FakeMessage(text="salom")
        assert await gate(m_free, user_id=79) is False
        assert m_free.replies == []


async def test_auto_open_toggle():
    fresh_db()
    ctx = FakeContext()
    uid = 60

    # 1) Standart holat — yoqilgan; menyu tugmasi holat va Yoqish/O'chirish tugmalarini beradi
    assert db.get_auto_open(uid) is True
    m = FakeMessage(text="📂 Lichkani avtomatik ochish")
    await bot.on_text(FakeUpdate(message=m, user=FakeUser(uid=uid)), ctx)
    assert len(m.replies) == 1
    text, kwargs = m.replies[0]
    assert "LICHKANI AVTOMATIK OCHISH" in text and "Yoqilgan" in text
    kb = kwargs["reply_markup"].inline_keyboard
    assert [(b.text, b.callback_data) for row in kb for b in row] == [
        ("✅ Yoqilgan", "auto:on"), ("O'chirish", "auto:off"),
    ]

    # 2) «O'chirish» callback — holat o'zgaradi, xabar tahrirlanadi
    q = FakeCallbackQuery("auto:off", FakeMessage(), FakeUser(uid=uid))
    await bot.on_auto_callback(
        FakeUpdate(message=None, user=FakeUser(uid=uid), callback_query=q), ctx)
    assert db.get_auto_open(uid) is False
    assert q.answers and "o'chirildi" in q.answers[0][0]
    et, ek = q.edited_texts[0]
    assert "O'chirilgan" in et
    kb2 = ek["reply_markup"].inline_keyboard
    assert [(b.text, b.callback_data) for row in kb2 for b in row] == [
        ("Yoqish", "auto:on"), ("🚫 O'chirilgan", "auto:off"),
    ]
    # Qayta o'chirish — holat o'zgarmaydi
    q2 = FakeCallbackQuery("auto:off", FakeMessage(), FakeUser(uid=uid))
    await bot.on_auto_callback(
        FakeUpdate(message=None, user=FakeUser(uid=uid), callback_query=q2), ctx)
    assert db.get_auto_open(uid) is False
    assert "Allaqachon" in q2.answers[0][0]

    # 3) O'chirilgan holatda raqam: t.me qidirilmaydi, tugma yo'q, raqam hisobotga qo'shiladi
    day = "2026-12-25"
    fixed = datetime(2026, 12, 25, 13, 40, 0, tzinfo=config.TZ)
    calls: list[str] = []

    async def fake_lookup(phone):
        calls.append(phone)
        return ("Ali", "ali_tg")

    with patch(config, "now_local", lambda: fixed), \
         patch(bot, "lookup_telegram_by_phone", fake_lookup):
        mp = FakeMessage(text="+998 90 123 45 67")
        await bot.on_phone_text(FakeUpdate(message=mp, user=FakeUser(uid=uid)), ctx)
    assert calls == []
    rows = db.get_contacts_for_day(uid, day)
    assert len(rows) == 1 and rows[0]["phone"] == "+998901234567"
    assert rows[0]["username"] is None and rows[0]["original_name"] == ""
    assert rows[0]["created_at"] == "2026-12-25 13:40:00"
    t3, k3 = mp.replies[0]
    assert "o'chirilgan" in t3 and "+998901234567" in t3 and "13:40" in t3
    assert "qo'shildi" in t3 and "tugma bermadi" in t3
    assert k3.get("reply_markup") is None
    assert mp.contacts_sent == []  # o'chirilgan bo'lsa kontakt kartasi ham yuborilmaydi
    # Takror yuborilsa — o'chirilgan holatda ham ogohlantirish, tugmasiz
    mp_dup = FakeMessage(text="+998 90 123 45 67")
    with patch(config, "now_local", lambda: fixed):
        await bot.on_phone_text(FakeUpdate(message=mp_dup, user=FakeUser(uid=uid)), ctx)
    td, kd = mp_dup.replies[0]
    assert "OGOHLANTIRISH" in td and "qayta qo'shilmadi" in td and "13:40" in td
    assert kd.get("reply_markup") is None
    assert mp_dup.contacts_sent == []

    # 4) Qayta yoqish
    q3 = FakeCallbackQuery("auto:on", FakeMessage(), FakeUser(uid=uid))
    await bot.on_auto_callback(
        FakeUpdate(message=None, user=FakeUser(uid=uid), callback_query=q3), ctx)
    assert db.get_auto_open(uid) is True
    assert "yoqildi" in q3.answers[0][0]

    # 5) AI rejimi yoqilgan bo'lsa ham menyu tugmasi ustuvor; ai_mode saqlanib qoladi
    db.set_ai_mode(uid, True)
    m4 = FakeMessage(text="📂 Lichkani avtomatik ochish")
    await bot.on_text(FakeUpdate(message=m4, user=FakeUser(uid=uid)), ctx)
    assert "LICHKANI AVTOMATIK OCHISH" in m4.replies[0][0]
    db.set_auto_open(uid, False)
    assert db.get_ai_mode(uid) is True

    # 6) Sozlama bulutli zaxira eksport/importida saqlanadi
    data = db.export_all()
    s = [x for x in data["settings"] if x["user_id"] == uid][0]
    assert s["auto_open"] == 0 and s["ai_mode"] == 1
    fresh_db()
    assert db.get_auto_open(uid) is True  # bo'sh baza — standart yoqilgan
    assert db.get_ai_mode(uid) is False
    db.import_all(data)
    assert db.get_auto_open(uid) is False and db.get_ai_mode(uid) is True
    # Eski formatdagi zaxira (auto_open yo'q) — yoqilgan hisoblanadi
    db.import_all({"settings": [{"user_id": 61, "ai_mode": 1, "updated_at": "x"}]})
    assert db.get_auto_open(61) is True and db.get_ai_mode(61) is True

    # 7) Eski baza (auto_open ustuni yo'q) avtomatik yangilanadi
    import sqlite3
    old_path = config.DATA_DIR / "old_schema.db"
    if old_path.exists():
        old_path.unlink()
    con = sqlite3.connect(str(old_path))
    con.execute("CREATE TABLE settings (user_id INTEGER PRIMARY KEY, ai_mode INTEGER NOT NULL DEFAULT 0, updated_at TEXT)")
    con.execute("INSERT INTO settings (user_id, ai_mode, updated_at) VALUES (62, 1, 'x')")
    con.commit()
    con.close()
    with patch(config, "DB_PATH", old_path):
        db.init_db()
        assert db.get_auto_open(62) is True and db.get_ai_mode(62) is True
        assert db.get_auto_open(63) is True
        db.set_auto_open(63, False)
        assert db.get_auto_open(63) is False and db.get_ai_mode(63) is False


async def test_owner_relay():
    fresh_db()
    owner_id = 777000111
    source_id = 5987232337
    ctx = FakeContext()
    fixed = datetime(2026, 12, 25, 14, 30, 0, tzinfo=config.TZ)
    day = "2026-12-25"

    async def blocked(upd):
        try:
            await bot.owner_gate(upd, ctx)
            return False
        except ApplicationHandlerStop:
            return True

    # 1) BOT_OWNER_ID bo'sh bo'lsa — rejim o'chirilgan, hamma uchun ochiq
    with patch(config, "BOT_OWNER_ID", 0):
        upd = FakeUpdate(message=FakeMessage(text="/hisobot"), user=FakeUser(uid=source_id))
        assert await blocked(upd) is False

    async def fake_lookup(phone):
        return ("Azamov", "azamov_uz")

    with patch(config, "BOT_OWNER_ID", owner_id), \
         patch(config, "now_local", lambda: fixed), \
         patch(bot, "lookup_telegram_by_phone", fake_lookup), \
         patch(ai, "enabled", lambda: False):
        # 2) Boshqa hisobdan telefon raqami -> egasining hisobiga saqlanadi,
        #    javob va kontakt kartasi egasining chatiga boradi, manba chatga yo'q
        src = FakeMessage(text="+998 91 538 74 11")
        assert await blocked(FakeUpdate(message=src, user=FakeUser(uid=source_id))) is True
        assert src.replies == [] and src.contacts_sent == []
        assert db.get_contacts_for_day(source_id, day) == []
        rows = db.get_contacts_for_day(owner_id, day)
        assert len(rows) == 1 and rows[0]["phone"] == "+998915387411"
        assert rows[0]["username"] == "azamov_uz" and rows[0]["original_name"] == "Azamov"
        assert len(ctx.bot.sent_messages) == 1
        sent = ctx.bot.sent_messages[0]
        assert sent["chat_id"] == owner_id and "@azamov_uz" in sent["text"]
        urls = [b.url for row_ in sent["reply_markup"].inline_keyboard for b in row_]
        assert urls == ["https://t.me/azamov_uz"]
        assert len(ctx.bot.sent_contacts) == 1
        card = ctx.bot.sent_contacts[0]
        assert card["chat_id"] == owner_id and card["phone_number"] == "+998915387411"
        assert card["first_name"] == "Azamov"

        # 2b) Egasi o'zi yozsa — to'xtatilmaydi
        own = FakeUpdate(message=FakeMessage(text="/hisobot"), user=FakeUser(uid=owner_id))
        assert await blocked(own) is False

        # 2c) Boshqa hisobning buyruqlari e'tiborsiz; /start ga shaxsiy bot javobi
        other = FakeMessage(text="/hisobot")
        assert await blocked(FakeUpdate(message=other, user=FakeUser(uid=source_id))) is True
        assert other.replies == []
        start = FakeMessage(text="/start")
        assert await blocked(FakeUpdate(message=start, user=FakeUser(uid=source_id))) is True
        assert "shaxsiy" in start.replies[0][0]

        # 3) Boshqa hisobdan kontakt kartasi -> egasiga, kulgili nom bilan saqlanadi
        ctx.bot.sent_messages.clear()
        ctx.bot.sent_contacts.clear()
        contact = SimpleNamespace(
            phone_number="+998 93 311 95 14", first_name="Bek", last_name="Azamov",
            user_id=None, vcard=None,
        )
        src2 = FakeMessage(contact=contact)
        assert await blocked(FakeUpdate(message=src2, user=FakeUser(uid=source_id))) is True
        assert src2.replies == [] and src2.contacts_sent == []
        row2 = db.get_contact_for_day(owner_id, "+998933119514", day)
        assert row2 and row2["original_name"] == "Bek Azamov" and row2["funny_name"]
        assert len(ctx.bot.sent_contacts) == 1
        assert ctx.bot.sent_contacts[0]["chat_id"] == owner_id
        assert ctx.bot.sent_contacts[0]["first_name"] == row2["funny_name"]
        assert len(ctx.bot.sent_messages) == 1
        assert ctx.bot.sent_messages[0]["chat_id"] == owner_id

        # 4) Boshqa hisobning inline tugmasi -> alert va to'xtatiladi
        q = FakeCallbackQuery("help", FakeMessage(), FakeUser(uid=source_id))
        blocked_cb = FakeUpdate(message=None, user=FakeUser(uid=source_id), callback_query=q)
        assert await blocked(blocked_cb) is True
        assert q.answers and "shaxsiy" in q.answers[0][0]

        # 5) Egasi uchun jami 2 ta kontakt (telefon + kontakt kartasi) saqlangan
        assert len(db.get_contacts_for_day(owner_id, day)) == 2
        assert db.get_contacts_for_day(source_id, day) == []


async def test_cloud_backup_startup():
    fresh_db()
    calls = {"n": 0}

    async def no_sleep(_):
        return None

    async def always_fail():
        calls["n"] += 1
        raise RuntimeError("tarmoq xatosi")

    with patch(bot.cloud, "enabled", lambda: True), \
         patch(bot.cloud, "pull", always_fail), \
         patch(bot.asyncio, "sleep", no_sleep):
        backup = bot._Backup()
        try:
            await backup.startup()
            raise AssertionError("RuntimeError kutilgan edi")
        except RuntimeError:
            pass
        assert calls["n"] == 3 and backup._ready is False
        # Zaxira yuklanmaguncha bulutga yozilmaydi (zaxirani o'chirib yubormaslik uchun)
        backup.request_sync()
        assert backup._task is None

    attempts = {"n": 0}

    async def flaky_pull():
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise RuntimeError("vaqtincha")
        return {
            "contacts": [],
            "settings": [],
            "access": [{
                "user_id": 99, "authenticated": 1,
                "failed_attempts": 0, "blocked": 0, "updated_at": "x",
            }],
        }

    with patch(bot.cloud, "enabled", lambda: True), \
         patch(bot.cloud, "pull", flaky_pull), \
         patch(bot.asyncio, "sleep", no_sleep):
        backup2 = bot._Backup()
        await backup2.startup()
    assert attempts["n"] == 2 and backup2._ready is True
    assert db.get_access(99)["authenticated"] is True

    # Bulut o'chirilgan bo'lsa — hech narsa yuklanmaydi va xato chiqmaydi
    backup3 = bot._Backup()  # cloud o'chirilgan paytda yaratiladi
    with patch(bot.cloud, "enabled", lambda: False):
        await backup3.startup()
        backup3.request_sync()
        assert backup3._task is None


async def test_monitoring_alerts():
    fresh_db()
    bot.reset_monitor_state()
    watch_id = 5987232337
    admin_id = 6287868434
    fixed = datetime(2026, 12, 25, 16, 0, 0, tzinfo=config.TZ)
    ctx = FakeContext()
    monkey = SimpleNamespace(
        id=watch_id, first_name="Zed", full_name="Zed", username="tohrjnvs",
    )

    async def fake_lookup(phone):
        return ("", "")

    with patch(config, "BOT_WATCH_IDS", {watch_id}), \
         patch(config, "BOT_ADMIN_ID", admin_id), \
         patch(config, "BOT_OWNER_ID", 0), \
         patch(config, "now_local", lambda: fixed), \
         patch(bot, "lookup_telegram_by_phone", fake_lookup), \
         patch(bot, "_APP_BOT", ctx.bot):
        # 1) Kuzatilmaydigan hisob — adminga xabar yo'q
        assert await bot.alert_user_problem(42, "Test", "x") is False
        assert ctx.bot.sent_messages == []

        # 2) Kuzatiladigan hisob — adminga bitta xabar (ism, @username, xavfsiz HTML)
        bot._remember_user(monkey)
        assert await bot.alert_user_problem(
            watch_id, "Kontakt kartasi yuborilmayapti",
            "Xato: <script>alert(1)</script>", key_suffix="card-flood", cooldown=600,
        ) is True
        assert len(ctx.bot.sent_messages) == 1
        sent = ctx.bot.sent_messages[0]
        assert sent["chat_id"] == admin_id
        assert sent["parse_mode"] == bot.ParseMode.HTML
        txt = sent["text"]
        assert "Kuzatuv" in txt and "Kontakt kartasi yuborilmayapti" in txt
        assert f"<code>{watch_id}</code>" in txt
        assert "@tohrjnvs" in txt and "Zed" in txt
        assert "&lt;script&gt;" in txt and "<script>" not in txt
        assert "16:00:00" in txt

        # Xuddi shu muammo cooldown ichida qayta yozilmaydi
        assert await bot.alert_user_problem(
            watch_id, "Kontakt kartasi yuborilmayapti", "yana",
            key_suffix="card-flood", cooldown=600,
        ) is False
        assert len(ctx.bot.sent_messages) == 1

        # 3) Muammo bartaraf bo'lsa — bir marta "bartaraf etildi" xabari
        assert await bot.alert_user_problem(
            watch_id, "Kontakt kartasi yana yuborilmoqda",
            "Karta muvaffaqiyatli yuborildi.", key_suffix="card-flood", recovered=True,
        ) is True
        assert len(ctx.bot.sent_messages) == 2
        ok = ctx.bot.sent_messages[-1]
        assert ok["chat_id"] == admin_id and ok["text"].startswith("✅")
        assert "muvaffaqiyatli yuborildi" in ok["text"]
        assert await bot.alert_user_problem(
            watch_id, "Kontakt kartasi yana yuborilmoqda", "yana",
            key_suffix="card-flood", recovered=True,
        ) is False
        assert len(ctx.bot.sent_messages) == 2

        # 4) Kontakt kartasi flood bo'lsa: matn+tugma boradi, karta urinilmaydi,
        #    adminga xabar boradi; flood paytida karta urinishlari to'xtaydi;
        #    flood tugagach karta avtomatik yuboriladi va admin "bartaraf" oladi
        ctx.bot.sent_messages.clear()
        bot.reset_monitor_state()
        contact = SimpleNamespace(
            phone_number="+998 90 222 33 44", first_name="Vali", last_name="Karimov",
            user_id=None, vcard=None,
        )
        with patch(ai, "enabled", lambda: False):
            msg1 = FakeMessage(contact=contact, chat_id=watch_id)
            msg1.contact_error = RetryAfter(120)
            await bot.on_contact(FakeUpdate(message=msg1, user=monkey), ctx)
            assert len(msg1.replies) == 1 and msg1.replies[0][1]["reply_markup"]
            assert msg1.contacts_sent == []
            assert len(ctx.bot.sent_messages) == 1
            alert1 = ctx.bot.sent_messages[0]
            assert alert1["chat_id"] == admin_id
            assert "Kontakt kartasi yuborilmayapti" in alert1["text"]
            assert "120 soniya" in alert1["text"] and "Avtomatik chora" in alert1["text"]
            assert "@tohrjnvs" in alert1["text"]
            assert bot._CARD_FLOOD_UNTIL[watch_id] > 0

            # Flood davomida keyingi raqam: karta urinilmaydi, ortiqcha xabar yo'q
            msg2 = FakeMessage(text="+998 90 777 88 99", chat_id=watch_id)
            msg2.contact_error = AssertionError("flood paytida karta urinildi")
            await bot.on_phone_text(FakeUpdate(message=msg2, user=monkey), ctx)
            assert len(msg2.replies) == 1
            assert msg2.contacts_sent == []
            assert len(ctx.bot.sent_messages) == 1

            # Flood tugadi: karta yana yuboriladi va admin xabari yangilanadi
            bot._CARD_FLOOD_UNTIL[watch_id] = 0.0
            msg3 = FakeMessage(text="+998 90 333 44 55", chat_id=watch_id)
            await bot.on_phone_text(FakeUpdate(message=msg3, user=monkey), ctx)
            assert len(msg3.contacts_sent) == 1
            assert len(ctx.bot.sent_messages) == 2
            recovered = ctx.bot.sent_messages[1]
            assert recovered["chat_id"] == admin_id
            assert recovered["text"].startswith("✅") and "muvaffaqiyatli" in recovered["text"]
            assert watch_id not in bot._CARD_FLOOD_UNTIL

        # 5) Kuzatilmaydigan hisobda flood bo'lsa — adminga xabar ketmaydi
        ctx.bot.sent_messages.clear()
        bot.reset_monitor_state()
        other = FakeUser(uid=45)
        with patch(ai, "enabled", lambda: False):
            msg4 = FakeMessage(contact=contact, chat_id=45)
            msg4.contact_error = RetryAfter(60)
            await bot.on_contact(FakeUpdate(message=msg4, user=other), ctx)
        assert len(msg4.replies) == 1
        assert ctx.bot.sent_messages == []
        assert 45 in bot._CARD_FLOOD_UNTIL

        # 6) on_error yo'li: kuzatilayotgan hisobda kutilmagan xato -> admin xabari
        ctx.bot.sent_messages.clear()
        bot.reset_monitor_state()
        err_ctx = SimpleNamespace(bot=ctx.bot, error=RuntimeError("kutilmagan <xato>"))
        upd = FakeUpdate(message=FakeMessage(chat_id=watch_id), user=monkey)
        await bot._report_update_error(upd, err_ctx.error, err_ctx)
        assert len(ctx.bot.sent_messages) == 1
        body = ctx.bot.sent_messages[0]["text"]
        assert "Botda kutilmagan xatolik" in body and "kutilmagan &lt;xato&gt;" in body
        # Kuzatilmaydigan hisobda xato -> xabar yo'q
        upd2 = FakeUpdate(message=FakeMessage(chat_id=45), user=other)
        await bot._report_update_error(upd2, RuntimeError("boshqa"), err_ctx)
        assert len(ctx.bot.sent_messages) == 1

    bot.reset_monitor_state()


def test_render_control():
    # 1) Sozlamalar bo'lmasa — Render boshqaruvi o'chirilgan, --resume ogohlantiradi
    with patch(config, "RENDER_API_KEY", ""), \
         patch(config, "RENDER_SERVICE_ID", ""), \
         patch(config, "RENDER_HEALTH_URL", ""):
        assert renderctl.configured() is False
        out = io.StringIO()
        with redirect_stdout(out):
            assert desktop.cli_resume() == 1
        assert "RENDER_API_KEY" in out.getvalue()

    st = {"suspended": "not_suspended", "calls": []}

    def fake_call(method, path, timeout=20.0):
        st["calls"].append((method, path))
        if path.endswith("/suspend"):
            st["suspended"] = "suspended"
            return 202, None
        if path.endswith("/resume"):
            st["suspended"] = "not_suspended"
            return 202, None
        return 200, {"suspended": st["suspended"]}

    health_seq: list[int] = []

    def fake_health(timeout=12.0):
        health_seq.append(1)
        return len(health_seq) >= 2  # birinchi urinish hali 503, keyin 200

    with patch(config, "RENDER_API_KEY", "rnd_test"), \
         patch(config, "RENDER_SERVICE_ID", "srv-test"), \
         patch(config, "RENDER_HEALTH_URL", "https://example.test/"), \
         patch(renderctl, "_call", fake_call), \
         patch(renderctl, "health_ok", fake_health):
        assert renderctl.configured() is True
        assert renderctl.service_state() == "not_suspended"

        # 2) Suspend: POST + holat 'suspended' bo'lguncha kutish
        st["calls"].clear()
        assert renderctl.suspend_and_wait(timeout=2, poll=0.01) is True
        assert st["calls"] == [
            ("GET", "/services/srv-test"),
            ("POST", "/services/srv-test/suspend"),
            ("GET", "/services/srv-test"),
        ]
        # 2b) Allaqachon suspended bo'lsa — qayta POST yuborilmaydi
        st["calls"].clear()
        assert renderctl.suspend_and_wait(timeout=2, poll=0.01) is True
        assert st["calls"] == [("GET", "/services/srv-test"), ("GET", "/services/srv-test")]

        # 3) Resume: POST + 'not_suspended' + health 200 bo'lguncha kutish
        st["calls"].clear()
        assert renderctl.resume_and_wait(timeout=2, poll=0.01) is True
        assert st["calls"] == [
            ("GET", "/services/srv-test"),
            ("POST", "/services/srv-test/resume"),
            ("GET", "/services/srv-test"),
        ]
        assert len(health_seq) == 2

        # 4) --resume (zaxira usul): xizmat allaqachon ishlayotgan bo'lsa ham
        #    xato bermaydi va POST resume yubormaydi (Render 400 qaytaradi)
        st["calls"].clear()
        health_seq.clear()
        out = io.StringIO()
        with redirect_stdout(out):
            assert desktop.cli_resume() == 0
        assert "qayta yoqildi" in out.getvalue()
        assert st["calls"] and all(c[0] == "GET" for c in st["calls"])

        # 4a) Suspend holatidan --resume: POST resume yuboriladi
        st["suspended"] = "suspended"
        st["calls"].clear()
        health_seq.clear()
        out = io.StringIO()
        with redirect_stdout(out):
            assert desktop.cli_resume() == 0
        assert "qayta yoqildi" in out.getvalue()
        assert ("POST", "/services/srv-test/resume") in st["calls"]
        assert st["suspended"] == "not_suspended"

        # 4b) Oyna ochiq bo'lsa (qulf band bo'lsa) --resume Render'ni qaytarmaydi
        if os.name == "nt":
            import msvcrt

            assert desktop._acquire_single_instance() is True
            try:
                assert desktop._window_is_open() is True
                out = io.StringIO()
                with redirect_stdout(out):
                    assert desktop.cli_resume() == 1
                assert "oynasi ochiq" in out.getvalue()
            finally:
                desktop._LOCK_HANDLE.seek(0)
                msvcrt.locking(desktop._LOCK_HANDLE.fileno(), msvcrt.LK_UNLCK, 1)
                desktop._LOCK_HANDLE.close()
                desktop._LOCK_HANDLE = None
            assert desktop._window_is_open() is False

        # 5) Health hech qachon 200 bo'lmasa — False; --resume 2 qaytaradi
        with patch(renderctl, "health_ok", lambda timeout=12.0: False):
            assert renderctl.resume_and_wait(timeout=0.05, poll=0.01) is False
        with patch(renderctl, "resume_and_wait", lambda timeout=90.0: False):
            out = io.StringIO()
            with redirect_stdout(out):
                assert desktop.cli_resume() == 2
            assert "javob bermayapti" in out.getvalue()

        # 6) Suspend holatga o'tmasa — vaqt tugagach False
        def stuck_call(method, path, timeout=20.0):
            return (202, None) if method == "POST" else (200, {"suspended": "not_suspended"})

        with patch(renderctl, "_call", stuck_call):
            assert renderctl.suspend_and_wait(timeout=0.05, poll=0.01) is False

    # 7) pythonw orqali ishga tushirilganda bot uchun python.exe tanlanadi
    with patch(sys, "executable", str(Path(sys.executable).with_name("pythonw.exe"))):
        chosen = desktop._python_exe()
        assert chosen.lower().endswith("python.exe") and "pythonw" not in chosen.lower()


def test_cloud_helpers_disabled():
    assert config.backup_enabled() is False
    assert ai.enabled() in (True, False)  # .env bo'lsa ham xato bermaydi


TESTS = [
    test_time_logic,
    test_sleep_gate,
    test_phone_helpers,
    test_funny_names,
    test_detect_export_request,
    test_split_text,
    test_contact_with_username,
    test_contact_without_username,
    test_phone_text_lookup,
    test_phone_alias,
    test_resolve_username_vcard,
    test_report_and_callbacks,
    test_report_chunking_and_exports,
    test_ai_mode,
    test_password_gate,
    test_auto_open_toggle,
    test_owner_relay,
    test_cloud_backup_startup,
    test_monitoring_alerts,
    test_render_control,
    test_cloud_helpers_disabled,
]


def main() -> int:
    failed = 0
    for fn in TESTS:
        try:
            if inspect.iscoroutinefunction(fn):
                asyncio.run(fn())
            else:
                fn()
            PASSED.append(fn.__name__)
            print(f"  OK   {fn.__name__}")
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"  FAIL {fn.__name__}")
            import traceback
            traceback.print_exc()
    print(f"\nNatija: {len(PASSED)} / {len(TESTS)} test o'tdi")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
