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
  - **Username topilsa:** ism, telefon va `@username` (hamda «Lichkasini ochish» tugmasi) yuboriladi;
    tugmadan keyin «XABAR» / «QO'SHISH» tugmali kontakt kartasi ham yuboriladi.
  - **Username topilmasa:** kontakt saqlanadi, AI (yoki zaxira generator) kulgili taxallus o'ylab topadi
    va kontakt kartasi faqat shu kulgili nom bilan qaytarib yuboriladi; qo'shimcha ravishda bitta
    «👤 Lichkasini ochish» tugmasi beriladi. Chatda asl (Telegram) ismi ko'rsatilmaydi.
  - Agar raqam Telegram'da ro'yxatdan o'tmagan bo'lsa, tugma bosilganda Telegram
    «Bu nomerga Telegram ochilmagan» yoki «Пользователь … не найден» deb xabar beradi — bu
    raqamda Telegram hisobi yo'qligini bildiradi (bot buni oldindan bila olmaydi).
- **Telefon raqami (matn ko'rinishida)**
  - Raqam **vaqti bilan bugungi hisobotga qo'shiladi** (yangi kulgili nom berilmaydi).
  - «📂 Lichkani avtomatik ochish» yoqilgan bo'lsa, «👤 Lichkasini ochish» tugmasidan keyin
    «XABAR» / «QO'SHISH» tugmali Telegram kontakt kartasi ham yuboriladi. Kartadagi ism: username
    topilsa — asl ism (yoki `@username`), username bo'lmasa — kulgili nom (bo'lsa) yoki raqam.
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
  - **Qo'lda biriktirish (admin):** `/alias +998901234567 @username` buyrug'i raqamga username
    biriktiradi (masalan, lichka Telegram'da ko'rinib turgan bo'lsa). Shundan keyin bu raqam
    kelganda bot username'ni ko'rsatadi, «👤 Lichkasini ochish» tugmasini `t.me/username` ga
    ulaydi, kontakt kartasida `@username` dan foydalanadi; avval saqlangan mos kontaktlar ham
    yangilanadi. Biriktirishlar bulutli zaxiraga ham kiradi.
  - **Bir xil raqam 2-marta yuborilsa** (o'sha kuni) bot matn ko'rinishida ogohlantiradi:
    raqam, avval yuborilgan vaqt, ma'lum bo'lsa ism/username ko'rsatiladi va raqam hisobotga
    qayta qo'shilmaydi (avvalgi vaqt saqlanadi). Avvalgi kunlarda yuborilgan bo'lsa — eslatma
    beriladi va bugungi hisobotga qo'shiladi.
  - **`📂 Lichkani avtomatik ochish`** tugmasi bilan yoqish/o'chirish mumkin (standart — yoqilgan).
    O'chirilganda bot raqam kelganda lichkani tekshirmaydi, «👤 Lichkasini ochish» tugmasini va
    kontakt kartasini bermaydi — faqat raqamni vaqti bilan hisobotga qo'shadi. Holat foydalanuvchi
    bo'yicha saqlanadi va bulutli zaxiraga ham kiradi.
- **Parol himoyasi** — botdan foydalanish uchun parol so'raladi (`BOT_PASSWORD`). Noto'g'ri
  parol kiritilganda urinishlar soni sanaladi: `BOT_SUPPORT_AFTER` (standart 3) marta xatodan
  boshlab murojaat uchun `BOT_SUPPORT_USERNAME` (standart `@cs_legenda`) ko'rsatiladi,
  `BOT_MAX_ATTEMPTS` (standart 10) marta xato kiritilsa foydalanuvchi bloklanadi. Parol holati
  bulutli zaxira orqali saqlanadi.
- **Faqat egasi (shaxsiy rejim)** — `BOT_OWNER_ID` (egasining Telegram user ID si) ko'rsatilsa:
  - botning barcha imkoniyatlari (hisobot, fayllar, AI, sozlamalar, parol) faqat shu hisob uchun ishlaydi;
  - boshqa hisoblardan (masalan, ishxonadagi umumiy hisobdan) kelgan kontakt yoki telefon raqami
    egasining shaxsiy chatiga to'liq javob — «👤 Lichkasini ochish» tugmasi va «XABAR / QO'SHISH»
    tugmali kontakt kartasi bilan — ulab yuboriladi hamda egasining hisobotiga saqlanadi;
    manba chatga hech narsa yozilmaydi;
  - boshqa hisoblarning buyruqlari va tugmalari e'tiborsiz qoldiriladi (ular `/start` qilsa,
    «Bu bot shaxsiy foydalanish uchun» deb javob oladi);
  - egasi avval botda `/start` bosib, parolni kiritgan bo'lishi kerak.
- **Asosiy menyu**
  - `🧠 Intellekt` | `📊 Hisobot`
  - `📂 Lichkani avtomatik ochish` — yoqish/o'chirish tugmalari bilan menyu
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
- **Monitoring (admin xabarnomalari)** — `BOT_ADMIN_ID` (masalan, shaxsiy hisob
  `@cs_legenda` — user ID `6287868434`) va `BOT_WATCH_IDS` (kuzatiladigan hisoblar, masalan
  `5987232337`) ko'rsatilsa, kuzatilayotgan hisoblarda muammo yuz bersa bot adminga Telegram
  orqali avtomatik xabar yuboradi va vaziyatni o'zi tuzatadi:
  - **Kontakt karta flood cheklovi** — Telegram karta yuborishni vaqtincha cheklasa, admin
    cheklov vaqti va qo'llaniladigan avtomatik chora haqida xabar oladi; bot cheklov tugaguncha
    karta yuborishga behuda urinmaydi, matn va «👤 Lichkasini ochish» tugmasi avvalgidek ishlaydi;
    cheklov tugagach karta keyingi urinishda avtomatik yuboriladi va «bartaraf etildi» xabari keladi;
  - **Boshqa xatolar** — kuzatilayotgan hisob update'ini qayta ishlashda kutilmagan yoki Telegram
    xatosi yuz bersa, admin xato va avtomatik chora haqida xabar oladi;
  - bir xil muammo cooldown ichida qayta yozilmaydi; `BOT_WATCH_IDS` bo'sh bo'lsa barcha
    foydalanuvchilar kuzatiladi, `BOT_ADMIN_ID` bo'sh bo'lsa monitoring o'chirilgan.
- **Bulutli zaxira** — Render'da ma'lumot yo'qolmasligi uchun kontaktlar GitHub'dagi maxfiy
  repoga (`data/contacts.json`) saqlanadi va bot ishga tushganda qayta yuklanadi. Zaxira
  yuklanmasa bot 3 marta qayta urinadi; baribir yuklanmasa bo'sh baza bilan ishga tushmaydi
  (mavjud zaxirani o'chirib yubormaslik uchun).

## Buyruqlar

| Buyruq | Vazifasi |
|---|---|
| `/start` | Bosh menyu |
| `/hisobot` | Bugungi kontaktlar hisoboti |
| `/ai` | Intellekt rejimini yoqish |
| `/chiqish` | Intellekt rejimidan chiqish |
| `/help` | Yordam |
| `/alias +998901234567 @username` | Admin uchun: raqamga username qo'lda biriktirish (argumentlarsiz — ro'yxat) |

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
| `BOT_OWNER_ID` | Egasi Telegram user ID si; bo'sh bo'lsa shaxsiy rejim o'chirilgan (ixtiyoriy) |
| `BOT_ADMIN_ID` | Monitoring xabarlari boradigan admin Telegram user ID si (bo'sh bo'lsa monitoring o'chirilgan) |
| `BOT_WATCH_IDS` | Kuzatiladigan foydalanuvchi ID lari (vergul bilan); bo'sh bo'lsa barcha hisoblar |
| `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL` | Asosiy AI provayder (Gemini, OpenAI, OpenRouter, Groq...) |
| `AI_FALLBACK_API_KEY`, `AI_FALLBACK_BASE_URL`, `AI_FALLBACK_MODEL` | 2-provayder (ixtiyoriy) |
| `AI_FALLBACK2_API_KEY`, `AI_FALLBACK2_BASE_URL`, `AI_FALLBACK2_MODEL` | 3-provayder (ixtiyoriy) |
| `AI_MAX_TOKENS` | Javob token chegarasi (standart 900) |
| `GITHUB_BACKUP_TOKEN`, `GITHUB_BACKUP_REPO` | Bulutli zaxira uchun GitHub PAT va `USER/REPO` |
| `GITHUB_BACKUP_PATH`, `GITHUB_BACKUP_BRANCH` | Zaxira fayli yo'li va tarmog'i (`data/contacts.json`, `main`) |
| `RENDER_API_KEY` | Kompyuterda ishlatish oynasi uchun Render API kaliti (ixtiyoriy) |
| `RENDER_SERVICE_ID` | Render xizmat ID si, masalan `srv-...` (ixtiyoriy) |
| `RENDER_HEALTH_URL` | Render health-check manzili; qayta yoqilganini tekshirish uchun (ixtiyoriy) |

AI kaliti bo'lmasa ham bot ishlaydi: Intellekt tugmasi «sozlanmagan» deb javob beradi, kulgili
nomlar esa mahalliy generator orqali yaratiladi.

## Ishga tushirish

### Kompyuterda ishlatish (desktop oyna)

Render'dagi bot bilan bir xil token ishlatilgani uchun ikkala nusxa bir vaqtda Telegram'dan
xabar olib turishi mumkin emas (409 Conflict). Shuning uchun kompyuterda ishga tushirish
maxsus oyna orqali amalga oshiriladi:

1. Ish stolidagi **«Kontakt bot (kompyuterda)»** yorlig'ini ikki marta bosing (yoki loyiha
   papkasidagi `kompyuterda_ishga_tushirish.bat` ni).
2. Oyna avtomatik ravishda Render'dagi botni **to'xtatadi (suspend)**, so'ng botni shu
   kompyuterda ishga tushiradi va jurnalni ko'rsatadi.
3. Oyna ochiq turganda bot faqat kompyuterda ishlaydi. Ishga tushganda kontaktlarni GitHub
   zaxirasidan yuklaydi, ishlash davomida o'zgarishlarni o'sha yerga saqlaydi.
4. Oynani yopsangiz yoki **«⏹ To'xtatish (Render'ni qaytarish)»** tugmasini bossangiz, bot
   to'xtatiladi, oxirgi ma'lumotlar GitHub zaxirasiga yoziladi va Render'dagi bot
   **avtomatik qayta yoqiladi**. Render'dagi bot qayta ishga tushganda zaxirani o'qiydi.

Muhim:

- Bot kompyuterda ishlayotganda oynani yopmang va kompyuterni o'chirmang — aks holda bot
  ishlamay qoladi (Render'dagi nusxa to'xtatilgan bo'lib qoladi). Oynadagi jurnal
  `data/desktop.log` fayliga ham yozib boriladi.
- Agar oyna kutilmaganda yopilsa yoki kompyuter o'chib ketsa, Render'dagi botni qayta yoqish
  uchun ish stolidagi **«Render botni qaytarish»** yorlig'ini (yoki `render_qaytarish.bat` ni)
  ikki marta bosing.
- `start_bot.bat` ham xuddi shu xavfsiz oynani ochadi; bitta vaqtda faqat bitta oyna ochiladi.
- Render'dagi uyqu rejimi `.env` dagi `SLEEP_*` sozlamalari bo'yicha kompyuterdagi botga ham
  amal qiladi.
- Render boshqaruvi uchun `.env` faylida `RENDER_API_KEY`, `RENDER_SERVICE_ID` va (ixtiyoriy)
  `RENDER_HEALTH_URL` bo'lishi kerak. Ular bo'lmasa oyna Render'ni to'xtatmasdan ishga tushadi
  (avval Render'dagi botni qo'lda to'xtatish kerak bo'ladi).

### Qo'lda ishga tushirish va testlar

```powershell
cd C:\Users\aibro\kontakt_bot
pip install -r requirements.txt
python desktop.py        # xavfsiz oyna (Render'ni avtomatik to'xtatadi/qaytaradi)
python selftest.py       # 21 ta test (tarmoqsiz)
```

`python bot.py` ni faqat Render'dagi bot to'xtatilgan bo'lsa ishga tushiring.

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
| `desktop.py` | Kompyuterda ishlatish oynasi: Render'ni to'xtatish/qaytarish, botni boshqarish, `--resume` |
| `renderctl.py` | Render API orqali xizmatni suspend/resume qilish va health-check |
| `selftest.py` | 21 ta avtomatik test (tarmoqsiz) |
| `kompyuterda_ishga_tushirish.bat`, `render_qaytarish.bat`, `start_bot.bat` | Ish stolidagi yorliqlar uchun ishga tushiruvchi fayllar |
| `assets/fonts/` | PDF uchun DejaVu shriftlari (litsenziya bilan) |

## Xavfsizlik

`.env` faylida tokenlar, parol va kalitlar saqlanadi — u `.gitignore` ga kiritilgan, hech qachon
repo ga qo'shmang. `BOT_PASSWORD` faqat `.env` yoki Render Environment Variables orqali beriladi,
kodga va README ga yozilmaydi. Token yoki kalitlar chatda ko'rsatilgan bo'lsa, ularni BotFather /
provayder sozlamalarida yangilab qo'yish tavsiya etiladi.
