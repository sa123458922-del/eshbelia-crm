"""Phase 10: report helpers and workbooks, without a database."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any

import pytest
from openpyxl import load_workbook

from app.core.errors import ValidationFailed
from app.modules.inventory.models import UnitType
from app.modules.leads.models import LeadSource, LeadStage
from app.modules.reports import excel
from app.modules.reports.schemas import (
    CollectionsReport,
    CollectionsTotals,
    InventoryCounts,
    InventoryReport,
    Period,
    SalesReport,
    SalesTotals,
)
from app.modules.reports.service import (
    AGING,
    add_months,
    money,
    months_between,
    pct,
    resolve_period,
)
from app.modules.sales.models import ContractStatus

ZERO = Decimal("0.00")


def test_months() -> None:
    assert add_months(date(2026, 12, 24), 1) == date(2027, 1, 1)
    assert add_months(date(2026, 1, 31), -1) == date(2025, 12, 1)
    assert add_months(date(2026, 3, 15), -11) == date(2025, 4, 1)
    assert months_between(date(2026, 11, 20), date(2027, 2, 1)) == [
        date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1),
    ]  # fmt: skip
    assert months_between(date(2026, 5, 2), date(2026, 5, 30)) == [date(2026, 5, 1)]


def test_percentages_and_money() -> None:
    assert pct(1, 3) == Decimal("33.3")
    assert pct(2, 3) == Decimal("66.7")
    assert pct(Decimal(5), 0) is None
    assert pct(0, 4) == Decimal("0.0")
    assert str(money(None)) == "0.00"
    assert str(money(Decimal("12.345"))) == "12.35"


def test_period_defaults_and_limits() -> None:
    today = date(2026, 12, 24)
    assert resolve_period(None, None, today) == (date(2026, 1, 1), today)
    assert resolve_period(None, date(2026, 6, 10), today) == (date(2025, 7, 1), date(2026, 6, 10))
    assert resolve_period(date(2026, 3, 1), None, today) == (date(2026, 3, 1), today)
    with pytest.raises(ValidationFailed) as backwards:
        resolve_period(date(2026, 5, 1), date(2026, 4, 1), today)
    assert backwards.value.code == "REPORT_PERIOD_INVALID"
    with pytest.raises(ValidationFailed):
        resolve_period(date(2020, 1, 1), today, today)


def _empty_sales() -> SalesReport:
    return SalesReport(
        period=Period(date_from=date(2026, 1, 1), date_to=date(2026, 12, 24)),
        totals=SalesTotals(
            leads=0,
            open_leads=0,
            won=0,
            lost=0,
            conversion_pct=None,
            visits_completed=0,
            contracts=0,
            contracted=ZERO,
            average_deal=None,
            cancelled_contracts=0,
            cancelled_value=ZERO,
            collected=ZERO,
        ),
        by_source=[],
        funnel=[],
        monthly=[],
        agents=[],
        lost_reasons=[],
    )


def _load(content: bytes) -> Any:
    return load_workbook(BytesIO(content))


@pytest.mark.parametrize(
    ("lang", "rtl", "first"), [("ar", True, "الملخص"), ("en", False, "Summary")]
)
def test_empty_workbooks_in_each_language(lang: excel.Lang, rtl: bool, first: str) -> None:
    book = _load(excel.sales_workbook(_empty_sales(), [], lang, None))
    assert book.sheetnames[0] == first
    assert all(ws.sheet_view.rightToLeft is rtl for ws in book.worksheets)
    summary = book.worksheets[0]
    assert summary.cell(4, 2).value == 0  # leads
    assert summary.cell(8, 2).value is None  # no conversion without leads
    # An empty table still has its header, frozen under it, with no filter.
    by_source = book.worksheets[1]
    assert by_source.freeze_panes == "A5"
    assert by_source.auto_filter.ref is None

    inventory = InventoryReport(
        as_of=date(2026, 12, 24), totals=InventoryCounts(), projects=[], rows=[]
    )
    book = _load(excel.inventory_workbook(inventory, [], lang, "x"))
    assert len(book.sheetnames) == 3
    assert book.worksheets[0].cell(2, 1).value.endswith(" · x")

    totals = CollectionsTotals(
        due_this_month=ZERO, paid_this_month=ZERO, month_rate_pct=None, due_to_date=ZERO,
        paid_to_date=ZERO, collection_rate_pct=None, overdue_count=0, overdue_amount=ZERO,
        due_next_30_days=ZERO, penalties_outstanding=ZERO, pending_cheques_count=0,
        pending_cheques_amount=ZERO, received_this_month=ZERO,
    )  # fmt: skip
    collections = CollectionsReport(
        as_of=date(2026, 12, 24), totals=totals, aging=[], monthly=[], overdue_contracts=[]
    )
    book = _load(excel.collections_workbook(collections, lang, None))
    header = book.worksheets[1].cell(4, 3).value
    assert header == ("المبلغ (ج.م)" if lang == "ar" else "Amount (EGP)")


def test_labels_and_names() -> None:
    assert excel.name("أحمد", None, "en") == "أحمد"
    assert excel.name(None, "Ahmed", "ar") == "Ahmed"
    assert excel.name(None, None, "ar") == "—"
    when = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)  # already 1 January in Cairo
    assert excel.filename("sales", "en", when) == "eshbelia-sales-en-2027-01-01.xlsx"
    # Every value of each enum has both labels.
    for table, values in (
        (excel.SOURCES, LeadSource),
        (excel.STAGES, LeadStage),
        (excel.UNIT_TYPES, UnitType),
        (excel.CONTRACT_STATUS, ContractStatus),
    ):
        assert set(table) == {v.value for v in values}
    assert set(excel.AGING) == {bucket for bucket, _, _ in AGING}
    for table in (excel.SOURCES, excel.STAGES, excel.UNIT_TYPES, excel.CONTRACT_STATUS):
        assert all(ar and en and ar != en for ar, en in table.values())
