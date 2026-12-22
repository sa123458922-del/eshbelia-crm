"""Projects, land owners, plots, buildings, floors and units.

Invariants enforced here (the database backs the critical ones up):
- codes are unique per project (projects globally), case-insensitive
- a building's floors follow its floor counts; a floor with units is never removed
- units are edited, moved or deleted only while available or owner share: once a sale
  process holds them (phase 5) their physical description is frozen
- an owner-share unit belongs to a land owner who is a partner on that unit's plot;
  releasing it back to sale needs a reason and is recorded in the audit log
- partners' shares of a plot add up to at most 100 %
- nothing with children is deleted (project with plots, plot with buildings, …)
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.arabic import ar_normalize, like_pattern, normalize_digits
from app.core.clock import utcnow
from app.core.crypto import encrypt
from app.core.editing import apply_fields as _apply
from app.core.editing import check_version
from app.core.editing import soft_delete as _soft_delete
from app.core.editing import updated_fields as _updated_fields
from app.core.errors import Conflict, ErrorCode, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate, paginate_rows
from app.db.audit import record
from app.db.soft_delete import get_live
from app.modules.audit.models import AuditAction
from app.modules.documents.models import Document, DocumentKind
from app.modules.inventory import layout
from app.modules.inventory.models import (
    Building,
    Floor,
    LandOwner,
    Plot,
    PlotOwnership,
    PlotPartnership,
    PriceList,
    PriceListItem,
    PriceListStatus,
    Project,
    ProjectStatus,
    Unit,
    UnitStatus,
    UnitType,
)
from app.modules.inventory.pricing import PricedUnit, PriceNotPositive, price_unit
from app.modules.inventory.schemas import (
    AvailabilityGrid,
    BuildingBrief,
    BuildingCreate,
    BuildingOut,
    BuildingUpdate,
    BulkUnitsCreate,
    BulkUnitsResult,
    FloorOut,
    FloorUpdate,
    GridBuilding,
    GridFloor,
    GridUnit,
    LandOwnerCreate,
    LandOwnerOut,
    LandOwnerSummary,
    LandOwnerUpdate,
    OwnerShareAssign,
    OwnerShareRelease,
    PartnershipCreate,
    PartnershipOut,
    PartnershipUpdate,
    PlotCreate,
    PlotOut,
    PlotUpdate,
    PricingRules,
    ProjectCreate,
    ProjectSummary,
    ProjectUpdate,
    StatusCounts,
    UnitCreate,
    UnitFields,
    UnitListItem,
    UnitOut,
    UnitUpdate,
)

NATIONAL_ID_PURPOSE = "land_owners.national_id"

# While a sale process holds a unit (phase 5) its description and price are frozen.
EDITABLE_STATUSES = frozenset({UnitStatus.AVAILABLE, UnitStatus.OWNER_SHARE})
# Fields whose change can move a unit's price.
PRICING_FIELDS = frozenset(
    {"unit_type", "area_m2", "outdoor_area_m2", "view", "finishing", "floor_id"}
)


def _code_taken() -> Conflict:
    return Conflict("This code is already used", code=ErrorCode.CODE_TAKEN, extra={"field": "code"})


def _search(*columns: Any) -> Any:
    return func.ar_normalize(func.concat_ws(" ", *columns))


PROJECT_SORTER = Sorter(
    {
        "code": Project.code,
        "name_ar": Project.name_ar,
        "name_en": Project.name_en,
        "status": Project.status,
        "launch_date": Project.launch_date,
        "created_at": Project.created_at,
    },
    default="code",
    tiebreaker=Project.id,
)

LAND_OWNER_SORTER = Sorter(
    {"full_name_ar": LandOwner.full_name_ar, "created_at": LandOwner.created_at},
    default="full_name_ar",
    tiebreaker=LandOwner.id,
)

UNIT_SORTER = Sorter(
    {
        "code": Unit.code,
        "area_m2": Unit.area_m2,
        "total_price": Unit.total_price,
        "price_per_m2": Unit.price_per_m2,
        "bedrooms": Unit.bedrooms,
        "floor": Floor.level,
        "status": Unit.status,
    },
    default="code",
    tiebreaker=Unit.id,
)


# ====================================================================================
# Projects
# ====================================================================================


class ProjectService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, project_id: uuid.UUID, *, lock: bool = False) -> Project:
        if lock:
            stmt = select(Project).where(Project.id == project_id).with_for_update()
            project = (await self.session.execute(stmt)).scalar_one_or_none()
        else:
            project = await get_live(self.session, Project, project_id)
        if project is None:
            raise NotFound("Project not found", code=ErrorCode.PROJECT_NOT_FOUND)
        return project

    async def _code_taken(self, code: str, exclude_id: uuid.UUID | None = None) -> bool:
        stmt = select(Project.id).where(func.lower(Project.code) == code.lower())
        if exclude_id:
            stmt = stmt.where(Project.id != exclude_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def summaries(self, projects: list[Project]) -> list[ProjectSummary]:
        ids = [p.id for p in projects]
        counts: dict[uuid.UUID, StatusCounts] = defaultdict(StatusCounts)
        prices: dict[uuid.UUID, tuple[Decimal | None, Decimal | None]] = {}
        active: dict[uuid.UUID, uuid.UUID] = {}
        if ids:
            rows = await self.session.execute(
                select(Unit.project_id, Unit.status, func.count())
                .where(Unit.project_id.in_(ids))
                .group_by(Unit.project_id, Unit.status)
            )
            for project_id, unit_status, n in rows:
                setattr(counts[project_id], unit_status.value, n)
            price_rows = await self.session.execute(
                select(Unit.project_id, func.min(Unit.total_price), func.max(Unit.total_price))
                .where(Unit.project_id.in_(ids), Unit.status == UnitStatus.AVAILABLE)
                .group_by(Unit.project_id)
            )
            prices = {row[0]: (row[1], row[2]) for row in price_rows}
            active_rows = await self.session.execute(
                select(PriceList.project_id, PriceList.id).where(
                    PriceList.project_id.in_(ids), PriceList.status == PriceListStatus.ACTIVE
                )
            )
            active = {row[0]: row[1] for row in active_rows}
        out = []
        for project in projects:
            summary = ProjectSummary.model_validate(project)
            summary.units_by_status = counts[project.id]
            summary.unit_count = counts[project.id].total
            summary.min_price, summary.max_price = prices.get(project.id, (None, None))
            summary.active_price_list_id = active.get(project.id)
            out.append(summary)
        return out

    async def list(
        self,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None,
        status: ProjectStatus | None,
    ) -> Page[ProjectSummary]:
        stmt = select(Project)
        if q and q.strip():
            text_ = _search(
                Project.code, Project.name_ar, Project.name_en, Project.city, Project.district
            )
            stmt = stmt.where(text_.like(like_pattern(ar_normalize(q.strip())), "\\"))
        if status is not None:
            stmt = stmt.where(Project.status == status)
        rows, total = await paginate(self.session, stmt, params, PROJECT_SORTER.parse(sort))
        return make_page(await self.summaries(rows), total, params)

    async def summary(self, project_id: uuid.UUID) -> ProjectSummary:
        return (await self.summaries([await self.get(project_id)]))[0]

    async def create(self, data: ProjectCreate) -> Project:
        if await self._code_taken(data.code):
            raise _code_taken()
        project = Project(**data.model_dump())
        self.session.add(project)
        await self.session.commit()
        return project

    async def update(self, project_id: uuid.UUID, data: ProjectUpdate) -> Project:
        project = await self.get(project_id)
        check_version(project.version, data.version)
        fields = _updated_fields(data, required=("code", "name_ar", "city", "status"))
        if "code" in fields and data.code and await self._code_taken(data.code, project.id):
            raise _code_taken()
        _apply(project, data, fields)
        launch, delivery = project.launch_date, project.expected_delivery_date
        if launch and delivery and delivery < launch:
            raise ValidationFailed(
                "Delivery can't be before launch", extra={"field": "expected_delivery_date"}
            )
        await self.session.commit()
        return project

    async def delete(self, project_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        project = await self.get(project_id)
        has_plots = await self.session.scalar(
            select(func.count()).select_from(Plot).where(Plot.project_id == project.id)
        )
        if has_plots:
            raise Conflict("Delete the project's plots first", code=ErrorCode.IN_USE)
        _soft_delete(project, actor_id)
        await self.session.commit()

    async def availability(self, project_id: uuid.UUID) -> AvailabilityGrid:
        project = await self.get(project_id)
        buildings = (
            await self.session.execute(
                select(Building, Plot.code)
                .join(Plot, Plot.id == Building.plot_id)
                .where(Building.project_id == project.id)
                .order_by(Plot.code, Building.code)
            )
        ).all()
        building_ids = [b.id for b, _ in buildings]
        floors = (
            (
                await self.session.execute(
                    select(Floor)
                    .where(Floor.building_id.in_(building_ids))
                    .order_by(Floor.level.desc())
                )
            )
            .scalars()
            .all()
            if building_ids
            else []
        )
        units = (
            (
                await self.session.execute(
                    select(Unit).where(Unit.project_id == project.id).order_by(Unit.code)
                )
            )
            .scalars()
            .all()
        )
        by_floor: dict[uuid.UUID, list[GridUnit]] = defaultdict(list)
        counts = StatusCounts()
        for unit in units:
            by_floor[unit.floor_id].append(GridUnit.model_validate(unit, from_attributes=True))
            setattr(counts, unit.status.value, getattr(counts, unit.status.value) + 1)
        floors_by_building: dict[uuid.UUID, list[GridFloor]] = defaultdict(list)
        for floor in floors:
            floors_by_building[floor.building_id].append(
                GridFloor(
                    id=floor.id,
                    level=floor.level,
                    is_roof=floor.is_roof,
                    label_ar=floor.label_ar,
                    label_en=floor.label_en,
                    units=by_floor.get(floor.id, []),
                )
            )
        return AvailabilityGrid(
            project_id=project.id,
            units_by_status=counts,
            buildings=[
                GridBuilding(
                    id=b.id,
                    code=b.code,
                    name_ar=b.name_ar,
                    name_en=b.name_en,
                    plot_code=plot_code,
                    status=b.status,
                    floors=floors_by_building.get(b.id, []),
                )
                for b, plot_code in buildings
            ],
        )


# ====================================================================================
# Land owners
# ====================================================================================


class LandOwnerService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, owner_id: uuid.UUID) -> LandOwner:
        owner = await get_live(self.session, LandOwner, owner_id)
        if owner is None:
            raise NotFound("Land owner not found", code=ErrorCode.LAND_OWNER_NOT_FOUND)
        return owner

    async def list(
        self, params: PageParams, sort: str | None, *, q: str | None
    ) -> Page[LandOwnerOut]:
        stmt = select(LandOwner)
        if q and q.strip():
            term = q.strip()
            text_ = _search(
                LandOwner.full_name_ar,
                LandOwner.full_name_en,
                LandOwner.phone_e164,
                LandOwner.national_id_last4,
            )
            stmt = stmt.where(text_.like(like_pattern(ar_normalize(normalize_digits(term))), "\\"))
        rows, total = await paginate(self.session, stmt, params, LAND_OWNER_SORTER.parse(sort))
        return make_page([LandOwnerOut.model_validate(r) for r in rows], total, params)

    @staticmethod
    def _set_national_id(owner: LandOwner, national_id: str | None) -> None:
        if national_id is None:
            owner.national_id_enc = None
            owner.national_id_last4 = None
        else:
            owner.national_id_enc = encrypt(national_id, purpose=NATIONAL_ID_PURPOSE)
            owner.national_id_last4 = national_id[-4:]

    async def create(self, data: LandOwnerCreate) -> LandOwner:
        owner = LandOwner(
            full_name_ar=data.full_name_ar,
            full_name_en=data.full_name_en,
            phone_e164=data.phone,
            notes=data.notes,
        )
        self._set_national_id(owner, data.national_id)
        self.session.add(owner)
        await self.session.commit()
        return owner

    async def update(self, owner_id: uuid.UUID, data: LandOwnerUpdate) -> LandOwner:
        owner = await self.get(owner_id)
        check_version(owner.version, data.version)
        fields = _updated_fields(data, required=("full_name_ar",))
        _apply(owner, data, fields & {"full_name_ar", "full_name_en", "notes"})
        if "phone" in fields:
            owner.phone_e164 = data.phone
        if "national_id" in fields:
            self._set_national_id(owner, data.national_id)
        await self.session.commit()
        return owner

    async def delete(self, owner_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        owner = await self.get(owner_id)
        partnerships = await self.session.scalar(
            select(func.count())
            .select_from(PlotPartnership)
            .where(PlotPartnership.land_owner_id == owner.id)
        )
        units = await self.session.scalar(
            select(func.count()).select_from(Unit).where(Unit.land_owner_id == owner.id)
        )
        if partnerships or units:
            raise Conflict(
                "This owner is a partner on a plot or holds units", code=ErrorCode.IN_USE
            )
        _soft_delete(owner, actor_id)
        await self.session.commit()


# ====================================================================================
# Plots and partnerships
# ====================================================================================


class PlotService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.projects = ProjectService(session)

    async def get(self, plot_id: uuid.UUID) -> Plot:
        plot = await get_live(self.session, Plot, plot_id)
        if plot is None:
            raise NotFound("Plot not found", code=ErrorCode.PLOT_NOT_FOUND)
        return plot

    async def _code_taken(
        self, project_id: uuid.UUID, code: str, exclude_id: uuid.UUID | None = None
    ) -> bool:
        stmt = select(Plot.id).where(
            Plot.project_id == project_id, func.lower(Plot.code) == code.lower()
        )
        if exclude_id:
            stmt = stmt.where(Plot.id != exclude_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def list_for_project(self, project_id: uuid.UUID) -> list[PlotOut]:
        await self.projects.get(project_id)
        plots = (
            (
                await self.session.execute(
                    select(Plot).where(Plot.project_id == project_id).order_by(Plot.code)
                )
            )
            .scalars()
            .all()
        )
        return await self._outs(list(plots))

    async def out(self, plot_id: uuid.UUID) -> PlotOut:
        return (await self._outs([await self.get(plot_id)]))[0]

    async def _outs(self, plots: list[Plot]) -> list[PlotOut]:
        ids = [p.id for p in plots]
        if not ids:
            return []
        partnerships = (
            (
                await self.session.execute(
                    select(PlotPartnership)
                    .where(PlotPartnership.plot_id.in_(ids))
                    .options(selectinload(PlotPartnership.land_owner))
                    .order_by(PlotPartnership.created_at)
                )
            )
            .scalars()
            .all()
        )
        buildings = (
            (
                await self.session.execute(
                    select(Building).where(Building.plot_id.in_(ids)).order_by(Building.code)
                )
            )
            .scalars()
            .all()
        )
        unit_counts = dict(
            (
                await self.session.execute(
                    select(Unit.building_id, func.count())
                    .where(Unit.building_id.in_([b.id for b in buildings]))
                    .group_by(Unit.building_id)
                )
            ).all()
        )
        share_units = await self._owner_share_units(ids)
        out = []
        for plot in plots:
            item = PlotOut.model_validate(plot)
            item.partnerships = [
                _partnership_out(p, share_units.get((p.plot_id, p.land_owner_id), 0))
                for p in partnerships
                if p.plot_id == plot.id
            ]
            item.buildings = [
                BuildingBrief.model_validate(b).model_copy(
                    update={"unit_count": unit_counts.get(b.id, 0)}
                )
                for b in buildings
                if b.plot_id == plot.id
            ]
            out.append(item)
        return out

    async def _owner_share_units(
        self, plot_ids: list[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, uuid.UUID], int]:
        rows = await self.session.execute(
            select(Building.plot_id, Unit.land_owner_id, func.count())
            .join(Building, Building.id == Unit.building_id)
            .where(Building.plot_id.in_(plot_ids), Unit.land_owner_id.is_not(None))
            .group_by(Building.plot_id, Unit.land_owner_id)
        )
        return {(row[0], row[1]): row[2] for row in rows if row[1] is not None}

    async def create(self, project_id: uuid.UUID, data: PlotCreate) -> Plot:
        project = await self.projects.get(project_id)
        if await self._code_taken(project.id, data.code):
            raise _code_taken()
        plot = Plot(project_id=project.id, **data.model_dump())
        self.session.add(plot)
        await self.session.commit()
        return plot

    async def update(self, plot_id: uuid.UUID, data: PlotUpdate) -> Plot:
        plot = await self.get(plot_id)
        check_version(plot.version, data.version)
        fields = _updated_fields(data, required=("code", "area_m2", "ownership"))
        if (
            "code" in fields
            and data.code
            and await self._code_taken(plot.project_id, data.code, plot.id)
        ):
            raise _code_taken()
        if data.ownership is PlotOwnership.OWNED and await self._partner_count(plot.id):
            raise Conflict(
                "Remove the plot's partners before marking it as owned",
                code=ErrorCode.PLOT_HAS_PARTNERS,
            )
        _apply(plot, data, fields)
        await self.session.commit()
        return plot

    async def _partner_count(self, plot_id: uuid.UUID) -> int:
        return (
            await self.session.scalar(
                select(func.count())
                .select_from(PlotPartnership)
                .where(PlotPartnership.plot_id == plot_id)
            )
        ) or 0

    async def delete(self, plot_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        plot = await self.get(plot_id)
        buildings = await self.session.scalar(
            select(func.count()).select_from(Building).where(Building.plot_id == plot.id)
        )
        if buildings or await self._partner_count(plot.id):
            raise Conflict("Delete the plot's buildings and partners first", code=ErrorCode.IN_USE)
        _soft_delete(plot, actor_id)
        await self.session.commit()

    # ---------------- partnerships ----------------

    async def get_partnership(self, partnership_id: uuid.UUID) -> PlotPartnership:
        partnership = await get_live(self.session, PlotPartnership, partnership_id)
        if partnership is None:
            raise NotFound("Partnership not found", code=ErrorCode.PARTNERSHIP_NOT_FOUND)
        return partnership

    async def partnership_out(self, partnership_id: uuid.UUID) -> PartnershipOut:
        stmt = (
            select(PlotPartnership)
            .where(PlotPartnership.id == partnership_id)
            .options(selectinload(PlotPartnership.land_owner))
        )
        partnership = (await self.session.execute(stmt)).scalar_one_or_none()
        if partnership is None:
            raise NotFound("Partnership not found", code=ErrorCode.PARTNERSHIP_NOT_FOUND)
        units = await self._owner_share_units([partnership.plot_id])
        return _partnership_out(
            partnership, units.get((partnership.plot_id, partnership.land_owner_id), 0)
        )

    async def _check_total_share(
        self, plot_id: uuid.UUID, pct: Decimal, exclude_id: uuid.UUID | None = None
    ) -> None:
        stmt = select(func.coalesce(func.sum(PlotPartnership.owner_share_pct), 0)).where(
            PlotPartnership.plot_id == plot_id
        )
        if exclude_id:
            stmt = stmt.where(PlotPartnership.id != exclude_id)
        others = Decimal((await self.session.scalar(stmt)) or 0)
        if others + pct > 100:
            raise ValidationFailed(
                "Partners' shares of a plot can't add up to more than 100%",
                code=ErrorCode.PARTNER_SHARES_EXCEED,
                extra={"field": "owner_share_pct", "available_pct": str(100 - others)},
            )

    async def add_partner(self, plot_id: uuid.UUID, data: PartnershipCreate) -> PlotPartnership:
        # Lock the plot so two partners added at once can't exceed 100 % together.
        plot = (
            await self.session.execute(select(Plot).where(Plot.id == plot_id).with_for_update())
        ).scalar_one_or_none()
        if plot is None:
            raise NotFound("Plot not found", code=ErrorCode.PLOT_NOT_FOUND)
        await LandOwnerService(self.session).get(data.land_owner_id)
        exists = await self.session.scalar(
            select(func.count())
            .select_from(PlotPartnership)
            .where(
                PlotPartnership.plot_id == plot.id,
                PlotPartnership.land_owner_id == data.land_owner_id,
            )
        )
        if exists:
            raise Conflict(
                "This owner is already a partner on the plot",
                extra={"field": "land_owner_id"},
            )
        await self._check_total_share(plot.id, data.owner_share_pct)
        if plot.ownership is not PlotOwnership.PARTNERSHIP:
            plot.ownership = PlotOwnership.PARTNERSHIP
        partnership = PlotPartnership(plot_id=plot.id, **data.model_dump())
        self.session.add(partnership)
        await self.session.commit()
        return partnership

    async def update_partner(
        self, partnership_id: uuid.UUID, data: PartnershipUpdate
    ) -> PlotPartnership:
        partnership = await self.get_partnership(partnership_id)
        check_version(partnership.version, data.version)
        fields = _updated_fields(data, required=("owner_share_pct",))
        if "owner_share_pct" in fields and data.owner_share_pct is not None:
            await self._check_total_share(
                partnership.plot_id, data.owner_share_pct, exclude_id=partnership.id
            )
        if "agreement_document_id" in fields and data.agreement_document_id is not None:
            document = await get_live(self.session, Document, data.agreement_document_id)
            if document is None or document.plot_id != partnership.plot_id:
                raise NotFound("Document not found", code=ErrorCode.DOCUMENT_NOT_FOUND)
            if document.kind is not DocumentKind.AGREEMENT:
                raise ValidationFailed(
                    "Choose the partnership agreement",
                    code=ErrorCode.DOCUMENT_TYPE_INVALID,
                    extra={"field": "agreement_document_id"},
                )
        _apply(partnership, data, fields)
        await self.session.commit()
        return partnership

    async def remove_partner(self, partnership_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        partnership = await self.get_partnership(partnership_id)
        units = await self._owner_share_units([partnership.plot_id])
        if units.get((partnership.plot_id, partnership.land_owner_id)):
            raise Conflict("Release this owner's units on the plot first", code=ErrorCode.IN_USE)
        _soft_delete(partnership, actor_id)
        await self.session.commit()


def _partnership_out(partnership: PlotPartnership, units: int) -> PartnershipOut:
    return PartnershipOut(
        id=partnership.id,
        plot_id=partnership.plot_id,
        land_owner=LandOwnerSummary.model_validate(partnership.land_owner),
        owner_share_pct=partnership.owner_share_pct,
        agreement_date=partnership.agreement_date,
        agreement_document_id=partnership.agreement_document_id,
        notes=partnership.notes,
        owner_share_units=units,
        version=partnership.version,
    )


# ====================================================================================
# Buildings and floors
# ====================================================================================


class BuildingService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, building_id: uuid.UUID) -> Building:
        building = await get_live(self.session, Building, building_id)
        if building is None:
            raise NotFound("Building not found", code=ErrorCode.BUILDING_NOT_FOUND)
        return building

    async def floors(self, building_id: uuid.UUID) -> list[Floor]:
        stmt = select(Floor).where(Floor.building_id == building_id).order_by(Floor.level.desc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def out(self, building_id: uuid.UUID) -> BuildingOut:
        building = await self.get(building_id)
        count = await self.session.scalar(
            select(func.count()).select_from(Unit).where(Unit.building_id == building.id)
        )
        out = BuildingOut.model_validate(building)
        out.unit_count = count or 0
        out.floors = [FloorOut.model_validate(f) for f in await self.floors(building.id)]
        return out

    async def _code_taken(
        self, project_id: uuid.UUID, code: str, exclude_id: uuid.UUID | None = None
    ) -> bool:
        stmt = select(Building.id).where(
            Building.project_id == project_id, func.lower(Building.code) == code.lower()
        )
        if exclude_id:
            stmt = stmt.where(Building.id != exclude_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def create(self, plot_id: uuid.UUID, data: BuildingCreate) -> Building:
        plot = await PlotService(self.session).get(plot_id)
        if await self._code_taken(plot.project_id, data.code):
            raise _code_taken()
        building = Building(plot_id=plot.id, project_id=plot.project_id, **data.model_dump())
        self.session.add(building)
        await self.session.flush()
        await self._sync_floors(building)
        await self.session.commit()
        return building

    async def update(self, building_id: uuid.UUID, data: BuildingUpdate) -> Building:
        building = await self.get(building_id)
        check_version(building.version, data.version)
        fields = _updated_fields(
            data, required=("code", "floors_above", "floors_below", "has_roof", "status")
        )
        if (
            "code" in fields
            and data.code
            and await self._code_taken(building.project_id, data.code, building.id)
        ):
            raise _code_taken()
        _apply(building, data, fields)
        if fields & {"floors_above", "floors_below", "has_roof"}:
            await self._sync_floors(building)
        await self.session.commit()
        return building

    async def _sync_floors(self, building: Building) -> None:
        """Make the floors match the counts. Order matters for the unique (building, level)
        index: remove extras, then move the roof, then add the missing levels."""
        floors = await self.floors(building.id)
        regular = {f.level: f for f in floors if not f.is_roof}
        roof = next((f for f in floors if f.is_roof), None)
        wanted = set(layout.desired_levels(building.floors_above, building.floors_below))
        roof_level = building.floors_above + 1

        doomed = [f for level, f in regular.items() if level not in wanted]
        if roof is not None and not building.has_roof:
            doomed.append(roof)
        if doomed:
            busy = (
                (
                    await self.session.execute(
                        select(Floor.label_ar)
                        .join(Unit, Unit.floor_id == Floor.id)
                        .where(Floor.id.in_([f.id for f in doomed]))
                        .distinct()
                    )
                )
                .scalars()
                .all()
            )
            if busy:
                raise Conflict(
                    "Some floors that would be removed still have units",
                    code=ErrorCode.FLOOR_HAS_UNITS,
                    extra={"floors": sorted(busy)},
                )
            now = utcnow()
            for floor in doomed:
                floor.deleted_at = now
            await self.session.flush()

        if building.has_roof and roof is not None and roof.level != roof_level:
            roof.level = roof_level
            await self.session.flush()

        for level in sorted(wanted - set(regular)):
            label_ar, label_en = layout.floor_labels(level)
            self.session.add(
                Floor(building_id=building.id, level=level, label_ar=label_ar, label_en=label_en)
            )
        if building.has_roof and roof is None:
            label_ar, label_en = layout.floor_labels(roof_level, is_roof=True)
            self.session.add(
                Floor(
                    building_id=building.id,
                    level=roof_level,
                    is_roof=True,
                    label_ar=label_ar,
                    label_en=label_en,
                )
            )
        await self.session.flush()

    async def delete(self, building_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        building = await self.get(building_id)
        units = await self.session.scalar(
            select(func.count()).select_from(Unit).where(Unit.building_id == building.id)
        )
        if units:
            raise Conflict("Delete the building's units first", code=ErrorCode.IN_USE)
        now = utcnow()
        for floor in await self.floors(building.id):
            floor.deleted_at = now
            floor.deleted_by_id = actor_id
        _soft_delete(building, actor_id)
        await self.session.commit()

    async def update_floor(self, floor_id: uuid.UUID, data: FloorUpdate) -> Floor:
        floor = await get_live(self.session, Floor, floor_id)
        if floor is None:
            raise NotFound("Floor not found", code=ErrorCode.FLOOR_NOT_FOUND)
        check_version(floor.version, data.version)
        _apply(floor, data, _updated_fields(data, required=("label_ar",)))
        await self.session.commit()
        return floor


# ====================================================================================
# Units
# ====================================================================================


class UnitService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.buildings = BuildingService(session)

    async def get(self, unit_id: uuid.UUID, *, lock: bool = False, fresh: bool = False) -> Unit:
        stmt = select(Unit).where(Unit.id == unit_id).options(selectinload(Unit.land_owner))
        if lock:
            stmt = stmt.with_for_update(of=Unit)
        if fresh:
            # Re-read the row (its status may come from a trigger) without expiring the
            # rest of the session.
            stmt = stmt.execution_options(populate_existing=True)
        unit = (await self.session.execute(stmt)).scalar_one_or_none()
        if unit is None:
            raise NotFound("Unit not found", code=ErrorCode.UNIT_NOT_FOUND)
        return unit

    async def out(self, unit_id: uuid.UUID) -> UnitOut:
        return UnitOut.model_validate(await self.get(unit_id, fresh=True))

    def _base_list(self) -> Select[Any]:
        # (Unit, project code, name ar, name en, building code, level, label ar, label en)
        stmt = (
            select(
                Unit,
                Project.code,
                Project.name_ar,
                Project.name_en,
                Building.code,
                Floor.level,
                Floor.label_ar,
                Floor.label_en,
            )
            .join(Project, Project.id == Unit.project_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Floor, Floor.id == Unit.floor_id)
            .options(selectinload(Unit.land_owner))
        )
        return cast("Select[Any]", stmt)

    async def list(
        self,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        project_id: uuid.UUID | None = None,
        building_id: uuid.UUID | None = None,
        statuses: list[UnitStatus] | None = None,
        unit_types: list[UnitType] | None = None,
        bedrooms: int | None = None,
        min_area: Decimal | None = None,
        max_area: Decimal | None = None,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
    ) -> Page[UnitListItem]:
        stmt = self._base_list()
        if q and q.strip():
            stmt = stmt.where(
                Unit.code.ilike(like_pattern(normalize_digits(q.strip())), escape="\\")
            )
        conditions: list[Any] = []
        if project_id is not None:
            conditions.append(Unit.project_id == project_id)
        if building_id is not None:
            conditions.append(Unit.building_id == building_id)
        if statuses:
            conditions.append(Unit.status.in_(statuses))
        if unit_types:
            conditions.append(Unit.unit_type.in_(unit_types))
        if bedrooms is not None:
            conditions.append(Unit.bedrooms >= bedrooms)
        if min_area is not None:
            conditions.append(Unit.area_m2 >= min_area)
        if max_area is not None:
            conditions.append(Unit.area_m2 <= max_area)
        if min_price is not None:
            conditions.append(Unit.total_price >= min_price)
        if max_price is not None:
            conditions.append(Unit.total_price <= max_price)
        if conditions:
            stmt = stmt.where(*conditions)
        rows, total = await paginate_rows(self.session, stmt, params, UNIT_SORTER.parse(sort))
        items = [
            UnitListItem.model_validate(
                {
                    **UnitOut.model_validate(row[0]).model_dump(),
                    "project_code": row[1],
                    "project_name_ar": row[2],
                    "project_name_en": row[3],
                    "building_code": row[4],
                    "floor_level": row[5],
                    "floor_label_ar": row[6],
                    "floor_label_en": row[7],
                }
            )
            for row in rows
        ]
        return make_page(items, total, params)

    async def _floor_in_building(self, floor_id: uuid.UUID, building_id: uuid.UUID) -> Floor:
        floor = await get_live(self.session, Floor, floor_id)
        if floor is None or floor.building_id != building_id:
            raise ValidationFailed(
                "The floor isn't in this building",
                code=ErrorCode.FLOOR_NOT_IN_BUILDING,
                extra={"field": "floor_id"},
            )
        return floor

    async def _code_taken(
        self, project_id: uuid.UUID, code: str, exclude_id: uuid.UUID | None = None
    ) -> bool:
        stmt = select(Unit.id).where(
            Unit.project_id == project_id, func.lower(Unit.code) == code.lower()
        )
        if exclude_id:
            stmt = stmt.where(Unit.id != exclude_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def create(self, building_id: uuid.UUID, data: UnitCreate) -> Unit:
        building = await self.buildings.get(building_id)
        floor = await self._floor_in_building(data.floor_id, building.id)
        if await self._code_taken(building.project_id, data.code):
            raise _code_taken()
        unit = Unit(
            project_id=building.project_id,
            building_id=building.id,
            floor_id=floor.id,
            code=data.code,
            **data.model_dump(exclude={"floor_id", "code"}),
        )
        self.session.add(unit)
        await self.session.flush()
        await ActivePricing(self.session).price_new_units(building.project_id, [(unit, floor)])
        await self.session.commit()
        return unit

    async def create_bulk(self, building_id: uuid.UUID, data: BulkUnitsCreate) -> BulkUnitsResult:
        building = await self.buildings.get(building_id)
        floors = {
            f.level: f
            for f in await self.buildings.floors(building.id)
            if data.from_level <= f.level <= data.to_level
        }
        wanted = set(range(data.from_level, data.to_level + 1))
        if missing := sorted(wanted - set(floors)):
            raise ValidationFailed(
                "The building has no such floors",
                code=ErrorCode.FLOOR_NOT_IN_BUILDING,
                extra={"field": "to_level", "missing_levels": missing},
            )
        existing = {
            code.lower()
            for code in (
                await self.session.execute(
                    select(Unit.code).where(Unit.project_id == building.project_id)
                )
            ).scalars()
        }
        created: list[tuple[Unit, Floor]] = []
        skipped: list[str] = []
        for level in sorted(floors):
            floor = floors[level]
            for template in data.units:
                code = layout.unit_code(
                    data.code_pattern,
                    building=building.code,
                    level=floor.level,
                    is_roof=floor.is_roof,
                    suffix=template.suffix,
                )
                if code.lower() in existing:
                    if not data.skip_existing:
                        raise Conflict(
                            f"Unit {code} already exists",
                            code=ErrorCode.CODE_TAKEN,
                            extra={"code": code},
                        )
                    skipped.append(code)
                    continue
                existing.add(code.lower())
                unit = Unit(
                    project_id=building.project_id,
                    building_id=building.id,
                    floor_id=floor.id,
                    code=code,
                    **UnitFields.model_validate(template.model_dump()).model_dump(),
                )
                self.session.add(unit)
                created.append((unit, floor))
        await self.session.flush()
        await ActivePricing(self.session).price_new_units(building.project_id, created)
        await self.session.commit()
        return BulkUnitsResult(created=len(created), skipped_codes=skipped)

    @staticmethod
    def _ensure_editable(unit: Unit) -> None:
        if unit.status not in EDITABLE_STATUSES:
            raise Conflict(
                "This unit is in a sale process and can't be changed",
                code=ErrorCode.UNIT_LOCKED,
                extra={"status": unit.status.value},
            )

    async def update(self, unit_id: uuid.UUID, data: UnitUpdate) -> Unit:
        unit = await self.get(unit_id, lock=True)
        check_version(unit.version, data.version)
        self._ensure_editable(unit)
        fields = _updated_fields(
            data,
            required=(
                "code",
                "floor_id",
                "unit_type",
                "floors_span",
                "area_m2",
                "outdoor_area_m2",
                "finishing",
            ),
        )
        if (
            "code" in fields
            and data.code
            and await self._code_taken(unit.project_id, data.code, unit.id)
        ):
            raise _code_taken()
        if "floor_id" in fields and data.floor_id:
            await self._floor_in_building(data.floor_id, unit.building_id)
        _apply(unit, data, fields)
        if unit.net_area_m2 is not None and unit.net_area_m2 > unit.area_m2:
            raise ValidationFailed(
                "Net area can't be larger than the gross area", extra={"field": "net_area_m2"}
            )
        if fields & PRICING_FIELDS:
            await self.session.flush()
            await ActivePricing(self.session).reprice_unit(unit)
        await self.session.commit()
        return unit

    async def delete(self, unit_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        unit = await self.get(unit_id, lock=True)
        self._ensure_editable(unit)
        _soft_delete(unit, actor_id)
        await self.session.commit()

    async def assign_owner_share(self, unit_id: uuid.UUID, data: OwnerShareAssign) -> Unit:
        unit = await self.get(unit_id, lock=True)
        check_version(unit.version, data.version)
        if unit.status is not UnitStatus.AVAILABLE:
            raise Conflict(
                "Only an available unit can become an owner share",
                code=ErrorCode.UNIT_NOT_AVAILABLE,
                extra={"status": unit.status.value},
            )
        await LandOwnerService(self.session).get(data.land_owner_id)
        plot_id = await self.session.scalar(
            select(Building.plot_id).where(Building.id == unit.building_id)
        )
        partner = await self.session.scalar(
            select(func.count())
            .select_from(PlotPartnership)
            .where(
                PlotPartnership.plot_id == plot_id,
                PlotPartnership.land_owner_id == data.land_owner_id,
            )
        )
        if not partner:
            raise ValidationFailed(
                "This owner isn't a partner on the unit's plot",
                code=ErrorCode.OWNER_NOT_PARTNER,
                extra={"field": "land_owner_id"},
            )
        unit.land_owner_id = data.land_owner_id
        unit.status = UnitStatus.OWNER_SHARE
        # Owner shares are outside sales: no price.
        unit.price_per_m2 = unit.total_price = None
        unit.price_list_id = None
        await self.session.commit()
        return unit

    async def release_owner_share(self, unit_id: uuid.UUID, data: OwnerShareRelease) -> Unit:
        unit = await self.get(unit_id, lock=True)
        check_version(unit.version, data.version)
        if unit.status is not UnitStatus.OWNER_SHARE:
            raise Conflict(
                "This unit isn't an owner share",
                code=ErrorCode.UNIT_NOT_OWNER_SHARE,
                extra={"status": unit.status.value},
            )
        previous_owner = unit.land_owner_id
        unit.land_owner_id = None
        unit.status = UnitStatus.AVAILABLE
        await self.session.flush()
        await ActivePricing(self.session).reprice_unit(unit)
        record(
            self.session,
            AuditAction.STATE_CHANGE,
            "units",
            unit.id,
            before={"status": "owner_share", "land_owner_id": str(previous_owner)},
            after={"status": "available", "land_owner_id": None},
            reason=data.reason,
        )
        await self.session.commit()
        return unit


# ====================================================================================
# Keeping unit prices in step with the active price list
# ====================================================================================


class ActivePricing:
    """Units added or changed after a list was activated get their price from that list's
    rules, so they can be sold without waiting for a new list. A price set by hand in the
    list is kept as is."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _active(self, project_id: uuid.UUID) -> PriceList | None:
        stmt = select(PriceList).where(
            PriceList.project_id == project_id, PriceList.status == PriceListStatus.ACTIVE
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def price_new_units(self, project_id: uuid.UUID, units: list[tuple[Unit, Floor]]) -> None:
        active = await self._active(project_id)
        if active is None or active.rules is None or not units:
            return
        rules = PricingRules.model_validate(active.rules)
        for unit, floor in units:
            self._price(unit, floor, rules, active)
        await self.session.flush()

    async def reprice_unit(self, unit: Unit) -> None:
        if unit.status is UnitStatus.OWNER_SHARE:
            return
        active = await self._active(unit.project_id)
        if active is None:
            return
        item = (
            await self.session.execute(
                select(PriceListItem).where(
                    PriceListItem.price_list_id == active.id, PriceListItem.unit_id == unit.id
                )
            )
        ).scalar_one_or_none()
        if item is not None and (item.is_manual or active.rules is None):
            unit.price_per_m2, unit.total_price = item.price_per_m2, item.total_price
            unit.price_list_id = active.id
            return
        if active.rules is None:
            return
        floor = await self.session.get(Floor, unit.floor_id)
        if floor is None:
            return
        self._price(unit, floor, PricingRules.model_validate(active.rules), active, item)

    def _price(
        self,
        unit: Unit,
        floor: Floor,
        rules: PricingRules,
        active: PriceList,
        item: PriceListItem | None = None,
    ) -> None:
        try:
            rate, total = price_unit(rules, priced(unit, floor))
        except PriceNotPositive:
            return  # left unpriced; the next list fixes it
        unit.price_per_m2, unit.total_price, unit.price_list_id = rate, total, active.id
        if item is None:
            self.session.add(
                PriceListItem(
                    price_list_id=active.id, unit_id=unit.id, price_per_m2=rate, total_price=total
                )
            )
        else:
            item.price_per_m2, item.total_price = rate, total


def priced(unit: Unit, floor: Floor) -> PricedUnit:
    return PricedUnit(
        unit_type=unit.unit_type,
        view=unit.view,
        finishing=unit.finishing,
        floor_level=floor.level,
        is_roof=floor.is_roof,
        area_m2=Decimal(unit.area_m2),
        outdoor_area_m2=Decimal(unit.outdoor_area_m2 or 0),
    )


__all__ = [
    "ActivePricing",
    "BuildingService",
    "LandOwnerService",
    "PlotService",
    "ProjectService",
    "UnitService",
    "check_version",
    "priced",
]
