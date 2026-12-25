# -*- coding: utf-8 -*-
"""SQLite bilan ishlash: kontaktlar va foydalanuvchi sozlamalari."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    phone TEXT NOT NULL,
    original_name TEXT NOT NULL DEFAULT '',
    username TEXT,
    funny_name TEXT,
    contact_user_id INTEGER,
    day TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(user_id, phone, day)
);
CREATE INDEX IF NOT EXISTS idx_contacts_user_day ON contacts(user_id, day);
CREATE TABLE IF NOT EXISTS settings (
    user_id INTEGER PRIMARY KEY,
    ai_mode INTEGER NOT NULL DEFAULT 0,
    auto_open INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS access (
    user_id INTEGER PRIMARY KEY,
    authenticated INTEGER NOT NULL DEFAULT 0,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    blocked INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS phone_aliases (
    phone TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    updated_at TEXT
);
"""


def _connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(config.DB_PATH), timeout=20)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    with _connect() as con:
        con.executescript(SCHEMA)
        # Eski bazalarga yangi ustunlarni qo'shish (migratsiya)
        cols = {row["name"] for row in con.execute("PRAGMA table_info(settings)").fetchall()}
        if "auto_open" not in cols:
            con.execute(
                "ALTER TABLE settings ADD COLUMN auto_open INTEGER NOT NULL DEFAULT 1"
            )


def _row(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def get_contact_for_day(user_id: int, phone: str, day: str) -> dict | None:
    with _connect() as con:
        row = con.execute(
            "SELECT * FROM contacts WHERE user_id = ? AND phone = ? AND day = ?",
            (user_id, phone, day),
        ).fetchone()
    return _row(row)


def save_contact(user_id: int, phone: str, original_name: str,
                 username: str | None, funny_name: str | None,
                 contact_user_id: int | None, day: str,
                 created_at: str) -> dict:
    """Kontaktni saqlaydi. Shu kunda shu raqam qayta yuborilsa - yangilanadi."""
    username = (username or "").strip().lstrip("@") or None
    funny_name = (funny_name or "").strip() or None
    with _connect() as con:
        # Raqamga qo'lda biriktirilgan username (admin /alias) ustuvor
        alias = con.execute(
            "SELECT username FROM phone_aliases WHERE phone = ?", (phone,)
        ).fetchone()
        if alias and (alias["username"] or "").strip():
            username = alias["username"].strip().lstrip("@") or username
        con.execute(
            """
            INSERT INTO contacts (user_id, phone, original_name, username,
                                  funny_name, contact_user_id, day, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, phone, day) DO UPDATE SET
                original_name = excluded.original_name,
                username = excluded.username,
                funny_name = excluded.funny_name,
                contact_user_id = excluded.contact_user_id
            """,
            (user_id, phone, original_name, username, funny_name,
             contact_user_id, day, created_at),
        )
        row = con.execute(
            "SELECT * FROM contacts WHERE user_id = ? AND phone = ? AND day = ?",
            (user_id, phone, day),
        ).fetchone()
    return dict(row)


def get_contacts_for_day(user_id: int, day: str) -> list[dict]:
    with _connect() as con:
        rows = con.execute(
            "SELECT * FROM contacts WHERE user_id = ? AND day = ? "
            "ORDER BY created_at ASC, id ASC",
            (user_id, day),
        ).fetchall()
    return [dict(r) for r in rows]


def get_username_for_phone(user_id: int, phone: str) -> str | None:
    """Shu foydalanuvchi ilgari saqlagan kontaktlardan raqamga mos username'ni topadi."""
    with _connect() as con:
        row = con.execute(
            "SELECT username FROM contacts WHERE user_id = ? AND phone = ? "
            "AND username IS NOT NULL AND TRIM(username) != '' "
            "ORDER BY day DESC, created_at DESC, id DESC LIMIT 1",
            (user_id, phone),
        ).fetchone()
    if not row:
        return None
    return (row["username"] or "").strip().lstrip("@") or None


def get_phone_alias(phone: str) -> dict | None:
    """Raqamga qo'lda biriktirilgan username (admin /alias buyrug'i orqali)."""
    with _connect() as con:
        row = con.execute(
            "SELECT phone, username, updated_at FROM phone_aliases WHERE phone = ?",
            (phone,),
        ).fetchone()
    return _row(row)


def list_phone_aliases() -> list[dict]:
    """Barcha qo'lda biriktirilgan raqam -> username juftliklari."""
    with _connect() as con:
        rows = con.execute(
            "SELECT phone, username, updated_at FROM phone_aliases ORDER BY phone"
        ).fetchall()
    return [dict(r) for r in rows]


def set_phone_alias(phone: str, username: str) -> dict:
    """Raqamga username biriktiradi va shu raqamli mavjud kontaktlarni yangilaydi."""
    username = (username or "").strip().lstrip("@")
    if not phone or not username:
        raise ValueError("phone va username bo'sh bo'lmasligi kerak")
    now = datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as con:
        con.execute(
            """
            INSERT INTO phone_aliases (phone, username, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(phone) DO UPDATE SET
                username = excluded.username,
                updated_at = excluded.updated_at
            """,
            (phone, username, now),
        )
        cur = con.execute(
            "UPDATE contacts SET username = ? WHERE phone = ?",
            (username, phone),
        )
        row = con.execute(
            "SELECT phone, username, updated_at FROM phone_aliases WHERE phone = ?",
            (phone,),
        ).fetchone()
    result = dict(row)
    result["updated_contacts"] = int(cur.rowcount or 0)
    return result


def get_known_contact_for_phone(user_id: int, phone: str) -> dict | None:
    """Shu foydalanuvchining raqam bo'yicha ma'lum kontakt ma'lumotlari.

    Turli kunlardagi yozuvlardan eng to'liq ma'lumot yig'iladi: username,
    original_name (Telegram ismi) va funny_name (kulgili nom). Topilmasa — None.
    """
    with _connect() as con:
        rows = con.execute(
            "SELECT * FROM contacts WHERE user_id = ? AND phone = ? "
            "ORDER BY day DESC, created_at DESC, id DESC",
            (user_id, phone),
        ).fetchall()
        alias_row = con.execute(
            "SELECT username FROM phone_aliases WHERE phone = ?", (phone,)
        ).fetchone()
    alias_username = (
        (alias_row["username"] or "").strip().lstrip("@") if alias_row else ""
    )
    if not rows:
        if alias_username:
            return {"original_name": "", "username": alias_username,
                    "funny_name": None, "contact_user_id": None}
        return None
    info = {"original_name": "", "username": None, "funny_name": None,
            "contact_user_id": None}
    for row in rows:
        d = dict(row)
        if not info["contact_user_id"] and d.get("contact_user_id"):
            info["contact_user_id"] = d.get("contact_user_id")
        uname = (d.get("username") or "").strip().lstrip("@")
        orig = (d.get("original_name") or "").strip()
        if orig in ("", "Noma'lum"):
            orig = ""
        funny = (d.get("funny_name") or "").strip()
        if not info["username"] and uname:
            info["username"] = uname
        if not info["original_name"] and orig:
            info["original_name"] = orig
        if not info["funny_name"] and funny:
            info["funny_name"] = funny
        if info["username"] and info["original_name"] and info["funny_name"]:
            break
    if alias_username:
        info["username"] = alias_username
    return info


def get_previous_contact(user_id: int, phone: str, day: str) -> dict | None:
    """Shu raqam oldingi kunlarda yuborilgan bo'lsa — eng oxirgi yozuvni qaytaradi."""
    with _connect() as con:
        row = con.execute(
            "SELECT * FROM contacts WHERE user_id = ? AND phone = ? AND day < ? "
            "ORDER BY day DESC, created_at DESC, id DESC LIMIT 1",
            (user_id, phone, day),
        ).fetchone()
    return _row(row)


def get_funny_names(user_id: int) -> set[str]:
    with _connect() as con:
        rows = con.execute(
            "SELECT funny_name FROM contacts WHERE user_id = ? AND funny_name IS NOT NULL",
            (user_id,),
        ).fetchall()
    return {r["funny_name"] for r in rows if r["funny_name"]}


# --- Sozlamalar (AI rejimi) ---

def get_ai_mode(user_id: int) -> bool:
    with _connect() as con:
        row = con.execute(
            "SELECT ai_mode FROM settings WHERE user_id = ?", (user_id,)
        ).fetchone()
    return bool(row["ai_mode"]) if row else False


def set_ai_mode(user_id: int, enabled: bool) -> None:
    now = datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as con:
        con.execute(
            """
            INSERT INTO settings (user_id, ai_mode, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                ai_mode = excluded.ai_mode,
                updated_at = excluded.updated_at
            """,
            (user_id, 1 if enabled else 0, now),
        )


# --- Sozlama: «Lichkani avtomatik ochish» (standart — yoqilgan) ---

def get_auto_open(user_id: int) -> bool:
    """Telefon raqami kelganda lichkani avtomatik tekshirish/ochish yoqilganmi."""
    with _connect() as con:
        row = con.execute(
            "SELECT auto_open FROM settings WHERE user_id = ?", (user_id,)
        ).fetchone()
    return bool(row["auto_open"]) if row else True


def set_auto_open(user_id: int, enabled: bool) -> None:
    now = datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as con:
        con.execute(
            """
            INSERT INTO settings (user_id, ai_mode, auto_open, updated_at)
            VALUES (?, 0, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                auto_open = excluded.auto_open,
                updated_at = excluded.updated_at
            """,
            (user_id, 1 if enabled else 0, now),
        )


# --- Parol himoyasi (access) ---

def get_access(user_id: int) -> dict:
    """Foydalanuvchining parol holati: authenticated, failed_attempts, blocked."""
    with _connect() as con:
        row = con.execute(
            "SELECT * FROM access WHERE user_id = ?", (user_id,)
        ).fetchone()
    if not row:
        return {"authenticated": False, "failed_attempts": 0, "blocked": False}
    return {
        "authenticated": bool(row["authenticated"]),
        "failed_attempts": int(row["failed_attempts"] or 0),
        "blocked": bool(row["blocked"]),
    }


def mark_authenticated(user_id: int) -> None:
    now = datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as con:
        con.execute(
            """
            INSERT INTO access (user_id, authenticated, failed_attempts, blocked, updated_at)
            VALUES (?, 1, 0, 0, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                authenticated = 1,
                failed_attempts = 0,
                blocked = 0,
                updated_at = excluded.updated_at
            """,
            (user_id, now),
        )


def record_password_failure(user_id: int, max_attempts: int) -> dict:
    """Noto'g'ri parolni qayd etadi va yangilangan holatni qaytaradi."""
    now = datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as con:
        con.execute(
            """
            INSERT INTO access (user_id, authenticated, failed_attempts, blocked, updated_at)
            VALUES (?, 0, 1, CASE WHEN 1 >= ? THEN 1 ELSE 0 END, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                failed_attempts = access.failed_attempts + 1,
                blocked = CASE WHEN access.failed_attempts + 1 >= ? THEN 1 ELSE access.blocked END,
                updated_at = excluded.updated_at
            """,
            (user_id, max_attempts, now, max_attempts),
        )
        row = con.execute(
            "SELECT * FROM access WHERE user_id = ?", (user_id,)
        ).fetchone()
    return {
        "authenticated": bool(row["authenticated"]),
        "failed_attempts": int(row["failed_attempts"] or 0),
        "blocked": bool(row["blocked"]),
    }


# --- Bulutli zaxira uchun eksport / import ---

def export_all() -> dict:
    with _connect() as con:
        contacts = [dict(r) for r in con.execute(
            "SELECT * FROM contacts ORDER BY id ASC").fetchall()]
        settings = [dict(r) for r in con.execute(
            "SELECT * FROM settings").fetchall()]
        access = [dict(r) for r in con.execute(
            "SELECT * FROM access ORDER BY user_id").fetchall()]
        aliases = [dict(r) for r in con.execute(
            "SELECT * FROM phone_aliases ORDER BY phone").fetchall()]
    return {
        "version": 3,
        "exported_at": datetime.now(config.TZ).isoformat(timespec="seconds"),
        "contacts": contacts,
        "settings": settings,
        "access": access,
        "phone_aliases": aliases,
    }


def import_all(data: dict) -> None:
    """Zaxiradan (JSON) bazani to'ldiradi. Mavjud yozuvlar yangilanadi."""
    if not isinstance(data, dict):
        return
    contacts = data.get("contacts") or []
    settings = data.get("settings") or []
    access = data.get("access") or []
    with _connect() as con:
        for c in contacts:
            if not isinstance(c, dict):
                continue
            user_id = c.get("user_id")
            phone = c.get("phone")
            day = c.get("day")
            created_at = c.get("created_at")
            if user_id is None or not phone or not day or not created_at:
                continue
            con.execute(
                """
                INSERT INTO contacts (user_id, phone, original_name, username,
                                      funny_name, contact_user_id, day, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, phone, day) DO UPDATE SET
                    original_name = excluded.original_name,
                    username = excluded.username,
                    funny_name = excluded.funny_name,
                    contact_user_id = excluded.contact_user_id,
                    created_at = excluded.created_at
                """,
                (
                    int(user_id), str(phone), str(c.get("original_name") or ""),
                    (str(c["username"]).strip().lstrip("@") or None) if c.get("username") else None,
                    (str(c["funny_name"]).strip() or None) if c.get("funny_name") else None,
                    int(c["contact_user_id"]) if c.get("contact_user_id") is not None else None,
                    str(day), str(created_at),
                ),
            )
        for s in settings:
            if not isinstance(s, dict) or s.get("user_id") is None:
                continue
            auto_val = s.get("auto_open", 1)
            con.execute(
                """
                INSERT INTO settings (user_id, ai_mode, auto_open, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    ai_mode = excluded.ai_mode,
                    auto_open = excluded.auto_open,
                    updated_at = excluded.updated_at
                """,
                (
                    int(s["user_id"]), 1 if s.get("ai_mode") else 0,
                    1 if auto_val not in (0, False, "0") else 0,
                    s.get("updated_at"),
                ),
            )
        for a in access:
            if not isinstance(a, dict) or a.get("user_id") is None:
                continue
            con.execute(
                """
                INSERT INTO access (user_id, authenticated, failed_attempts, blocked, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    authenticated = excluded.authenticated,
                    failed_attempts = excluded.failed_attempts,
                    blocked = excluded.blocked,
                    updated_at = excluded.updated_at
                """,
                (
                    int(a["user_id"]), 1 if a.get("authenticated") else 0,
                    int(a.get("failed_attempts") or 0), 1 if a.get("blocked") else 0,
                    a.get("updated_at"),
                ),
            )
        for pa in (data.get("phone_aliases") or []):
            if not isinstance(pa, dict):
                continue
            phone = str(pa.get("phone") or "").strip()
            username = str(pa.get("username") or "").strip().lstrip("@")
            if not phone or not username:
                continue
            con.execute(
                """
                INSERT INTO phone_aliases (phone, username, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(phone) DO UPDATE SET
                    username = excluded.username,
                    updated_at = excluded.updated_at
                """,
                (phone, username, pa.get("updated_at")),
            )
        # Qo'lda biriktirilgan username'lar kontaktlarda ham aks etsin
        con.execute(
            "UPDATE contacts SET username = ("
            "SELECT pa.username FROM phone_aliases pa WHERE pa.phone = contacts.phone"
            ") WHERE EXISTS ("
            "SELECT 1 FROM phone_aliases pa WHERE pa.phone = contacts.phone"
            ")"
        )


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)
