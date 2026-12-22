"""The role matrix is business policy: these tests pin the decisions in PLAN.md."""

from __future__ import annotations

import pytest

from app.core.permissions import (
    ROLE_PERMISSIONS,
    ROLE_SCOPE,
    DataScope,
    Permission,
    Role,
    has_permission,
)

P = Permission
WRITE_SUFFIXES = (
    ":manage",
    ":record",
    ":reverse",
    ":waive",
    ":create",
    ":merge",
    ":assign",
    ":handover",
)


def test_every_role_has_permissions_and_a_scope() -> None:
    assert set(ROLE_PERMISSIONS) == set(Role)
    assert set(ROLE_SCOPE) == set(Role)


def test_admin_has_everything() -> None:
    assert ROLE_PERMISSIONS[Role.ADMIN] == frozenset(Permission)


def test_broker_only_sees_the_portal() -> None:
    assert ROLE_PERMISSIONS[Role.BROKER] == {P.BROKER_PORTAL}
    assert ROLE_SCOPE[Role.BROKER] is DataScope.BROKER


def test_viewer_is_read_only() -> None:
    perms = ROLE_PERMISSIONS[Role.VIEWER]
    assert not [p for p in perms if p.value.endswith(WRITE_SUFFIXES)]
    assert not [p for p in perms if "approve" in p.value or "request" in p.value]


@pytest.mark.parametrize(
    ("role", "permission", "allowed"),
    [
        # cancellation & transfer approval: Sales Director (and admin) only
        (Role.SALES_DIRECTOR, P.CONTRACTS_APPROVE_CANCELLATION, True),
        (Role.SALES_MANAGER, P.CONTRACTS_APPROVE_CANCELLATION, False),
        (Role.FINANCE, P.CONTRACTS_APPROVE_CANCELLATION, False),
        (Role.SALES_DIRECTOR, P.CONTRACTS_APPROVE_TRANSFER, True),
        (Role.SALES_MANAGER, P.CONTRACTS_APPROVE_TRANSFER, False),
        # anyone selling can *request* them
        (Role.SALES_AGENT, P.CONTRACTS_REQUEST_CANCELLATION, True),
        # discount approval is for managers up (amount limited by settings)
        (Role.SALES_MANAGER, P.CONTRACTS_APPROVE_DISCOUNT, True),
        (Role.SALES_AGENT, P.CONTRACTS_APPROVE_DISCOUNT, False),
        # money is Finance's
        (Role.FINANCE, P.PAYMENTS_RECORD, True),
        (Role.SALES_DIRECTOR, P.PAYMENTS_RECORD, False),
        (Role.SALES_AGENT, P.PAYMENTS_RECORD, False),
        (Role.FINANCE, P.CHARGES_WAIVE, True),
        (Role.SALES_DIRECTOR, P.CHARGES_WAIVE, False),
        # merges and shared numbers need a manager
        (Role.SALES_MANAGER, P.CONTACTS_MERGE, True),
        (Role.SALES_AGENT, P.CONTACTS_MERGE, False),
        # user administration is admin-only; managers may look
        (Role.SALES_MANAGER, P.USERS_READ, True),
        (Role.SALES_DIRECTOR, P.USERS_MANAGE, False),
        (Role.SALES_AGENT, P.USERS_READ, False),
        (Role.SALES_DIRECTOR, P.TEAMS_MANAGE, True),
        (Role.SALES_MANAGER, P.TEAMS_MANAGE, False),
        # business settings: admin changes, directors and finance read
        (Role.SALES_DIRECTOR, P.SETTINGS_READ, True),
        (Role.SALES_DIRECTOR, P.SETTINGS_MANAGE, False),
        (Role.FINANCE, P.SETTINGS_READ, True),
        # audit log
        (Role.FINANCE, P.AUDIT_READ, True),
        (Role.SALES_MANAGER, P.AUDIT_READ, False),
        # owner-share units are an admin decision
        (Role.SALES_DIRECTOR, P.OWNER_SHARE_MANAGE, False),
    ],
)
def test_policy(role: Role, permission: Permission, allowed: bool) -> None:
    assert has_permission(role, permission) is allowed


def test_data_scopes() -> None:
    assert ROLE_SCOPE[Role.SALES_AGENT] is DataScope.OWN
    assert ROLE_SCOPE[Role.SALES_MANAGER] is DataScope.TEAM
    for role in (Role.ADMIN, Role.SALES_DIRECTOR, Role.FINANCE, Role.VIEWER):
        assert ROLE_SCOPE[role] is DataScope.ALL
