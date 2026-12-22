from __future__ import annotations

import uuid
from datetime import timedelta

import jwt
import pytest

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import Unauthenticated, ValidationFailed
from app.core.security import (
    JWT_ALGORITHM,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)


class TestPasswords:
    def test_hash_and_verify(self) -> None:
        h = hash_password("Correct-Horse-9")
        assert h.startswith("$argon2id$")
        assert verify_password(h, "Correct-Horse-9") == (True, False)
        assert verify_password(h, "wrong-password-1") == (False, False)

    def test_unknown_user_still_costs_a_verification(self) -> None:
        assert verify_password(None, "anything") == (False, False)

    def test_garbage_hash_is_a_mismatch_not_a_crash(self) -> None:
        assert verify_password("not-a-hash", "x") == (False, False)

    @pytest.mark.parametrize(
        "weak", ["short1", "onlyletterslong", "1234567890123", "ahmed@example.com"]
    )
    def test_weak_passwords_rejected(self, weak: str) -> None:
        with pytest.raises(ValidationFailed) as exc:
            validate_password_strength(weak, email="ahmed@example.com")
        assert exc.value.code == "PASSWORD_TOO_WEAK"

    @pytest.mark.parametrize("ok", ["Eshbelia-2026", "كلمةسر2026قوية"])
    def test_strong_passwords_accepted(self, ok: str) -> None:
        validate_password_strength(ok, email="x@example.org")


class TestAccessTokens:
    def test_round_trip(self, settings: Settings) -> None:
        uid = uuid.uuid4()
        token, exp = create_access_token(user_id=uid, role="finance", settings=settings)
        claims = decode_access_token(token, settings)
        assert claims.user_id == uid
        assert claims.role == "finance"
        assert abs((claims.expires_at - exp).total_seconds()) < 1

    def test_expired(self, settings: Settings) -> None:
        past = utcnow() - timedelta(hours=1)
        token, _ = create_access_token(
            user_id=uuid.uuid4(), role="admin", settings=settings, now=past
        )
        with pytest.raises(Unauthenticated) as exc:
            decode_access_token(token, settings)
        assert exc.value.code == "TOKEN_EXPIRED"

    def test_wrong_secret(self, settings: Settings) -> None:
        token, _ = create_access_token(user_id=uuid.uuid4(), role="admin", settings=settings)
        other = settings.model_copy(update={"secret_key": settings.secret_key.__class__("x" * 40)})
        with pytest.raises(Unauthenticated) as exc:
            decode_access_token(token, other)
        assert exc.value.code == "TOKEN_INVALID"

    def test_rejects_non_access_token_type(self, settings: Settings) -> None:
        now = int(utcnow().timestamp())
        forged = jwt.encode(
            {
                "sub": str(uuid.uuid4()),
                "typ": "refresh",
                "iat": now,
                "exp": now + 60,
                "jti": "x",
                "iss": "eshbelia-crm",
                "aud": "eshbelia-api",
            },
            settings.secret_key.get_secret_value(),
            algorithm=JWT_ALGORITHM,
        )
        with pytest.raises(Unauthenticated):
            decode_access_token(forged, settings)

    def test_rejects_alg_none(self, settings: Settings) -> None:
        forged = jwt.encode({"sub": str(uuid.uuid4()), "typ": "access"}, key="", algorithm="none")
        with pytest.raises(Unauthenticated):
            decode_access_token(forged, settings)


def test_refresh_tokens_are_random_and_hashed() -> None:
    a, b = generate_refresh_token(), generate_refresh_token()
    assert a != b
    assert len(a) >= 60
    assert hash_token(a) == hash_token(a)
    assert len(hash_token(a)) == 64
