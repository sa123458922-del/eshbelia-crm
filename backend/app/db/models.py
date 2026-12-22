"""Import every model so ``Base.metadata`` is complete (Alembic, tests, mappers)."""

from app.modules.audit.models import AuditLog
from app.modules.auth.models import RefreshToken
from app.modules.inventory.models import (
    Building,
    Floor,
    LandOwner,
    Plot,
    PlotPartnership,
    PriceList,
    PriceListItem,
    Project,
    Unit,
)
from app.modules.settings.models import SystemSetting
from app.modules.users.models import Team, User

__all__ = [
    "AuditLog",
    "Building",
    "Floor",
    "LandOwner",
    "Plot",
    "PlotPartnership",
    "PriceList",
    "PriceListItem",
    "Project",
    "RefreshToken",
    "SystemSetting",
    "Team",
    "Unit",
    "User",
]
