# Kontakt bot — @Kontakt_ai_bot

Telegram bot: kontakt kartasi yuborsangiz uning **lichkasini (username)** topib beradi,
lichkasi bo'lmasa kontaktni saqlab, **kulgili nom** bilan qaytarib beradi. Matn ko'rinishidagi
telefon raqami esa vaqti bilan hisobotga qo'shiladi; Telegram ismi yoki username'i ma'lum bo'lsa
yozib qo'yiladi. Kunlik hisobot va Excel / Word / PDF eksport, sun'iy intellekt bilan suhbat,
parol himoyasi hamda uyqu rejimi mavjud.

## Imkoniyatlar

- **Kontakt kartasi qabul qilish** (Telegram Contact)
  - `user_id` bo'lsa `getChat` orqali username aniqlanadi; vCard ichidagi `t.me/...` yoki
    `X-TELEGRAM-USERNAME` ham tekshiriladi.
  - **Username topilsa:** ism, telefon va `@username` (hamda «Lichkasini ochish» tugmasi) yuboriladi.
  - **Username topilmasa:** kontakt saqlanadi, AI (yoki zaxira generator) kulgili taxallus o'ylab topadi
    va kontakt kartasi faqat shu kulgili nom bilan qaytarib yuboriladi; qo'shimcha ravishda bitta
    «👤 Lichkasini ochish» tugmasi beriladi. Chatda asl (Telegram) ismi ko'rsatilmaydi.
  - Agar raqam Telegram'da ro'yxatdan o'tmagan bo'lsa, tugma bosilganda Telegram
    «Bu nomerga Telegram ochilmagan» yoki «Пользователь … не найден» deb xabar beradi — bu
    raqamda Telegram hisobi yo'qligini bildiradi (bot buni oldindan bila olmaydi).
- **Telefon raqami (matn ko'rinishida)**
  - Raqam **vaqti bilan bugungi hisobotga qo'shiladi** (kontakt kartasi yuborilmaydi, yangi
    kulgili nom berilmaydi).
  - Avval shu foydalanuvchi ilgari saqlagan kontaktlardan raqam bo'yicha Telegram ismi,
    username va bo'lsa kulgili nom olinadi. Bo'lmasa ochiq `https://t.me/+<raqam>` sahifasidan
    ism/username aniqlanishga uriniladi (raqam egasi telefonini ochiq qoldirgan bo'lsa).
  - Telegram ismi yoki username topilsa, ular **raqamdan oldin** yoziladi; username qo'shimcha
    ma'lumot sifatida ham saqlanadi va hisobotda `🔗 Lichkasi: @username` ko'rinadi.
  - Ism ham, username ham topilmasa ham raqam hisobotda qoladi (sarlavhada raqamning o'zi
    turadi) va bitta «👤 Lichkasini ochish» tugmasi (`https://t.me/+<raqam>?profile`) beriladi;
    nominal kamida 10 xonali bo'lishi kerak; Telegram'da ro'yxatdan o'tmagan raqamlar uchun
    tugma bosilganda Telegram «Bu nomerga Telegram ochilmagan» yoki «Пользователь … не найден» deb
    xabar beradi (bot buni oldindan bila olmaydi).
  - Telegram Bot API telefon raqamidan username'ni to'g'ridan-to'g'ri aniqlay olmaydi; telefon
    havolasi raqam egasining maxfiylik sozlamalariga bog'liq.
- **Parol himoyasi** — botdan foydalanish uchun parol so'raladi (`BOT_PASSWORD`). Noto'g'ri
  parol kiritilganda urinishlar soni sanaladi: `BOT_SUPPORT_AFTER` (standart 3) marta xatodan
  boshlab murojaat uchun `BOT_SUPPORT_USERNAME` (standart `@cs_legenda`) ko'rsatiladi,
  `BOT_MAX_ATTEMPTS` (standart 10) marta xato kiritilsa foydalanuvchi bloklanadi. Parol holati
  bulutli zaxira orqali saqlanadi.
- **Asosiy menyu**
  - `🧠 Intellekt` | `📊 Hisobot`
  - `❓ Yordam` — to'liq kenglikdagi katta tugma
- **📊 Hisobot** — bugungi kontaktlar ro'yxati: kulgili nomli kontaktlar chatda **faqat kulgili
  nomi** bilan ko'rinadi; matn orqali yuborilgan raqamlar vaqti bilan, ism/username bo'lsa ular
  raqamdan oldin ko'rsatiladi. Hisobot chiroyli HTML dizaynda, 4096 belgidan uzun bo'lsa bir
  nechta xabarga bo'lib yuboriladi. Xabar tagida inline tugmalar: `📗 Excel`, `📝 Word`,
  `📄 PDF`, `❓ Yordam`.
- **Fayl eksporti** — tugma bosilganda kontaktlar `kontaktlar_YYYY-MM-DD.xlsx/.docx/.pdf` fayl
  ko'rinishida yuboriladi. Faylda ism ustunida **Telegram ismi yoki username** yoziladi, kulgili
  nom esa qavs ichida bo'ladi (masalan, `Vali Karimov (Tarvuzquloq)`). Ism ham, username ham
  noma'lum bo'lsa (faqat raqam yozilgan bo'lsa), ustunda raqamning o'zi turadi. Shuningdek chatga
  `excel`, `word`, `pdf` yoki `hujjat` deb yozish ham yetarli.
- **🧠 Intellekt** — OpenAI-mos API orqali AI bilan suhbat. Javoblarda o'rinli emojilar ishlatiladi,
  lekin `👍` emojisi umuman ishlatilmaydi (model promptida taqiqlangan va javobdan avtomatik
  tozalanadi). Tugma yoki `/ai` bilan yoqiladi, qayta bosish, `⏹ Intellektdan chiqish` tugmasi
  yoki `/chiqish` bilan o'chiriladi.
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
| `BOT_PASSWORD` | Botga kirish paroli (`BOT_PASSWORD` bo'sh bo'lsa parol so'ralmaydi) |
| `BOT_MAX_ATTEMPTS` | Nechta noto'g'ri paroldan keyin bloklash (standart `10`) |
| `BOT_SUPPORT_AFTER` | Nechta xatodan boshlab murojaat manzili ko'rsatiladi (standart `3`) |
| `BOT_SUPPORT_USERNAME` | Murojaat uchun Telegram username (standart `cs_legenda`) |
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
| `bot.py` | Handlerlar, menyu, parol himoyasi, uyqu rejimi, health server, ishga tushirish |
| `config.py` | `.env` va muhit sozlamalari |
| `db.py` | SQLite: kontaktlar, AI rejimi, parol holati, eksport/import |
| `reports.py` | Matnli hisobot va Excel / Word / PDF generatorlari |
| `ai.py` | OpenAI-mos provayderlar zanjiri |
| `names.py` | Kulgili taxalluslar generatori |
| `cloud.py` | GitHub orqali bulutli zaxira |
| `selftest.py` | 15 ta avtomatik test (tarmoqsiz) |
| `assets/fonts/` | PDF uchun DejaVu shriftlari (litsenziya bilan) |

## Xavfsizlik

`.env` faylida tokenlar, parol va kalitlar saqlanadi — u `.gitignore` ga kiritilgan, hech qachon
repo ga qo'shmang. `BOT_PASSWORD` faqat `.env` yoki Render Environment Variables orqali beriladi,
kodga va README ga yozilmaydi. Token yoki kalitlar chatda ko'rsatilgan bo'lsa, ularni BotFather /
provayder sozlamalarida yangilab qo'yish tavsiya etiladi.
