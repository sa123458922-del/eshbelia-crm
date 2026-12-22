"""Role-based access control: the role -> permission matrix lives here, in code.

Roles are fixed by the business (PLAN.md §2.1), so a table would only add moving parts.
Every endpoint declares the permission it needs (``require(Permission.X)``); the matrix is
unit-tested so a change to it is always a reviewed diff.

Permissions marked "(phase N)" are declared now so the matrix can be reviewed as a whole;
their endpoints arrive in that phase.

Data scope (which *rows* a role sees) is separate from permissions (which *actions*):
  ALL     admin, sales director, finance, viewer
  TEAM    sales manager: own team's leads/deals
  OWN     sales agent: leads/deals assigned to them
  BROKER  broker: only leads submitted by their company
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    SALES_DIRECTOR = "sales_director"
    SALES_MANAGER = "sales_manager"
    SALES_AGENT = "sales_agent"
    BROKER = "broker"
    FINANCE = "finance"
    VIEWER = "viewer"


class DataScope(StrEnum):
    ALL = "all"
    TEAM = "team"
    OWN = "own"
    BROKER = "broker"


class Permission(StrEnum):
    # Platform (phase 1)
    USERS_READ = "users:read"
    USERS_MANAGE = "users:manage"
    TEAMS_READ = "teams:read"
    TEAMS_MANAGE = "teams:manage"
    AUDIT_READ = "audit:read"
    SETTINGS_READ = "settings:read"
    SETTINGS_MANAGE = "settings:manage"
    INTEGRATIONS_MANAGE = "integrations:manage"  # API keys for lead capture (phase 3)
    # Inventory (phase 2)
    PROJECTS_READ = "projects:read"
    PROJECTS_MANAGE = "projects:manage"
    PRICES_MANAGE = "prices:manage"
    OWNER_SHARE_MANAGE = "owner_share:manage"
    # Contacts & leads (phases 3-4)
    CONTACTS_READ = "contacts:read"
    CONTACTS_MANAGE = "contacts:manage"
    CONTACTS_MERGE = "contacts:merge"
    CONTACTS_SHARE_PHONE = "contacts:share_phone"
    LEADS_READ = "leads:read"
    LEADS_MANAGE = "leads:manage"
    LEADS_ASSIGN = "leads:assign"
    ACTIVITIES_MANAGE = "activities:manage"
    # Sales (phase 5)
    HOLDS_CREATE = "holds:create"
    RESERVATIONS_MANAGE = "reservations:manage"
    CONTRACTS_READ = "contracts:read"
    CONTRACTS_MANAGE = "contracts:manage"
    CONTRACTS_APPROVE_DISCOUNT = "contracts:approve_discount"
    CONTRACTS_VOID = "contracts:void"  # cancel an unsigned draft
    # Finance (phase 6)
    PLANS_MANAGE = "plans:manage"
    PAYMENTS_READ = "payments:read"
    PAYMENTS_RECORD = "payments:record"
    PAYMENTS_REVERSE = "payments:reverse"
    CHARGES_WAIVE = "charges:waive"
    # Brokers (phase 7)
    BROKERS_READ = "brokers:read"
    BROKERS_MANAGE = "brokers:manage"
    COMMISSIONS_MANAGE = "commissions:manage"
    BROKER_PORTAL = "broker_portal:access"
    # Contract lifecycle (phase 8)
    CONTRACTS_REQUEST_CANCELLATION = "contracts:request_cancellation"
    CONTRACTS_APPROVE_CANCELLATION = "contracts:approve_cancellation"
    CONTRACTS_REQUEST_TRANSFER = "contracts:request_transfer"
    CONTRACTS_APPROVE_TRANSFER = "contracts:approve_transfer"
    CONTRACTS_HANDOVER = "contracts:handover"
    # Reports (phase 10)
    REPORTS_READ = "reports:read"
    REPORTS_EXPORT = "reports:export"


P = Permission

_READ_ONLY = {
    P.PROJECTS_READ,
    P.CONTACTS_READ,
    P.LEADS_READ,
    P.CONTRACTS_READ,
    P.PAYMENTS_READ,
    P.BROKERS_READ,
    P.REPORTS_READ,
    P.TEAMS_READ,
}

_SELLING = {
    P.PROJECTS_READ,
    P.CONTACTS_READ,
    P.CONTACTS_MANAGE,
    P.LEADS_READ,
    P.LEADS_MANAGE,
    P.ACTIVITIES_MANAGE,
    P.HOLDS_CREATE,
    P.RESERVATIONS_MANAGE,
    P.CONTRACTS_READ,
    P.CONTRACTS_MANAGE,
    P.CONTRACTS_REQUEST_CANCELLATION,
    P.CONTRACTS_REQUEST_TRANSFER,
    P.PAYMENTS_READ,
    P.BROKERS_READ,
    P.REPORTS_READ,
    P.TEAMS_READ,
}

_MANAGING = _SELLING | {
    P.USERS_READ,
    P.LEADS_ASSIGN,
    P.CONTACTS_MERGE,
    P.CONTACTS_SHARE_PHONE,
    P.CONTRACTS_APPROVE_DISCOUNT,  # limited by discount_limits[role]
    P.CONTRACTS_VOID,
    P.REPORTS_EXPORT,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.SALES_DIRECTOR: frozenset(
        _MANAGING
        | {
            P.TEAMS_MANAGE,
            P.AUDIT_READ,
            P.SETTINGS_READ,
            P.PRICES_MANAGE,
            P.CONTRACTS_APPROVE_CANCELLATION,
            P.CONTRACTS_APPROVE_TRANSFER,
            P.CONTRACTS_HANDOVER,
            P.BROKERS_MANAGE,
        }
    ),
    Role.SALES_MANAGER: frozenset(_MANAGING),
    Role.SALES_AGENT: frozenset(_SELLING),
    Role.FINANCE: frozenset(
        _READ_ONLY
        | {
            P.AUDIT_READ,
            P.SETTINGS_READ,
            P.PLANS_MANAGE,
            P.PAYMENTS_RECORD,
            P.PAYMENTS_REVERSE,
            P.CHARGES_WAIVE,
            P.COMMISSIONS_MANAGE,
            P.CONTRACTS_HANDOVER,
            P.REPORTS_EXPORT,
        }
    ),
    Role.VIEWER: frozenset(_READ_ONLY),
    Role.BROKER: frozenset({P.BROKER_PORTAL}),
}

ROLE_SCOPE: dict[Role, DataScope] = {
    Role.ADMIN: DataScope.ALL,
    Role.SALES_DIRECTOR: DataScope.ALL,
    Role.FINANCE: DataScope.ALL,
    Role.VIEWER: DataScope.ALL,
    Role.SALES_MANAGER: DataScope.TEAM,
    Role.SALES_AGENT: DataScope.OWN,
    Role.BROKER: DataScope.BROKER,
}

# Roles allowed to lead a team (teams.manager_id / teams.director_id).
TEAM_MANAGER_ROLES = frozenset({Role.SALES_MANAGER, Role.SALES_DIRECTOR, Role.ADMIN})
TEAM_DIRECTOR_ROLES = frozenset({Role.SALES_DIRECTOR, Role.ADMIN})
# Roles that are part of the sales force (can belong to a team and receive leads).
SALES_ROLES = frozenset({Role.SALES_AGENT, Role.SALES_MANAGER, Role.SALES_DIRECTOR})


def permissions_for(role: Role) -> frozenset[Permission]:
    return ROLE_PERMISSIONS[role]


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]


def scope_for(role: Role) -> DataScope:
    return ROLE_SCOPE[role]
