"""Demo contacts and leads for the Sadat City projects (phase 3).

Exercises every path a real day produces:
- walk-ins and phone calls entered by agents (the lead stays with the agent)
- website, Facebook, Instagram and WhatsApp submissions through the capture service
  (routed to the project's team, round-robin)
- a re-inquiry on an open lead, a family landline flagged as a shared number, and a
  capture on that shared number that creates a contact flagged for review

Afterwards ``scripts.seed_pipeline`` walks each lead to its demo stage with history,
calls, chats and visits. Idempotent: skipped once any contact exists.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.logging import get_logger
from app.core.permissions import permissions_for
from app.db.audit import Actor, set_actor
from app.modules.contacts.models import Contact, PhoneKind
from app.modules.contacts.schemas import ContactCreate, PhoneIn
from app.modules.integrations.models import ApiClient
from app.modules.integrations.service import ApiClientService
from app.modules.inventory.models import Project, UnitType
from app.modules.leads.capture import CaptureService
from app.modules.leads.models import Lead, LeadSource, LeadStage, PaymentMethod
from app.modules.leads.schemas import ApiClientCreate, CaptureUtm, LeadCapture, LeadCreate
from app.modules.leads.service import LeadService
from app.modules.settings.service import SettingsService
from app.modules.users.models import Team, User
from scripts.seed_pipeline import Walk, seed_pipeline

log = get_logger("seed")

SHARED_LANDLINE = "048 260 1234"  # a family landline in Sadat City (Menoufia, 048)
APT = [UnitType.APARTMENT]


@dataclass(frozen=True)
class Person:
    name_ar: str | None
    name_en: str | None
    phone: str
    source: LeadSource
    project: str | None
    stage: LeadStage
    days_ago: int
    budget: int | None = None
    payment: PaymentMethod | None = None
    types: list[UnitType] = field(default_factory=list)
    email: str | None = None
    city: str | None = None
    occupation: str | None = None
    agent: str | None = None  # entered by this agent; otherwise captured from a channel
    message: str | None = None
    lost: str | None = None  # lost-reason code when ``stage`` is lost


S = LeadSource
G = LeadStage
P = PaymentMethod

PEOPLE = [
    Person(
        "هشام رأفت البنا",
        None,
        "01009990031",
        S.FACEBOOK_ADS,
        "ESH-D7",
        G.LOST,
        26,
        900_000,
        P.INSTALLMENTS,
        APT,
        lost="price_too_high",
    ),
    Person(
        "دينا شوقي مرسي",
        "Dina Shawky",
        "01119990032",
        S.WEBSITE,
        "ESH-D4",
        G.LOST,
        21,
        None,
        None,
        [],
        message="محتاجة شقة استلام فوري",
        lost="no_response",
    ),
    Person(
        "محمد عبد الله السيد",
        "Mohamed Abdallah",
        "01001110001",
        S.WALK_IN,
        "ESH-D7",
        G.NEGOTIATION,
        41,
        2_100_000,
        P.CASH,
        APT,
        "m.abdallah@example.com",
        "مدينة السادات",
        "مهندس",
        "agent1",
    ),
    Person(
        "أحمد حسن إبراهيم",
        None,
        "01112220002",
        S.WEBSITE,
        "ESH-D7",
        G.SITE_VISIT,
        33,
        1_800_000,
        P.INSTALLMENTS,
        APT,
        "ahmed.hassan@example.com",
        "منوف",
        message="محتاج شقة 3 غرف دور متوسط",
    ),
    Person(
        "مصطفى كمال عبد الرحمن",
        "Mostafa Kamal",
        "01223330003",
        S.FACEBOOK_ADS,
        "ESH-D7",
        G.QUALIFIED,
        26,
        1_600_000,
        P.INSTALLMENTS,
        APT,
        city="شبين الكوم",
    ),
    Person(
        "محمود سعيد الشرقاوي",
        None,
        "01554440004",
        S.PHONE_CALL,
        "ESH-D4",
        G.CONTACTED,
        19,
        1_400_000,
        P.EITHER,
        APT,
        city="مدينة السادات",
        occupation="مدرس",
        agent="agent3",
    ),
    Person(
        "خالد عبد العزيز منصور",
        "Khaled Mansour",
        "01005550005",
        S.REFERRAL,
        "ESH-D7",
        G.NEGOTIATION,
        52,
        3_000_000,
        P.CASH,
        [UnitType.PENTHOUSE],
        "k.mansour@example.com",
        "القاهرة",
        "رجل أعمال",
        "agent2",
    ),
    Person(
        "عمرو فاروق النجار",
        None,
        "01116660006",
        S.INSTAGRAM_ADS,
        "ESH-D4",
        G.NEW,
        2,
        1_200_000,
        P.INSTALLMENTS,
        APT,
    ),
    Person(
        "ياسر عبد الحميد سالم",
        None,
        "01227770007",
        S.WHATSAPP,
        "ESH-D7",
        G.NEW,
        1,
        None,
        None,
        [],
        message="ممكن الأسعار والمساحات المتاحة؟",
    ),
    Person(
        "إبراهيم فتحي الجندي",
        "Ibrahim El-Gendy",
        "01558880008",
        S.WALK_IN,
        "ESH-D4",
        G.SITE_VISIT,
        15,
        1_550_000,
        P.INSTALLMENTS,
        APT,
        city="طنطا",
        occupation="محاسب",
        agent="agent4",
    ),
    Person(
        "طارق مجدي عاشور",
        None,
        "01009990009",
        S.WEBSITE,
        "ESH-D4",
        G.CONTACTED,
        9,
        1_300_000,
        P.INSTALLMENTS,
        APT,
        "tarek.ashour@example.com",
    ),
    Person(
        "هشام عادل البنا",
        None,
        "01111010010",
        S.EVENT,
        "ESH-D7",
        G.QUALIFIED,
        22,
        2_400_000,
        P.EITHER,
        [UnitType.DUPLEX],
        city="مدينة السادات",
        occupation="طبيب",
        agent="agent1",
    ),
    Person(
        "سارة محمود الحسيني",
        "Sara El-Husseiny",
        "01222020011",
        S.FACEBOOK_ADS,
        "ESH-D7",
        G.NEW,
        3,
        1_700_000,
        P.INSTALLMENTS,
        APT,
        "sara.h@example.com",
    ),
    Person(
        "منى فؤاد عبد الغني",
        None,
        "01553030012",
        S.WEBSITE,
        None,
        G.NEW,
        0,
        None,
        None,
        [],
        message="عايزة أعرف تفاصيل المشروعات",
    ),
    Person(
        "هبة الله أحمد رشاد",
        None,
        "01004040013",
        S.WALK_IN,
        "ESH-D7",
        G.CONTACTED,
        6,
        1_950_000,
        P.CASH,
        APT,
        city="مدينة السادات",
        occupation="صيدلانية",
        agent="agent2",
    ),
    Person(
        "نهى سامي يوسف",
        None,
        "01115050014",
        S.INSTAGRAM_ADS,
        "ESH-D4",
        G.QUALIFIED,
        12,
        1_450_000,
        P.INSTALLMENTS,
        APT,
    ),
    Person(
        "رانيا مصطفى غنيم",
        "Rania Ghoneim",
        "01226060015",
        S.WEBSITE,
        "ESH-D7",
        G.SITE_VISIT,
        18,
        2_200_000,
        P.EITHER,
        APT,
        "rania.g@example.com",
        "الجيزة",
    ),
    Person(
        "شريف ناصر الدسوقي",
        None,
        "01557070016",
        S.PHONE_CALL,
        "ESH-D7",
        G.NEW,
        1,
        1_500_000,
        None,
        APT,
        agent="agent1",
    ),
    Person(
        "وليد حمدي شلبي",
        None,
        "01008080017",
        S.FACEBOOK_ADS,
        "ESH-D4",
        G.CONTACTED,
        7,
        None,
        P.INSTALLMENTS,
        APT,
    ),
    Person(
        "أيمن رجب المنوفي",
        None,
        "01119090018",
        S.WALK_IN,
        "ESH-D4",
        G.NEGOTIATION,
        30,
        1_650_000,
        P.CASH,
        APT,
        city="منوف",
        occupation="تاجر",
        agent="agent3",
    ),
    Person(
        "عبد الرحمن جمال حجازي",
        None,
        "01221110019",
        S.WHATSAPP,
        "ESH-D4",
        G.QUALIFIED,
        14,
        1_350_000,
        P.INSTALLMENTS,
        APT,
        message="الدفع على كام سنة؟",
    ),
    Person(
        None,
        "Ahmed Samy",
        "01552220020",
        S.WEBSITE,
        "ESH-D7",
        G.NEW,
        4,
        2_000_000,
        P.CASH,
        APT,
        "ahmed.samy@example.com",
        message="Interested in a 3-bedroom unit",
    ),
    Person(
        "كريم أشرف زكي",
        None,
        "01003330021",
        S.REFERRAL,
        "ESH-D7",
        G.CONTACTED,
        10,
        2_600_000,
        P.CASH,
        [UnitType.APARTMENT, UnitType.ROOF],
        city="القاهرة",
        agent="agent2",
    ),
    Person(
        "فاطمة الزهراء علي",
        None,
        "01114440022",
        S.FACEBOOK_ADS,
        "ESH-D7",
        G.NEW,
        2,
        1_250_000,
        P.INSTALLMENTS,
        APT,
    ),
    Person(
        "دعاء حسني مرسي",
        None,
        "01225550023",
        S.EVENT,
        "ESH-D4",
        G.SITE_VISIT,
        21,
        1_500_000,
        P.EITHER,
        APT,
        occupation="مهندسة",
        agent="agent4",
    ),
    Person(
        None,
        "Youssef Nabil",
        "01556660024",
        S.INSTAGRAM_ADS,
        "ESH-D7",
        G.CONTACTED,
        8,
        2_300_000,
        P.EITHER,
        [UnitType.DUPLEX],
    ),
    Person(
        "أسامة الشافعي",
        None,
        "01007770025",
        S.WALK_IN,
        "ESH-D7",
        G.QUALIFIED,
        16,
        1_900_000,
        P.INSTALLMENTS,
        APT,
        city="مدينة السادات",
        agent="agent1",
    ),
    Person(
        "نادية سليمان عبد الله",
        None,
        "01118880026",
        S.WEBSITE,
        "ESH-D4",
        G.NEW,
        1,
        1_100_000,
        P.INSTALLMENTS,
        APT,
    ),
]


def _principal(user: User) -> Principal:
    return Principal(user=user, permissions=permissions_for(user.role))


async def seed_leads(session: AsyncSession) -> None:
    if await session.scalar(select(func.count(Contact.id))):
        log.info("seed_leads", skipped="contacts exist")
        return
    users = {u.email.split("@")[0]: u for u in await session.scalars(select(User))}
    teams = {t.name_en: t for t in await session.scalars(select(Team))}
    projects = {p.code: p for p in await session.scalars(select(Project))}
    if not users or "ESH-D7" not in projects:
        log.warning("seed_leads", skipped="needs staff and projects")
        return

    team1, team2 = teams.get("Sadat Team 1"), teams.get("Sadat Team 2")
    await SettingsService(session).set(
        "lead_routing",
        {
            "default_team_id": str(team1.id) if team1 else None,
            "project_teams": {
                str(projects["ESH-D7"].id): str(team1.id) if team1 else None,
                str(projects["ESH-D4"].id): str(team2.id) if team2 else None,
            }
            if team1 and team2
            else {},
            "auto_assign": True,
        },
        reason="Demo data: each project's leads go to its team",
    )
    created = await ApiClientService(session).create(
        ApiClientCreate(name="نموذج الموقع (تجريبي)", default_source=S.WEBSITE)
    )
    client = await session.get(ApiClient, created.client.id)
    assert client is not None
    capture = CaptureService(session)
    now = utcnow()

    lead_ids: list[tuple[uuid.UUID, Person]] = []
    for person in PEOPLE:
        project = projects.get(person.project) if person.project else None
        if person.agent and person.agent in users:
            agent = users[person.agent]
            set_actor(session, Actor(user_id=agent.id, role=agent.role.value))
            lead = await LeadService(session).create(
                _principal(agent),
                LeadCreate(
                    contact=ContactCreate(
                        full_name_ar=person.name_ar,
                        full_name_en=person.name_en,
                        email=person.email,
                        city=person.city,
                        occupation=person.occupation,
                        phones=[PhoneIn(phone=person.phone, kind=PhoneKind.MOBILE)],
                    ),
                    source=person.source,
                    interest_project_id=project.id if project else None,
                    interest_unit_types=person.types,
                    budget_max=Decimal(person.budget) if person.budget else None,
                    payment_method=person.payment,
                ),
            )
            lead_id = lead.id
        else:
            set_actor(session, Actor(user_id=None, role="api_client"))
            result = await capture.capture(
                client,
                LeadCapture(
                    name=person.name_ar or person.name_en or "",
                    phone=person.phone,
                    email=person.email,
                    source=person.source,
                    external_ref=f"demo-{person.phone[-4:]}",
                    project_code=person.project,
                    unit_types=person.types,
                    budget_max=Decimal(person.budget) if person.budget else None,
                    payment_method=person.payment,
                    message=person.message,
                    utm=CaptureUtm(source=person.source.value, campaign="sadat-2026")
                    if person.source in (S.FACEBOOK_ADS, S.INSTAGRAM_ADS)
                    else None,
                ),
            )
            lead_id = result.reference
        lead_ids.append((lead_id, person))

    # A second message from Ahmed Hassan about the same project: a re-inquiry.
    set_actor(session, Actor(user_id=None, role="api_client"))
    await capture.capture(
        client,
        LeadCapture(
            name="أحمد حسن إبراهيم",
            phone="01112220002",
            source=S.WHATSAPP,
            project_code="ESH-D7",
            message="هل في عروض على الدفع؟",
        ),
    )

    # A husband and wife share the family landline: the manager flags it as shared.
    manager = users.get("manager1")
    if manager is not None:
        set_actor(session, Actor(user_id=manager.id, role=manager.role.value))
        for name, phone in (
            ("جمال عبد الناصر حسين", "01009990101"),
            ("سهير محمد علي", "01109990102"),
        ):
            await LeadService(session).create(
                _principal(manager),
                LeadCreate(
                    contact=ContactCreate(
                        full_name_ar=name,
                        city="مدينة السادات",
                        phones=[
                            PhoneIn(phone=phone),
                            PhoneIn(phone=SHARED_LANDLINE, kind=PhoneKind.LANDLINE),
                        ],
                        share_reason="تليفون المنزل مشترك بين الزوجين",
                    ),
                    source=S.PHONE_CALL,
                    interest_project_id=projects["ESH-D4"].id,
                    payment_method=P.INSTALLMENTS,
                ),
            )
    # Someone calls the bot from that landline: which of them? A new contact, for review.
    set_actor(session, Actor(user_id=None, role="api_client"))
    await capture.capture(
        client,
        LeadCapture(
            name="سامح جمال", phone=SHARED_LANDLINE, source=S.WHATSAPP, project_code="ESH-D7"
        ),
    )
    await session.flush()

    # Spread the demo over the last weeks and walk each lead to its stage.
    walks = [
        Walk(lead_id, person.stage, person.days_ago, person.lost, person.agent)
        for lead_id, person in lead_ids
    ]
    await seed_pipeline(session, walks, now)
    await session.commit()
    count = await session.scalar(select(func.count(Lead.id)))
    log.info("seed_leads", contacts=len(PEOPLE) + 3, leads=count)
