from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.modules.inventory.models import ProjectStatus, UnitStatus, UnitType
from app.modules.inventory.price_lists import PriceListService
from app.modules.inventory.schemas import (
    ActivateRequest,
    AvailabilityGrid,
    BuildingCreate,
    BuildingOut,
    BuildingUpdate,
    BulkUnitsCreate,
    BulkUnitsResult,
    FloorOut,
    FloorUpdate,
    GenerateRequest,
    ItemUpdate,
    LandOwnerCreate,
    LandOwnerOut,
    LandOwnerUpdate,
    OwnerShareAssign,
    OwnerShareRelease,
    PartnershipCreate,
    PartnershipOut,
    PartnershipUpdate,
    PlotCreate,
    PlotOut,
    PlotUpdate,
    PriceListCreate,
    PriceListDetail,
    PriceListItemOut,
    PriceListOut,
    PriceListUpdate,
    ProjectCreate,
    ProjectOut,
    ProjectSummary,
    ProjectUpdate,
    UnitCreate,
    UnitListItem,
    UnitOut,
    UnitUpdate,
)
from app.modules.inventory.service import (
    BuildingService,
    LandOwnerService,
    PlotService,
    ProjectService,
    UnitService,
)

projects_router = APIRouter(tags=["projects"])
units_router = APIRouter(tags=["units"])
land_owners_router = APIRouter(prefix="/land-owners", tags=["land-owners"])
price_lists_router = APIRouter(tags=["price-lists"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
}

Pagination = Annotated[PageParams, Depends(page_params)]
Sort = Annotated[str | None, Query(description="e.g. -total_price,code")]
Search = Annotated[str | None, Query(max_length=100)]

CanRead = Annotated[Principal, Depends(require(Permission.PROJECTS_READ))]
CanManage = Annotated[Principal, Depends(require(Permission.PROJECTS_MANAGE))]
CanPrice = Annotated[Principal, Depends(require(Permission.PRICES_MANAGE))]
CanOwnerShare = Annotated[Principal, Depends(require(Permission.OWNER_SHARE_MANAGE))]


def _projects(session: SessionDep) -> ProjectService:
    return ProjectService(session)


def _plots(session: SessionDep) -> PlotService:
    return PlotService(session)


def _buildings(session: SessionDep) -> BuildingService:
    return BuildingService(session)


def _units(session: SessionDep) -> UnitService:
    return UnitService(session)


def _owners(session: SessionDep) -> LandOwnerService:
    return LandOwnerService(session)


def _price_lists(session: SessionDep) -> PriceListService:
    return PriceListService(session)


Projects = Annotated[ProjectService, Depends(_projects)]
Plots = Annotated[PlotService, Depends(_plots)]
Buildings = Annotated[BuildingService, Depends(_buildings)]
Units = Annotated[UnitService, Depends(_units)]
Owners = Annotated[LandOwnerService, Depends(_owners)]
PriceLists = Annotated[PriceListService, Depends(_price_lists)]

NO_CONTENT = {"status_code": status.HTTP_204_NO_CONTENT, "response_class": Response}


# ---------------- projects ----------------


@projects_router.get("/projects", response_model=Page[ProjectSummary], responses=_ERRORS)
async def list_projects(
    _: CanRead,
    service: Projects,
    pagination: Pagination,
    sort: Sort = None,
    q: Search = None,
    status_: Annotated[ProjectStatus | None, Query(alias="status")] = None,
) -> Page[ProjectSummary]:
    return await service.list(pagination, sort, q=q, status=status_)


@projects_router.post("/projects", response_model=ProjectOut, status_code=201, responses=_ERRORS)
async def create_project(body: ProjectCreate, _: CanManage, service: Projects) -> ProjectOut:
    return ProjectOut.model_validate(await service.create(body))


@projects_router.get("/projects/{project_id}", response_model=ProjectSummary, responses=_ERRORS)
async def get_project(project_id: uuid.UUID, _: CanRead, service: Projects) -> ProjectSummary:
    return await service.summary(project_id)


@projects_router.patch("/projects/{project_id}", response_model=ProjectOut, responses=_ERRORS)
async def update_project(
    project_id: uuid.UUID, body: ProjectUpdate, _: CanManage, service: Projects
) -> ProjectOut:
    return ProjectOut.model_validate(await service.update(project_id, body))


@projects_router.delete("/projects/{project_id}", responses=_ERRORS, **NO_CONTENT)  # type: ignore[arg-type]
async def delete_project(project_id: uuid.UUID, who: CanManage, service: Projects) -> None:
    await service.delete(project_id, who.id)


@projects_router.get(
    "/projects/{project_id}/availability",
    response_model=AvailabilityGrid,
    responses=_ERRORS,
    summary="Buildings → floors → units with their status, for the availability grid",
)
async def availability(project_id: uuid.UUID, _: CanRead, service: Projects) -> AvailabilityGrid:
    return await service.availability(project_id)


# ---------------- plots & partnerships ----------------


@projects_router.get(
    "/projects/{project_id}/plots", response_model=list[PlotOut], responses=_ERRORS
)
async def list_plots(project_id: uuid.UUID, who: CanRead, service: Plots) -> list[PlotOut]:
    plots = await service.list_for_project(project_id)
    if not who.can(Permission.OWNER_SHARE_MANAGE):
        # Partnership terms are for the people who manage them.
        for plot in plots:
            plot.partnerships = []
    return plots


@projects_router.post(
    "/projects/{project_id}/plots", response_model=PlotOut, status_code=201, responses=_ERRORS
)
async def create_plot(
    project_id: uuid.UUID, body: PlotCreate, _: CanManage, service: Plots
) -> PlotOut:
    plot = await service.create(project_id, body)
    return await service.out(plot.id)


@projects_router.patch("/plots/{plot_id}", response_model=PlotOut, responses=_ERRORS)
async def update_plot(
    plot_id: uuid.UUID, body: PlotUpdate, _: CanManage, service: Plots
) -> PlotOut:
    await service.update(plot_id, body)
    return await service.out(plot_id)


@projects_router.delete("/plots/{plot_id}", responses=_ERRORS, **NO_CONTENT)  # type: ignore[arg-type]
async def delete_plot(plot_id: uuid.UUID, who: CanManage, service: Plots) -> None:
    await service.delete(plot_id, who.id)


@projects_router.post(
    "/plots/{plot_id}/partners",
    response_model=PartnershipOut,
    status_code=201,
    responses=_ERRORS,
)
async def add_partner(
    plot_id: uuid.UUID, body: PartnershipCreate, _: CanOwnerShare, service: Plots
) -> PartnershipOut:
    partnership = await service.add_partner(plot_id, body)
    return await service.partnership_out(partnership.id)


@projects_router.patch(
    "/plot-partnerships/{partnership_id}", response_model=PartnershipOut, responses=_ERRORS
)
async def update_partner(
    partnership_id: uuid.UUID, body: PartnershipUpdate, _: CanOwnerShare, service: Plots
) -> PartnershipOut:
    await service.update_partner(partnership_id, body)
    return await service.partnership_out(partnership_id)


@projects_router.delete(
    "/plot-partnerships/{partnership_id}",
    responses=_ERRORS,
    **NO_CONTENT,  # type: ignore[arg-type]
)
async def remove_partner(partnership_id: uuid.UUID, who: CanOwnerShare, service: Plots) -> None:
    await service.remove_partner(partnership_id, who.id)


# ---------------- buildings & floors ----------------


@projects_router.post(
    "/plots/{plot_id}/buildings", response_model=BuildingOut, status_code=201, responses=_ERRORS
)
async def create_building(
    plot_id: uuid.UUID, body: BuildingCreate, _: CanManage, service: Buildings
) -> BuildingOut:
    building = await service.create(plot_id, body)
    return await service.out(building.id)


@projects_router.get("/buildings/{building_id}", response_model=BuildingOut, responses=_ERRORS)
async def get_building(building_id: uuid.UUID, _: CanRead, service: Buildings) -> BuildingOut:
    return await service.out(building_id)


@projects_router.patch(
    "/buildings/{building_id}",
    response_model=BuildingOut,
    responses=_ERRORS,
    summary="Edit a building; changing the floor counts adds or removes empty floors",
)
async def update_building(
    building_id: uuid.UUID, body: BuildingUpdate, _: CanManage, service: Buildings
) -> BuildingOut:
    await service.update(building_id, body)
    return await service.out(building_id)


@projects_router.delete("/buildings/{building_id}", responses=_ERRORS, **NO_CONTENT)  # type: ignore[arg-type]
async def delete_building(building_id: uuid.UUID, who: CanManage, service: Buildings) -> None:
    await service.delete(building_id, who.id)


@projects_router.patch("/floors/{floor_id}", response_model=FloorOut, responses=_ERRORS)
async def update_floor(
    floor_id: uuid.UUID, body: FloorUpdate, _: CanManage, service: Buildings
) -> FloorOut:
    return FloorOut.model_validate(await service.update_floor(floor_id, body))


# ---------------- units ----------------


@units_router.get("/units", response_model=Page[UnitListItem], responses=_ERRORS)
async def list_units(
    _: CanRead,
    service: Units,
    pagination: Pagination,
    sort: Sort = None,
    q: Annotated[str | None, Query(max_length=40, description="Unit code")] = None,
    project_id: uuid.UUID | None = None,
    building_id: uuid.UUID | None = None,
    status_: Annotated[list[UnitStatus] | None, Query(alias="status")] = None,
    unit_type: Annotated[list[UnitType] | None, Query()] = None,
    bedrooms: Annotated[int | None, Query(ge=0, le=10, description="At least")] = None,
    min_area: Annotated[Decimal | None, Query(ge=0)] = None,
    max_area: Annotated[Decimal | None, Query(ge=0)] = None,
    min_price: Annotated[Decimal | None, Query(ge=0)] = None,
    max_price: Annotated[Decimal | None, Query(ge=0)] = None,
) -> Page[UnitListItem]:
    return await service.list(
        pagination,
        sort,
        q=q,
        project_id=project_id,
        building_id=building_id,
        statuses=status_,
        unit_types=unit_type,
        bedrooms=bedrooms,
        min_area=min_area,
        max_area=max_area,
        min_price=min_price,
        max_price=max_price,
    )


@units_router.post(
    "/buildings/{building_id}/units", response_model=UnitOut, status_code=201, responses=_ERRORS
)
async def create_unit(
    building_id: uuid.UUID, body: UnitCreate, _: CanManage, service: Units
) -> UnitOut:
    unit = await service.create(building_id, body)
    return await service.out(unit.id)


@units_router.post(
    "/buildings/{building_id}/units/bulk",
    response_model=BulkUnitsResult,
    status_code=201,
    responses=_ERRORS,
    summary="Copy one typical floor layout onto a range of floors",
)
async def create_units_bulk(
    building_id: uuid.UUID, body: BulkUnitsCreate, _: CanManage, service: Units
) -> BulkUnitsResult:
    return await service.create_bulk(building_id, body)


@units_router.get("/units/{unit_id}", response_model=UnitOut, responses=_ERRORS)
async def get_unit(unit_id: uuid.UUID, _: CanRead, service: Units) -> UnitOut:
    return await service.out(unit_id)


@units_router.patch("/units/{unit_id}", response_model=UnitOut, responses=_ERRORS)
async def update_unit(
    unit_id: uuid.UUID, body: UnitUpdate, _: CanManage, service: Units
) -> UnitOut:
    await service.update(unit_id, body)
    return await service.out(unit_id)


@units_router.delete("/units/{unit_id}", responses=_ERRORS, **NO_CONTENT)  # type: ignore[arg-type]
async def delete_unit(unit_id: uuid.UUID, who: CanManage, service: Units) -> None:
    await service.delete(unit_id, who.id)


@units_router.post(
    "/units/{unit_id}/owner-share",
    response_model=UnitOut,
    responses=_ERRORS,
    summary="Give an available unit to a land owner (taken out of sales)",
)
async def assign_owner_share(
    unit_id: uuid.UUID, body: OwnerShareAssign, _: CanOwnerShare, service: Units
) -> UnitOut:
    await service.assign_owner_share(unit_id, body)
    return await service.out(unit_id)


@units_router.post(
    "/units/{unit_id}/owner-share/release",
    response_model=UnitOut,
    responses=_ERRORS,
    summary="Put an owner-share unit back on sale (reason required, audited)",
)
async def release_owner_share(
    unit_id: uuid.UUID, body: OwnerShareRelease, _: CanOwnerShare, service: Units
) -> UnitOut:
    await service.release_owner_share(unit_id, body)
    return await service.out(unit_id)


# ---------------- land owners ----------------


@land_owners_router.get("", response_model=Page[LandOwnerOut], responses=_ERRORS)
async def list_land_owners(
    _: CanOwnerShare,
    service: Owners,
    pagination: Pagination,
    sort: Sort = None,
    q: Annotated[
        str | None, Query(max_length=100, description="Name, phone or last 4 of the ID")
    ] = None,
) -> Page[LandOwnerOut]:
    return await service.list(pagination, sort, q=q)


@land_owners_router.post("", response_model=LandOwnerOut, status_code=201, responses=_ERRORS)
async def create_land_owner(
    body: LandOwnerCreate, _: CanOwnerShare, service: Owners
) -> LandOwnerOut:
    return LandOwnerOut.model_validate(await service.create(body))


@land_owners_router.get("/{owner_id}", response_model=LandOwnerOut, responses=_ERRORS)
async def get_land_owner(owner_id: uuid.UUID, _: CanOwnerShare, service: Owners) -> LandOwnerOut:
    return LandOwnerOut.model_validate(await service.get(owner_id))


@land_owners_router.patch("/{owner_id}", response_model=LandOwnerOut, responses=_ERRORS)
async def update_land_owner(
    owner_id: uuid.UUID, body: LandOwnerUpdate, _: CanOwnerShare, service: Owners
) -> LandOwnerOut:
    return LandOwnerOut.model_validate(await service.update(owner_id, body))


@land_owners_router.delete("/{owner_id}", responses=_ERRORS, **NO_CONTENT)  # type: ignore[arg-type]
async def delete_land_owner(owner_id: uuid.UUID, who: CanOwnerShare, service: Owners) -> None:
    await service.delete(owner_id, who.id)


# ---------------- price lists ----------------


@price_lists_router.get(
    "/projects/{project_id}/price-lists",
    response_model=list[PriceListOut],
    responses=_ERRORS,
    summary="Price lists of a project, newest first (drafts only for price managers)",
)
async def list_price_lists(
    project_id: uuid.UUID, who: CanRead, service: PriceLists
) -> list[PriceListOut]:
    return await service.list_for_project(
        project_id, include_drafts=who.can(Permission.PRICES_MANAGE)
    )


@price_lists_router.post(
    "/projects/{project_id}/price-lists",
    response_model=PriceListOut,
    status_code=201,
    responses=_ERRORS,
)
async def create_price_list(
    project_id: uuid.UUID, body: PriceListCreate, _: CanPrice, service: PriceLists
) -> PriceListOut:
    price_list = await service.create(project_id, body)
    return await service.out(price_list.id)


@price_lists_router.get("/price-lists/{list_id}", response_model=PriceListDetail, responses=_ERRORS)
async def get_price_list(list_id: uuid.UUID, who: CanRead, service: PriceLists) -> PriceListDetail:
    return await service.detail(list_id, include_drafts=who.can(Permission.PRICES_MANAGE))


@price_lists_router.patch("/price-lists/{list_id}", response_model=PriceListOut, responses=_ERRORS)
async def update_price_list(
    list_id: uuid.UUID, body: PriceListUpdate, _: CanPrice, service: PriceLists
) -> PriceListOut:
    await service.update(list_id, body)
    return await service.out(list_id)


@price_lists_router.delete("/price-lists/{list_id}", responses=_ERRORS, **NO_CONTENT)  # type: ignore[arg-type]
async def delete_price_list(list_id: uuid.UUID, who: CanPrice, service: PriceLists) -> None:
    await service.delete(list_id, who.id)


@price_lists_router.post(
    "/price-lists/{list_id}/generate",
    response_model=PriceListDetail,
    responses=_ERRORS,
    summary="Price every sellable unit from the list's rules",
)
async def generate_prices(
    list_id: uuid.UUID, body: GenerateRequest, _: CanPrice, service: PriceLists
) -> PriceListDetail:
    return await service.generate(list_id, body)


@price_lists_router.put(
    "/price-lists/{list_id}/items/{unit_id}",
    response_model=PriceListItemOut,
    responses=_ERRORS,
    summary="Set one unit's price by hand (per m² or total)",
)
async def set_price(
    list_id: uuid.UUID, unit_id: uuid.UUID, body: ItemUpdate, _: CanPrice, service: PriceLists
) -> PriceListItemOut:
    return await service.set_item(list_id, unit_id, body)


@price_lists_router.post(
    "/price-lists/{list_id}/activate",
    response_model=PriceListOut,
    responses=_ERRORS,
    summary="Make this draft the live price list from today; archives the previous one",
)
async def activate_price_list(
    list_id: uuid.UUID, body: ActivateRequest, who: CanPrice, service: PriceLists
) -> PriceListOut:
    await service.activate(list_id, body.version, who.id)
    return await service.out(list_id)
