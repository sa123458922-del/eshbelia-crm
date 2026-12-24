"""Import every model so ``Base.metadata`` is complete (Alembic, tests, mappers)."""

from app.modules.activities.models import Activity
from app.modules.audit.models import AuditLog
from app.modules.auth.models import RefreshToken
from app.modules.brokers.models import BrokerAgent, BrokerCompany, Commission, CommissionRule
from app.modules.contacts.models import Contact, ContactMerge, ContactPhone, PhoneNumber
from app.modules.documents.models import Document
from app.modules.finance.models import (
    ContractCharge,
    Installment,
    Payment,
    PaymentAllocation,
    PaymentPlan,
    PaymentPlanTemplate,
    PaymentPlanTemplateItem,
)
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
from app.modules.lifecycle.models import CancellationReason, ContractCancellation, ContractTransfer
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.pipeline.models import LeadStageHistory, LostReason, SiteVisit
from app.modules.sales.models import (
    ApprovalRequest,
    Contract,
    ContractParty,
    NumberSequence,
    Reservation,
    UnitHold,
    UnitOccupancy,
)
from app.modules.settings.models import ProjectSetting, SystemSetting
from app.modules.users.models import Team, User

__all__ = [
    "Activity",
    "ApiClient",
    "ApprovalRequest",
    "AuditLog",
    "BrokerAgent",
    "BrokerCompany",
    "Building",
    "CancellationReason",
    "Commission",
    "CommissionRule",
    "Contact",
    "ContactMerge",
    "ContactPhone",
    "Contract",
    "ContractCancellation",
    "ContractCharge",
    "ContractParty",
    "ContractTransfer",
    "Document",
    "Floor",
    "Installment",
    "LandOwner",
    "Lead",
    "LeadStageHistory",
    "LostReason",
    "Notification",
    "NotificationPreference",
    "NumberSequence",
    "Payment",
    "PaymentAllocation",
    "PaymentPlan",
    "PaymentPlanTemplate",
    "PaymentPlanTemplateItem",
    "PhoneNumber",
    "Plot",
    "PlotPartnership",
    "PriceList",
    "PriceListItem",
    "Project",
    "ProjectSetting",
    "RefreshToken",
    "Reservation",
    "SiteVisit",
    "SystemSetting",
    "Team",
    "TeamAssignmentCursor",
    "Unit",
    "UnitHold",
    "UnitOccupancy",
    "User",
]
