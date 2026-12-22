"""Import every model so ``Base.metadata`` is complete (Alembic, tests, mappers)."""

from app.modules.activities.models import Activity
from app.modules.audit.models import AuditLog
from app.modules.auth.models import RefreshToken
from app.modules.contacts.models import Contact, ContactMerge, ContactPhone, PhoneNumber
from app.modules.integrations.models import ApiClient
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
from app.modules.leads.models import Lead, TeamAssignmentCursor
from app.modules.pipeline.models import LeadStageHistory, LostReason, SiteVisit
from app.modules.settings.models import SystemSetting
from app.modules.users.models import Team, User

__all__ = [
    "Activity",
    "ApiClient",
    "AuditLog",
    "Building",
    "Contact",
    "ContactMerge",
    "ContactPhone",
    "Floor",
    "LandOwner",
    "Lead",
    "LeadStageHistory",
    "LostReason",
    "PhoneNumber",
    "Plot",
    "PlotPartnership",
    "PriceList",
    "PriceListItem",
    "Project",
    "RefreshToken",
    "SiteVisit",
    "SystemSetting",
    "Team",
    "TeamAssignmentCursor",
    "Unit",
    "User",
]
