"""Lead stage names in both languages, for text the server writes (notices, Excel).

The screens have their own copy in the frontend messages; keep the two in step.
"""

from __future__ import annotations

from typing import Any

STAGE_LABELS: dict[str, tuple[str, str]] = {
    "new": ("جديد", "New"),
    "contacted": ("تم التواصل", "Contacted"),
    "qualified": ("مؤهَّل", "Qualified"),
    "site_visit": ("زيارة موقع", "Site visit"),
    "negotiation": ("تفاوض", "Negotiation"),
    "reservation": ("حجز", "Reservation"),
    "contract": ("تعاقد", "Contract"),
    "won": ("تم البيع", "Won"),
    "lost": ("مغلق بدون بيع", "Lost"),
}


def stage_params(prefix: str, stage: str) -> dict[str, Any]:
    """``{prefix}_ar`` / ``{prefix}_en`` for a notice's params."""
    ar, en = STAGE_LABELS[stage]
    return {f"{prefix}_ar": ar, f"{prefix}_en": en}
