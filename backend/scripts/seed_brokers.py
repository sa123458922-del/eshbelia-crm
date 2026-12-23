"""Demo brokers (phase 7): three Sadat City broker offices with their agents, a portal login
for one agent, commission rules, clients registered through the portal and a signed broker
contract whose commission is already eligible.

Built through the real services (portal registration, contract signing, payments), so lead
protection, routing and the commission engine behave as in the app.

Idempotent: companies by name, the login by e-mail; rules, clients and the contract only on
the first run (when no broker lead exists yet).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.logging import get_logger
from app.core.permissions import Role, permissions_for
from app.core.security import hash_password
from app.db.audit import Actor, set_actor
from app.modules.brokers.models import BrokerAgent, BrokerCompany, CommissionRule
from app.modules.brokers.portal import BrokerContext, PortalService
from app.modules.brokers.schemas import PortalLeadCreate
from app.modules.finance.ledger import Ledger
from app.modules.finance.models import PaymentMethod
from app.modules.finance.schemas import PaymentCreate, PlanSet
from app.modules.finance.service import FinanceService
from app.modules.inventory.models import Project, Unit, UnitStatus, UnitType
from app.modules.leads.models import Lead
from app.modules.leads.models import PaymentMethod as Preference
from app.modules.sales.schemas import ContractCreate, ContractSign
from app.modules.sales.service import SalesService
from app.modules.users.models import User
from scripts.seed_finance import QUARTERLY, seed_plan_templates

log = get_logger(__name__)


@dataclass(frozen=True)
class SeedCompany:
    fields: dict[str, Any]
    agents: list[tuple[str, str, str]] = field(default_factory=list)  # name ar, en, phone


COMPANIES = [
    SeedCompany(
        {"name_ar": "النخبة للتسويق العقاري", "name_en": "Elite Real Estate Marketing",
         "commercial_register_no": "CR-SDT-10231", "phone_e164": "+20482601122",
         "address": "مدينة السادات، المنطقة السابعة", "agreement_start": date(2026, 1, 1),
         "agreement_end": date(2027, 12, 31)},
        [("سامح يوسف", "Sameh Youssef", "+201006112233"),
         ("رانيا مجدي", "Rania Magdy", "+201116112244")],
    ),
    SeedCompany(
        {"name_ar": "الدلتا للاستثمار العقاري", "name_en": "Delta Property Investment",
         "commercial_register_no": "CR-MNF-55402", "phone_e164": "+20482605566",
         "address": "شبين الكوم، المنوفية", "agreement_start": date(2026, 3, 1)},
        [("وليد إبراهيم", "Walid Ibrahim", "+201226115577")],
    ),
    SeedCompany(
        # An agreement that ended: its brokers can still log in but not register clients.
        {"name_ar": "بيت الخبرة للوساطة", "name_en": "House of Expertise Brokerage",
         "commercial_register_no": "CR-CAI-90117", "phone_e164": "+20233601188",
         "address": "الدقي، الجيزة", "agreement_start": date(2025, 6, 1),
         "agreement_end": date(2026, 5, 31)},
        [("كريم الشريف", "Karim Elsherif", "+201556119900")],
    ),
]  # fmt: skip
ELITE = COMPANIES[0]

PORTAL_EMAIL = "broker1@eshbelia.example"

CLIENTS = [
    # (agent index in the first company, name, phone, unit type, budget)
    (0, "عمرو حسني", "01007788990", UnitType.APARTMENT, Decimal(1_500_000)),
    (0, "هبة الله سعيد", "01117788991", UnitType.DUPLEX, Decimal(2_600_000)),
    (1, "مصطفى كامل", "01227788992", UnitType.APARTMENT, Decimal(1_300_000)),
]


def _principal(user: User) -> Principal:
    return Principal(user=user, permissions=permissions_for(user.role))


async def seed_companies(session: AsyncSession) -> dict[str, BrokerCompany]:
    existing = {c.name_ar: c for c in await session.scalars(select(BrokerCompany))}
    created = 0
    for spec in COMPANIES:
        if spec.fields["name_ar"] in existing:
            continue
        company = BrokerCompany(**spec.fields)
        session.add(company)
        await session.flush()
        for name_ar, name_en, phone in spec.agents:
            session.add(
                BrokerAgent(
                    broker_company_id=company.id,
                    full_name_ar=name_ar,
                    full_name_en=name_en,
                    phone_e164=phone,
                )
            )
        existing[company.name_ar] = company
        created += 1
    await session.flush()
    log.info("seed_broker_companies", created=created)
    return existing


async def seed_portal_user(session: AsyncSession, password: str | None) -> User | None:
    user = await session.scalar(select(User).where(User.email == PORTAL_EMAIL))
    if user is not None or not password:
        return user
    name_ar, name_en, phone = ELITE.agents[0]
    agent = await session.scalar(select(BrokerAgent).where(BrokerAgent.phone_e164 == phone))
    if agent is None:
        return None
    user = User(
        email=PORTAL_EMAIL,
        full_name_ar=name_ar,
        full_name_en=name_en,
        role=Role.BROKER,
        broker_agent_id=agent.id,
        password_hash=hash_password(password),
    )
    session.add(user)
    await session.flush()
    return user


async def seed_brokers(session: AsyncSession, password: str | None) -> None:
    companies = await seed_companies(session)
    portal_user = await seed_portal_user(session, password)
    await session.commit()
    if await session.scalar(select(Lead.id).where(Lead.broker_company_id.is_not(None)).limit(1)):
        log.info("seed_brokers", skipped="broker leads exist")
        return
    projects = list(await session.scalars(select(Project).order_by(Project.code)))
    if not projects:
        log.warning("seed_brokers", skipped="needs the seeded projects")
        return
    elite = companies[ELITE.fields["name_ar"]]

    # Commission rules: 2.5% everywhere after 10% is paid, 3% for Elite in the first project.
    if await session.scalar(select(CommissionRule.id).limit(1)) is None:
        session.add(
            CommissionRule(
                rate_pct=Decimal("2.5"),
                eligible_after_collected_pct=Decimal(10),
                effective_from=date(2026, 1, 1),
                notes="النسبة العامة للوسطاء",
            )
        )
        session.add(
            CommissionRule(
                project_id=projects[0].id,
                broker_company_id=elite.id,
                rate_pct=Decimal(3),
                eligible_after_collected_pct=Decimal(10),
                effective_from=date(2026, 1, 1),
                notes="اتفاق النخبة على المشروع الأول",
            )
        )
        await session.flush()

    users = {u.id: u for u in await session.scalars(select(User))}
    manager = next((u for u in users.values() if u.role is Role.SALES_MANAGER), None)
    cashier = next((u for u in users.values() if u.role is Role.FINANCE), None)
    if portal_user is None or manager is None:
        await session.commit()
        log.warning("seed_brokers", skipped="needs SEED_USER_PASSWORD and the seeded staff")
        return
    agents = list(
        await session.scalars(
            select(BrokerAgent)
            .where(BrokerAgent.broker_company_id == elite.id)
            .order_by(BrokerAgent.phone_e164)
        )
    )

    # Clients registered through the portal by Elite's agents.
    references = []
    for index, name, phone, unit_type, budget in CLIENTS:
        agent = agents[index] if index < len(agents) else agents[0]
        set_actor(session, Actor(user_id=portal_user.id, role=Role.BROKER.value))
        portal = PortalService(session, BrokerContext(_principal(portal_user), agent, elite))
        created = await portal.register(
            PortalLeadCreate(
                name=name, phone=phone, project_id=projects[0].id, unit_types=[unit_type],
                budget_max=budget, payment_method=Preference.INSTALLMENTS,
                notes="عميل مسجل عن طريق بوابة الوسطاء",
            )
        )  # fmt: skip
        references.append(created.reference)
    await session.commit()

    # The first client bought: signed on the quarterly plan, down payment paid, so the
    # commission (3%) is eligible and waits for Finance to approve it.
    lead = await session.get(Lead, references[0])
    assert lead is not None
    unit = await session.scalar(
        select(Unit)
        .where(
            Unit.project_id == projects[0].id,
            Unit.status == UnitStatus.AVAILABLE,
            Unit.total_price.is_not(None),
        )
        .order_by(Unit.code)
        .limit(1)
    )
    if unit is None:
        log.warning("seed_brokers", contract="no free unit")
        return
    seller = users.get(lead.assigned_to_id) if lead.assigned_to_id else None
    seller = seller or manager
    set_actor(session, Actor(user_id=seller.id, role=seller.role.value))
    sales, money = SalesService(session), FinanceService(session)
    templates = await seed_plan_templates(session)
    principal = _principal(seller)
    contract = await sales.create_contract(
        principal, ContractCreate(lead_id=lead.id, unit_id=unit.id)
    )
    await money.set_plan(
        principal, contract.id,
        PlanSet(version=contract.version, template_id=templates[QUARTERLY].id,
                start_date=contract.contract_date),
    )  # fmt: skip
    await sales.sign_contract(principal, contract.id, ContractSign(version=contract.version))
    first = (await Ledger(session).installments(contract.id))[0]
    payer = cashier or manager
    set_actor(session, Actor(user_id=payer.id, role=payer.role.value))
    await money.record_payment(
        _principal(payer), contract.id,
        PaymentCreate(amount=first.amount, method=PaymentMethod.BANK_TRANSFER,
                      bank_reference="QNB-310877"),
    )  # fmt: skip
    await session.commit()
    log.info("seed_brokers", clients=len(references), contracts=1)
