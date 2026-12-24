"""Every kind of notification, who may receive it, and its words in Arabic and English.

One catalogue serves the bell and the email, so the two never say different things. A
notice stores only its kind and the values it needs (``params``); the text is rendered when
it is read, in the reader's language, so switching language re-renders old notices too.

Placeholders are ``{name}``. A few names are formatted by kind:

- ``amount``: money, ``60,000.00 ج.م`` / ``EGP 60,000.00``
- ``at``: a moment, shown in Cairo time; ``on``: a calendar day
- ``pct``: a percentage without trailing zeros
- any other ``x`` is read from ``x_ar`` / ``x_en`` first (names), then ``x``

Each value is wrapped in Unicode direction isolates (FSI … PDI), so a contract number in an
Arabic sentence, or an Arabic name in an English one, keeps its own order and doesn't drag
the punctuation around it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from app.core.clock import to_cairo
from app.core.permissions import Permission

P = Permission


class Category(StrEnum):
    LEADS = "leads"
    PIPELINE = "pipeline"
    SALES = "sales"
    FINANCE = "finance"
    BROKERS = "brokers"
    LIFECYCLE = "lifecycle"


class Audience(StrEnum):
    """Who hears about a notice that names no one."""

    NAMED = "named"  # only the users the notice names (an owner, a requester)
    PERMISSION = "permission"  # everyone holding the kind's permission, within their scope
    BROKER = "broker"  # the portal logins of the notice's broker company


class Kind(StrEnum):
    LEAD_ASSIGNED = "lead.assigned"
    LEAD_REINQUIRY = "lead.reinquiry"
    LEAD_BROKER_TAKEOVER = "lead.broker_takeover"
    LEAD_STAGE_CHANGED = "lead.stage_changed"
    VISIT_REMINDER = "visit.reminder"
    TASK_ASSIGNED = "task.assigned"
    TASK_DUE = "task.due"
    HOLD_EXPIRING = "hold.expiring"
    HOLD_EXPIRED = "hold.expired"
    RESERVATION_EXPIRING = "reservation.expiring"
    RESERVATION_EXPIRED = "reservation.expired"
    DISCOUNT_REQUESTED = "discount.requested"
    DISCOUNT_APPROVED = "discount.approved"
    DISCOUNT_REJECTED = "discount.rejected"
    CONTRACT_SIGNED = "contract.signed"
    CONTRACT_HANDED_OVER = "contract.handed_over"
    INSTALLMENT_DUE_SOON = "installment.due_soon"
    INSTALLMENT_OVERDUE = "installment.overdue"
    PAYMENT_RECEIVED = "payment.received"
    CHEQUE_BOUNCED = "cheque.bounced"
    COMMISSION_ELIGIBLE = "commission.eligible"
    COMMISSION_APPROVED = "commission.approved"
    COMMISSION_PAID = "commission.paid"
    COMMISSION_CANCELLED = "commission.cancelled"
    COMMISSION_CLAWBACK_DUE = "commission.clawback_due"
    CANCELLATION_REQUESTED = "cancellation.requested"
    CANCELLATION_APPROVED = "cancellation.approved"
    CANCELLATION_REJECTED = "cancellation.rejected"
    REFUND_DUE = "refund.due"
    TRANSFER_REQUESTED = "transfer.requested"
    TRANSFER_COMPLETED = "transfer.completed"
    TRANSFER_REJECTED = "transfer.rejected"


class EntityType(StrEnum):
    """What a notice opens when clicked."""

    LEAD = "lead"
    CONTRACT = "contract"
    TASK = "task"
    COMMISSION = "commission"


@dataclass(frozen=True, slots=True)
class KindSpec:
    category: Category
    # A recipient must hold it; it also decides who sees the kind in their preferences.
    permission: Permission
    audience: Audience
    email: bool  # emailed unless the user turned it off
    title: tuple[str, str]  # (ar, en)
    body: tuple[str, str]
    label: tuple[str, str]  # how the preferences screen names it


def _spec(
    category: Category,
    permission: Permission,
    label: tuple[str, str],
    title: tuple[str, str],
    body: tuple[str, str],
    *,
    audience: Audience = Audience.NAMED,
    email: bool = False,
) -> KindSpec:
    return KindSpec(category, permission, audience, email, title, body, label)


C = Category
A = Audience
K = Kind

CATALOG: dict[Kind, KindSpec] = {
    # ---------------- leads ----------------
    K.LEAD_ASSIGNED: _spec(
        C.LEADS, P.LEADS_MANAGE,
        ("إسناد عميل إليّ", "A lead is assigned to me"),
        ("عميل جديد مُسند إليك", "New lead assigned to you"),
        ("تم إسناد العميل {client} إليك.", "{client} has been assigned to you."),
        email=True,
    ),
    K.LEAD_REINQUIRY: _spec(
        C.LEADS, P.LEADS_MANAGE,
        ("استفسار متكرر من عميل لديّ", "One of my leads gets in touch again"),
        ("استفسار جديد من عميل حالي", "Repeat inquiry"),
        ("تواصل {client} مرة أخرى (الاستفسار رقم {count}).",
         "{client} got in touch again (inquiry #{count})."),
    ),
    K.LEAD_BROKER_TAKEOVER: _spec(
        C.LEADS, P.LEADS_MANAGE,
        ("انتقال عميل لديّ إلى وسيط", "One of my leads moves to a broker"),
        ("انتقل عميل إلى وسيط", "Lead moved to a broker"),
        ("انتهت حماية الوسيط السابق، وأصبح {client} مسجلاً لدى {broker}.",
         "The previous broker's protection ended; {client} is now registered with {broker}."),
    ),
    K.LEAD_STAGE_CHANGED: _spec(
        C.PIPELINE, P.LEADS_MANAGE,
        ("تغيير مرحلة عميل لديّ بواسطة شخص آخر", "Someone moves one of my leads"),
        ("تغيّرت مرحلة عميل", "Lead stage changed"),
        ("نقل {actor} العميل {client} من «{from_stage}» إلى «{to_stage}».",
         "{actor} moved {client} from “{from_stage}” to “{to_stage}”."),
    ),
    # ---------------- visits and tasks ----------------
    K.VISIT_REMINDER: _spec(
        C.PIPELINE, P.LEADS_MANAGE,
        ("تذكير بالمعاينات", "Site visit reminders"),
        ("تذكير بمعاينة", "Site visit reminder"),
        ("لديك معاينة مع {client} في {at}.", "You have a site visit with {client} at {at}."),
    ),
    K.TASK_ASSIGNED: _spec(
        C.PIPELINE, P.ACTIVITIES_MANAGE,
        ("مهمة يسندها إليّ شخص آخر", "Someone gives me a task"),
        ("مهمة جديدة", "New task"),
        ("أسند إليك {actor} مهمة: {subject} (موعدها {at}).",
         "{actor} gave you a task: {subject} (due {at})."),
    ),
    K.TASK_DUE: _spec(
        C.PIPELINE, P.ACTIVITIES_MANAGE,
        ("اقتراب موعد مهامي", "My tasks coming due"),
        ("اقترب موعد مهمة", "Task due soon"),
        ("موعد المهمة «{subject}» في {at}.", "“{subject}” is due at {at}."),
    ),
    # ---------------- holds, reservations, contracts ----------------
    K.HOLD_EXPIRING: _spec(
        C.SALES, P.HOLDS_CREATE,
        ("قرب انتهاء الحجز المؤقت", "A hold is about to end"),
        ("حجز مؤقت ينتهي قريباً", "Hold ending soon"),
        ("ينتهي الحجز المؤقت للوحدة {unit} للعميل {client} في {at}.",
         "The hold on unit {unit} for {client} ends at {at}."),
    ),
    K.HOLD_EXPIRED: _spec(
        C.SALES, P.HOLDS_CREATE,
        ("انتهاء الحجز المؤقت", "A hold has ended"),
        ("انتهى حجز مؤقت", "Hold ended"),
        ("انتهى الحجز المؤقت للوحدة {unit} للعميل {client} وعادت الوحدة متاحة.",
         "The hold on unit {unit} for {client} has ended; the unit is available again."),
    ),
    K.RESERVATION_EXPIRING: _spec(
        C.SALES, P.RESERVATIONS_MANAGE,
        ("قرب انتهاء الحجز", "A reservation is about to end"),
        ("حجز ينتهي قريباً", "Reservation ending soon"),
        ("ينتهي الحجز {reservation} للوحدة {unit} للعميل {client} في {at}.",
         "Reservation {reservation} on unit {unit} for {client} ends at {at}."),
        email=True,
    ),
    K.RESERVATION_EXPIRED: _spec(
        C.SALES, P.RESERVATIONS_MANAGE,
        ("انتهاء الحجز", "A reservation has ended"),
        ("انتهى حجز", "Reservation ended"),
        ("انتهى الحجز {reservation} للوحدة {unit} للعميل {client}.",
         "Reservation {reservation} on unit {unit} for {client} has ended."),
    ),
    K.DISCOUNT_REQUESTED: _spec(
        C.SALES, P.CONTRACTS_APPROVE_DISCOUNT,
        ("خصم ينتظر موافقتي", "A discount needs my approval"),
        ("خصم ينتظر موافقتك", "Discount awaiting your approval"),
        ("يطلب {actor} خصماً بنسبة {pct}% على العقد {contract} للعميل {client}.",
         "{actor} asks for a {pct}% discount on contract {contract} for {client}."),
        audience=A.PERMISSION, email=True,
    ),
    K.DISCOUNT_APPROVED: _spec(
        C.SALES, P.CONTRACTS_MANAGE,
        ("الموافقة على خصم طلبته", "A discount I asked for is approved"),
        ("تمت الموافقة على الخصم", "Discount approved"),
        ("وافق {actor} على خصم العقد {contract}؛ يمكن توقيعه الآن.",
         "{actor} approved the discount on contract {contract}; it can be signed now."),
    ),
    K.DISCOUNT_REJECTED: _spec(
        C.SALES, P.CONTRACTS_MANAGE,
        ("رفض خصم طلبته", "A discount I asked for is rejected"),
        ("رُفض الخصم", "Discount rejected"),
        ("رفض {actor} خصم العقد {contract}.",
         "{actor} rejected the discount on contract {contract}."),
    ),
    K.CONTRACT_SIGNED: _spec(
        C.SALES, P.PAYMENTS_RECORD,
        ("توقيع عقد جديد", "A contract is signed"),
        ("عقد جديد موقّع", "New signed contract"),
        ("تم توقيع العقد {contract} للعميل {client} على الوحدة {unit}.",
         "Contract {contract} for {client} on unit {unit} has been signed."),
        audience=A.PERMISSION,
    ),
    K.CONTRACT_HANDED_OVER: _spec(
        C.SALES, P.CONTRACTS_MANAGE,
        ("تسليم وحدة لعميل لديّ", "One of my clients gets their unit"),
        ("تم تسليم وحدة", "Unit handed over"),
        ("سُلّمت الوحدة {unit} للعميل {client} (العقد {contract}).",
         "Unit {unit} has been handed over to {client} (contract {contract})."),
    ),
    # ---------------- money ----------------
    K.INSTALLMENT_DUE_SOON: _spec(
        C.FINANCE, P.CONTRACTS_MANAGE,
        ("أقساط عملائي المستحقة قريباً", "My clients' installments coming due"),
        ("قسط مستحق قريباً", "Installment due soon"),
        ("قسط بمبلغ {amount} على العقد {contract} للعميل {client} مستحق في {on}.",
         "An installment of {amount} on contract {contract} for {client} is due on {on}."),
    ),
    K.INSTALLMENT_OVERDUE: _spec(
        C.FINANCE, P.CONTRACTS_MANAGE,
        ("تأخر أقساط عملائي", "My clients' installments become overdue"),
        ("أقساط متأخرة", "Installments overdue"),
        ("أقساط جديدة متأخرة على العقد {contract} للعميل {client}: {count} بإجمالي {amount}.",
         "Newly overdue on contract {contract} for {client}: {count} installment(s), {amount}."),
    ),
    K.PAYMENT_RECEIVED: _spec(
        C.FINANCE, P.CONTRACTS_MANAGE,
        ("دفعات عملائي", "Payments from my clients"),
        ("تم استلام دفعة", "Payment received"),
        ("سُجّل الإيصال {receipt} بمبلغ {amount} على العقد {contract} للعميل {client}.",
         "Receipt {receipt} of {amount} was recorded on contract {contract} for {client}."),
    ),
    K.CHEQUE_BOUNCED: _spec(
        C.FINANCE, P.CONTRACTS_MANAGE,
        ("ارتداد شيكات عملائي", "My clients' cheques bounce"),
        ("شيك مرتجع", "Cheque bounced"),
        ("ارتد الشيك رقم {cheque} بمبلغ {amount} على العقد {contract} للعميل {client}.",
         "Cheque {cheque} of {amount} on contract {contract} for {client} bounced."),
        email=True,
    ),
    # ---------------- commissions ----------------
    K.COMMISSION_ELIGIBLE: _spec(
        C.BROKERS, P.COMMISSIONS_MANAGE,
        ("عمولات أصبحت مستحقة", "Commissions become due"),
        ("عمولة مستحقة", "Commission due"),
        ("أصبحت عمولة {broker} على العقد {contract} مستحقة: {amount}.",
         "{broker}'s commission on contract {contract} is now due: {amount}."),
        audience=A.PERMISSION,
    ),
    K.COMMISSION_APPROVED: _spec(
        C.BROKERS, P.BROKER_PORTAL,
        ("الموافقة على عمولاتنا", "Our commissions are approved"),
        ("تمت الموافقة على عمولة", "Commission approved"),
        ("تمت الموافقة على عمولة العقد {contract} بمبلغ {amount}.",
         "The commission on contract {contract} has been approved: {amount}."),
        audience=A.BROKER,
    ),
    K.COMMISSION_PAID: _spec(
        C.BROKERS, P.BROKER_PORTAL,
        ("صرف عمولاتنا", "Our commissions are paid"),
        ("تم صرف عمولة", "Commission paid"),
        ("تم صرف عمولة العقد {contract} بمبلغ {amount} (المرجع {reference}).",
         "The commission on contract {contract} has been paid: {amount} (reference {reference})."),
        audience=A.BROKER, email=True,
    ),
    K.COMMISSION_CANCELLED: _spec(
        C.BROKERS, P.COMMISSIONS_MANAGE,
        ("إلغاء عمولة مع إلغاء العقد", "A commission is cancelled with its contract"),
        ("أُلغيت عمولة", "Commission cancelled"),
        ("أُلغيت عمولة {broker} على العقد {contract} بإلغاء العقد.",
         "{broker}'s commission on contract {contract} was cancelled with the contract."),
        audience=A.PERMISSION,
    ),
    K.COMMISSION_CLAWBACK_DUE: _spec(
        C.BROKERS, P.COMMISSIONS_MANAGE,
        ("عمولة مصروفة يجب استردادها", "A paid commission must be clawed back"),
        ("عمولة يجب استردادها", "Commission to claw back"),
        ("أُلغي العقد {contract}؛ يجب استرداد عمولة {broker} المصروفة ({amount}).",
         "Contract {contract} was cancelled; {broker}'s paid commission ({amount}) must be "
         "clawed back."),
        audience=A.PERMISSION, email=True,
    ),
    # ---------------- cancellation and transfer ----------------
    K.CANCELLATION_REQUESTED: _spec(
        C.LIFECYCLE, P.CONTRACTS_APPROVE_CANCELLATION,
        ("طلب إلغاء ينتظر موافقتي", "A cancellation needs my approval"),
        ("طلب إلغاء عقد", "Cancellation request"),
        ("يطلب {actor} إلغاء العقد {contract} للعميل {client}.",
         "{actor} asks to cancel contract {contract} for {client}."),
        audience=A.PERMISSION, email=True,
    ),
    K.CANCELLATION_APPROVED: _spec(
        C.LIFECYCLE, P.CONTRACTS_REQUEST_CANCELLATION,
        ("الموافقة على إلغاء طلبته", "A cancellation I asked for is approved"),
        ("تمت الموافقة على الإلغاء", "Cancellation approved"),
        ("وافق {actor} على إلغاء العقد {contract}؛ مبلغ الاسترداد {amount}.",
         "{actor} approved cancelling contract {contract}; the refund is {amount}."),
    ),
    K.CANCELLATION_REJECTED: _spec(
        C.LIFECYCLE, P.CONTRACTS_REQUEST_CANCELLATION,
        ("رفض إلغاء طلبته", "A cancellation I asked for is rejected"),
        ("رُفض طلب الإلغاء", "Cancellation rejected"),
        ("رفض {actor} إلغاء العقد {contract}.", "{actor} rejected cancelling contract {contract}."),
    ),
    K.REFUND_DUE: _spec(
        C.LIFECYCLE, P.PAYMENTS_RECORD,
        ("مبالغ يجب ردها بعد الإلغاء", "Refunds owed after a cancellation"),
        ("استرداد مستحق", "Refund owed"),
        ("يجب رد {amount} للعميل {client} بعد إلغاء العقد {contract}.",
         "{amount} must be refunded to {client} after contract {contract} was cancelled."),
        audience=A.PERMISSION, email=True,
    ),
    K.TRANSFER_REQUESTED: _spec(
        C.LIFECYCLE, P.CONTRACTS_APPROVE_TRANSFER,
        ("طلب تنازل ينتظر موافقتي", "A transfer needs my approval"),
        ("طلب تنازل", "Transfer request"),
        ("يطلب {actor} التنازل عن العقد {contract} من {client} إلى {new_client}.",
         "{actor} asks to transfer contract {contract} from {client} to {new_client}."),
        audience=A.PERMISSION, email=True,
    ),
    K.TRANSFER_COMPLETED: _spec(
        C.LIFECYCLE, P.CONTRACTS_REQUEST_TRANSFER,
        ("الموافقة على تنازل طلبته", "A transfer I asked for is approved"),
        ("تم التنازل", "Transfer completed"),
        ("وافق {actor} على التنازل {transfer}؛ أصبح العقد {contract} باسم {new_client}.",
         "{actor} approved transfer {transfer}; contract {contract} now belongs to {new_client}."),
    ),
    K.TRANSFER_REJECTED: _spec(
        C.LIFECYCLE, P.CONTRACTS_REQUEST_TRANSFER,
        ("رفض تنازل طلبته", "A transfer I asked for is rejected"),
        ("رُفض التنازل", "Transfer rejected"),
        ("رفض {actor} التنازل {transfer} عن العقد {contract}.",
         "{actor} rejected transfer {transfer} on contract {contract}."),
    ),
}  # fmt: skip


# ---------------- rendering ----------------

_LANG = {"ar": 0, "en": 1}
_MISSING = "—"
FSI, PDI = "\u2068", "\u2069"


def money(value: Any, lang: str) -> str:
    try:
        text = f"{Decimal(str(value)):,.2f}"
    except (InvalidOperation, ValueError):
        return _MISSING
    return f"{text} ج.م" if lang == "ar" else f"EGP {text}"


def moment(value: Any) -> str:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return _MISSING
    return to_cairo(parsed).strftime("%d/%m/%Y %H:%M")


def day(value: Any) -> str:
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return _MISSING


def percent(value: Any) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return _MISSING
    text = f"{number:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


class _Values(dict[str, str]):
    """``format_map`` source: formats each placeholder by its name, in one language."""

    def __init__(self, params: Mapping[str, Any], lang: str) -> None:
        super().__init__()
        self.params = params
        self.lang = lang

    def __missing__(self, key: str) -> str:
        return f"{FSI}{self._value(key)}{PDI}"

    def _value(self, key: str) -> str:
        p, lang = self.params, self.lang
        if key == "amount" or key.endswith("_amount"):
            return money(p.get(key), lang)
        if key == "at":
            return moment(p.get(key))
        if key == "on":
            return day(p.get(key))
        if key == "pct":
            return percent(p.get(key))
        other = "en" if lang == "ar" else "ar"
        for name in (f"{key}_{lang}", f"{key}_{other}", key):
            value = p.get(name)
            if value not in (None, ""):
                return str(value)
        return _MISSING


def render(kind: Kind, params: Mapping[str, Any], lang: str) -> tuple[str, str]:
    """Title and body of a notice, in ``lang`` (``ar`` or ``en``)."""
    spec = CATALOG[kind]
    i = _LANG.get(lang, 0)
    values = _Values(params, lang)
    return spec.title[i], spec.body[i].format_map(values)


def label(kind: Kind, lang: str) -> str:
    return CATALOG[kind].label[_LANG.get(lang, 0)]


def link(entity_type: EntityType, entity_id: str, *, broker: bool) -> str:
    """Where the notice leads, as a path without the locale prefix."""
    if entity_type is EntityType.LEAD:
        return f"/leads/{entity_id}"
    if entity_type is EntityType.CONTRACT:
        return f"/contracts/{entity_id}"
    if entity_type is EntityType.TASK:
        return "/agenda"
    return "/portal/commissions" if broker else "/commissions"
