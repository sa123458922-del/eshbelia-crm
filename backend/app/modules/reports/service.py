"""Dashboards and reports (PLAN.md §5, phase 10).

Every query goes through the caller's data scope (``lead_clause``): an agent's reports cover
their own leads and deals, a sales manager's their team's, everyone else's the whole company.
Dates are Cairo business dates.

Definitions used throughout (also in PLAN.md §17):

- **Leads in a period**: leads created in it. Their funnel counts each lead at the furthest
  stage it ever reached (from ``lead_stage_history``), so a lead that jumped from new to
  reservation still counts as contacted, qualified, and so on. Lost isn't a stage of the
  funnel; it's reported apart, with its reasons.
- **Won / conversion**: a lead is won when its contract is signed; conversion = won / leads.
- **Contracted**: net price of contracts signed in the period that are still live (signed or
  cancellation pending). Contracts signed then cancelled are reported apart.
- **Collected**: money actually received in the period: receipts, deposits, refunds and
  reversals (negative), cheques only once cleared.
- **Collection rate**: paid ÷ due on installments of live contracts (waived and cancelled ones
  left out).
"""

from __future__ import annotations

import builtins
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Date, Select, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import cairo_today, utcnow
from app.core.errors import ErrorCode, ValidationFailed
from app.modules.contacts.models import Contact
from app.modules.finance.ledger import LIVE_CONTRACT
from app.modules.finance.models import ChequeStatus, Installment, InstallmentStatus, Payment
from app.modules.finance.service import FinanceService
from app.modules.inventory.models import Building, Floor, Project, Unit, UnitStatus
from app.modules.leads.models import CLOSED_STAGES, Lead, LeadStage
from app.modules.leads.scope import lead_clause
from app.modules.pipeline.models import LeadStageHistory, LostReason, SiteVisit, VisitStatus
from app.modules.reports.schemas import (
    AgentRow,
    AgingRow,
    AvailableUnit,
    CollectionsMonth,
    CollectionsReport,
    CollectionsTotals,
    ContractLine,
    FunnelRow,
    InventoryCounts,
    InventoryProject,
    InventoryReport,
    InventoryRow,
    LostReasonRow,
    OverdueContract,
    Overview,
    Period,
    SalesMonth,
    SalesReport,
    SalesTotals,
    SourceRow,
)
from app.modules.sales.models import Contract, ContractStatus, Reservation
from app.modules.users.models import User

# A select of any number of columns (Select is variadic in SQLAlchemy 2.1).
type Query = Select[*tuple[Any, ...]]

TZ = "Africa/Cairo"
MAX_PERIOD_DAYS = 3 * 366
DEFAULT_SALES_MONTHS = 12
COLLECTIONS_MONTHS_BACK = 6
COLLECTIONS_MONTHS_AHEAD = 5
TOP_OVERDUE = 20

# The funnel, in order. Lost isn't part of it.
FUNNEL: tuple[LeadStage, ...] = (
    LeadStage.NEW,
    LeadStage.CONTACTED,
    LeadStage.QUALIFIED,
    LeadStage.SITE_VISIT,
    LeadStage.NEGOTIATION,
    LeadStage.RESERVATION,
    LeadStage.CONTRACT,
    LeadStage.WON,
)
RANK = {stage: i for i, stage in enumerate(FUNNEL)}
WON_RANK = RANK[LeadStage.WON]
TAKEN = (UnitStatus.CONTRACTED, UnitStatus.SOLD, UnitStatus.DELIVERED)
COUNTED_INSTALLMENTS = (InstallmentStatus.WAIVED, InstallmentStatus.CANCELLED)
AGING = (("1_30", 1, 30), ("31_60", 31, 60), ("61_90", 61, 90), ("91_plus", 91, None))


@dataclass(frozen=True)
class Filters:
    date_from: date
    date_to: date
    project_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None


# ---------------------------------------------------------------- helpers


def month_start(day: date) -> date:
    return day.replace(day=1)


def add_months(day: date, months: int) -> date:
    """The first of the month ``months`` away from ``day``'s month."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def months_between(first: date, last: date) -> list[date]:
    out, current = [], month_start(first)
    while current <= last:
        out.append(current)
        current = add_months(current, 1)
    return out


def pct(part: Decimal | int, whole: Decimal | int) -> Decimal | None:
    if not whole:
        return None
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"), ROUND_HALF_UP)


CENT = Decimal("0.01")


def money(value: Any) -> Decimal:
    """Always two decimals, so 0 reads "0.00" like any other amount."""
    return Decimal(value or 0).quantize(CENT, ROUND_HALF_UP)


def resolve_period(
    date_from: date | None, date_to: date | None, today: date | None = None
) -> tuple[date, date]:
    """The requested period, or the last 12 months (from the first of the month) to today."""
    today = today or cairo_today()
    end = date_to or today
    start = date_from or add_months(end, -(DEFAULT_SALES_MONTHS - 1))
    if start > end:
        raise ValidationFailed(
            "The start of the period is after its end", code=ErrorCode.REPORT_PERIOD_INVALID
        )
    if (end - start).days > MAX_PERIOD_DAYS:
        raise ValidationFailed(
            "A report covers at most three years", code=ErrorCode.REPORT_PERIOD_INVALID
        )
    return start, end


def local_date(column: Any) -> Any:
    """A timestamptz column as a Cairo date."""
    return cast(func.timezone(TZ, column), Date)


def local_month(column: Any) -> Any:
    return cast(func.date_trunc("month", func.timezone(TZ, column)), Date)


def date_month(column: Any) -> Any:
    return cast(func.date_trunc("month", column), Date)


def _stage_rank(column: Any) -> Any:
    # Compare as the column's own enum type (a CASE ... WHEN 'x' would be varchar).
    return case(*((column == stage, rank) for stage, rank in RANK.items()), else_=-1)


def _scoped(stmt: Query, principal: Principal) -> Query:
    clause = lead_clause(principal)
    return stmt if clause is None else stmt.where(clause)


def _cleared() -> Any:
    return or_(Payment.cheque_status.is_(None), Payment.cheque_status == ChequeStatus.CLEARED)


class ReportService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------ shared building blocks

    def _leads(self, principal: Principal, f: Filters, *columns: Any) -> Query:
        stmt = (
            select(*columns)
            .select_from(Lead)
            .where(local_date(Lead.created_at).between(f.date_from, f.date_to))
        )
        if f.project_id is not None:
            stmt = stmt.where(Lead.interest_project_id == f.project_id)
        if f.team_id is not None:
            stmt = stmt.where(Lead.team_id == f.team_id)
        return _scoped(stmt, principal)

    def _contracts(self, principal: Principal, f: Filters, *columns: Any) -> Query:
        stmt = (
            select(*columns)
            .select_from(Contract)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(
                Contract.signed_at.is_not(None),
                local_date(Contract.signed_at).between(f.date_from, f.date_to),
            )
        )
        if f.project_id is not None:
            stmt = stmt.where(Contract.project_id == f.project_id)
        if f.team_id is not None:
            stmt = stmt.where(Lead.team_id == f.team_id)
        return _scoped(stmt, principal)

    def _money(self, principal: Principal, f: Filters, *columns: Any) -> Query:
        """Money received in the period: deposits and contract payments alike."""
        stmt = (
            select(*columns)
            .select_from(Payment)
            .outerjoin(Contract, Contract.id == Payment.contract_id)
            .outerjoin(Reservation, Reservation.id == Payment.reservation_id)
            .join(Lead, Lead.id == func.coalesce(Contract.lead_id, Reservation.lead_id))
            .where(Payment.paid_on.between(f.date_from, f.date_to), _cleared())
        )
        if f.project_id is not None:
            stmt = stmt.join(
                Unit, Unit.id == func.coalesce(Contract.unit_id, Reservation.unit_id)
            ).where(Unit.project_id == f.project_id)
        if f.team_id is not None:
            stmt = stmt.where(Lead.team_id == f.team_id)
        return _scoped(stmt, principal)

    def _visits(self, principal: Principal, f: Filters, *columns: Any) -> Query:
        stmt = (
            select(*columns)
            .select_from(SiteVisit)
            .join(Lead, Lead.id == SiteVisit.lead_id)
            .where(
                SiteVisit.status == VisitStatus.COMPLETED,
                local_date(SiteVisit.scheduled_at).between(f.date_from, f.date_to),
            )
        )
        if f.project_id is not None:
            stmt = stmt.where(SiteVisit.project_id == f.project_id)
        if f.team_id is not None:
            stmt = stmt.where(Lead.team_id == f.team_id)
        return _scoped(stmt, principal)

    def _installments(
        self, principal: Principal, project_id: uuid.UUID | None, *columns: Any
    ) -> Query:
        stmt = (
            select(*columns)
            .select_from(Installment)
            .join(Contract, Contract.id == Installment.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(
                Contract.status.in_(LIVE_CONTRACT),
                Installment.status.not_in(COUNTED_INSTALLMENTS),
            )
        )
        if project_id is not None:
            stmt = stmt.where(Contract.project_id == project_id)
        return _scoped(stmt, principal)

    # ------------------------------------------------------------ overview

    async def overview(self, principal: Principal) -> Overview:
        today = cairo_today()
        month = Filters(month_start(today), today)
        open_leads = _scoped(
            select(func.count()).select_from(Lead).where(Lead.stage.not_in(CLOSED_STAGES)),
            principal,
        )
        unassigned = open_leads.where(Lead.assigned_to_id.is_(None))
        now = utcnow()
        visits = _scoped(
            select(func.count())
            .select_from(SiteVisit)
            .join(Lead, Lead.id == SiteVisit.lead_id)
            .where(
                SiteVisit.status == VisitStatus.SCHEDULED,
                SiteVisit.scheduled_at.between(now, now + timedelta(days=7)),
            ),
            principal,
        )
        live = Contract.status.in_(LIVE_CONTRACT)
        contracts = (
            await self.session.execute(
                self._contracts(
                    principal,
                    month,
                    func.count().filter(live),
                    func.coalesce(func.sum(Contract.net_price).filter(live), 0),
                )
            )
        ).one()
        collections = await FinanceService(self.session).collections_summary(principal)
        units = await self.session.scalar(
            select(func.count()).select_from(Unit).where(Unit.status == UnitStatus.AVAILABLE)
        )
        return Overview(
            as_of=today,
            leads_open=await self.session.scalar(open_leads) or 0,
            leads_new_this_month=await self.session.scalar(
                self._leads(principal, month, func.count())
            )
            or 0,
            leads_unassigned=await self.session.scalar(unassigned) or 0,
            visits_next_7_days=await self.session.scalar(visits) or 0,
            contracts_this_month=int(contracts[0]),
            contracted_this_month=money(contracts[1]),
            collected_this_month=money(collections.collected_this_month),
            due_next_30_days=money(collections.due_next_30_days),
            overdue_count=collections.overdue_count,
            overdue_amount=money(collections.overdue_amount),
            units_available=units or 0,
        )

    # ------------------------------------------------------------ sales

    async def sales(self, principal: Principal, f: Filters) -> SalesReport:
        furthest = (
            select(func.max(_stage_rank(LeadStageHistory.to_stage)))
            .where(LeadStageHistory.lead_id == Lead.id)
            .correlate(Lead)
            .scalar_subquery()
        )
        reached = func.greatest(func.coalesce(furthest, 0), _stage_rank(Lead.stage), 0)
        cohort = self._leads(
            principal,
            f,
            Lead.id.label("id"),
            Lead.source.label("source"),
            Lead.stage.label("stage"),
            Lead.assigned_to_id.label("owner"),
            Lead.lost_reason_id.label("lost_reason_id"),
            reached.label("reached"),
        ).subquery()
        won = func.count().filter(cohort.c.reached >= WON_RANK)

        totals_row = (
            await self.session.execute(
                select(
                    func.count(),
                    func.count().filter(cohort.c.stage.not_in(CLOSED_STAGES)),
                    won,
                    func.count().filter(cohort.c.stage == LeadStage.LOST),
                )
            )
        ).one()
        leads, open_leads, won_count, lost = (int(x) for x in totals_row)

        by_source = [
            SourceRow(source=source, leads=n, won=w, conversion_pct=pct(w, n))
            for source, n, w in (
                await self.session.execute(
                    select(cohort.c.source, func.count(), won)
                    .group_by(cohort.c.source)
                    .order_by(func.count().desc())
                )
            ).all()
        ]

        at_rank = dict(
            (
                await self.session.execute(
                    select(cohort.c.reached, func.count()).group_by(cohort.c.reached)
                )
            ).all()
        )
        funnel: builtins.list[FunnelRow] = []
        previous: int | None = None
        for stage, rank in RANK.items():
            count = sum(n for r, n in at_rank.items() if r >= rank)
            funnel.append(
                FunnelRow(
                    stage=stage,
                    reached=count,
                    pct_of_leads=pct(count, leads),
                    pct_of_previous=None if previous is None else pct(count, previous),
                )
            )
            previous = count

        reason_rows = (
            await self.session.execute(
                select(
                    cohort.c.lost_reason_id, LostReason.name_ar, LostReason.name_en, func.count()
                )
                .select_from(cohort)
                .outerjoin(LostReason, LostReason.id == cohort.c.lost_reason_id)
                .where(cohort.c.stage == LeadStage.LOST)
                .group_by(cohort.c.lost_reason_id, LostReason.name_ar, LostReason.name_en)
                .order_by(func.count().desc())
                .execution_options(include_deleted=True)  # a retired reason still names its leads
            )
        ).all()
        lost_reasons = [
            LostReasonRow(reason_id=rid, name_ar=ar or "—", name_en=en, leads=n)
            for rid, ar, en, n in reason_rows
        ]

        live = Contract.status.in_(LIVE_CONTRACT)
        cancelled = Contract.status == ContractStatus.CANCELLED
        contract_totals = (
            await self.session.execute(
                self._contracts(
                    principal,
                    f,
                    func.count().filter(live),
                    func.coalesce(func.sum(Contract.net_price).filter(live), 0),
                    func.count().filter(cancelled),
                    func.coalesce(func.sum(Contract.net_price).filter(cancelled), 0),
                )
            )
        ).one()
        contracts, contracted = int(contract_totals[0]), money(contract_totals[1])
        collected = money(
            await self.session.scalar(
                self._money(principal, f, func.coalesce(func.sum(Payment.amount), 0))
            )
        )
        visits = await self.session.scalar(self._visits(principal, f, func.count())) or 0

        month = local_month(Contract.signed_at)
        signed_by_month = {
            m: (int(n), money(v))
            for m, n, v in (
                await self.session.execute(
                    self._contracts(
                        principal,
                        f,
                        month,
                        func.count().filter(live),
                        func.coalesce(func.sum(Contract.net_price).filter(live), 0),
                    ).group_by(month)
                )
            ).all()
        }
        paid_month = date_month(Payment.paid_on)
        paid_by_month: dict[date, Any] = dict(
            (
                await self.session.execute(
                    self._money(
                        principal, f, paid_month, func.coalesce(func.sum(Payment.amount), 0)
                    ).group_by(paid_month)
                )
            ).all()
        )
        monthly = [
            SalesMonth(
                month=m,
                contracts=signed_by_month.get(m, (0, money(0)))[0],
                contracted=signed_by_month.get(m, (0, money(0)))[1],
                collected=money(paid_by_month.get(m)),
            )
            for m in months_between(f.date_from, f.date_to)
        ]

        return SalesReport(
            period=Period(date_from=f.date_from, date_to=f.date_to),
            totals=SalesTotals(
                leads=leads,
                open_leads=open_leads,
                won=won_count,
                lost=lost,
                conversion_pct=pct(won_count, leads),
                visits_completed=int(visits),
                contracts=contracts,
                contracted=contracted,
                average_deal=money(contracted / contracts) if contracts else None,
                cancelled_contracts=int(contract_totals[2]),
                cancelled_value=money(contract_totals[3]),
                collected=collected,
            ),
            by_source=by_source,
            funnel=funnel,
            monthly=monthly,
            agents=await self._agents(principal, f, cohort),
            lost_reasons=lost_reasons,
        )

    async def _agents(self, principal: Principal, f: Filters, cohort: Any) -> list[AgentRow]:
        """Each salesperson's numbers: leads they own (from the period), the visits they
        held, and the contracts and money on leads they own."""
        stats: dict[uuid.UUID, dict[str, Any]] = defaultdict(
            lambda: {
                "leads": 0,
                "won": 0,
                "visits": 0,
                "contracts": 0,
                "contracted": money(0),
                "collected": money(0),
            }
        )
        for owner, n, w in (
            await self.session.execute(
                select(
                    cohort.c.owner, func.count(), func.count().filter(cohort.c.reached >= WON_RANK)
                )
                .where(cohort.c.owner.is_not(None))
                .group_by(cohort.c.owner)
            )
        ).all():
            stats[owner]["leads"], stats[owner]["won"] = int(n), int(w)
        for agent, n in (
            await self.session.execute(
                self._visits(principal, f, SiteVisit.agent_id, func.count()).group_by(
                    SiteVisit.agent_id
                )
            )
        ).all():
            stats[agent]["visits"] = int(n)
        live = Contract.status.in_(LIVE_CONTRACT)
        for owner, n, v in (
            await self.session.execute(
                self._contracts(
                    principal,
                    f,
                    Lead.assigned_to_id,
                    func.count().filter(live),
                    func.coalesce(func.sum(Contract.net_price).filter(live), 0),
                )
                .where(Lead.assigned_to_id.is_not(None))
                .group_by(Lead.assigned_to_id)
            )
        ).all():
            stats[owner]["contracts"], stats[owner]["contracted"] = int(n), money(v)
        for owner, v in (
            await self.session.execute(
                self._money(
                    principal, f, Lead.assigned_to_id, func.coalesce(func.sum(Payment.amount), 0)
                )
                .where(Lead.assigned_to_id.is_not(None))
                .group_by(Lead.assigned_to_id)
            )
        ).all():
            stats[owner]["collected"] = money(v)
        if not stats:
            return []
        users = {
            u.id: u
            for u in (
                await self.session.scalars(
                    select(User)
                    .where(User.id.in_(builtins.list(stats)))
                    .execution_options(include_deleted=True)  # a departed agent keeps their row
                )
            ).all()
        }
        rows = [
            AgentRow(
                user_id=uid,
                name_ar=users[uid].full_name_ar,
                name_en=users[uid].full_name_en,
                leads=s["leads"],
                won=s["won"],
                conversion_pct=pct(s["won"], s["leads"]),
                visits_completed=s["visits"],
                contracts=s["contracts"],
                contracted=s["contracted"],
                collected=s["collected"],
            )
            for uid, s in stats.items()
            if uid in users
        ]
        rows.sort(key=lambda r: (-r.contracted, -r.contracts, -r.won, -r.leads, r.name_ar))
        return rows

    async def contract_lines(self, principal: Principal, f: Filters) -> list[ContractLine]:
        """Every contract signed in the period (Excel detail sheet)."""
        agent = User.__table__.alias("agent")
        rows = (
            await self.session.execute(
                self._contracts(
                    principal,
                    f,
                    Contract.contract_number,
                    local_date(Contract.signed_at),
                    Contract.status,
                    Contact.full_name_ar,
                    Contact.full_name_en,
                    Project.name_ar,
                    Project.name_en,
                    Unit.code,
                    Lead.source,
                    agent.c.full_name_ar,
                    agent.c.full_name_en,
                    Contract.list_price,
                    Contract.discount_amount,
                    Contract.net_price,
                )
                .join(Contact, Contact.id == Contract.contact_id)
                .join(Project, Project.id == Contract.project_id)
                .join(Unit, Unit.id == Contract.unit_id)
                .outerjoin(agent, agent.c.id == Lead.assigned_to_id)
                .order_by(Contract.signed_at, Contract.contract_number)
                .execution_options(include_deleted=True)
            )
        ).all()
        return [
            ContractLine(
                contract_number=r[0],
                signed_on=r[1],
                status=r[2].value,
                client_ar=r[3] or r[4] or "—",
                client_en=r[4],
                project_ar=r[5],
                project_en=r[6],
                unit_code=r[7],
                source=r[8],
                agent_ar=r[9],
                agent_en=r[10],
                list_price=r[11],
                discount_amount=r[12],
                net_price=r[13],
            )
            for r in rows
        ]

    # ------------------------------------------------------------ inventory

    async def inventory(self, project_id: uuid.UUID | None) -> InventoryReport:
        stmt = (
            select(
                Unit.project_id,
                Project.name_ar,
                Project.name_en,
                Unit.unit_type,
                Unit.status,
                func.count(),
                func.coalesce(func.sum(Unit.total_price), 0),
            )
            .join(Project, Project.id == Unit.project_id)
            .group_by(
                Unit.project_id, Project.name_ar, Project.name_en, Unit.unit_type, Unit.status
            )
            .order_by(Project.name_ar, Unit.unit_type)
        )
        if project_id is not None:
            stmt = stmt.where(Unit.project_id == project_id)
        rows: dict[tuple[uuid.UUID, str], InventoryRow] = {}
        projects: dict[uuid.UUID, InventoryProject] = {}
        totals = InventoryCounts()
        for pid, name_ar, name_en, unit_type, status, n, value in (
            await self.session.execute(stmt)
        ).all():
            row = rows.setdefault(
                (pid, unit_type),
                InventoryRow(
                    project_id=pid, project_ar=name_ar, project_en=name_en, unit_type=unit_type
                ),
            )
            project = projects.setdefault(
                pid, InventoryProject(project_id=pid, project_ar=name_ar, project_en=name_en)
            )
            for target in (row, project, totals):
                _add(target, UnitStatus(status), int(n), money(value))
        return InventoryReport(
            as_of=cairo_today(),
            totals=totals,
            projects=builtins.list(projects.values()),
            rows=builtins.list(rows.values()),
        )

    async def available_units(self, project_id: uuid.UUID | None) -> list[AvailableUnit]:
        stmt = (
            select(
                Project.name_ar,
                Project.name_en,
                Building.code,
                Unit.code,
                Unit.unit_type,
                Floor.label_ar,
                Floor.label_en,
                Unit.area_m2,
                Unit.bedrooms,
                Unit.total_price,
            )
            .select_from(Unit)
            .join(Project, Project.id == Unit.project_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Floor, Floor.id == Unit.floor_id)
            .where(Unit.status == UnitStatus.AVAILABLE)
            .order_by(Project.name_ar, Building.code, Floor.level, Unit.code)
        )
        if project_id is not None:
            stmt = stmt.where(Unit.project_id == project_id)
        return [
            AvailableUnit(
                project_ar=r[0],
                project_en=r[1],
                building=r[2],
                unit_code=r[3],
                unit_type=r[4],
                floor_ar=r[5],
                floor_en=r[6],
                area_m2=r[7],
                bedrooms=r[8],
                total_price=r[9],
            )
            for r in (await self.session.execute(stmt)).all()
        ]

    # ------------------------------------------------------------ collections

    async def collections(
        self, principal: Principal, project_id: uuid.UUID | None, *, top: int = TOP_OVERDUE
    ) -> CollectionsReport:
        today = cairo_today()
        this_month = month_start(today)
        next_month = add_months(today, 1)
        due, paid = Installment.amount, Installment.paid_amount

        month_row = (
            await self.session.execute(
                self._installments(
                    principal,
                    project_id,
                    func.coalesce(func.sum(due), 0),
                    func.coalesce(func.sum(paid), 0),
                ).where(Installment.due_date >= this_month, Installment.due_date < next_month)
            )
        ).one()
        to_date = (
            await self.session.execute(
                self._installments(
                    principal,
                    project_id,
                    func.coalesce(func.sum(due), 0),
                    func.coalesce(func.sum(paid), 0),
                ).where(Installment.due_date <= today)
            )
        ).one()

        late_days = today - Installment.due_date
        overdue = self._installments(principal, project_id).where(
            Installment.status == InstallmentStatus.OVERDUE
        )
        aging: builtins.list[AgingRow] = []
        for bucket, low, high in AGING:
            window = late_days >= low if high is None else late_days.between(low, high)
            n, amount = (
                await self.session.execute(
                    overdue.with_only_columns(
                        func.count(), func.coalesce(func.sum(due - paid), 0)
                    ).where(window)
                )
            ).one()
            aging.append(AgingRow(bucket=bucket, installments=int(n), amount=money(amount)))

        first = add_months(today, -COLLECTIONS_MONTHS_BACK)
        last = add_months(today, COLLECTIONS_MONTHS_AHEAD + 1) - timedelta(days=1)
        due_month = date_month(Installment.due_date)
        by_month = {
            m: (money(d), money(p))
            for m, d, p in (
                await self.session.execute(
                    self._installments(
                        principal,
                        project_id,
                        due_month,
                        func.coalesce(func.sum(due), 0),
                        func.coalesce(func.sum(paid), 0),
                    )
                    .where(Installment.due_date.between(first, last))
                    .group_by(due_month)
                )
            ).all()
        }
        monthly: builtins.list[CollectionsMonth] = []
        for m in months_between(first, last):
            month_due, month_paid = by_month.get(m, (money(0), money(0)))
            monthly.append(
                CollectionsMonth(
                    month=m,
                    due=month_due,
                    paid=month_paid,
                    # A month still to come has nothing to measure yet.
                    rate_pct=pct(month_paid, month_due) if m <= this_month else None,
                )
            )

        summary = await FinanceService(self.session).collections_summary(principal, project_id)
        return CollectionsReport(
            as_of=today,
            totals=CollectionsTotals(
                due_this_month=money(month_row[0]),
                paid_this_month=money(month_row[1]),
                month_rate_pct=pct(money(month_row[1]), money(month_row[0])),
                due_to_date=money(to_date[0]),
                paid_to_date=money(to_date[1]),
                collection_rate_pct=pct(money(to_date[1]), money(to_date[0])),
                overdue_count=summary.overdue_count,
                overdue_amount=money(summary.overdue_amount),
                due_next_30_days=money(summary.due_next_30_days),
                penalties_outstanding=money(summary.penalties_outstanding),
                pending_cheques_count=summary.pending_cheques_count,
                pending_cheques_amount=money(summary.pending_cheques_amount),
                received_this_month=money(summary.collected_this_month),
            ),
            aging=aging,
            monthly=monthly,
            overdue_contracts=await self._overdue_contracts(principal, project_id, today, top),
        )

    async def _overdue_contracts(
        self, principal: Principal, project_id: uuid.UUID | None, today: date, top: int
    ) -> list[OverdueContract]:
        outstanding = func.sum(Installment.amount - Installment.paid_amount)
        oldest = func.min(Installment.due_date)
        rows = (
            await self.session.execute(
                self._installments(
                    principal,
                    project_id,
                    Contract.id,
                    Contract.contract_number,
                    Contact.full_name_ar,
                    Contact.full_name_en,
                    Project.name_ar,
                    Project.name_en,
                    Unit.code,
                    func.count(),
                    outstanding,
                    oldest,
                )
                .join(Contact, Contact.id == Contract.contact_id)
                .join(Project, Project.id == Contract.project_id)
                .join(Unit, Unit.id == Contract.unit_id)
                .where(Installment.status == InstallmentStatus.OVERDUE)
                .group_by(
                    Contract.id,
                    Contract.contract_number,
                    Contact.full_name_ar,
                    Contact.full_name_en,
                    Project.name_ar,
                    Project.name_en,
                    Unit.code,
                )
                .order_by(outstanding.desc(), oldest)
                .limit(top)
                .execution_options(include_deleted=True)
            )
        ).all()
        return [
            OverdueContract(
                contract_id=r[0],
                contract_number=r[1],
                client_ar=r[2] or r[3] or "—",
                client_en=r[3],
                project_ar=r[4],
                project_en=r[5],
                unit_code=r[6],
                installments=int(r[7]),
                amount=money(r[8]),
                oldest_due_date=r[9],
                days_overdue=(today - r[9]).days,
            )
            for r in rows
        ]


_STATUS_FIELD = {
    UnitStatus.AVAILABLE: "available",
    UnitStatus.ON_HOLD: "on_hold",
    UnitStatus.RESERVED: "reserved",
    UnitStatus.CONTRACTED: "contracted",
    UnitStatus.SOLD: "sold",
    UnitStatus.DELIVERED: "delivered",
    UnitStatus.OWNER_SHARE: "owner_share",
}


def _add(target: InventoryCounts, status: UnitStatus, n: int, value: Decimal) -> None:
    field = _STATUS_FIELD[status]
    setattr(target, field, getattr(target, field) + n)
    target.total += n
    if status is UnitStatus.AVAILABLE:
        target.available_value = money(target.available_value + value)
    elif status in TAKEN:
        target.sold_value = money(target.sold_value + value)
