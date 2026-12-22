"""Lead scoring: a pure function of what we know about the lead (PLAN.md §2.3).

The weights come from the ``lead_scoring`` setting. The breakdown is stored with the lead,
so the UI can explain a score ("+15 budget fits the project") and a weight change only
affects leads scored afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.modules.leads.models import LeadSource, PaymentMethod, Temperature
from app.modules.settings.registry import LeadScoring

MAX_SCORE = 100


@dataclass(frozen=True, slots=True)
class ScoreInput:
    source: LeadSource
    has_project: bool = False
    has_unit_types: bool = False
    budget_max: Decimal | None = None
    # Cheapest available unit of the project of interest; None when unknown.
    project_min_price: Decimal | None = None
    payment_method: PaymentMethod | None = None
    has_email: bool = False
    inquiry_count: int = 1


@dataclass(frozen=True, slots=True)
class Score:
    total: int
    breakdown: dict[str, int]
    temperature: Temperature


def score_lead(data: ScoreInput, rules: LeadScoring) -> Score:
    parts: dict[str, int] = {"source": rules.source_points.get(data.source, 0)}
    if data.has_project:
        parts["project"] = rules.project_points
    if data.has_unit_types:
        parts["unit_types"] = rules.unit_types_points
    if data.budget_max is not None:
        parts["budget"] = rules.budget_points
        if data.project_min_price is not None and data.budget_max >= data.project_min_price:
            parts["budget_fits"] = rules.budget_fits_points
    if data.payment_method is PaymentMethod.CASH:
        parts["cash"] = rules.cash_points
    elif data.payment_method in (PaymentMethod.INSTALLMENTS, PaymentMethod.EITHER):
        parts["installments"] = rules.installments_points
    if data.has_email:
        parts["email"] = rules.email_points
    if data.inquiry_count > 1:
        parts["reinquiry"] = min(
            rules.reinquiry_points * (data.inquiry_count - 1), rules.reinquiry_max
        )

    breakdown = {key: value for key, value in parts.items() if value}
    total = min(MAX_SCORE, sum(breakdown.values()))
    if total >= rules.hot_from:
        temperature = Temperature.HOT
    elif total >= rules.warm_from:
        temperature = Temperature.WARM
    else:
        temperature = Temperature.COLD
    return Score(total, breakdown, temperature)
