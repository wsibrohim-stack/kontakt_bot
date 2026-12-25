# -*- coding: utf-8 -*-
"""Bot sozlamalari.

Qiymatlar qayerdan olinadi (ustuvorlik tartibida):
  1) Hosting Environment Variables (Render va h.k.)
  2) Loyiha papkasidagi .env fayli (gitga qo'shilmaydi)
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    try:
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


_load_dotenv(BASE_DIR / ".env")


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


# --- Telegram ---
BOT_TOKEN = env("BOT_TOKEN")  # @BotFather dan olinadi. Hech kimga bermang!

# --- Vaqt ---
TZ_NAME = env("BOT_TZ", "Asia/Tashkent")
try:
    TZ = ZoneInfo(TZ_NAME)
except Exception:  # noqa: BLE001
    TZ = ZoneInfo("Asia/Tashkent")
    TZ_NAME = "Asia/Tashkent"

# --- Ma'lumotlar bazasi ---
DATA_DIR = Path(env("DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "contacts.db"

# --- Uyqu rejimi ---
# "1" bo'lsa: SLEEP_START dan SLEEP_END gacha bot xabarlarga javob bermaydi.
SLEEP_ENABLED = env("SLEEP_ENABLED", "1").lower() in ("1", "true", "yes", "ha", "on")
SLEEP_START = env("SLEEP_START", "19:30")
SLEEP_END = env("SLEEP_END", "08:30")

# --- Parol himoyasi ---
# BOT_PASSWORD bo'sh bo'lsa parol talab qilinmaydi.
# Noto'g'ri parol BOT_MAX_ATTEMPTS marta kiritilsa foydalanuvchi bloklanadi.
# BOT_SUPPORT_AFTER marta xato kiritilgandan boshlab murojaat manzili ko'rsatiladi.
BOT_PASSWORD = env("BOT_PASSWORD")


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(env(name, str(default)) or default))
    except ValueError:
        return default


BOT_MAX_ATTEMPTS = _int_env("BOT_MAX_ATTEMPTS", 10)
BOT_SUPPORT_AFTER = _int_env("BOT_SUPPORT_AFTER", 3)
BOT_SUPPORT_USERNAME = env("BOT_SUPPORT_USERNAME", "cs_legenda").lstrip("@") or "cs_legenda"


def _opt_int_env(name: str) -> int:
    raw = env(name)
    if not raw:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


# --- Faqat egasi (shaxsiy rejim) ---
# BOT_OWNER_ID — bot egasining Telegram user ID si. Bo'sh bo'lsa rejim o'chirilgan.
# Yoqilganda boshqa hisoblardan kelgan kontakt/telefon raqami egasining shaxsiy
# chatiga ulab yuboriladi va egasining hisobotiga saqlanadi; boshqa buyruqlar
# (hisobot, AI, sozlamalar) faqat egasi uchun ishlaydi.
BOT_OWNER_ID = _opt_int_env("BOT_OWNER_ID")

# --- Monitoring (admin xabarnomalari) ---
# BOT_ADMIN_ID — muammo haqida xabar boradigan Telegram user ID (masalan @cs_legenda).
# BOT_WATCH_IDS — kuzatiladigan foydalanuvchi ID lari (vergul bilan). Bo'sh bo'lsa hammasi.
BOT_ADMIN_ID = _opt_int_env("BOT_ADMIN_ID")
BOT_WATCH_IDS = {
    int(x) for x in re.split(r"[,\s]+", env("BOT_WATCH_IDS")) if x.isdigit()
}

# --- GitHub zaxira (ixtiyoriy, Render'da ma'lumot yo'qolmasligi uchun) ---
GITHUB_BACKUP_TOKEN = env("GITHUB_BACKUP_TOKEN")
GITHUB_BACKUP_REPO = env("GITHUB_BACKUP_REPO")
GITHUB_BACKUP_PATH = env("GITHUB_BACKUP_PATH", "data/contacts.json")
GITHUB_BACKUP_BRANCH = env("GITHUB_BACKUP_BRANCH", "main")


def backup_enabled() -> bool:
    return bool(GITHUB_BACKUP_TOKEN and GITHUB_BACKUP_REPO)


# --- Kompyuterda (lokal) ishlatish: Render xizmatini boshqarish ---
# Kompyuterda botni ishga tushirishdan oldin Render'dagi nusxani to'xtatish (suspend)
# va oyna yopilganda qayta yoqish (resume) uchun. Render muhitida kerak emas.
RENDER_API_KEY = env("RENDER_API_KEY")
RENDER_SERVICE_ID = env("RENDER_SERVICE_ID")
RENDER_HEALTH_URL = env("RENDER_HEALTH_URL")


def now_local() -> datetime:
    return datetime.now(TZ)
