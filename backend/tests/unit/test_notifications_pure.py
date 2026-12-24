"""The notification catalogue, its rendering and the email it produces."""

from __future__ import annotations

import re
import smtplib
import string
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.core.permissions import Role
from app.modules.notifications import catalog
from app.modules.notifications.catalog import (
    CATALOG,
    FSI,
    PDI,
    Audience,
    EntityType,
    Kind,
    day,
    link,
    moment,
    money,
    percent,
    render,
)
from app.modules.notifications.delivery import (
    Email,
    MemoryMailer,
    SmtpMailer,
    compose,
    get_mailer,
    set_mailer,
)
from app.modules.notifications.models import Notification
from app.modules.notifications.service import _jsonable, offered_to, roles_with
from app.modules.users.models import User
from app.workers.tasks import notifications as jobs


def _fields(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def test_every_kind_is_described_in_both_languages() -> None:
    assert set(CATALOG) == set(Kind)
    for kind, spec in CATALOG.items():
        for pair in (spec.title, spec.body, spec.label):
            ar, en = pair
            assert ar, kind
            assert en, kind
            assert re.search(r"[\u0600-\u06FF]", ar), (kind, ar)  # the Arabic is Arabic
            assert not re.search(r"[\u0600-\u06FF]", en), (kind, en)
        # Both languages use the same placeholders.
        assert _fields(spec.body[0]) == _fields(spec.body[1]), kind
        # Someone can receive it.
        assert any(offered_to(role, spec) for role in Role), kind


def test_broker_kinds_reach_only_brokers() -> None:
    for spec in CATALOG.values():
        brokers_only = spec.audience is Audience.BROKER
        assert offered_to(Role.BROKER, spec) is brokers_only
        # An admin holds every permission but isn't a broker company's login.
        assert offered_to(Role.ADMIN, spec) is not brokers_only
    assert set(roles_with(CATALOG[Kind.CANCELLATION_REQUESTED].permission)) == {
        Role.ADMIN, Role.SALES_DIRECTOR,
    }  # fmt: skip


def test_formatting() -> None:
    assert money("60000", "ar") == "60,000.00 ج.م"
    assert money("60000.5", "en") == "EGP 60,000.50"
    assert money("not money", "en") == "—"
    assert moment("2026-12-24T10:30:00+00:00") == "24/12/2026 12:30"  # Cairo is UTC+2
    assert moment("garbage") == "—"
    assert day("2026-12-31") == "31/12/2026"
    assert day("2026-12-31T22:00:00+00:00") == "31/12/2026"
    assert day("x") == "—"
    assert percent("3.0000") == "3"
    assert percent("12.50") == "12.5"
    assert percent("10") == "10"
    assert percent(None) == "—"


def _render(kind: Kind, params: dict[str, Any], lang: str) -> tuple[str, str]:
    title, body = render(kind, params, lang)
    return title, body.replace(FSI, "").replace(PDI, "")


def test_render_picks_names_by_language_and_tolerates_gaps() -> None:
    params = {"client_ar": "محمد أحمد", "client_en": "Mohamed Ahmed"}
    assert _render(Kind.LEAD_ASSIGNED, params, "ar") == (
        "عميل جديد مُسند إليك", "تم إسناد العميل محمد أحمد إليك.",
    )  # fmt: skip
    assert _render(Kind.LEAD_ASSIGNED, params, "en")[1] == "Mohamed Ahmed has been assigned to you."
    # Only an Arabic name: English falls back to it.
    assert _render(Kind.LEAD_ASSIGNED, {"client_ar": "سعيد"}, "en")[1] == (
        "سعيد has been assigned to you."
    )
    # Missing values show a dash rather than failing; an unknown language reads Arabic.
    assert _render(Kind.REFUND_DUE, {}, "en")[1] == (
        "— must be refunded to — after contract — was cancelled."
    )
    assert _render(Kind.LEAD_ASSIGNED, params, "fr")[0] == "عميل جديد مُسند إليك"
    body = _render(
        Kind.DISCOUNT_REQUESTED,
        {"actor_en": "Sara", "pct": "3.0000", "contract": "ESH-C-2026-000001", "client_en": "Ali"},
        "en",
    )[1]
    assert body == "Sara asks for a 3% discount on contract ESH-C-2026-000001 for Ali."
    assert catalog.label(Kind.TASK_DUE, "en") == "My tasks coming due"


def test_values_keep_their_own_direction() -> None:
    _, body = render(Kind.CANCELLATION_REJECTED, {"actor_ar": "سارة", "contract": "ESH-C-1"}, "ar")
    # Each value is isolated, so the Latin contract number can't reorder the Arabic around it.
    assert body == f"رفض {FSI}سارة{PDI} إلغاء العقد {FSI}ESH-C-1{PDI}."


def test_links() -> None:
    some = str(uuid.uuid4())
    assert link(EntityType.LEAD, some, broker=False) == f"/leads/{some}"
    assert link(EntityType.CONTRACT, some, broker=False) == f"/contracts/{some}"
    assert link(EntityType.TASK, some, broker=False) == "/agenda"
    assert link(EntityType.COMMISSION, some, broker=False) == "/commissions"
    assert link(EntityType.COMMISSION, some, broker=True) == "/portal/commissions"


def test_params_are_stored_as_json() -> None:
    when = datetime(2026, 12, 24, tzinfo=UTC)
    some = uuid.uuid4()
    assert _jsonable(Decimal("1.50")) == "1.50"
    assert _jsonable(some) == str(some)
    assert _jsonable(when) == when.isoformat()
    assert _jsonable(when.date()) == "2026-12-24"
    assert _jsonable(Role.ADMIN) == "admin"
    assert _jsonable(3) == 3


def test_email_follows_the_recipients_language() -> None:
    row = Notification(
        kind=Kind.COMMISSION_PAID.value,
        params={"contract": "ESH-C-2026-000007", "amount": "24000", "reference": "<TRX>"},
        entity_type=EntityType.COMMISSION.value,
        entity_id=uuid.uuid4(),
    )
    broker = cast(Any, SimpleNamespace(locale="en", role=Role.BROKER, email="b@example.com"))
    email = compose(row, cast(User, broker))
    assert email.to == "b@example.com"
    assert email.subject == "Commission paid | Eshbelia"
    assert "/en/portal/commissions" in email.text
    assert "<bdi>&lt;TRX&gt;</bdi>" in email.html  # escaped and isolated in the HTML part
    assert "(reference <TRX>)" in email.text  # plain text carries no isolates
    assert FSI not in email.text + email.subject
    odd = cast(Any, SimpleNamespace(locale="xx", role=Role.FINANCE, email="f@example.com"))
    arabic = compose(row, cast(User, odd))
    assert arabic.subject == "تم صرف عمولة | Eshbelia"
    assert "/ar/commissions" in arabic.text


async def test_mailer_can_be_swapped() -> None:
    memory = MemoryMailer()
    previous = set_mailer(memory)
    try:
        assert get_mailer() is memory
    finally:
        set_mailer(previous)
    assert get_mailer() is previous


def test_job_wrappers(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake(name: str, job: Any) -> Any:
        calls.append(name)
        if name == "notification-emails":
            return 2
        return SimpleNamespace(total=1, holds=1, reservations=0, tasks=0, installments=1)

    monkeypatch.setattr(jobs, "_run", fake)
    assert jobs.send_emails() == 2
    assert jobs.deadline_reminders() == 1
    assert jobs.installment_reminders() == 1
    assert calls == ["notification-emails", "deadline-reminders", "installment-reminders"]


class _FakeSmtp:
    """Stands in for smtplib.SMTP; fails where told to."""

    instances: list[_FakeSmtp] = []  # noqa: RUF012

    def __init__(self, host: str, port: int, timeout: float) -> None:
        if host == "down.example":
            raise OSError("no route to host")
        self.sent: list[Any] = []
        self.calls: list[str] = []
        _FakeSmtp.instances.append(self)

    def __enter__(self) -> _FakeSmtp:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def starttls(self) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        if password == "wrong":
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.calls.append(f"login:{user}")

    def send_message(self, message: Any) -> None:
        if message["To"] == "bounce@example.com":
            raise smtplib.SMTPRecipientsRefused({"bounce@example.com": (550, b"no such user")})
        self.sent.append(message)


async def test_smtp_mailer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smtplib, "SMTP", _FakeSmtp)
    settings = get_settings()
    emails = [
        Email("a@example.com", "Hi", "text", "<p>html</p>"),
        Email("bounce@example.com", "Hi", "text", "<p>html</p>"),
    ]
    monkeypatch.setattr(settings, "smtp_host", "mail.example")
    monkeypatch.setattr(settings, "smtp_starttls", True)
    monkeypatch.setattr(settings, "smtp_user", "crm")
    monkeypatch.setattr(settings, "smtp_password", SecretStr("secret"))
    results = await SmtpMailer().send(emails)
    assert results[0] is None
    assert results[1] is not None
    assert "no such user" in results[1]
    server = _FakeSmtp.instances[-1]
    assert server.calls == ["starttls", "login:crm"]
    (message,) = server.sent
    assert (message["To"], message["Subject"]) == ("a@example.com", "Hi")
    assert message.get_body(("html",)).get_content().strip() == "<p>html</p>"

    monkeypatch.setattr(settings, "smtp_password", SecretStr("wrong"))
    assert all(r and r.startswith("session:") for r in await SmtpMailer().send(emails))
    monkeypatch.setattr(settings, "smtp_host", "down.example")
    assert all(r and r.startswith("connect:") for r in await SmtpMailer().send(emails))
