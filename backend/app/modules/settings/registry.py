"""Every business setting: key, type, default and meaning (PLAN.md §2.6).

A key that is not declared here can't be stored. Values are validated with pydantic on
write and on read, so a bad value in the database falls back to the default and logs.
Settings used by later phases are declared now so the admin screen shows the full set.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.core.permissions import Role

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
    )
}
