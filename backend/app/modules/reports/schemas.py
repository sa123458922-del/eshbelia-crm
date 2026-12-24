"""Report payloads (PLAN.md §5, phase 10). Every figure respects the caller's data scope."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.modules.inventory.models import UnitType
from app.modules.leads.models import LeadSource, LeadStage


class Period(BaseModel):
    date_from: date
    date_to: date


# ---------------------------------------------------------------- overview (home page)


class Overview(BaseModel):
    """The handful of numbers on the home page, for whatever the caller may see."""

    as_of: date
    leads_open: int
    leads_new_this_month: int
    leads_unassigned: int
    visits_next_7_days: int
    contracts_this_month: int
    contracted_this_month: Decimal
    collected_this_month: Decimal
    due_next_30_days: Decimal
    overdue_count: int
    overdue_amount: Decimal
    units_available: int


# ---------------------------------------------------------------- sales


class SalesTotals(BaseModel):
    leads: int
    open_leads: int
    won: int
    lost: int
    conversion_pct: Decimal | None
    visits_completed: int
    contracts: int
    contracted: Decimal
    average_deal: Decimal | None
    cancelled_contracts: int
    cancelled_value: Decimal
    collected: Decimal


class SourceRow(BaseModel):
    source: LeadSource
    leads: int
    won: int
    conversion_pct: Decimal | None


class FunnelRow(BaseModel):
    stage: LeadStage
    reached: int
    pct_of_leads: Decimal | None
    pct_of_previous: Decimal | None


class SalesMonth(BaseModel):
    month: date  # first day of the month
    contracts: int
    contracted: Decimal
    collected: Decimal


class AgentRow(BaseModel):
    user_id: uuid.UUID
    name_ar: str
    name_en: str | None
    leads: int
    won: int
    conversion_pct: Decimal | None
    visits_completed: int
    contracts: int
    contracted: Decimal
    collected: Decimal


class LostReasonRow(BaseModel):
    reason_id: uuid.UUID | None
    name_ar: str
    name_en: str | None
    leads: int


class SalesReport(BaseModel):
    period: Period
    totals: SalesTotals
    by_source: list[SourceRow]
    funnel: list[FunnelRow]
    monthly: list[SalesMonth]
    agents: list[AgentRow]
    lost_reasons: list[LostReasonRow]


class ContractLine(BaseModel):
    """One signed contract, for the Excel detail sheet."""

    contract_number: str
    signed_on: date
    status: str
    client_ar: str
    client_en: str | None
    project_ar: str
    project_en: str | None
    unit_code: str
    source: LeadSource
    agent_ar: str | None
    agent_en: str | None
    list_price: Decimal
    discount_amount: Decimal
    net_price: Decimal


# ---------------------------------------------------------------- inventory


class InventoryCounts(BaseModel):
    total: int = 0
    available: int = 0
    on_hold: int = 0
    reserved: int = 0
    contracted: int = 0
    sold: int = 0
    delivered: int = 0
    owner_share: int = 0
    available_value: Decimal = Decimal("0.00")
    sold_value: Decimal = Decimal("0.00")

    @property
    def taken(self) -> int:
        """Units sold in the broad sense (PLAN.md: contracted + sold + delivered)."""
        return self.contracted + self.sold + self.delivered


class InventoryRow(InventoryCounts):
    project_id: uuid.UUID
    project_ar: str
    project_en: str | None
    unit_type: UnitType


class InventoryProject(InventoryCounts):
    project_id: uuid.UUID
    project_ar: str
    project_en: str | None


class InventoryReport(BaseModel):
    as_of: date
    totals: InventoryCounts
    projects: list[InventoryProject]
    rows: list[InventoryRow]


class AvailableUnit(BaseModel):
    project_ar: str
    project_en: str | None
    building: str
    unit_code: str
    unit_type: UnitType
    floor_ar: str
    floor_en: str | None
    area_m2: Decimal
    bedrooms: int | None
    total_price: Decimal | None


# ---------------------------------------------------------------- collections


class CollectionsTotals(BaseModel):
    due_this_month: Decimal
    paid_this_month: Decimal  # paid against what falls due this month
    month_rate_pct: Decimal | None
    due_to_date: Decimal
    paid_to_date: Decimal
    collection_rate_pct: Decimal | None
    overdue_count: int
    overdue_amount: Decimal
    due_next_30_days: Decimal
    penalties_outstanding: Decimal
    pending_cheques_count: int
    pending_cheques_amount: Decimal
    received_this_month: Decimal  # all money in (net of refunds), whatever it paid


class AgingRow(BaseModel):
    bucket: str  # "1_30", "31_60", "61_90", "91_plus"
    installments: int
    amount: Decimal


class CollectionsMonth(BaseModel):
    month: date
    due: Decimal
    paid: Decimal
    rate_pct: Decimal | None


class OverdueContract(BaseModel):
    contract_id: uuid.UUID
    contract_number: str
    client_ar: str
    client_en: str | None
    project_ar: str
    project_en: str | None
    unit_code: str
    installments: int
    amount: Decimal
    oldest_due_date: date
    days_overdue: int


class CollectionsReport(BaseModel):
    as_of: date
    totals: CollectionsTotals
    aging: list[AgingRow]
    monthly: list[CollectionsMonth]
    overdue_contracts: list[OverdueContract]
