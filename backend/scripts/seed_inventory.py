"""Demo inventory: two Eshbelia projects in Sadat City (fictional data).

Built through the real services, so floors, unit codes, owner shares and price activation
follow the same rules as the API. A project whose code already exists is left alone.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.inventory.models import (
    BuildingStatus,
    Finishing,
    PlotOwnership,
    Project,
    ProjectStatus,
    Unit,
    UnitType,
    UnitView,
)
from app.modules.inventory.price_lists import PriceListService
from app.modules.inventory.schemas import (
    BuildingCreate,
    BulkUnitsCreate,
    GenerateRequest,
    LandOwnerCreate,
    OwnerShareAssign,
    PartnershipCreate,
    PlotCreate,
    PriceListCreate,
    PricingRules,
    ProjectCreate,
    UnitTemplate,
)
from app.modules.inventory.service import (
    BuildingService,
    LandOwnerService,
    PlotService,
    ProjectService,
    UnitService,
)

log = get_logger("seed")

D = Decimal


def _tpl(
    suffix: str,
    area: int,
    beds: int,
    view: UnitView,
    *,
    unit_type: UnitType = UnitType.APARTMENT,
    outdoor: int = 0,
    baths: int = 2,
    finishing: Finishing = Finishing.SEMI_FINISHED,
) -> UnitTemplate:
    return UnitTemplate(
        suffix=suffix,
        area_m2=D(area),
        net_area_m2=(D(area) * D("0.82")).quantize(D("0.01")),
        outdoor_area_m2=D(outdoor),
        bedrooms=beds,
        bathrooms=baths,
        view=view,
        unit_type=unit_type,
        finishing=finishing,
    )


@dataclass(frozen=True)
class BuildingSpec:
    code: str
    floors_above: int
    status: BuildingStatus
    ground: list[UnitTemplate]
    typical: list[UnitTemplate]
    roof: list[UnitTemplate] = field(default_factory=list)
    delivery: date | None = None


@dataclass(frozen=True)
class PlotSpec:
    code: str
    number: str
    area: int
    buildings: list[BuildingSpec]
    partner: tuple[str, str, str, Decimal] | None = None  # name ar, name en, phone, share %
    owner_share_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProjectSpec:
    data: ProjectCreate
    plots: list[PlotSpec]
    rules: PricingRules
    next_rules: PricingRules | None = None  # left as a draft, for the price-list screen


SEVENTH_TYPICAL = [
    _tpl("01", 165, 3, UnitView.CORNER, baths=3),
    _tpl("02", 140, 3, UnitView.STREET),
    _tpl("03", 120, 2, UnitView.BACK),
    _tpl("04", 150, 3, UnitView.GARDEN),
]
SEVENTH_GROUND = [
    _tpl("01", 165, 3, UnitView.CORNER, outdoor=70, baths=3),
    _tpl("02", 140, 3, UnitView.GARDEN, outdoor=55),
    _tpl("03", 120, 2, UnitView.BACK, outdoor=40),
    _tpl("04", 150, 3, UnitView.GARDEN, outdoor=60),
]
SEVENTH_ROOF = [
    _tpl("01", 190, 3, UnitView.CORNER, unit_type=UnitType.PENTHOUSE, outdoor=110, baths=3),
    _tpl("02", 120, 2, UnitView.STREET, unit_type=UnitType.ROOF, outdoor=80),
]

FOURTH_TYPICAL = [
    _tpl("1", 130, 3, UnitView.MAIN_ROAD),
    _tpl("2", 115, 2, UnitView.STREET),
    _tpl("3", 125, 3, UnitView.BACK),
]
FOURTH_GROUND = [
    _tpl("1", 130, 3, UnitView.MAIN_ROAD, outdoor=45),
    _tpl("2", 115, 2, UnitView.GARDEN, outdoor=50),
    _tpl("3", 125, 3, UnitView.BACK, outdoor=35),
]
FOURTH_ROOF = [
    _tpl("1", 240, 4, UnitView.MAIN_ROAD, unit_type=UnitType.DUPLEX, outdoor=90, baths=3),
]

PROJECTS = [
    ProjectSpec(
        data=ProjectCreate(
            code="ESH-D7",
            name_ar="إشبيلية ريزيدنس - الحي السابع",
            name_en="Eshbelia Residence - District 7",
            city="مدينة السادات",
            district="الحي السابع",
            address="المنطقة السكنية الثالثة، بجوار المحور المركزي",
            description="ثلاث عمارات أرضي + خمسة أدوار وروف، تشطيب نصف تشطيب.",
            status=ProjectStatus.UNDER_CONSTRUCTION,
            launch_date=date(2026, 3, 1),
            expected_delivery_date=date(2028, 12, 31),
            lat=D("30.364200"),
            lng=D("30.512300"),
        ),
        plots=[
            PlotSpec(
                code="P-12",
                number="12",
                area=1150,
                buildings=[
                    BuildingSpec(
                        "A",
                        5,
                        BuildingStatus.FINISHING,
                        SEVENTH_GROUND,
                        SEVENTH_TYPICAL,
                        SEVENTH_ROOF,
                        date(2028, 6, 30),
                    ),
                    BuildingSpec(
                        "B",
                        5,
                        BuildingStatus.STRUCTURE,
                        SEVENTH_GROUND,
                        SEVENTH_TYPICAL,
                        SEVENTH_ROOF,
                        date(2028, 9, 30),
                    ),
                ],
            ),
            PlotSpec(
                code="P-14",
                number="14",
                area=980,
                buildings=[
                    BuildingSpec(
                        "C",
                        5,
                        BuildingStatus.PLANNED,
                        SEVENTH_GROUND,
                        SEVENTH_TYPICAL,
                        SEVENTH_ROOF,
                        date(2028, 12, 31),
                    ),
                ],
                partner=("الحاج سيد عبد العظيم", "Sayed Abdelazim", "01005550101", D("35")),
                owner_share_codes=("C-302", "C-303", "C-402", "C-403", "C-502", "C-503"),
            ),
        ],
        rules=PricingRules(
            base_price_per_m2=D(11500),
            outdoor_price_per_m2=D(3500),
            floor_adjustments={0: D(400), 1: D(250), 2: D(150), 3: D(0), 4: D(-150), 5: D(-300)},
            roof_adjustment=D(600),
            view_adjustments={
                UnitView.CORNER: D(450),
                UnitView.GARDEN: D(300),
                UnitView.BACK: D(-350),
            },
            type_adjustments={UnitType.PENTHOUSE: D(800)},
            round_to=1000,
        ),
        next_rules=PricingRules(
            base_price_per_m2=D(12300),
            outdoor_price_per_m2=D(3800),
            floor_adjustments={0: D(400), 1: D(250), 2: D(150), 3: D(0), 4: D(-150), 5: D(-300)},
            roof_adjustment=D(600),
            view_adjustments={
                UnitView.CORNER: D(500),
                UnitView.GARDEN: D(300),
                UnitView.BACK: D(-350),
            },
            type_adjustments={UnitType.PENTHOUSE: D(900)},
            round_to=1000,
        ),
    ),
    ProjectSpec(
        data=ProjectCreate(
            code="ESH-D4",
            name_ar="إشبيلية جاردنز - الحي الرابع",
            name_en="Eshbelia Gardens - District 4",
            city="مدينة السادات",
            district="الحي الرابع",
            address="امتداد الحي الرابع، على الطريق الرئيسي",
            description="عمارتان أرضي + أربعة أدوار، دوبلكس على السطح.",
            status=ProjectStatus.UNDER_CONSTRUCTION,
            launch_date=date(2026, 9, 15),
            expected_delivery_date=date(2029, 6, 30),
        ),
        plots=[
            PlotSpec(
                code="P-31",
                number="31",
                area=900,
                buildings=[
                    BuildingSpec(
                        "G1",
                        4,
                        BuildingStatus.EXCAVATION,
                        FOURTH_GROUND,
                        FOURTH_TYPICAL,
                        FOURTH_ROOF,
                        date(2029, 3, 31),
                    ),
                    BuildingSpec(
                        "G2",
                        4,
                        BuildingStatus.PLANNED,
                        FOURTH_GROUND,
                        FOURTH_TYPICAL,
                        FOURTH_ROOF,
                        date(2029, 6, 30),
                    ),
                ],
            ),
        ],
        rules=PricingRules(
            base_price_per_m2=D(10200),
            outdoor_price_per_m2=D(3000),
            floor_adjustments={0: D(300), 1: D(200), 2: D(100), 3: D(0), 4: D(-150)},
            roof_adjustment=D(500),
            view_adjustments={UnitView.MAIN_ROAD: D(250), UnitView.BACK: D(-300)},
            type_adjustments={UnitType.DUPLEX: D(600)},
            round_to=1000,
        ),
    ),
]


async def _seed_project(
    session: AsyncSession, spec: ProjectSpec, actor_id: uuid.UUID | None
) -> int:
    project = await ProjectService(session).create(spec.data)
    plots, buildings, units = PlotService(session), BuildingService(session), UnitService(session)
    for plot_spec in spec.plots:
        plot = await plots.create(
            project.id,
            PlotCreate(
                code=plot_spec.code,
                plot_number=plot_spec.number,
                area_m2=D(plot_spec.area),
                ownership=(PlotOwnership.PARTNERSHIP if plot_spec.partner else PlotOwnership.OWNED),
            ),
        )
        for b in plot_spec.buildings:
            building = await buildings.create(
                plot.id,
                BuildingCreate(
                    code=b.code,
                    floors_above=b.floors_above,
                    has_roof=bool(b.roof),
                    status=b.status,
                    delivery_date=b.delivery,
                ),
            )
            pattern = (
                "{building}-{floor}{unit}"
                if len(b.typical[0].suffix) > 1
                else ("{building}-{floor}0{unit}")
            )
            layouts = [(0, 0, b.ground), (1, b.floors_above, b.typical)]
            if b.roof:
                layouts.append((b.floors_above + 1, b.floors_above + 1, b.roof))
            for low, high, templates in layouts:
                await units.create_bulk(
                    building.id,
                    BulkUnitsCreate(
                        from_level=low, to_level=high, code_pattern=pattern, units=templates
                    ),
                )
        if plot_spec.partner:
            name_ar, name_en, phone, share = plot_spec.partner
            owner = await LandOwnerService(session).create(
                LandOwnerCreate(full_name_ar=name_ar, full_name_en=name_en, phone=phone)
            )
            await plots.add_partner(
                plot.id,
                PartnershipCreate(
                    land_owner_id=owner.id,
                    owner_share_pct=share,
                    agreement_date=date(2025, 11, 20),
                    notes="حصة المالك وحدات كاملة بالعمارة C بدلاً من نسبة من الثمن.",
                ),
            )
            for code in plot_spec.owner_share_codes:
                unit = (
                    await session.execute(
                        select(Unit).where(Unit.project_id == project.id, Unit.code == code)
                    )
                ).scalar_one()
                await units.assign_owner_share(
                    unit.id, OwnerShareAssign(land_owner_id=owner.id, version=unit.version)
                )

    price_lists = PriceListService(session)
    v1 = await price_lists.create(
        project.id, PriceListCreate(name="قائمة الإطلاق", rules=spec.rules)
    )
    await price_lists.generate(v1.id, GenerateRequest(version=v1.version))
    await price_lists.activate(v1.id, v1.version, actor_id)
    if spec.next_rules:
        v2 = await price_lists.create(
            project.id,
            PriceListCreate(
                name="زيادة الربع الأول",
                rules=spec.next_rules,
                notes="مسودة: زيادة حوالي 7% بعد بيع 30% من الوحدات.",
            ),
        )
        await price_lists.generate(v2.id, GenerateRequest(version=v2.version))
    count = await session.scalar(
        select(func.count()).select_from(Unit).where(Unit.project_id == project.id)
    )
    return count or 0


async def seed_inventory(session: AsyncSession, actor_id: uuid.UUID | None) -> None:
    existing = set((await session.execute(select(Project.code))).scalars())
    created = 0
    for spec in PROJECTS:
        if spec.data.code in existing:
            continue
        units = await _seed_project(session, spec, actor_id)
        created += 1
        log.info("seed_project", code=spec.data.code, units=units)
    log.info("seed_inventory", projects_created=created)
