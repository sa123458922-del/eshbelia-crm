"""Excel exports of the reports (openpyxl). Arabic workbooks read right to left.

Each sheet has a title line (report, period, filters), the time it was made, then a table
with a frozen header and filters on. Money is a number formatted with thousands separators,
so it can be summed; percentages are plain numbers with a % header.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any, Literal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.core.clock import to_cairo, utcnow
from app.modules.reports.schemas import (
    AvailableUnit,
    CollectionsReport,
    ContractLine,
    InventoryCounts,
    InventoryReport,
    SalesReport,
)

Lang = Literal["ar", "en"]
Pair = tuple[str, str]
Kind = Literal["text", "int", "money", "pct", "date", "month", "area"]

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

FORMATS: dict[Kind, str] = {
    "text": "@",
    "int": "#,##0",
    "money": "#,##0.00",
    "pct": "0.0",
    "date": "dd/mm/yyyy",
    "month": "mm/yyyy",
    "area": "#,##0.00",
}
WIDTHS: dict[Kind, int] = {
    "text": 22,
    "int": 11,
    "money": 17,
    "pct": 9,
    "date": 13,
    "month": 11,
    "area": 11,
}

HEADER_FILL = PatternFill("solid", fgColor="1F5F55")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FILL = PatternFill("solid", fgColor="EEF3F1")
THIN = Side(style="thin", color="D0D7D5")

SOURCES: dict[str, Pair] = {
    "website": ("الموقع الإلكتروني", "Website"),
    "whatsapp": ("واتساب", "WhatsApp"),
    "facebook_ads": ("إعلانات فيسبوك", "Facebook ads"),
    "instagram_ads": ("إعلانات إنستجرام", "Instagram ads"),
    "walk_in": ("زيارة للمكتب", "Walk-in"),
    "phone_call": ("مكالمة هاتفية", "Phone call"),
    "broker": ("وسيط", "Broker"),
    "referral": ("ترشيح من عميل", "Referral"),
    "event": ("معرض/فعالية", "Event"),
}
STAGES: dict[str, Pair] = {
    "new": ("جديد", "New"),
    "contacted": ("تم التواصل", "Contacted"),
    "qualified": ("مؤهَّل", "Qualified"),
    "site_visit": ("زيارة موقع", "Site visit"),
    "negotiation": ("تفاوض", "Negotiation"),
    "reservation": ("حجز", "Reservation"),
    "contract": ("تعاقد", "Contract"),
    "won": ("تم البيع", "Won"),
    "lost": ("مغلق بدون بيع", "Lost"),
}
UNIT_TYPES: dict[str, Pair] = {
    "apartment": ("شقة", "Apartment"),
    "duplex": ("دوبلكس", "Duplex"),
    "penthouse": ("بنتهاوس", "Penthouse"),
    "roof": ("روف", "Roof unit"),
    "commercial": ("محل تجاري", "Commercial"),
}
CONTRACT_STATUS: dict[str, Pair] = {
    "draft": ("مسودة", "Draft"),
    "pending_approval": ("بانتظار الموافقة", "Awaiting approval"),
    "signed": ("موقّع", "Signed"),
    "cancellation_pending": ("قيد الإلغاء", "Cancellation pending"),
    "cancelled": ("ملغى", "Cancelled"),
}
AGING: dict[str, Pair] = {
    "1_30": ("1–30 يومًا", "1–30 days"),
    "31_60": ("31–60 يومًا", "31–60 days"),
    "61_90": ("61–90 يومًا", "61–90 days"),
    "91_plus": ("أكثر من 90 يومًا", "Over 90 days"),
}

COMPANY: Pair = ("إشبيلية للتطوير العقاري", "Eshbelia Real Estate Development")
MADE: Pair = ("أُنشئ في", "Generated")
TOTAL: Pair = ("الإجمالي", "Total")
PERIOD: Pair = ("الفترة", "Period")
AS_OF: Pair = ("حتى", "As of")
EGP: Pair = ("ج.م", "EGP")


def tr(pair: Pair, lang: Lang) -> str:
    return pair[0] if lang == "ar" else pair[1]


def name(ar: str | None, en: str | None, lang: Lang) -> str:
    return (en or ar or "—") if lang == "en" else (ar or en or "—")


def _day(value: date) -> str:
    return value.strftime("%d/%m/%Y")


@dataclass(frozen=True)
class Column:
    label: Pair
    kind: Kind = "text"
    width: int | None = None


class Book:
    """A workbook in one language, built sheet by sheet."""

    def __init__(self, lang: Lang, report: Pair, subtitle: str) -> None:
        self.lang = lang
        self.report = report
        self.subtitle = subtitle
        self.wb = Workbook()
        self._first = True

    def sheet(
        self,
        title: Pair,
        columns: Sequence[Column],
        rows: Sequence[Sequence[Any]],
        total: Sequence[Any] | None = None,
    ) -> Worksheet:
        ws = self._new_sheet(title)
        header_row = 4
        for i, column in enumerate(columns, start=1):
            cell = ws.cell(header_row, i, self._label(column))
            cell.font, cell.fill = HEADER_FONT, HEADER_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(i)].width = column.width or WIDTHS[column.kind]
        ws.row_dimensions[header_row].height = 30
        for r, values in enumerate(rows, start=header_row + 1):
            self._row(ws, r, columns, values)
        last = header_row + len(rows)
        if total is not None:
            last += 1
            self._row(ws, last, columns, total, bold=True)
        ws.freeze_panes = f"A{header_row + 1}"
        if rows:
            ws.auto_filter.ref = (
                f"A{header_row}:{get_column_letter(len(columns))}{header_row + len(rows)}"
            )
        return ws

    def pairs(self, title: Pair, items: Sequence[tuple[Pair, Any, Kind]]) -> Worksheet:
        """A two-column sheet of named figures (the summary)."""
        ws = self._new_sheet(title)
        ws.column_dimensions["A"].width = 38
        ws.column_dimensions["B"].width = 20
        for r, (label, value, kind) in enumerate(items, start=4):
            ws.cell(r, 1, tr(label, self.lang)).font = Font(bold=True)
            self._cell(ws, r, 2, value, kind)
        return ws

    def to_bytes(self) -> bytes:
        buffer = BytesIO()
        self.wb.save(buffer)
        return buffer.getvalue()

    # ------------------------------------------------------------------ internals

    def _new_sheet(self, title: Pair) -> Worksheet:
        name_ = tr(title, self.lang)[:31]
        if self._first:
            ws = self.wb.active
            assert ws is not None
            ws.title = name_
            self._first = False
        else:
            ws = self.wb.create_sheet(name_)
        ws.sheet_view.rightToLeft = self.lang == "ar"
        heading = (
            f"{tr(COMPANY, self.lang)} — {tr(self.report, self.lang)} — {tr(title, self.lang)}"
        )
        ws.cell(1, 1, heading).font = Font(bold=True, size=13)
        ws.cell(2, 1, self.subtitle).font = Font(color="555555")
        made = to_cairo(utcnow()).strftime("%d/%m/%Y %H:%M")
        ws.cell(3, 1, f"{tr(MADE, self.lang)}: {made}").font = Font(color="888888", size=9)
        return ws

    def _label(self, column: Column) -> str:
        text = tr(column.label, self.lang)
        if column.kind == "money":
            return f"{text} ({tr(EGP, self.lang)})"
        if column.kind == "pct":
            return f"{text} %"
        return text

    def _row(
        self,
        ws: Worksheet,
        r: int,
        columns: Sequence[Column],
        values: Sequence[Any],
        *,
        bold: bool = False,
    ) -> None:
        for i, (column, value) in enumerate(zip(columns, values, strict=True), start=1):
            cell = self._cell(ws, r, i, value, column.kind)
            cell.border = Border(bottom=THIN)
            if bold:
                cell.font, cell.fill = Font(bold=True), TOTAL_FILL

    def _cell(self, ws: Worksheet, r: int, c: int, value: Any, kind: Kind) -> Any:
        if isinstance(value, Decimal):
            value = float(value) if kind in ("money", "pct", "area") else value
        cell = ws.cell(r, c, value)
        if value is not None and kind != "text":
            cell.number_format = FORMATS[kind]
        if kind == "text":
            cell.alignment = Alignment(vertical="top", wrap_text=False)
        return cell


# ---------------------------------------------------------------------- sales


def sales_workbook(
    report: SalesReport, lines: Sequence[ContractLine], lang: Lang, filters: str | None
) -> bytes:
    period = f"{tr(PERIOD, lang)}: {_day(report.period.date_from)} – {_day(report.period.date_to)}"
    book = Book(lang, ("تقرير المبيعات", "Sales report"), _join(period, filters))
    t = report.totals
    book.pairs(
        ("الملخص", "Summary"),
        [
            (("العملاء المحتملون الجدد", "New leads"), t.leads, "int"),
            (("ما زالوا مفتوحين", "Still open"), t.open_leads, "int"),
            (("تم البيع", "Won"), t.won, "int"),
            (("مغلق بدون بيع", "Lost"), t.lost, "int"),
            (("نسبة التحويل %", "Conversion %"), t.conversion_pct, "pct"),
            (("معاينات تمت", "Site visits held"), t.visits_completed, "int"),
            (("عقود موقعة", "Contracts signed"), t.contracts, "int"),
            (("قيمة العقود (ج.م)", "Contracted (EGP)"), t.contracted, "money"),
            (("متوسط قيمة العقد (ج.م)", "Average deal (EGP)"), t.average_deal, "money"),
            (("عقود أُلغيت", "Contracts cancelled"), t.cancelled_contracts, "int"),
            (("قيمة العقود الملغاة (ج.م)", "Cancelled value (EGP)"), t.cancelled_value, "money"),
            (("المحصَّل (ج.م)", "Collected (EGP)"), t.collected, "money"),
        ],
    )
    leads, won, conversion = (
        Column(("العملاء", "Leads"), "int"),
        Column(("تم البيع", "Won"), "int"),
        Column(("التحويل", "Conversion"), "pct"),
    )
    book.sheet(
        ("حسب المصدر", "By source"),
        [Column(("المصدر", "Source")), leads, won, conversion],
        [[tr(SOURCES[r.source], lang), r.leads, r.won, r.conversion_pct] for r in report.by_source],
        total=[tr(TOTAL, lang), t.leads, t.won, t.conversion_pct],
    )
    book.sheet(
        ("مراحل البيع", "Funnel"),
        [
            Column(("المرحلة", "Stage")),
            Column(("وصلوا إليها", "Reached"), "int"),
            Column(("من كل العملاء", "Of all leads"), "pct"),
            Column(("من المرحلة السابقة", "Of previous stage"), "pct"),
        ],
        [
            [tr(STAGES[r.stage], lang), r.reached, r.pct_of_leads, r.pct_of_previous]
            for r in report.funnel
        ],
    )
    book.sheet(
        ("شهريًا", "Monthly"),
        [
            Column(("الشهر", "Month"), "month"),
            Column(("عقود", "Contracts"), "int"),
            Column(("قيمة العقود", "Contracted"), "money"),
            Column(("المحصَّل", "Collected"), "money"),
        ],
        [[m.month, m.contracts, m.contracted, m.collected] for m in report.monthly],
        total=[tr(TOTAL, lang), t.contracts, t.contracted, t.collected],
    )
    book.sheet(
        ("فريق المبيعات", "Salespeople"),
        [
            Column(("الموظف", "Salesperson"), width=26),
            leads,
            won,
            conversion,
            Column(("معاينات", "Visits"), "int"),
            Column(("عقود", "Contracts"), "int"),
            Column(("قيمة العقود", "Contracted"), "money"),
            Column(("المحصَّل", "Collected"), "money"),
        ],
        [
            [
                name(a.name_ar, a.name_en, lang),
                a.leads,
                a.won,
                a.conversion_pct,
                a.visits_completed,
                a.contracts,
                a.contracted,
                a.collected,
            ]
            for a in report.agents
        ],
    )
    book.sheet(
        ("أسباب الخسارة", "Lost reasons"),
        [Column(("السبب", "Reason"), width=30), Column(("العملاء", "Leads"), "int")],
        [[name(r.name_ar, r.name_en, lang), r.leads] for r in report.lost_reasons],
        total=[tr(TOTAL, lang), t.lost],
    )
    book.sheet(
        ("العقود", "Contracts"),
        [
            Column(("رقم العقد", "Contract"), width=20),
            Column(("تاريخ التوقيع", "Signed on"), "date"),
            Column(("الحالة", "Status"), width=16),
            Column(("العميل", "Client"), width=26),
            Column(("المشروع", "Project"), width=24),
            Column(("الوحدة", "Unit"), width=12),
            Column(("المصدر", "Source"), width=16),
            Column(("الموظف", "Salesperson"), width=24),
            Column(("سعر القائمة", "List price"), "money"),
            Column(("الخصم", "Discount"), "money"),
            Column(("السعر الصافي", "Net price"), "money"),
        ],
        [
            [
                c.contract_number,
                c.signed_on,
                tr(CONTRACT_STATUS.get(c.status, (c.status, c.status)), lang),
                name(c.client_ar, c.client_en, lang),
                name(c.project_ar, c.project_en, lang),
                c.unit_code,
                tr(SOURCES[c.source], lang),
                name(c.agent_ar, c.agent_en, lang) if c.agent_ar or c.agent_en else "—",
                c.list_price,
                c.discount_amount,
                c.net_price,
            ]
            for c in lines
        ],
    )
    return book.to_bytes()


# ---------------------------------------------------------------------- inventory

_STATUS_COLUMNS: list[tuple[Pair, Callable[[InventoryCounts], int]]] = [
    (("متاحة", "Available"), lambda s: s.available),
    (("محجوزة مؤقتًا", "On hold"), lambda s: s.on_hold),
    (("محجوزة", "Reserved"), lambda s: s.reserved),
    (("متعاقد عليها", "Contracted"), lambda s: s.contracted),
    (("مباعة", "Sold"), lambda s: s.sold),
    (("مُسلَّمة", "Delivered"), lambda s: s.delivered),
    (("حصة المالك", "Owner share"), lambda s: s.owner_share),
]


def _counts(s: InventoryCounts) -> list[Any]:
    return [
        s.total,
        *(get(s) for _, get in _STATUS_COLUMNS),
        s.taken,
        s.available_value,
        s.sold_value,
    ]


def inventory_workbook(
    report: InventoryReport, units: Sequence[AvailableUnit], lang: Lang, filters: str | None
) -> bytes:
    book = Book(
        lang,
        ("تقرير المخزون", "Inventory report"),
        _join(f"{tr(AS_OF, lang)}: {_day(report.as_of)}", filters),
    )
    counts = [
        Column(("إجمالي الوحدات", "Units"), "int"),
        *(Column(label, "int") for label, _ in _STATUS_COLUMNS),
        Column(("المبيع إجمالًا", "Sold (all)"), "int"),
        Column(("قيمة المتاح", "Available value"), "money"),
        Column(("قيمة المبيع (سعر القائمة)", "Sold value (list)"), "money"),
    ]
    project = Column(("المشروع", "Project"), width=26)
    book.sheet(
        ("حسب المشروع", "By project"),
        [project, *counts],
        [[name(p.project_ar, p.project_en, lang), *_counts(p)] for p in report.projects],
        total=[tr(TOTAL, lang), *_counts(report.totals)],
    )
    book.sheet(
        ("حسب نوع الوحدة", "By unit type"),
        [project, Column(("نوع الوحدة", "Unit type"), width=14), *counts],
        [
            [name(r.project_ar, r.project_en, lang), tr(UNIT_TYPES[r.unit_type], lang), *_counts(r)]
            for r in report.rows
        ],
    )
    book.sheet(
        ("الوحدات المتاحة", "Available units"),
        [
            project,
            Column(("المبنى", "Building"), width=10),
            Column(("الوحدة", "Unit"), width=12),
            Column(("النوع", "Type"), width=14),
            Column(("الدور", "Floor"), width=18),
            Column(("المساحة م²", "Area m²"), "area"),
            Column(("غرف النوم", "Bedrooms"), "int"),
            Column(("السعر", "Price"), "money"),
        ],
        [
            [
                name(u.project_ar, u.project_en, lang),
                u.building,
                u.unit_code,
                tr(UNIT_TYPES[u.unit_type], lang),
                name(u.floor_ar, u.floor_en, lang),
                u.area_m2,
                u.bedrooms,
                u.total_price,
            ]
            for u in units
        ],
    )
    return book.to_bytes()


# ---------------------------------------------------------------------- collections


def collections_workbook(report: CollectionsReport, lang: Lang, filters: str | None) -> bytes:
    book = Book(
        lang,
        ("تقرير التحصيل", "Collections report"),
        _join(f"{tr(AS_OF, lang)}: {_day(report.as_of)}", filters),
    )
    t = report.totals
    book.pairs(
        ("الملخص", "Summary"),
        [
            (("مستحق هذا الشهر (ج.م)", "Due this month (EGP)"), t.due_this_month, "money"),
            (("مدفوع منه (ج.م)", "Paid of it (EGP)"), t.paid_this_month, "money"),
            (("نسبة تحصيل الشهر %", "Month collection rate %"), t.month_rate_pct, "pct"),
            (("مستحق حتى اليوم (ج.م)", "Due to date (EGP)"), t.due_to_date, "money"),
            (("مدفوع حتى اليوم (ج.م)", "Paid to date (EGP)"), t.paid_to_date, "money"),
            (("نسبة التحصيل %", "Collection rate %"), t.collection_rate_pct, "pct"),
            (("أقساط متأخرة", "Overdue installments"), t.overdue_count, "int"),
            (("المتأخر (ج.م)", "Overdue (EGP)"), t.overdue_amount, "money"),
            (("مستحق خلال 30 يومًا (ج.م)", "Due in 30 days (EGP)"), t.due_next_30_days, "money"),
            (
                ("غرامات مستحقة (ج.م)", "Penalties outstanding (EGP)"),
                t.penalties_outstanding,
                "money",
            ),
            (("شيكات تحت التحصيل", "Pending cheques"), t.pending_cheques_count, "int"),
            (("قيمة الشيكات (ج.م)", "Pending cheques (EGP)"), t.pending_cheques_amount, "money"),
            (
                ("المقبوض هذا الشهر (ج.م)", "Received this month (EGP)"),
                t.received_this_month,
                "money",
            ),
        ],
    )
    book.sheet(
        ("أعمار المتأخرات", "Aging"),
        [
            Column(("مدة التأخير", "Days late"), width=18),
            Column(("أقساط", "Installments"), "int"),
            Column(("المبلغ", "Amount"), "money"),
        ],
        [[tr(AGING[a.bucket], lang), a.installments, a.amount] for a in report.aging],
        total=[tr(TOTAL, lang), t.overdue_count, t.overdue_amount],
    )
    book.sheet(
        ("شهريًا", "Monthly"),
        [
            Column(("الشهر", "Month"), "month"),
            Column(("المستحق", "Due"), "money"),
            Column(("المدفوع", "Paid"), "money"),
            Column(("نسبة التحصيل", "Collection rate"), "pct"),
        ],
        [[m.month, m.due, m.paid, m.rate_pct] for m in report.monthly],
    )
    book.sheet(
        ("العقود المتأخرة", "Overdue contracts"),
        [
            Column(("رقم العقد", "Contract"), width=20),
            Column(("العميل", "Client"), width=26),
            Column(("المشروع", "Project"), width=24),
            Column(("الوحدة", "Unit"), width=12),
            Column(("أقساط متأخرة", "Installments"), "int"),
            Column(("المتأخر", "Overdue"), "money"),
            Column(("أقدم استحقاق", "Oldest due"), "date"),
            Column(("أيام التأخير", "Days late"), "int"),
        ],
        [
            [
                c.contract_number,
                name(c.client_ar, c.client_en, lang),
                name(c.project_ar, c.project_en, lang),
                c.unit_code,
                c.installments,
                c.amount,
                c.oldest_due_date,
                c.days_overdue,
            ]
            for c in report.overdue_contracts
        ],
    )
    return book.to_bytes()


def _join(first: str, second: str | None) -> str:
    return first if not second else f"{first} · {second}"


def filename(report: str, lang: Lang, when: datetime | None = None) -> str:
    stamp = to_cairo(when or utcnow()).strftime("%Y-%m-%d")
    return f"eshbelia-{report}-{lang}-{stamp}.xlsx"
