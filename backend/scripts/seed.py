"""Demo data loader (Sadat City projects, Arabic names, EGP prices).

Run with ``make seed`` (or ``python -m scripts.seed`` inside the API container).
Idempotent: rows that already exist are left alone. Refuses to run in production.

Phase 1: staff accounts for every role and two sales teams. Their shared password
comes from ``SEED_USER_PASSWORD`` (see .env.example); without it the users are skipped.
Phase 2: two Sadat City projects with plots, a land-owner partner, buildings, units,
owner shares, an active price list and a draft for the next one (scripts/seed_inventory.py).
Phase 3: contacts and leads from every channel, routing, a re-inquiry and a shared family
landline (scripts/seed_leads.py).
Phase 4-5: pipeline history, site visits, holds, reservations and contracts.
Phase 6: payment plan templates, plans on the demo contracts, receipts, an overdue
installment with its late penalty, a cheque waiting to clear and a fully paid (sold) unit.
Phase 7: three broker offices with agents, a portal login (broker1@, same password),
commission rules, clients registered through the portal and an eligible commission
(scripts/seed_brokers.py).
Phase 8: a completed transfer (تنازل), a cancelled contract with part of its refund paid,
and a handed-over (delivered) unit whose owner asks to transfer it (scripts/seed_lifecycle.py).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Environment, get_settings
from app.core.logging import get_logger
from app.core.permissions import Role
from app.core.security import hash_password, validate_password_strength
from app.modules.users.models import Team, User
from scripts._runner import run, script_session
from scripts.seed_brokers import seed_brokers
from scripts.seed_inventory import seed_inventory
from scripts.seed_leads import seed_leads
from scripts.seed_lifecycle import seed_lifecycle
from scripts.seed_sales import seed_sales

log = get_logger("seed")

SEED_DOMAIN = "eshbelia.example"  # reserved-style domain: mail only ever reaches Mailpit


@dataclass(frozen=True)
class SeedUser:
    local: str
    name_ar: str
    name_en: str
    role: Role
    team: str | None = None
    phone: str | None = None


TEAMS = {
    "sadat-1": ("فريق السادات الأول", "Sadat Team 1"),
    "sadat-2": ("فريق السادات الثاني", "Sadat Team 2"),
}

USERS = [
    SeedUser("admin", "مدير النظام", "System Admin", Role.ADMIN),
    SeedUser("director", "خالد عبد الرحمن", "Khaled Abdelrahman", Role.SALES_DIRECTOR),
    SeedUser("manager1", "هاني رشاد", "Hany Rashad", Role.SALES_MANAGER, "sadat-1"),
    SeedUser("manager2", "ياسمين فؤاد", "Yasmine Fouad", Role.SALES_MANAGER, "sadat-2"),
    SeedUser("agent1", "منى عادل", "Mona Adel", Role.SALES_AGENT, "sadat-1", "+201001234501"),
    SeedUser("agent2", "أحمد سمير", "Ahmed Samir", Role.SALES_AGENT, "sadat-1", "+201101234502"),
    SeedUser("agent3", "محمود الشافعي", "Mahmoud Elshafei", Role.SALES_AGENT, "sadat-2"),
    SeedUser("agent4", "نورهان طارق", "Nourhan Tarek", Role.SALES_AGENT, "sadat-2"),
    SeedUser("finance", "شريف منصور", "Sherif Mansour", Role.FINANCE),
    SeedUser("viewer", "داليا حسن", "Dalia Hassan", Role.VIEWER),
]


async def seed_staff(session: AsyncSession, password: str) -> None:
    password_hash = hash_password(password)
    existing = set((await session.execute(select(User.email))).scalars())

    users: dict[str, User] = {}
    for spec in USERS:
        email = f"{spec.local}@{SEED_DOMAIN}"
        if email in existing:
            continue
        user = User(
            email=email,
            full_name_ar=spec.name_ar,
            full_name_en=spec.name_en,
            phone_e164=spec.phone,
            role=spec.role,
            password_hash=password_hash,
            accepts_leads=spec.role is Role.SALES_AGENT,
        )
        session.add(user)
        users[spec.local] = user
    await session.flush()

    team_names = set((await session.execute(select(Team.name_ar))).scalars())
    teams: dict[str, Team] = {}
    for key, (name_ar, name_en) in TEAMS.items():
        if name_ar in team_names:
            continue
        manager = users.get(f"manager{key[-1]}")
        director = users.get("director")
        team = Team(
            name_ar=name_ar,
            name_en=name_en,
            manager_id=manager.id if manager else None,
            director_id=director.id if director else None,
        )
        session.add(team)
        teams[key] = team
    await session.flush()

    for spec in USERS:
        member = users.get(spec.local)
        if member and spec.team and spec.team in teams:
            member.team_id = teams[spec.team].id
    await session.commit()
    log.info("seed_staff", users_created=len(users), teams_created=len(teams))


async def main() -> int:
    settings = get_settings()
    if settings.app_env is Environment.PRODUCTION:
        log.error("seed_refused", reason="APP_ENV=production")
        return 1

    password = os.environ.get("SEED_USER_PASSWORD", "")
    async with script_session("seed") as session:
        if not password:
            log.warning("seed_staff_skipped", reason="SEED_USER_PASSWORD is not set")
        else:
            validate_password_strength(password, email=f"seed@{SEED_DOMAIN}")
            await seed_staff(session, password)
        admin_id = await session.scalar(select(User.id).where(User.email == f"admin@{SEED_DOMAIN}"))
        await seed_inventory(session, admin_id)
        await seed_leads(session)
        await seed_sales(session)
        await seed_brokers(session, password or None)
        await seed_lifecycle(session)
    return 0


if __name__ == "__main__":
    run(main())
