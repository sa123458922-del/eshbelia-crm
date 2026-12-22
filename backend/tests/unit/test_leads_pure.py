from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.crypto import encrypt
from app.core.errors import ErrorCode, Unauthenticated
from app.modules.contacts.schemas import ContactCreate
from app.modules.contacts.service import phone_search_digits
from app.modules.integrations.models import ApiClient
from app.modules.integrations.service import (
    HMAC_PURPOSE,
    _prefix_of,
    generate_key,
    hash_key,
    sign,
    verify_signature,
)
from app.modules.leads.assignment import pick_next
from app.modules.leads.models import LeadSource, PaymentMethod, Temperature
from app.modules.leads.schemas import LeadCapture, LeadCreate
from app.modules.leads.scoring import ScoreInput, score_lead
from app.modules.settings.registry import LeadRouting, LeadScoring

RULES = LeadScoring()


# ---------------- scoring ----------------


def test_score_counts_each_signal() -> None:
    score = score_lead(
        ScoreInput(
            source=LeadSource.WALK_IN,
            has_project=True,
            has_unit_types=True,
            budget_max=Decimal(2_000_000),
            project_min_price=Decimal(1_500_000),
            payment_method=PaymentMethod.CASH,
            has_email=True,
        ),
        RULES,
    )
    assert score.breakdown == {
        "source": 25,
        "project": 15,
        "unit_types": 5,
        "budget": 10,
        "budget_fits": 15,
        "cash": 10,
        "email": 5,
    }
    assert score.total == 85
    assert score.temperature is Temperature.HOT


def test_budget_below_cheapest_unit_does_not_fit() -> None:
    score = score_lead(
        ScoreInput(
            source=LeadSource.WEBSITE,
            budget_max=Decimal(900_000),
            project_min_price=Decimal(1_000_000),
        ),
        RULES,
    )
    assert "budget_fits" not in score.breakdown
    assert score.breakdown["budget"] == 10


def test_bare_ad_lead_is_cold() -> None:
    score = score_lead(ScoreInput(source=LeadSource.FACEBOOK_ADS), RULES)
    assert (score.total, score.temperature) == (5, Temperature.COLD)


def test_reinquiries_add_points_up_to_the_cap() -> None:
    two = score_lead(ScoreInput(source=LeadSource.WEBSITE, inquiry_count=2), RULES)
    five = score_lead(ScoreInput(source=LeadSource.WEBSITE, inquiry_count=5), RULES)
    assert two.breakdown["reinquiry"] == 10
    assert five.breakdown["reinquiry"] == 20


def test_score_is_capped_at_100() -> None:
    rules = LeadScoring(project_points=60, cash_points=60)
    score = score_lead(
        ScoreInput(source=LeadSource.REFERRAL, has_project=True, payment_method=PaymentMethod.CASH),
        rules,
    )
    assert score.total == 100


def test_installments_and_either_score_the_same() -> None:
    for method in (PaymentMethod.INSTALLMENTS, PaymentMethod.EITHER):
        score = score_lead(ScoreInput(source=LeadSource.EVENT, payment_method=method), RULES)
        assert score.breakdown["installments"] == 5


def test_warm_threshold() -> None:
    score = score_lead(
        ScoreInput(source=LeadSource.WALK_IN, has_project=True), LeadScoring(warm_from=40)
    )
    assert (score.total, score.temperature) == (40, Temperature.WARM)


def test_scoring_thresholds_must_be_ordered() -> None:
    with pytest.raises(ValidationError):
        LeadScoring(hot_from=40, warm_from=40)


# ---------------- routing & round-robin ----------------


def test_routing_prefers_the_project_team() -> None:
    project, team_a, team_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    routing = LeadRouting(default_team_id=team_a, project_teams={project: team_b})
    assert routing.team_for(project) == team_b
    assert routing.team_for(uuid.uuid4()) == team_a
    assert routing.team_for(None) == team_a
    assert LeadRouting().team_for(None) is None


def test_round_robin_wraps_and_survives_departures() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert pick_next([a, b, c], None) == a
    assert pick_next([a, b, c], a) == b
    assert pick_next([a, b, c], c) == a
    assert pick_next([a, c], b) == a  # b left the team: start again from the top
    assert pick_next([], a) is None


# ---------------- phone search ----------------


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("01012345678", "1012345678"),
        ("+20 10 1234 5678", "1012345678"),
        ("٠١٠١٢٣٤٥٦٧٨", "1012345678"),
        ("2345 678", "2345678"),
        ("0123", "123"),
        ("محمد", None),
        ("abc1234", None),
        ("12", None),
    ],
)
def test_phone_search_digits(term: str, expected: str | None) -> None:
    assert phone_search_digits(term) == expected


# ---------------- schemas ----------------


def _contact(**kw: object) -> dict[str, object]:
    return {"full_name_ar": "محمد أحمد", "phones": [{"phone": "01012345678"}], **kw}


def test_contact_needs_a_name() -> None:
    with pytest.raises(ValidationError, match="name"):
        ContactCreate.model_validate(_contact(full_name_ar=None))
    assert ContactCreate.model_validate(_contact(full_name_ar=None, full_name_en="Mo Ahmed"))


def test_contact_rejects_the_same_number_twice_in_any_format() -> None:
    phones = [{"phone": "01012345678"}, {"phone": "+20 10 1234 5678"}]
    with pytest.raises(ValidationError, match="twice"):
        ContactCreate.model_validate(_contact(phones=phones))


def test_contact_allows_one_primary_number() -> None:
    phones = [
        {"phone": "01012345678", "is_primary": True},
        {"phone": "01112345678", "is_primary": True},
    ]
    with pytest.raises(ValidationError, match="primary"):
        ContactCreate.model_validate(_contact(phones=phones))


def test_contact_rejects_invalid_phone_and_keeps_raw_input() -> None:
    with pytest.raises(ValidationError, match="Invalid phone"):
        ContactCreate.model_validate(_contact(phones=[{"phone": "0101"}]))
    contact = ContactCreate.model_validate(_contact(phones=[{"phone": " 010 1234 5678 "}]))
    assert contact.phones[0].phone == "010 1234 5678"
    assert contact.phones[0].e164 == "+201012345678"


def test_contact_normalises_email_and_country() -> None:
    contact = ContactCreate.model_validate(_contact(email=" Mo@Example.COM ", nationality="sa"))
    assert (contact.email, contact.nationality) == ("mo@example.com", "SA")


def test_lead_needs_exactly_one_contact_reference() -> None:
    with pytest.raises(ValidationError, match="either"):
        LeadCreate.model_validate({"source": "walk_in"})
    with pytest.raises(ValidationError, match="either"):
        LeadCreate.model_validate(
            {"source": "walk_in", "contact_id": str(uuid.uuid4()), "contact": _contact()}
        )


def test_lead_budget_range_and_unit_types_deduplicated() -> None:
    with pytest.raises(ValidationError, match="budget"):
        LeadCreate.model_validate(
            {
                "source": "walk_in",
                "contact_id": str(uuid.uuid4()),
                "budget_min": "3000000",
                "budget_max": "2000000",
            }
        )
    lead = LeadCreate.model_validate(
        {
            "source": "walk_in",
            "contact_id": str(uuid.uuid4()),
            "interest_unit_types": ["apartment", "apartment", "duplex"],
        }
    )
    assert [t.value for t in lead.interest_unit_types] == ["apartment", "duplex"]


def test_capture_budget_range() -> None:
    with pytest.raises(ValidationError, match="budget"):
        LeadCapture.model_validate(
            {"name": "Ali", "phone": "01012345678", "budget_min": 5, "budget_max": 1}
        )


# ---------------- API keys & signatures ----------------


def test_generated_keys_parse_and_hash() -> None:
    prefix, key = generate_key()
    assert key.startswith(f"esk_{prefix}_")
    assert _prefix_of(key) == prefix
    assert hash_key(key) != hash_key(key + "x")
    for bad in ("", "esk_short_x", "abc_12345678_x", "esk_12345678"):
        assert _prefix_of(bad) is None


def _signed_client(secret: str) -> ApiClient:
    return ApiClient(hmac_secret_enc=encrypt(secret, purpose=HMAC_PURPOSE))


def test_signature_accepts_fresh_valid_requests() -> None:
    client = _signed_client("s3cret")
    body = b'{"name":"x"}'
    verify_signature(client, body, "1000", sign("s3cret", "1000", body), now=1100)


@pytest.mark.parametrize(
    ("timestamp", "signature_for", "now"),
    [
        (None, b"{}", 1000),  # missing timestamp
        ("1000", b"{}", 1000 + 301),  # too old: replay window passed
        ("1000", b"{} ", 1000),  # body changed
        ("soon", b"{}", 1000),  # not a number
    ],
)
def test_signature_refuses_bad_requests(
    timestamp: str | None, signature_for: bytes, now: int
) -> None:
    client = _signed_client("s3cret")
    signature = sign("s3cret", timestamp or "1000", signature_for)
    with pytest.raises(Unauthenticated) as exc:
        verify_signature(client, b"{}", timestamp, signature, now=now)
    assert exc.value.code == ErrorCode.SIGNATURE_INVALID


def test_unsigned_clients_skip_signatures() -> None:
    verify_signature(ApiClient(hmac_secret_enc=None), b"{}", None, None, now=0)
