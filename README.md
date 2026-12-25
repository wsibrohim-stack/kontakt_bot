# Kontakt bot — @Kontakt_ai_bot

Telegram bot: kontakt (telefon raqam) yuborsangiz uning **lichkasini (username)** topib beradi,
lichkasi bo'lmasa kontaktni saqlab, **kulgili nom** bilan qaytarib beradi. Kunlik hisobot va
Excel / Word / PDF eksport, sun'iy intellekt bilan suhbat hamda uyqu rejimi mavjud.

## Imkoniyatlar

- **Kontakt qabul qilish**
  - Kontakt kartasi (Telegram Contact) yoki oddiy matn ko'rinishidagi telefon raqami qabul qilinadi.
  - `user_id` bo'lsa `getChat` orqali username aniqlanadi; vCard ichidagi `t.me/...` yoki
    `X-TELEGRAM-USERNAME` ham tekshiriladi.
  - **Username topilsa:** ism, telefon va `@username` (hamda «Lichkasini ochish» tugmasi) yuboriladi.
  - **Username topilmasa:** kontakt saqlanadi, AI (yoki zaxira generator) kulgili taxallus o'ylab topadi
    va kontakt kartasi shu nom bilan qaytarib yuboriladi.
- **Asosiy menyu**
  - `🧠 Intellekt` | `📊 Hisobot`
  - `❓ Yordam` — to'liq kenglikdagi katta tugma
- **📊 Hisobot** — bugungi barcha kontaktlar ro'yxati: nomi, telefoni, lichkasi va qo'shilgan vaqti.
  Hisobot chiroyli HTML dizaynda, 4096 belgidan uzun bo'lsa bir nechta xabarga bo'lib yuboriladi.
  Xabar tagida inline tugmalar: `📗 Excel`, `📝 Word`, `📄 PDF`, `❓ Yordam`.
- **Fayl eksporti** — tugma bosilganda kontaktlar `kontaktlar_YYYY-MM-DD.xlsx/.docx/.pdf` fayl
  ko'rinishida yuboriladi. Shuningdek chatga `excel`, `word`, `pdf` yoki `hujjat` deb yozish ham yetarli.
- **🧠 Intellekt** — OpenAI-mos API orqali AI bilan suhbat. Tugma yoki `/ai` bilan yoqiladi,
  qayta bosish, `⏹ Intellektdan chiqish` tugmasi yoki `/chiqish` bilan o'chiriladi.
- **Uyqu rejimi** — har kuni `SLEEP_START`–`SLEEP_END` oralig'ida (standart **19:30–08:30**,
  `Asia/Tashkent`) bot xabarlarga javob bermaydi va kontaktlarni saqlamaydi.
- **Bulutli zaxira** — Render'da ma'lumot yo'qolmasligi uchun kontaktlar GitHub'dagi maxfiy
  repoga (`data/contacts.json`) saqlanadi va bot ishga tushganda qayta yuklanadi.

## Buyruqlar

| Buyruq | Vazifasi |
|---|---|
| `/start` | Bosh menyu |
| `/hisobot` | Bugungi kontaktlar hisoboti |
| `/ai` | Intellekt rejimini yoqish |
| `/chiqish` | Intellekt rejimidan chiqish |
| `/help` | Yordam |

## Sozlash (.env)

`.env.example` dan nusxa oling: `copy .env.example .env` va to'ldiring.

| O'zgaruvchi | Tavsif |
|---|---|
| `BOT_TOKEN` | @BotFather bergan token (hech kimga bermang) |
| `BOT_TZ` | Vaqt mintaqasi, standart `Asia/Tashkent` |
| `SLEEP_ENABLED` | `1` yoqilgan, `0` o'chirilgan |
| `SLEEP_START`, `SLEEP_END` | Uyqu oralig'i, standart `19:30` va `08:30` |
| `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL` | Asosiy AI provayder (Gemini, OpenAI, OpenRouter, Groq...) |
| `AI_FALLBACK_API_KEY`, `AI_FALLBACK_BASE_URL`, `AI_FALLBACK_MODEL` | 2-provayder (ixtiyoriy) |
| `AI_FALLBACK2_API_KEY`, `AI_FALLBACK2_BASE_URL`, `AI_FALLBACK2_MODEL` | 3-provayder (ixtiyoriy) |
| `AI_MAX_TOKENS` | Javob token chegarasi (standart 900) |
| `GITHUB_BACKUP_TOKEN`, `GITHUB_BACKUP_REPO` | Bulutli zaxira uchun GitHub PAT va `USER/REPO` |
| `GITHUB_BACKUP_PATH`, `GITHUB_BACKUP_BRANCH` | Zaxira fayli yo'li va tarmog'i (`data/contacts.json`, `main`) |

AI kaliti bo'lmasa ham bot ishlaydi: Intellekt tugmasi «sozlanmagan» deb javob beradi, kulgili
nomlar esa mahalliy generator orqali yaratiladi.

## Ishga tushirish

```powershell
cd C:\Users\aibro\kontakt_bot
pip install -r requirements.txt
python bot.py
```

yoki `start_bot.bat` ni ikki marta bosing. Testlar:

```powershell
python selftest.py
```

## Render'da joylashtirish

Bot Render'da `kontakt-bot` nomli **Web Service** sifatida ishlaydi:
`https://kontakt-bot-0esr.onrender.com/` (health-check `/`).

- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`
- `.github/workflows/keepalive.yml` har 5 daqiqada health-check manzilini ping qiladi
  (Render bepul xizmati 15 daqiqa harakatsizlikdan keyin uxlab qolmasligi uchun).

## Papka tuzilishi

| Fayl | Vazifasi |
|---|---|
| `bot.py` | Handlerlar, menyu, uyqu rejimi, health server, ishga tushirish |
| `config.py` | `.env` va muhit sozlamalari |
| `db.py` | SQLite: kontaktlar, AI rejimi, eksport/import |
| `reports.py` | Matnli hisobot va Excel / Word / PDF generatorlari |
| `ai.py` | OpenAI-mos provayderlar zanjiri |
| `names.py` | Kulgili taxalluslar generatori |
| `cloud.py` | GitHub orqali bulutli zaxira |
| `selftest.py` | 14 ta avtomatik test (tarmoqsiz) |
| `assets/fonts/` | PDF uchun DejaVu shriftlari (litsenziya bilan) |

## Xavfsizlik

`.env` faylida tokenlar va kalitlar saqlanadi — u `.gitignore` ga kiritilgan, hech qachon repo ga
qo'shmang. Token yoki kalitlar chatda ko'rsatilgan bo'lsa, ularni BotFather / provayder
sozlamalarida yangilab qo'yish tavsiya etiladi.
