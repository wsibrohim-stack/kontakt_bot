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


# --- Bulutli zaxira uchun eksport / import ---

def export_all() -> dict:
    with _connect() as con:
        contacts = [dict(r) for r in con.execute(
            "SELECT * FROM contacts ORDER BY id ASC").fetchall()]
        settings = [dict(r) for r in con.execute(
            "SELECT * FROM settings").fetchall()]
    return {
        "version": 1,
        "exported_at": datetime.now(config.TZ).isoformat(timespec="seconds"),
        "contacts": contacts,
        "settings": settings,
    }


def import_all(data: dict) -> None:
    """Zaxiradan (JSON) bazani to'ldiradi. Mavjud yozuvlar yangilanadi."""
    if not isinstance(data, dict):
        return
    contacts = data.get("contacts") or []
    settings = data.get("settings") or []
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
            con.execute(
                """
                INSERT INTO settings (user_id, ai_mode, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    ai_mode = excluded.ai_mode,
                    updated_at = excluded.updated_at
                """,
                (int(s["user_id"]), 1 if s.get("ai_mode") else 0, s.get("updated_at")),
            )


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)
