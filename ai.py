# -*- coding: utf-8 -*-
"""AI (LLM) bilan ishlash - OpenAI-mos API.

Bir nechta provayderni ketma-ket sinaydi (asosiy + zaxira):
    AI_API_KEY=...
    AI_BASE_URL=...
    AI_MODEL=...

    AI_FALLBACK_API_KEY=...      # 2-provayder (ixtiyoriy)
    AI_FALLBACK_BASE_URL=...
    AI_FALLBACK_MODEL=...

    AI_FALLBACK2_API_KEY=...     # 3-provayder (ixtiyoriy)
    AI_FALLBACK2_BASE_URL=...
    AI_FALLBACK2_MODEL=...

Qo'llab-quvvatlanadi: Google Gemini, OpenRouter, DeepSeek, Groq, OpenAI va
boshqa OpenAI-mos API'lar.
"""
from __future__ import annotations

import os

import httpx

DEFAULT_TIMEOUT = 60.0
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _guess_provider(key: str) -> tuple[str, str]:
    """Kalit prefiksiga qarab provayderni taxmin qilish (BASE_URL/MODEL bo'sh bo'lsa)."""
    if key.startswith("sk-or-"):
        return OPENROUTER_BASE, "google/gemini-2.0-flash-001"
    if key.startswith("gsk_"):
        return "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"
    if key.startswith(("AIza", "AQ.")):
        return GEMINI_BASE, "gemini-flash-lite-latest"
    if key.startswith("sk-ant-"):
        return "https://api.anthropic.com/v1", "claude-3-5-haiku-latest"
    return "https://api.openai.com/v1", "gpt-4o-mini"


def _provider(prefix: str, name: str) -> dict[str, str] | None:
    key = _env(prefix + "API_KEY")
    if not key:
        return None
    base = _env(prefix + "BASE_URL")
    model = _env(prefix + "MODEL")
    if not base or not model:
        gb, gm = _guess_provider(key)
        base = base or gb
        model = model or gm
    return {"name": name, "key": key, "base": base.rstrip("/"), "model": model}


def providers() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for prefix, name, defaults in (
        ("AI_", "asosiy", (GEMINI_BASE, "gemini-flash-lite-latest")),
        ("AI_FALLBACK_", "zaxira", (GEMINI_BASE, "gemini-flash-latest")),
        ("AI_FALLBACK2_", "zaxira-2", (OPENROUTER_BASE, "google/gemini-2.0-flash-001")),
    ):
        key = _env(prefix + "API_KEY")
        if not key:
            continue
        base = _env(prefix + "BASE_URL") or defaults[0]
        model = _env(prefix + "MODEL") or defaults[1]
        out.append({"name": name, "key": key, "base": base.rstrip("/"), "model": model})
    return out


def enabled() -> bool:
    return bool(providers())


def _max_tokens(default: int = 900) -> int:
    raw = _env("AI_MAX_TOKENS", str(default))
    try:
        return max(1, min(4000, int(raw)))
    except ValueError:
        return default


async def _openai_chat(provider: dict[str, str], messages: list[dict],
                       model: str, temperature: float, max_tokens: int,
                       timeout: float) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    headers = {
        "Authorization": f"Bearer {provider['key']}",
        "Content-Type": "application/json",
    }
    if "openrouter.ai" in provider["base"]:
        headers["HTTP-Referer"] = "https://t.me/Kontakt_ai_bot"
        headers["X-Title"] = "Kontakt Bot"

    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{provider['base']}/chat/completions",
                                 headers=headers, json=payload)

    if resp.status_code >= 400:
        detail = resp.text[:200]
        raise RuntimeError(f"HTTP {resp.status_code}: {detail}")

    data = resp.json()
    try:
        content = (data["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Noto'g'ri javob formati: {exc}") from exc
    if not content:
        raise RuntimeError("Bo'sh javob")
    return content


async def ask(question: str, system: str | None = None,
              history: list[dict] | None = None,
              max_tokens: int | None = None,
              temperature: float = 0.7,
              timeout: float = DEFAULT_TIMEOUT) -> str:
    """Savol yuboradi va birinchi muvaffaqiyatli provayder javobini qaytaradi."""
    items = providers()
    if not items:
        raise RuntimeError("AI kaliti yo'q (AI_API_KEY kiritilmagan)")

    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.extend(history or [])
    messages.append({"role": "user", "content": question})

    limit = _max_tokens() if max_tokens is None else max_tokens
    errors: list[str] = []
    for p in items:
        try:
            return await _openai_chat(p, messages, p["model"], temperature, limit, timeout)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{p['name']}: {exc}")
            continue

    raise RuntimeError(" | ".join(errors) or "AI javob bermadi")
