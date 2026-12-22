from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.core.arabic import normalize_digits
from app.modules.inventory.models import (
    BuildingStatus,
    Finishing,
    PlotOwnership,
    PriceListStatus,
    ProjectStatus,
    UnitStatus,
    UnitType,
    UnitView,
)
from app.modules.users.schemas import Phone

_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_/.]*$")


def _code(value: str) -> str:
    value = normalize_digits(value).strip().upper()
    if not _CODE_RE.match(value):
        msg = "Use Latin letters, digits and - _ / . only"
        raise ValueError(msg)
    return value


Code = Annotated[str, StringConstraints(min_length=1, max_length=20), AfterValidator(_code)]
UnitCode = Annotated[str, StringConstraints(min_length=1, max_length=30), AfterValidator(_code)]
NameAr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]
NameEn = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Area = Annotated[Decimal, Field(gt=0, le=100_000, max_digits=10, decimal_places=2)]
OutdoorArea = Annotated[Decimal, Field(ge=0, le=100_000, max_digits=10, decimal_places=2)]
Money = Annotated[Decimal, Field(gt=0, le=Decimal("999999999999.99"), decimal_places=2)]
Adjustment = Annotated[Decimal, Field(ge=-1_000_000, le=1_000_000, decimal_places=2)]


def _national_id(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    digits = re.sub(r"\s|-", "", normalize_digits(value))
    if not re.fullmatch(r"[23]\d{13}", digits):
        msg = "An Egyptian national ID has 14 digits and starts with 2 or 3"
        raise ValueError(msg)
    return digits


NationalId = Annotated[str | None, AfterValidator(_national_id)]


class ORMModel(BaseModel):
    # Response fields with defaults are always present: say so in OpenAPI (generated TS types).
    model_config = ConfigDict(
        from_attributes=True, json_schema_serialization_defaults_required=True
    )


class Versioned(BaseModel):
    version: int = Field(description="The version you edited (optimistic locking)")


# ---------------- projects ----------------


class StatusCounts(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    available: int = 0
    on_hold: int = 0
    reserved: int = 0
    contracted: int = 0
    sold: int = 0
    delivered: int = 0
    owner_share: int = 0

    @property
    def total(self) -> int:
        return sum(self.model_dump().values())


class ProjectOut(ORMModel):
    id: uuid.UUID
    code: str
    name_ar: str
    name_en: str | None
    city: str
    district: str | None
    address: str | None
    description: str | None
    status: ProjectStatus
    launch_date: date | None
    expected_delivery_date: date | None
    lat: Decimal | None
    lng: Decimal | None
    version: int


class ProjectSummary(ProjectOut):
    unit_count: int = 0
    units_by_status: StatusCounts = Field(default_factory=StatusCounts)
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    active_price_list_id: uuid.UUID | None = None


class ProjectCreate(BaseModel):
    code: Code
    name_ar: NameAr
    name_en: NameEn | None = None
    city: ShortText
    district: ShortText | None = None
    address: ShortText | None = None
    description: Notes | None = None
    status: ProjectStatus = ProjectStatus.PLANNING
    launch_date: date | None = None
    expected_delivery_date: date | None = None
    lat: Annotated[Decimal, Field(ge=-90, le=90)] | None = None
    lng: Annotated[Decimal, Field(ge=-180, le=180)] | None = None


class ProjectUpdate(Versioned):
    code: Code | None = None
    name_ar: NameAr | None = None
    name_en: NameEn | None = None
    city: ShortText | None = None
    district: ShortText | None = None
    address: ShortText | None = None
    description: Notes | None = None
    status: ProjectStatus | None = None
    launch_date: date | None = None
    expected_delivery_date: date | None = None
    lat: Annotated[Decimal, Field(ge=-90, le=90)] | None = None
    lng: Annotated[Decimal, Field(ge=-180, le=180)] | None = None


# ---------------- land owners ----------------


class LandOwnerOut(ORMModel):
    id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None
    phone_e164: str | None
    national_id_last4: str | None
    notes: str | None
    version: int


class LandOwnerSummary(ORMModel):
    id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None


class LandOwnerCreate(BaseModel):
    full_name_ar: NameAr
    full_name_en: NameEn | None = None
    phone: Phone = None
    national_id: NationalId = None
    notes: Notes | None = None


class LandOwnerUpdate(Versioned):
    full_name_ar: NameAr | None = None
    full_name_en: NameEn | None = None
    phone: Phone = None
    national_id: NationalId = None
    notes: Notes | None = None


# ---------------- plots & partnerships ----------------


class PartnershipOut(ORMModel):
    id: uuid.UUID
    plot_id: uuid.UUID
    land_owner: LandOwnerSummary
    owner_share_pct: Decimal
    agreement_date: date | None
    agreement_document_id: uuid.UUID | None = None
    notes: str | None
    owner_share_units: int = 0
    version: int


class PartnershipCreate(BaseModel):
    land_owner_id: uuid.UUID
    owner_share_pct: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)]
    agreement_date: date | None = None
    notes: Notes | None = None


class PartnershipUpdate(Versioned):
    owner_share_pct: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)] | None = None
    agreement_date: date | None = None
    agreement_document_id: uuid.UUID | None = Field(
        None, description="A document of kind `agreement` uploaded for the plot"
    )
    notes: Notes | None = None


class BuildingBrief(ORMModel):
    id: uuid.UUID
    code: str
    name_ar: str | None
    name_en: str | None
    floors_above: int
    floors_below: int
    has_roof: bool
    status: BuildingStatus
    delivery_date: date | None
    unit_count: int = 0
    version: int


class PlotOut(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    code: str
    plot_number: str | None
    area_m2: Decimal
    ownership: PlotOwnership
    notes: str | None
    version: int
    partnerships: list[PartnershipOut] = Field(default_factory=list)
    buildings: list[BuildingBrief] = Field(default_factory=list)


class PlotCreate(BaseModel):
    code: Code
    plot_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = (
        None
    )
    area_m2: Area
    ownership: PlotOwnership = PlotOwnership.OWNED
    notes: Notes | None = None


class PlotUpdate(Versioned):
    code: Code | None = None
    plot_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = (
        None
    )
    area_m2: Area | None = None
    ownership: PlotOwnership | None = None
    notes: Notes | None = None


# ---------------- buildings & floors ----------------


class FloorOut(ORMModel):
    id: uuid.UUID
    level: int
    is_roof: bool
    label_ar: str
    label_en: str | None
    version: int


class BuildingOut(BuildingBrief):
    plot_id: uuid.UUID
    project_id: uuid.UUID
    floors: list[FloorOut] = Field(default_factory=list)


class BuildingCreate(BaseModel):
    code: Code
    name_ar: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    name_en: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    floors_above: Annotated[int, Field(ge=0, le=60, description="Upper floors; 0 = ground only")]
    floors_below: Annotated[int, Field(ge=0, le=5)] = 0
    has_roof: bool = False
    status: BuildingStatus = BuildingStatus.PLANNED
    delivery_date: date | None = None


class BuildingUpdate(Versioned):
    code: Code | None = None
    name_ar: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    name_en: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    floors_above: Annotated[int, Field(ge=0, le=60)] | None = None
    floors_below: Annotated[int, Field(ge=0, le=5)] | None = None
    has_roof: bool | None = None
    status: BuildingStatus | None = None
    delivery_date: date | None = None


class FloorUpdate(Versioned):
    label_ar: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    label_en: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None


# ---------------- units ----------------


class UnitOut(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    building_id: uuid.UUID
    floor_id: uuid.UUID
    code: str
    unit_type: UnitType
    floors_span: int
    area_m2: Decimal
    net_area_m2: Decimal | None
    outdoor_area_m2: Decimal
    bedrooms: int | None
    bathrooms: int | None
    view: UnitView | None
    finishing: Finishing
    status: UnitStatus
    land_owner: LandOwnerSummary | None
    price_per_m2: Decimal | None
    total_price: Decimal | None
    price_list_id: uuid.UUID | None
    notes: str | None
    version: int


class UnitListItem(UnitOut):
    project_code: str
    project_name_ar: str
    project_name_en: str | None
    building_code: str
    floor_level: int
    floor_label_ar: str
    floor_label_en: str | None


class UnitFields(BaseModel):
    unit_type: UnitType = UnitType.APARTMENT
    floors_span: Annotated[int, Field(ge=1, le=3)] = 1
    area_m2: Area
    net_area_m2: Area | None = None
    outdoor_area_m2: OutdoorArea = Decimal(0)
    bedrooms: Annotated[int, Field(ge=0, le=10)] | None = None
    bathrooms: Annotated[int, Field(ge=0, le=10)] | None = None
    view: UnitView | None = None
    finishing: Finishing = Finishing.SEMI_FINISHED
    notes: Notes | None = None

    @model_validator(mode="after")
    def _net_within_gross(self) -> Self:
        if self.net_area_m2 is not None and self.net_area_m2 > self.area_m2:
            msg = "Net area can't be larger than the gross area"
            raise ValueError(msg)
        return self


class UnitCreate(UnitFields):
    floor_id: uuid.UUID
    code: UnitCode


class UnitUpdate(Versioned):
    code: UnitCode | None = None
    floor_id: uuid.UUID | None = None
    unit_type: UnitType | None = None
    floors_span: Annotated[int, Field(ge=1, le=3)] | None = None
    area_m2: Area | None = None
    net_area_m2: Area | None = None
    outdoor_area_m2: OutdoorArea | None = None
    bedrooms: Annotated[int, Field(ge=0, le=10)] | None = None
    bathrooms: Annotated[int, Field(ge=0, le=10)] | None = None
    view: UnitView | None = None
    finishing: Finishing | None = None
    notes: Notes | None = None


class UnitTemplate(UnitFields):
    """One unit of a typical floor. The code is built from ``code_pattern``."""

    suffix: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6, pattern=r"^\w+$")
    ]


class BulkUnitsCreate(BaseModel):
    """Copy one typical floor layout onto a range of floors.

    ``code_pattern`` placeholders: ``{building}`` building code, ``{floor}`` floor level
    (G for ground, B1… for basements, R for roof), ``{unit}`` the template suffix.
    Example: ``{building}-{floor}{unit}`` → ``A-301``.
    """

    from_level: Annotated[int, Field(ge=-5, le=61)]
    to_level: Annotated[int, Field(ge=-5, le=61)]
    code_pattern: Annotated[str, StringConstraints(min_length=3, max_length=40)] = (
        "{building}-{floor}{unit}"
    )
    units: Annotated[list[UnitTemplate], Field(min_length=1, max_length=20)]
    skip_existing: bool = Field(
        default=True, description="Skip codes that already exist instead of failing"
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.to_level < self.from_level:
            msg = "to_level must be at or above from_level"
            raise ValueError(msg)
        if "{unit}" not in self.code_pattern or "{floor}" not in self.code_pattern:
            msg = "code_pattern must contain {floor} and {unit}"
            raise ValueError(msg)
        suffixes = [u.suffix for u in self.units]
        if len(set(suffixes)) != len(suffixes):
            msg = "Each unit in the layout needs a different suffix"
            raise ValueError(msg)
        return self


class BulkUnitsResult(BaseModel):
    created: int
    skipped_codes: list[str]


class OwnerShareAssign(Versioned):
    land_owner_id: uuid.UUID


class OwnerShareRelease(Versioned):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


# ---------------- availability grid ----------------


class GridUnit(BaseModel):
    id: uuid.UUID
    code: str
    unit_type: UnitType
    floors_span: int
    area_m2: Decimal
    outdoor_area_m2: Decimal
    bedrooms: int | None
    view: UnitView | None
    finishing: Finishing
    status: UnitStatus
    total_price: Decimal | None


class GridFloor(BaseModel):
    id: uuid.UUID
    level: int
    is_roof: bool
    label_ar: str
    label_en: str | None
    units: list[GridUnit]


class GridBuilding(BaseModel):
    id: uuid.UUID
    code: str
    name_ar: str | None
    name_en: str | None
    plot_code: str
    status: BuildingStatus
    floors: list[GridFloor]


class AvailabilityGrid(BaseModel):
    project_id: uuid.UUID
    units_by_status: StatusCounts
    buildings: list[GridBuilding]


# ---------------- price lists ----------------


RoundTo = Literal[1, 10, 50, 100, 500, 1000, 5000, 10000]


class PricingRules(BaseModel):
    """How "generate" prices every unit of the project.

    price per m² = base + floor adjustment + view + type + finishing (EGP per m², may be
    negative); total = price per m² x area + outdoor rate x garden/roof area, rounded.
    """

    base_price_per_m2: Money
    outdoor_price_per_m2: Annotated[Decimal, Field(ge=0, le=1_000_000, decimal_places=2)] = Decimal(
        0
    )
    floor_adjustments: dict[int, Adjustment] = Field(
        default_factory=dict, description="By floor level: 0 ground, -1 basement…"
    )
    roof_adjustment: Adjustment = Decimal(0)
    view_adjustments: dict[UnitView, Adjustment] = Field(default_factory=dict)
    type_adjustments: dict[UnitType, Adjustment] = Field(default_factory=dict)
    finishing_adjustments: dict[Finishing, Adjustment] = Field(default_factory=dict)
    round_to: RoundTo = 1000


class PriceListOut(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    number: int
    name: str
    status: PriceListStatus
    effective_from: date | None
    effective_to: date | None
    rules: PricingRules | None
    notes: str | None
    approved_at: datetime | None
    approved_by_name: str | None = None
    item_count: int = 0
    version: int


class PriceListItemOut(BaseModel):
    unit_id: uuid.UUID
    unit_code: str
    building_code: str
    floor_level: int
    floor_is_roof: bool
    unit_type: UnitType
    area_m2: Decimal
    outdoor_area_m2: Decimal
    view: UnitView | None
    finishing: Finishing
    unit_status: UnitStatus
    price_per_m2: Decimal | None
    total_price: Decimal | None
    current_total_price: Decimal | None = Field(
        description="The unit's price today (from the active list), for comparison"
    )
    is_manual: bool


class PriceListDetail(PriceListOut):
    items: list[PriceListItemOut]
    missing_count: int = Field(description="Sellable units without a price in this list")


class PriceListCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    rules: PricingRules | None = None
    notes: Notes | None = None
    copy_from_id: uuid.UUID | None = Field(
        default=None, description="Start from another list of this project (rules and prices)"
    )


class PriceListUpdate(Versioned):
    name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
        | None
    ) = None
    rules: PricingRules | None = None
    notes: Notes | None = None


class GenerateRequest(Versioned):
    keep_manual: bool = Field(default=True, description="Keep prices edited by hand")


class ItemUpdate(BaseModel):
    price_per_m2: Money | None = None
    total_price: Money | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.price_per_m2 is None) == (self.total_price is None):
            msg = "Send either price_per_m2 or total_price"
            raise ValueError(msg)
        return self


class ActivateRequest(Versioned):
    pass
