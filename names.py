# -*- coding: utf-8 -*-
"""Kulgili taxalluslar generatori.

Username (lichka) topilmagan kontaktlar uchun kulgili, samimiy taxalluslar.
AI ulangan bo'lsa taxallusni AI ham o'ylab topishi mumkin (bot.py), lekin
AI ishlamasa yoki kalit bo'lmasa shu yerdagi mahalliy generator ishlatiladi.
"""
from __future__ import annotations

import random
import re

PREFIXES = [
    "Tarvuz", "Qovun", "Bodring", "Mushuk", "Toshbaqa", "Olma", "Shaftoli",
    "O'rik", "Limon", "Anor", "Uzum", "Piyoz", "Sarimsoq", "Kartoshka",
    "Baqaloq", "Pashsha", "Chumoli", "Ninachi", "Kapalak", "Qo'ng'iroq",
    "Baraban", "Dutor", "Karnay", "Choynak", "Piyola", "Kosacha", "Qoshiq",
    "Sopol", "Paxta", "Bug'doy", "Lola", "Binafsha", "Yulduz", "Oy",
    "Quyosh", "Bulut", "Shamol", "Yomg'ir", "Kamalak", "Choy",
]

SUFFIXES = [
    "buloq", "quloq", "burun", "oyoq", "qo'l", "bosh", "ko'z", "lab", "tish",
    "soqol", "mo'ylov", "amaki", "buva", "aka", "jon", "boy", "xo'ja", "bek",
    "poshsha", "momo", "polvon", "dahi", "ustoz", "shogird", "qo'shiqchi",
    "raqqos", "sartarosh", "oshpaz", "dehqon", "chavandoz", "sayoq",
    "donishmand", "sergak", "chaqqon", "shirin", "qiziq", "davra", "zirak",
]

PREFIX_EMOJIS = {
    "Tarvuz": "🍉", "Qovun": "🍈", "Bodring": "🥒", "Mushuk": "🐱",
    "Toshbaqa": "🐢", "Olma": "🍎", "Shaftoli": "🍑", "Limon": "🍋",
    "Anor": "🍎", "Uzum": "🍇", "Piyoz": "🧅", "Baqaloq": "🐸",
    "Pashsha": "🪰", "Chumoli": "🐜", "Kapalak": "🦋", "Qo'ng'iroq": "🔔",
    "Baraban": "🥁", "Dutor": "🎸", "Karnay": "🎺", "Choynak": "🫖",
    "Yulduz": "⭐", "Oy": "🌙", "Quyosh": "☀️", "Bulut": "☁️",
    "Shamol": "🌬️", "Yomg'ir": "🌧️", "Kamalak": "🌈",
}

_rng = random.SystemRandom()


def generate(used: set[str] | None = None) -> str:
    """Yangi kulgili taxallus qaytaradi. `used` ichidagilar takrorlanmaydi."""
    used_lower = {u.lower() for u in (used or set())}
    for _ in range(120):
        candidate = f"{_rng.choice(PREFIXES)}{_rng.choice(SUFFIXES)}"
        if candidate.lower() not in used_lower:
            return candidate
    # Juda ko'p ishlatilgan bo'lsa - raqam qo'shamiz
    base = f"{_rng.choice(PREFIXES)}{_rng.choice(SUFFIXES)}"
    for i in range(2, 999):
        candidate = f"{base} {i}"
        if candidate.lower() not in used_lower:
            return candidate
    return base


def emoji_for(name: str) -> str:
    for prefix, emoji in PREFIX_EMOJIS.items():
        if name.startswith(prefix):
            return emoji
    return "😄"


def sanitize_ai_name(raw: str, max_len: int = 32) -> str | None:
    """AI qaytargan taxallusni tozalash. Yaroqsiz bo'lsa None."""
    if not raw:
        return None
    for line in str(raw).splitlines():
        line = line.strip()
        if not line:
            continue
        # "Taxallus: ..." kabi prefikslarni olib tashlash
        line = re.sub(r"^(taxallus|ism|nomi|javob|nickname|name)\s*[:\-–—]\s*", "", line, flags=re.I)
        line = line.strip(" \t\"'`“”‘’«»*_#•-–—")
        line = re.sub(r"\s+", " ", line)
        if len(line) < 2 or len(line) > 60:
            continue
        if not re.search(r"[A-Za-zÀ-ÿ\u0400-\u04FF]", line):
            continue
        if len(line) > max_len:
            line = line[:max_len].rstrip()
        return line
    return None
