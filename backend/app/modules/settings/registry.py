"""Every business setting: key, type, default and meaning (PLAN.md §2.6).

A key that is not declared here can't be stored. Values are validated with pydantic on
write and on read, so a bad value in the database falls back to the default and logs.
Settings used by later phases are declared now so the admin screen shows the full set.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from app.core.permissions import Role
from app.modules.leads.models import LeadSource

Pct = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]


class DiscountLimits(BaseModel):
    """Maximum discount (% of list price) each role may grant without approval."""

    model_config = ConfigDict(extra="forbid")
    sales_agent: Pct = Decimal(2)
    sales_manager: Pct = Decimal(5)
    sales_director: Pct = Decimal(10)
    admin: Pct = Decimal(100)

    def for_role(self, role: Role) -> Decimal:
        return Decimal(getattr(self, role.value, Decimal(0)))


class TransferFee(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["pct", "fixed"] = "pct"
    value: Annotated[Decimal, Field(ge=0)] = Decimal(2)


class LatePenaltyPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["pct", "fixed"] = "pct"
    rate: Annotated[Decimal, Field(ge=0)] = Decimal("1.5")
    period: Literal["day", "month"] = "month"
    grace_days: Annotated[int, Field(ge=0, le=365)] = 15
    cap_pct_of_installment: Pct = Decimal(10)


Points = Annotated[int, Field(ge=0, le=100)]

DEFAULT_SOURCE_POINTS: dict[LeadSource, int] = {
    LeadSource.WALK_IN: 25,
    LeadSource.REFERRAL: 25,
    LeadSource.BROKER: 20,
    LeadSource.PHONE_CALL: 15,
    LeadSource.EVENT: 15,
    LeadSource.WEBSITE: 10,
    LeadSource.WHATSAPP: 10,
    LeadSource.FACEBOOK_ADS: 5,
    LeadSource.INSTAGRAM_ADS: 5,
}


class LeadScoring(BaseModel):
    """Points a lead earns (total capped at 100) and the hot/warm thresholds."""

    model_config = ConfigDict(extra="forbid")
    source_points: dict[LeadSource, Points] = Field(
        default_factory=lambda: dict(DEFAULT_SOURCE_POINTS)
    )
    project_points: Points = 15  # interested in a specific project
    unit_types_points: Points = 5  # said which unit types
    budget_points: Points = 10  # gave a budget
    budget_fits_points: Points = 15  # budget reaches the project's cheapest available unit
    cash_points: Points = 10
    installments_points: Points = 5
    email_points: Points = 5
    reinquiry_points: Points = 10  # per repeated inquiry…
    reinquiry_max: Points = 20  # …up to this much
    hot_from: Annotated[int, Field(ge=1, le=100)] = 70
    warm_from: Annotated[int, Field(ge=1, le=100)] = 40

    @model_validator(mode="after")
    def _thresholds(self) -> LeadScoring:
        if self.warm_from >= self.hot_from:
            raise ValueError("warm_from must be below hot_from")
        return self


class LeadRouting(BaseModel):
    """Which team receives a new lead, and whether it is handed out automatically.

    A lead about a project goes to that project's team, otherwise to the default team.
    With ``auto_assign`` the team's agents take turns (round-robin among active members who
    accept leads); without it the lead waits in the team's queue for a manager.
    """

    model_config = ConfigDict(extra="forbid")
    default_team_id: uuid.UUID | None = None
    project_teams: dict[uuid.UUID, uuid.UUID] = Field(default_factory=dict)
    auto_assign: bool = True

    def team_for(self, project_id: uuid.UUID | None) -> uuid.UUID | None:
        if project_id is not None and project_id in self.project_teams:
            return self.project_teams[project_id]
        return self.default_team_id


@dataclass(frozen=True, slots=True)
class SettingDef:
    key: str
    adapter: TypeAdapter[Any]
    default: Any
    description_ar: str
    description_en: str
    project_override: bool = False

    def validate(self, value: Any) -> Any:
        return self.adapter.validate_python(value)

    def dump(self, value: Any) -> Any:
        return self.adapter.dump_python(value, mode="json")


def _def(
    key: str,
    tp: Any,
    default: Any,
    ar: str,
    en: str,
    *,
    project_override: bool = False,
) -> SettingDef:
    return SettingDef(key, TypeAdapter(tp), default, ar, en, project_override)


SETTINGS: dict[str, SettingDef] = {
    d.key: d
    for d in (
        _def(
            "hold_duration_minutes",
            Annotated[int, Field(ge=15, le=60 * 24 * 14)],
            48 * 60,
            "مدة حجز الوحدة المؤقت (بالدقائق) قبل الإفراج التلقائي",
            "How long a unit hold lasts before automatic release (minutes)",
            project_override=True,
        ),
        _def(
            "reservation_validity_days",
            Annotated[int, Field(ge=1, le=180)],
            14,
            "المهلة المتاحة لتوقيع العقد بعد الحجز (بالأيام)",
            "Days a reservation stays valid while the contract is signed",
            project_override=True,
        ),
        _def(
            "discount_limits",
            DiscountLimits,
            DiscountLimits(),
            "أقصى نسبة خصم لكل دور دون موافقة",
            "Maximum discount % each role may grant without approval",
        ),
        _def(
            "cancellation_penalty_pct",
            Pct,
            Decimal(10),
            "نسبة الخصم الافتراضية عند إلغاء العقد",
            "Default penalty % deducted on contract cancellation",
            project_override=True,
        ),
        _def(
            "transfer_fee",
            TransferFee,
            TransferFee(),
            "رسوم التنازل (نسبة من صافي السعر أو مبلغ ثابت)",
            "Transfer (tanazul) fee: % of net price or fixed amount",
            project_override=True,
        ),
        _def(
            "transfer_requires_no_arrears",
            bool,
            True,
            "منع التنازل في حال وجود أقساط متأخرة",
            "Block transfers while installments are overdue",
        ),
        _def(
            "late_penalty",
            LatePenaltyPolicy,
            LatePenaltyPolicy(),
            "غرامة التأخير في سداد الأقساط",
            "Late payment penalty policy",
            project_override=True,
        ),
        _def(
            "allocation_order",
            Literal["principal_first", "penalties_first"],
            "principal_first",
            "ترتيب توزيع المدفوعات (الأقساط أولًا أو الغرامات أولًا)",
            "Payment allocation order",
        ),
        _def(
            "overdue_grace_days",
            Annotated[int, Field(ge=0, le=90)],
            0,
            "أيام السماح قبل اعتبار القسط متأخرًا",
            "Days after the due date before an installment is marked overdue",
        ),
        _def(
            "broker_protection_days",
            Annotated[int, Field(ge=0, le=365)],
            90,
            "مدة حماية العميل المسجّل عن طريق وسيط (بالأيام)",
            "Days a broker-registered client is protected",
        ),
        _def(
            "cheque_allocate_on",
            Literal["received", "cleared"],
            "cleared",
            "متى تُحتسب الشيكات ضمن المدفوعات",
            "When cheque payments are allocated to installments",
        ),
        _def(
            "lead_scoring",
            LeadScoring,
            LeadScoring(),
            "نقاط تقييم العملاء المحتملين وحدود العميل الساخن والدافئ",
            "Lead scoring points and hot/warm thresholds",
        ),
        _def(
            "lead_routing",
            LeadRouting,
            LeadRouting(),
            "توجيه العملاء الجدد: الفريق الافتراضي وفريق كل مشروع والتوزيع بالتناوب",
            "Lead routing: default team, team per project, round-robin assignment",
        ),
    )
}
