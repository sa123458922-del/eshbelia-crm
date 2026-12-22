from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import notify
from app.modules.activities.schemas import ActivityCreate
from app.modules.leads.models import Lead, LeadStage
from app.modules.pipeline import stages
from app.modules.pipeline.models import LeadStageHistory, VisitStatus
from app.modules.pipeline.schemas import VisitClose
from app.workers.tasks import reminders as reminder_task


class FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, obj: Any) -> None:
        self.added.append(obj)


def _lead(stage: LeadStage, hours_in_stage: float = 2) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        stage=stage,
        stage_changed_at=datetime.now(UTC) - timedelta(hours=hours_in_stage),
    )


def _session() -> tuple[FakeSession, AsyncSession]:
    fake = FakeSession()
    return fake, cast(AsyncSession, fake)


# ---------------- stage machine ----------------


def test_system_stages_are_not_manual() -> None:
    assert [s for s in LeadStage if not stages.is_manual(s)] == [
        LeadStage.RESERVATION,
        LeadStage.CONTRACT,
        LeadStage.WON,
    ]


def test_move_records_time_in_previous_stage() -> None:
    fake, session = _session()
    lead = _lead(LeadStage.CONTACTED, hours_in_stage=3)
    actor = uuid.uuid4()
    entry = stages.move(session, lead, LeadStage.QUALIFIED, actor_id=actor, note="جاد")
    assert entry is not None
    assert fake.added == [entry]
    assert (entry.from_stage, entry.to_stage, entry.changed_by_id) == (
        LeadStage.CONTACTED,
        LeadStage.QUALIFIED,
        actor,
    )
    assert entry.seconds_in_prev_stage is not None
    assert 3 * 3600 - 5 <= entry.seconds_in_prev_stage <= 3 * 3600 + 5
    assert lead.stage is LeadStage.QUALIFIED
    assert stages.move(session, lead, LeadStage.QUALIFIED, actor_id=actor) is None


def test_moving_to_lost_keeps_the_reason_and_leaving_clears_it() -> None:
    _, session = _session()
    lead = _lead(LeadStage.QUALIFIED)
    reason = uuid.uuid4()
    entry = stages.move(
        session, lead, LeadStage.LOST, actor_id=None, lost_reason_id=reason, lost_notes="غالي"
    )
    assert entry is not None
    assert entry.lost_reason_id == reason
    assert (lead.lost_reason_id, lead.lost_notes) == (reason, "غالي")
    back = stages.move(session, lead, LeadStage.CONTACTED, actor_id=None, lost_reason_id=reason)
    assert back is not None
    assert back.lost_reason_id is None  # only a move *to* lost carries a reason
    assert (lead.lost_reason_id, lead.lost_notes) == (None, None)


@pytest.mark.parametrize(
    ("current", "target", "moves"),
    [
        (LeadStage.NEW, LeadStage.CONTACTED, True),
        (LeadStage.CONTACTED, LeadStage.SITE_VISIT, True),
        (LeadStage.NEGOTIATION, LeadStage.SITE_VISIT, False),  # never backwards
        (LeadStage.SITE_VISIT, LeadStage.SITE_VISIT, False),
        (LeadStage.LOST, LeadStage.CONTACTED, False),  # a person reopens lost leads
    ],
)
def test_advance_only_moves_forward(current: LeadStage, target: LeadStage, moves: bool) -> None:
    _, session = _session()
    lead = _lead(current)
    entry = stages.advance(session, lead, target, actor_id=None)
    assert (entry is not None) is moves
    if entry is not None:
        assert entry.is_system
        assert lead.stage is target


def test_record_creation_starts_the_history() -> None:
    fake, session = _session()
    lead = _lead(LeadStage.NEW, hours_in_stage=0)
    stages.record_creation(session, lead, None)
    (entry,) = fake.added
    assert isinstance(entry, LeadStageHistory)
    assert (entry.from_stage, entry.to_stage) == (None, LeadStage.NEW)


# ---------------- schemas ----------------


LEAD = str(uuid.uuid4())


@pytest.mark.parametrize(
    "body",
    [
        {"type": "note", "body": "بدون عميل"},
        {"type": "note", "lead_id": LEAD},
        {"type": "task", "lead_id": LEAD, "subject": "x"},
        {"type": "task", "lead_id": LEAD, "due_at": "2027-01-01T10:00:00Z"},
        {"type": "call", "lead_id": LEAD, "due_at": "2027-01-01T10:00:00Z"},
        {"type": "meeting", "lead_id": LEAD, "assigned_to_id": LEAD},
        {"type": "whatsapp", "lead_id": LEAD, "call_outcome": "busy"},
        {"type": "inquiry", "lead_id": LEAD},
        {"type": "call", "lead_id": LEAD, "duration_sec": -1},
    ],
)
def test_activity_create_rejects_bad_shapes(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ActivityCreate.model_validate(body)


def test_activity_create_accepts_a_task_and_a_call() -> None:
    task = ActivityCreate.model_validate(
        {"type": "task", "lead_id": LEAD, "subject": "  اتصال  ", "due_at": "2027-01-01T10:00:00Z"}
    )
    assert task.subject == "اتصال"
    call = ActivityCreate.model_validate(
        {"type": "call", "contact_id": LEAD, "call_outcome": "answered", "duration_sec": 60}
    )
    assert call.priority.value == "normal"


def test_cancelling_a_visit_needs_a_reason() -> None:
    with pytest.raises(ValidationError):
        VisitClose.model_validate({"version": 1, "status": "cancelled"})
    ok = VisitClose.model_validate({"version": 1, "status": "cancelled", "cancel_reason": "سفر"})
    assert ok.status is VisitStatus.CANCELLED
    with pytest.raises(ValidationError):
        VisitClose.model_validate({"version": 1, "status": "scheduled"})


# ---------------- notifier & worker ----------------


async def test_notifier_can_be_swapped(capsys: pytest.CaptureFixture[str]) -> None:
    memory = notify.MemoryNotifier()
    previous = notify.set_notifier(memory)
    try:
        await notify.get_notifier().send(notify.Notice("visit.reminder", None, {"a": 1}))
    finally:
        notify.set_notifier(previous)
    assert memory.sent == [notify.Notice("visit.reminder", None, {"a": 1})]
    await notify.LogNotifier().send(notify.Notice("lead.reinquiry", uuid.uuid4(), {"n": 2}))


def test_reminder_task_runs_the_async_job(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake() -> int:
        return 3

    monkeypatch.setattr(reminder_task, "_visit_reminders", fake)
    assert reminder_task.visit_reminders() == 3

    async def none() -> int:
        return 0

    monkeypatch.setattr(reminder_task, "_visit_reminders", none)
    assert reminder_task.visit_reminders() == 0
