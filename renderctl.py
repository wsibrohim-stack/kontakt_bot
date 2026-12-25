# -*- coding: utf-8 -*-
"""Render xizmatini to'xtatish/yoqish (botni kompyuterda ishlatish uchun).

Kompyuterda botni ishga tushirishdan oldin Render'dagi bir xil bot token bilan
ishlayotgan nusxa to'xtatiladi (suspend), kompyuterdagi bot yopilganda esa
Render'dagi nusxa qayta yoqiladi (resume). Aks holda ikkala nusxa bir vaqtda
Telegram'dan yangilanishlarni so'rab, 409 Conflict xatosini keltirib chiqaradi.

Sozlamalar (.env yoki muhit o'zgaruvchilari):
    RENDER_API_KEY      - Render API kaliti (Account Settings → API Keys)
    RENDER_SERVICE_ID   - xizmat ID si (masalan, srv-...)
    RENDER_HEALTH_URL   - health-check manzili (ixtiyoriy; qayta yoqilishni tekshirish uchun)
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

import config

API_BASE = "https://api.render.com/v1"


def configured() -> bool:
    """Render boshqaruvi uchun kalit va xizmat ID si kiritilganmi."""
    return bool(
        (config.RENDER_API_KEY or "").strip()
        and (config.RENDER_SERVICE_ID or "").strip()
    )


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.RENDER_API_KEY.strip()}",
        "Accept": "application/json",
    }


def _call(method: str, path: str, timeout: float = 20.0) -> tuple[int, Any]:
    url = API_BASE + path
    req = urllib.request.Request(url, method=method, headers=_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(body) if body.strip() else None)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"Render API HTTP {exc.code}: {detail}") from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Render API xatosi: {exc}") from exc


def service_state(timeout: float = 15.0) -> str:
    """Xizmat holati: 'suspended', 'not_suspended' yoki boshqa qiymat."""
    sid = config.RENDER_SERVICE_ID.strip()
    _, data = _call("GET", f"/services/{sid}", timeout)
    data = data if isinstance(data, dict) else {}
    return str(data.get("suspended") or "")


def suspend(timeout: float = 20.0) -> bool:
    """Render xizmatini to'xtatadi (suspend).

    Xizmat allaqachon to'xtatilgan bo'lsa — buyruq yubormaydi va False qaytaradi.
    """
    sid = config.RENDER_SERVICE_ID.strip()
    try:
        if service_state(timeout=min(timeout, 10.0)) == "suspended":
            return False
    except RuntimeError:
        pass
    _call("POST", f"/services/{sid}/suspend", timeout)
    return True


def resume(timeout: float = 20.0) -> bool:
    """Render xizmatini qayta yoqadi (resume).

    Xizmat allaqachon ishlayotgan bo'lsa — buyruq yubormaydi va False qaytaradi
    (Render bunday holatda HTTP 400 «only services suspended by a user can be resumed»
    qaytaradi).
    """
    sid = config.RENDER_SERVICE_ID.strip()
    try:
        if service_state(timeout=min(timeout, 10.0)) == "not_suspended":
            return False
    except RuntimeError:
        pass
    _call("POST", f"/services/{sid}/resume", timeout)
    return True


def wait_for(state: str, timeout: float = 60.0, poll: float = 2.0) -> str:
    """Xizmat `state` holatiga o'tishini kutadi va oxirgi ko'rilgan holatni qaytaradi."""
    deadline = time.monotonic() + max(0.0, timeout)
    last = ""
    while True:
        try:
            last = service_state()
        except RuntimeError:
            pass  # vaqtinchalik xatolik — qayta urinamiz
        if last == state:
            return last
        if time.monotonic() >= deadline:
            return last
        time.sleep(max(0.01, poll))


def health_ok(timeout: float = 12.0) -> bool:
    """Render'dagi health-check manzili 200 qaytaradimi."""
    url = (config.RENDER_HEALTH_URL or "").strip()
    if not url:
        return False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kontakt-bot-local/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def suspend_and_wait(timeout: float = 60.0, poll: float = 2.0) -> bool:
    """Render xizmatini to'xtatib, 'suspended' holatiga o'tishini kutadi."""
    suspend()
    return wait_for("suspended", timeout=timeout, poll=poll) == "suspended"


def resume_and_wait(timeout: float = 90.0, poll: float = 2.0) -> bool:
    """Render xizmatini yoqib, health-check javob berguncha kutadi (sozlangan bo'lsa)."""
    resume()
    if wait_for("not_suspended", timeout=min(timeout, 60.0), poll=poll) != "not_suspended":
        return False
    if not (config.RENDER_HEALTH_URL or "").strip():
        return True
    deadline = time.monotonic() + timeout
    while True:
        if health_ok():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(max(0.01, poll))
