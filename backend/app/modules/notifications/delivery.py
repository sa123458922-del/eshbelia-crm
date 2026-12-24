"""Email delivery: the outbox half of notifications.

``send_pending_emails`` runs every minute. It claims pending rows with ``SKIP LOCKED`` (two
workers never send the same email), renders each in its recipient's language, sends the
batch over one SMTP connection and stamps the outcome. A failure is retried on the next
runs, up to ``MAX_EMAIL_ATTEMPTS``; an email that couldn't go out within ``EMAIL_MAX_AGE``
is given up, because a day-old reminder is worse than none.
"""

from __future__ import annotations

import asyncio
import html
import smtplib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.permissions import Role
from app.modules.notifications.catalog import FSI, PDI, EntityType, Kind, link, render
from app.modules.notifications.models import EmailStatus, Notification
from app.modules.users.models import User

log = get_logger(__name__)

BATCH = 50
MAX_EMAIL_ATTEMPTS = 5
EMAIL_MAX_AGE = timedelta(days=1)

_FOOTER = {
    "ar": "يمكنك اختيار الإشعارات التي تصلك بالبريد من صفحة إعدادات الإشعارات.",
    "en": "You can choose which notifications reach you by email in your notification settings.",
}
_OPEN = {"ar": "فتح في النظام", "en": "Open in the CRM"}


@dataclass(frozen=True, slots=True)
class Email:
    to: str
    subject: str
    text: str
    html: str


class Mailer(Protocol):
    async def send(self, emails: Sequence[Email]) -> list[str | None]:
        """Send each email; returns, per email, None or why it failed."""
        ...


class SmtpMailer:
    async def send(self, emails: Sequence[Email]) -> list[str | None]:
        return await asyncio.to_thread(self._send, list(emails))

    @staticmethod
    def _send(emails: list[Email]) -> list[str | None]:
        settings = get_settings()
        try:
            smtp = smtplib.SMTP(
                settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds
            )
        except OSError as exc:
            return [f"connect: {exc}"] * len(emails)
        results: list[str | None] = []
        with smtp:
            try:
                if settings.smtp_starttls:
                    smtp.starttls()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
            except (OSError, smtplib.SMTPException) as exc:
                return [f"session: {exc}"] * len(emails)
            for email in emails:
                message = EmailMessage()
                message["From"] = settings.smtp_from
                message["To"] = email.to
                message["Subject"] = email.subject
                message.set_content(email.text)
                message.add_alternative(email.html, subtype="html")
                try:
                    smtp.send_message(message)
                    results.append(None)
                except (OSError, smtplib.SMTPException) as exc:
                    results.append(str(exc)[:500])
        return results


class MemoryMailer:
    """Keeps what would have been sent; for tests. ``fail`` makes every send fail."""

    def __init__(self, *, fail: str | None = None) -> None:
        self.sent: list[Email] = []
        self.fail = fail

    async def send(self, emails: Sequence[Email]) -> list[str | None]:
        if self.fail:
            return [self.fail] * len(emails)
        self.sent.extend(emails)
        return [None] * len(emails)


_mailer: Mailer = SmtpMailer()


def get_mailer() -> Mailer:
    return _mailer


def set_mailer(mailer: Mailer) -> Mailer:
    """Replace the mailer; returns the previous one (tests restore it)."""
    global _mailer
    previous, _mailer = _mailer, mailer
    return previous


def _plain(text: str) -> str:
    """Without direction isolates: some mail clients draw them as boxes."""
    return text.replace(FSI, "").replace(PDI, "")


def _marked_up(text: str) -> str:
    """Escaped, with each isolated value in a <bdi> instead."""
    return html.escape(text).replace(FSI, "<bdi>").replace(PDI, "</bdi>")


def compose(row: Notification, user: User) -> Email:
    lang = user.locale if user.locale in ("ar", "en") else "ar"
    title, rich = render(Kind(row.kind), row.params, lang)
    body = _plain(rich)
    path = link(EntityType(row.entity_type), str(row.entity_id), broker=user.role is Role.BROKER)
    url = f"{get_settings().web_base_url.rstrip('/')}/{lang}{path}"
    direction = "rtl" if lang == "ar" else "ltr"
    text = f"{body}\n\n{_OPEN[lang]}: {url}\n\n—\n{_FOOTER[lang]}\n"
    page = (
        f'<!doctype html><html lang="{lang}" dir="{direction}"><body '
        'style="font-family:Tahoma,Arial,sans-serif;font-size:15px;line-height:1.6;color:#1f2937">'
        f'<h2 style="font-size:18px;margin:0 0 12px">{html.escape(_plain(title))}</h2>'
        f'<p style="margin:0 0 16px">{_marked_up(rich)}</p>'
        f'<p style="margin:0 0 24px"><a href="{html.escape(url)}">{_OPEN[lang]}</a></p>'
        f'<p style="font-size:12px;color:#6b7280">{_FOOTER[lang]}</p>'
        "</body></html>"
    )
    return Email(to=user.email, subject=f"{_plain(title)} | Eshbelia", text=text, html=page)


async def send_pending_emails(session: AsyncSession, mailer: Mailer, now: datetime) -> int:
    """Send one batch of pending emails; returns how many went out. Commits."""
    rows = (
        await session.execute(
            select(Notification, User)
            .join(User, User.id == Notification.user_id)
            .where(Notification.email_status == EmailStatus.PENDING)
            .order_by(Notification.created_at)
            .limit(BATCH)
            .with_for_update(of=Notification, skip_locked=True)
            .execution_options(include_deleted=True)  # a deleted user's rows are closed too
        )
    ).all()
    outgoing: list[tuple[Notification, Email]] = []
    for row, user in rows:
        if row.deleted_at is not None or not user.is_active or user.deleted_at is not None:
            row.email_status, row.email_error = EmailStatus.FAILED, "recipient inactive"
        elif row.created_at < now - EMAIL_MAX_AGE:
            row.email_status, row.email_error = EmailStatus.FAILED, "expired"
        else:
            outgoing.append((row, compose(row, user)))
    sent = 0
    if outgoing:
        results = await mailer.send([email for _, email in outgoing])
        for (row, _), error in zip(outgoing, results, strict=True):
            row.email_attempts += 1
            if error is None:
                row.email_status, row.emailed_at, row.email_error = EmailStatus.SENT, now, None
                sent += 1
            else:
                row.email_error = error
                if row.email_attempts >= MAX_EMAIL_ATTEMPTS:
                    row.email_status = EmailStatus.FAILED
        failed = len(outgoing) - sent
        if failed:
            error = next(e for e in results if e is not None)
            log.warning("notification_emails_failed", count=failed, error=error)
    await session.commit()
    return sent
