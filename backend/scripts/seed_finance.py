"""Payment plan templates (phase 6). Idempotent by name.

Three plans offered in every project and a delivery-linked plan for the first project; the
demo contracts in scripts/seed_sales.py are signed with them.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.finance.models import (
    Frequency,
    InstallmentKind,
    PaymentPlanTemplate,
    PaymentPlanTemplateItem,
    PlanType,
)
from app.modules.inventory.models import Project

log = get_logger(__name__)

CASH = "كاش"
QUARTERLY = "مقدم 10% وأقساط ربع سنوية على 3 سنوات"
MONTHLY = "مقدم 20% وأقساط شهرية على سنتين"
DELIVERY = "دفعات حتى الاستلام"

GLOBAL_PLANS = [
    {
        "name_ar": CASH, "name_en": "Cash", "plan_type": PlanType.CASH,
        "maintenance_deposit_pct": Decimal(5), "maintenance_due_offset_months": 24,
    },
    {
        "name_ar": QUARTERLY, "name_en": "10% down, quarterly over 3 years",
        "plan_type": PlanType.INSTALLMENTS, "down_payment_pct": Decimal(10),
        "installments_count": 12, "frequency": Frequency.QUARTERLY,
        "first_due_offset_months": 3, "maintenance_deposit_pct": Decimal(5),
        "maintenance_due_offset_months": 30,
    },
    {
        "name_ar": MONTHLY, "name_en": "20% down, monthly over 2 years",
        "plan_type": PlanType.INSTALLMENTS, "down_payment_pct": Decimal(20),
        "installments_count": 24, "frequency": Frequency.MONTHLY,
        "first_due_offset_months": 1, "maintenance_deposit_pct": Decimal(5),
        "maintenance_due_offset_months": 24,
    },
]  # fmt: skip

DELIVERY_ITEMS = [
    (InstallmentKind.DOWN_PAYMENT, Decimal(25), 0, "مقدم التعاقد"),
    (InstallmentKind.INSTALLMENT, Decimal(25), 6, "الدفعة الثانية"),
    (InstallmentKind.INSTALLMENT, Decimal(25), 12, "الدفعة الثالثة"),
    (InstallmentKind.DELIVERY, Decimal(25), 24, "عند الاستلام"),
]


async def seed_plan_templates(session: AsyncSession) -> dict[str, PaymentPlanTemplate]:
    existing = {t.name_ar: t for t in await session.scalars(select(PaymentPlanTemplate))}
    created = 0
    for spec in GLOBAL_PLANS:
        if spec["name_ar"] not in existing:
            template = PaymentPlanTemplate(**spec)
            session.add(template)
            existing[template.name_ar] = template
            created += 1
    project = await session.scalar(select(Project).order_by(Project.code).limit(1))
    if project is not None and DELIVERY not in existing:
        template = PaymentPlanTemplate(
            project_id=project.id, name_ar=DELIVERY, name_en="Installments until delivery",
            plan_type=PlanType.CUSTOM, maintenance_deposit_pct=Decimal(5),
            maintenance_due_offset_months=24,
        )  # fmt: skip
        session.add(template)
        await session.flush()
        for seq, (kind, pct, offset, label) in enumerate(DELIVERY_ITEMS, start=1):
            session.add(
                PaymentPlanTemplateItem(
                    template_id=template.id,
                    seq=seq,
                    kind=kind,
                    pct=pct,
                    offset_months=offset,
                    label_ar=label,
                )
            )
        existing[DELIVERY] = template
        created += 1
    await session.commit()
    log.info("seed_plan_templates", created=created)
    return existing
