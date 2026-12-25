# -*- coding: utf-8 -*-
"""GitHub orqali bulutli zaxira (Render'da ma'lumotlar yo'qolmasligi uchun).

Render'ning bepul xizmatida disk vaqtinchalik: servis qayta ishga tushsa,
lokal SQLite fayli o'chib ketadi. Shuning uchun kontaktlar JSON ko'rinishida
maxfiy GitHub reposiga saqlanadi va bot ishga tushganda qayta yuklanadi.

Sozlamalar (muhit o'zgaruvchilari):
    GITHUB_BACKUP_TOKEN   - GitHub PAT (repo huquqi bilan)
    GITHUB_BACKUP_REPO    - "USER/REPO" (masalan: wsibrohim-stack/kontakt-bot-data)
    GITHUB_BACKUP_PATH    - fayl yo'li (standart: data/contacts.json)
    GITHUB_BACKUP_BRANCH  - tarmoq (standart: main)

Token yoki repo ko'rsatilmagan bo'lsa, zaxira o'chirilgan hisoblanadi.
"""
from __future__ import annotations

import base64
import json

import httpx

import config

API = "https://api.github.com"


def enabled() -> bool:
    return bool(config.GITHUB_BACKUP_TOKEN and config.GITHUB_BACKUP_REPO)


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.GITHUB_BACKUP_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "kontakt-bot",
    }


def _url() -> str:
    return f"{API}/repos/{config.GITHUB_BACKUP_REPO}/contents/{config.GITHUB_BACKUP_PATH}"


async def pull() -> dict | None:
    """Bulutdagi zaxirani o'qiydi. Fayl yo'q bo'lsa None."""
    if not enabled():
        return None
    async with httpx.AsyncClient(timeout=25) as client:
        resp = await client.get(
            _url(), headers=_headers(),
            params={"ref": config.GITHUB_BACKUP_BRANCH},
        )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    payload = resp.json()
    raw = base64.b64decode(payload.get("content") or "").decode("utf-8")
    data = json.loads(raw)
    return data if isinstance(data, dict) else None


async def push(data: dict) -> None:
    """Zaxirani bulutga yozadi (fayl mavjud bo'lsa yangilaydi)."""
    if not enabled():
        return
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    content_b64 = base64.b64encode(raw).decode("ascii")

    async with httpx.AsyncClient(timeout=35) as client:
        for attempt in range(2):
            sha = None
            got = await client.get(
                _url(), headers=_headers(),
                params={"ref": config.GITHUB_BACKUP_BRANCH},
            )
            if got.status_code == 200:
                sha = got.json().get("sha")
            elif got.status_code != 404:
                raise RuntimeError(f"GitHub GET HTTP {got.status_code}: {got.text[:160]}")

            body: dict = {
                "message": "Bot: kontaktlar zaxirasi yangilandi",
                "content": content_b64,
                "branch": config.GITHUB_BACKUP_BRANCH,
            }
            if sha:
                body["sha"] = sha
            put = await client.put(_url(), headers=_headers(), json=body)
            if put.status_code in (200, 201):
                return
            if put.status_code == 409 and attempt == 0:
                continue  # boshqa yozuv bilan to'qnashdi - qayta urinamiz
            raise RuntimeError(f"GitHub PUT HTTP {put.status_code}: {put.text[:160]}")
