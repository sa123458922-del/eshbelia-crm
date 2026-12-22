"""Versioned price lists (PLAN.md §2.2).

draft → (generate from rules, edit prices one by one) → active → archived.

- Only drafts change. To change live prices, start a new draft (optionally copied from the
  active list), adjust it and activate it.
- Activation applies from today (Cairo). The previous active list is archived with its end
  date set, and every unit's cached price is refreshed, all in one transaction under a lock
  on the project row. The database's exclusion constraint is the second guard against two
  active lists overlapping.
- Every sellable unit (not an owner share) needs a price before a list can go live.
- Items aren't audited row by row: generation, manual edits and activation each write one
  audit event.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today, utcnow
from app.core.errors import Conflict, ErrorCode, NotFound, ValidationFailed
from app.db.audit import record
from app.db.soft_delete import get_live
from app.modules.audit.models import AuditAction
from app.modules.inventory.models import (
    Building,
    Floor,
    PriceList,
    PriceListItem,
    PriceListStatus,
    Unit,
    UnitStatus,
)
from app.modules.inventory.pricing import (
    PriceNotPositive,
    price_unit,
    rate_from_total,
    total_from_rate,
)
from app.modules.inventory.schemas import (
    GenerateRequest,
    ItemUpdate,
    PriceListCreate,
    PriceListDetail,
    PriceListItemOut,
    PriceListOut,
    PriceListUpdate,
    PricingRules,
)
from app.modules.inventory.service import ProjectService, check_version, priced
from app.modules.users.models import User


def _not_draft(price_list: PriceList) -> Conflict:
    return Conflict(
        "Only a draft price list can be changed",
        code=ErrorCode.PRICE_LIST_NOT_DRAFT,
        extra={"status": price_list.status.value},
    )


def _rules(price_list: PriceList) -> PricingRules | None:
    return PricingRules.model_validate(price_list.rules) if price_list.rules else None


def _sellable() -> Any:
    return Unit.status != UnitStatus.OWNER_SHARE


class PriceListService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.projects = ProjectService(session)

    # ---------------- reading ----------------

    async def get(self, list_id: uuid.UUID, *, include_drafts: bool = True) -> PriceList:
        price_list = await get_live(self.session, PriceList, list_id)
        if price_list is None or (
            not include_drafts and price_list.status is PriceListStatus.DRAFT
        ):
            raise NotFound("Price list not found", code=ErrorCode.PRICE_LIST_NOT_FOUND)
        return price_list

    async def _lock(self, list_id: uuid.UUID) -> PriceList:
        stmt = select(PriceList).where(PriceList.id == list_id).with_for_update()
        price_list = (await self.session.execute(stmt)).scalar_one_or_none()
        if price_list is None:
            raise NotFound("Price list not found", code=ErrorCode.PRICE_LIST_NOT_FOUND)
        return price_list

    async def _outs(self, lists: list[PriceList]) -> list[PriceListOut]:
        ids = [pl.id for pl in lists]
        counts: dict[uuid.UUID, int] = {}
        approvers: dict[uuid.UUID, str] = {}
        if ids:
            rows = await self.session.execute(
                select(PriceListItem.price_list_id, func.count())
                .where(PriceListItem.price_list_id.in_(ids))
                .group_by(PriceListItem.price_list_id)
            )
            counts = {row[0]: row[1] for row in rows}
            approver_ids = {pl.approved_by_id for pl in lists if pl.approved_by_id}
            if approver_ids:
                users = await self.session.execute(
                    select(User.id, User.full_name_ar)
                    .where(User.id.in_(approver_ids))
                    .execution_options(include_deleted=True)
                )
                approvers = {row[0]: row[1] for row in users}
        out = []
        for pl in lists:
            item = PriceListOut.model_validate(pl)
            item.item_count = counts.get(pl.id, 0)
            item.approved_by_name = approvers.get(pl.approved_by_id) if pl.approved_by_id else None
            out.append(item)
        return out

    async def out(self, list_id: uuid.UUID) -> PriceListOut:
        return (await self._outs([await self.get(list_id)]))[0]

    async def list_for_project(
        self, project_id: uuid.UUID, *, include_drafts: bool
    ) -> list[PriceListOut]:
        await self.projects.get(project_id)
        stmt = (
            select(PriceList)
            .where(PriceList.project_id == project_id)
            .order_by(PriceList.number.desc())
        )
        if not include_drafts:
            stmt = stmt.where(PriceList.status != PriceListStatus.DRAFT)
        return await self._outs(list((await self.session.execute(stmt)).scalars().all()))

    async def detail(self, list_id: uuid.UUID, *, include_drafts: bool = True) -> PriceListDetail:
        price_list = await self.get(list_id, include_drafts=include_drafts)
        base = (await self._outs([price_list]))[0]
        rows = await self.session.execute(
            select(
                Unit,
                Building.code,
                Floor.level,
                Floor.is_roof,
                PriceListItem.price_per_m2,
                PriceListItem.total_price,
                PriceListItem.is_manual,
            )
            .join(Building, Building.id == Unit.building_id)
            .join(Floor, Floor.id == Unit.floor_id)
            .outerjoin(
                PriceListItem,
                (PriceListItem.unit_id == Unit.id) & (PriceListItem.price_list_id == price_list.id),
            )
            .where(Unit.project_id == price_list.project_id)
            .order_by(Building.code, Floor.level, Unit.code)
        )
        items: list[PriceListItemOut] = []
        missing = 0
        for unit, building_code, level, is_roof, item_rate, item_total, manual in rows:
            # Outer join: no item means no price in this list yet.
            rate: Decimal | None = item_rate
            total: Decimal | None = item_total
            if unit.status is UnitStatus.OWNER_SHARE and rate is None:
                continue
            if rate is None:
                missing += 1
            items.append(
                PriceListItemOut(
                    unit_id=unit.id,
                    unit_code=unit.code,
                    building_code=building_code,
                    floor_level=level,
                    floor_is_roof=is_roof,
                    unit_type=unit.unit_type,
                    area_m2=unit.area_m2,
                    outdoor_area_m2=unit.outdoor_area_m2,
                    view=unit.view,
                    finishing=unit.finishing,
                    unit_status=unit.status,
                    price_per_m2=rate,
                    total_price=total,
                    current_total_price=unit.total_price,
                    is_manual=bool(manual),
                )
            )
        return PriceListDetail(**base.model_dump(), items=items, missing_count=missing)

    # ---------------- drafts ----------------

    async def create(self, project_id: uuid.UUID, data: PriceListCreate) -> PriceList:
        # The project lock serialises numbering (v1, v2…) and activation.
        project = await self.projects.get(project_id, lock=True)
        number = (
            await self.session.scalar(
                select(func.coalesce(func.max(PriceList.number), 0))
                .where(PriceList.project_id == project.id)
                .execution_options(include_deleted=True)
            )
        ) or 0
        source: PriceList | None = None
        if data.copy_from_id:
            source = await self.get(data.copy_from_id)
            if source.project_id != project.id:
                raise ValidationFailed(
                    "That price list belongs to another project", extra={"field": "copy_from_id"}
                )
        rules = data.rules.model_dump(mode="json") if data.rules else None
        if rules is None and source is not None:
            rules = source.rules
        price_list = PriceList(
            project_id=project.id,
            number=number + 1,
            name=data.name,
            notes=data.notes,
            rules=rules,
        )
        self.session.add(price_list)
        await self.session.flush()
        if source is not None:
            source_items = (
                await self.session.execute(
                    select(PriceListItem).where(PriceListItem.price_list_id == source.id)
                )
            ).scalars()
            self.session.add_all(
                PriceListItem(
                    price_list_id=price_list.id,
                    unit_id=item.unit_id,
                    price_per_m2=item.price_per_m2,
                    total_price=item.total_price,
                    is_manual=item.is_manual,
                )
                for item in source_items
            )
        await self.session.commit()
        return price_list

    async def update(self, list_id: uuid.UUID, data: PriceListUpdate) -> PriceList:
        price_list = await self._lock(list_id)
        check_version(price_list.version, data.version)
        if price_list.status is not PriceListStatus.DRAFT:
            raise _not_draft(price_list)
        fields = set(data.model_fields_set) - {"version"}
        if "name" in fields and data.name:
            price_list.name = data.name
        if "notes" in fields:
            price_list.notes = data.notes
        if "rules" in fields:
            price_list.rules = data.rules.model_dump(mode="json") if data.rules else None
        await self.session.commit()
        return price_list

    async def delete(self, list_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        price_list = await self._lock(list_id)
        if price_list.status is not PriceListStatus.DRAFT:
            raise _not_draft(price_list)
        price_list.deleted_at = utcnow()
        price_list.deleted_by_id = actor_id
        await self.session.commit()

    async def generate(self, list_id: uuid.UUID, data: GenerateRequest) -> PriceListDetail:
        price_list = await self._lock(list_id)
        check_version(price_list.version, data.version)
        if price_list.status is not PriceListStatus.DRAFT:
            raise _not_draft(price_list)
        rules = _rules(price_list)
        if rules is None:
            raise ValidationFailed(
                "Set the pricing rules first", code=ErrorCode.PRICE_LIST_NO_RULES
            )
        units = (
            await self.session.execute(
                select(Unit, Floor)
                .join(Floor, Floor.id == Unit.floor_id)
                .where(Unit.project_id == price_list.project_id, _sellable())
            )
        ).all()
        existing = {
            item.unit_id: item
            for item in (
                await self.session.execute(
                    select(PriceListItem).where(PriceListItem.price_list_id == price_list.id)
                )
            ).scalars()
        }
        failed: list[str] = []
        priced_count = 0
        for unit, floor in units:
            item = existing.get(unit.id)
            if item is not None and item.is_manual and data.keep_manual:
                continue
            try:
                rate, total = price_unit(rules, priced(unit, floor))
            except PriceNotPositive:
                failed.append(unit.code)
                continue
            priced_count += 1
            if item is None:
                self.session.add(
                    PriceListItem(
                        price_list_id=price_list.id,
                        unit_id=unit.id,
                        price_per_m2=rate,
                        total_price=total,
                    )
                )
            else:
                item.price_per_m2, item.total_price, item.is_manual = rate, total, False
        if failed:
            raise ValidationFailed(
                "The rules give a zero or negative price for some units",
                code=ErrorCode.PRICE_NOT_POSITIVE,
                extra={"unit_codes": sorted(failed)[:50]},
            )
        record(
            self.session,
            AuditAction.STATE_CHANGE,
            "price_lists",
            price_list.id,
            after={"generated": priced_count, "keep_manual": data.keep_manual},
        )
        await self.session.commit()
        return await self.detail(price_list.id)

    async def set_item(
        self, list_id: uuid.UUID, unit_id: uuid.UUID, data: ItemUpdate
    ) -> PriceListItemOut:
        price_list = await self._lock(list_id)
        if price_list.status is not PriceListStatus.DRAFT:
            raise _not_draft(price_list)
        row = (
            await self.session.execute(
                select(Unit, Floor, Building.code)
                .join(Floor, Floor.id == Unit.floor_id)
                .join(Building, Building.id == Unit.building_id)
                .where(Unit.id == unit_id, Unit.project_id == price_list.project_id)
            )
        ).first()
        if row is None:
            raise NotFound("Unit not found", code=ErrorCode.UNIT_NOT_FOUND)
        unit, floor, building_code = row
        if unit.status is UnitStatus.OWNER_SHARE:
            raise Conflict("Owner-share units aren't priced", code=ErrorCode.UNIT_NOT_AVAILABLE)
        rules = _rules(price_list)
        outdoor = rules.outdoor_price_per_m2 if rules else Decimal(0)
        round_to = rules.round_to if rules else 1
        try:
            if data.price_per_m2 is not None:
                rate = data.price_per_m2
                total = total_from_rate(
                    rate, priced(unit, floor), outdoor_rate=outdoor, round_to=round_to
                )
            else:
                assert data.total_price is not None
                total = data.total_price
                rate = rate_from_total(total, priced(unit, floor), outdoor_rate=outdoor)
        except PriceNotPositive as exc:
            raise ValidationFailed(
                "That price leaves nothing for the built area",
                code=ErrorCode.PRICE_NOT_POSITIVE,
                extra={"field": "total_price"},
            ) from exc
        item = (
            await self.session.execute(
                select(PriceListItem).where(
                    PriceListItem.price_list_id == price_list.id,
                    PriceListItem.unit_id == unit.id,
                )
            )
        ).scalar_one_or_none()
        before = (
            {"price_per_m2": str(item.price_per_m2), "total_price": str(item.total_price)}
            if item
            else None
        )
        if item is None:
            item = PriceListItem(price_list_id=price_list.id, unit_id=unit.id)
            self.session.add(item)
        item.price_per_m2, item.total_price, item.is_manual = rate, total, True
        record(
            self.session,
            AuditAction.UPDATE,
            "price_lists",
            price_list.id,
            before=before,
            after={
                "unit_code": unit.code,
                "price_per_m2": str(rate),
                "total_price": str(total),
            },
        )
        await self.session.commit()
        return PriceListItemOut(
            unit_id=unit.id,
            unit_code=unit.code,
            building_code=building_code,
            floor_level=floor.level,
            floor_is_roof=floor.is_roof,
            unit_type=unit.unit_type,
            area_m2=unit.area_m2,
            outdoor_area_m2=unit.outdoor_area_m2,
            view=unit.view,
            finishing=unit.finishing,
            unit_status=unit.status,
            price_per_m2=rate,
            total_price=total,
            current_total_price=unit.total_price,
            is_manual=True,
        )

    # ---------------- going live ----------------

    async def activate(
        self, list_id: uuid.UUID, version: int, actor_id: uuid.UUID | None
    ) -> PriceList:
        draft = await self.get(list_id)
        await self.projects.get(draft.project_id, lock=True)
        price_list = await self._lock(list_id)
        check_version(price_list.version, version)
        if price_list.status is not PriceListStatus.DRAFT:
            raise _not_draft(price_list)

        has_item = exists().where(
            PriceListItem.price_list_id == price_list.id, PriceListItem.unit_id == Unit.id
        )
        missing = (
            await self.session.scalar(
                select(func.count())
                .select_from(Unit)
                .where(Unit.project_id == price_list.project_id, _sellable(), ~has_item)
            )
        ) or 0
        if missing:
            raise ValidationFailed(
                f"{missing} units have no price in this list",
                code=ErrorCode.PRICE_LIST_INCOMPLETE,
                extra={"missing_count": missing},
            )

        today = cairo_today()
        previous = (
            (
                await self.session.execute(
                    select(PriceList)
                    .where(
                        PriceList.project_id == price_list.project_id,
                        PriceList.status == PriceListStatus.ACTIVE,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        for old in previous:
            old.status = PriceListStatus.ARCHIVED
            start = old.effective_from or today
            old.effective_to = max(start, today - timedelta(days=1))
        await self.session.flush()

        price_list.status = PriceListStatus.ACTIVE
        price_list.effective_from = today
        price_list.approved_by_id = actor_id
        price_list.approved_at = utcnow()
        await self.session.flush()

        # Refresh the cached prices in two set-based statements (not audited per unit; the
        # activation event below says which list priced them).
        item = select(PriceListItem).where(
            PriceListItem.price_list_id == price_list.id, PriceListItem.unit_id == Unit.id
        )
        repriced = await self.session.execute(
            update(Unit)
            .where(Unit.project_id == price_list.project_id, _sellable(), has_item)
            .values(
                price_per_m2=item.with_only_columns(PriceListItem.price_per_m2).scalar_subquery(),
                total_price=item.with_only_columns(PriceListItem.total_price).scalar_subquery(),
                price_list_id=price_list.id,
            )
            .execution_options(synchronize_session=False)
        )
        await self.session.execute(
            update(Unit)
            .where(Unit.project_id == price_list.project_id, ~_sellable())
            .values(price_per_m2=None, total_price=None, price_list_id=None)
            .execution_options(synchronize_session=False)
        )
        record(
            self.session,
            AuditAction.STATE_CHANGE,
            "price_lists",
            price_list.id,
            before={"status": "draft"},
            after={
                "status": "active",
                "effective_from": today.isoformat(),
                "units_repriced": repriced.rowcount,  # type: ignore[attr-defined]
                "archived": [old.number for old in previous],
            },
        )
        await self.session.commit()
        return price_list
