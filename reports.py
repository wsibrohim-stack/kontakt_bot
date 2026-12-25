# -*- coding: utf-8 -*-
"""Hisobot matni va fayl eksporti: Excel (.xlsx), Word (.docx), PDF (.pdf)."""
from __future__ import annotations

import html
import io
from datetime import date
from xml.sax.saxutils import escape as xml_escape

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import config
import names as funny_names

UZ_MONTHS = [
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
]
UZ_WEEKDAYS = [
    "Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba",
]

HEADERS = ["№", "Nomi", "Telefon raqam", "Telegram (lichkasi)", "Qo'shilgan vaqt"]

REPORT_LIMIT = 3500  # Telegram 4096 belgidan himoya uchun zaxira chegara

REPORT_FOOTER = (
    "\n━━━━━━━━━━━━━━━━━━━━━━\n"
    "📎 <i>Fayl ko'rinishida yuklab olish uchun quyidagi tugmalarni bosing.</i>"
)

CONT_HEADER = (
    "📊 <b>Kontaktlar hisoboti</b> <i>(davomi)</i>\n"
    "━━━━━━━━━━━━━━━━━━━━━━\n"
)


# --------------------------------------------------------------------------
# Umumiy yordamchilar
# --------------------------------------------------------------------------

def date_label(day: str) -> str:
    """'2026-12-25' -> '25-dekabr 2026, Juma'."""
    try:
        d = date.fromisoformat(day)
    except (ValueError, TypeError):
        return str(day)
    return f"{d.day}-{UZ_MONTHS[d.month - 1]} {d.year}, {UZ_WEEKDAYS[d.weekday()]}"


def short_date(day: str) -> str:
    try:
        d = date.fromisoformat(day)
    except (ValueError, TypeError):
        return str(day)
    return f"{d.day}-{UZ_MONTHS[d.month - 1]} {d.year}"


def format_time(created_at: str) -> str:
    s = str(created_at or "")
    return s[11:16] if len(s) >= 16 else s


def display_name(row: dict) -> str:
    funny = (row.get("funny_name") or "").strip()
    original = (row.get("original_name") or "").strip()
    return funny or original or "Noma'lum"


def _username(row: dict) -> str:
    return (row.get("username") or "").strip().lstrip("@")


def _known_original(row: dict) -> str:
    original = (row.get("original_name") or "").strip()
    return "" if original in ("", "Noma'lum") else original


def export_name(row: dict) -> str:
    """Fayl uchun ism: Telegram ismi (yoki username), qavs ichida kulgili nom.

    Misollar:
      • kulgili nom bor: "Vali Karimov (Tarvuzquloq)"
      • username bor:    "Ali Valiyev" (username alohida ustunda)
      • faqat raqam:     "+998901234567" (ism ham, username ham noma'lum)
    """
    original = _known_original(row)
    funny = (row.get("funny_name") or "").strip()
    username = _username(row)
    phone = (row.get("phone") or "").strip()
    if funny:
        if original and original.lower() != funny.lower():
            return f"{original} ({funny})"
        return funny
    if original:
        return original
    if username:
        return f"@{username}"
    return phone or "Noma'lum"


def _table_rows(rows: list[dict]) -> list[list[str]]:
    """Eksport jadvallari uchun qatorlar: №, Nomi, Telefon, Lichkasi, Vaqt."""
    out: list[list[str]] = []
    for i, r in enumerate(rows, 1):
        out.append([
            str(i),
            export_name(r),
            (r.get("phone") or "—").strip(),
            f"@{_username(r)}" if _username(r) else "—",
            format_time(r.get("created_at") or ""),
        ])
    return out


# --------------------------------------------------------------------------
# Matnli hisobot (Telegram HTML)
# --------------------------------------------------------------------------

def _entry_block(index: int, row: dict) -> str:
    e = html.escape
    original = _known_original(row)
    funny = (row.get("funny_name") or "").strip()
    uname = _username(row)
    phone_raw = (row.get("phone") or "—").strip()
    phone = e(phone_raw)
    time_txt = e(format_time(row.get("created_at") or ""))

    if funny:
        icon = funny_names.emoji_for(funny)
        line2 = f"🔗 Lichkasi: @{e(uname)}" if uname else "🔗 Lichkasi: yo'q"
        return (
            f"<b>{index}.</b> {icon} <b>{e(funny)}</b> — 🕒 <b>{time_txt}</b>\n"
            f"📞 <code>{phone}</code>\n{line2}"
        )
    if original:
        line2 = f"🔗 Lichkasi: @{e(uname)}" if uname else "🔗 Lichkasi: yo'q"
        return (
            f"<b>{index}.</b> 👤 <b>{e(original)}</b> — 🕒 <b>{time_txt}</b>\n"
            f"📞 <code>{phone}</code>\n{line2}"
        )
    if uname:
        # Ism noma'lum, lekin username bor — nick raqamdan oldin ko'rsatiladi
        return (
            f"<b>{index}.</b> 🔗 <b>@{e(uname)}</b> — 🕒 <b>{time_txt}</b>\n"
            f"📞 <code>{phone}</code>"
        )
    # Na ism, na username — raqamning o'zi sarlavha bo'ladi
    return f"<b>{index}.</b> 📞 <b>{phone}</b> — 🕒 <b>{time_txt}</b>"


def split_chunks(header: str, blocks: list[str], footer: str,
                 limit: int = REPORT_LIMIT) -> list[str]:
    chunks: list[str] = []
    current = header
    for block in blocks:
        addition = "\n\n" + block if not current.endswith("\n") else "\n" + block
        if len(current) + len(addition) > limit and current.strip():
            chunks.append(current)
            current = CONT_HEADER + "\n" + block
        else:
            current += addition
    if not footer:
        if current.strip():
            chunks.append(current)
        return chunks
    if len(current) + len(footer) <= limit:
        chunks.append(current + footer)
    else:
        chunks.append(current)
        chunks.append(footer.lstrip("\n"))
    return chunks


def build_report(rows: list[dict], day: str) -> list[str]:
    """Bugungi kontaktlar ro'yxatini Telegram HTML bo'laklari sifatida qaytaradi."""
    header = (
        "📊 <b>BUGUNGI KONTAKTLAR HISOBOTI</b>\n"
        f"📅 <i>{html.escape(date_label(day))}</i>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Jami: <b>{len(rows)} ta kontakt</b>\n"
    )
    blocks = [_entry_block(i, r) for i, r in enumerate(rows, 1)]
    legend = (
        "\n\nℹ️ <i>😄 belgisi — lichkasi (username) yo'q, kulgili nom berilgan kontaktlar.</i>"
    )
    chunks = split_chunks(header, blocks, legend + REPORT_FOOTER)
    return chunks


def build_help(sleep_enabled: bool, sleep_start: str, sleep_end: str,
               ai_on: bool, tz_name: str = "Asia/Tashkent") -> str:
    """Yordam tugmasi matni."""
    if sleep_enabled:
        sleep_line = (
            f"🌙 <b>Uyqu rejimi:</b> har kuni <b>{html.escape(sleep_start)} – "
            f"{html.escape(sleep_end)}</b> oralig'ida bot uxlaydi va xabarlarga "
            "javob bermaydi (vaqt mintaqasi: Toshkent)."
        )
    else:
        sleep_line = "🌙 <b>Uyqu rejimi:</b> o'chirilgan — bot kechayu kunduz javob beradi."
    ai_line = (
        "🧠 <b>Intellekt:</b> ulangan ✅ — savol yozsangiz, sun'iy intellekt javob beradi."
        if ai_on else
        "🧠 <b>Intellekt:</b> hozircha sozlanmagan ⚠️ (AI kaliti kiritilmagan)."
    )
    return (
        "❓ <b>YORDAM — KONTAKT BOT</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "📇 <b>Kontakt kartasi yuborish:</b>\n"
        "📎 (skrepka) → Kontakt → kerakli odamni tanlang:\n"
        "• 🔗 Lichkasi (username) topilsa — @username va «Lichkasini ochish» havolasini beraman;\n"
        "• 😄 Lichkasi topilmasa — kontaktni saqlab, chatda faqat kulgili nom bilan qaytarib "
        "beraman (lichkasini ochish uchun bitta tugma bilan).\n\n"
        "📞 <b>Telefon raqami yozish (matn):</b>\n"
        "Raqam <b>vaqti bilan hisobotga qo'shiladi</b> (kontakt kartasi yuborilmaydi). "
        "«📂 Lichkani avtomatik ochish» yoqilgan bo'lsa, bot raqam kelishi bilan lichkani "
        "avtomatik tekshiradi: ilgari saqlangan kontaktlar yoki ochiq Telegram sahifasidan "
        "ism/username topilsa — ular raqamdan oldin yoziladi; topilmasa ham raqam hisobotda "
        "qoladi va «👤 Lichkasini ochish» tugmasi beriladi.\n"
        "📂 <b>Lichkani avtomatik ochish:</b> menyudagi shu tugmani bossangiz "
        "«Yoqish» va «O'chirish» tugmalari chiqadi. O'chirilganda bot lichkani tekshirmaydi "
        "va tugma bermaydi — faqat raqamni hisobotga qo'shadi.\n"
        "⚠️ Bir xil raqam <b>2-marta</b> yuborilsa, bot matn ko'rinishida ogohlantiradi "
        "va uni hisobotga qayta qo'shmaydi (avvalgi vaqt saqlanadi).\n"
        "ℹ️ <i>Agar raqam Telegram'da ro'yxatdan o'tmagan bo'lsa, tugma bosilganda "
        "Telegram «Bu nomerga Telegram ochilmagan» yoki «Пользователь … не найден» deb "
        "xabar beradi — bu raqamda Telegram hisobi yo'qligini bildiradi. Bot qurilmangizda "
        "lichkani o'zi majburan ochib bera olmaydi (Telegram ruxsat bermaydi).</i>\n\n"
        "📊 <b>Hisobot:</b>\n"
        "«📊 Hisobot» tugmasini bosing — bugungi kontaktlar ro'yxati chiqadi: kulgili nomli "
        "kontaktlar chatda faqat kulgili nomi bilan ko'rinadi. Ro'yxat tagidagi tugmalar "
        "orqali uni <b>Excel</b>, <b>Word</b> yoki <b>PDF</b> faylga aylantirish mumkin.\n\n"
        "📎 <b>Fayl so'rash:</b>\n"
        "«excel», «word», «pdf» yoki «hujjat» deb yozsangiz ham bugungi hisobotni "
        "shu formatda fayl qilib beraman. Faylda esa Telegram ismi yoki username, "
        "qavs ichida esa kulgili nom ko'rsatiladi.\n\n"
        f"{ai_line}\n\n"
        f"{sleep_line}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>Kontakt kartasi ham, matn ko'rinishidagi telefon raqami ham hisobotga qo'shiladi.</i>"
    )


# --------------------------------------------------------------------------
# Excel (.xlsx)
# --------------------------------------------------------------------------

def export_xlsx(rows: list[dict], day: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Kontaktlar"
    ws.sheet_properties.tabColor = "0F766E"
    ws.sheet_view.showGridLines = False

    data = _table_rows(rows)
    cols = len(HEADERS)

    thin = Side(style="thin", color="C9D6D4")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Sarlavha
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=cols)
    c = ws.cell(row=1, column=1, value=f"KONTAKTLAR HISOBOTI — {date_label(day)}")
    c.font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    c.fill = PatternFill("solid", fgColor="0F3D3A")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=cols)
    c = ws.cell(row=2, column=1,
                value=f"Jami: {len(rows)} ta kontakt  •  {date_label(day)}")
    c.font = Font(name="Calibri", size=10, italic=True, color="475569")
    c.fill = PatternFill("solid", fgColor="E6F2F0")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[3].height = 6

    header_row = 4
    for col, title in enumerate(HEADERS, 1):
        cell = ws.cell(row=header_row, column=col, value=title)
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0F766E")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[header_row].height = 24

    for i, values in enumerate(data, 1):
        r = header_row + i
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=r, column=col, value=value)
            cell.font = Font(name="Calibri", size=10, bold=(col == 2),
                             color="0F172A")
            cell.alignment = Alignment(
                horizontal="center" if col in (1, 5) else "left",
                vertical="center", wrap_text=col in (2, 4),
            )
            if i % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F0F7F6")
            cell.border = border
            if col == 3:
                cell.number_format = "@"

    widths = [6, 40, 22, 25, 19]
    for idx, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = (
        f"A{header_row}:{get_column_letter(cols)}{header_row + max(1, len(data))}"
    )

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


# --------------------------------------------------------------------------
# Word (.docx)
# --------------------------------------------------------------------------

def _shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def _docx_cell_text(cell, text: str, *, bold: bool = False, color: RGBColor | None = None,
                    align=WD_ALIGN_PARAGRAPH.LEFT, size: float = 9) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    run = p.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "Calibri"
    if color is not None:
        run.font.color.rgb = color


def export_docx(rows: list[dict], day: str) -> bytes:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.6)
    section.bottom_margin = Cm(1.6)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)

    teal = RGBColor(0x0F, 0x3D, 0x3A)
    grey = RGBColor(0x47, 0x55, 0x69)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("KONTAKTLAR HISOBOTI")
    run.bold = True
    run.font.size = Pt(18)
    run.font.color.rgb = teal
    run.font.name = "Calibri"

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"{date_label(day)}   •   Jami: {len(rows)} ta kontakt")
    run.font.size = Pt(10.5)
    run.font.color.rgb = grey
    run.italic = True

    data = _table_rows(rows)
    table = doc.add_table(rows=1, cols=len(HEADERS))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = [Cm(0.9), Cm(5.9), Cm(3.8), Cm(3.6), Cm(3.2)]

    hdr = table.rows[0].cells
    for i, title in enumerate(HEADERS):
        _docx_cell_text(hdr[i], title, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF),
                        align=WD_ALIGN_PARAGRAPH.CENTER)
        _shade_cell(hdr[i], "0F766E")
        hdr[i].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        hdr[i].width = widths[i]

    for row_idx, values in enumerate(data):
        cells = table.add_row().cells
        for i, value in enumerate(values):
            _docx_cell_text(
                cells[i], value, bold=(i == 1),
                align=WD_ALIGN_PARAGRAPH.CENTER if i in (0, 4) else WD_ALIGN_PARAGRAPH.LEFT,
            )
            cells[i].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            cells[i].width = widths[i]
            if row_idx % 2 == 1:
                _shade_cell(cells[i], "F0F7F6")

    for i, width in enumerate(widths):
        table.columns[i].width = width
        for cell in table.columns[i].cells:
            cell.width = width

    doc.add_paragraph()
    foot = doc.add_paragraph()
    foot.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = foot.add_run(f"Kontakt bot tomonidan yaratildi  •  {date_label(day)}")
    run.font.size = Pt(8)
    run.italic = True
    run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    bio = io.BytesIO()
    doc.save(bio)
    return bio.getvalue()


# --------------------------------------------------------------------------
# PDF (.pdf)
# --------------------------------------------------------------------------

_FONTS_READY = False


def _register_pdf_fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY and "DejaVuSans" in pdfmetrics.getRegisteredFontNames():
        return
    font_dir = config.BASE_DIR / "assets" / "fonts"
    pdfmetrics.registerFont(TTFont("DejaVuSans", str(font_dir / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", str(font_dir / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily(
        "DejaVuSans", normal="DejaVuSans", bold="DejaVuSans-Bold",
        italic="DejaVuSans", boldItalic="DejaVuSans-Bold",
    )
    _FONTS_READY = True


def export_pdf(rows: list[dict], day: str) -> bytes:
    _register_pdf_fonts()

    dark = colors.HexColor("#0F3D3A")
    muted = colors.HexColor("#475569")
    text_color = colors.HexColor("#0F172A")
    line_color = colors.HexColor("#B8CFCC")
    teal = colors.HexColor("#0F766E")
    zebra = colors.HexColor("#F0F7F6")

    title_style = ParagraphStyle(
        "ReportTitle", fontName="DejaVuSans-Bold", fontSize=17, leading=22,
        textColor=dark, spaceAfter=4, alignment=1,
    )
    sub_style = ParagraphStyle(
        "ReportSub", fontName="DejaVuSans", fontSize=10, leading=14,
        textColor=muted, alignment=1, spaceAfter=12,
    )
    head_style = ParagraphStyle(
        "ReportHead", fontName="DejaVuSans-Bold", fontSize=8.3, leading=11,
        textColor=colors.white, alignment=1,
    )
    cell_style = ParagraphStyle(
        "ReportCell", fontName="DejaVuSans", fontSize=8.2, leading=11,
        textColor=text_color,
    )
    cell_bold = ParagraphStyle("ReportCellBold", parent=cell_style, fontName="DejaVuSans-Bold")
    cell_center = ParagraphStyle("ReportCellCenter", parent=cell_style, alignment=1)
    note_style = ParagraphStyle(
        "ReportNote", fontName="DejaVuSans", fontSize=8, leading=11, textColor=muted,
    )

    def P(text: str, style: ParagraphStyle) -> Paragraph:
        safe = xml_escape(str(text)).replace("\n", "<br/>")
        return Paragraph(safe, style)

    data: list[list] = [[P(h, head_style) for h in HEADERS]]
    for values in _table_rows(rows):
        data.append([
            P(values[0], cell_center),
            P(values[1], cell_bold),
            P(values[2], cell_style),
            P(values[3], cell_style),
            P(values[4], cell_center),
        ])

    col_widths = [9 * mm, 59 * mm, 37 * mm, 41 * mm, 32 * mm]  # 178 mm
    table = Table(data, colWidths=col_widths, repeatRows=1)
    commands = [
        ("BACKGROUND", (0, 0), (-1, 0), teal),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, line_color),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(1, len(data)):
        if i % 2 == 0:
            commands.append(("BACKGROUND", (0, i), (-1, i), zebra))
    table.setStyle(TableStyle(commands))

    story = [
        Paragraph("KONTAKTLAR HISOBOTI", title_style),
        Paragraph(xml_escape(f"{date_label(day)}   •   Jami: {len(rows)} ta kontakt"), sub_style),
        table,
        Spacer(1, 10),
        Paragraph(
            xml_escape(
                "Izoh: qavs ichidagi nom — botning kulgili taxallusi; "
                "username bo'lsa, u «Telegram (lichkasi)» ustunida ko'rsatiladi."
            ),
            note_style,
        ),
    ]

    bio = io.BytesIO()
    doc = SimpleDocTemplate(
        bio, pagesize=A4,
        leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=15 * mm, bottomMargin=18 * mm,
        title=f"Kontaktlar hisoboti — {date_label(day)}",
        author="Kontakt bot",
        subject="Bugungi kontaktlar hisoboti",
    )

    def footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("DejaVuSans", 7.5)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(16 * mm, 10 * mm, f"Kontakt bot  •  {date_label(day)}")
        canvas.drawRightString(A4[0] - 16 * mm, 10 * mm, f"{doc_obj.page}-bet")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return bio.getvalue()


# --------------------------------------------------------------------------
# Umumiy eksport
# --------------------------------------------------------------------------

EXPORT_FORMATS: dict[str, tuple[str, str, str]] = {
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
             "xlsx", "📗 Excel fayl"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "docx", "📝 Word fayl"),
    "pdf": ("application/pdf", "pdf", "📄 PDF fayl"),
}


def export_filename(day: str, fmt: str) -> str:
    ext = EXPORT_FORMATS[fmt][1]
    return f"kontaktlar_{day}.{ext}"


def build_export(rows: list[dict], day: str, fmt: str) -> tuple[bytes, str, str, str]:
    """(fayl baytlari, fayl nomi, mime turi, chiroyli nom) qaytaradi."""
    if fmt not in EXPORT_FORMATS:
        raise ValueError(f"Noma'lum format: {fmt}")
    if fmt == "xlsx":
        data = export_xlsx(rows, day)
    elif fmt == "docx":
        data = export_docx(rows, day)
    else:
        data = export_pdf(rows, day)
    mime, _ext, label = EXPORT_FORMATS[fmt]
    return data, export_filename(day, fmt), mime, label
