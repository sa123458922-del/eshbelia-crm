"""The client statement as a PDF, in Arabic (right to left) or English.

reportlab doesn't shape Arabic itself: every Arabic string goes through ``arabic_reshaper``
(joined letter forms) and ``python-bidi`` (visual order) before it is drawn, and tables are
laid out with their columns reversed. The font must have Arabic glyphs: ``PDF_FONT_PATH``
when set, else the first of DejaVu Sans / Noto (Linux image, see the Dockerfile) or Arial /
Tahoma (Windows) that exists.
"""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path

import arabic_reshaper
from bidi import get_display
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.clock import to_cairo
from app.modules.finance.schemas import Statement

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
)
FONT = "StatementFont"
INK = colors.HexColor("#1f2937")
MUTED = colors.HexColor("#6b7280")
RULE = colors.HexColor("#d1d5db")
HEAD = colors.HexColor("#f3f4f6")

LABELS: dict[str, tuple[str, str]] = {
    "company": ("إشبيلية للتطوير العقاري", "Eshbelia Real Estate Development"),
    "title": ("كشف حساب عميل", "Client statement"),
    "as_of": ("حتى تاريخ", "As of"),
    "contract": ("رقم العقد", "Contract"),
    "status": ("حالة العقد", "Status"),
    "client": ("العميل", "Client"),
    "phone": ("الهاتف", "Phone"),
    "former": ("المشترون السابقون", "Former buyers"),
    "until": ("حتى", "until"),
    "unit": ("الوحدة", "Unit"),
    "project": ("المشروع", "Project"),
    "signed": ("تاريخ التوقيع", "Signed"),
    "list_price": ("سعر القائمة", "List price"),
    "discount": ("الخصم", "Discount"),
    "net_price": ("صافي السعر", "Net price"),
    "maintenance": ("وديعة الصيانة", "Maintenance deposit"),
    "plan_total": ("إجمالي الخطة", "Plan total"),
    "paid": ("المدفوع", "Paid"),
    "outstanding": ("المتبقي", "Outstanding"),
    "overdue": ("متأخرات", "Overdue"),
    "penalties": ("غرامات تأخير مستحقة", "Late penalties due"),
    "charges": ("رسوم أخرى مستحقة", "Other charges due"),
    "pending_cheques": ("شيكات تحت التحصيل", "Cheques pending"),
    "next_due": ("القسط القادم", "Next installment"),
    "schedule": ("جدول الأقساط", "Installment schedule"),
    "payments": ("المدفوعات", "Payments"),
    "charge_list": ("الغرامات والرسوم", "Penalties and charges"),
    "seq": ("#", "#"),
    "kind": ("النوع", "Type"),
    "due_date": ("تاريخ الاستحقاق", "Due date"),
    "amount": ("المبلغ", "Amount"),
    "penalty": ("غرامة", "Penalty"),
    "state": ("الحالة", "Status"),
    "receipt": ("رقم الإيصال", "Receipt"),
    "date": ("التاريخ", "Date"),
    "method": ("طريقة الدفع", "Method"),
    "waived": ("معفى", "Waived"),
    "none": ("لا يوجد", "None"),
    "fully_paid": ("تم السداد بالكامل", "Fully paid"),
    "footer": (
        "هذا الكشف صادر من نظام إشبيلية ولا يحتاج إلى توقيع.",
        "Issued by the Eshbelia system; no signature required.",
    ),
}
ENUMS: dict[str, tuple[str, str]] = {
    "down_payment": ("مقدم", "Down payment"),
    "installment": ("قسط", "Installment"),
    "delivery": ("دفعة الاستلام", "On delivery"),
    "maintenance": ("وديعة صيانة", "Maintenance"),
    "other": ("أخرى", "Other"),
    "pending": ("مستحق", "Pending"),
    "partially_paid": ("مدفوع جزئيًا", "Partly paid"),
    "paid": ("مدفوع", "Paid"),
    "overdue": ("متأخر", "Overdue"),
    "waived": ("معفى", "Waived"),
    "cancelled": ("ملغي", "Cancelled"),
    "open": ("مستحقة", "Open"),
    "late_penalty": ("غرامة تأخير", "Late penalty"),
    "transfer_fee": ("رسوم تنازل", "Transfer fee"),
    "admin_fee": ("رسوم إدارية", "Admin fee"),
    "receipt": ("تحصيل", "Receipt"),
    "refund": ("استرداد", "Refund"),
    "reversal": ("إلغاء قيد", "Reversal"),
    "cash": ("نقدي", "Cash"),
    "bank_transfer": ("تحويل بنكي", "Bank transfer"),
    "cheque": ("شيك", "Cheque"),
    "card": ("بطاقة", "Card"),
    "instapay": ("إنستاباي", "InstaPay"),
    "cleared": ("تم التحصيل", "Cleared"),
    "bounced": ("مرتد", "Bounced"),
    "draft": ("مسودة", "Draft"),
    "pending_approval": ("بانتظار الموافقة", "Pending approval"),
    "signed": ("موقّع", "Signed"),
    "cancellation_pending": ("قيد الإلغاء", "Cancellation pending"),
}


@cache
def _font() -> str:
    """Register the first usable font once; fall back to Helvetica (no Arabic)."""
    configured = os.environ.get("PDF_FONT_PATH")
    for candidate in (configured, *FONT_CANDIDATES):
        if candidate and Path(candidate).is_file():
            pdfmetrics.registerFont(TTFont(FONT, candidate))
            return FONT
    return "Helvetica"  # pragma: no cover - every supported image ships a font


def money(value: Decimal | None) -> str:
    return "—" if value is None else f"{value:,.2f}"


def day(value: date | datetime | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        value = to_cairo(value).date()
    return value.strftime("%d/%m/%Y")


class Writer:
    def __init__(self, lang: str) -> None:
        self.ar = lang == "ar"
        self.font = _font()
        align = TA_RIGHT if self.ar else TA_LEFT
        self.body = ParagraphStyle("body", fontName=self.font, fontSize=9, leading=12,
                                   alignment=align, textColor=INK)  # fmt: skip
        self.small = ParagraphStyle("small", parent=self.body, fontSize=8, textColor=MUTED)
        self.h1 = ParagraphStyle("h1", parent=self.body, fontSize=16, leading=20,
                                 alignment=TA_CENTER)  # fmt: skip
        self.h2 = ParagraphStyle("h2", parent=self.body, fontSize=11, leading=15,
                                 spaceBefore=8, spaceAfter=4)  # fmt: skip
        self.cell = ParagraphStyle("cell", parent=self.body, fontSize=8, leading=10)

    def text(self, value: str) -> str:
        return get_display(arabic_reshaper.reshape(value)) if self.ar else value

    def label(self, key: str) -> str:
        return self.text(LABELS[key][0 if self.ar else 1])

    def enum(self, value: str | None) -> str:
        if value is None:
            return "—"
        pair = ENUMS.get(value)
        return self.text(pair[0 if self.ar else 1]) if pair else value

    def name(self, ar: str | None, en: str | None) -> str:
        chosen = (ar or en) if self.ar else (en or ar)
        return self.text(chosen or "—")

    def p(self, value: str, style: ParagraphStyle | None = None) -> Paragraph:
        return Paragraph(value.replace("&", "&amp;").replace("<", "&lt;"), style or self.body)

    def row(self, cells: Sequence[str]) -> list[Paragraph]:
        ordered = list(reversed(cells)) if self.ar else list(cells)
        return [self.p(c, self.cell) for c in ordered]

    def table(
        self, header: Sequence[str], rows: Sequence[Sequence[str]], widths: Sequence[float]
    ) -> Table:
        data = [self.row(header), *(self.row(r) for r in rows)]
        col_widths = list(reversed(widths)) if self.ar else list(widths)
        table = Table(data, colWidths=col_widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), HEAD),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.25, RULE),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        return table

    def facts(self, pairs: Sequence[tuple[str, str]], width: float) -> Table:
        """Label / value pairs, two per row."""
        rows: list[list[str]] = []
        for i in range(0, len(pairs), 2):
            chunk = list(pairs[i : i + 2])
            while len(chunk) < 2:
                chunk.append(("", ""))
            rows.append([chunk[0][0], chunk[0][1], chunk[1][0], chunk[1][1]])
        quarter = width / 4
        data = [self.row(r) for r in rows]
        table = Table(data, colWidths=[quarter] * 4)
        label_cols = (1, 3) if self.ar else (0, 2)
        style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
        style += [("TEXTCOLOR", (c, 0), (c, -1), MUTED) for c in label_cols]
        table.setStyle(TableStyle(style))
        return table


def render(statement: Statement, lang: str = "ar") -> bytes:
    w = Writer(lang)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
        bottomMargin=16 * mm, title=f"{statement.contract_number}", author="Eshbelia CRM",
    )  # fmt: skip
    width = doc.width
    s, t = statement, statement.totals
    story: list[object] = [
        w.p(w.label("company"), w.small),
        w.p(w.label("title"), w.h1),
        w.p(f"{w.label('as_of')} {day(s.as_of)}", w.small),
        Spacer(1, 4 * mm),
    ]
    unit = " / ".join(x for x in (s.building_code, s.unit_code) if x) or "—"
    story.append(
        w.facts(
            [
                (w.label("contract"), s.contract_number),
                (w.label("status"), w.enum(s.contract_status.value)),
                (w.label("client"), w.name(s.client_name_ar, s.client_name_en)),
                (w.label("phone"), s.client_phone or "—"),
                *([(w.label("former"), _former(w, s))] if s.former_parties else []),
                (w.label("project"), w.name(s.project_name_ar, s.project_name_en)),
                (w.label("unit"), unit),
                (w.label("signed"), day(s.signed_at)),
                (w.label("fully_paid"), day(s.fully_paid_at)),
            ],
            width,
        )
    )
    story += [Spacer(1, 3 * mm), w.p(w.label("outstanding"), w.h2)]
    next_due = f"{money(t.next_due_amount)} — {day(t.next_due_date)}" if t.next_due_date else "—"
    story.append(
        w.facts(
            [
                (w.label("list_price"), money(s.list_price)),
                (w.label("discount"), money(s.discount_amount)),
                (w.label("net_price"), money(s.net_price)),
                (w.label("maintenance"), money(s.maintenance_deposit)),
                (w.label("plan_total"), money(t.plan_total)),
                (w.label("paid"), money(t.paid)),
                (w.label("outstanding"), money(t.outstanding)),
                (w.label("overdue"), money(t.overdue)),
                (w.label("penalties"), money(t.penalties_outstanding)),
                (w.label("charges"), money(t.charges_outstanding)),
                (w.label("pending_cheques"), money(t.pending_cheques)),
                (w.label("next_due"), next_due),
            ],
            width,
        )
    )

    story.append(w.p(w.label("schedule"), w.h2))
    if s.installments:
        story.append(
            w.table(
                [w.label(k) for k in ("seq", "kind", "due_date", "amount", "paid", "penalty",
                                      "state")],
                [
                    [str(i.seq), w.enum(i.kind.value) if not i.label else w.text(i.label),
                     day(i.due_date), money(i.amount), money(i.paid_amount),
                     money(i.penalty_outstanding) if i.penalty_outstanding else "—",
                     w.enum(i.status.value)]
                    for i in s.installments
                ],
                _widths(width, (0.06, 0.18, 0.15, 0.16, 0.16, 0.12, 0.17)),
            )
        )  # fmt: skip
    else:
        story.append(w.p(w.label("none"), w.small))

    story.append(w.p(w.label("payments"), w.h2))
    if s.payments:
        story.append(
            w.table(
                [w.label(k) for k in ("receipt", "date", "kind", "method", "amount", "state")],
                [
                    [p.receipt_number, day(p.paid_on), w.enum(p.kind.value),
                     w.enum(p.method.value), money(p.amount),
                     w.enum(p.cheque_status.value) if p.cheque_status else "—"]
                    for p in s.payments
                ],
                _widths(width, (0.24, 0.14, 0.14, 0.16, 0.16, 0.16)),
            )
        )  # fmt: skip
    else:
        story.append(w.p(w.label("none"), w.small))

    if s.charges:
        story.append(w.p(w.label("charge_list"), w.h2))
        story.append(
            w.table(
                [w.label(k) for k in ("kind", "due_date", "amount", "paid", "waived",
                                      "outstanding")],
                [
                    [w.enum(c.kind.value)
                     + (f" #{c.installment_seq}" if c.installment_seq else ""),
                     day(c.due_date), money(c.amount), money(c.paid_amount),
                     money(c.waived_amount), money(c.outstanding)]
                    for c in s.charges
                ],
                _widths(width, (0.24, 0.15, 0.15, 0.15, 0.15, 0.16)),
            )
        )  # fmt: skip

    story += [Spacer(1, 6 * mm), w.p(w.label("footer"), w.small)]
    doc.build(story, onFirstPage=_page_number(w), onLaterPages=_page_number(w))
    return buffer.getvalue()


def _former(w: Writer, s: Statement) -> str:
    """Who owned the contract before a transfer, and until when."""
    until = LABELS["until"][0 if w.ar else 1]
    names = (
        f"{((p.name_ar or p.name_en) if w.ar else (p.name_en or p.name_ar)) or '—'} "
        f"({until} {day(p.valid_to)})"
        for p in s.former_parties
    )
    return w.text(("، " if w.ar else ", ").join(names))


def _widths(total: float, shares: Sequence[float]) -> list[float]:
    return [total * share for share in shares]


def _page_number(w: Writer) -> Callable[[object, object], None]:
    def draw(canvas: object, doc: object) -> None:
        canvas.saveState()  # type: ignore[attr-defined]
        canvas.setFont(w.font, 7)  # type: ignore[attr-defined]
        canvas.setFillColor(MUTED)  # type: ignore[attr-defined]
        canvas.drawCentredString(A4[0] / 2, 8 * mm, str(doc.page))  # type: ignore[attr-defined]
        canvas.restoreState()  # type: ignore[attr-defined]

    return draw
